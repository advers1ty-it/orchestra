"""Permessi per uscire dalla root, con conferma dell'utente.

Il default e' chiuso: un tool puo' toccare solo la root, e per andare
fuori chiede. Questo e' il senso di un agente che scrive codice: se puo'
arrivare ovunque senza chiedere, non e' un aiuto, e' una porta aperta con
una sbarra.

Le quattro scelte, e sono quattro perche' tre non bastano:

  una volta    vale per questa chiamata e basta
  per sessione vale finche' Orchestra resta aperto, non oltre
  sempre       resta concesso finche' non viene revocato a mano
  mai          resta negato, e lo ricorda

"sempre" esiste perche' alcuni percorsi sono di lavoro, non di passaggio:
un progetto in un'altra cartella, una toolchain. Chiedere ogni volta e'
fastidioso, e "per sessione" scade mentre il lavoro e' ancora aperto.
Revocabile da /api/permessi, cosi' non e' un permesso che resta per caso.

C'e' anche un quinto caso, non negoziabile: i percorsi sensibili. Non
sono autorizzabili con nessuna delle quattro scelte, perche' sbagliarli
non costa un file, costa il sistema. Su quelli si nega e basta — e si dice
perche', altrimenti sembra un bug.

Il vincolo e' sul TOOL, non sul prompt, e vale per la coppia
(percorso, azione): autorizzare la lettura di una cartella NON autorizza
a scriverla ne' a eseguire un comando che la tocca. Altrimenti basterebbe
chiedere il permesso piu' comodo e usare quello piu' pericoloso. Il
permesso su una cartella si eredita ai figli, ma solo per la stessa
azione.
"""

from __future__ import annotations

import os
import threading
import time
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

# Percorsi dove non si autorizza niente, in nessun modo. Non sono un
# elenco esaustivo di tutto quello che non va toccato: sono quelli che
# sbagliando rompono il computer, e un errore li' non e' recuperabile.
SENSIBILI: list[str] = [
    "C:/Windows",
    "C:/Program Files",
    "C:/Program Files (x86)",
    "C:/ProgramData",
    "C:/$Recycle.Bin",
    "C:/System Volume Information",
]

# Su Unix gli equivalenti, perche' Orchestra gira anche li' e un utente
# che la usa su macOS o Linux deve avere le stesse garanzie.
SENSIBILI_POSIX: list[str] = [
    "/etc", "/boot", "/sys", "/proc", "/dev", "/bin", "/sbin",
    "/usr/bin", "/usr/sbin", "/System", "/Library", "/private/etc",
]

# Percorsi di configurazione che l'utente NON vuole persi ma che non
# sono il sistema: chiedere e' giusto, negare sempre e' sbagliato.
CHIAVI_SENSIBILI = (".env", ".ssh", ".aws", ".gnupg", "id_rsa", "credentials")

# Come scade "per sessione": se l'utente conferma e poi lascia Orchestra
# aperto per un giorno, il permesso non deve durare per sempre. Un
# permesso che non scade e' un permesso che hai dimenticato di dare.
SESSIONE_SECONDI = 60 * 60 * 2

# Le scelte riconosciute. Unica fonte di verita': la UI, il prompt e il
# gate le leggono da qui, cosi' non possono divergere.
SCELTE = ("una_volta", "sessione", "sempre", "mai")


class Negato(Exception):
    """L'operazione non e' consentita. Non e' un errore da riprovare."""


