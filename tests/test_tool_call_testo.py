"""La chiamata tool scritta come testo non deve passare per risposta finale.

Visto dal vivo con Qwen3 servito da colibri: il modello scrive
`<tool_call>…<function=leggi_file>` nel content, `tool_calls` resta
vuoto, e il gateway non lo converte. Senza controllo il blocco diventa
la risposta finale: nessun tool eseguito e un turno che sembra riuscito.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["ORCHESTRA_ROOT"] = ROOT

from orchestra.agent import Agent, LoopConfig  # noqa: E402
from orchestra.tools import default_registry  # noqa: E402
from orchestra.types import LLMResponse, ToolCall  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'OK  ' if cond else 'FAIL'} {name}"
          + (f" — {detail}" if detail and not cond else ""))


class Provider:
    name = "fake"
    model = "fake/modello"

    def __init__(self, risposte):
        self.risposte = list(risposte)
        self.chiamate = 0

    def chat(self, messages, tools=None, **kw):
        self.chiamate += 1
        return self.risposte.pop(0) if self.risposte else LLMResponse(
            content="fatto", model=self.model)


BLOCCATO = ("<tool_call>\n<function=leggi_file>\n<parameter=path>note.txt"
            "</parameter>\n</function>")

print("[1] Il blocco <tool_call> nel content chiude con motivo suo")

eventi = []
prov = Provider([LLMResponse(content=BLOCCATO, model="fake/modello",
                             prompt_tokens=4, completion_tokens=3)])
ag = Agent(prov, default_registry(), "test", LoopConfig(max_iterations=6),
           on_event=lambda k, d: eventi.append(k))
ag.run("leggi note.txt")
check("esito tool_call_testo", ag.state.stopped_because == "tool_call_testo",
      f"esito: {ag.state.stopped_because!r}")
check("evento tool_call_testo emesso", "tool_call_testo" in eventi,
      f"eventi: {sorted(set(eventi))}")
check("nessun tool eseguito", ag.state.tool_calls_made == 0,
      f"tool: {ag.state.tool_calls_made}")

print("\n[2] Anche il solo <function= basta")
prov2 = Provider([LLMResponse(content="<function=leggi_file>", model="fake/modello",
                              prompt_tokens=4, completion_tokens=3)])
ag2 = Agent(prov2, default_registry(), "test", LoopConfig(max_iterations=6))
ag2.run("leggi note.txt")
check("esito tool_call_testo", ag2.state.stopped_because == "tool_call_testo",
      f"esito: {ag2.state.stopped_because!r}")

print("\n[3] Una risposta normale resta risposta_finale")
prov3 = Provider([LLMResponse(content="Ecco la risposta: 42.", model="fake/modello",
                              prompt_tokens=4, completion_tokens=3)])
ag3 = Agent(prov3, default_registry(), "test", LoopConfig(max_iterations=6))
ag3.run("dimmi la risposta")
check("esito risposta_finale", ag3.state.stopped_because == "risposta_finale",
      f"esito: {ag3.state.stopped_because!r}")

print("\n[4] Un tool_calls vero non viene toccato")
tc = ToolCall(id="c1", name="calculate", arguments='{"expression": "1+1"}')
prov4 = Provider([
    LLMResponse(content="", tool_calls=[tc], model="fake/modello",
                prompt_tokens=4, completion_tokens=3),
    LLMResponse(content="Il risultato e' 2.", model="fake/modello",
                prompt_tokens=4, completion_tokens=3),
])
ag4 = Agent(prov4, default_registry(), "test", LoopConfig(max_iterations=6))
ag4.run("quanto fa 1+1")
check("il tool e' stato eseguito", ag4.state.tool_calls_made == 1,
      f"tool: {ag4.state.tool_calls_made}")
check("esito risposta_finale", ag4.state.stopped_because == "risposta_finale",
      f"esito: {ag4.state.stopped_because!r}")

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
