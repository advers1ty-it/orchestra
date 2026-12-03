"""
Indice di ricerca sopra `memory.md`. FTS5, non un archivio.

PERCHÉ NON SOSTITUISCE IL FILE

Questa è la lezione su suggerita da un benchmark locale e che
avevo sbagliato: `MEMORY.md` resta la SORGENTE DI VERITÀ, SQLite è
l'INDICE. Non un backend alternativo — uno strato sopra.

Se il database si perde o si corrompe, si ricostruisce dal file leggendo
le righe. Se il file è illeggibile, non hai niente: è per questo che la
verità sta nel testo e non nel DB. `IndiceMemoria` non ha `aggiungi` che
scrive solo nel database: ogni scrittura passa dal file, poi l'indice si
riallinea.

PERCHÉ FTS5 E NON UN FILTRO IN PYTHON

Avevo misurato "SQLite è 4 volte più lento" e la misura era rotta: il
file si era troncato a 272 fatti su 20.000, quindi cercavo su un file
vuoto. Ma anche a numeri onesti 40 ms contro 2 ms è rumore su un turno
che dura secondi.

Il motivo vero è un altro: il tetto di 20.000 caratteri TAGLIA IL FILE IN
SILENZIO. Ho perso 19.728 fatti su 20.000 senza un errore. Un indice che
si ricostruisce dal file non può perdere niente — e se il file sfora il
tetto, lo dice invece di tagliare.

COSA AGGIUNGE, RISPETTO AL SOLO FILE

- ricerca full-text con rank (FTS5), non sottostringa
- scadenza: un fatto con una data sparisce dalle ricerche da solo
- contatore d'uso: quali fatti servono davvero e quali sono roba morta
- chunking: le prose lunghe si indicizzano a pezzi, come fa OpenClaw
  (~400 token, 80 di overlap), invece di essere un blocco unico
- vettori: ricerca per significato sopra quella per parole — "come si
  pubblica" trova "il deploy passa da GitHub Actions". I vettori sono
  derivati dal testo (vedi `embeddings.py`) e si possono buttare.
"""

from __future__ import annotations

import contextlib
import os
import re
from array import array
from .dati import percorso
from .embeddings import Embedder, coseno, embedder as _embedder_configurato
import sqlite3
import threading
import time
from typing import Any

# Chunking, come OpenClaw. 400 token sono circa 1600 caratteri; l'overlap
# di 80 token sta a ~320. L'overlap serve a non tagliare una frase a metà
# fra due chunk: la seconda metà di un pensiero deve stare anche nel chunk
# dopo, o la ricerca su quella parola non trova niente.
CHUNK_CARATTERI = 1600
OVERLAP_CARATTERI = 320

