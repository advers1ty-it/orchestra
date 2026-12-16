"""Avvio automatico di Orchestra, su Windows e su Linux.

Su Windows registra/deregistra Orchestra nella chiave Run dell'utente
(HKCU), cosi' il server parte al login senza privilegi di amministratore.
Su Linux scrive un file `.desktop` in `~/.config/autostart`, il meccanismo
standard di GNOME, KDE e degli altri desktop.

Ogni istanza ha una voce distinta. Attivando o disattivando la voce di
un'istanza si toglie anche l'eventuale vecchia voce globale unica (chiave
Run `Orchestra` o `orchestra.desktop` in `~/.config/autostart`): se restasse
insieme a quella dell'istanza, al login partirebbero due server.

L'interprete registrato e' quello che sta eseguendo questo processo
(sys.executable), non `py -3`: il launcher `py` sceglie da solo la versione
"predefinita", e su una macchina con piu' Python (o con una registrazione
rimasta indietro) puo' puntare a un percorso che non esiste piu'.
Il 6/11/2026 e' successo esattamente questo: la voce nella chiave Run c'era,
il pannello diceva "attivo", e al login la console rispondeva "Unable to
create process using ... : impossibile trovare il file specificato".
Un avvio automatico che non parte lasciando scritto "attivo" e' peggio di
un avvio automatico assente, quindi lo stato adesso controlla anche che
l'interprete registrato esista ancora e che il comando sia nella forma
giusta; se non lo e', `info()` dice perche' e il pannello propone "Ripara".
"""

from __future__ import annotations

import hashlib
import os
import re
import sys

from .percorsi import porta_istanza

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Orchestra"  # vecchia voce globale unica; quella per istanza e' Orchestra-<codice>
FILE_GLOBALE_LINUX = "orchestra.desktop"
WINDOWS = sys.platform.startswith("win")
LINUX = sys.platform.startswith("linux")


def _root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _dati() -> str:
    """La cartella dati dell'installazione (dove finisce tutto il resto)."""
    try:
        from . import dati as dati_mod
        return dati_mod.cartella_dati()
    except Exception:
        return _root()


def _scrivibile(cartella: str) -> bool:
    """Si puo' davvero scrivere qui? L'unico modo di saperlo e' provare.

    Serve perche' `-RedirectStandardOutput` su una cartella in sola lettura
    non fa partire niente: Start-Process si ferma prima, e con la finestra
    nascosta l'errore non lo vede nessuno. Le installazioni normali sono in
    %LOCALAPPDATA% ed e' tutto scrivibile; un'installazione in Program Files
    (o un `pip install` in un Python di sistema) non lo e'.
    """
    prova = os.path.join(cartella, ".orchestra-scrivibile")
    try:
        with open(prova, "w", encoding="utf-8"):
            pass
        os.remove(prova)
        return True
    except OSError:
        return False


def _cartella_lavoro() -> str:
    """Dove far girare il processo: la radice se e' un'installazione da
    sorgente (contiene il pacchetto), altrimenti la cartella dati — che
    esiste e si puo' scrivere per costruzione."""
    root = _root()
    if os.path.isdir(os.path.join(root, "orchestra")):
        return root
    return _dati()


def _cartella_log() -> str:
    """I log dell'avvio stanno sempre nella cartella dati dell'istanza.

    Nella cartella del codice finirebbero condivisi fra istanze dello
    stesso sorgente, e la cartella dati e' gia' quella che separa i
    dati di ogni istanza.
    """
    return _dati()


def _id_istanza() -> str:
    """Un codice breve e stabile per distinguere questa istanza.

    Per l'installazione normale la cartella dati si chiama gia' con un
    codice di 12 caratteri esadecimali; con `ORCHESTRA_HOME` il codice si
    ricava dal percorso, cosi' due istanze dello stesso codice hanno nomi
    di voce e file diversi.
    """
    cartella = os.path.abspath(_dati())
    nome = os.path.basename(cartella.rstrip("\\/"))
    if not os.environ.get("ORCHESTRA_HOME") and re.fullmatch(r"[0-9a-f]{12}", nome):
        return nome
    return hashlib.sha256(
        os.path.normcase(cartella).encode("utf-8", "surrogateescape")
    ).hexdigest()[:12]


def nome_voce() -> str:
    """Il nome della voce di avvio automatico di questa istanza."""
    return f"Orchestra-{_id_istanza()}"


def _avvio() -> tuple[str, list[str]]:
    """L'eseguibile da lanciare e gli argomenti che vanno prima del modulo.

    sys.executable e' il Python che sta girando adesso: se Orchestra parte,
    quello esiste per definizione. `py -3` resta solo come ripiego per i
    casi in cui sys.executable non c'e' (interprete incassato senza path).
    """
    exe = sys.executable or ""
    if exe and os.path.isfile(exe):
        return exe, []
    return "py", ["-3"]


