"""Gestore delle istanze di Orchestra sullo stesso computer.

Ogni istanza ha una cartella dati, una cartella di progetto e una porta
proprie. Il gestore le crea, le avvia, le ferma e ne mostra lo stato; i
server restano processi separati, con il loro ``ORCHESTRA_HOME`` e il
loro ``ORCHESTRA_ROOT``.

Il registro e le cartelle predefinite stanno sotto ``ORCHESTRA_ISTANZE_DIR``
se impostata, altrimenti in ``~/.orchestra/istanze`` (su Windows sotto
``%LOCALAPPDATA%\\orchestra\\istanze``). Le istanze create qui non usano
mai la cartella dati normale dell'installazione.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from typing import Any

from .percorsi import PORTA_PREDEFINITA

NOME_FILE_REGISTRO = "istanze.json"
VERSIONE_REGISTRO = 1
NOME_PID = "orchestra.pid"
NOME_STATO_AVVIO = ".istanze-avvio.json"
NOME_LOG = "orchestra.log"
NOME_LOG_ERRORE = "orchestra.err.log"
NOME_MEMORIA = "memory.md"
_NOME_VALIDO = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
_PROVIDER_PREDEFINITO = "openrouter"
_MODELLO_PREDEFINITO = "stealth/space-bunny-alpha"

# L'ambiente del terminale non deve decidere al posto del .env di
# un'istanza: queste variabili vengono tolte al processo figlio e poi
# impostate solo quelle che riguardano la sua identita' e il suo percorso.
_VARIABILI_DA_ISOLARE = (
    "ORCHESTRA_PROVIDER", "ORCHESTRA_MODEL", "ORCHESTRA_API_TOKEN",
    "ORCHESTRA_BUDGET", "ORCHESTRA_REMOTE_TOKEN", "ORCHESTRA_PROGETTO",
    "ORCHESTRA_MAX_ITERATIONS", "ORCHESTRA_CONTEXT_LIMIT",
    "ORCHESTRA_KEEP_RECENT", "ORCHESTRA_TEMPERATURE",
    "ORCHESTRA_MAX_TOKENS", "ORCHESTRA_MAX_SECONDI_TURNO",
)


class GestoreError(RuntimeError):
    """Errore leggibile del gestore: il CLI lo stampa senza traceback."""


# ---------------------------------------------------------------------------
# Cartelle, registro e piccoli helper
# ---------------------------------------------------------------------------

def cartella_gestore() -> str:
    """La cartella del gestore: registro e cartelle predefinite."""
    esplicita = (os.environ.get("ORCHESTRA_ISTANZE_DIR") or "").strip()
    if esplicita:
        return os.path.abspath(os.path.expanduser(esplicita))
    if os.name == "nt":
        from . import dati

        base = os.path.join(dati._localappdata(), dati.NOME_APP)
    else:
        base = os.path.join(os.path.expanduser("~"), ".orchestra")
    return os.path.join(base, "istanze")


def percorso_registro() -> str:
    return os.path.join(cartella_gestore(), NOME_FILE_REGISTRO)


def _norm(percorso: str) -> str:
    return os.path.normcase(os.path.abspath(percorso))


def _stessa_cartella(a: str, b: str) -> bool:
    return _norm(a) == _norm(b)


def _dentro(a: str, b: str) -> bool:
    a_n, b_n = _norm(a), _norm(b)
    return a_n == b_n or a_n.startswith(b_n + os.sep)


def _sovrapposte(a: str, b: str) -> bool:
    return _dentro(a, b) or _dentro(b, a)


def _valida_nome(nome: str) -> str:
    n = (nome or "").strip().lower()
    if not _NOME_VALIDO.fullmatch(n):
        raise GestoreError(
            "nome non valido: usa lettere minuscole, numeri, punto, "
            "trattino o trattino basso (da 1 a 40 caratteri)"
        )
    return n


def _valida_token(token: str) -> str:
    tok = (token or "").strip()
    if not tok:
        raise GestoreError("il token API non puo' essere vuoto")
    if any(c.isspace() for c in tok):
        raise GestoreError("il token API non puo' contenere spazi o a capo")
    return tok


def _leggi_registro() -> dict[str, Any]:
    percorso = percorso_registro()
    try:
        with open(percorso, encoding="utf-8") as f:
            dati = json.load(f)
    except FileNotFoundError:
        return {"versione": VERSIONE_REGISTRO, "istanze": {}}
    except (OSError, ValueError) as e:
        raise GestoreError(
            f"il registro delle istanze non si legge ({percorso}): {e}"
        ) from e
    if not isinstance(dati, dict) or not isinstance(dati.get("istanze"), dict):
        raise GestoreError(
            f"il registro delle istanze non e' valido: {percorso}"
        )
    return dati


def _scrivi_registro(dati: dict[str, Any]) -> None:
    cartella = cartella_gestore()
    percorso = percorso_registro()
    try:
        os.makedirs(cartella, exist_ok=True)
    except OSError as e:
        raise GestoreError(
            f"non posso creare la cartella del gestore ({cartella}): {e}"
        ) from e
    temporaneo = percorso + ".tmp"
    testo = json.dumps(dati, ensure_ascii=False, indent=2) + "\n"
    try:
        with open(temporaneo, "w", encoding="utf-8") as f:
            f.write(testo)
        os.replace(temporaneo, percorso)
    except OSError as e:
        with contextlib.suppress(OSError):
            os.unlink(temporaneo)
        raise GestoreError(
            f"non posso scrivere il registro delle istanze ({percorso}): {e}"
        ) from e


def _trova(registro: dict[str, Any], nome: str) -> tuple[str, dict[str, Any]]:
    chiave = (nome or "").strip().lower()
    voce = registro["istanze"].get(chiave)
    if voce is None:
        disponibili = ", ".join(sorted(registro["istanze"])) or "nessuna"
        raise GestoreError(
            f"istanza '{nome}' non trovata (istanze: {disponibili})"
        )
    return chiave, voce


def _porta_di(voce: dict[str, Any]) -> int:
    try:
        return int(voce.get("porta") or 0)
    except (TypeError, ValueError):
        return 0


def _token_di(casa: str) -> str:
    """Il token API letto dal .env dell'istanza, senza importare altro."""
    percorso = os.path.join(casa, ".env")
    try:
        with open(percorso, encoding="utf-8") as f:
            for riga in f:
                testo = riga.strip()
                if not testo or testo.startswith("#") or "=" not in testo:
                    continue
                chiave, valore = testo.split("=", 1)
                if chiave.strip() == "ORCHESTRA_API_TOKEN":
                    return valore.strip().strip("\"'")
    except OSError:
        return ""
    return ""


