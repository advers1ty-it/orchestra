"""Due istanze insieme su porte diverse: i dati restano separati.

Il test avvia due processi server veri, ognuno con la sua cartella dati,
la sua porta, il suo token API, il suo budget e la sua cronologia. Poi li
usa nello stesso momento e controlla che:

- il token di un'istanza non apra l'altra;
- il consumo di budget resti nella cartella dove e' avvenuto;
- lo storico e la ricerca non vedano i messaggi dell'altra istanza;
- ogni backup nasca nella propria cartella e contenga solo i propri dati;
- il ripristino di un'istanza non tocchi l'altra, ancora accesa.

Nessuna chiamata di rete esterna e nessun dato reale: il provider e'
finto e ogni processo usa una ORCHESTRA_HOME temporanea.
"""

from __future__ import annotations

import datetime
import http.client
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HELPER = os.path.join(HERE, "_istanza_serve.py")
BASE = tempfile.mkdtemp(prefix="orch-due-istanze-")
HOME_A = os.path.join(BASE, "cliente-a")
HOME_B = os.path.join(BASE, "cliente-b")
PROGETTO_A = os.path.join(BASE, "progetto-a")
PROGETTO_B = os.path.join(BASE, "progetto-b")

TOKEN_A = "token-istanza-a"
TOKEN_B = "token-istanza-b"
MSG_A1 = "primo messaggio solo di A"
MSG_B1 = "primo messaggio solo di B"
MSG_A2 = "messaggio di A dopo il backup"
MSG_B2 = "messaggio di B dopo il backup"

PASS, FAIL = [], []
ATTIVE: list[dict] = []
AVVIATI: list[subprocess.Popen] = []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def _porte_libere() -> tuple[int, int]:
    """Due porte libere, tenute occupate finche' non sono state scelte."""
    with (socket.socket(socket.AF_INET, socket.SOCK_STREAM) as prima,
          socket.socket(socket.AF_INET, socket.SOCK_STREAM) as seconda):
        prima.bind(("127.0.0.1", 0))
        seconda.bind(("127.0.0.1", 0))
        return prima.getsockname()[1], seconda.getsockname()[1]


def _prepara_istanza(casa: str, progetto: str, porta: int, *,
                     token: str, limiti: dict, speso: tuple[float, float],
                     testuale: str) -> None:
    os.makedirs(casa, exist_ok=True)
    os.makedirs(progetto, exist_ok=True)
    with open(os.path.join(casa, ".env"), "w", encoding="utf-8") as f:
        righe = {
            "ORCHESTRA_PROVIDER": "finto",
            "ORCHESTRA_MODEL": "m",
            "ORCHESTRA_API_TOKEN": token,
            "ORCHESTRA_BUDGET": json.dumps(limiti),
            "ORCHESTRA_PORT": str(porta),
            "ORCHESTRA_ROOT": progetto,
        }
        for chiave, valore in righe.items():
            f.write(f"{chiave}={valore}\n")
    oggi = datetime.date.today()
    with open(os.path.join(casa, "budget_global.json"), "w",
              encoding="utf-8") as f:
        json.dump({
            "daily_cost": speso[0],
            "monthly_cost": speso[1],
            "last_day": oggi.isoformat(),
            "last_month": oggi.replace(day=1).isoformat(),
        }, f)
    with open(os.path.join(casa, "memory.md"), "w", encoding="utf-8") as f:
        f.write(f"memoria {testuale}\n")


def _env_istanza(casa: str, progetto: str, porta: int) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("ORCHESTRA_")}
    env["ORCHESTRA_HOME"] = casa
    env["ORCHESTRA_ROOT"] = progetto
    env["ORCHESTRA_PORT"] = str(porta)
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _avvia(nome: str, casa: str, progetto: str, porta: int) -> dict:
    log_path = os.path.join(BASE, f"{nome}.log")
    with open(log_path, "w", encoding="utf-8") as gestore:
        proc = subprocess.Popen(
            [sys.executable, HELPER, str(porta)],
            cwd=progetto,
            env=_env_istanza(casa, progetto, porta),
            stdout=gestore,
            stderr=subprocess.STDOUT,
            text=True,
        )
    istanza = {"nome": nome, "proc": proc, "log": log_path,
               "porta": porta, "casa": casa}
    ATTIVE.append(istanza)
    AVVIATI.append(proc)
    return istanza


def _ferma(istanza: dict) -> None:
    proc = istanza.get("proc")
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        except OSError:
            pass
    if istanza in ATTIVE:
        ATTIVE.remove(istanza)


