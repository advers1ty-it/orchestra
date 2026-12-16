"""Le skill dell'agente: due origini, una sola cosa da sapere quando servono.

Una skill e' un SKILL.md con un frontmatter:

    ---
    name: nome-della-skill
    description: Quando usarla. Una riga.
    ---

    # corpo in markdown: cosa fare, con quali comandi.

Il corpo non finisce MAI nel prompt di sistema. Va' nel contesto solo
quando la skill e' stata scelta, e per intero. Il prompt porta i nomi
e le descrizioni — due righe per skill — e nient'altro. Con decine di
skill, il prompt pieno costerebbe migliaia di token a ogni
messaggio, e la gran parte di quelle skill non servirebbe a nulla.

LE DUE ORIGINI, E PERCHE' SONO DIVERSE

    scaricate/  — copiate da uno store esterno. Contengono istruzioni
                 scritte da altri, e non sono state verificate qui.
    generate/  — scritte dall'agente dopo aver eseguito qualcosa che
                 ha funzionato. Portano con se' le prove.

Le skill dentro skills/ senza sottocartelle sono la base
distribuita con Orchestra. Portano `origine: base` invece di
`scaricata`: stesso trattamento tecnico, ma dicono di essere
state riviste dagli sviluppatori invece che copiate da uno
store esterno. La categoria si dichiara nel frontmatter
(`categoria: base`).

Le tre cartelle utente (`scaricate`, `generate`, `.cestino`) stanno
nella cartella dati dell'istanza, non in quella del codice: se mancano,
l'indice usa comunque le skill incluse, come ripiego. Due istanze con
`ORCHESTRA_HOME` diversi hanno cosi' skill personali separate.

Al primo avvio dell'installazione normale (senza `ORCHESTRA_HOME`) le
eventuali vecchie cartelle personali rimaste nella cartella del codice
vengono copiate una volta sola nella cartella dati. Con `ORCHESTRA_HOME`
quella copia automatica non parte: un'istanza nuova non deve ereditare
le skill personali condivise dalla cartella del codice.

La distinzione non e' cosmetica ed e' percio' nel formato: `origine` e
`prove` stanno nel frontmatter, e chi le legge deve poter dire quanto
vale cid' che sta leggendo. Una skill scaricata dice "questa e' la
metodo di qualcun altro". Una generata dice "questo e' l'ho appena
fatto, e guarda".

SOGLIA E PROPOSTE

Una skill generata nasce solo se la procedura e' riuscita piu' volte
(SOGLIA_RIPETIZIONI, applicata da `apprendimento.osserva`) e non e'
banale. Il motivo e' che l'agente puo' ripetere un comando identico
cento volte senza che ne debba uscire una skill: e' rumore, e rumore
nel prompt costa token e influenza la risposta.

Questa soglia per molto tempo e' stata solo dichiarata: il controllo a
tre (`Candidato.vale`) non lo chiamava nessuno, e il tool generava con
soglia 1 su richiesta esplicita. Nessuno contava le ripetizioni, quindi
nessuna skill nasceva dal lavoro. Ora il conto esiste in
`apprendimento.py`, e alla soglia non si scrive una skill: si scrive
una skill con `stato: proposta`, che NON entra nel prompt finche'
qualcuno non la accetta dal pannello. Su richiesta esplicita ("salva
questa procedura") resta la soglia 1: se l'utente lo chiede, si scrive.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

HERE = os.path.dirname(os.path.abspath(__file__))
# Radice delle skill incluse con il codice. Le cartelle utente
# (`scaricate`, `generate`, `.cestino`) stanno invece nella cartella
# dati dell'istanza: vedi `radice_utente()`.
RADICE = os.environ.get("ORCHESTRA_SKILLS") or os.path.join(
    os.path.dirname(HERE), "skills")
CARTELLA_SCARICATE = "scaricate"
CARTELLA_GENERATE = "generate"
CARTELLA_CESTINO = ".cestino"
CARTELLE_UTENTE = (CARTELLA_SCARICATE, CARTELLA_GENERATE, CARTELLA_CESTINO)
_MARCA_MIGRAZIONE = ".skill_migrati"


def radice_utente() -> str:
    """La radice delle skill personali dell'istanza.

    Contiene `scaricate/`, `generate/` e `.cestino/`. Si legge a ogni
    chiamata, non all'import, cosi' segue `ORCHESTRA_HOME` anche se
    cambia durante un test o un'operazione.
    """
    from .percorsi import cartella_skill_utente

    return cartella_skill_utente()


def _sotto(percorso: str, radice: str) -> bool:
    """True se `percorso` sta dentro `radice`."""
    try:
        p = os.path.normcase(os.path.abspath(percorso))
        r = os.path.normcase(os.path.abspath(radice))
        return os.path.commonpath([p, r]) == r
    except ValueError:
        return False


def _copia_mancanti(src: str, dst: str) -> tuple[bool, bool]:
    """Copia i file di `src` che mancano in `dst`, senza sovrascrivere.

    Restituisce (copiato, errore). Le cartelle vuote vengono ricreate
    comunque, perche' `generate/` vuota e' comunque una cartella da
    portare dall'altra parte.
    """
    copiato = False
    errore = False
    for dirpath, _dirs, files in os.walk(src):
        rel = os.path.relpath(dirpath, src)
        ddir = dst if rel == os.curdir else os.path.join(dst, rel)
        try:
            if not os.path.isdir(ddir):
                os.makedirs(ddir, exist_ok=True)
                copiato = True
        except OSError:
            errore = True
            continue
        for nome in files:
            destinazione = os.path.join(ddir, nome)
            if os.path.exists(destinazione):
                continue
            try:
                shutil.copy2(os.path.join(dirpath, nome), destinazione)
                copiato = True
            except OSError:
                errore = True
    return copiato, errore


def migra_skill_da_vecchio(origine: str | None = None,
                           destinazione: str | None = None) -> list[str]:
    """Copia le vecchie cartelle personali nella cartella dati.

    Al primo avvio dell'installazione normale (senza `ORCHESTRA_HOME`)
    le skill personali (`scaricate`, `generate` e `.cestino`) scritte
    nella cartella del codice vengono copiate nella cartella dati
    dell'istanza, senza cancellare gli originali. I file gia' presenti
    nella destinazione non si sovrascrivono: un import o una generazione
    fatti dopo l'aggiornamento restano quelli.

    La copia automatica (senza percorsi espliciti) non parte quando
    `ORCHESTRA_HOME` e' impostata: quella cartella e' di un'istanza a
    parte e non deve ricevere le skill personali condivise dalla
    cartella del codice, come gia' succede per il `.env`. Una chiamata
    esplicita con `origine` e `destinazione` resta possibile.

    La copia avviene una volta sola, segnata da un file nella cartella
    delle skill dell'istanza. Se qualcosa va storto il segno non viene
    scritto, cosi' il primo avvio successivo riprova i file mancanti.
    Restituisce i nomi delle cartelle in cui ha copiato qualcosa.
    """
    if origine is None and destinazione is None and os.environ.get("ORCHESTRA_HOME"):
        return []
    vecchia = origine or RADICE
    nuova = destinazione or radice_utente()
    if os.path.normcase(os.path.abspath(nuova)) == os.path.normcase(
            os.path.abspath(vecchia)):
        return []
    if os.path.exists(os.path.join(nuova, _MARCA_MIGRAZIONE)):
        return []
    try:
        os.makedirs(nuova, exist_ok=True)
    except OSError:
        return []
    migrati: list[str] = []
    errore = False
    for nome in CARTELLE_UTENTE:
        src = os.path.join(vecchia, nome)
        if not os.path.isdir(src):
            continue
        provato, male = _copia_mancanti(src, os.path.join(nuova, nome))
        if provato:
            migrati.append(nome)
        errore = errore or male
    if not errore:
        try:
            with open(os.path.join(nuova, _MARCA_MIGRAZIONE), "w",
                      encoding="utf-8") as f:
                f.write("skill migrate dalla cartella del codice\n")
        except OSError:
            pass
    return migrati

# Una skill appena generata dal lavoro non entra nel prompt: prima la
# vede chi usa Orchestra e decide. Il modello scrive procedure plausibili
# anche quando ha sbagliato, e una procedura sbagliata nel prompt non e'
# un errore visibile: e' un'istruzione che viene seguita.
STATO_PROPOSTA = "proposta"

# Quante volte una procedura deve riuscire prima di meritare una skill.
# Una volta e' un caso: puo' essere stato un colpo di fortuna, o un
# comando che ha funzionato perche' la cartiga era vuota. Tre volte
# e' una procedura.
SOGLIA_RIPETIZIONI = 3

# Una skill che serve a una riga ("leggi il file") non vale una skill.
# Il corpo sotto questa lunghezza e' rumore con un nome.
#
# La soglia e' bassa perche' una procedura vera sta fra le 300 e le
# 800 parole, e 200 caratteri sono cinque righe: la soglia non deve
# fermare una procedura corta ma vera, solo i comandi isolati. Un
# numero piu' alto faceva rifiutare cose giuste — e il rifiuto
# arrivava con una spiegazione che sembrava un errore di chi ha
# scritto, non di chi ha scritto bene.
LUNGHEZZA_MINIMA = 120

# Quante skill entrano nel prompt. oltre, si sceglie per pertinenza.
MAX_NEL_PROMPT = 24

# Quanti messaggi PRIMA dell'ultimo si guardano per capire di cosa si sta
# parlando. Sei: abbastanza per un compito aperto in due righe, non tanto
# da far rientrare argomenti chiusi mezz'ora fa.
FINESTRA_MESSAGGI = 6

# Quanto di ogni messaggio si guarda. Contano le parole, non il testo: un
# allegato incollato in chat non deve costare una ricerca da megabyte.
TAGLIO_MESSAGGIO = 500

# L'ultimo messaggio si legge piu' a lungo: e' quello su cui si sta
# lavorando adesso, e tagliarlo come gli altri perderebbe le parole del
# compito vero quando il messaggio e' lungo.
TAGLIO_ULTIMO = 2000

_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)
_CAMPO = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$", re.M)


# ------------------------------------------------------------------------
# Il modello
# ------------------------------------------------------------------------


@dataclass
class Skill:
    """Una skill, letta da disco."""

    nome: str
    descrizione: str
    corpo: str
    percorso: str
    categoria: str = ""
    origine: str = "scaricata"      # "scaricata" | "generata"
    prove: list[dict[str, Any]] = field(default_factory=list)
    usata_il: float = 0.0
    volte_usata: int = 0
    # "proposta": generata dal lavoro e non ancora accettata. Non va nel
    # prompt, non si legge con skill_leggi e non si cerca: esiste solo
    # nella lista da approvare.
    proposta: bool = False
    firma: str = ""

    @property
    def con_prove(self) -> bool:
        """Una skill generata senza prove non vale una scritta a mano.

        Il punto e' che "questo funziona" e' un'affermazione. Le prove
        sono i comandi veri, l'output, il file. Chi le legge puo'
        ricontrollare in trenta secondi se la skill regge, e se il
        modello se l'e' inventata si vede subito.
        """
        return bool(self.prove)

    def per_prompt(self) -> str:
        """Le due righe che vanno nel prompt di sistema.

        Niente corpo. E' la differenza fra 20.000 token e 900.
        """
        # Inglese: questa riga la legge il modello, non l'utente. Le
        # descrizioni delle skill sono gia' in inglese (a parte le
        # scaricate da store italiani), e mescolare le due lingue nella
        # stessa riga costringe il modello a un cambio di lingua a meta'
        # frase. I messaggi d'errore e l'interfaccia restano in italiano:
        # quelli li legge una persona.
        segno = "+" if self.origine == "generata" else " "
        riga = f"  {segno} {self.nome}: {self.descrizione}"
        if self.origine == "generata":
            n = len(self.prove)
            riga += (f" [{n} proof(s)] for the details ask: "
                     f"skill_leggi {self.nome}")
        return riga

    def per_uso(self) -> str:
        """Il testo che entra nel contesto quando la skill e' stata scelta.

        Include il corpo per intero e, se ci sono, le prove. Una
        procedura senza le prove che l'hanno generata e' un'affermazione;
        con, e' qualcosa che l'ha appena funzionato.
        """
        # Anche questo testo lo legge il modello, quindi in inglese; i
        # VALORI (obiettivo, comandi, esito) restano come sono stati
        # scritti quando la skill e' nata.
        parti = [f"# Skill: {self.nome}", "", self.corpo]
        if self.prove:
            parti += ["", "## Evidence that this procedure worked", ""]
            for i, p in enumerate(self.prove, 1):
                quando = time.strftime(
                    "%Y-%m-%d %H:%M", time.localtime(p.get("ts", 0)))
                parti.append(f"### Proof {i} - {quando}")
                if p.get("obiettivo"):
                    parti.append(f"Objective: {p['obiettivo']}")
                if p.get("comandi"):
                    parti.append("Commands used:")
                    parti.append("```")
                    for c in p["comandi"]:
                        parti.append(str(c))
                    parti.append("```")
                if p.get("esito"):
                    parti.append(f"Outcome: {p['esito']}")
                parti.append("")
        return "\n".join(parti)


# ------------------------------------------------------------------------
# Lettura e scrittura
# ------------------------------------------------------------------------


def _leggi(path: str) -> tuple[dict[str, str], str]:
    try:
        testo = io.open(path, encoding="utf-8").read()
    except UnicodeDecodeError:
        # Non tutto cid' che si scarica e' in UTF-8. Una skill in
        # cp1252 — che capita, e capita spesso nelle skill vecchie —
        # non puo' far cadere l'indice delle altre 187: l'agente deve
        # poter leggere una descrizione con due caratteri strani.
        #
        # errors="replace" e' la scelta giusta perche' il
        # frontmatter conta piu' del corpo, e un nome con un
        # carattere sbagliato e' comunque piu' utile di niente.
        try:
            testo = io.open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            return {}, ""
    except OSError:
        return {}, ""
    m = _FRONT.match(testo)
    if not m:
        return {}, testo.strip()
    campi: dict[str, str] = {}
    for k, v in _CAMPO.findall(m.group(1)):
        campi[k.strip().lower()] = v.strip().strip('"').strip("'")
    return campi, testo[m.end():].strip()


def _scrivi(path: str, campi: dict[str, str], corpo: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fm = "\n".join(f"{k}: {v}" for k, v in campi.items())
    tmp = path + ".tmp"
    io.open(tmp, "w", encoding="utf-8").write(
        f"---\n{fm}\n---\n\n{corpo}\n")
    os.replace(tmp, path)


def _prove_json(path: str) -> list[dict[str, Any]]:
    j = path + ".prove.json"
    if not os.path.exists(j):
        return []
    try:
        d = json.loads(io.open(j, encoding="utf-8").read())
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _prove_scrivi(path: str, prove: list[dict[str, Any]]) -> None:
    io.open(path + ".prove.json", "w", encoding="utf-8").write(
        json.dumps(prove, ensure_ascii=False, indent=1))


# ------------------------------------------------------------------------
# L'indice
# ------------------------------------------------------------------------


class Indice:
    """Tutte le skill sul disco, indicizzate per nome.

    L'indice si ricostruisce a ogni uso invece di essere tenuto in
    memoria. Il motivo e' che puo' cambiare fuori dal processo: una
    skill scaricata dalla UI, una generata dall'agente in un altro
    turno, una cancellata a mano. Un indice in memoria direbbe cose
    che non sono piu' vere, e la cosa peggiore che puo' fare un indice
    e' mentire su cid' che contiene.
    """

    def __init__(self, radice: str | None = None) -> None:
        if radice is not None:
            # Radice esplicita (test e chiamate legacy): equivalente a
            # prima, con skill utente e incluse nella stessa cartella.
            self.radice = radice
            self.radice_incluse = radice
        else:
            # Le skill personali stanno nella cartella dati dell'istanza;
            # quelle incluse restano nella cartella del codice e fanno da
            # ripiego se le cartelle utente mancano.
            self.radice = radice_utente()
            self.radice_incluse = RADICE
        # L'indice appena creato non ha mai letto niente, e non
        # deve rimandare la prima lettura: si puo' costruire, scrivere
        # una skill e chiedere subito — ed e' esattamente cio' che fa
        # l'agente quando genera. Con la cache armata all'inizio,
        # quello che tornava era un indice vuoto, e il sintomo era
        # "la skill non esiste" invece di "non l'ho ancora cercata".
        self._cache: dict[str, Skill] = {}
        self._leggibile = 0.0

    # -- lettura ---------------------------------------------------------

    def _skill_da_file(self, p: str, dirpath: str, base_categoria: str,
                       origine_default: str) -> tuple[str, Skill]:
        """Costruisce una Skill da uno SKILL.md."""
        campi, corpo = _leggi(p)
        nome = campi.get("name") or os.path.basename(dirpath)
        prove = _prove_json(p)
        if not prove and campi.get("prove"):
            prove = _prove_da_campo(campi["prove"])
        return nome, Skill(
            nome=nome,
            descrizione=campi.get("description", "").strip(),
            corpo=corpo,
            percorso=p,
            # La categoria e' il percorso RELATIVO alla radice
            # delle scaricate, cioe' tutto tranne il nome della
            # skill. Prendere solo il nome della cartella padre
            # perdeva i livelli: uno store con tante skill in tante
            # categorie, e dentro ognuna altre sottocategorie,
            # finiva tutto sotto una sola voce — e allora due
            # skill con lo stesso nome in posti diversi erano
            # indistinguibili. E il nome e' la chiave.
            categoria=campi.get("categoria")
            or os.path.relpath(
                os.path.dirname(dirpath), base_categoria
            ).replace(os.sep, "/"),
            origine=campi.get("origine") or origine_default,
            prove=prove,
            volte_usata=int(campi.get("volte_usata", 0) or 0),
            proposta=(campi.get("stato", "").strip().lower()
                      == STATO_PROPOSTA),
            firma=campi.get("firma", "").strip(),
        )

    def _scorri(self) -> None:
        # 5 secondi: abbastanza per non rileggere 188 file a ogni
        # messaggio, poco perche' una skill scaricata durante la
        # sessione successiva la vedi subito.
        if self._cache and (time.time() - self._leggibile) < 5.0:
            return
        trovate: dict[str, Skill] = {}
        for cartella, origine in ((CARTELLA_SCARICATE, "scaricata"),
                                  (CARTELLA_GENERATE, "generata")):
            radice = os.path.join(self.radice, cartella)
            if not os.path.isdir(radice):
                continue
            for dirpath, dirs, files in os.walk(radice):
                # Stessa regola dell'import: una cartella che
                # comincia per un punto non entra. Se qualcuno
                # rimette a mano una skill in .archive, deve sapere
                # che non la vedra' nel prompt — e lo deve sapere
                # dall'indice, non accorgersene.
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                if "SKILL.md" not in files:
                    continue
                p = os.path.join(dirpath, "SKILL.md")
                nome, skill = self._skill_da_file(
                    p, dirpath, os.path.join(self.radice, cartella),
                    origine)
                trovate[nome] = skill
        # Skill di base: dentro la radice delle incluse, senza
        # sottocartelle. Stessa regola dei punti, e si saltano le
        # cartelle gestite (scaricate/generate) per non indicizzare due
        # volte. Se una skill utente ha lo stesso nome, resta quella:
        # le incluse sono il ripiego, non una copia da sovrapporre.
        try:
            voci = sorted(os.listdir(self.radice_incluse))
        except OSError:
            voci = []
        for voce in voci:
            if voce.startswith(".") or voce in (CARTELLA_SCARICATE,
                                                CARTELLA_GENERATE):
                continue
            p = os.path.join(self.radice_incluse, voce, "SKILL.md")
            if not os.path.isfile(p):
                continue
            nome, skill = self._skill_da_file(
                p, os.path.join(self.radice_incluse, voce),
                self.radice_incluse, "scaricata")
            if nome not in trovate:
                trovate[nome] = skill
        self._cache = trovate
        self._leggibile = time.time()

    def percorso_relativo(self, percorso: str) -> str:
        """Il percorso di una skill rispetto alla radice che la contiene.

        Le skill personali stanno nella cartella dati, le incluse in
        quella del codice: si sceglie la radice che contiene davvero il
        file, cosi' il payload del pannello resta relativo e non espone
        ne' percorsi assoluti ne' `..`.
        """
        for base in (self.radice, self.radice_incluse):
            if _sotto(percorso, base):
                return os.path.relpath(percorso, base).replace(os.sep, "/")
        return os.path.basename(percorso)

    def e_utente(self, percorso: str) -> bool:
        """True se la skill sta nella radice utente dell'istanza."""
        return _sotto(percorso, self.radice)

    def _invalida(self) -> None:
        self._leggibile = 0.0

    # -- interrogazioni --------------------------------------------------

    def attive(self) -> list[Skill]:
        """Le skill che l'agente puo' davvero usare.

        Le proposte sono escluse: sono scritte, ma nessuno le ha ancora
        accettate. Tenerle fuori da qui e' l'unico modo perche' una
        proposta non finisca nel prompt per il solo fatto di esistere.
        """
        return [s for s in self.tutte() if not s.proposta]

    def tutte(self) -> list[Skill]:
        self._scorri()
        return sorted(self._cache.values(), key=lambda s: s.nome)

    def per_origine(self, origine: str) -> list[Skill]:
        return [s for s in self.tutte() if s.origine == origine]

    def get(self, nome: str) -> Skill | None:
        self._scorri()
        return self._cache.get(nome)

    def nomi(self) -> list[str]:
        return [s.nome for s in self.tutte()]

    def cerca(self, parole: Iterable[str], limite: int = 6,
              recenti: Iterable[str] = ()) -> list[Skill]:
        """Per pertinenza, sul nome e sulla descrizione.

        Deliberatamente povera: nessun embedding, nessun vettore. Un
        indice lessicale con 200 skill non ha bisogno di altro, e una
        ricerca semantica che sbaglia di poco e' peggio di una che
        sbaglia in modo leggibile — perche' non sai quando fidarti.

        `parole` sono quelle dell'ULTIMO messaggio, `recenti` quelle dei
        messaggi prima, e valgono un terzo: il compito non sta sempre in
        una riga. "E adesso?" dopo "mi servono le tabelle del pdf" da solo
        non contiene nessuna parola utile, e la skill giusta restava fuori
        dal prompt finche' l'utente non la nominava. Di qui i pesi: nome
        dell'ultimo 6, testo dell'ultimo 3, nome recente 2, testo recente 1
        — cosi' una parola vecchia non scavalca mai quella di adesso.
        """
        ultime = _parole(parole)
        prima = _parole(recenti)
        if not ultime and not prima:
            return []
        punteggi: list[tuple[int, Skill]] = []
        for s in self.attive():
            nome = s.nome.lower()
            testo = (s.nome + " " + s.descrizione).lower()
            p = 0
            for w in ultime:
                if w in nome:
                    p += 6          # il nome e' il segnale piu' forte
                elif w in testo:
                    p += 3
            for w in prima:
                if w in nome:
                    p += 2
                elif w in testo:
                    p += 1
            if p:
                punteggi.append((p, s))
        punteggi.sort(key=lambda x: (-x[0], x[1].nome))
        return [s for _p, s in punteggi[:limite]]

    # -- prompt ----------------------------------------------------------

    def prompt(self, contesto: str = "", limite: int = MAX_NEL_PROMPT,
               recenti: Iterable[str] = ()) -> str:
        """Le due righe per skill, scelte per pertinenza.

        Il prompt completo e' quello che finisce nel messaggio di
        sistema, e li' il posto e' conteso: se le skill lo riempiono,
        le istruzioni dell'agente passano in secondo ordine. Per
        questo il limite e' uno e non si alza.

        `recenti` sono i messaggi prima dell'ultimo: servono a capire di
        cosa si sta parlando quando l'ultimo da solo non lo dice. Nel
        prompt entrano comunque solo nomi e descrizioni delle skill: il
        corpo resta fuori.
        """
        attive = self.attive()
        if not attive:
            return ""
        # `recenti` sono MESSAGGI, non parole: a `cerca` servono parole,
        # come per l'ultimo messaggio. Passare le frasi intere faceva
        # cercare "mi servono le tabelle del pdf" come una parola sola,
        # che non compare in nessuna descrizione: la finestra c'era e non
        # trovava niente.
        recenti = " ".join(str(t) for t in recenti).split()
        scelte = (self.cerca(contesto.split(), limite=limite, recenti=recenti)
                  if contesto or recenti else [])
        if len(scelte) < limite and not contesto and not recenti:
            # Solo SENZA contesto si completa con quante sono. Con un
            # contesto, completare con le prime rimaste e' il contrario
            # di cio' che serve: 40 skill "skill-NN" entrerebbero tutte,
            # perche' non hanno parole in comune col compito, e
            # finirebbero nel prompt accanto a quella che serve davvero.
            # L'agente le vede, le legge come pertinenti, e chiede
            # perche' gli serve un estrattore PDF e gli viene
            # risposto "compila apk".
            gia = {s.nome for s in scelte}
            for s in attive:
                if s.nome not in gia:
                    scelte.append(s)
                    gia.add(s.nome)
                if len(scelte) >= limite:
                    break
        righe = [s.per_prompt() for s in scelte[:limite]]
        # In inglese perche' e' un blocco che il modello legge per
        # decidere se leggere una skill: sta accanto alle descrizioni,
        # che sono in inglese, e un'istruzione in italiano in mezzo a
        # quelle righe e' la cosa che il modello salta.
        return (
            f"\n## Available skills ({len(attive)} in total, "
            f"the ones below are the closest to what you were asked)\n"
            "A skill is a procedure already written down. If your task is "
            "close to one, read it BEFORE improvising:\n"
            "  skill_leggi <name>  brings the procedure into the context\n"
            "  skill_cerca <words> searches all of them\n"
            "Asking costs one message. Improvising costs a wrong "
            "intervention you have to undo.\n"
            + "\n".join(righe)
        )

    # -- uso -------------------------------------------------------------

    def segna_usata(self, nome: str) -> None:
        s = self.get(nome)
        if not s:
            return
        s.volte_usata += 1
        s.usata_il = time.time()
        campi, corpo = _leggi(s.percorso)
        campi["name"] = s.nome
        campi["description"] = s.descrizione
        campi["volte_usata"] = str(s.volte_usata)
        _scrivi(s.percorso, campi, corpo)
        self._invalida()

    # -- import ----------------------------------------------------------

    def importa(self, sorgente: str, categoria: str = "",
                origine: str = "scaricata") -> tuple[int, list[str]]:
        """Porta skill da uno store esterno (cartella locale o URL git).

        Se `sorgente` e' un URL (http/https/git@), clona il repository
        in una cartella temporanea, importa da li', e rimuove il clone.
        Restituisce (quante, nomi). In caso di errore di clone,
        restituisce (0, [messaggio]).
        """
        temp: str | None = None
        if _e_url(sorgente):
            temp = tempfile.mkdtemp(prefix="skill-store-")
            ok, msg = _clona_repo(sorgente, temp)
            if not ok:
                shutil.rmtree(temp, ignore_errors=True)
                return 0, [msg]
            sorgente = temp
        try:
            return self._importa_cartella(sorgente, categoria, origine)
        finally:
            if temp:
                shutil.rmtree(temp, ignore_errors=True)

    def _importa_cartella(self, sorgente: str, categoria: str = "",
                          origine: str = "scaricata") -> tuple[int, list[str]]:
        """Porta skill da una cartella locale (implementazione).

        Copia la cartella intera, non solo SKILL.md.
        """
        if not os.path.isdir(sorgente):
            return 0, []
        dentro: list[str] = []
        n = 0
        scartate: list[str] = []
        for dirpath, dirs, files in os.walk(sorgente):
            # Una cartella che inizia per un punto e' nascosta per
            # convenzione, e in uno store ".archive" significa
            # "messo via apposta". Importarlo comunque porta dentro
            # roba che qualcuno ha deciso di non usare piu' — e da
            # tante skill, con meta' del prompt speso su nomi che
            # nessuno aprira'.
            #
            # Non e' una deduplica e' una distinzione: una skill
            # archiviata puo' essere proprio quella giusta, e in quel
            # caso la cerchi tu. Quello che non si fa e' metterla nel
            # prompt senza che nessuno l'abbia chiesta.
            nascoste = [d for d in dirs if d.startswith(".")]
            for h in nascoste:
                scartate.append(h)
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            if any(part.startswith(".") for part in
                   os.path.relpath(dirpath, sorgente).split(os.sep)):
                continue
            if "SKILL.md" not in files:
                continue
            nome = os.path.basename(dirpath)
            # La categoria e' il PRIMO livello dentro lo store, non il
            # nome della cartella che contiene lo store. Con una
            # sottocategoria annidata, il parametro `categoria` deve
            # comunque andare davanti: se lo store e' gia' diviso in
            # categorie (creative/, devops/), rigenerarle dal nome
            # della singola cartella perdeva quell'informazione e
            # battezzava tutto "estratte".
            sottocat = os.path.relpath(dirpath, sorgente)
            parti = [p for p in sottocat.split(os.sep)[:-1] if p not in (".",)]
            if categoria:
                parti.insert(0, categoria)
            elif not parti:
                parti = ["generale"]
            dest = os.path.join(self.radice, CARTELLA_SCARICATE, *parti, nome)
            if os.path.isdir(dest):
                shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(dirpath, dest, dirs_exist_ok=True)
            # Le prove non sopravvivono a un reimport: quelle
            # scaricate non ne hanno mai avute, e coprire un file
            # .prove.json dalla versione precedente lascerebbe prove
            # di una procedura che non e' piu' quella.
            for extra in os.listdir(dest):
                if extra.endswith(".prove.json"):
                    os.remove(os.path.join(dest, extra))
            # Il frontmatter ricorda la categoria. Senza, rimettere una
            # skill dal cestino la piazzava sotto "generale": la copia
            # nel cestino ha la stessa posizione della copia attiva, e
            # la categoria si ricava dal percorso — ma in .cestino quel
            # percorso e' fatto di timestamp e non dice piu' nulla.
            p_copia = os.path.join(dest, "SKILL.md")
            campi, corpo = _leggi(p_copia)
            campi["name"] = nome
            if not campi.get("categoria"):
                campi["categoria"] = "/".join(parti)
            campi.setdefault("origine", "scaricata")
            _scrivi(p_copia, campi, corpo)
            n += 1
            dentro.append(nome)
        if n:
            self._invalida()
        return n, dentro