def _predefiniti_da_esempio() -> tuple[str, str]:
    esempio = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           ".env.example")
    provider = ""
    modello = ""
    try:
        with open(esempio, encoding="utf-8") as f:
            for riga in f:
                testo = riga.strip()
                if testo.startswith("ORCHESTRA_PROVIDER="):
                    provider = testo.split("=", 1)[1].strip()
                elif testo.startswith("ORCHESTRA_MODEL="):
                    modello = testo.split("=", 1)[1].strip()
    except OSError:
        pass
    return (provider or _PROVIDER_PREDEFINITO, modello or _MODELLO_PREDEFINITO)


def _porta_occupata(porta: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", porta))
        return False
    except OSError:
        return True
    finally:
        s.close()


def _porta_in_ascolto(porta: int, timeout: float = 0.4) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        try:
            return s.connect_ex(("127.0.0.1", porta)) == 0
        except OSError:
            return False


def _prossima_porta(usate: set[int]) -> int:
    for porta in range(PORTA_PREDEFINITA, 65536):
        if porta in usate:
            continue
        if not _porta_occupata(porta):
            return porta
    raise GestoreError("nessuna porta libera fra 8737 e 65535")


def _risposta_http(porta: int, timeout: float = 1.0) -> int:
    conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=timeout)
    try:
        conn.request("GET", "/api/state")
        risposta = conn.getresponse()
        risposta.read()
        return risposta.status
    except (OSError, http.client.HTTPException):
        return 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Processi: esistenza, riga di comando, chiusura
# ---------------------------------------------------------------------------

def _pid_vivo(pid: int) -> bool:
    """Vero se il PID esiste, senza rischiare di terminarlo.

    Su Windows ``os.kill(pid, 0)`` non e' una sonda: Python lo traduce in
    ``TerminateProcess``. Si interroga l'handle con ``GetExitCodeProcess``.
    """
    if not pid:
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            codice = wintypes.DWORD()
            try:
                if not k32.GetExitCodeProcess(handle, ctypes.byref(codice)):
                    return False
                return codice.value == 259  # STILL_ACTIVE
            finally:
                k32.CloseHandle(handle)
        except (OSError, AttributeError, ValueError):
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ProcessLookupError):
        return False


