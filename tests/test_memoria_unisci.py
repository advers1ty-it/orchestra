"""Risoluzione del provider attivo in `ottimizza` (unione LLM).

Il tool `memoria` non riceve il provider come argomento: lo prende dalla
sessione attiva su questo thread. Se non c'è sessione (o provider), l'unione
si disabilita e la potatura prosegue.

Niente rete: provider finto.
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

os.environ["ORCHESTRA_HOME"] = tempfile.mkdtemp(prefix="orch-test-unisci-")

from orchestra import LLMResponse  # noqa: E402
from orchestra import memoria as memoria_mod  # noqa: E402
from orchestra.session import _CORRENTE, Session  # noqa: E402
from orchestra.tools.memoria import tool_memoria  # noqa: E402

PASS, FAIL = [], []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


class ProviderFinto:
    name = "finto"
    model = "finto-1"
    calls = 0

    def __init__(self):
        self.calls = 0

    def chat(self, messages, tools=None, **kw):
        self.calls += 1
        return LLMResponse(content="fatto fuso unico")


# ---------------------------------------------------------------------------
print("\n[1] Con sessione attiva: unisci chiama il provider e propone unioni")

prov = ProviderFinto()

class AgenteFinto:
    pass

agente = AgenteFinto()
agente.provider = prov

session = Session.__new__(Session)
session.agent = agente
session.progetto = ""
session._lock = threading.RLock()
_CORRENTE.sess = session

m = memoria_mod.memoria()
m.aggiungi("Il gestore si chiama Mario", origine="t", progetto="")
m.aggiungi("Il gestore si chiama Mario Rossi", origine="t", progetto="")

tool = tool_memoria()
out = tool.handler(azione="ottimizza", unisci=True, dry_run=True)
check("il provider è stato chiamato", prov.calls > 0, str(prov.calls))
check("vengono proposte unioni", "Unioni proposte" in out, out[-200:])

# ---------------------------------------------------------------------------
print("\n[2] Senza sessione: unisci si disabilita, la potatura prosegue")

_CORRENTE.sess = None

m2 = memoria_mod.memoria()
m2.aggiungi("Fatto mai usato vecchio", origine="t", progetto="")

tool2 = tool_memoria()
out2 = tool2.handler(azione="ottimizza", unisci=True, dry_run=True)
check("nessun errore", "Errore" not in out2, out2[:120])
check("la potatura gira", "Ottimizzazione" in out2, out2[:120])
check("nessuna unione proposta", "Unioni proposte" not in out2, out2[-120:])

# cleanup
_CORRENTE.sess = None

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
PY