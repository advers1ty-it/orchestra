"""Sandbox dei comandi: un confine vero imposto dal sistema operativo.

A che serve. Le guardie di `_guard.py` fermano gli errori ovvi (un
percorso che esce dalla cartella, un `.env` letto per sbaglio) ma sono
regole dentro il codice: un comando o un programma che sbaglia puo'
ancora leggere le chiavi, cancellare file fuori dal progetto o parlare
con chiunque. Qui il confine lo mette il sistema operativo:

- **Linux**: bubblewrap (`bwrap`). Il comando gira in namespace separati
  con una radice minima: `/usr`, `/etc`, `/bin` e poco altro in sola
  lettura, la cartella di lavoro in scrittura, niente `/home` vera,
  niente chiavi in ambiente. La rete si puo' togliere.
- **Windows**: AppContainer (vedi `_sandbox_win.py`). Il processo ha un
  token ristretto e un'identita' separata: fuori dalla cartella di
  lavoro l'accesso e' negato dal kernel.

La sandbox e' OPT-IN: senza `ORCHESTRA_SANDBOX=1` (ambiente o `.env`
dell'istanza) tutto resta come prima. Se e' accesa ma il backend non
c'e', il comando NON parte: meglio un rifiuto chiaro che una falsa
sensazione di sicurezza.

Variabili:
- `ORCHESTRA_SANDBOX=1` accende la sandbox per `run_shell`, `processo`
  (avvio) e i job cron di tipo shell.
- `ORCHESTRA_SANDBOX_RETE=0` toglie la rete ai comandi (default: rete
  consentita, perche' npm/pip/curl servono a un agente di lavoro).
- `ORCHESTRA_SANDBOX_EXTRA` percorsi aggiuntivi in sola lettura
  (separati da `os.pathsep`), per esempio la cartella di node o di un
  virtualenv.
- `ORCHESTRA_BWRAP` (solo Linux) percorso alternativo di `bwrap`.

Limiti dichiarati: su Windows i comandi girano con cmd.exe, non con
Git Bash (MSYS2 non parte in AppContainer), e il loopback non e'
raggiungibile; su Linux il desktop e il browser restano fuori dalla
sandbox e si usano con i loro tool. Dettagli in `docs.html`.
"""

from __future__ import annotations

import os
import posixpath
import shutil
import signal
import subprocess
import sys
from pathlib import Path

VARIABILE = "ORCHESTRA_SANDBOX"
VARIABILE_RETE = "ORCHESTRA_SANDBOX_RETE"
VARIABILE_EXTRA = "ORCHESTRA_SANDBOX_EXTRA"
VARIABILE_BWRAP = "ORCHESTRA_BWRAP"

_VERI = ("1", "on", "si", "sì", "true", "yes", "attivo")
_FALSI = ("0", "off", "no", "false", "spento", "")


def _valore(chiave: str) -> str:
    """Legge una variabile: prima l'ambiente, poi il `.env` dell'istanza.

    L'ambiente vince perche' e' quello che i test e chi lancia un comando
    a mano puo' cambiare al volo; il `.env` serve all'utente normale che
    accende la sandbox dalla configurazione dell'istanza.
    """
    if chiave in os.environ:
        return str(os.environ.get(chiave) or "").strip()
    try:
        from .percorsi import percorso_env
        from .providers import load_env
        return str(load_env(percorso_env()).get(chiave) or "").strip()
    except Exception:  # noqa: BLE001 - senza .env leggibile si resta spenti
        return ""


def attivo() -> bool:
    return _valore(VARIABILE).lower() in _VERI


def rete() -> bool:
    return _valore(VARIABILE_RETE).lower() not in _FALSI


def _bwrap() -> str:
    forzato = (os.environ.get(VARIABILE_BWRAP) or "").strip()
    if forzato:
        return forzato if os.path.isfile(forzato) else ""
    if os.name == "posix" and sys.platform.startswith("linux"):
        return shutil.which("bwrap") or ""
    return ""


def motivo_non_disponibile() -> str:
    """Perche' la sandbox accesa non puo' partire (vuoto se puo')."""
    if not attivo():
        return ""
    if os.name == "nt":
        return ""
    if not sys.platform.startswith("linux"):
        return ("la sandbox e' disponibile solo su Linux (bubblewrap) e "
                "Windows (AppContainer): qui spegnila con "
                "ORCHESTRA_SANDBOX=0")
    forzato = (os.environ.get(VARIABILE_BWRAP) or "").strip()
    if forzato and not os.path.isfile(forzato):
        return (f"ORCHESTRA_BWRAP indica un file inesistente: {forzato}. "
                "Correggi il percorso oppure togli ORCHESTRA_BWRAP; "
                "per spegnere la sandbox metti ORCHESTRA_SANDBOX=0")
    if not _bwrap():
        return ("manca bubblewrap (bwrap), il backend Linux della sandbox. "
                "Installalo da Opzioni -> Dipendenze, oppure con "
                "'sudo apt install bubblewrap' (o il pacchetto della tua "
                "distribuzione) o con l'installer Linux, poi riprova; "
                "per spegnere la sandbox metti ORCHESTRA_SANDBOX=0")
    return ""


