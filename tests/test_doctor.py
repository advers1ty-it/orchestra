"""Test del doctor: la diagnosi di configurazione e connessione.

Due difetti trovati il 29/12/2026, e sono i due che questo test chiude:

1. Con un provider locale (colibri, ollama, lmstudio) il doctor diceva
   "manca " con il nome vuoto e "configurazione incompleta": la chiave
   non esiste, e la sua assenza non e' un requisito.
2. Il pannello Diagnosi lancia `doctor` in un subprocess e ne mostra
   l'output in una textarea: i codici ANSI arrivavano all'utente come
   testo (`[1m`, `[32m`).

Nessuna rete: `build_provider` e `local_models` sono sostituiti da finte.
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra import cli  # noqa: E402
from orchestra import providers  # noqa: E402
from orchestra.rotte_sistema import _senza_ansi  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'OK  ' if cond else 'FAIL'} {name}" + (f" — {detail}" if detail and not cond else ""))


class _FakeProvider:
    def __init__(self, models):
        self._models = models

    def list_models(self):
        return list(self._models)


def _doctor(env, models):
    """Esegue cmd_doctor in processo con un provider finto. Torna (uscita, testo)."""
    orig_env = cli._env
    orig_build = cli.build_provider
    orig_local = providers.local_models
    cli._env = lambda: dict(env)
    cli.build_provider = lambda *a, **k: _FakeProvider(models)
    providers.local_models = lambda *a, **k: []
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            code = cli.cmd_doctor(None)
    finally:
        cli._env = orig_env
        cli.build_provider = orig_build
        providers.local_models = orig_local
    return code, buf.getvalue()


print("\n[1] Provider locale: nessuna chiave richiesta")
code, out = _doctor({"ORCHESTRA_PROVIDER": "colibri",
                     "ORCHESTRA_MODEL": "inkling-2-mini-colibri"},
                    ["inkling-2-mini-colibri"])
check("colibri non dice 'manca'", "manca" not in out, out[-300:])
check("colibri e' pronto", code == 0 and "pronto" in out, f"code={code}")
check("colibri elenca i modelli", "connesso a colibri: 1 modelli" in out, out[-300:])

print("\n[2] Provider con chiave: la chiave mancante e' un errore")
code, out = _doctor({"ORCHESTRA_PROVIDER": "openrouter",
                     "ORCHESTRA_MODEL": "x/y"}, ["x/y"])
check("senza chiave dice quale manca", "manca OPENROUTER_API_KEY" in out, out[-300:])
check("senza chiave non e' pronto", code == 1 and "configurazione incompleta" in out)

print("\n[3] Provider con chiave e connesso")
code, out = _doctor({"ORCHESTRA_PROVIDER": "openrouter",
                     "ORCHESTRA_MODEL": "x/y",
                     "OPENROUTER_API_KEY": "k"},
                    ["x/y", "a/b:free"])
check("connesso e conta i gratuiti",
      "connesso a openrouter: 2 modelli, 1 gratuiti" in out, out[-300:])
check("pronto", code == 0 and "pronto" in out)

print("\n[4] Il modello configurato non e' nell'elenco: avviso")
code, out = _doctor({"ORCHESTRA_PROVIDER": "openrouter",
                     "ORCHESTRA_MODEL": "x/refuso",
                     "OPENROUTER_API_KEY": "k"}, ["x/y"])
check("avvisa del modello che non risulta",
      "non risulta nell'elenco: x/refuso" in out, out[-300:])
check("l'avviso non rende la config incompleta", code == 0)

print("\n[5] Elenco vuoto: non e' 'connesso'")
code, out = _doctor({"ORCHESTRA_PROVIDER": "colibri",
                     "ORCHESTRA_MODEL": "qualcosa"}, [])
check("elenco vuoto non si chiama connesso", "connesso a" not in out, out[-300:])
check("dice che il motore e' spento o /models manca",
      "nessun modello elencato" in out, out[-300:])

print("\n[6] Provider sconosciuto")
code, out = _doctor({"ORCHESTRA_PROVIDER": "inesistente"}, [])
check("provider sconosciuto e' un errore",
      code == 1 and "provider sconosciuto" in out, out[-200:])

print("\n[7] Niente codici ANSI quando l'output viene catturato")
# Come lo lancia il pannello Diagnosi: subprocess con stdout in un tubo.
# Il .env dell'istanza non deve entrare: ORCHESTRA_HOME a una cartella vuota.
with tempfile.TemporaryDirectory(prefix="orch_doctor_") as d:
    env = dict(os.environ)
    env["ORCHESTRA_HOME"] = d
    env["ORCHESTRA_PROVIDER"] = "colibri"
    env["ORCHESTRA_MODEL"] = "inkling-2-mini-colibri"
    r = subprocess.run([sys.executable, "-m", "orchestra.cli", "doctor"],
                       capture_output=True, text=True, env=env, timeout=120)
    check("nessun ESC nell'output catturato", "\x1b" not in r.stdout,
          repr(r.stdout[:120]))
    check("il doctor parte e chiude", r.returncode == 0, r.stderr[-200:])

check("_senza_ansi toglie i codici", _senza_ansi("\x1b[1mciao\x1b[0m") == "ciao")

print(f"\n{'='*60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
