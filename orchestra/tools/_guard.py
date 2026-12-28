"""Le guardie condivise da tutti i tool.

Stavano in `tools.py` miste ai tool, e per questo non si potevano usare
da un tool senza importare anche i tool. Ora stanno qui, da sole.

C'e' il confine del root (`_safe_path`, `_percorso_fuori`,
`_check_shell_access`), il gate dei permessi impostato dalla web UI, e
le cose di shell (ambiente scrubbed, uccisione dell'albero, ricerca di
una shell POSIX).

Il modello non è un confine di sicurezza: queste funzioni leggono i
propri limiti invece di fidarsi che il modello faccia la cosa giusta.
"""

from __future__ import annotations

import os
import signal as _signal
import subprocess
import threading
from pathlib import Path
from typing import Any


# --------------------------------------------------------------------------
# Il root


# confini: il modello non può leggere fuori da qui, per quanto chieda.
#
# La radice si valuta A OGNI CHIAMATA, non all'import: il benchmark cambia
# la root per ogni task, e soprattutto calcolarla all'import leggerebbe la
# cartella dati (e potrebbe rifiutare un ORCHESTRA_HOME vietato) prima che
# qualcuno usi davvero dei dati. Il rifiuto deve arrivare al primo uso,
# non durante `import orchestra`.
def _root() -> Path:
    """La cartella di lavoro di ADESSO.

    Tre livelli, in quest'ordine:

    1. La root del progetto attivo, se il thread ne ha una. Il
       progetto e' per sessione, e la sessione gira in un thread suo:
       e' il thread che sa in quale cartella si sta lavorando, e la
       root sta in un `threading.local` per questo. Senza, due
       sessioni aperte su due progetti diversi scriverebbero l'una
       nella cartella dell'altra — e il confine di sicurezza
       punterebbe al posto sbagliato.

    2. ORCHESTRA_ROOT, se l'ambiente lo dice. E' la radice del
       benchmark, che cambia a ogni task, e la radice esplicita della CLI.

    3. La cartella di lavoro stabile nella cartella dati
       (`<cartella dati>/lavoro`), mai la cartella di installazione.

    Il primo livello vince perche' e' il piu' specifico: chi ha
    chiesto di lavorare in un progetto ha detto dove, e un progetto
    dentro un benchmark e' un caso che non si da' (il benchmark non
    registra progetti).
    """
    try:
        from .. import progetti as _pr
        specifica = _pr._root_sessione()
    except Exception:  # noqa: BLE001
        specifica = ""
    if specifica:
        try:
            return Path(specifica).resolve()
        except Exception:  # noqa: BLE001
            pass
    esplicita = (os.environ.get("ORCHESTRA_ROOT") or "").strip()
    if esplicita:
        return Path(esplicita).resolve()
    from ..dati import cartella_lavoro

    return Path(cartella_lavoro()).resolve()


def __getattr__(name: str) -> Any:
    """Compatibilita' per il vecchio attributo `ROOT`: lo calcola solo se letto."""
    if name == "ROOT":
        return _root()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# Il gate dei permessi, impostato dalla web UI all'avvio. None in CLI e
# benchmark: senza nessuno a cui chiedere, la risposta e' negare.
_GATE: Any = None


def set_permission_gate(gate: Any) -> None:
    global _GATE
    _GATE = gate


def _gate() -> Any:
    return _GATE


# File e cartelle che restano vietati ANCHE dentro la root.
#
# Il confine "dentro/fuori" non basta: `.env`, `.ssh`, `id_rsa` stanno
# quasi sempre DENTRO il progetto su cui si lavora, ed erano leggibili
# con `read_file(".env")` mentre la shell li bloccava gia'. Un controllo
# che vale per un tool e non per l'altro non e' un controllo, e' una
# porta girevole: si passa dal tool che non lo applica.
#
# I template di `.env` sono ammessi (non contengono segreti, e leggerli
# serve a sapere quali chiavi scrivere). Tutto il resto di `.env*` no:
# `.env.local`, `.env.production` e `.env.bak` contengono le stesse chiavi.
_CARTELLE_SEGRETE = {".ssh", ".aws", ".gnupg", ".docker", ".config/orchestra"}
_NOMI_SEGRETI = {
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
    "id_ecdsa_sk", "id_ed25519_sk",
    ".netrc", ".npmrc", ".git-credentials", "credentials", "win.ini",
}
_ENV_MODELLI = {
    ".env.example", ".env.sample", ".env.template", ".env.dist",
    ".env.defaults",
}