def shell_adatta(posix_shell: str | None) -> str | None:
    """La shell da usare dentro la sandbox.

    Su Linux resta quella POSIX di sempre. Su Windows l'AppContainer non
    fa partire Git Bash (MSYS2), quindi si usa cmd.exe: il chiamante sa
    gia' gestire il caso senza shell POSIX, con l'avviso per il modello.
    """
    if os.name == "nt":
        return None
    return posix_shell


def extra_utente() -> list[str]:
    """Cartelle extra da ORCHESTRA_SANDBOX_EXTRA (ambiente o `.env`)."""
    return [voce.strip()
            for voce in _valore(VARIABILE_EXTRA).split(os.pathsep)
            if voce.strip()]


def _extra_ro() -> list[str]:
    candidati: list[str] = []
    for base in (sys.prefix, getattr(sys, "base_prefix", ""),
                 str(Path(__file__).resolve().parent.parent)):
        if base:
            candidati.append(os.path.abspath(base))
    for voce in extra_utente():
        candidati.append(os.path.abspath(os.path.expanduser(voce)))
    fuori: list[str] = []
    visti: set[str] = set()
    for c in candidati:
        if c in visti or c == "/" or not os.path.exists(c):
            continue
        visti.add(c)
        fuori.append(c)
    return fuori


def _antenati(percorso: str) -> list[str]:
    """Le cartelle padre di un percorso (dalla radice in giu', escluso il
    percorso stesso). Servono a `bwrap --dir` per creare i punti di mount
    quando la cartella di lavoro sta sotto /home o una cartella extra. """
    parti = [x for x in posixpath.normpath(percorso).split("/") if x]
    out: list[str] = []
    cur = ""
    for parte in parti[:-1]:
        cur += "/" + parte
        out.append(cur)
    return out


def _argomenti_bwrap(argv: list[str], radice: str, cwd: str = "",
                     rete_ok: bool = True,
                     extra: list[str] | None = None) -> list[str]:
    """Costruisce la riga di comando di bubblewrap.

    Una funzione pura (nessun processo lanciato) per poterla provare
    anche dove `bwrap` non c'e'. La radice del sandbox e' un filesystem
    vuoto riempito solo con quello che serve: cosi' `/home` dell'utente,
    `.ssh`, `.env` e gli altri progetti semplicemente non esistono per
    il comando, invece di essere nascosti da una regola.
    """
    bwrap = _bwrap() or "bwrap"
    # posixpath anche quando la funzione viene provata su Windows: bwrap
    # esiste solo su Linux, qui i percorsi sono sempre in stile POSIX.
    simulato = os.name != "posix"
    radice = posixpath.abspath(radice)
    cwd = posixpath.abspath(cwd or radice)
    argomenti: list[str] = [
        bwrap, "--die-with-parent", "--new-session", "--unshare-all",
    ]
    if rete_ok:
        argomenti.append("--share-net")

    montati: set[str] = set()
    creati: set[str] = set()

    def _dir_padre(percorso: str) -> None:
        for a in _antenati(percorso):
            if a == "/tmp" or a in creati:
                continue
            if any(a == m or a.startswith(m + "/")
                   for m in ("/usr", "/etc", "/bin", "/sbin", "/lib",
                             "/lib64", "/lib32", "/opt")):
                continue
            argomenti.extend(["--dir", a])
            creati.add(a)

    # Sistema: /usr c'e' per prima, cosi' /bin, /lib e /lib64 che puntano
    # a /usr/... si possono ricreare come link invece di montare doppioni.
    for p in ("/usr", "/etc", "/opt"):
        if simulato or os.path.exists(p):
            argomenti.extend(["--ro-bind", p, p])
            montati.add(p)
    if not simulato:
        for p in ("/bin", "/sbin", "/lib", "/lib64", "/lib32"):
            if os.path.islink(p):
                # Il link si ricrea dentro la sandbox: anche se punta
                # altrove, li' esistono solo le cartelle montate qui.
                argomenti.extend(["--symlink", os.readlink(p), p])
            elif os.path.isdir(p):
                argomenti.extend(["--ro-bind", p, p])
                montati.add(p)
    argomenti.extend(["--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"])
    montati.update({"/dev", "/proc", "/tmp"})

    # Percorsi extra in sola lettura (interprete Python, codice di
    # Orchestra, cartelle indicate dall'utente).
    elenco_extra = (_extra_ro() if extra is None
                    else [posixpath.abspath(e) for e in extra])
    for p in elenco_extra:
        if p == radice or p.startswith(radice + "/"):
            continue  # gia' visibile (in scrittura) con la radice
        if any(p == m or p.startswith(m + "/") for m in montati):
            continue
        _dir_padre(p)
        argomenti.extend(["--ro-bind", p, p])
        montati.add(p)

    # La cartella di lavoro: l'unico posto scrivibile.
    if radice != "/":
        _dir_padre(radice)
        argomenti.extend(["--bind", radice, radice])
        montati.add(radice)

    argomenti.extend(["--chdir", cwd])
    argomenti.append("--")
    argomenti.extend(argv)
    return argomenti