def _leggi_log(istanza: dict) -> str:
    try:
        with open(istanza["log"], encoding="utf-8", errors="replace") as f:
            return f.read()[-1500:]
    except OSError:
        return ""


def _chiama(porta: int, metodo: str, percorso: str, *,
            token: str = "", body=None,
            timeout: float = 30.0) -> tuple[int, dict]:
    intestazioni = {"Connection": "close"}
    if token:
        intestazioni["Authorization"] = f"Bearer {token}"
    corpo = None
    if body is not None:
        corpo = json.dumps(body).encode("utf-8")
        intestazioni["Content-Type"] = "application/json"
    try:
        conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=timeout)
        try:
            conn.request(metodo, percorso, body=corpo, headers=intestazioni)
            risposta = conn.getresponse()
            letto = risposta.read()
            stato = risposta.status
        finally:
            conn.close()
    except (OSError, http.client.HTTPException) as e:
        return 0, {"errore_connessione": str(e)}
    try:
        dati = json.loads(letto.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        dati = {}
    return stato, dati if isinstance(dati, dict) else {}


def _attendi(istanza: dict, secondi: float = 30.0) -> tuple[bool, str]:
    fine = time.monotonic() + secondi
    while time.monotonic() < fine:
        if istanza["proc"].poll() is not None:
            return False, (f"il processo e' uscito con codice "
                           f"{istanza['proc'].returncode}: {_leggi_log(istanza)}")
        stato, _ = _chiama(istanza["porta"], "GET", "/api/state", timeout=2.0)
        if stato == 200:
            return True, ""
        time.sleep(0.15)
    return False, f"nessuna risposta entro {secondi}s: {_leggi_log(istanza)}"


def _budget(porta: int, token: str) -> tuple[int, dict]:
    return _chiama(porta, "GET", "/api/budget/residuo", token=token)


def _storico(porta: int) -> tuple[int, dict]:
    return _chiama(porta, "GET", "/api/storico")


def _sessione(storico: dict) -> dict:
    return (storico.get("sessioni") or [{}])[0]


def _n_messaggi(storico: dict) -> int:
    return int(_sessione(storico).get("n_messaggi") or 0)


def _titolo(storico: dict) -> str:
    return str(_sessione(storico).get("titolo") or "")


def _aspetta_storico(porta: int, messaggi: int,
                     secondi: float = 8.0) -> dict:
    fine = time.monotonic() + secondi
    ultimo: dict = {}
    while time.monotonic() < fine:
        stato, ultimo = _storico(porta)
        if stato == 200 and _n_messaggi(ultimo) >= messaggi:
            return ultimo
        time.sleep(0.1)
    return ultimo


def _cerca(porta: int, testo: str) -> dict:
    stato, d = _chiama(porta, "POST", "/api/storico/cerca",
                       body={"query": testo})
    return d if stato == 200 else {"errore": f"{stato} {d}"}


def _messaggio(porta: int, token: str, testo: str) -> tuple[int, dict]:
    return _chiama(porta, "POST", "/api/messaggio", token=token,
                   body={"messaggio": testo})


def _backup(porta: int) -> tuple[int, dict]:
    return _chiama(porta, "POST", "/api/backup/crea",
                   body={"con_chiavi": True}, timeout=45.0)


def _percorso_backup(esito: dict) -> str:
    return ((esito.get("esiti") or [{}])[0]).get("percorso", "")


def _archivio_dentro(percorso: str) -> dict:
    """Manifesto, .env e testi dei messaggi dentro un archivio di backup."""
    with zipfile.ZipFile(percorso) as z:
        nomi = z.namelist()
        manifesto = json.loads(z.read("MANIFEST.json").decode("utf-8"))
        env_testo = (z.read("config/.env").decode("utf-8")
                     if "config/.env" in nomi else "")
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "storico.db")
            with open(db_path, "wb") as f:
                f.write(z.read("dati/storico.db"))
            con = sqlite3.connect(db_path)
            try:
                testi = [r[0] or "" for r in
                         con.execute("SELECT contenuto FROM messaggi")]
            finally:
                con.close()
    return {"manifesto": manifesto, "env": env_testo,
            "messaggi": "\n".join(testi)}


def _file_backup(casa: str) -> list[str]:
    cartella = os.path.join(casa, "backup")
    try:
        return sorted(n for n in os.listdir(cartella)
                      if n.lower().endswith(".zip"))
    except OSError:
        return []


def _rimuovi_base() -> bool:
    for _ in range(10):
        try:
            shutil.rmtree(BASE)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.2)
    return not os.path.exists(BASE)