def _motivo_sensibile(p: Path) -> str:
    """Perche' questo percorso e' protetto, o stringa vuota.

    Si guardano i NOMI, non i prefissi assoluti: un `.env` in un progetto
    e' lo stesso file di un `.env` nella home, e il tool non deve poterlo
    leggere solo perche' il progetto e' la cartella di lavoro.

    `.git/config` e' in elenco perche' i remote possono contenere un token
    nell'URL (`https://token@github.com/...`), ed era gia' protetto nella
    shell: qui si applica la stessa regola ai tool file.
    """
    nome = p.name.lower()
    if nome.startswith(".env") and nome not in _ENV_MODELLI:
        return nome
    if nome in _NOMI_SEGRETI:
        return nome
    for parte in p.parts[:-1]:
        if parte.lower().replace("\\", "/") in _CARTELLE_SEGRETE:
            return parte
    try:
        rel = p.relative_to(_root()).as_posix().lower()
    except Exception:  # noqa: BLE001
        rel = ""
    if rel == ".git/config" or rel.endswith("/.git/config"):
        return ".git/config"
    return ""


def _safe_path(rel: str, azione: str = "leggere") -> Path:
    """Risolve un path, dentro la root per default, fuori solo se autorizzato.

    Legge la root al momento della chiamata, non quella congelata
    all'import: vedi `_root()`. Il benchmark cambia la root a ogni task.

    Fuori dalla root non e' un errore: e' una domanda. Se c'e' qualcuno
    in grado di rispondere — la web UI — gli si chiede, e la risposta
    vale per questa volta, per la sessione, o per mai. Se non c'e'
    nessuno (CLI, benchmark) si nega, perche' il default sicuro e'
    negare e non tirare a indovinare.

    I file di credenziali sono negati PRIMA della domanda: non sono una
    scelta che l'utente puo' concedere per sbaglio in un riquadro, e il
    messaggio deve dirlo invece di far credere che basti riprovare. Il
    controllo vale anche FUORI dalla root e anche quando il gate ha
    concesso il percorso: un consenso sul percorso non e' un consenso su
    un segreto che ci sta dentro.

    `azione` e' quella che il tool sta davvero facendo ("leggere",
    "scrivere", "eseguire"): il gate la usa nella chiave del permesso,
    cosi' un consenso di lettura non autorizza la scrittura.
    """
    root = _root()
    p = (root / rel).resolve()

    gate = _gate()
    motivo = _motivo_sensibile(p)
    if not motivo and gate is not None:
        # Anche il gate ha la sua lista di percorsi di sistema. Si
        # consulta qui, prima della domanda, perche' un consenso sul
        # percorso non deve poter scavalcare un divieto che vale sempre.
        try:
            motivo = gate.percorso_sensibile(p)
        except Exception:  # noqa: BLE001
            motivo = ""
    if motivo:
        raise PermissionError(
            f"percorso protetto ({motivo}): {rel}. I file di "
            f"credenziali non si leggono ne' si scrivono con gli "
            f"strumenti, nemmeno dentro la cartella di lavoro. Se "
            f"serve davvero, aprilo fuori dall'agente: qui la risposta "
            f"e' no, e riprovare non cambia niente."
        )

    dentro = _dentro_root(str(p))
    if dentro:
        return p

    if gate is None:
        raise ValueError(f"path fuori dal root consentito: {rel}")
    if gate.chiedi_all_utente(str(p), azione, f"{rel} → {p}"):
        return p
    raise PermissionError(
        f"accesso fuori dalla cartella di lavoro non autorizzato: {p}. "
        f"La cartella di lavoro è {root}."
    )


# --------------------------------------------------------------------------
# I subprocessi


