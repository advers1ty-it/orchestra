"""La porta del server di test non deve avere un valore predefinito.

Il difetto che questo test chiude: le suite HTTP prendevano la porta con
`os.environ.get("ORCHESTRA_TEST_PORT", "8737")`. Dentro `run_all.py` la
variabile c'e' sempre, quindi la CI era al sicuro; lanciate a mano, no.
Su una macchina dove l'applicazione e' accesa, quelle suite parlavano con
l'istanza dell'utente: e' successo, e una suite ha importato skill di
prova e svuotato il cestino vero.

Qui si verificano due cose:

1. senza la variabile, ogni suite che parla col server esce con il codice
   2 e un messaggio che la nomina, senza provare a connettersi a niente;
2. nessun file di test contiene piu' quel valore predefinito, cosi' la
   forma sbagliata non rientra da una suite nuova.

Il test non ha bisogno di un server: i figli si fermano prima di aprire
un socket.
"""

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA_TEST = os.path.join(HERE, "_dati_test")

PASS, FAIL = [], []

# Il valore predefinito che non deve piu' esistere: `get("ORCHESTRA_TEST_PORT",
# "8737")`, o qualunque altro numero scritto come ripiego.
PREDEFINITO = re.compile(
    r"""ORCHESTRA_TEST_PORT["']\s*,\s*["']\d+""")

# Ancorata alla riga: dentro questo file la stessa stringa compare come
# testo da cercare, e un `in` la scambierebbe per un import vero.
IMPORTA_PORTA = re.compile(r"^\s*from _porta import", re.MULTILINE)


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def suite_con_porta():
    """Le suite che importano `_porta`: sono quelle da controllare."""
    trovate = []
    for nome in sorted(os.listdir(HERE)):
        if not (nome.startswith("test_") and nome.endswith(".py")):
            continue
        percorso = os.path.join(HERE, nome)
        with open(percorso, encoding="utf-8") as f:
            if IMPORTA_PORTA.search(f.read()):
                trovate.append(nome)
    return trovate


def esegui(nome, extra=None):
    """Lancia una suite senza la variabile, come farebbe un utente."""
    env = dict(os.environ)
    env.pop("ORCHESTRA_TEST_PORT", None)
    # ORCHESTRA_BASE scavalcherebbe `_porta` in test_menu_punteggi: qui
    # si verifica il caso "nessuna indicazione", quindi si toglie pure.
    env.pop("ORCHESTRA_BASE", None)
    # Se una suite fa qualcosa prima della guardia, non deve toccare i
    # dati dell'utente: la home e' quella dei test, come nel runner.
    env["ORCHESTRA_HOME"] = DATA_TEST
    if extra:
        env.update(extra)
    return subprocess.run(
        [sys.executable, os.path.join(HERE, nome)],
        cwd=ROOT, env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120)


print("[1] Le suite che parlano col server sono quelle previste")
suite = suite_con_porta()
check("almeno otto suite usano _porta", len(suite) >= 8, str(suite))
for nome in suite:
    print(f"    {nome}")


print("\n[2] Senza ORCHESTRA_TEST_PORT escono subito, senza connettersi")
for nome in suite:
    esito = esegui(nome)
    uscita = (esito.stdout or "") + (esito.stderr or "")
    check(f"{nome}: esce con 2", esito.returncode == 2,
          f"exit {esito.returncode}: {uscita.strip()[:160]}")
    check(f"{nome}: nomina la variabile", "ORCHESTRA_TEST_PORT" in uscita,
          uscita.strip()[:160])


print("\n[3] Il messaggio dice cosa fare")
esito = esegui(suite[0]) if suite else None
uscita = ((esito.stdout or "") + (esito.stderr or "")) if esito else ""
check("spiega che non usa la 8737", "8737" in uscita, uscita[:200])
check("manda al runner", "run_all.py" in uscita, uscita[:200])
check("l'avviso va su stderr", "ORCHESTRA_TEST_PORT" in (esito.stderr or ""))


print("\n[4] Con la variabile impostata la porta e' quella")
prova = subprocess.run(
    [sys.executable, "-c",
     "import _porta; print(_porta.porta_test())"],
    cwd=HERE, capture_output=True, text=True, encoding="utf-8",
    errors="replace", timeout=60,
    env=dict(os.environ, ORCHESTRA_TEST_PORT="8123"))
check("legge la porta passata", (prova.stdout or "").strip() == "8123",
      (prova.stdout or "") + (prova.stderr or ""))

# Un valore non numerico non deve diventare una porta a caso.
prova = subprocess.run(
    [sys.executable, "-c",
     "import _porta; _porta.porta_test()"],
    cwd=HERE, capture_output=True, text=True, encoding="utf-8",
    errors="replace", timeout=60,
    env=dict(os.environ, ORCHESTRA_TEST_PORT="ottantasette"))
check("un valore non numerico e' rifiutato", prova.returncode == 2,
      f"exit {prova.returncode}")


print("\n[5] Nessun file di test contiene piu' il valore predefinito")
colpevoli = []
for nome in sorted(os.listdir(HERE)):
    if not (nome.startswith("test_") and nome.endswith(".py")):
        continue
    if nome == os.path.basename(__file__):
        # Qui la forma sbagliata c'e' apposta, come esempio da riconoscere
        # (vedi l'ultimo controllo): non e' una suite che parla col server.
        continue
    percorso = os.path.join(HERE, nome)
    with open(percorso, encoding="utf-8") as f:
        for riga, testo in enumerate(f, 1):
            if PREDEFINITO.search(testo):
                colpevoli.append(f"{nome}:{riga}")
check("nessuna suite ripiega su una porta scritta a mano",
      not colpevoli, str(colpevoli))

# Il controllo non deve essere vuoto per costruzione: se la regex non
# riconoscesse la forma vera, sarebbe verde sempre.
finta = 'PORT = int(os.environ.get("ORCHESTRA_TEST_PORT", "8737"))'
check("il controllo riconosce la forma sbagliata",
      bool(PREDEFINITO.search(finta)), "la regex non vede il difetto")

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
