"""Test dell'eval harness, senza chiamare l'API.

L'harness riusa il benchmark, quindi qui si verifica il cablaggio:
varianti, task filtrati, inoltro dei parametri e metrica per variante.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra.benchmark import RunResult, Task  # noqa: E402
from orchestra.eval import VarianteEval, esegui_eval, render_report  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'OK  ' if cond else 'FAIL'} {name}" + (f" — {detail}" if detail and not cond else ""))


def make_task(tid):
    return Task(id=tid, category="code", prompt="x",
                verify=lambda w: (True, "ok"))


def fake_run_task(task, **kw):
    label = kw["label"]
    passed = (label == "strict")
    return RunResult(
        model=label, task_id=task.id, category=task.category,
        passed=passed, detail="", seconds=1.0, prompt_tokens=0,
        completion_tokens=10, cost_usd=0.0, tool_calls=1,
        tool_errors=0, stopped_because="risposta_finale",
    )


# ------------------------------------------------------------------ task filtrati
print("\n[1] I task filtrati per variante non trascinano la lista base")
import orchestra.eval as ev_mod

ev_mod.run_task = fake_run_task
tasks = [make_task("code_fib"), make_task("code_dedup")]
report = esegui_eval(
    [VarianteEval(nome="v1", task_ids=["code_dedup"])],
    provider_name="p", model="m", env={}, tasks=tasks, repeat=1,
)
check("task_ids contiene solo il filtrato",
      report.task_ids == ["code_dedup"], report.task_ids)
check("una sola run per il filtrato",
      report.dettagli["v1"]["all_results"] == 1,
      report.dettagli["v1"]["all_results"])


# ------------------------------------------------------------------ context_limit
print("\n[2] context_limit della variante arriva a run_task")
seen = []


def fake_ctx(task, **kw):
    seen.append(kw.get("context_limit"))
    return fake_run_task(task, **kw)


ev_mod.run_task = fake_ctx
report = esegui_eval(
    [VarianteEval(nome="vctx", context_limit=1234)],
    provider_name="p", model="m", env={}, tasks=[make_task("code_fib")],
    repeat=1,
)
check("context_limit inoltrato", seen == [1234], seen)


# ------------------------------------------------------------------ metrica per variante
print("\n[3] punteggio_unico calcolato sull'insieme delle varianti")
ev_mod.run_task = fake_run_task
tasks = [make_task("code_fib")]
report = esegui_eval(
    [VarianteEval(nome="baseline"), VarianteEval(nome="strict")],
    provider_name="p", model="m", env={}, tasks=tasks, repeat=1,
)
check("metrica baseline corretta (con correzione per prove scarse)",
      report.metriche["baseline"] == 40.0, report.metriche["baseline"])
check("metrica strict corretta",
      report.metriche["strict"] == 60.0, report.metriche["strict"])
check("confronto valido",
      report.confrontabili is True, report.confrontabili)
testo = render_report(report)
check("report contiene i nomi delle varianti",
      "baseline" in testo and "strict" in testo)


# ------------------------------------------------------------------ riepilogo
print(f"\n{'=' * 60}")
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    for f in FAIL:
        print(f"  - {f}")
    sys.exit(1)