def _sandbox_env() -> dict[str, str]:
    """Ambiente scrubbed per i processi figli.

    Non passiamo mai le credenziali del processo padre (chiavi API, token,
    secret) ai subprocessi: un `printenv`, un `python -c 'import os;
    print(...)'` o un child process compromesso potrebbe leggerle. Lasciamo
    PATH, temporanee, locale: senza questi la shell non parte.
    """
    keep_prefixes = ("PATH", "HOME", "USERPROFILE", "TMP", "TEMP", "LANG",
                     "LC_", "SYSTEMROOT", "COMSPEC", "WINDIR", "TERM",
                     "ORCHESTRA_ROOT")
    out: dict[str, str] = {}
    for key, val in os.environ.items():
        upper = key.upper()
        sensitive = any(tok in upper for tok in
                        ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASS", "AUTH",
                         "CREDENTIAL", "DATABASE", "DSN"))
        if sensitive:
            continue
        if upper.startswith(keep_prefixes) or upper in {"USER", "LOGNAME",
                                                        "SHELL", "PWD"}:
            out[key] = val
    # Fallback minimale se non c'e' PATH.
    if "PATH" not in out and "Path" not in out:
        path = os.environ.get("PATH", "")
        if path:
            out["PATH"] = path
    return out


def _kill_tree(pid: int) -> None:
    """Termina il processo e tutti i figli.

    subprocess.run con timeout uccide solo il processo principale; i
    figli (server avviati dal comando, make ricorsivi) restano zombie.
    Qui chiudiamo tutto l'albero, anche se non possiamo sempre farlo con
    garanzie a livello OS (serve il sandbox di processo vero per quello).
    """
    try:
        if os.name == "nt":
            # Un processo sandbox si chiude dal suo oggetto PopenAC, che
            # sa dell'AppContainer e dell'albero; altrimenti taskkill.
            try:
                from .. import sandbox as _sandbox
                if _sandbox.uccidi_pid(pid):
                    return
            except Exception:  # noqa: S110, BLE001  # il sandbox puo' non essere caricato
                pass
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        else:
            try:
                os.killpg(pid, _signal.SIGKILL)
            except ProcessLookupError:
                pass
    except Exception:  # noqa: BLE001
        try:
            os.kill(pid, _signal.SIGKILL)
        except Exception:
            pass


# --------------------------------------------------------------------------
# I sottoprocessi attivi, per annullare davvero
#
# `request_cancel()` fermava il turno al prossimo controllo, ma il
# controllo arriva quando il tool ritorna: un `npm install` o un
# `sleep 300` restava vivo per tutta la sua durata, e l'utente vedeva
# "annullato" mentre il processo continuava a scrivere sul disco. Qui il
# processo viene registrato appena parte, e chi annulla lo trova per
# ucciderlo.
#
# La chiave e' il thread: una sessione esegue il turno in un thread suo,
# quindi annullare una sessione non ammazza i comandi di un'altra.
_PROC_LOCK = threading.Lock()
_PROC: dict[int, set] = {}


def registra_processo(proc: Any) -> None:
    """Segna un processo come "in corso per questo thread"."""
    with _PROC_LOCK:
        _PROC.setdefault(threading.get_ident(), set()).add(proc)


def dimentica_processo(proc: Any) -> None:
    """Toglie il processo dal registro: e' finito da solo."""
    with _PROC_LOCK:
        vivi = _PROC.get(threading.get_ident())
        if not vivi:
            return
        vivi.discard(proc)
        if not vivi:
            _PROC.pop(threading.get_ident(), None)


def termina_processi(ident: int | None = None) -> int:
    """Uccide gli alberi dei processi del thread indicato.

    Torna quanti ne ha fermati. `ident=None` vale per il thread
    corrente; la sessione passa l'ident del thread che esegue il turno.
    """
    chiave = threading.get_ident() if ident is None else ident
    with _PROC_LOCK:
        proc_list = list(_PROC.pop(chiave, ()))
    for proc in proc_list:
        # Il segno serve a `run_shell`: senza, l'output parziale di un
        # comando ucciso sembra un comando finito con exit 1.
        try:
            proc._orchestra_interrotto = True
        except Exception:  # noqa: BLE001
            pass
        try:
            _kill_tree(proc.pid)
        except Exception:  # noqa: BLE001
            pass
    return len(proc_list)


