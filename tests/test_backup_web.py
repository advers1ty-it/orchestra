"""Backup dal pannello, con un server vero: carica, scarica, ripristina.

Il server gira in un processo separato con `ORCHESTRA_HOME` e progetto
temporanei, provider e chiave finti. Il test crea un backup dal pannello,
lo scarica, lo ricarica come farebbe il browser, poi ripristina
l'istanza in uso: il server deve riavviarsi da solo e applicare il
ripristino all'avvio, prima di aprire i database. Nessuna rete esterna e
nessun dato dell'utente vengono toccati.
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HELPER = os.path.join(HERE, "_backup_web_serve.py")
BASE = tempfile.mkdtemp(prefix="orch-backup-web-")
HOME = os.path.join(BASE, "home")
PROGETTO = os.path.join(BASE, "progetto")
PIDFILE = os.path.join(BASE, "server.pid")
LOG = os.path.join(BASE, "server.log")

PASS: list[str] = []
FAIL: list[str] = []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def _porta_libera() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _log() -> str:
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            return f.read()[-2500:]
    except OSError:
        return ""


def _env_server(porta: int) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("ORCHESTRA_")}
    env["ORCHESTRA_HOME"] = HOME
    env["ORCHESTRA_ROOT"] = PROGETTO
    env["ORCHESTRA_TEST_PORT"] = str(porta)
    env["ORCHESTRA_TEST_PIDFILE"] = PIDFILE
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _prepara(porta: int) -> None:
    os.makedirs(HOME, exist_ok=True)
    os.makedirs(PROGETTO, exist_ok=True)
    with open(os.path.join(HOME, ".env"), "w", encoding="utf-8") as f:
        f.write("ORCHESTRA_PROVIDER=openrouter\n"
                "ORCHESTRA_MODEL=prova/modello\n"
                "OPENROUTER_API_KEY=chiave-di-prova\n"
                f"ORCHESTRA_PORT={porta}\n"
                f"ORCHESTRA_ROOT={PROGETTO}\n")
    with open(os.path.join(HOME, "memory.md"), "w", encoding="utf-8") as f:
        f.write("memoria iniziale del test\n")
    with open(os.path.join(HOME, "nota.txt"), "w", encoding="utf-8") as f:
        f.write("nota iniziale del test\n")


def _http(porta: int, metodo: str, percorso: str, *,
          body: object = None, headers: dict[str, str] | None = None,
          timeout: float = 30.0) -> tuple[int, bytes, dict[str, str]]:
    intestazioni = {"Connection": "close"}
    if headers:
        intestazioni.update(headers)
    corpo = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            corpo = bytes(body)
        else:
            corpo = json.dumps(body).encode("utf-8")
            intestazioni.setdefault("Content-Type", "application/json")
    try:
        conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=timeout)
        try:
            conn.request(metodo, percorso, body=corpo, headers=intestazioni)
            risposta = conn.getresponse()
            letto = risposta.read()
            stato = risposta.status
            testa = {k.lower(): v for k, v in risposta.getheaders()}
        finally:
            conn.close()
    except (OSError, http.client.HTTPException) as e:
        return 0, str(e).encode("utf-8"), {}
    return stato, letto, testa


def _json_http(porta: int, metodo: str, percorso: str, *,
               body: object = None, headers: dict[str, str] | None = None,
               timeout: float = 30.0) -> tuple[int, dict]:
    stato, letto, _ = _http(porta, metodo, percorso, body=body,
                            headers=headers, timeout=timeout)
    try:
        dati = json.loads(letto.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        dati = {}
    return stato, dati if isinstance(dati, dict) else {}


def _attendi_avvio(porta: int, processo: subprocess.Popen | None,
                   secondi: float = 40.0) -> tuple[bool, str]:
    fine = time.monotonic() + secondi
    while time.monotonic() < fine:
        if processo is not None and processo.poll() is not None:
            return False, (f"il processo e' uscito con codice "
                           f"{processo.returncode}: {_log()}")
        stato, _ = _json_http(porta, "GET", "/api/state", timeout=2.0)
        if stato == 200:
            return True, ""
        time.sleep(0.15)
    return False, f"nessuna risposta entro {secondi}s: {_log()}"


def _attendi_ripristino(porta: int, secondi: float = 60.0) -> dict:
    fine = time.monotonic() + secondi
    while time.monotonic() < fine:
        stato, d = _json_http(porta, "GET", "/api/backup", timeout=3.0)
        if stato == 200 and d.get("ok"):
            ultimo = d.get("ultimo_ripristino")
            if isinstance(ultimo, dict):
                return ultimo
        time.sleep(0.25)
    return {}


def _pid_corrente() -> int:
    try:
        with open(PIDFILE, encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


def _ferma(processo: subprocess.Popen) -> None:
    pid = _pid_corrente()
    if os.name == "nt":
        if pid:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=20)
    elif pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if processo.poll() is None:
        try:
            processo.terminate()
            processo.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            try:
                processo.kill()
                processo.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
    if pid:
        for _ in range(25):
            if not _pid_vivo(pid):
                break
            time.sleep(0.2)


def _rimuovi_base() -> bool:
    for _ in range(15):
        try:
            shutil.rmtree(BASE)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.3)
    return not os.path.exists(BASE)


def _archivi_zip() -> list[str]:
    cartella = os.path.join(HOME, "backup")
    try:
        return sorted(n for n in os.listdir(cartella)
                      if n.lower().endswith(".zip"))
    except OSError:
        return []


def main() -> int:
    porta = _porta_libera()
    _prepara(porta)
    gestore = open(LOG, "w", encoding="utf-8")
    processo = subprocess.Popen(
        [sys.executable, HELPER, str(porta)],
        cwd=ROOT, env=_env_server(porta),
        stdout=gestore, stderr=subprocess.STDOUT, text=True,
    )
    try:
        print("\n[1] Il server vero parte con la cartella dati temporanea")
        pronto, errore = _attendi_avvio(porta, processo)
        check("il server risponde su localhost", pronto, errore)
        if pronto:
            print("\n[2] Il pannello crea l'archivio e lo scarica")
            stato, creato = _json_http(
                porta, "POST", "/api/backup/crea",
                body={"con_chiavi": True}, timeout=60.0)
            esiti = creato.get("esiti") or [{}]
            archivio = str(esiti[0].get("percorso") or "")
            check("crea backup: 200 e archivio nella cartella backup",
                  stato == 200 and creato.get("ok") is True
                  and os.path.isfile(archivio)
                  and os.path.dirname(archivio) == os.path.join(HOME, "backup"),
                  f"{stato} {creato}")
            with open(archivio, "rb") as f:
                zip_originale = f.read()
            stato, scaricato, testa = _http(
                porta, "GET",
                "/api/backup/scarica?archivio=" + urllib.parse.quote(archivio),
                timeout=60.0)
            check("scarica backup: 200 e byte identici",
                  stato == 200 and scaricato == zip_originale,
                  f"{stato} {len(scaricato)} vs {len(zip_originale)}")
            check("scarica backup: allegato zip",
                  "attachment" in testa.get("content-disposition", "")
                  and testa.get("content-type") == "application/zip",
                  str(testa))

            print("\n[3] Dopo il backup i dati cambiano; lo zip viene caricato")
            with open(os.path.join(HOME, "memory.md"), "w",
                      encoding="utf-8") as f:
                f.write("memoria cambiata dopo il backup\n")
            with open(os.path.join(HOME, "nota.txt"), "w",
                      encoding="utf-8") as f:
                f.write("nota cambiata dopo il backup\n")
            with open(os.path.join(HOME, ".env"), "w",
                      encoding="utf-8") as f:
                f.write("ORCHESTRA_PROVIDER=openrouter\n"
                        "ORCHESTRA_MODEL=prova/modello\n"
                        "OPENROUTER_API_KEY=chiave-cambiata\n"
                        f"ORCHESTRA_PORT={porta}\n"
                        f"ORCHESTRA_ROOT={PROGETTO}\n")
            url_carica = "/api/backup/carica?" + urllib.parse.urlencode(
                {"profilo": HOME, "nome": "caricato-dal-browser.zip"})
            stato, caricato = _json_http(
                porta, "POST", url_carica, body=scaricato,
                headers={"Content-Type": "application/zip"}, timeout=60.0)
            info = caricato.get("archivio") or {}
            archivio_caricato = str(info.get("percorso") or "")
            check("carica zip: 200 e archivio nella cartella backup",
                  stato == 200 and caricato.get("ok") is True
                  and os.path.isfile(archivio_caricato)
                  and os.path.dirname(archivio_caricato)
                  == os.path.join(HOME, "backup"),
                  f"{stato} {caricato}")
            check("carica zip: compare nell'elenco del pannello",
                  stato == 200 and any(
                      a.get("percorso") == archivio_caricato
                      for a in (_json_http(porta, "GET", "/api/backup")[1]
                                .get("archivi") or [])),
                  str(info))
            stato, riscaricato, _ = _http(
                porta, "GET",
                "/api/backup/scarica?archivio="
                + urllib.parse.quote(archivio_caricato), timeout=60.0)
            check("lo zip caricato si riscarica identico",
                  stato == 200 and riscaricato == zip_originale,
                  f"{stato} {len(riscaricato)} vs {len(zip_originale)}")
            prima_archivi = len(_archivi_zip())
            pid_prima = _pid_corrente()

            print("\n[4] Ripristino dell'istanza in uso con riavvio")
            stato, ripristino = _json_http(
                porta, "POST", "/api/backup/ripristina",
                body={"archivio": archivio_caricato, "profilo": HOME,
                      "con_chiavi": True}, timeout=60.0)
            check("ripristina: 200 con riavvio programmato",
                  stato == 200 and ripristino.get("ok") is True
                  and ripristino.get("riavvio") is True,
                  f"{stato} {ripristino}")
            # Secondo clic ravvicinato: il lock e' gia' preso, quindi la
            # rotta deve rifiutare SENZA toccare la richiesta gia' scritta.
            stato2, secondo = _json_http(
                porta, "POST", "/api/backup/ripristina",
                body={"archivio": archivio_caricato, "profilo": HOME,
                      "con_chiavi": True}, timeout=60.0)
            check("un secondo clic ravvicinato non cancella il ripristino",
                  stato2 == 409
                  and "in corso" in str(secondo.get("error", ""))
                  and os.path.isfile(os.path.join(
                      HOME, "ripristino_pendente.json")),
                  f"{stato2} {secondo}")
            ultimo = _attendi_ripristino(porta, 60.0)
            check("il server riparte e applica il ripristino",
                  ultimo.get("ok") is True
                  and int(ultimo.get("ripristinati") or 0) >= 2,
                  f"{ultimo} — log: {_log()[-700:]}")
            check("il ripristino dichiara di aver rimesso le chiavi",
                  ultimo.get("chiavi") is True, str(ultimo))
            with open(os.path.join(HOME, "memory.md"), encoding="utf-8") as f:
                memoria = f.read()
            with open(os.path.join(HOME, "nota.txt"), encoding="utf-8") as f:
                nota = f.read()
            with open(os.path.join(HOME, ".env"), encoding="utf-8") as f:
                env_dopo = f.read()
            check("memory.md torna quella del backup",
                  "memoria iniziale del test" in memoria, memoria)
            check("nota.txt torna quella del backup",
                  "nota iniziale del test" in nota, nota)
            check("il .env torna quello del backup",
                  "OPENROUTER_API_KEY=chiave-di-prova" in env_dopo
                  and "chiave-cambiata" not in env_dopo, env_dopo)
            check("la richiesta di ripristino e' stata consumata",
                  not os.path.isfile(
                      os.path.join(HOME, "ripristino_pendente.json")))
            check("il backup di sicurezza e' stato creato prima di toccare",
                  len(_archivi_zip()) == prima_archivi + 1,
                  f"{prima_archivi} -> {_archivi_zip()}")
            pid_dopo = _pid_corrente()
            if os.name == "nt":
                check("su Windows il riavvio ha cambiato processo",
                      pid_dopo > 0, f"pid {pid_prima} -> {pid_dopo}")
            else:
                check("su POSIX il riavvio tiene lo stesso pid",
                      pid_dopo == pid_prima, f"pid {pid_prima} -> {pid_dopo}")
            stato, elenco = _json_http(porta, "GET", "/api/backup")
            check("il pannello rilegge l'esito dopo il riavvio",
                  stato == 200
                  and (elenco.get("ultimo_ripristino") or {}).get("ok") is True,
                  f"{stato} {elenco.get('ultimo_ripristino')}")
    finally:
        _ferma(processo)
        try:
            gestore.close()
        except OSError:
            pass
        check("tutti i processi di prova sono fermi",
              not _pid_vivo(_pid_corrente()))
        check("la cartella temporanea e' stata rimossa", _rimuovi_base(), BASE)

    print("\n[5] Senza chiave l'app non e' pronta, ma il backup si carica")
    # Su un'istanza nuova (nessuna chiave del provider) l'app non e' ready e
    # ogni POST rispondeva 503: anche /api/backup/carica. Il pannello si
    # apriva lo stesso (le GET non chiedono la sessione) e il caricamento no:
    # chi installa Orchestra e vuole ripristinare il proprio archivio resta
    # bloccato. Le rotte di backup sono manutenzione, non chiedono un modello.
    base2 = tempfile.mkdtemp(prefix="orch-backup-web2-")
    home2 = os.path.join(base2, "home")
    progetto2 = os.path.join(base2, "progetto")
    log2 = os.path.join(base2, "server.log")
    pidfile2 = os.path.join(base2, "server.pid")
    os.makedirs(home2, exist_ok=True)
    os.makedirs(progetto2, exist_ok=True)
    porta2 = _porta_libera()
    with open(os.path.join(home2, ".env"), "w", encoding="utf-8") as f:
        f.write("ORCHESTRA_PROVIDER=openrouter\n"
                "ORCHESTRA_MODEL=prova/modello\n"
                f"ORCHESTRA_PORT={porta2}\n"
                f"ORCHESTRA_ROOT={progetto2}\n")
    env2 = _env_server(porta2)
    env2["ORCHESTRA_HOME"] = home2
    env2["ORCHESTRA_ROOT"] = progetto2
    env2["ORCHESTRA_TEST_PIDFILE"] = pidfile2
    gestore2 = open(log2, "w", encoding="utf-8")
    processo2 = subprocess.Popen(
        [sys.executable, HELPER, str(porta2)],
        cwd=ROOT, env=env2,
        stdout=gestore2, stderr=subprocess.STDOUT, text=True,
    )
    try:
        pronto2, errore2 = _attendi_avvio(porta2, processo2)
        check("il server senza chiave parte lo stesso", pronto2, errore2)
        if pronto2:
            stato, stato_app = _json_http(porta2, "GET", "/api/state")
            check("senza chiave l'app dichiara di non essere pronta",
                  stato == 200 and stato_app.get("ready") is False,
                  f"{stato} {stato_app}")
            corpo_zip = locals().get("zip_originale") or b""
            if not corpo_zip:
                corpo_zip = b"PK\x05\x06" + b"\x00" * 18
            stato, caricato = _json_http(
                porta2, "POST",
                "/api/backup/carica?" + urllib.parse.urlencode(
                    {"profilo": home2, "nome": "senza-chiave.zip"}),
                body=corpo_zip,
                headers={"Content-Type": "application/zip"}, timeout=60.0)
            check("carica zip senza chiave: non e' un 503",
                  stato != 503, f"{stato} {caricato}")
            check("carica zip senza chiave: 200 e archivio salvato",
                  stato == 200 and caricato.get("ok") is True
                  and os.path.isfile(str((caricato.get("archivio") or {})
                                        .get("percorso") or "")),
                  f"{stato} {caricato}")
    finally:
        try:
            processo2.terminate()
            processo2.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            try:
                processo2.kill()
            except OSError:
                pass
        try:
            gestore2.close()
        except OSError:
            pass
        shutil.rmtree(base2, ignore_errors=True)

    print("\n" + "=" * 60)
    print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
    if FAIL:
        print("FALLITI: " + ", ".join(FAIL))
    return 1 if FAIL else 0


def _pid_vivo(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        esito = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
            capture_output=True, text=True, timeout=10)
        return f'"{pid}"' in (esito.stdout or "")
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


if __name__ == "__main__":
    sys.exit(main())