def _prove_da_campo(testo: str) -> list[dict[str, Any]]:
    """Prove nel corpo del frontmatter.

    Il JSON inline serve a chi scrive a mano. Con 188 skill importate
    e poi modificate, pero', finisce in una riga sola e illeggibile.
    Per questo accetta entrambe: un file accanto, che e' il modo
    normale, o il campo nel frontmatter, che e' per l'uso singolo.
    """
    try:
        d = json.loads(testo)
        return d if isinstance(d, list) else []
    except (ValueError, TypeError):
        return []


# ------------------------------------------------------------------------
# Generazione
# ------------------------------------------------------------------------


@dataclass
class Candidato:
    """Una procedura che potrebbe diventare skill, e perche' forse no."""

    nome: str
    descrizione: str
    corpo: str
    prove: list[dict[str, Any]] = field(default_factory=list)
    motivo_rifiuto: str = ""

    @property
    def vale(self) -> bool:
        if len(self.prove) < SOGLIA_RIPETIZIONI:
            return False
        if len(self.corpo) < LUNGHEZZA_MINIMA:
            return False
        return bool(self.nome.strip())


def valuta_candidato(c: Candidato, soglia: int = SOGLIA_RIPETIZIONI) -> tuple[bool, str]:
    """Il giudizio, e la ragione.

    La ragione serve perche' "no" senza spiegazione e' indistinguibile
    da un bug: se il 90% delle procedure non genera skill, l'utente
    pensa che il meccanismo sia rotto invece che severo.
    """
    if len(c.prove) < soglia:
        if soglia <= 1:
            # Con la soglia a uno il vecchio messaggio ("0/1 prove: si
            # aspetta che riunisca prima") non voleva dire niente: non
            # c'e' niente da riunire, manca la prova.
            return False, "nessuna prova: servono i comandi eseguiti e " \
                          "il loro esito"
        return False, (f"{len(c.prove)}/{soglia} prove: si aspetta che "
                       f"riunisca prima")
    if len(c.corpo) < LUNGHEZZA_MINIMA:
        return False, (f"corpo troppo corto ({len(c.corpo)} caratteri, "
                       f"minimo {LUNGHEZZA_MINIMA}): e' un comando, "
                       f"non una procedura")
    if not c.nome.strip():
        return False, "senza nome"
    return True, f"{len(c.prove)} prove"