# --------------------------------------------------------------------------
# Il controllo della shell


# Percorsi che non hanno senso dentro un progetto e che ci riportano fuori
# dal root (o che tentano di aggirarlo). Match conservative: pochi falsi
# positivi sono preferibili a lasciare passare una lettura.
_SUSPICIOUS = (
    r"\.env",
    r"id_rsa",
    r"\.ssh",
    r"\.aws",
    r"\.gnupg",
    r"credentials",
    r"\.git/config",
    r"\.npmrc",
    r"\.netrc",
    r"\.git-credentials",
    r"win\.ini",
    r"system32",
    r"/etc/",
    r"sam\b",
    r"\.config/orchestra",
)


def _dentro_root(candidato: str) -> bool:
    """Il percorso e' dentro la root? Vale anche per i path assoluti.

    Serve perche' un path assoluto NON e' fuori per definizione: puo'
    essere dentro la root, e in quel caso e' il posto di lavoro. La
    domanda "esce dalla root" ha una risposta sola per ogni path, e va
    fatta guardando il path — non dedotta dal fatto che e' assoluto.

    Il confronto e' su stringhe risolte, come in `_safe_path`: con
    `startswith` secco, `D:\\orchestra2` passerebbe per dentro
    `D:\\orchestra`. Il separatore finale evita quello.

    La normalizzazione e' UGUALE per le due stringhe, e su Windows
    tiene conto delle maiuscole: `D:\\Orchestra` e `d:\\orchestra` sono
    la stessa cartella, e confrontarle diversamente darebbe "fuori" per
    un path che e' dentro — cioe' la domanda di permesso sul file che
    l'agente sta aprendo.
    """
    try:
        p = Path(candidato)
        if not p.is_absolute():
            return False
        root = str(_root())
        dentro = str(p.resolve())
        if os.name == "nt":
            root = root.lower()
            dentro = dentro.lower()
        root = root.rstrip("\\/")
        return dentro == root or dentro.startswith(root + os.sep)
    except Exception:  # noqa: BLE001
        return False


def _espandi_variabili(command: str) -> str:
    """Espande le variabili che la shell userebbe come PERCORSO.

    `$HOME/Documenti` e `%USERPROFILE%\\Documenti` sono la stessa cosa di
    un percorso assoluto, ma per un controllo che legge la stringa non lo
    sono. Qui si sostituiscono solo quando la variabile e' seguita da un
    separatore: `echo $HOME` resta `echo $HOME` (stampa una variabile, non
    legge un file), mentre `cat $HOME/Documenti/segreti.txt` diventa un
    percorso assoluto e viene fermato.

    Resta un'approssimazione: non e' un parser della shell, e un percorso
    costruito da un programma (`python -c`) non passa da qui.
    """
    import re

    def _sostituisci(m):
        nome = m.group(1) or m.group(2)
        return os.environ.get(nome, m.group(0))

    out = re.sub(r"\$env:([A-Za-z_][A-Za-z0-9_]*)(?=[\\/])",
                 _sostituisci, command, flags=re.IGNORECASE)
    out = re.sub(r"%([A-Za-z_][A-Za-z0-9_]*)%(?=[\\/])",
                 _sostituisci, out)
    out = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}?"
                 r"(?=[\\/])|\$([A-Za-z_][A-Za-z0-9_]*)(?=[\\/])",
                 _sostituisci, out)
    return out