def _log_permesso(msg: str) -> None:
    """Lo dice a stderr.

    Serve perche' il caso peggiore di questo modulo non e' negare per
    errore: e' negare per errore SENZA DIRE NIENTE. L'utente vede un
    rifiuto e pensa che l'agente abbia deciso cosi', mentre in realta' il
    canale delle domande e' rotto.
    """
    import sys
    try:
        print("[permessi] " + msg, file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001 - stderr puo' essere chiuso
        pass


@dataclass
class Richiesta:
    """Una domanda all'utente, in attesa di risposta."""

    id: str
    percorso: str
    azione: str          # "leggere" | "scrivere" | "eseguire"
    dettaglio: str = ""
    motivo: str = ""
    creata: float = field(default_factory=time.time)


@dataclass
class Risposta:
    scelta: str          # "una_volta" | "sessione" | "sempre" | "mai"
    testo: str = ""


class Gate:
    """Decide se un'operazione passa, e ferma chiedendo se non passa."""

    def __init__(self, root: str | os.PathLike[str] | None = None,
                 chiedi: Callable[[Richiesta], Risposta] | None = None) -> None:
        if root:
            self.root = Path(root).resolve()
        else:
            esplicita = (os.environ.get("ORCHESTRA_ROOT") or "").strip()
            if esplicita:
                self.root = Path(esplicita).resolve()
            else:
                from .dati import cartella_lavoro

                self.root = Path(cartella_lavoro()).resolve()
        self.chiedi = chiedi
        # id di richiesta -> risposta. Il tool aspetta su questo.
        self._risposte: dict[str, Risposta] = {}
        self._attesa: dict[str, threading.Event] = {}
        # permessi concessi per la sessione: (percorso, azione) -> scade
        self._sessione: dict[tuple[str, str], float] = {}
        # permessi concessi per sempre: (percorso, azione)
        self._sempre: set[tuple[str, str]] = set()
        # permessi negati per sempre: (percorso, azione)
        self._negati: set[tuple[str, str]] = set()
        self._lock = threading.Lock()
        self._contatore = 0
        # Quelli di sopra stanno in memoria, e il Gate vive sul processo
        # del server: senza questo, un "sempre" concesso dal vivo
        # sparirebbe al riavvio, e l'utente che aveva premuto "sempre"
        # si ritroverebbe a veder chiedere di nuovo, per sempre.
        # "per sessione" invece NON viene salvato: per definizione
        # finisce con la sessione.
        self._carica_persistenza()

    # -- persistenza ---------------------------------------------------------

    def _carica_persistenza(self) -> None:
        """Rilegge i permessi "sempre" e "mai" dal disco.

        Fallisce in silenzio: se il file non c'e' e' la prima volta, e
        se e' corrotto si riparte vuoti. In entrambi i casi il gate
        funziona. Perdere un permesso e' una seccatura; non poter
        lavorare e' un guasto.
        """
        try:
            from . import permessi_persistenza as _pp
            dati = _pp.carica()
        except Exception:  # noqa: BLE001
            return
        with self._lock:
            for sezione, destinazione in (("sempre", self._sempre),
                                          ("negati", self._negati)):
                for voce in dati.get(sezione, []):
                    if isinstance(voce, dict):
                        percorso = str(voce.get("percorso") or "")
                        azione = str(voce.get("azione") or "leggere")
                    else:
                        # Formato vecchio: solo il percorso. Vale per la
                        # lettura, l'unica azione che poteva essere stata
                        # autorizzata prima che i permessi fossero legati
                        # all'azione. Non allarga il consenso a scrittura
                        # o esecuzione.
                        percorso = str(voce)
                        azione = "leggere"
                    if percorso:
                        destinazione.add((
                            self._chiave(self._canonico(percorso)),
                            self._azione(azione),
                        ))

    def _salva_persistenza(self) -> None:
        """Scrive su disco i permessi che devono sopravvivere al riavvio."""
        try:
            from . import permessi_persistenza as _pp
            with self._lock:
                sempre = set(self._sempre)
                negati = set(self._negati)
            _pp.salva(sempre, negati)
        except Exception:  # noqa: BLE001
            # Salvare i permessi non puo' mai far fallire un'operazione
            # che l'utente ha autorizzato. Se il disco e' pieno, il
            # permesso vale lo stesso per questa sessione.
            pass

    # -- helpers ------------------------------------------------------------

    def _chiave(self, p: Path) -> str:
        return str(p).lower() if os.name == "nt" else str(p)

    @staticmethod
    def _azione(azione: str) -> str:
        """La forma con cui si confronta un'azione.

        Il percorso e l'azione sono la stessa chiave: se una riga salva
        "Leggere" e l'altra cerca "leggere", il consenso non si trova e
        l'utente deve rispondere di nuovo. Le azioni sono parole semplici,
        quindi normalizzarle non perde informazione.
        """
        return str(azione or "").strip().lower()

    def dentro_root(self, p: Path) -> bool:
        """Se p sta dentro la root, con lo stesso "dentro" del sistema.

        `relative_to` da solo non basta su Windows: il confronto e'
        sensibile alle maiuscole e alla forma in cui il percorso e'
        scritto, e la stessa cartella puo' arrivare come
        `C:\\Users\\RUNNER~1\\...` da una parte e
        `C:\\Users\\runneradmin\\...` dall'altra. Non e' una differenza
        teorica: sulla CI di Windows il gate negava il consenso su file
        che stavano dentro la root, perche' i due lati non si
        riconoscevano. `normcase` allinea separatori e maiuscole, e
        `commonpath` dice se uno e' sotto l'altro senza costruire il
        percorso relativo.
        """
        try:
            a = os.path.normcase(str(p))
            b = os.path.normcase(str(self.root))
            return os.path.commonpath([a, b]) == b
        except ValueError:
            # unita' diverse o percorso relativo contro assoluto: e' fuori
            return False

    @staticmethod
    def _canonico(percorso: str | os.PathLike[str]) -> Path:
        """Il percorso nella forma che vale per i confronti.

        `resolve()` normalizza symlink, maiuscole e — su Windows — i nomi
        brevi 8.3. Lavora anche sui file che non esistono (risolve il
        pezzo piu' lungo che c'e'), quindi non serve che il percorso sia
        reale per poterlo confrontare.

        Va usato OVUNQUE si costruisca una chiave: se `valuta` canonicalizza
        e `chiedi_all_utente` no, il consenso viene ricordato su una
        stringa e cercato su un'altra. E' esattamente quello che succedeva
        su Windows in CI, dove la stessa cartella arrivava come `RUNNER~1`
        da una parte e `runneradmin` dall'altra: l'utente concedeva, e
        l'operazione successiva chiedeva di nuovo.
        """
        p = Path(percorso)
        try:
            return p.resolve()
        except (OSError, RuntimeError):
            return Path(os.path.abspath(str(p)))

    def percorso_sensibile(self, p: Path) -> str:
        """Ritorna il motivo per cui il percorso e' vietato, o ''.

        La normalizzazione dei separatori non e' un dettaglio: su
        Windows `Path.resolve()` restituisce `C:\\Windows\\...` con i
        backslash, mentre le liste sono scritte con la forward slash. Il
        confronto falliva in silenzio — `C:/Windows` diventava
        autorizzabile con un semplice clic. Un controllo di sicurezza che
        non scatta e' peggio di non averlo, perche' sembra che ci sia.
        """
        sl = self._norm(str(p))
        for prefisso in SENSIBILI + SENSIBILI_POSIX:
            if sl.startswith(self._norm(prefisso)):
                return prefisso
        # chiavi e credenziali: vietate ovunque stiano
        for parte in CHIAVI_SENSIBILI:
            if parte in p.parts:
                return parte
        return ""

    @staticmethod
    def _norm(s: str) -> str:
        """Minuscolo e separatori uniformi, per confronti che reggano."""
        s = s.replace("\\", "/").rstrip("/")
        return s.lower() if os.name == "nt" else s

    # -- decisione ----------------------------------------------------------

    def _concesso_anche_figli(self, p: Path, chiave: str) -> bool:
        """Il permesso su una cartella vale anche per quello che c'e' dentro.

        Senza, concedere "Documenti" non serve a niente: il primo
        `ls Documenti/2024` chiede di nuovo, e poi `2024/marzo`, e
        l'utente preme "questa volta" ogni volta che scende di un
        livello. Il permesso che hai dato e' su una cartella, non su un
        indirizzo esatto.
        """
        try:
            padre = p.parent
        except Exception:  # noqa: BLE001
            return False
        while True:
            kp = self._chiave(padre)
            if kp == chiave:
                return True
            if padre == padre.parent:  # arrivati alla radice
                return False
            padre = padre.parent

    def valuta(self, percorso: str, azione: str,
               dettaglio: str = "", *,
               dentro_root_concesso: bool = True) -> str:
        """Tre esiti: "concesso", "chiedi", "negato".

        "chiedi" vuol dire che il chiamante deve fare una domanda
        all'utente. "negato" non e' rimandabile: si nega e basta.

        `dentro_root_concesso=False` toglie la scorciatoia "dentro la root
        = concesso". Serve alle conferme esplicite (commit, push, comandi
        distruttivi): stare nel progetto non e' una risposta alla domanda
        "vuoi pubblicare?". I permessi gia' concessi o negati restano
        validi.
        """
        p = Path(percorso)
        if not p.is_absolute():
            p = self.root / percorso
        # SEMPRE canonicalizzato, anche quando il file non esiste (vedi
        # `_canonico`): prima il ramo "non esiste" usava solo normpath e
        # su Windows il percorso restava nella forma breve `RUNNER~1`
        # mentre la root era `runneradmin` — due stringhe per la stessa
        # cartella. `p.exists()` su un path di sistema puo' sollevare
        # PermissionError, e non serve piu' saperlo: non decidiamo in base
        # all'esistenza.
        p = self._canonico(p)

        # 1. percorsi vietati: nessuna delle quattro scelte li sblocca.
        #    Il controllo viene PRIMA della scorciatoia "dentro la root":
        #    un `.env` nel progetto e' dentro la root, ma non e' per questo
        #    autorizzabile. Prima il ramo della root rispondeva "concesso"
        #    e il divieto non veniva mai guardato.
        #
        # Si controlla anche il percorso COSI' COM'E' STATO SCRITTO, non
        # solo quello risolto: `/bin/ls` su Ubuntu e' un symlink che
        # `resolve()` porta in `/usr/lib/cargo/bin/coreutils/ls`, e il
        # divieto su `/bin` spariva. Non era un buco grave — il gate
        # chiedeva comunque — ma un divieto che si aggira con un symlink
        # non e' un divieto.
        scritto = Path(os.path.abspath(str(percorso))) if not Path(percorso).is_absolute() \
            else Path(os.path.normpath(str(percorso)))
        motivo = self.percorso_sensibile(p) or self.percorso_sensibile(scritto)
        if motivo:
            return "negato"

        # 2. dentro la root: nessuna domanda, e' il posto di lavoro.
        #    `dentro_root_concesso=False` salta questo ramo per le azioni
        #    che devono essere confermate anche qui (commit, push).
        if dentro_root_concesso and self.dentro_root(p):
            return "concesso"

        k = self._chiave(p)
        az = self._azione(azione)
        chiave = (k, az)
        with self._lock:
            # 3. negato in precedenza: non si torna indietro
            if chiave in self._negati:
                return "negato"
            # 4. concesso per sempre
            if chiave in self._sempre:
                return "concesso"
            # 5. concesso per la sessione, se non e' scaduto
            scade = self._sessione.get(chiave)
            ora = time.time()
            if scade is not None:
                if scade > ora:
                    return "concesso"
                del self._sessione[chiave]
            # 5b. concesso perché sta dentro una cartella già concessa
            for kc, sc in self._sessione.items():
                if (sc > ora and kc[1] == az
                        and self._concesso_anche_figli(p, kc[0])):
                    return "concesso"
            for kc in self._sempre:
                if kc[1] == az and self._concesso_anche_figli(p, kc[0]):
                    return "concesso"
        return "chiedi"

    # -- la domanda ---------------------------------------------------------

    def chiedi_all_utente(self, percorso: str, azione: str,
                          dettaglio: str = "",
                          richiesta_id: str | None = None,
                          *, forza: bool = False) -> bool:
        """Ferma l'esecuzione finche' l'utente non risponde.

        True = concesso. False = negato. Se non c'e' nessuno a cui
        chiedere (CLI, benchmark) si nega: il default sicuro e' negare,
        non tirare a indovinare.

        `richiesta_id` serve a chi genera la domanda per conto proprio e
        deve conoscere l'id per rispondere: senza, il chiamante lo
        scoprirebbe solo dentro l'evento, e nel frattempo la domanda
        sarebbe gia' partita con un id diverso.

        `forza=True` chiede anche quando il percorso e' dentro la root:
        e' per le azioni che non sono un accesso a un file (commit, push,
        comandi distruttivi), dove "siamo nel progetto" non e' un
        consenso. Un "sempre" gia' dato resta valido per quella chiave.
        """
        azione = self._azione(azione)
        esito = self.valuta(percorso, azione, dettaglio,
                            dentro_root_concesso=not forza)
        if esito == "concesso":
            return True
        if esito == "negato":
            return False
        if self.chiedi is None:
            return False

        with self._lock:
            rid = richiesta_id or f"p{self._contatore + 1}"
            self._contatore += 1
        richiesta = Richiesta(
            id=rid, percorso=str(percorso), azione=azione,
            dettaglio=dettaglio,
            motivo=("conferma esplicita" if forza
                    else "fuori dalla cartella di lavoro"))
        evento = threading.Event()
        with self._lock:
            self._attesa[rid] = evento

        try:
            risp = self.chiedi(richiesta)
        except Exception as e:  # noqa: BLE001
            # Un canale rotto NON e' un "no". La differenza e' tutta qui:
            # se il canale muore e noi rispondiamo "no", l'utente vede un
            # rifiuto e non sa che il sistema e' guasto. Negare resta il
            # default sicuro, ma adesso lo si dice, almeno nei log.
            _log_permesso("canale dei permessi rotto: %s: %s"
                          % (type(e).__name__, e))
            risp = Risposta("mai")
        finally:
            with self._lock:
                self._attesa.pop(rid, None)
                # La risposta ha gia' fatto il suo lavoro: tenerla qui
                # significava una voce per ogni domanda, per sempre. Il
                # tool l'ha letta prima di tornare, quindi e' sicuro
                # buttarla anche se nessuno l'ha consumata (timeout).
                self._risposte.pop(rid, None)
            evento.set()

        scelta = (risp.scelta or "mai").strip()
        if scelta == "una_volta":
            return True
        # Stessa canonicalizzazione di `valuta`: una chiave costruita in
        # un altro modo non verrebbe mai ritrovata.
        k = (self._chiave(self._canonico(percorso)), azione)
        concesso = False
        da_salvare = False
        with self._lock:
            if scelta == "sessione":
                self._sessione[k] = time.time() + SESSIONE_SECONDI
                concesso = True
            elif scelta == "sempre":
                self._sempre.add(k)
                concesso = True
                da_salvare = True
            else:
                # "mai", o QUALSIASI risposta non riconosciuta. Il
                # default e' negare: una risposta che non capiamo non
                # e' un permesso, e non puo' essere "sempre" perche'
                # nessuno l'ha scritta.
                self._negati.add(k)
                concesso = False
                da_salvare = True
        if da_salvare:
            self._salva_persistenza()
        return concesso

    def rispondi(self, richiesta_id: str, scelta: str) -> bool:
        """Risponde a una domanda in attesa. True se qualcuno aspettava."""
        with self._lock:
            evento = self._attesa.get(richiesta_id)
        if evento is None:
            return False
        self._risposte[richiesta_id] = Risposta(scelta)
        return True

    # -- stato per la UI ----------------------------------------------------

    def stato(self) -> dict[str, Any]:
        with self._lock:
            ora = time.time()
            attive = {k: v for k, v in self._sessione.items() if v > ora}
            return {
                "root": str(self.root),
                "in_attesa": list(self._attesa.keys()),
                "sessione": [
                    {"percorso": k[0], "azione": k[1],
                     "scade_tra": int(v - ora)}
                    for k, v in attive.items()
                ],
                "sempre": [
                    {"percorso": k[0], "azione": k[1]}
                    for k in sorted(self._sempre)
                ],
                "negati": [
                    {"percorso": k[0], "azione": k[1]}
                    for k in sorted(self._negati)
                ],
            }

    def revoca(self, percorso: str, azione: str | None = None) -> bool:
        """Toglie un permesso concesso (sessione/sempre) o dimentica un "mai".

        Senza `azione` revoca tutte le azioni per quel percorso: e' la
        compatibilita' con la UI e con le chiamate vecchie, che
        conoscevano solo il percorso. Con `azione` tocca solo quella.
        """
        # Come per il consenso: la revoca deve usare la stessa chiave
        # canonica, o toglie un permesso che non c'e' e lascia in piedi
        # quello vero. Su Windows succedeva con i nomi brevi 8.3.
        k = self._chiave(self._canonico(percorso))
        filtro = self._azione(azione) if azione is not None else None

        def _match(chiave: tuple[str, str]) -> bool:
            return chiave[0] == k and (filtro is None or chiave[1] == filtro)

        with self._lock:
            chiavi_sessione = [c for c in self._sessione if _match(c)]
            tolto = bool(chiavi_sessione)
            for chiave in chiavi_sessione:
                del self._sessione[chiave]
            chiavi_sempre = [c for c in self._sempre if _match(c)]
            tolto = bool(chiavi_sempre) or tolto
            for chiave in chiavi_sempre:
                self._sempre.discard(chiave)
            chiavi_negate = [c for c in self._negati if _match(c)]
            tolto = bool(chiavi_negate) or tolto
            for chiave in chiavi_negate:
                self._negati.discard(chiave)
        # anche la revoca va salvata: se non la salvo, il riavvio
        # rimetterebbe su disco il permesso che l'utente ha tolto.
        self._salva_persistenza()
        return tolto