try:
    print("\n[1] Due istanze vere partono insieme su porte diverse")
    p_a, p_b = _porte_libere()
    _prepara_istanza(HOME_A, PROGETTO_A, p_a, token=TOKEN_A,
                     limiti={"day_cost": 5, "month_cost": 50},
                     speso=(1.25, 20.0), testuale="di A")
    _prepara_istanza(HOME_B, PROGETTO_B, p_b, token=TOKEN_B,
                     limiti={"day_cost": 0, "month_cost": 30},
                     speso=(0.10, 12.0), testuale="di B")
    istanza_a = _avvia("a", HOME_A, PROGETTO_A, p_a)
    istanza_b = _avvia("b", HOME_B, PROGETTO_B, p_b)
    pronta_a, errore_a = _attendi(istanza_a)
    pronta_b, errore_b = _attendi(istanza_b)
    check("istanza A in ascolto sulla sua porta", pronta_a, errore_a)
    check("istanza B in ascolto sulla sua porta", pronta_b, errore_b)
    if pronta_a and pronta_b:
        print("\n[2] Il token API di un'istanza non apre l'altra")
        stato, d = _budget(p_a, TOKEN_A)
        check("token A sulla porta di A: 200", stato == 200, f"{stato} {d}")
        stato, d = _budget(p_b, TOKEN_B)
        check("token B sulla porta di B: 200", stato == 200, f"{stato} {d}")
        stato, d = _budget(p_a, TOKEN_B)
        check("token B sulla porta di A: 401", stato == 401, f"{stato} {d}")
        stato, d = _budget(p_b, TOKEN_A)
        check("token A sulla porta di B: 401", stato == 401, f"{stato} {d}")
        stato, _ = _budget(p_a, "")
        check("senza token: 401", stato == 401, str(stato))

        print("\n[3] Budget e storico restano nella propria istanza")
        stato, budget_a0 = _budget(p_a, TOKEN_A)
        stato_b, budget_b0 = _budget(p_b, TOKEN_B)
        check("budget iniziale di A letto dal suo .env",
              stato == 200 and budget_a0.get("giorno") == {
                  "speso_usd": 1.25, "limite_usd": 5.0,
                  "residuo_usd": 3.75, "percentuale": 25.0,
                  "superato": False}, str(budget_a0))
        check("budget iniziale di B letto dal suo .env",
              stato_b == 200 and budget_b0.get("giorno") == {
                  "speso_usd": 0.1, "limite_usd": 0.0,
                  "residuo_usd": None, "percentuale": 0.0,
                  "superato": False}, str(budget_b0))

        stato, d = _messaggio(p_a, TOKEN_A, MSG_A1)
        check("messaggio su A con token A: 200",
              stato == 200 and d.get("risposta") == f"eco: {MSG_A1}",
              f"{stato} {d}")
        stato_a1, budget_a1 = _budget(p_a, TOKEN_A)
        stato_b1, budget_b1 = _budget(p_b, TOKEN_B)
        check("il consumo di A cambia solo il budget di A",
              stato_a1 == 200 and stato_b1 == 200
              and budget_a1["giorno"]["speso_usd"] > 1.25
              and budget_b1 == budget_b0,
              f"A {budget_a1} / B {budget_b1}")

        stato, d = _messaggio(p_b, TOKEN_B, MSG_B1)
        check("messaggio su B con token B: 200",
              stato == 200 and d.get("risposta") == f"eco: {MSG_B1}",
              f"{stato} {d}")
        stato_a2, budget_a2 = _budget(p_a, TOKEN_A)
        stato_b2, budget_b2 = _budget(p_b, TOKEN_B)
        check("il consumo di B non cambia il budget di A",
              stato_a2 == 200 and budget_a2 == budget_a1,
              f"prima {budget_a1} / dopo {budget_a2}")
        check("il consumo di B cambia il budget di B",
              stato_b2 == 200 and budget_b2["giorno"]["speso_usd"] > 0.1,
              str(budget_b2))

        storico_a = _aspetta_storico(p_a, 2)
        storico_b = _aspetta_storico(p_b, 2)
        check("lo storico di A contiene solo il messaggio di A",
              len(storico_a.get("sessioni") or []) == 1
              and _n_messaggi(storico_a) == 2
              and MSG_A1 in _titolo(storico_a),
              str(storico_a))
        check("lo storico di B contiene solo il messaggio di B",
              len(storico_b.get("sessioni") or []) == 1
              and _n_messaggi(storico_b) == 2
              and MSG_B1 in _titolo(storico_b),
              str(storico_b))
        for nome, porta, proprio, altrui in (
                ("A", p_a, MSG_A1, MSG_B1),
                ("B", p_b, MSG_B1, MSG_A1)):
            trovato = _cerca(porta, proprio)
            estraneo = _cerca(porta, altrui)
            check(f"la ricerca di {nome} vede solo i propri messaggi",
                  bool(trovato.get("risultati"))
                  and not estraneo.get("risultati"), str(estraneo))

        print("\n[4] I backup nascono separati e contengono dati propri")
        stato_a, esito_a = _backup(p_a)
        stato_b, esito_b = _backup(p_b)
        archivio_a = _percorso_backup(esito_a)
        archivio_b = _percorso_backup(esito_b)
        check("backup di A: 200 e archivio nella cartella backup di A",
              stato_a == 200 and esito_a.get("ok") is True
              and os.path.isfile(archivio_a)
              and os.path.normcase(os.path.dirname(archivio_a))
              == os.path.normcase(os.path.join(HOME_A, "backup")),
              f"{stato_a} {esito_a}")
        check("backup di B: 200 e archivio nella cartella backup di B",
              stato_b == 200 and esito_b.get("ok") is True
              and os.path.isfile(archivio_b)
              and os.path.normcase(os.path.dirname(archivio_b))
              == os.path.normcase(os.path.join(HOME_B, "backup")),
              f"{stato_b} {esito_b}")
        stato, elenco_a = _chiama(p_a, "GET", "/api/backup")
        stato_b, elenco_b = _chiama(p_b, "GET", "/api/backup")
        percorsi_a = {os.path.normcase(str(x.get("percorso") or ""))
                      for x in (elenco_a.get("archivi") or [])}
        percorsi_b = {os.path.normcase(str(x.get("percorso") or ""))
                      for x in (elenco_b.get("archivi") or [])}
        check("ciascuna istanza elenca solo il proprio backup",
              stato == 200 and stato_b == 200
              and os.path.normcase(archivio_a) in percorsi_a
              and os.path.normcase(archivio_b) not in percorsi_a
              and os.path.normcase(archivio_b) in percorsi_b
              and os.path.normcase(archivio_a) not in percorsi_b,
              f"{percorsi_a} / {percorsi_b}")
        dentro_a = _archivio_dentro(archivio_a)
        dentro_b = _archivio_dentro(archivio_b)
        check("l'archivio di A contiene il messaggio di A e non quello di B",
              MSG_A1 in dentro_a["messaggi"] and MSG_B1 not in dentro_a["messaggi"],
              dentro_a["messaggi"][:300])
        check("l'archivio di B contiene il messaggio di B e non quello di A",
              MSG_B1 in dentro_b["messaggi"] and MSG_A1 not in dentro_b["messaggi"],
              dentro_b["messaggi"][:300])
        check("l'archivio di A contiene il token di A e non quello di B",
              f"ORCHESTRA_API_TOKEN={TOKEN_A}" in dentro_a["env"]
              and TOKEN_B not in dentro_a["env"],
              dentro_a["env"][:300])
        check("l'archivio di B contiene il token di B e non quello di A",
              f"ORCHESTRA_API_TOKEN={TOKEN_B}" in dentro_b["env"]
              and TOKEN_A not in dentro_b["env"],
              dentro_b["env"][:300])
        manifesti = [
            os.path.normcase(str(d["manifesto"]
                                 .get("installazione", {}).get("dati") or ""))
            for d in (dentro_a, dentro_b)]
        check("i manifesti puntano alle rispettive cartelle dati",
              manifesti == [os.path.normcase(HOME_A), os.path.normcase(HOME_B)],
              str(manifesti))

        print("\n[5] Il ripristino di un'istanza non tocca l'altra")
        # Dopo il backup si aggiunge un messaggio a ciascuna istanza: il
        # ripristino deve toglierlo solo dall'istanza ripristinata.
        _messaggio(p_a, TOKEN_A, MSG_A2)
        _messaggio(p_b, TOKEN_B, MSG_B2)
        storico_a4 = _aspetta_storico(p_a, 4)
        storico_b4 = _aspetta_storico(p_b, 4)
        _, budget_b_prima = _budget(p_b, TOKEN_B)
        check("dopo il backup ci sono nuovi messaggi in entrambe",
              _n_messaggi(storico_a4) == 4 and _n_messaggi(storico_b4) == 4,
              f"{storico_a4} / {storico_b4}")

        _ferma(istanza_a)
        istanza_a = None
        stato, _ = _budget(p_b, TOKEN_B)
        check("mentre A e' ferma, B continua a rispondere", stato == 200,
              str(stato))
        esito = subprocess.run(
            [sys.executable, "-m", "orchestra.cli", "restore", archivio_a],
            cwd=ROOT, env=_env_istanza(HOME_A, PROGETTO_A, p_a),
            capture_output=True, text=True, timeout=90,
        )
        check("restore di A: comando riuscito", esito.returncode == 0,
              (esito.stderr or esito.stdout)[-600:])
        check("il ripristino di A crea la sicurezza solo in A",
              len(_file_backup(HOME_A)) == 2
              and len(_file_backup(HOME_B)) == 1,
              f"A {_file_backup(HOME_A)} / B {_file_backup(HOME_B)}")

        istanza_a = _avvia("a2", HOME_A, PROGETTO_A, p_a)
        pronta, errore = _attendi(istanza_a)
        check("A riparte dopo il ripristino", pronta, errore)
        if pronta:
            stato, d = _budget(p_a, TOKEN_A)
            check("dopo il ripristino A accetta il token di A",
                  stato == 200, f"{stato} {d}")
            storico_a_dopo = _aspetta_storico(p_a, 2)
            check("lo storico di A torna quello del backup",
                  len(storico_a_dopo.get("sessioni") or []) == 1
                  and _n_messaggi(storico_a_dopo) == 2
                  and MSG_A1 in _titolo(storico_a_dopo)
                  and MSG_A2 not in _titolo(storico_a_dopo),
                  str(storico_a_dopo))
            estraneo = _cerca(p_a, "dopo il backup")
            check("dopo il ripristino A non trova il messaggio aggiunto",
                  not estraneo.get("risultati"), str(estraneo))
            _, budget_a_ripristinato = _budget(p_a, TOKEN_A)
            check("il budget di A torna quello del backup",
                  budget_a_ripristinato == budget_a2,
                  f"atteso {budget_a2} / letto {budget_a_ripristinato}")
            _, budget_b_durante = _budget(p_b, TOKEN_B)
            _, storico_b_dopo = _storico(p_b)
            check("il ripristino di A non cambia storico e budget di B",
                  budget_b_durante == budget_b_prima
                  and len(storico_b_dopo.get("sessioni") or []) == 1
                  and _n_messaggi(storico_b_dopo) == 4
                  and MSG_B1 in _titolo(storico_b_dopo),
                  f"{budget_b_durante} / {storico_b_dopo}")

        print("\n[6] Anche il ripristino di B resta confinato a B")
        _ferma(istanza_b)
        istanza_b = None
        esito_b = subprocess.run(
            [sys.executable, "-m", "orchestra.cli", "restore", archivio_b],
            cwd=ROOT, env=_env_istanza(HOME_B, PROGETTO_B, p_b),
            capture_output=True, text=True, timeout=90,
        )
        check("restore di B: comando riuscito", esito_b.returncode == 0,
              (esito_b.stderr or esito_b.stdout)[-600:])
        istanza_b = _avvia("b2", HOME_B, PROGETTO_B, p_b)
        pronta_b, errore_b = _attendi(istanza_b)
        check("B riparte dopo il ripristino", pronta_b, errore_b)
        if pronta_b:
            storico_b_ripristinato = _aspetta_storico(p_b, 2)
            check("lo storico di B torna quello del backup",
                  len(storico_b_ripristinato.get("sessioni") or []) == 1
                  and _n_messaggi(storico_b_ripristinato) == 2
                  and MSG_B1 in _titolo(storico_b_ripristinato),
                  str(storico_b_ripristinato))
            _, budget_b_ripristinato = _budget(p_b, TOKEN_B)
            check("il budget di B torna quello del backup",
                  budget_b_ripristinato == budget_b2,
                  f"atteso {budget_b2} / letto {budget_b_ripristinato}")
            _, budget_a_finale = _budget(p_a, TOKEN_A)
            _, storico_a_finale = _storico(p_a)
            check("il ripristino di B non cambia A, ancora accesa",
                  istanza_a["proc"].poll() is None
                  and budget_a_finale == budget_a2
                  and _n_messaggi(storico_a_finale) == 2,
                  f"{budget_a_finale} / {storico_a_finale}")
            check("i backup finali restano nelle rispettive cartelle",
                  len(_file_backup(HOME_A)) == 2
                  and len(_file_backup(HOME_B)) == 2)
finally:
    for _istanza in list(ATTIVE):
        _ferma(_istanza)
    check("tutti i processi di prova sono fermi",
          all(proc.poll() is not None for proc in AVVIATI))
    check("la cartella temporanea e' stata rimossa",
          _rimuovi_base(), BASE)

print("\n" + "=" * 60)
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI: " + ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