def _riga_comando(pid: int) -> str:
    """La riga di comando del processo, o "" se non si riesce a leggere."""
    if not pid:
        return ""
    if os.name == "nt":
        script = ("(Get-CimInstance Win32_Process -Filter "
                  f"\"ProcessId={int(pid)}\").CommandLine")
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive",
                 "-Command", script],
                capture_output=True, text=True, timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        if r.returncode == 0:
            return (r.stdout or "").strip()
        return ""
    proc_file = f"/proc/{int(pid)}/cmdline"
    if os.path.exists(proc_file):
        try:
            with open(proc_file, "rb") as f:
                pezzi = [p for p in f.read().split(b"\0") if p]
            return b" ".join(pezzi).decode("utf-8", errors="replace")
        except OSError:
            return ""
    try:
        r = subprocess.run(["ps", "-p", str(int(pid)), "-o", "args="],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (r.stdout or "").strip() if r.returncode == 0 else ""


def _pid_da_file(casa: str) -> int:
    try:
        with open(os.path.join(casa, NOME_PID), encoding="utf-8") as f:
            testo = f.read().strip().split()[0]
        pid = int(testo)
        return pid if pid > 0 else 0
    except (OSError, ValueError, IndexError):
        return 0


def _stato_avvio_da_file(casa: str) -> dict[str, Any]:
    try:
        with open(os.path.join(casa, NOME_STATO_AVVIO), encoding="utf-8") as f:
            dati = json.load(f)
    except (OSError, ValueError):
        return {}
    return dati if isinstance(dati, dict) else {}


def _marcatore_comando(comando: Any) -> str:
    if not isinstance(comando, list) or len(comando) < 2:
        return "orchestra.cli"
    for pezzo in comando[1:]:
        testo = str(pezzo).strip()
        if not testo or testo == "-m" or testo.startswith("-"):
            continue
        if testo.isdigit():
            continue
        if testo.startswith("orchestra."):
            return testo
        return os.path.basename(testo)
    return "orchestra.cli"


def _e_il_processo(pid: int, porta: int, stato_avvio: dict[str, Any]) -> bool:
    """Il PID e' davvero il server di questa istanza, non uno riusato."""
    if not _pid_vivo(pid):
        return False
    riga = _riga_comando(pid)
    if not riga:
        return False
    marcatore = _marcatore_comando(stato_avvio.get("comando"))
    if marcatore.lower() not in riga.lower():
        return False
    return str(porta) in riga


def _rimuovi_stato_avvio(casa: str) -> None:
    for nome in (NOME_PID, NOME_STATO_AVVIO):
        with contextlib.suppress(OSError):
            os.unlink(os.path.join(casa, nome))


def _termina_pid(pid: int) -> None:
    if os.name == "nt":
        try:
            r = subprocess.run(
                ["taskkill", "/PID", str(int(pid)), "/T", "/F"],
                capture_output=True, text=True, timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as e:
            raise GestoreError(f"non posso fermare il processo {pid}: {e}") from e
        if r.returncode != 0 and _pid_vivo(pid):
            raise GestoreError(
                f"il processo {pid} non si ferma: "
                f"{(r.stderr or r.stdout or '').strip()[:200]}"
            )
        return
    try:
        os.kill(int(pid), signal.SIGTERM)
    except OSError as e:
        if _pid_vivo(pid):
            raise GestoreError(f"non posso fermare il processo {pid}: {e}") from e


def _attendi_uscita(pid: int, secondi: float) -> bool:
    fine = time.monotonic() + max(0.5, secondi)
    while time.monotonic() < fine:
        if not _pid_vivo(pid):
            return True
        time.sleep(0.1)
    return not _pid_vivo(pid)


def _coda_log(casa: str, righe: int = 12) -> str:
    parti: list[str] = []
    for nome in (NOME_LOG_ERRORE, NOME_LOG):
        percorso = os.path.join(casa, nome)
        try:
            with open(percorso, encoding="utf-8", errors="replace") as f:
                testo = f.read().strip()
        except OSError:
            continue
        if testo:
            parti.append("\n".join(testo.splitlines()[-righe:]))
    return "\n".join(parti)


def _attendi_server(porta: int, proc: subprocess.Popen,
                    secondi: float) -> tuple[bool, str]:
    fine = time.monotonic() + max(0.5, secondi)
    while time.monotonic() < fine:
        codice = proc.poll()
        if codice is not None:
            return False, f"il server e' uscito con codice {codice}"
        if _risposta_http(porta) == 200:
            return True, ""
        time.sleep(0.15)
    return False, f"la porta {porta} non risponde entro {secondi:g}s"


# ---------------------------------------------------------------------------
# Operazioni sulle istanze
# ---------------------------------------------------------------------------

def _stato_di(voce: dict[str, Any]) -> dict[str, Any]:
    nome = str(voce.get("nome") or "")
    casa = str(voce.get("home") or "")
    radice = str(voce.get("root") or "")
    porta = _porta_di(voce)
    pid_file = _pid_da_file(casa) if casa else 0
    stato_avvio = _stato_avvio_da_file(casa) if casa else {}
    nostro = bool(pid_file and _e_il_processo(pid_file, porta, stato_avvio))
    in_ascolto = _porta_in_ascolto(porta) if 1 <= porta <= 65535 else False
    if nostro and in_ascolto:
        stato = "accesa"
    elif nostro:
        stato = "avviata_senza_risposta"
    elif in_ascolto:
        stato = "porta_occupata"
    else:
        stato = "spenta"
    return {
        "nome": nome,
        "stato": stato,
        "accesa": stato == "accesa",
        "pid": pid_file if nostro else None,
        "porta": porta,
        "url": f"http://127.0.0.1:{porta}",
        "home": casa,
        "root": radice,
        "log": os.path.join(casa, NOME_LOG) if casa else "",
        "errore_log": os.path.join(casa, NOME_LOG_ERRORE) if casa else "",
        "token_configurato": bool(_token_di(casa)) if casa else False,
        "creata": str(voce.get("creata") or ""),
    }


def elenco() -> list[dict[str, Any]]:
    """Le istanze registrate, in ordine di nome."""
    registro = _leggi_registro()
    voci = [dict(v) for v in registro["istanze"].values() if isinstance(v, dict)]
    voci.sort(key=lambda v: str(v.get("nome") or ""))
    return voci


def stato(nome: str) -> dict[str, Any]:
    registro = _leggi_registro()
    _chiave, voce = _trova(registro, nome)
    return _stato_di(voce)


def stati() -> list[dict[str, Any]]:
    return [_stato_di(v) for v in elenco()]


def crea(nome: str, *, porta: int | None = None, cartella: str = "",
         progetto: str = "", token: str = "") -> dict[str, Any]:
    """Crea una nuova istanza con cartelle, porta e token propri."""
    nome_ok = _valida_nome(nome)
    registro = _leggi_registro()
    if nome_ok in registro["istanze"]:
        raise GestoreError(f"l'istanza '{nome_ok}' esiste gia'")
    casa = (os.path.abspath(os.path.expanduser(cartella.strip()))
            if cartella and cartella.strip()
            else os.path.join(cartella_gestore(), "dati", nome_ok))
    radice = (os.path.abspath(os.path.expanduser(progetto.strip()))
              if progetto and progetto.strip()
              else os.path.join(cartella_gestore(), "progetti", nome_ok))
    if _sovrapposte(casa, radice):
        raise GestoreError(
            "la cartella dati e la cartella progetto devono essere diverse "
            "e non una dentro l'altra"
        )
    for altra in registro["istanze"].values():
        if not isinstance(altra, dict):
            continue
        altra_casa = str(altra.get("home") or "")
        altra_radice = str(altra.get("root") or "")
        if not altra_casa:
            continue
        for nuova, etichetta in ((casa, "cartella dati"),
                                 (radice, "cartella progetto")):
            for esistente in (altra_casa, altra_radice):
                if esistente and _sovrapposte(nuova, esistente):
                    raise GestoreError(
                        f"{etichetta} {nuova} si sovrappone a quella "
                        f"dell'istanza '{altra.get('nome')}' ({esistente})"
                    )
    if os.path.exists(casa):
        if not os.path.isdir(casa):
            raise GestoreError(f"la cartella dati e' un file: {casa}")
        try:
            contenuto = os.listdir(casa)
        except OSError as e:
            raise GestoreError(
                f"non posso leggere la cartella dati {casa}: {e}"
            ) from e
        if contenuto:
            raise GestoreError(
                f"la cartella dati esiste gia' e non e' vuota: {casa}"
            )
    if os.path.exists(radice) and not os.path.isdir(radice):
        raise GestoreError(f"la cartella progetto e' un file: {radice}")

    usate = {_porta_di(v) for v in registro["istanze"].values()
             if isinstance(v, dict)}
    if porta is None:
        porta_scelta = _prossima_porta(usate)
    else:
        try:
            if isinstance(porta, bool):
                raise ValueError
            porta_scelta = int(porta)
        except (TypeError, ValueError) as e:
            raise GestoreError("porta non valida") from e
        if not 1 <= porta_scelta <= 65535:
            raise GestoreError(
                f"porta non valida: {porta_scelta} (deve essere fra 1 e 65535)"
            )
        if porta_scelta in usate:
            raise GestoreError(
                f"la porta {porta_scelta} e' gia' assegnata a un'istanza"
            )
        if _porta_occupata(porta_scelta):
            raise GestoreError(
                f"la porta {porta_scelta} e' gia' occupata da un altro processo"
            )

    if token and token.strip():
        token_scelto = _valida_token(token)
    else:
        token_scelto = ""
        while not token_scelto or any(
                _token_di(str(v.get("home") or "")) == token_scelto
                for v in registro["istanze"].values() if isinstance(v, dict)):
            token_scelto = secrets.token_urlsafe(24)
    for altra in registro["istanze"].values():
        if isinstance(altra, dict) and _token_di(str(altra.get("home") or "")) == token_scelto:
            raise GestoreError("il token API e' gia' usato da un'altra istanza")

    try:
        os.makedirs(casa, exist_ok=True)
        os.makedirs(radice, exist_ok=True)
    except OSError as e:
        raise GestoreError(f"non posso creare le cartelle dell'istanza: {e}") from e

    provider, modello = _predefiniti_da_esempio()
    env_testo = (
        f"# Configurazione dell'istanza '{nome_ok}' creata dal gestore.\n"
        "# Aggiungi qui la chiave del provider e le altre impostazioni.\n"
        f"ORCHESTRA_PROVIDER={provider}\n"
        f"ORCHESTRA_MODEL={modello}\n"
        f"ORCHESTRA_PORT={porta_scelta}\n"
        f"ORCHESTRA_API_TOKEN={token_scelto}\n"
    )
    from .segreti import scrivi_privato

    try:
        scrivi_privato(os.path.join(casa, ".env"), env_testo)
        memoria = os.path.join(casa, NOME_MEMORIA)
        if not os.path.exists(memoria):
            with open(memoria, "w", encoding="utf-8") as f:
                f.write(f"# Memoria dell'istanza {nome_ok}\n")
    except OSError as e:
        raise GestoreError(f"non posso scrivere la configurazione: {e}") from e

    voce = {
        "nome": nome_ok,
        "home": casa,
        "root": radice,
        "porta": porta_scelta,
        "creata": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    registro["istanze"][nome_ok] = voce
    _scrivi_registro(registro)
    return _stato_di(voce)


def _comando_predefinito(porta: int) -> list[str]:
    return [sys.executable, "-m", "orchestra.cli", "web",
            "--port", str(porta), "--no-browser"]


def _ambiente_istanza(voce: dict[str, Any], porta: int) -> dict[str, str]:
    env = dict(os.environ)
    for chiave in _VARIABILI_DA_ISOLARE:
        env.pop(chiave, None)
    root_codice = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env["ORCHESTRA_HOME"] = str(voce["home"])
    env["ORCHESTRA_ROOT"] = str(voce["root"])
    env["ORCHESTRA_PORT"] = str(porta)
    env["PYTHONPATH"] = root_codice + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUNBUFFERED"] = "1"
    return env


def avvia(nome: str, *, attesa: float = 40.0,
          comando: list[str] | None = None) -> dict[str, Any]:
    """Avvia il server dell'istanza in background e aspetta che risponda."""
    registro = _leggi_registro()
    _chiave, voce = _trova(registro, nome)
    casa = str(voce.get("home") or "")
    radice = str(voce.get("root") or "")
    porta = _porta_di(voce)
    if not casa or not os.path.isdir(casa):
        raise GestoreError(f"la cartella dati dell'istanza non esiste: {casa}")
    if not 1 <= porta <= 65535:
        raise GestoreError(f"porta non valida per l'istanza '{nome}': {porta}")
    if not os.path.isdir(radice):
        try:
            os.makedirs(radice, exist_ok=True)
        except OSError as e:
            raise GestoreError(
                f"non posso creare la cartella progetto {radice}: {e}"
            ) from e

    pid_file = _pid_da_file(casa)
    stato_avvio = _stato_avvio_da_file(casa)
    if pid_file and _e_il_processo(pid_file, porta, stato_avvio):
        if _porta_in_ascolto(porta):
            risultato = _stato_di(voce)
            risultato["gia_avviata"] = True
            return risultato
        raise GestoreError(
            f"l'istanza '{voce['nome']}' ha gia' un processo (PID {pid_file}) "
            f"ma la porta {porta} non risponde: fermala e riprova"
        )
    if _porta_occupata(porta):
        raise GestoreError(
            f"la porta {porta} e' gia' occupata da un altro processo: "
            "non lo fermo"
        )

    comando_scelto = ([str(x) for x in comando] if comando is not None
                      else _comando_predefinito(porta))
    env = _ambiente_istanza(voce, porta)
    log_path = os.path.join(casa, NOME_LOG)
    errore_path = os.path.join(casa, NOME_LOG_ERRORE)
    kwargs: dict[str, Any] = {
        "cwd": radice,
        "env": env,
        "stdin": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    else:
        kwargs["start_new_session"] = True
    try:
        with open(log_path, "ab") as out, open(errore_path, "ab") as err:
            proc = subprocess.Popen(comando_scelto, stdout=out, stderr=err,
                                    **kwargs)
    except OSError as e:
        raise GestoreError(
            f"non posso avviare l'istanza '{voce['nome']}': {e}"
        ) from e

    try:
        with open(os.path.join(casa, NOME_PID), "w", encoding="utf-8") as f:
            f.write(f"{proc.pid}\n")
        avvio = {
            "pid": proc.pid,
            "porta": porta,
            "comando": comando_scelto,
            "avviata": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        with open(os.path.join(casa, NOME_STATO_AVVIO), "w",
                  encoding="utf-8") as f:
            json.dump(avvio, f, ensure_ascii=False, indent=2)
    except OSError as e:
        with contextlib.suppress(GestoreError):
            _termina_pid(proc.pid)
        _rimuovi_stato_avvio(casa)
        raise GestoreError(f"non posso registrare il processo avviato: {e}") from e

    pronto, motivo = _attendi_server(porta, proc, attesa)
    if not pronto:
        with contextlib.suppress(GestoreError):
            _termina_pid(proc.pid)
        _attendi_uscita(proc.pid, 3.0)
        _rimuovi_stato_avvio(casa)
        coda = _coda_log(casa)
        dettaglio = f"{motivo}: {coda}" if coda else motivo
        raise GestoreError(
            f"l'istanza '{voce['nome']}' non e' partita ({dettaglio})"
        )
    risultato = _stato_di(voce)
    risultato["gia_avviata"] = False
    return risultato


def ferma(nome: str, *, attesa: float = 10.0) -> dict[str, Any]:
    """Ferma il server dell'istanza, solo se e' davvero quello."""
    registro = _leggi_registro()
    _chiave, voce = _trova(registro, nome)
    casa = str(voce.get("home") or "")
    porta = _porta_di(voce)
    pid = _pid_da_file(casa)
    stato_avvio = _stato_avvio_da_file(casa)
    if not pid or not _pid_vivo(pid):
        _rimuovi_stato_avvio(casa)
        if _porta_in_ascolto(porta):
            raise GestoreError(
                f"la porta {porta} e' occupata da un processo che non e' "
                f"l'istanza '{voce['nome']}': non lo fermo"
            )
        risultato = _stato_di(voce)
        risultato["fermata"] = True
        risultato["gia_ferma"] = True
        risultato["pid_fermato"] = None
        return risultato
    if not _e_il_processo(pid, porta, stato_avvio):
        _rimuovi_stato_avvio(casa)
        if _porta_in_ascolto(porta):
            raise GestoreError(
                f"il PID {pid} non e' il server dell'istanza '{voce['nome']}' "
                f"e la porta {porta} e' occupata: non fermo quel processo"
            )
        risultato = _stato_di(voce)
        risultato["fermata"] = True
        risultato["gia_ferma"] = True
        risultato["pid_fermato"] = None
        return risultato

    _termina_pid(pid)
    uscito = _attendi_uscita(pid, attesa)
    if not uscito and os.name != "nt":
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError as e:
            raise GestoreError(
                f"il processo {pid} non si ferma: {e}"
            ) from e
        uscito = _attendi_uscita(pid, 2.0)
    if not uscito:
        raise GestoreError(f"il processo {pid} non si ferma")
    fine_porta = time.monotonic() + min(5.0, max(1.0, attesa))
    while _porta_in_ascolto(porta) and time.monotonic() < fine_porta:
        time.sleep(0.1)
    if _porta_in_ascolto(porta):
        raise GestoreError(
            f"il processo e' terminato ma la porta {porta} risulta ancora "
            "occupata"
        )
    _rimuovi_stato_avvio(casa)
    risultato = _stato_di(voce)
    risultato["fermata"] = True
    risultato["gia_ferma"] = False
    risultato["pid_fermato"] = pid
    return risultato


def _cancella_cartella_dati(casa: str, radice: str) -> bool:
    """Cancella solo la cartella dati, con controlli di sicurezza."""
    if not casa:
        raise GestoreError("la voce dell'istanza non indica la cartella dati")
    cartella = os.path.abspath(casa)
    norm = _norm(cartella)
    if radice and _sovrapposte(cartella, radice):
        raise GestoreError(
            "la cartella dati si sovrappone a quella progetto: non la cancello"
        )
    radice_codice = _norm(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if (norm == _norm(os.path.expanduser("~"))
            or _dentro(percorso_registro(), cartella)
            or _dentro(radice_codice, cartella)
            or os.path.dirname(norm) == norm):
        raise GestoreError(
            f"rifiuto di cancellare una cartella di sistema o del gestore: "
            f"{cartella}"
        )
    if not os.path.lexists(cartella):
        return False
    if os.path.islink(cartella) or not os.path.isdir(cartella):
        raise GestoreError(
            f"la cartella dati non e' una cartella normale: {cartella}"
        )
    try:
        shutil.rmtree(cartella)
    except OSError as e:
        raise GestoreError(
            f"non posso cancellare la cartella dati {cartella}: {e}"
        ) from e
    return True


def _controlla_stato_rimovibile(nome: str, stato_voce: dict[str, Any]) -> None:
    if stato_voce.get("stato") == "spenta":
        return
    if stato_voce.get("stato") == "porta_occupata":
        raise GestoreError(
            f"la porta {stato_voce.get('porta')} dell'istanza '{nome}' "
            "e' occupata da un altro processo: liberala prima di rimuoverla"
        )
    raise GestoreError(
        f"l'istanza '{nome}' non e' ferma "
        f"({etichetta_stato(stato_voce)}): fermala prima di rimuoverla"
    )


def controlla_rimozione(nome: str) -> dict[str, Any]:
    """Lo stato dell'istanza, se e' ferma e si puo' rimuovere."""
    s = stato(nome)
    _controlla_stato_rimovibile(str(s.get("nome") or nome), s)
    return s


def rimuovi(nome: str, *, cancella_dati: bool = False) -> dict[str, Any]:
    """Toglie dal gestore un'istanza ferma, senza toccare i file se non richiesto."""
    registro = _leggi_registro()
    chiave, voce = _trova(registro, nome)
    nome_voce = str(voce.get("nome") or chiave)
    _controlla_stato_rimovibile(nome_voce, _stato_di(voce))
    casa = str(voce.get("home") or "")
    radice = str(voce.get("root") or "")
    dati_cancellati = False
    if cancella_dati:
        for altra_chiave, altra in registro["istanze"].items():
            if altra_chiave == chiave or not isinstance(altra, dict):
                continue
            for campo in ("home", "root"):
                percorso = str(altra.get(campo) or "")
                if percorso and _sovrapposte(casa, percorso):
                    raise GestoreError(
                        f"la cartella dati {casa} si sovrappone a quella "
                        f"dell'istanza '{altra.get('nome')}' ({percorso}): "
                        "non la cancello"
                    )
        dati_cancellati = _cancella_cartella_dati(casa, radice)
    del registro["istanze"][chiave]
    _scrivi_registro(registro)
    return {
        "nome": nome_voce,
        "rimossa": True,
        "cancella_dati": bool(cancella_dati),
        "dati_cancellati": dati_cancellati,
        "home": casa,
        "root": radice,
        "porta": _porta_di(voce),
    }


# ---------------------------------------------------------------------------
# Testo e menu interattivo
# ---------------------------------------------------------------------------

_ETICHETTE = {
    "accesa": "accesa",
    "spenta": "spenta",
    "avviata_senza_risposta": "avviata, ma la porta non risponde",
    "porta_occupata": "porta occupata da un altro processo",
}


def etichetta_stato(s: dict[str, Any]) -> str:
    return _ETICHETTE.get(str(s.get("stato") or ""),
                          str(s.get("stato") or "sconosciuto"))


def formatta_dettaglio(s: dict[str, Any]) -> str:
    righe = [
        f"Nome: {s['nome']}",
        f"Stato: {etichetta_stato(s)}",
        f"Porta: {s['porta']}",
        f"Indirizzo: {s['url']}",
        f"Cartella dati: {s['home']}",
        f"Cartella progetto: {s['root']}",
        f"Log: {s['log']}",
        f"Errori: {s['errore_log']}",
        f"Token API: {'configurato' if s.get('token_configurato') else 'non configurato'}",
    ]
    if s.get("pid"):
        righe.insert(2, f"PID: {s['pid']}")
    return "\n".join(righe)


def formatta_elenco(stati_istanze: list[dict[str, Any]]) -> str:
    if not stati_istanze:
        return "Nessuna istanza registrata."
    righe: list[str] = []
    for s in stati_istanze:
        extra = f" (PID {s['pid']})" if s.get("pid") else ""
        righe.append(
            f"{s['nome']}: {etichetta_stato(s)} su {s['url']}{extra}"
        )
        righe.append(f"  dati: {s['home']}")
        righe.append(f"  progetto: {s['root']}")
    return "\n".join(righe)


def formatta_rimozione(r: dict[str, Any]) -> str:
    if r.get("cancella_dati"):
        if r.get("dati_cancellati"):
            prima = (f"Istanza '{r['nome']}' rimossa e dati cancellati "
                     f"da {r['home']}.")
        else:
            prima = (f"Istanza '{r['nome']}' rimossa; la cartella dati "
                     f"non esisteva: {r['home']}.")
    else:
        prima = (f"Istanza '{r['nome']}' rimossa dal gestore. "
                 f"I dati restano in {r['home']}.")
    return prima + f"\nCartella progetto non toccata: {r['root']}"


def _chiedi_nome(azione: str) -> str:
    voci = elenco()
    if not voci:
        print("Nessuna istanza registrata: creane una prima.")
        return ""
    nomi = ", ".join(v["nome"] for v in voci)
    return input(f"Nome dell'istanza da {azione} ({nomi}): ").strip()


def chiedi_conferma(domanda: str) -> bool:
    """Chiede una conferma esplicita; vuoto, EOF o Ctrl+C vogliono dire no."""
    try:
        risposta = input(f"{domanda} [s/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return risposta in ("s", "si", "sì", "y", "yes")


def menu() -> int:
    """Menu interattivo del gestore. Torna il codice di uscita."""
    while True:
        print("\n=== Orchestra: gestore istanze ===")
        print(f"Cartella del gestore: {cartella_gestore()}")
        try:
            print(formatta_elenco(stati()))
        except GestoreError as e:
            print(f"Errore: {e}")
        print("\n  1  stato delle istanze")
        print("  2  crea un'istanza")
        print("  3  avvia un'istanza")
        print("  4  ferma un'istanza")
        print("  5  rimuovi un'istanza ferma")
        print("  6  esci")
        try:
            scelta = input("Scelta: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if scelta in ("6", "q", "esci"):
            return 0
        if scelta == "1":
            continue
        if scelta in ("2", "3", "4", "5"):
            try:
                if scelta == "2":
                    nome = input("Nome della nuova istanza: ").strip()
                    porta_testo = input(
                        "Porta (vuoto = automatica): "
                    ).strip()
                    porta: int | None = None
                    if porta_testo:
                        try:
                            porta = int(porta_testo)
                        except ValueError:
                            print("Porta non valida.")
                            continue
                    casa = input(
                        "Cartella dati (vuoto = predefinita): "
                    ).strip()
                    progetto = input(
                        "Cartella progetto (vuoto = predefinita): "
                    ).strip()
                    token = input(
                        "Token API (vuoto = generato): "
                    ).strip()
                    s = crea(nome, porta=porta, cartella=casa,
                             progetto=progetto, token=token)
                    print(f"\nIstanza '{s['nome']}' creata.")
                    print(formatta_dettaglio(s))
                    print(f"Configurazione: {os.path.join(s['home'], '.env')}")
                elif scelta == "3":
                    nome = _chiedi_nome("avviare")
                    if not nome:
                        continue
                    s = avvia(nome)
                    if s.get("gia_avviata"):
                        print(f"L'istanza '{s['nome']}' e' gia' accesa.")
                    else:
                        print(f"Istanza '{s['nome']}' avviata.")
                    print(formatta_dettaglio(s))
                elif scelta == "4":
                    nome = _chiedi_nome("fermare")
                    if not nome:
                        continue
                    s = ferma(nome)
                    if s.get("gia_ferma"):
                        print(f"L'istanza '{s['nome']}' era gia' ferma.")
                    else:
                        print(
                            f"Istanza '{s['nome']}' fermata "
                            f"(PID {s.get('pid_fermato')})."
                        )
                else:
                    nome = _chiedi_nome("rimuovere")
                    if not nome:
                        continue
                    s = controlla_rimozione(nome)
                    if not chiedi_conferma(
                            f"Rimuovere l'istanza '{s['nome']}' dal gestore?"):
                        print("Rimozione annullata.")
                        continue
                    cancella = chiedi_conferma(
                        f"Cancellare anche la cartella dati {s['home']}?")
                    r = rimuovi(s["nome"], cancella_dati=cancella)
                    print(formatta_rimozione(r))
            except GestoreError as e:
                print(f"Errore: {e}")
            continue
        print("Scelta non valida: digita un numero da 1 a 6.")