def salva_generata(indice: Indice, c: Candidato, *,
                   stato: str = "", firma: str = "") -> str:
    """Scrive la skill generata e il suo file di prove.

    Il nome viene ripulito: un nome di file che siamo noi a scrivere
    e' una porta che siamo noi ad aprire. Una skill il cui nome e'
    "../avvia" potrebbe uscire dalla cartella al primo shutil.

    `stato` esiste per una ragione sola: una procedura generata dal
    lavoro non deve entrare nel prompt prima che qualcuno l'abbia
    guardata. Con `stato=proposta` la skill e' scritta, ha le sue prove,
    e resta invisibile all'agente finche' non viene accettata.
    """
    nome = _nome_sicuro(c.nome)
    p = os.path.join(indice.radice, CARTELLA_GENERATE, nome, "SKILL.md")
    campi = {
        "name": nome,
        "description": c.descrizione.strip() or "Procedura appresa.",
        "categoria": "generata",
        "origine": "generata",
        "generata_il": time.strftime("%Y-%m-%d %H:%M"),
        "prove": str(len(c.prove)),
    }
    if stato:
        campi["stato"] = stato
    if firma:
        # La firma lega la skill alla sequenza di comandi che l'ha
        # prodotta: serve a non riproporre la stessa procedura ogni
        # tre turni, e a sapere dopo quante ripetizioni e' nata.
        campi["firma"] = firma
    _scrivi(p, campi, c.corpo)
    _prove_scrivi(p, c.prove)
    indice._invalida()
    return p