def _citato(valore: str) -> str:
    """Una stringa fra apici singoli per PowerShell (l'apice si raddoppia)."""
    return "'" + valore.replace("'", "''") + "'"


def _comando() -> str:
    """Il comando registrato, nel formato della piattaforma corrente."""
    if LINUX:
        return _comando_linux()
    cartella = _cartella_lavoro()
    dati = _cartella_log()
    log = os.path.join(dati, "orchestra.log")
    err = os.path.join(dati, "orchestra.err.log")
    porta = porta_istanza()
    exe, prima = _avvio()
    argomenti = prima + ["-m", "orchestra.cli", "web", "--port", str(porta),
                         "--no-browser"]
    elenco = ",".join(_citato(a) for a in argomenti)
    # Anche l'ambiente porta con se' l'istanza: al login non c'e' una
    # shell con ORCHESTRA_HOME, e due istanze devono restare separate.
    ambiente = ("$env:ORCHESTRA_HOME=%s; $env:ORCHESTRA_PORT=%s; "
                % (_citato(dati), _citato(str(porta))))
    # `-WorkingDirectory` non e' un dettaglio: `-m orchestra.cli` cerca il
    # pacchetto nella cartella corrente, e al login quella e' System32.
    return (
        "powershell -NoProfile -WindowStyle Hidden -Command "
        "\"%sStart-Process -FilePath %s -ArgumentList @(%s) -WorkingDirectory %s "
        "-WindowStyle Hidden -RedirectStandardOutput %s "
        "-RedirectStandardError %s\""
        % (ambiente, _citato(exe), elenco, _citato(cartella),
           _citato(log), _citato(err))
    )


def _linux_cartella_autostart() -> str:
    """La cartella XDG dove stanno le voci di avvio automatico."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config")
    return os.path.join(base, "autostart")


def _linux_file() -> str:
    """Il file .desktop dell'avvio automatico di questa istanza."""
    return os.path.join(_linux_cartella_autostart(),
                        f"{nome_voce().lower()}.desktop")


def _linux_file_globale() -> str:
    """Il vecchio file .desktop globale unico, se esiste ancora."""
    return os.path.join(_linux_cartella_autostart(), FILE_GLOBALE_LINUX)


def _linux_quota(valore: str) -> str:
    """Virgolette per il campo Exec di un .desktop."""
    return '"' + valore.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _comando_linux() -> str:
    """Il comando che parte al login.

    Preferisce il launcher dell'installazione, che conosce il venv e i
    log; se non c'e' (installazione da wheel) usa l'interprete corrente.
    In entrambi i casi non apre il browser: al login non c'e' nessuno
    davanti allo schermo. ORCHESTRA_HOME e ORCHESTRA_PORT fissano
    l'istanza (dati, log e porta) anche quando al login manca la shell.
    """
    dati = _cartella_log()
    porta = porta_istanza()
    ambiente = ("env ORCHESTRA_NO_BROWSER=1 ORCHESTRA_HOME="
                + _linux_quota(dati) + f" ORCHESTRA_PORT={porta} ")
    launcher = os.path.join(_root(), "Avvia-Orchestra.sh")
    if os.path.isfile(launcher):
        return ambiente + _linux_quota(launcher) + " avvia --no-browser"
    exe = sys.executable or "python3"
    return (ambiente + _linux_quota(exe)
            + f" -m orchestra.cli web --port {porta} --no-browser")


def disponibile() -> bool:
    return WINDOWS or LINUX


def _interprete_registrato(comando: str) -> str:
    """Il percorso dopo `-FilePath`, se c'e' (formato Windows)."""
    trovato = re.search(r"-FilePath\s+'([^']*)'", comando or "")
    return trovato.group(1) if trovato else ""


def _programma_linux(comando: str) -> str:
    """Il programma nel comando Linux, saltando `env` e le variabili."""
    resto = (comando or "").strip()
    if resto.startswith("env "):
        resto = resto[4:].lstrip()
    while True:
        assegnazione = re.match(
            r"[A-Za-z_][A-Za-z0-9_]*=(?:\"[^\"]*\"|'[^']*'|\S+)\s+", resto)
        if not assegnazione:
            break
        resto = resto[assegnazione.end():]
    if resto.startswith('"'):
        return resto[1:].split('"', 1)[0]
    return resto.split()[0] if resto else ""


def _valore() -> str:
    """Il comando scritto nell'avvio automatico, vuoto se non c'e'."""
    if LINUX:
        try:
            with open(_linux_file(), encoding="utf-8") as f:
                for riga in f:
                    if riga.startswith("Exec="):
                        return riga[5:].strip()
        except OSError:
            return ""
        return ""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                        winreg.KEY_READ) as k:
        try:
            valore, _ = winreg.QueryValueEx(k, nome_voce())
        except FileNotFoundError:
            return ""
    return str(valore or "")


