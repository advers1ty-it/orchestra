"""Il contratto dei tool: schema, firma, profili e liste in un posto solo.

La sonda dell'audit ha trovato in pochi secondi due scostamenti (`memoria`
con un parametro `utile` fuori schema, `immagine` con un alias non
dichiarato) e ha confermato che il resto e' allineato. Il difetto non era
nei singoli tool: era che **nessun test confrontava schema e firma**. Qui
il confronto e' la regola, e un tool nuovo non puo' divergere in silenzio.

C'e' anche il comportamento del loop che nessun test copriva: un tool che
riporta `ERRORE: ...` come TESTO e' un fallimento, non un successo. Senza,
il circuit breaker non lo vede, la card nella chat mostra "ok" verde e
`tool_errors` non lo conta — la stessa famiglia del figlio fermo a zero
passi, un guasto che a monte sembra un successo.
"""

import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra import parallelo, piano, profili  # noqa: E402
from orchestra.agent import Agent, LoopConfig  # noqa: E402
from orchestra.cache_tool import TOOL_PURI  # noqa: E402
from orchestra.tools import default_registry  # noqa: E402
from orchestra.types import Tool, ToolRegistry, ToolResult  # noqa: E402

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


registry = default_registry()
nomi = set(registry.all_names())

print(f"[1] Il registro ({len(nomi)} tool), i profili e le liste per nome")
check("ogni tool ha una descrizione",
      all((registry.get(n).description or "").strip() for n in nomi))
check("ogni nome e' nel formato dei tool",
      all(n.replace("_", "").isalnum() and n == n.lower() for n in nomi))
for profilo, insieme in profili._PROFILI.items():
    check(f"profilo '{profilo}': nessun nome ignoto", not (insieme - nomi),
          str(sorted(insieme - nomi)))
check("'pieno' contiene tutti i tool", nomi <= profili._PROFILI["pieno"],
      str(sorted(nomi - profili._PROFILI["pieno"])))
check("nessun tool resta fuori da ogni profilo",
      not (nomi - set().union(*profili._PROFILI.values())),
      str(sorted(nomi - set().union(*profili._PROFILI.values()))))
for etichetta, insieme in (
        ("piano", piano.TOOL_CHE_CAMBIANO),
        ("parallelo", parallelo.SOLA_LETTURA),
        ("cache", TOOL_PURI)):
    check(f"{etichetta}: nessun nome fantasma", not (set(insieme) - nomi),
          str(sorted(set(insieme) - nomi)))
check("un tool che scrive non sta fra quelli in parallelo",
      not (parallelo.SOLA_LETTURA & piano.TOOL_CHE_CAMBIANO),
      str(sorted(parallelo.SOLA_LETTURA & piano.TOOL_CHE_CAMBIANO)))
# I tool del browser navigano UNA sessione CDP condivisa: in parallelo si
# ruberebbero la pagina. La regressione ha un controllo esplicito.
check("i tool del browser non girano in parallelo",
      not ({"browser_render", "browser_screenshot"} &
           parallelo.SOLA_LETTURA))

print("\n[2] Lo schema dichiara quello che la firma accetta")
for nome in sorted(nomi):
    tool = registry.get(nome)
    schema = tool.schema or {}
    check(f"{nome}: schema object", schema.get("type") == "object",
          str(schema.get("type")))
    proprieta = set((schema.get("properties") or {}).keys())
    obbligatori_schema = set(schema.get("required") or [])
    check(f"{nome}: required dichiarati",
          obbligatori_schema <= proprieta,
          str(sorted(obbligatori_schema - proprieta)))
    try:
        parametri = inspect.signature(tool.handler).parameters
    except (TypeError, ValueError):
        continue
    if any(p.kind == p.VAR_KEYWORD for p in parametri.values()):
        continue
    accettati = {p for p, v in parametri.items()
                 if v.kind in (v.POSITIONAL_OR_KEYWORD, v.KEYWORD_ONLY)}
    check(f"{nome}: lo schema e la firma hanno gli stessi nomi",
          proprieta == accettati,
          f"schema={sorted(proprieta)} firma={sorted(accettati)}")
    obbligatori_python = {p for p, v in parametri.items()
                          if v.kind in (v.POSITIONAL_OR_KEYWORD,
                                        v.KEYWORD_ONLY)
                          and v.default is v.empty}
    check(f"{nome}: un obbligatorio in Python e' required",
          obbligatori_python <= obbligatori_schema,
          str(sorted(obbligatori_python - obbligatori_schema)))

print("\n[3] Un ERRORE riportato come testo e' un fallimento")
agente = Agent(provider=None, registry=ToolRegistry(), system_prompt="SYS",
               config=LoopConfig())


def prova(handler, args=None):
    reg = ToolRegistry()
    reg.register(Tool(name="prova", description="x",
                      schema={"type": "object", "properties": {}},
                      handler=handler))
    agente.registry = reg
    return agente._execute_tool("prova", args or {})


_, ok, _, _ = prova(lambda: "ERRORE: file non trovato")
check("un 'ERRORE: ...' e' un fallimento", ok is False)
_, ok, _, _ = prova(lambda: "TIMEOUT dopo 60s: comando interrotto")
check("un 'TIMEOUT ...' e' un fallimento", ok is False)
_, ok, _, _ = prova(lambda: "Errore nella memoria: indice assente")
check("un 'Errore ...' e' un fallimento", ok is False)
testo, ok, _, _ = prova(lambda: "fatto")
check("un risultato normale e' un successo", ok is True and testo == "fatto")
_, ok, _, _ = prova(lambda: ToolResult(text="ERRORE: non trovo l'immagine",
                                       ok=False))
check("un ToolResult con ok=False e' un fallimento", ok is False)
_, ok, _, _ = prova(lambda: ToolResult(text="immagine montata"))
check("un ToolResult senza ok e' un successo", ok is True)


def scoppia():
    return "x" + 1  # noqa: B018 - un TypeError DENTRO il tool, non nella firma


testo, ok, _, _ = prova(scoppia)
check("un TypeError dentro il tool non e' un errore di argomenti",
      ok is False and "DI ARGOMENTI" not in testo
      and "ERRORE durante l'esecuzione" in testo, testo[:80])


def firma(nome: str = "") -> str:
    return nome


testo, ok, _, _ = prova(firma, {"nome_sbagliato": "x"})
check("un argomento davvero sbagliato lo dice con il nome giusto",
      ok is False and "ERRORE DI ARGOMENTI" in testo and "Accetta: nome" in testo,
      testo[:90])

print("\n" + "=" * 60)
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
    sys.exit(1)