def conferma(indice: Indice, nome: str) -> tuple[bool, str]:
    """Accetta una proposta: da qui in poi entra nel prompt.

    Il frontmatter si riscrive senza `stato` — la skill diventa una
    skill come le altre — e si annota quando e' stata accettata. Non si
    tocca il corpo: quello che hai letto e' quello che entra nel prompt.
    """
    s = indice.get(nome)
    if not s:
        return False, f"nessuna skill chiamata {nome!r}"
    if not s.proposta:
        return False, f"{nome} non e' una proposta"
    campi, corpo = _leggi(s.percorso)
    campi.pop("stato", None)
    campi["accettata_il"] = time.strftime("%Y-%m-%d %H:%M")
    _scrivi(s.percorso, campi, corpo)
    indice._invalida()
    return True, f"{nome} accettata"


_NOME_SPORCO = re.compile(r"[^A-Za-z0-9._-]+")


def _e_url(sorgente: str) -> bool:
    s = (sorgente or "").strip().lower()
    return (s.startswith("http://") or s.startswith("https://")
            or s.startswith("git@") or s.startswith("ssh://"))


def _clona_repo(url: str, dest: str) -> tuple[bool, str]:
    """Clona un repository git in `dest`. Shallow, senza prompt.

    Restituisce (ok, messaggio). `git` deve essere nel PATH: se non
    c'e', l'errore viene riportato invece di far cadere l'import.
    """
    try:
        r = subprocess.run(
            ["git", "clone", "--depth", "1", url.strip(), dest],
            capture_output=True, text=True, timeout=120,
        )
    except FileNotFoundError:
        return False, "git non trovato nel PATH"
    except subprocess.TimeoutExpired:
        return False, "clone scaduto (timeout 120s)"
    if r.returncode != 0:
        err = (r.stderr or r.stdout or "").strip()
        return False, f"clone fallito: {err[:300]}"
    return True, "ok"