def problema_del_comando(comando: str) -> str:
    """Cosa impedirebbe a questa voce di avviare Orchestra ("" se va bene).

    Sta fuori da `info()` perche' e' una regola sul testo, non sul registro:
    cosi' si puo' provare senza Windows, e la regola che finisce nel test e'
    la stessa che gira davvero.
    """
    if LINUX:
        programma = _programma_linux(comando)
        if not programma:
            return "la voce registrata non indica un programma"
        if not os.path.exists(programma):
            return "il programma registrato non esiste piu' (%s)" % programma
        if "orchestra.cli" not in comando and not programma.endswith("Avvia-Orchestra.sh"):
            return ("la voce registrata non avvia il server di Orchestra")
        return ""
    interprete = _interprete_registrato(comando)
    if not interprete:
        return "la voce registrata non indica un programma"
    if not os.path.isfile(interprete):
        return "il programma registrato non esiste piu' (%s)" % interprete
    if "-WorkingDirectory" not in comando:
        return ("la voce registrata non indica la cartella di Orchestra: "
                "il modulo non verrebbe trovato")
    return ""


def info() -> dict[str, object]:
    """Stato dell'avvio automatico, con il motivo se non puo' funzionare.

    `attivo` dice solo che la voce esiste; `problema` dice se quella voce,
    cosi' com'e', non farebbe partire niente. Sono due domande diverse e
    rispondere alla prima fingendo di aver risposto alla seconda e' il
    difetto da cui viene questo file.
    """
    fuori: dict[str, object] = {
        "disponibile": disponibile(), "attivo": False,
        "comando": "", "problema": "", "voce": nome_voce(),
        "porta": porta_istanza(),
        "log": os.path.join(_cartella_log(), "orchestra.log"),
    }
    if not fuori["disponibile"]:
        return fuori
    try:
        comando = _valore()
    except Exception:
        return fuori
    if not comando:
        return fuori
    fuori["attivo"] = True
    fuori["comando"] = comando
    fuori["problema"] = problema_del_comando(comando)
    return fuori


def stato() -> bool:
    return bool(info()["attivo"])


def _rimuovi_file(percorso: str) -> bool:
    try:
        os.remove(percorso)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def _cancella_valore_run(nome: str) -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as k:
            try:
                winreg.DeleteValue(k, nome)
            except FileNotFoundError:
                pass
        return True
    except FileNotFoundError:
        return True
    except (ImportError, OSError):
        return False


def _rimuovi_voce(nome_run: str, file_linux: str) -> bool:
    if LINUX:
        return _rimuovi_file(file_linux)
    if WINDOWS:
        return _cancella_valore_run(nome_run)
    return True


def _rimuovi_voce_istanza() -> bool:
    """Toglie la voce di avvio automatico di questa istanza, se c'e'."""
    return _rimuovi_voce(nome_voce(), _linux_file())


def _rimuovi_vecchia_voce() -> bool:
    """Toglie la vecchia voce globale unica, se esiste ancora.

    Prima esisteva una sola voce (`Orchestra` nella chiave Run o
    `orchestra.desktop` in `~/.config/autostart`). Se resta insieme a
    quella dell'istanza, al login partono due server. La si toglie quando
    si attiva o disattiva la voce dell'istanza; le altre voci non si
    toccano.
    """
    return _rimuovi_voce(VALUE_NAME, _linux_file_globale())


def abilita() -> bool:
    """Attiva l'avvio automatico dell'istanza e toglie la vecchia voce globale."""
    if not disponibile():
        return False
    if LINUX:
        percorso = _linux_file()
        contenuto = "\n".join([
            "[Desktop Entry]",
            "Type=Application",
            f"Name={nome_voce()}",
            "Comment=Avvia il server di Orchestra al login",
            "Exec=" + _comando_linux(),
            "Path=" + _cartella_lavoro(),
            "Terminal=false",
            "X-GNOME-Autostart-enabled=true",
            "",
        ])
        try:
            os.makedirs(os.path.dirname(percorso), exist_ok=True)
            with open(percorso, "w", encoding="utf-8", newline="\n") as f:
                f.write(contenuto)
        except OSError:
            return False
    else:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, nome_voce(), 0, winreg.REG_SZ, _comando())
        except Exception:
            return False
    if not _rimuovi_vecchia_voce():
        # Senza il vecchio globale la voce nuova da sola non basta: meglio
        # tornare indietro che lasciare due voci che avviano due server.
        _rimuovi_voce_istanza()
        return False
    return True


def disabilita() -> bool:
    """Toglie la voce dell'istanza e la vecchia voce globale, se ci sono."""
    if not disponibile():
        return False
    mia = _rimuovi_voce_istanza()
    globale = _rimuovi_vecchia_voce()
    return mia and globale