def _env_bwrap(env: dict[str, str] | None) -> dict[str, str]:
    """Ambiente del comando in sandbox: la home diventa /tmp (tmpfs)."""
    base = dict(env if env is not None else os.environ)
    base["HOME"] = "/tmp"
    base["TMPDIR"] = "/tmp"
    base["TMP"] = "/tmp"
    base["TEMP"] = "/tmp"
    base["XDG_CACHE_HOME"] = "/tmp/.cache"
    base["XDG_CONFIG_HOME"] = "/tmp/.config"
    return base


def popen(argv: list[str], *, radice: str, cwd: str = "",
          env: dict[str, str] | None = None, stdin=None, stdout=None,
          stderr=None, encoding: str | None = None,
          errors: str | None = None, creationflags: int = 0,
          start_new_session: bool = False):
    """Avvia un comando dentro la sandbox.

    Non esegue mai fuori dalla sandbox: se e' spenta o il backend manca
    solleva RuntimeError. Cosi' un chiamante non puo' credere di essere
    protetto e ottenere invece un processo normale.
    """
    if not attivo():
        raise RuntimeError("la sandbox e' spenta (ORCHESTRA_SANDBOX non e' attivo)")
    errore = motivo_non_disponibile()
    if errore:
        raise RuntimeError(errore)
    if os.name == "nt":
        try:
            from . import _sandbox_win
        except (ImportError, OSError) as exc:
            raise RuntimeError(
                f"backend AppContainer non disponibile: {exc}") from exc
        return _sandbox_win.crea(
            list(argv), radice=radice, cwd=cwd or radice, env=env,
            stdin=stdin, stdout=stdout, stderr=stderr, encoding=encoding,
            errors=errors, rete=rete())
    argomenti = _argomenti_bwrap(list(argv), radice, cwd=cwd, rete_ok=rete())
    return subprocess.Popen(
        argomenti, cwd=cwd or radice, env=_env_bwrap(env), stdin=stdin,
        stdout=stdout, stderr=stderr, encoding=encoding, errors=errors,
        start_new_session=True)


def esegui(argv: list[str], *, radice: str, cwd: str = "",
           env: dict[str, str] | None = None,
           timeout: float | None = None) -> subprocess.CompletedProcess:
    """Esegue un comando in sandbox, aspetta e restituisce l'esito.

    Stessa forma di `subprocess.run` (testo UTF-8, errori sostituiti);
    al timeout uccide l'albero e solleva `TimeoutExpired`, come fa
    `subprocess.run`.
    """
    proc = popen(argv, radice=radice, cwd=cwd, env=env,
                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                 stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        termina(proc)
        try:
            proc.wait(timeout=5)
        except Exception:  # noqa: S110, BLE001  # il processo e' gia' stato ucciso
            pass
        raise
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def uccidi_pid(pid: int) -> bool:
    """Uccide il processo sandbox con questo pid, se e' nostro."""
    if os.name == "nt":
        try:
            from . import _sandbox_win
            return _sandbox_win.uccidi_pid(pid)
        except Exception:  # noqa: BLE001 - senza modulo Windows non c'e' nulla da uccidere
            return False
    return False


def termina(proc) -> None:
    """Uccide il processo e i suoi figli."""
    if os.name == "nt":
        if uccidi_pid(getattr(proc, "pid", 0)):
            return
        try:
            proc.kill()
        except Exception:  # noqa: S110, BLE001  # gia' tentato con uccidi_pid
            pass
        return
    try:
        os.killpg(getattr(proc, "pid", 0), signal.SIGKILL)
    except Exception:  # noqa: BLE001 - gruppo assente, si ripiega su proc.kill()
        try:
            proc.kill()
        except Exception:  # noqa: S110, BLE001  # il processo e' gia' finito
            pass