def _nome_sicuro(nome: str) -> str:
    """Un nome che puo' stare in una cartella, e nient'altro."""
    s = _NOME_SPORCO.sub("-", (nome or "").strip()).strip("-._")
    s = s[:80]
    # ".." dentro un nome non puo' salire, ma ".." da solo e' la
    # cartella sopra: si toglie, perche' il costo e' zero.
    while ".." in s:
        s = s.replace("..", ".")
    return s or "skill"


# ------------------------------------------------------------------------
# Il contesto di una ricerca
# ------------------------------------------------------------------------


def _parole(valori: Iterable[str]) -> list[str]:
    """Le parole che vale la pena cercare: minuscole, lunghe, ognuna UNA volta.

    Una e due lettere compaiono dentro qualunque descrizione, quindi non
    distinguono niente: cercarle farebbe entrare tutte le skill.

    I doppioni nemmeno: le parole si sommano, quindi "pdf" detto in quattro
    messaggi pesava quattro volte e poteva scavalcare quello che l'utente
    sta chiedendo adesso. Il peso deve venire dalla pertinenza, non da
    quante volte una parola e' stata ripetuta.
    """
    return list(dict.fromkeys(
        w for w in (str(v).lower() for v in valori if v) if len(w) > 2))


def contesto_dai_messaggi(messaggi: Iterable[Any]) -> tuple[str, list[str]]:
    """(ultimo messaggio dell'utente, i precedenti della finestra).

    Perche' una finestra e non l'ultimo: il compito non sta sempre in una
    riga. "E adesso?" dopo "mi servono le tabelle del pdf" da solo non dice
    niente, e con l'ultimo messaggio soltanto la skill giusta resta fuori
    dal prompt finche' l'utente non la nomina — che e' il modo migliore per
    non trovarla mai.

    Solo i messaggi dell'UTENTE: quello che ha chiesto l'assistente non e'
    un compito, e leggerlo farebbe cercare skill per i suoi stessi piani.
    """
    testi = [str(m.content or "") for m in messaggi
             if getattr(m, "role", "") == "user" and m.content]
    if not testi:
        return "", []
    ultimo = testi[-1][:TAGLIO_ULTIMO]
    recenti = [t[:TAGLIO_MESSAGGIO] for t in testi[-(FINESTRA_MESSAGGI + 1):-1]]
    return ultimo, recenti