def _intervalli_heredoc(command: str) -> list[tuple[int, int]]:
    """Le zone del comando che sono CORPO di un heredoc (`<<EOF ... EOF`).

    Dentro un heredoc non c'e' shell: c'e' il contenuto di un file o lo
    stdin di un programma. Prendere per percorso una stringa come
    `</iframe>` dentro uno script Python faceva chiedere il permesso per
    `/iframe`, un file che non esiste: una domanda che l'utente non sa
    leggere. Li' si segnala solo cio' che esiste davvero sul disco.
    """
    import re

    zone: list[tuple[int, int]] = []
    for m in re.finditer(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1", command):
        marcatore = m.group(2)
        inizio = command.find("\n", m.end())
        if inizio < 0:
            continue
        pos = inizio + 1
        fine = len(command)
        while pos < len(command):
            a_capo = command.find("\n", pos)
            riga = command[pos:] if a_capo < 0 else command[pos:a_capo]
            if riga.strip() == marcatore:
                fine = pos
                break
            if a_capo < 0:
                break
            pos = a_capo + 1
        zone.append((inizio, fine))
    return zone


def _percorsi_fuori(command: str) -> list[str]:
    """TUTTI i percorsi esterni che il comando nomina, non solo il primo.

    `_percorso_fuori` si fermava al primo: un comando come
    `cp /tmp/a /tmp/b` faceva autorizzare `/tmp/a` e poi eseguiva anche
    `/tmp/b`. La domanda e' una sola, ma il consenso deve coprire ogni
    percorso che il comando tocca. Questa funzione e' la stessa ricerca,
    senza il `return` anticipato, e mantiene l'ordine in cui i percorsi
    compaiono.
    """
    import re

    command = _espandi_variabili(command)
    low = command.lower()
    fuori: list[str] = []
    visti: set[str] = set()
    zone_heredoc = _intervalli_heredoc(command)

    def in_heredoc(pos: int) -> bool:
        return any(a <= pos < b for a, b in zone_heredoc)

    def aggiungi(candidato: str, pos: int | None = None) -> None:
        candidato = (candidato or "").strip().rstrip("/\\")
        if not candidato or _dentro_root(candidato):
            return
        # Dentro un heredoc c'e' testo, non comandi: si segnala solo un
        # percorso che esiste davvero. Altrimenti si chiede il permesso per
        # una parola che somiglia a un percorso (`</iframe>`).
        if pos is not None and in_heredoc(pos):
            try:
                if not os.path.exists(candidato):
                    return
            except OSError:
                return
        chiave = os.path.normcase(os.path.abspath(candidato))
        if chiave in visti:
            return
        visti.add(chiave)
        fuori.append(candidato)

    def come_windows(s: str) -> str:
        # /c/Users/... -> C:\Users\... (stile msys/git-bash)
        m2 = re.match(r"^/([a-z])/(.*)$", s)
        if m2 and os.name == "nt":
            resto = m2.group(2).replace("/", "\\")
            return (f"{m2.group(1).upper()}:\\{resto}"
                    if resto else f"{m2.group(1).upper()}:\\")
        return s

    # 1) drive msys: /c/Users/...
    intervalli: list[tuple[int, int]] = []
    for m in re.finditer(r"/[a-z](?:/[^\s'\";|&)<>]*)?", low):
        originale = command[m.start():m.end()]
        tradotto = come_windows(originale)
        if tradotto.lower() != originale.lower():
            intervalli.append((m.start(), m.end()))
            aggiungi(tradotto, m.start())

    # 2) percorsi assoluti Windows
    for m in re.finditer(r"[a-z]:[\\/](?:[^\s'\";|&)<>]{0,200})", low):
        aggiungi(command[m.start():m.end()].rstrip("/\\"), m.start())

    # 3) prefissi POSIX noti (il caso Windows e' gia' stato tradotto)
    for m in re.finditer(r"/(?:users|home|root|mnt|media)/[^\s'\";|&)<>]{0,200}", low):
        aggiungi(come_windows(command[m.start():m.end()].rstrip("/")), m.start())

    # 4) altri percorsi POSIX assoluti. Si saltano le parti gia' lette
    #    come drive msys, altrimenti `/c/Users` verrebbe chiesto due volte
    #    in due forme diverse.
    # Il lookbehind esclude anche `<`: `</iframe>` e' la chiusura di un tag,
    # non un percorso.
    for m in re.finditer(r"(?<![\w:/<])/(?!/)[^\s'\";|&)<>]+", command):
        if any(a <= m.start() < b for a, b in intervalli):
            continue
        aggiungi(m.group(0).rstrip("/.,;"), m.start())

    # 5) `..` che risolve fuori dalla root
    if "../" in command or "..\\" in command:
        for m in re.finditer(r"[^\s'\";|&)<>]*\.\.[^\s'\";|&)<>]*", command):
            try:
                aggiungi(str((_root() / m.group(0)).resolve()))
            except Exception:  # noqa: BLE001
                aggiungi(str(_root()))

    # 6) home esplicita con `~`
    for m in re.finditer(r"(?:^|\s)(~/[^\s'\";|&)<>]*)", command):
        try:
            aggiungi(os.path.expanduser(m.group(1)), m.start(1))
        except Exception:  # noqa: BLE001
            pass
    return fuori


def _percorso_fuori(command: str) -> str:
    """Il primo percorso esterno, per i chiamanti che ne vogliono uno solo."""
    percorsi = _percorsi_fuori(command)
    return percorsi[0] if percorsi else ""


def _consentito(candidato: str, consentiti: set[str] | None) -> bool:
    """Il percorso e' coperto da un consenso gia' ottenuto?

    Il confronto e' per contenimento: autorizzare una cartella copre i
    suoi figli, come fa il gate. Serve a non dire "BLOCCATO" su un
    percorso che l'utente ha appena autorizzato.
    """
    if not consentiti:
        return False
    try:
        c = os.path.normcase(os.path.abspath(os.path.expanduser(candidato)))
    except Exception:  # noqa: BLE001
        return False
    for autorizzato in consentiti:
        try:
            a = os.path.normcase(os.path.abspath(os.path.expanduser(autorizzato)))
            if os.path.commonpath([c, a]) == a:
                return True
        except (OSError, ValueError):
            continue
    return False


def _check_shell_access(command: str,
                        consentiti: set[str] | None = None) -> str | None:
    """Rifiuta i comandi che uscirebbero dal root o toccherebbero segreti.

    Questo controllo non e' un sandbox: non ferma `curl`, che può
    scaricare quello che vuole.
    Ferma gli errori ovvi — il percorso esplicito e i file di credenziali —
    che sono anche la maggior parte degli incidenti reali. Un sandbox vero
    richiede isolamento a livello di processo e non sta in un tool handler.

    Un percorso ASSOLUTO non e' automaticamente fuori: puo' essere
    dentro la root, e li' e' il posto di lavoro. Bloccarli tutti
    significa che `type D:\\orchestra\\README.md` viene negato come se
    fosse un tentativo di uscire — e il messaggio diceva "il comando
    contiene un percorso assoluto", che e' vero ma non e' il motivo
    del rifiuto. Il confine che conta e' "dentro o fuori dalla root",
    e si guarda il path.

    Nota: gira anche dopo il gate. I percorsi che l'utente ha appena
    autorizzato arrivano in `consentiti` e non vengono bloccati una
    seconda volta; i segreti e gli altri pattern pericolosi, invece,
    vengono controllati sempre — un consenso sul percorso non e' un
    consenso su un `.env` che ci sta dentro.
    """
    import re

    command = _espandi_variabili(command)
    low = command.lower()

    # 1) percorsi che escono dal root
    if "../" in command or "..\\" in command:
        # `..` che RISOLVE dentro la root non esce: e' un modo goffo
        # di scrivere la stessa cartella. Solo se il risultato e'
        # davvero fuori, e' un escape.
        fuori = [p for p in _percorsi_fuori(command)
                 if not _consentito(p, consentiti)]
        if fuori:
            return f"il comando contiene '..' (escape dal root): {command[:120]}"

    # 2) percorsi assoluti Windows: solo se escono davvero dalla root
    for m in re.finditer(r"[a-z]:[\\/][^\s'\";|&<>]{0,200}", low):
        candidato = command[m.start():m.end()].rstrip("/\\")
        if (candidato and not _dentro_root(candidato)
                and not _consentito(candidato, consentiti)):
            return f"il comando punta fuori dal progetto ({candidato}): {command[:120]}"

    # 2b) percorsi assoluti POSIX: stesso ragionamento, e prima mancavano.
    # Senza questa riga, su Linux la riserva che vale quando il gate non
    # c'e' (CLI, benchmark) lasciava passare `cat /etc/passwd`.
    for m in re.finditer(r"(?<![\w:/])/(?!/)[^\s'\";|&<>]{0,200}", command):
        candidato = m.group(0).rstrip("/.,;")
        if (candidato and len(candidato) > 1
                and not _dentro_root(candidato)
                and not _consentito(candidato, consentiti)):
            return f"il comando punta fuori dal progetto ({candidato}): {command[:120]}"

    # 3) home esplicita: solo se la home e' davvero fuori
    if "/home/" in low or "/root/" in low or low.startswith("~/") or "/users/" in low:
        home = os.path.expanduser("~")
        fuori_home = [p for p in _percorsi_fuori(command)
                      if not _consentito(p, consentiti)]
        if not _dentro_root(home) and fuori_home:
            return f"il comando punta fuori dal progetto: {command[:120]}"

    # 4) file di credenziali
    for pat in _SUSPICIOUS:
        if re.search(pat, low):
            return f"accesso a un file protetto ('{pat}'): {command[:120]}"

    return None


def _detect_posix_shell() -> str | None:
    """Cerca una shell POSIX.

    `shutil.which` è il metodo giusto: cerca nel PATH reale, che su questa
    macchina include /usr/bin (git-bash/MSYS) anche se Git non è in
    "C:\\Program Files". I percorsi hardcoded fallivano e ci lasciavano
    sulla shell cmd, cioè quella che produce i falsi successi.
    """
    if os.name == "posix":
        return "/bin/sh"
    import shutil

    for name in ("bash", "sh"):
        found = shutil.which(name)
        if found:
            return found.replace("\\", "/")
    return None


def verifica_comando(command: str) -> str | None:
    """I controlli che ogni comando deve passare, in un posto solo.

    Erano dentro l'handler di `run_shell`, ed erano la parte del tool che
    conta davvero: la policy del bot (che vieta `sudo`, i `curl | sh`),
    il confine della root, i file di credenziali, e le cancellazioni
    dentro la root che vanno chieste.

    Stanno qui perche' dal 0.5.83 esiste un secondo modo di eseguire un
    comando — `processo`, che lo avvia in background. Un secondo percorso
    che non rifa' questi controlli non e' un tool in piu': e' il modo per
    aggirare il primo, e basta scrivere `rm -rf src &` perche' nessuno
    chieda niente. La forma giusta non e' duplicarli, e' averne una copia
    sola che tutti i chiamanti usano.

    Torna il messaggio da restituire al modello se il comando va fermato,
    `None` se puo' partire.
    """
    # Import qui e non in testa: `policy` non importa `_guard`, ma questo
    # modulo e' importato da mezzo pacchetto e un ciclo scoperto dopo e'
    # un ImportError all'avvio — che si nota, ma solo in produzione.
    from .. import policy as policy_mod

    # La policy del bot viene PRIMA del gate: non ha senso chiedere
    # all'utente il permesso per un comando che la policy ha gia'
    # vietato. La domanda sarebbe una scelta finta, e la risposta
    # "si'" non cambierebbe niente.
    blocco = policy_mod.motivo_blocco(command)
    if blocco:
        return f"NON ESEGUITO: {blocco}.\nComando: {command[:200]}"

    # Il percorso e' il confine di sicurezza, e vale anche per la
    # shell: se l'agente chiede il permesso per read_file e poi usa
    # `cat` per arrivarci lo stesso, il permesso non protegge niente.
    # La domanda e' per il comando intero, non per il percorso singolo:
    # un comando puo' toccare tre file, e chiedere per uno e poi
    # eseguirlo cosi' com'e' sarebbe autorizzare tutto.
    gate = _gate()
    percorsi = _percorsi_fuori(command)
    if gate is not None and percorsi:
        # Un comando puo' toccare piu' percorsi. Chiedere per il primo e
        # poi eseguire anche gli altri era il buco: il consenso vale per
        # ogni percorso che il comando nomina.
        for fuori in percorsi:
            if not gate.chiedi_all_utente(fuori, "eseguire",
                                          f"comando: {command[:600]}"):
                return (
                    "NON ESEGUITO: comando fuori dalla cartella di lavoro, "
                    f"permesso non concesso per {fuori}.\n"
                    f"Il root consentito è {_root()}.\n"
                    f"Comando: {command[:200]}"
                )
    elif percorsi and gate is None:
        # nessuno a cui chiedere (CLI, benchmark): si nega, e si dice
        # perche' invece di lasciare che fallisca in silenzio. Si dice
        # anche l'alternativa: un blocco che non dice cosa fare
        # costringe il modello a indovinare e a riprovare
        return (
            f"NON ESEGUITO: il comando tocca {percorsi[0]}, fuori dalla "
            f"cartella di lavoro ({_root()}), e non c'è nessuno a cui "
            f"chiedere il permesso.\n"
            f"Usa un percorso relativo dentro il progetto, oppure "
            f"avvia Orchestra con ORCHESTRA_ROOT su quella cartella."
        )

    # I percorsi autorizzati si dicono al controllo, che cosi' non li
    # blocca di nuovo; i segreti e gli altri pattern pericolosi vengono
    # controllati SEMPRE, anche quando il gate ha concesso il percorso.
    # Prima questo blocco veniva saltato del tutto dopo un consenso, e
    # `cat .env` fuori dalla root passava se il gate aveva approvato la
    # cartella che lo conteneva.
    denied = _check_shell_access(
        command, consentiti=set(percorsi) if gate is not None else None)
    if denied:
        return (f"BLOCCATO per sicurezza: {denied}\n"
                f"Il root consentito è {_root()}. Usa path relativi "
                f"dentro il progetto.")

    # La root e' un confine, ma non e' una cassaforte: `rm -rf src/`
    # sta dentro, non esce da nessuna parte, e cancella il lavoro. Il
    # checkpoint non aiuta — copre i file modificati, non quelli
    # cancellati. Non si blocca: e' un comando di lavoro, e un agente
    # che non puo' ripulire una cartella di build si arrende. Si chiede,
    # con una azione diversa da "eseguire": cosi' un "per sessione"
    # dato per un comando innocuo non autorizza anche le cancellazioni.
    rischio = policy_mod.rischio_operativo(command)
    if rischio:
        if gate is not None:
            # `forza=True`: anche dentro la root. "Siamo nel progetto"
            # non e' un consenso a cancellare o a pubblicare; senza,
            # un gate reale considerava il percorso dentro la root gia'
            # concesso e non mostrava mai la domanda.
            azione = ("pubblicare" if "git push" in rischio
                      else "confermare" if "git commit" in rischio
                      else "distruggere")
            parola = ("rischioso" if ("git commit" in rischio
                                      or "git push" in rischio)
                      else "distruttivo")
            if not gate.chiedi_all_utente(
                    _root(), azione,
                    f"{rischio}. Comando: {command[:200]}", forza=True):
                return (
                    f"NON ESEGUITO: comando {parola} dentro la cartella "
                    f"di lavoro ({rischio}), permesso non concesso.\n"
                    f"Comando: {command[:200]}"
                )
        elif os.environ.get("ORCHESTRA_CONSENTI_DISTRUTTIVI") != "1":
            parola = ("rischioso" if ("git commit" in rischio
                                      or "git push" in rischio)
                      else "distruttivo")
            return (
                f"NON ESEGUITO: comando {parola} dentro la cartella "
                f"di lavoro ({rischio}) e nessuno a cui chiedere il "
                "permesso in questa modalita'.\n"
                "Se e' quello che vuoi, rilancia Orchestra con "
                "ORCHESTRA_CONSENTI_DISTRUTTIVI=1, oppure esegui il "
                "comando a mano.\n"
                f"Comando: {command[:200]}"
            )
    return None


def _sq(s: str) -> str:
    """ quoting per -lc: il comando va in una singola stringa con gli apici
    singoli raddoppiati. Non è un involucro di sicurezza (il comando è del
    modello e gira comunque con i permessi dell'utente), serve solo a non
    far mangere gli apici al quoting di cmd. """
    return "'" + s.replace("'", "'\\''") + "'"