SCHEMA = """
CREATE TABLE IF NOT EXISTS fatti (
    testo     TEXT PRIMARY KEY,
    -- Il fatto INTERO da cui viene questa riga. Per un fatto corto e'
    -- uguale a `testo`; per un fatto lungo ogni chunk porta qui il testo
    -- completo, cosi' la ricerca e la UI possono mostrare il fatto e non
    -- il pezzo di frase che ha fatto match.
    padre     TEXT NOT NULL DEFAULT '',
    importante INTEGER NOT NULL DEFAULT 0,
    origine   TEXT NOT NULL DEFAULT '',
    creata    REAL NOT NULL,
    scade     REAL,                      -- NULL = non scade mai
    usi       INTEGER NOT NULL DEFAULT 0,
    utili     INTEGER NOT NULL DEFAULT 0,
    progetto  TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_scade ON fatti(scade);

-- L'indice per progetto. Serve a chiedere "cosa serve per QUESTO
-- progetto" senza scaricare tutto: e' la differenza fra un archivio
-- che risponde e uno che ammette di essere stato sfitto.
CREATE INDEX IF NOT EXISTS idx_fatti_progetto ON fatti(progetto);

-- La tabella FTS5 è SEPARATA e speculare: contiene lo stesso testo, ma
-- indicizzato. Non si cerca sulla tabella dei fatti, si cerca qui e si
-- torna al fatto per id. Questo è il motivo per cui l'indice si può
-- buttare e ricostruire senza perdere niente.
CREATE VIRTUAL TABLE IF NOT EXISTS fatti_fts USING fts5(
    testo, content='fatti', content_rowid='rowid', tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS fatti_ai AFTER INSERT ON fatti BEGIN
    INSERT INTO fatti_fts(rowid, testo) VALUES (new.rowid, new.testo);
END;
CREATE TRIGGER IF NOT EXISTS fatti_ad AFTER DELETE ON fatti BEGIN
    INSERT INTO fatti_fts(fatti_fts, rowid, testo)
        VALUES ('delete', old.rowid, old.testo);
END;
CREATE TRIGGER IF NOT EXISTS fatti_au AFTER UPDATE ON fatti BEGIN
    INSERT INTO fatti_fts(fatti_fts, rowid, testo)
        VALUES ('delete', old.rowid, old.testo);
    INSERT INTO fatti_fts(rowid, testo) VALUES (new.rowid, new.testo);
END;

-- Lo strato semantico: un vettore per chunk, accanto al testo. È un
-- dato DERIVATO come l'indice — si ricalcola dal testo e si può
-- buttare. `modello` dice con quale spazio vettoriale è stato calcolato:
-- vettori di modelli diversi non sono confrontabili, e il nome è quello
-- che impedisce di mescolarli dopo un cambio di configurazione.
CREATE TABLE IF NOT EXISTS vettori (
    -- Chiave il TESTO, non il rowid: i rowid cambiano a ogni
    -- ricostruzione dell'indice, e un vettore attaccato al rowid
    -- sbagliato farebbe trovare un fatto per il testo di un altro.
    -- Col testo, una ricostruzione riusa i vettori di ciò che non è
    -- cambiato — che con un modello HTTP significa non pagarli due volte.
    testo   TEXT PRIMARY KEY,
    modello TEXT NOT NULL,
    dim     INTEGER NOT NULL,
    dato    BLOB NOT NULL
);

-- Metadati dell'indice: mtime e size del file, per non ricostruire a
-- ogni apertura. `memory.md` resta la verità; questo è solo un promemoria
-- per non rileggere tutto quando il file non è cambiato.
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def percorso_db() -> str:
    """Accanto allo storico, nella cartella dati di Orchestra."""
    return percorso("memoria_indice.db")


def _filtro_progetto(colonna: str = "progetto") -> str:
    """Il predicato SQL di un progetto: quello chiesto, PIU' i fatti senza.

    Un fatto senza progetto vale per ogni progetto, ed e' quello che il
    blocco del progetto dice al modello. Escluderlo qui lo renderebbe
    invisibile proprio mentre si lavora a un progetto, cioe' quando
    serve. Sta in una funzione sola perche' lo usano quattro query: se
    ognuna se lo scrivesse per conto suo, la prima ritoccata sarebbe
    quella che diverge.
    """
    return f"(LOWER({colonna}) = LOWER(?) OR {colonna} = '')"


def chunk_testo(testo: str) -> list[str]:
    """Una prose lunga diventa pezzi sovrapposti.

    Un fatto corto resta un pezzo solo: chunkare "lavoro su Windows" non
    ha senso. Chunkare serve quando il fatto è un paragrafo — e a quel
    punto cercare una parola a metà paragrafo deve trovare il pezzo che
    la contiene.
    """
    t = (testo or "").strip()
    if len(t) <= CHUNK_CARATTERI:
        return [t] if t else []
    pezzi = []
    i = 0
    while i < len(t):
        fine = min(i + CHUNK_CARATTERI, len(t))
        pezzi.append(t[i:fine])
        if fine >= len(t):
            break
        # si torna indietro dell'overlap, ma non prima dell'inizio
        i = max(0, fine - OVERLAP_CARATTERI)
    return pezzi


class IndiceMemoria:
    """Indice FTS5 sopra `memory.md`. Il file resta la verità.

    Espone lo stesso contratto di `Memoria` (importanti/fatti/aggiungi/
    elimina/leggi), così il resto dell'app non sa se la memoria sta su un
    file o su un file indicizzato.
    """

    def __init__(self, sorgente: Any = None, percorso: str | None = None) -> None:
        from .memoria import memoria as _memoria
        self.sorgente = sorgente if sorgente is not None else _memoria()
        self.percorso = percorso or percorso_db()
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.percorso, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            # La tabella puo' esistere da una versione vecchia senza la
            # colonna `progetto`: la si crea/migra PRIMA di eseguire lo
            # schema completo, altrimenti CREATE INDEX su fatti(progetto)
            # fallisce e l'indice non si apre.
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS fatti ("
                "testo TEXT PRIMARY KEY, padre TEXT NOT NULL DEFAULT '', "
                "importante INTEGER NOT NULL DEFAULT 0, "
                "origine TEXT NOT NULL DEFAULT '', creata REAL NOT NULL, "
                "scade REAL, usi INTEGER NOT NULL DEFAULT 0)")
            self._conn.commit()
            self._migra_progetto()
            self._migra_padre()
            self._migra_utili()
            self._migra_vettori()
            self._conn.executescript(SCHEMA)
            self._conn.commit()
        # I vettori non si garantiscono qui: li scrive `_inserisci` con la
        # riga e, se mancano, li calcola `_semantiche` alla prima ricerca.
        # L'apertura non deve chiedere embedding per conto suo: con un
        # modello HTTP sarebbe una spesa che nessuna ricerca ha chiesto.
        self._embedder: Embedder = _embedder_configurato()
        self.ricostruisci_se_cambiato()

    def _migra_progetto(self) -> None:
        """Aggiunge la colonna `progetto` a un indice nato prima di lei.

        `CREATE TABLE IF NOT EXISTS` non aggiunge colonne a una tabella
        che esiste gia': su un DB creato prima, la colonna manca e ogni
        query che la nomina fallisce. Il sintomo sarebbe una ricerca
        che restituisce zero su un archivio pieno — cioe' la memoria
        che sembra svuota.

        Percio' si guarda se la colonna c'e' e, se non c'e', si
        aggiunge. Idempotente: la seconda volta non fa niente.
        """
        with contextlib.suppress(sqlite3.Error):  # un DB vecchio non ferma l'apertura
            righe = self._conn.execute("PRAGMA table_info(fatti)").fetchall()
            colonne = {r["name"] for r in righe}
            if "progetto" not in colonne:
                self._conn.execute(
                    "ALTER TABLE fatti ADD COLUMN progetto TEXT NOT NULL DEFAULT ''")

    def _migra_padre(self) -> None:
        """Aggiunge `padre` a un indice nato prima di lui.

        Senza `padre` una riga d'indice non sa di essere un pezzo di un
        fatto lungo, e finisce nella UI e nella ricerca come se fosse un
        fatto intero — troncato a meta' frase. Le righe vecchie non hanno
        un padre ricostruibile qui: si mettono come padre di se stesse,
        e la prima ricostruzione dal file scrive quello vero.
        """
        with contextlib.suppress(sqlite3.Error):  # un DB vecchio non ferma l'apertura
            colonne = {r["name"] for r in
                       self._conn.execute("PRAGMA table_info(fatti)").fetchall()}
            if "padre" not in colonne:
                self._conn.execute(
                    "ALTER TABLE fatti ADD COLUMN padre TEXT NOT NULL DEFAULT ''")
            # Anche se la colonna c'era, una migrazione interrotta puo'
            # averla lasciata vuota: senza padre la riga si presenta
            # come un fatto suo, quindi il ripiego e' sicuro.
            self._conn.execute(
                "UPDATE fatti SET padre = testo WHERE padre = ''")
            self._conn.commit()

    def _migra_vettori(self) -> None:
        """Butta una tabella `vettori` con la forma vecchia.

        `CREATE TABLE IF NOT EXISTS` non tocca una tabella che c'e' gia':
        un `memoria.db` nato prima che `vettori` avesse `testo` resta
        cosi', e ogni `_salva_vettore` muore su "no such column:
        testo". Il sintomo vero era la memoria che perdeva l'indice per
        sempre e ripiegava sul file: 11 s a ogni messaggio. L'indice
        semantico e' derivato dal testo, quindi si butta e lo rifa' lo
        SCHEMA — non si perde niente che il file non abbia gia'.
        """
        try:
            righe = self._conn.execute("PRAGMA table_info(vettori)").fetchall()
        except sqlite3.OperationalError:
            return
        colonne = {r["name"] for r in righe}
        if not colonne or {"testo", "modello", "dim", "dato"}.issubset(colonne):
            return
        with self._lock:
            self._conn.execute("DROP TABLE IF EXISTS vettori")
            self._conn.commit()

    def _migra_utili(self) -> None:
        """Aggiunge la colonna `utili` a un indice nato prima di lei.

        Traccia quali fatti si sono rivelati davvero utili, distinto
        da `usi` che conta solo le ricerche. Serve al ranking semantico:
        un fatto che ha aiutato una volta sale nelle ricerche future.
        """
        with contextlib.suppress(sqlite3.Error):  # un DB vecchio non ferma l'apertura
            colonne = {r["name"] for r in
                       self._conn.execute("PRAGMA table_info(fatti)").fetchall()}
            if "utili" not in colonne:
                self._conn.execute(
                    "ALTER TABLE fatti ADD COLUMN utili INTEGER NOT NULL DEFAULT 0")
            self._conn.commit()

    def chiudi(self) -> None:
        with self._lock:
            self._conn.close()

    # -- allineamento col file ---------------------------------------------

    def ricostruisci_se_cambiato(self, forza: bool = False) -> None:
        """Se `memory.md` è cambiato, l'indice si rifà.

        Il controllo è su mtime, ma non solo: se l'indice è vuoto e il
        file no, qualcuno ha buttato il DB — e senza questo controllo la
        ricostruzione non scatterebbe mai, perché il file non è cambiato.
        Era il difetto peggiore possibile proprio qui, nello strato che
        doveva essere la rete di sicurezza: provato, indice svuotato a
        mano e ricerca che tornava zero per sempre.

        Il confronto su contenuto si fa col conteggio, non leggendo il
        file: leggerlo per sapere se è cambiato è il costo che l'indice
        serve a evitare.
        """
        try:
            stat = os.stat(self.sorgente.percorso)
            mtime = stat.st_mtime
            size = stat.st_size
        except OSError:
            return
        # Il mtime persistito (piu' la size, guardia economica contro
        # falsi match sul solo mtime) evita di ricostruire a ogni apertura:
        # il file non è cambiato e l'indice non è vuoto, quindi è già
        # buono. Il controllo su `_conto_db()` conserva l'auto-riparazione:
        # se qualcuno svuota `fatti` a mano, si ricostruisce anche quando
        # i metadati combaciano (il difetto peggiore era proprio questo).
        # `meta` può non esistere su un DB vecchio: in quel caso si
        # ricostruisce e `ricostruisci()` la crea. Qui si legge soltanto.
        try:
            righe = self._conn.execute(
                "SELECT key, value FROM meta "
                "WHERE key IN ('mtime', 'size')").fetchall()
            valori = {r[0]: r[1] for r in righe}
            stored_mtime = float(valori.get("mtime", 0.0))
            stored_size = int(valori.get("size", -1))
        except (sqlite3.OperationalError, ValueError, TypeError):
            stored_mtime = 0.0
            stored_size = -1
        with self._lock:
            if (not forza and stored_mtime == mtime
                    and stored_size == size
                    and self._conto_db() > 0):
                return
        self.ricostruisci()

    def _conto_db(self) -> int:
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) c FROM fatti").fetchone()["c"]

    def _salva_meta(self) -> None:
        """Persiste mtime e size del file in `meta`.

        Serve ai percorsi incrementali (`aggiungi`): il file è cambiato ma
        non si ricostruisce, quindi `meta` va aggiornato a mano, altrimenti
        il prossimo `ricostruisci_se_cambiato` crederebbe che il file non
        sia cambiato e salterebbe una ricostruzione mai avvenuta.
        """
        # `meta` è già creata dallo SCHEMA in `__init__`; qui si aggiorna
        # solo. Se manca (DB vecchio pre-migrazione) la INSERT fallisce e
        # il prossimo `ricostruisci_se_cambiato` ricostruisce comunque.
        try:
            stat = os.stat(self.sorgente.percorso)
        except OSError:
            return
        try:
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES "
                "('mtime', ?), ('size', ?)",
                (repr(stat.st_mtime), str(stat.st_size)))
            self._conn.commit()
        except sqlite3.OperationalError:
            pass

    def ricostruisci(self) -> int:
        """Butta l'indice e lo rifà dal file. Torna quanti fatti.

        Due trappole, entrambe provate:

        1. `fatti()` sul backend a file torna TUTTI i fatti, importanti
           compresi. Se si aggiunge prima quelli e poi `fatti()`, il fatto
           importante viene scritto due volte e l'ultima scrittura vince
           con `importante = 0` — sparisce dal prompt in silenzio. Per
           questo l'insert normale salta chi è già negli importanti.

        2. Non si può fidare del confronto su mtime: se l'indice è stato
           buttato, il file non è cambiato e la ricostruzione non scatta.
           Da qui il `forza`.

        Il progetto si legge dal file, non da un campo dell'indice: il
        file e' la verita'. Per farlo serve la riga intera, non il
        testo pulito — quindi qui si rilegge il file riga per riga, che
        e' quello che `ricostruisci` fa gia' in ogni caso.

        E non si azzera quello che il file NON sa. `creata`, `usi` e
        `scade` vivono solo nell'indice: reinserire ogni riga con
        `creata = adesso` e `usi = 0` faceva sembrare nuovo ogni fatto un
        istante prima di deciderne la potatura, e cosi' nessun fatto
        vecchio veniva mai potato. La riga che c'era gia' si riusa tal
        quale, per testo esatto (o per chunk, se il fatto e' lungo); per
        un fatto nuovo la data si legge dal commento `<!-- ... -->`
        della riga, non da `time.time()`.
        """
        metadati = self._metadati_file()
        fatti = self._fatti_dal_file()

        with self._lock:
            esistenti = {r["testo"]: dict(r) for r in self._conn.execute(
                "SELECT testo, origine, creata, scade, usi, utili FROM fatti")}
            self._conn.execute("DELETE FROM fatti")
            adesso = time.time()
            for testo, imp in fatti:
                meta_file = metadati.get(testo, {})
                self._inserisci(
                    testo, importante=imp,
                    origine=meta_file.get("origine", ""),
                    creata=meta_file.get("creata") or adesso,
                    progetto=meta_file.get("progetto", ""),
                    meta=esistenti)
            # I vettori dei testi che il file non ha più non servono a
            # nessuno: la join è sul testo, quindi non sbagliano nulla, ma
            # restano lì a crescere a ogni rinomina.
            self._conn.execute(
                "DELETE FROM vettori WHERE testo NOT IN (SELECT testo FROM fatti)")
            self._conn.commit()
        # Il mtime (e la size) del file vanno persistiti qui, non solo in
        # `ricostruisci_se_cambiato`: così anche una ricostruzione forzata
        # (o chiamata da un altro punto) tiene `meta` allineato.
        # `meta` si aggiorna solo se il file esiste: se manca, il prossimo
        # `ricostruisci_se_cambiato` ricostruisce comunque (stat fallisce).
        try:
            stat = os.stat(self.sorgente.percorso)
        except OSError:
            return len(fatti)
        try:
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES "
                "('mtime', ?), ('size', ?)",
                (repr(stat.st_mtime), str(stat.st_size)))
            self._conn.commit()
        except sqlite3.OperationalError:
            pass
        return len(fatti)

    def _fatti_dal_file(self) -> list[tuple[str, bool]]:
        """(testo, importante) di ogni fatto del file, in ordine.

        `fatti()` torna tutto, Importanti compresi: gli si tolgono quelli
        per non scriverli due volte — la seconda scrittura vincerebbe con
        `importante = 0` e la regola uscirebbe dal prompt.
        """
        importanti = self.sorgente.importanti()
        gia_importanti = set(importanti)
        altri = [f for f in self.sorgente.fatti() if f not in gia_importanti]
        return ([(t, True) for t in importanti]
                + [(t, False) for t in altri])

    def _metadati_file(self) -> dict[str, dict[str, Any]]:
        """Per ogni fatto del FILE: fonte, data di creazione, progetto.

        Il file e' la verita' sui fatti, ma la data vive in un commento
        HTML, la fonte in `_fonte_` e il progetto in `[progetto:...]`:
        qui si leggono una volta sola, per la ricostruzione e per
        l'istantanea della potatura.

        Una data che non si parsa vale `None`, e chi chiama decide (di
        solito: adesso). Meglio nessuna data che una data inventata:
        una data sbagliata e' un fatto potato troppo presto.
        """
        from .memoria import _pulizia_riga

        fuori: dict[str, dict[str, Any]] = {}
        try:
            testo = self.sorgente.leggi()
        except Exception:  # noqa: BLE001 - senza file non c'e' memoria
            return fuori
        for riga in testo.splitlines():
            r = riga.strip()
            if not r.startswith("-"):
                continue
            corpo = r.lstrip("-").strip()
            pulito, fonte, progetto = _pulizia_riga(corpo)
            if not pulito:
                continue
            creata = None
            m = re.search(r"<!--\s*(\d{4}-\d{2}-\d{2})\s*-->", corpo)
            if m:
                try:
                    creata = time.mktime(
                        time.strptime(m.group(1), "%Y-%m-%d"))
                except ValueError:
                    creata = None
            fuori[pulito] = {"origine": fonte, "creata": creata,
                             "progetto": progetto}
        return fuori

    def _istantanea(self) -> list[dict[str, Any]]:
        """I fatti come sono adesso, senza scrivere niente nell'indice.

        La potatura decide su `creata`, `usi` e `scade`, che vivono
        nell'indice. Ricostruirlo per leggerli era una scrittura dentro
        un `dry_run`, e prima azzerava proprio i numeri su cui la
        decisione si basa: un'anteprima che cambia l'anteprima dopo.

        Qui il file da' i fatti e l'indice da' solo quello che il file
        non sa, per testo esatto o per chunk. `dry_run` e applicazione
        leggono la stessa istantanea, cosi' l'anteprima dice davvero
        quello che l'applicazione fara'.
        """
        with self._lock:
            db = {r["testo"]: dict(r) for r in self._conn.execute(
                "SELECT testo, origine, creata, scade, usi, utili FROM fatti")}
        metadati = self._metadati_file()

        righe: list[dict[str, Any]] = []
        visti: set[str] = set()
        adesso = time.time()
        for testo, imp in self._fatti_dal_file():
            if testo in visti:
                continue
            visti.add(testo)
            meta_file = metadati.get(testo, {})
            riga = self._meta_indice(testo, db) or {
                "testo": testo,
                "origine": meta_file.get("origine", ""),
                "creata": meta_file.get("creata") or adesso,
                "scade": None,
                "usi": 0,
                "utili": 0,
            }
            riga["importante"] = 1 if imp else 0
            riga["progetto"] = meta_file.get("progetto", "")
            righe.append(riga)
        return righe

    def _meta_indice(self, testo: str,
                     db: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
        """La riga d'indice di un fatto, o None se non c'e'.

        Un fatto lungo non ha una riga col suo testo: ha i chunk. Si
        generano con `chunk_testo`, la stessa funzione che li ha
        indicizzati, invece di cercare per sottostringa — che su una
        memoria grande sarebbe una scansione per ogni fatto.
        """
        trovate = [db[p] for p in chunk_testo(testo) if p in db]
        if not trovate:
            return None
        prima = trovate[0]
        # `usi` si somma sui chunk: l'overlap li fa contare due volte, ma
        # alla potatura serve solo sapere se il fatto e' mai stato usato.
        return {
            "testo": testo,
            "origine": prima["origine"],
            "creata": min(float(r["creata"]) for r in trovate),
            "scade": prima["scade"],
            "usi": sum(int(r["usi"]) for r in trovate),
            "utili": sum(int(r["utili"]) for r in trovate),
        }

    def _inserisci(self, testo: str, *, importante: bool,
                   origine: str = "", creata: float | None = None,
                   scade_giorni: int | None = None,
                   usi: int = 0, utili: int = 0, progetto: str = "",
                   meta: dict[str, dict[str, Any]] | None = None) -> None:
        """Scrive nel file e poi nell'indice. Mai solo nell'indice.

        L'ordine conta: se il file è la verità, va scritto per primo. Se
        il DB prendesse la scrittura e il file no, al primo
        `ricostruisci_se_cambiato` il fatto sparisce — e non si capisce
        perché, perché in memoria c'era.

        `meta` e' l'indice com'era prima di una ricostruzione: `creata`,
        `usi`, `origine` e `scade` non stanno nel file, e perdere questi
        quattro campi a ogni rilettura vorrebbe dire che nessun fatto e'
        mai vecchio e nessuno e' mai stato usato — cioe' una potatura che
        non pota mai niente. La riga che c'era si riusa tal quale.
        """
        for pezzo in chunk_testo(testo):
            scade = (time.time() + scade_giorni * 86400) if scade_giorni else None
            creata_riga = creata or time.time()
            origine_riga = origine
            usi_riga = usi
            utili_riga = utili
            vecchia = (meta or {}).get(pezzo)
            if vecchia is not None:
                creata_riga = vecchia["creata"] or creata_riga
                origine_riga = vecchia["origine"] or origine_riga
                scade = vecchia["scade"]
                usi_riga = vecchia["usi"]
                utili_riga = vecchia.get("utili", utili_riga)
            self._conn.execute(
                "INSERT INTO fatti (testo, padre, importante, origine, creata,"
                " scade, usi, utili, progetto) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(testo) DO UPDATE SET"
                "   padre = excluded.padre,"
                "   importante = excluded.importante,"
                "   scade = COALESCE(excluded.scade, fatti.scade),"
                "   utili = CASE WHEN excluded.utili > 0 THEN excluded.utili"
                "                ELSE fatti.utili END,"
                "   progetto = CASE WHEN excluded.progetto <> ''"
                "                   THEN excluded.progetto ELSE fatti.progetto END",
                (pezzo, testo, 1 if importante else 0, origine_riga,
                 creata_riga, scade, usi_riga, utili_riga, progetto))
            # Il vettore si scrive con la riga, non dopo: un indice in cui
            # il testo c'è e il vettore no è un indice che risponde a metà,
            # e la metà che manca è quella nuova.
            self._salva_vettore(pezzo)

    # -- contratto comune --------------------------------------------------

    def fatti(self) -> list[str]:
        """TUTTI i fatti interi, Importanti compresi.

        Prima filtrava `importante = 0`. Sembrava una separazione pulita
        — gli Importanti hanno `importanti()` — ma chi disegna la memoria
        usa questa lista: il pannello e `stato()` mostravano solo meta'
        archivio, mentre il prompt vedeva l'altra meta'. "Ho salvato una
        regola e non c'e'" era il sintomo, e la regola c'era.

        Il file e' la verita' dei fatti; nell'indice un fatto lungo e'
        piu' chunk, e restituire le righe significava mostrare pezzi di
        frase come se fossero fatti interi — e contarne tre per un fatto
        solo. Dall'indice si prende solo la scadenza, che il file non ha.

        Se il backend sotto non sa elencare i fatti, si torna alle righe
        dell'indice: meglio un fatto a pezzi che nessun fatto.
        """
        self.ricostruisci_se_cambiato()
        metodo = getattr(self.sorgente, "fatti", None)
        if not callable(metodo) or self.sorgente is self:
            return [r["testo"] for r in self._query(
                "SELECT testo FROM fatti"
                " WHERE scade IS NULL OR scade > ?",
                (time.time(),))]
        with self._lock:
            scaduti = {r["testo"] for r in self._conn.execute(
                "SELECT testo FROM fatti"
                " WHERE scade IS NOT NULL AND scade <= ?", (time.time(),))}
        fuori: list[str] = []
        for fatto in metodo():
            if any(pezzo in scaduti for pezzo in chunk_testo(fatto)):
                continue
            fuori.append(fatto)
        return fuori

    def importanti(self) -> list[str]:
        """Gli Importanti INTERI, dal file.

        Gli importanti non scadono: se stanno nel prompt devono essere
        veri sempre. E se sono lunghi l'indice li ha a chunk: le righe
        davano pezzi di regola al posto della regola.
        """
        self.ricostruisci_se_cambiato()
        metodo = getattr(self.sorgente, "importanti", None)
        if callable(metodo) and self.sorgente is not self:
            try:
                return list(metodo())
            except Exception:  # noqa: BLE001 - backend senza l'elenco
                pass
        return [r["testo"] for r in self._query(
            "SELECT testo FROM fatti WHERE importante = 1")]

    def importanti_con_origine(self) -> list[tuple[str, str]]:
        """Come `Memoria.importanti_con_origine`, letto dal file.

        Dal file e non dall'indice: l'origine vive nel marcatore `[auto]`
        della riga, e la colonna `importante` del database dice solo
        "sta nel prompt", non da che parte e' arrivato.

        Nessun ripiego qui: chi legge (`_coppie_importanti`) sa gia' cosa
        fare se questa chiamata manca o fallisce, e due ripieghi per lo
        stesso caso sono due comportamenti da tenere allineati.
        """
        return list(self.sorgente.importanti_con_origine())

    def aggiungi(self, fatto: str, origine: str = "",
                 importante: bool = False,
                 scade_giorni: int | None = None,
                 progetto: str = "") -> bool:
        """Scrive nel FILE, poi allinea l'indice.

        Ritorna False se il fatto c'era già: duplicare non fa crescere
        l'informazione, fa crescere il contesto che costa a ogni turno.
        """
        fatto = " ".join((fatto or "").split()).strip()
        if not fatto:
            return False
        from .memoria import sembra_regola

        nuovo = self.sorgente.aggiungi(fatto, origine=origine,
                                       importante=importante,
                                       progetto=progetto)
        if nuovo:
            # L'indice deve dire quello che il file ha GIA' deciso:
            # `Memoria.aggiungi` promuove da sola una regola, ma la colonna
            # `importante` restava a 0 — e `importanti()` legge il DB.
            # Risultato: il pannello diceva "nessuna regola" mentre il
            # prompt le mostrava tutte, due memorie diverse nella stessa
            # installazione. Si indicizza la decisione effettiva, senza
            # toccare `importante` per il file: e' quello che fa scrivere
            # (o no) il marcatore `[auto]`.
            db_importante = bool(importante) or sembra_regola(fatto)
            with self._lock:
                self._inserisci(fatto, importante=db_importante,
                                origine=origine, scade_giorni=scade_giorni,
                                progetto=progetto)
                self._conn.commit()
            # il file è cambiato: si persiste il meta perché il prossimo
            # `ricostruisci_se_cambiato` sappia che l'indice è allineato
            # senza ricostruire
            self._salva_meta()
        return nuovo

    def _riallinea_indice(self) -> None:
        """Rifa' l'indice dal file, tutto.

        Dopo una cancellazione o una modifica non si tocca la riga per
        testo: i fatti lunghi stanno nell'indice a CHUNK, e ogni pezzo e'
        una riga a se'. `DELETE WHERE testo = ?` cancellava al massimo un
        pezzo — spesso nessuno, perche' il testo del file non e' nessuno
        dei chunk — e gli altri restavano cercabili: la ricerca
        restituiva un fatto che il file non aveva piu'.

        Ricostruire dal file e' l'unico modo che non dipende da come il
        testo e' stato spezzato, ed e' anche il contratto del modulo: il
        file e' la verita', l'indice uno specchio.

        Se la ricostruzione fallisce `meta` resta con il vecchio mtime: il
        prossimo `ricostruisci_se_cambiato` riprova, invece di fidarsi di
        un indice che non e' stato aggiornato.
        """
        try:
            self.ricostruisci()
        except Exception:  # noqa: BLE001 - il file e' gia' la verita'
            return

    def elimina(self, fatto: str, progetto: str = "") -> bool:
        """Toglie dal file, poi riallinea l'indice dal file.

        `progetto` arriva al backend a file solo se lo conosce: il
        contratto di un backend sono `leggi`/`scrivi`/`elimina`.
        """
        from .memoria import _accetta_progetto

        if _accetta_progetto(self.sorgente.elimina):
            tolto = self.sorgente.elimina(fatto, progetto=progetto)
        else:
            tolto = self.sorgente.elimina(fatto)
        if tolto:
            self._riallinea_indice()
        return tolto

    def modifica(self, vecchio: str, nuovo: str, progetto: str = "") -> bool:
        """Riscrive un fatto nel file e riallinea l'indice dal file.

        Il file resta la verità: si delega a `Memoria.modifica` e poi si
        ricostruisce l'indice. Non si cancella la riga vecchia per testo:
        con i chunk una riga dell'indice non e' un fatto.
        """
        from .memoria import _accetta_progetto

        if _accetta_progetto(self.sorgente.modifica):
            cambiato = self.sorgente.modifica(vecchio, nuovo,
                                             progetto=progetto)
        else:
            cambiato = self.sorgente.modifica(vecchio, nuovo)
        if cambiato:
            self._riallinea_indice()
        return cambiato

    def fatti_per_progetto(self, progetto: str) -> list[str]:
        """I fatti di un progetto, piu' quelli che non hanno progetto.

        I fatti senza progetto valgono per ogni progetto: il filtro non
        li nasconde, o sarebbero invisibili proprio mentre si lavora.

        Si chiede al FILE, non all'indice: la verita' dei fatti e' la
        riga di testo, e la colonna `progetto` nell'indice e' uno
        specchio che va tenuto allineato a mano.

        Il file e' la risposta completa: un filtro per progetto che
        perdesse gli Importanti darebbe un archivio che nasconde proprio
        i fatti che il modello vede nel prompt — e il dubbio che ne nasce
        ("l'ho perso?") costa piu' del fatto stesso.
        """
        metodo = getattr(self.sorgente, "fatti_per_progetto", None)
        if callable(metodo):
            try:
                return metodo(progetto)
            except Exception:  # noqa: BLE001
                pass
        # Backend senza il metodo: si filtra qui, sull'indice. `fatti()`
        # torna gia' tutto: sommare `importanti()` li conterebbe due volte.
        if not progetto:
            return self.fatti()
        fuori = []
        for r in self._query(
                f"SELECT testo FROM fatti WHERE {_filtro_progetto()}",
                (progetto,)):
            testo = r["testo"]
            if testo and testo not in fuori:
                fuori.append(testo)
        return fuori

    def progetti(self) -> list[str]:
        """I progetti di cui la memoria ha qualcosa."""
        metodo = getattr(self.sorgente, "progetti", None)
        if callable(metodo):
            try:
                return metodo()
            except Exception:  # noqa: BLE001
                pass
        return []

    def leggi(self) -> str:
        """Il file, non l'indice: la verità è quella."""
        return self.sorgente.leggi()

    def scrivi(self, testo: str) -> None:
        """Scrive il file e butta l'indice, che si rifarà.

        Sovrascrivere l'indice con del testo lo corrompe: l'indice non
        contiene verità da sostituire.
        """
        self.sorgente.scrivi(testo)
        with self._lock:
            self._conn.execute("DELETE FROM fatti")
            self._conn.commit()
        self.ricostruisci()

    def scrivi_intestazione(self) -> None:
        self.sorgente.scrivi_intestazione()

    # -- quello che il file non sa fare ------------------------------------

    # -- strato semantico --------------------------------------------------

    def _salva_vettore(self, testo: str) -> None:
        """Il vettore di un testo, se non c'è già per questo modello.

        Il vettore dipende solo da testo e modello: se c'è già, è quello
        giusto. Per questo una ricostruzione dell'indice non ricalcola
        niente — e con un modello HTTP non lo ripaga.
        """
        gia = self._conn.execute(
            "SELECT 1 FROM vettori WHERE testo = ? AND modello = ?",
            (testo, self._embedder.nome)).fetchone()
        if gia is not None:
            return
        v = self._embedder.embed([testo])[0]
        self._conn.execute(
            "INSERT OR REPLACE INTO vettori (testo, modello, dim, dato)"
            " VALUES (?, ?, ?, ?)",
            (testo, self._embedder.nome, len(v), v.tobytes()))

    def _assicura_vettori(self) -> None:
        """Calcola i vettori mancanti e butta quelli di altri modelli.

        Il controllo è "ogni fatto ha il suo vettore?", non un confronto
        di conteggi: con la chiave sul testo, un fatto aggiunto e uno
        tolto lasciano lo stesso numero di righe, e il confronto dei
        conteggi direbbe che va tutto bene mentre uno dei due non ha più
        il vettore.

        Si calcolano solo i mancanti: il vettore è derivato dal testo, e
        il testo non cambia quando cambia il file. Con l'embedder locale
        sarebbe solo lento; con un modello HTTP sarebbe denaro speso a
        ogni ricostruzione dell'indice.
        """
        with self._lock:
            mancanti = self._conn.execute(
                "SELECT COUNT(*) c FROM fatti f"
                " LEFT JOIN vettori v ON v.testo = f.testo AND v.modello = ?"
                " WHERE v.testo IS NULL",
                (self._embedder.nome,)).fetchone()["c"]
            if not mancanti:
                return
            self._conn.execute("DELETE FROM vettori WHERE modello <> ?",
                               (self._embedder.nome,))
            for riga in self._conn.execute("SELECT testo FROM fatti"):
                self._salva_vettore(riga["testo"])
            self._conn.commit()

    def _semantiche(self, q: str, limite: int,
                    progetto: str) -> list[sqlite3.Row]:
        """I chunk più vicini alla domanda, per coseno.

        Si filtra in SQL (scadenza, progetto) e si ordina in Python: i
        vettori stanno in BLOB e SQLite non ha un operatore di distanza
        vettoriale senza estensioni. Per una memoria personale sono
        qualche migliaio di prodotti scalari, non un problema; quando non
        lo sarà, la via è un indice vettoriale, non questa funzione.
        """
        self._assicura_vettori()
        vq = self._embedder.embed([q])[0]
        if not any(vq):
            return []
        vettori: dict[str, array] = {}
        for riga in self._conn.execute(
                "SELECT testo, dato FROM vettori WHERE modello = ?",
                (self._embedder.nome,)):
            v = array("f")
            v.frombytes(riga["dato"])
            vettori[riga["testo"]] = v
        sql = ("SELECT rowid, testo, padre, importante, origine, creata,"
               " scade, usi, utili, progetto FROM fatti"
               " WHERE (scade IS NULL OR scade > ?)")
        argomenti: list[Any] = [time.time()]
        if progetto:
            sql += f" AND {_filtro_progetto()}"
            argomenti.append(progetto)
        punteggi: list[tuple[float, sqlite3.Row]] = []
        for riga in self._conn.execute(sql, tuple(argomenti)):
            v = vettori.get(riga["testo"])
            if v is not None and len(v) == len(vq):
                # Il feedback (`utili`) migliora il ranking semantico senza
                # toccare l'embedder: un fatto che ha aiutato in passato
                # sale, ma resta subordinato alla somiglianza di significato.
                boost = min(int(riga["utili"]), 10) * 0.02
                punteggi.append((coseno(vq, v) + boost, riga))
        if not punteggi:
            return []
        punteggi.sort(key=lambda p: p[0], reverse=True)
        # Una soglia relativa, non assoluta: quanto vale un coseno dipende
        # dallo spazio vettoriale e dal modello, e una soglia fissa
        # sarebbe giusta per uno e sbagliata per l'altro. Si tengono i
        # candidati vicini al migliore, con un minimo per non restituire
        # rumore quando il migliore è già rumore.
        migliore = punteggi[0][0]
        soglia = max(0.08, migliore * 0.55)
        return [riga for punteggio, riga in punteggi[: limite * 3]
                if punteggio >= soglia]

    @staticmethod
    def _chiave_fatto(riga: sqlite3.Row) -> str:
        return (riga["padre"] or "").strip() or riga["testo"]

    def _unisci(self, lessicali: list[sqlite3.Row],
                semantiche: list[sqlite3.Row]) -> list[sqlite3.Row]:
        """Fusione a ranghi reciproci (RRF) fra le due ricerche.

        Non si sommano i punteggi: BM25 e coseno non sono sulla stessa
        scala, e normalizzarli con un massimo li rende instabili appena
        un risultato cambia. RRF guarda solo la posizione in ciascuna
        classifica (1/(60+rango)), che è il modo robusto di dire "va
        bene in entrambe" senza doverli confrontare.

        Un fatto che compare in entrambe sale; uno che compare solo nella
        semantica esiste comunque, e non sparisce perché la ricerca
        lessicale non l'ha visto.
        """
        if not semantiche:
            return list(lessicali)
        if not lessicali:
            return list(semantiche)
        punteggi: dict[str, float] = {}
        prima: dict[str, sqlite3.Row] = {}
        for lista in (lessicali, semantiche):
            visti: set[str] = set()
            for posizione, riga in enumerate(lista):
                chiave = self._chiave_fatto(riga)
                if chiave in visti:
                    continue
                visti.add(chiave)
                punteggi[chiave] = punteggi.get(chiave, 0.0) + 1.0 / (60 + posizione)
                # La riga lessicale vince come rappresentante: è quella
                # che il ranking FTS aveva già scelto, ed è quella con il
                # punteggio BM25 vero.
                prima.setdefault(chiave, riga)
        ordine = sorted(punteggi, key=lambda k: (
            -punteggi[k], -int(prima[k]["importante"]),
            -int(prima[k]["utili"] if "utili" in prima[k].keys() else 0),
            -float(prima[k]["creata"])))
        return [prima[k] for k in ordine]

    def cerca(self, query: str = "", limite: int = 10,
              conta_usi: bool = True,
              progetto: str = "", *, semantica: bool = True
              ) -> list[dict[str, Any]]:
        """Ricerca ibrida: full-text (FTS5) più vicinanza di significato.

        `semantica=False` lascia solo la ricerca lessicale. Esiste per i
        confronti e per i test — e per chi vuole diagnosticare: se un
        fatto non esce, sapere se l'ha perso il lessico o la fusione è la
        prima domanda utile.

        `conta_usi` si può spegnere per le ricerche dalla UI: consultare
        un fatto per controllarlo non vuol dire che serva, e contarlo
        inquinerebbe la statistica che decide cosa proporre di togliere.

        `progetto` filtra per progetto. Vuoto = tutti i progetti, che
        e' il default: la memoria e' condivisa, e chiedere "tutto" e'
        una domanda legittima.

        Il filtro va nella WHERE e non dopo: filtrare in Python
        significherebbe prendere i primi N e poi scartarne metà,
        restituendo meno di quanto chiesto — e sembrerebbe che la
        memoria non abbia niente.
        """
        self.ricostruisci_se_cambiato()
        q = (query or "").strip()
        progetto = (progetto or "").strip()
        adesso = time.time()
        with self._lock:
            if not q:
                if progetto:
                    righe = self._conn.execute(
                        "SELECT * FROM fatti WHERE (scade IS NULL OR scade > ?)"
                        f"   AND {_filtro_progetto()}"
                        " ORDER BY importante DESC, creata DESC LIMIT ?",
                        (adesso, progetto, limite)).fetchall()
                else:
                    righe = self._conn.execute(
                        "SELECT * FROM fatti WHERE scade IS NULL OR scade > ?"
                        " ORDER BY importante DESC, creata DESC LIMIT ?",
                        (adesso, limite)).fetchall()
            else:
                # Le parole si quotano: una query con un apostrofo o un
                # trattino fa fallire la sintassi MATCH, e la ricerca
                # tornerebbe vuota invece di dire che non ha trovato.
                parole = q.split()
                frase = " AND ".join(f'"{p}"' for p in parole)
                # La colonna `progetto` va selezionata a mano: senza,
                # il risultato non dice da quale progetto viene.
                campi = ("f.rowid AS rowid, f.testo AS testo,"
                         " f.padre AS padre,"
                         " f.importante AS importante, f.origine AS origine,"
                         " f.creata AS creata, f.scade AS scade, f.usi AS usi,"
                         " f.utili AS utili, f.progetto AS progetto")
                filtri = "fatti_fts MATCH ? AND (f.scade IS NULL OR f.scade > ?)"
                argomenti: list[Any] = [frase, adesso]
                if progetto:
                    # LOWER da entrambe le parti: il confronto di SQLite
                    # sulle stringhe e' case-sensitive, e il filtro sul
                    # file (`fatti_per_progetto`) e' case-insensitive.
                    # Senza questo, lo stesso progetto written in due
                    # modi diversi ("Sito" e "sito") dava due risultati
                    # diversi — e il sintomo sarebbe "il progetto non
                    # e' stato trovato" quando invece c'era.
                    filtri += f" AND {_filtro_progetto('f.progetto')}"
                    argomenti.append(progetto)
                argomenti.append(limite)
                try:
                    # rowid va selezionato a mano: la JOIN con f.* non lo
                    # porta, e senza non si può aggiornare il contatore
                    # d'uso del fatto trovato.
                    righe = self._conn.execute(
                        f"SELECT {campi} FROM fatti_fts"
                        " JOIN fatti f ON f.rowid = fatti_fts.rowid"
                        f" WHERE {filtri}"
                        " ORDER BY rank, f.importante DESC LIMIT ?",
                        tuple(argomenti)).fetchall()
                except sqlite3.OperationalError:
                    # query malformata (sintassi FTS5): si torna a una
                    # ricerca semplice, che è meglio di un errore
                    if progetto:
                        righe = [r for r in self._conn.execute(
                            "SELECT * FROM fatti WHERE (scade IS NULL OR scade > ?)"
                            f"   AND {_filtro_progetto()}",
                            (adesso, progetto)).fetchall()
                            if q.lower() in r["testo"].lower()][:limite]
                    else:
                        righe = [r for r in self._conn.execute(
                            "SELECT * FROM fatti WHERE scade IS NULL OR scade > ?",
                            (adesso,)).fetchall()
                            if q.lower() in r["testo"].lower()][:limite]
            if q and semantica:
                righe = self._unisci(righe, self._semantiche(q, limite, progetto))
            if righe and conta_usi:
                for r in righe:
                    self._conn.execute("UPDATE fatti SET usi = usi + 1 WHERE rowid = ?",
                                       (r["rowid"],))
                self._conn.commit()
        # Un fatto lungo puo' avere PIU' chunk che fanno match: e' un
        # fatto solo, e va mostrato intero una volta sola. `padre` lo
        # scrive `_inserisci`; una riga vecchia senza padre vale come
        # padre di se stessa.
        fuori: list[dict[str, Any]] = []
        visti: set[str] = set()
        for r in righe:
            d = dict(r)
            intero = (d.get("padre") or "").strip() or d["testo"]
            if intero in visti:
                continue
            visti.add(intero)
            d["testo"] = intero
            fuori.append(d)
        return fuori

    def segna_utile(self, fatto: str, utile: bool = True,
                    delta: int = 1, progetto: str = "") -> int:
        """Segna un fatto come utile (o non utile) per migliorare il ranking.

        `usi` conta le ricerche; `utili` conta i fatti che hanno davvero
        aiutato. Il segnale entra nel ranking semantico senza cambiare
        l'embedder.
        """
        self.ricostruisci_se_cambiato()
        fatto = (fatto or "").strip()
        if not fatto:
            return 0
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            delta = 1
        if delta == 0:
            return 0
        if not utile:
            delta = -abs(delta)
        else:
            delta = abs(delta)
        with self._lock:
            if progetto:
                cur = self._conn.execute(
                    "UPDATE fatti SET utili = CASE WHEN utili + ? < 0 "
                    "THEN 0 ELSE utili + ? END "
                    "WHERE (padre = ? OR testo = ?) AND progetto = ?",
                    (delta, delta, fatto, fatto, progetto))
            else:
                cur = self._conn.execute(
                    "UPDATE fatti SET utili = CASE WHEN utili + ? < 0 "
                    "THEN 0 ELSE utili + ? END "
                    "WHERE padre = ? OR testo = ?",
                    (delta, delta, fatto, fatto))
            self._conn.commit()
            return int(cur.rowcount or 0)

    def feedback(self, fatto: str, utile: bool = True,
                 delta: int = 1, progetto: str = "") -> int:
        """Alias di `segna_utile`.
        """
        return self.segna_utile(fatto, utile=utile, delta=delta,
                                progetto=progetto)

    def mark_useful(self, fatto: str, utile: bool = True,
                    delta: int = 1, progetto: str = "") -> int:
        """Alias inglese di `segna_utile`.
        """
        return self.segna_utile(fatto, utile=utile, delta=delta,
                                progetto=progetto)

    def statistiche(self) -> dict[str, Any]:
        """Quanto è grande, e quanto è morto.

        `mai_usati` è il numero che conta: fatti che nessuna ricerca ha
        mai restituito. Non è un motivo per cancellarli — uno appena
        aggiunto non è stato cercato ancora — ma dopo un mese a zero
        vuol dire che non servono.
        """
        self.ricostruisci_se_cambiato()
        adesso = time.time()
        with self._lock:
            # Si contano i FATTI, non le righe: un fatto lungo nell'indice
            # e' piu' chunk, e contarlo tre volte fa sembrare la memoria
            # piu' grande di quello che e'.
            totale = self._conn.execute(
                "SELECT COUNT(DISTINCT padre) c FROM fatti").fetchone()["c"]
            vivi = self._conn.execute(
                "SELECT COUNT(DISTINCT padre) c FROM fatti"
                " WHERE scade IS NULL OR scade > ?",
                (adesso,)).fetchone()["c"]
            importanti = self._conn.execute(
                "SELECT COUNT(DISTINCT padre) c FROM fatti"
                " WHERE importante = 1").fetchone()["c"]
            mai_usati = self._conn.execute(
                "SELECT COUNT(*) c FROM (SELECT padre FROM fatti"
                " GROUP BY padre HAVING SUM(usi) = 0)").fetchone()["c"]
            piu_usati = [dict(r) for r in self._conn.execute(
                "SELECT padre AS testo, SUM(usi) AS usi FROM fatti"
                " GROUP BY padre HAVING SUM(usi) > 0"
                " ORDER BY usi DESC LIMIT 10")]
            in_scadenza = [dict(r) for r in self._conn.execute(
                "SELECT padre AS testo, MIN(scade) AS scade FROM fatti"
                " WHERE scade IS NOT NULL AND scade > ? AND scade < ?"
                " GROUP BY padre ORDER BY scade",
                (adesso, adesso + 7 * 86400))]
        try:
            byte_file = os.path.getsize(self.sorgente.percorso)
        except OSError:
            byte_file = 0
        return {
            "totale": totale,
            "vivi": vivi,
            "scaduti": totale - vivi,
            "importanti": importanti,
            "mai_usati": mai_usati,
            "piu_usati": piu_usati,
            "in_scadenza": in_scadenza,
            "percorso_file": getattr(self.sorgente, "percorso", ""),
            "byte_file": byte_file,
        }

    def pulisci_scaduti(self) -> int:
        """Toglie dall'indice i fatti scaduti. Il file non li tocca: sono
        righe di testo, e toglierle a mano è roba dell'utente."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM fatti WHERE scade IS NOT NULL AND scade <= ?",
                (time.time(),))
            self._conn.commit()
            return cur.rowcount

    def imposta_scadenza(self, fatto: str, giorni: int | None) -> bool:
        """Mette o toglie la scadenza a un fatto già in memoria.

        La scadenza vive nell'indice, non nel file: `memory.md` resta
        testo per un essere umano, e una data in mezzo alla riga è roba
        che nessuno corregge a mano.
        """
        self.ricostruisci_se_cambiato()
        scade = (time.time() + giorni * 86400) if giorni else None
        with self._lock:
            cur = self._conn.execute("UPDATE fatti SET scade = ? WHERE testo = ?",
                                     (scade, fatto.strip()))
            self._conn.commit()
            return cur.rowcount > 0

    def ottimizza_memoria(self, provider=None, dry_run: bool = True,
                          giorni_grazia: int = 30, progetto: str = "",
                          unisci: bool = False,
                          soglia_similarita: float = 0.5) -> dict[str, Any]:
        """Potatura (e, se richiesto, unione) della memoria.

        Fase 1, a basso rischio: i fatti NON importanti che non sono mai
        stati usati (`usi = 0`) e sono più vecchi di `giorni_grazia` giorni
        vengono rimossi. Gli `importanti` non si toccano mai: sono fatti
        che qualcuno ha esplicitamente marcato come sempre veri.

        Si rimuovono anche i duplicati case-insensitive: `aggiungi` li
        blocca già, ma un fatto scritto a mano o arrivato da un backend
        diverso può sfuggire.

        Con `unisci=True` e un `provider`, i fatti simili vengono fusi in
        uno solo da un modello. È la fase 2: va tenuta spenta di default,
        perché un modello che fonde due fatti può perdere un dettaglio.

        `dry_run=True` (default) non tocca niente: restituisce solo la
        lista di ciò che verrebbe fatto. È il modo in cui si usa prima di
        fidarsi.

        Ritorna un dizionario con i dettagli, per la UI e per i test.
        """
        from .memoria import _pulizia_riga

        # Niente ricostruzione qui: l'istantanea legge il file e prende
        # dall'indice solo i contatori, senza scrivere. Un `dry_run` che
        # ricostruiva l'indice cambiava i numeri che stava per leggere —
        # e una potatura che si azzera i contatori non pota mai niente.
        righe = self._istantanea()
        adesso = time.time()
        progetto = (progetto or "").strip()
        grace = max(0, int(giorni_grazia or 0))

        # -- candidati alla potatura --------------------------------------

        da_rimuovere: list[str] = []
        motivi: dict[str, str] = {}
        dettagli: list[dict[str, Any]] = []

        for r in righe:
            if r["importante"]:
                continue
            if progetto and (r.get("progetto") or "").lower() != progetto.lower():
                continue
            if r.get("scade") is not None and r["scade"] <= adesso:
                # già scaduto: lo pulisce `pulisci_scaduti`, non è lavoro
                # dell'ottimizzatore
                continue
            eta = (adesso - float(r["creata"])) / 86400.0
            if r["usi"] == 0 and eta >= grace:
                t = r["testo"]
                if t not in da_rimuovere:
                    da_rimuovere.append(t)
                    motivi[t] = "mai usato"
                    dettagli.append({
                        "testo": t, "motivo": "mai usato",
                        "usi": r["usi"], "eta_giorni": round(eta, 1),
                        "progetto": r.get("progetto", ""),
                    })

        # -- duplicati case-insensitive ------------------------------------
        visti_lower: dict[str, str] = {}
        for r in righe:
            if r["importante"]:
                continue
            if progetto and (r.get("progetto") or "").lower() != progetto.lower():
                continue
            t = r["testo"]
            key = " ".join(t.lower().split())
            if key in visti_lower and visti_lower[key] != t:
                if t not in da_rimuovere:
                    da_rimuovere.append(t)
                    motivi[t] = "duplicato"
                    dettagli.append({
                        "testo": t, "motivo": "duplicato",
                        "usi": r["usi"],
                        "eta_giorni": round((adesso - float(r["creata"])) / 86400.0, 1),
                        "progetto": r.get("progetto", ""),
                    })
            else:
                visti_lower[key] = t

        # -- unione di fatti simili (fase 2, opt-in) -----------------------
        proposte_unione: list[dict[str, Any]] = []
        uniti = 0
        if unisci and provider is not None:
            # solo i fatti non importanti del progetto (o tutti)
            candidati_unione = [
                r for r in righe
                if not r["importante"]
                and (not progetto or (r.get("progetto") or "").lower() == progetto.lower())
            ]
            gruppi = self._gruppi_simili(candidati_unione, soglia_similarita)
            for gruppo in gruppi:
                testi = [g["testo"] for g in gruppo]
                if len(testi) < 2:
                    continue
                fuso = self._chiedi_unione(provider, testi)
                if not fuso or fuso == testi:
                    continue
                proposte_unione.append({"originali": testi, "unito": fuso})
                if not dry_run:
                    # rimuove gli originali e aggiunge il fuso
                    for t in testi:
                        if t not in da_rimuovere:
                            da_rimuovere.append(t)
                            motivi[t] = "fuso"
                    # il fuso si aggiunge dopo la rimozione
                    progetti = {g.get("progetto", "") for g in gruppo}
                    proj = progetti.pop() if len(progetti) == 1 else ""
                    try:
                        self.sorgente.aggiungi(
                            " ".join(fuso) if isinstance(fuso, list) else str(fuso),
                            origine="ottimizzatore", progetto=proj)
                        uniti += 1
                    except Exception:
                        pass

        fatti_prima = len(righe)

        if dry_run:
            return {
                "dry_run": True,
                "applicato": False,
                "fatti_prima": fatti_prima,
                "fatti_dopo": fatti_prima,
                "candidati": dettagli,
                "da_rimuovere": list(da_rimuovere),
                "rimossi": 0,
                "cancellati": 0,
                "potati": 0,
                "uniti": 0,
                "fusi": 0,
                "proposte_unione": proposte_unione,
                "motivi": motivi,
            }

        # -- applicazione ---------------------------------------------------
        if da_rimuovere:
            testi_set = set(da_rimuovere)
            try:
                contenuto = self.sorgente.leggi()
                fuori = []
                for linea in contenuto.splitlines(keepends=True):
                    r = linea.strip()
                    if r.startswith("-"):
                        corpo = r.lstrip("-").strip()
                        pulito = _pulizia_riga(corpo)[0]
                        if pulito in testi_set:
                            continue
                    fuori.append(linea)
                self.sorgente.scrivi("".join(fuori))
            except Exception:
                pass
            self.ricostruisci()
            # pulizia dell'indice per i scaduti, per coerenza
            try:
                self.pulisci_scaduti()
            except Exception:
                pass

        fatti_dopo = self._conto_db()
        rimossi = len(da_rimuovere)
        return {
            "dry_run": False,
            "applicato": True,
            "fatti_prima": fatti_prima,
            "fatti_dopo": fatti_dopo,
            "candidati": dettagli,
            "da_rimuovere": list(da_rimuovere),
            "rimossi": rimossi,
            "cancellati": rimossi,
            "potati": rimossi,
            "uniti": uniti,
            "fusi": uniti,
            "proposte_unione": proposte_unione,
            "motivi": motivi,
        }

    def _gruppi_simili(self, righe: list[dict[str, Any]],
                       soglia: float) -> list[list[dict[str, Any]]]:
        """Raggruppa fatti per similarita' lessicale (Jaccard su parole).

        Non usa embedding: nessuna dipendenza nuova, e su fatti brevi le
        parole condivise bastano. I gruppi sono componenti connesse, non
        coppie: se A e' simile a B e B a C, finiscono insieme.
        """
        def parole(t: str) -> set[str]:
            return {w for w in (t or "").lower().split()
                    if len(w) > 3}

        n = len(righe)
        parent = list(range(n))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[ra] = rb

        for i in range(n):
            for j in range(i + 1, n):
                wi, wj = parole(righe[i]["testo"]), parole(righe[j]["testo"])
                if not wi or not wj:
                    continue
                inter = len(wi & wj)
                uni = len(wi | wj)
                if uni and inter / uni >= soglia and inter >= 2:
                    union(i, j)

        gruppi_map: dict[int, list[dict[str, Any]]] = {}
        for i, r in enumerate(righe):
            gruppi_map.setdefault(find(i), []).append(r)
        return [g for g in gruppi_map.values() if len(g) >= 2]

    def _chiedi_unione(self, provider: Any, testi: list[str]) -> list[str] | None:
        """Chiede al modello di fondere i fatti. Torna la lista fusa o None."""
        from .types import Message
        prompt = (
            "Unisci questi fatti in meno fatti possibili, senza perdere "
            "informazioni. Una riga per fatto, senza numeri, senza "
            "trattini, senza commenti. Se non si possono unire, ripeti "
            "gli originali uno per riga.\\n\\nFatti:\\n"
            + "\\n".join(f"- {t}" for t in testi)
        )
        try:
            resp = provider.chat([Message(role="user", content=prompt)],
                                 tools=None)
            testo = (getattr(resp, "content", "") or "").strip()
        except Exception:
            return None
        if not testo:
            return None
        fusi = []
        for riga in testo.splitlines():
            r = riga.strip()
            r = __import__("re").sub(r"^[\\-\\*\\d\\.\\)\\s]+", "", r)
            if r and len(r) > 8:
                fusi.append(r)
        # se il modello non ha ridotto nulla, non c'e' unione
        if len(fusi) >= len(testi):
            return None
        return fusi

    def _query(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, args).fetchall()


# Istanza condivisa, come l'altro modulo. L'indice è uno per processo:
# ricostruirlo a ogni richiesta HTTP è il costo che serve a evitare.
_istanza: IndiceMemoria | None = None
_lock_istanza = threading.Lock()


def indice_memoria() -> IndiceMemoria:
    global _istanza
    if _istanza is None:
        with _lock_istanza:
            if _istanza is None:
                _istanza = IndiceMemoria()
    return _istanza


def ottimizza_memoria(provider=None, dry_run: bool = True, giorni_grazia: int = 30,
                      progetto: str = "", unisci: bool = False,
                      soglia_similarita: float = 0.5, **kw) -> dict[str, Any]:
    """Potatura della memoria. Vedi `IndiceMemoria.ottimizza_memoria`."""
    # compatibilita' con chiamate in stile ottimizza_memoria(dry_run=...)
    if "dry_run" in kw:
        dry_run = kw.pop("dry_run")
    if "giorni_grazia" in kw:
        giorni_grazia = kw.pop("giorni_grazia")
    if "progetto" in kw:
        progetto = kw.pop("progetto")
    if "unisci" in kw:
        unisci = kw.pop("unisci")
    try:
        return indice_memoria().ottimizza_memoria(
            provider=provider, dry_run=dry_run, giorni_grazia=giorni_grazia,
            progetto=progetto, unisci=unisci,
            soglia_similarita=soglia_similarita)
    except Exception as e:
        return {"dry_run": dry_run, "errore": str(e), "rimossi": 0,
                "cancellati": 0, "potati": 0, "uniti": 0, "fusi": 0,
                "fatti_prima": 0, "fatti_dopo": 0, "candidati": []}


# alias, per chi la chiama con un nome diverso
# Alias di metodo sulla classe, per chi chiama l'istanza.
IndiceMemoria.ottimizza = IndiceMemoria.ottimizza_memoria
IndiceMemoria.optimize_memory = IndiceMemoria.ottimizza_memoria
IndiceMemoria.potatura_memoria = IndiceMemoria.ottimizza_memoria
IndiceMemoria.potatura = IndiceMemoria.ottimizza_memoria

ottimizza = ottimizza_memoria
optimize_memory = ottimizza_memoria
potatura_memoria = ottimizza_memoria