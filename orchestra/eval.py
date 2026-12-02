"""Eval harness: confronta varianti di prompt/sistema sul benchmark esistente.

Riusa `tasks_for`, `run_task`, `punteggio_unico` e `summarize`: non
duplica le verifiche e non inventa una nuova misura. Ogni variante
gira sullo stesso insieme di task; il numero unico per variante e'
quello gia' calcolato da `punteggio_unico`, con la stessa correzione
per le prove scarse e lo stesso controllo di confrontabilita'.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .benchmark import (
    BENCH_PROMPT,
    RunResult,
    Task,
    run_task,
    tasks_for,
)
from .punteggio import punteggio_unico
from .types import ToolRegistry


@dataclass
class VarianteEval:
    """Una variante di prompt/sistema da misurare."""

    nome: str
    system_prompt: str = BENCH_PROMPT
    max_iterations: int = 10
    context_limit: int = 60_000
    registry: ToolRegistry | None = None
    task_ids: list[str] | None = None


@dataclass
class EvalReport:
    varianti: list[str]
    task_ids: list[str]
    repeat: int
    metriche: dict[str, float] = field(default_factory=dict)
    confrontabili: bool = True
    dettagli: dict[str, dict[str, Any]] = field(default_factory=dict)
    risultati_grezzi: list[RunResult] = field(default_factory=list)


def _valida_varianti(varianti: list[VarianteEval]) -> None:
    if not varianti:
        raise ValueError("serve almeno una variante")
    nomi = [v.nome for v in varianti]
    if len(set(nomi)) != len(nomi):
        raise ValueError("i nomi delle varianti devono essere unici")


def esegui_eval(
    varianti: list[VarianteEval],
    *,
    provider_name: str,
    model: str,
    env: dict[str, str],
    tasks: list[Task] | None = None,
    category: str | None = None,
    repeat: int = 1,
    throttle: float = 0.0,
    timeout_s: float = 1500.0,
    on_progress: Callable[[], None] | None = None,
) -> EvalReport:
    """Esegue l'eval e restituisce un report con una metrica per variante."""
    _valida_varianti(varianti)
    if repeat < 1:
        raise ValueError("repeat deve essere >= 1")

    if tasks is None:
        tasks = tasks_for(category)
    base_tasks = list(tasks)
    if not base_tasks:
        raise ValueError("nessun task da valutare")

    by_id = {t.id: t for t in base_tasks}
    task_lists: dict[str, list[Task]] = {}
    for v in varianti:
        if v.task_ids is None:
            task_lists[v.nome] = list(base_tasks)
        else:
            mancanti = [tid for tid in v.task_ids if tid not in by_id]
            if mancanti:
                raise ValueError(
                    f"task inesistenti per {v.nome}: {', '.join(mancanti)}"
                )
            task_lists[v.nome] = [by_id[tid] for tid in v.task_ids]

    insiemi = {frozenset(t.id for t in tls) for tls in task_lists.values()}
    confrontabili = len(insiemi) == 1

    risultati_per_variante: dict[str, list[RunResult]] = {
        v.nome: [] for v in varianti
    }
    done = 0
    for v in varianti:
        for _rep in range(repeat):
            for task in task_lists[v.nome]:
                if done and throttle > 0:
                    time.sleep(throttle)
                done += 1
                r = run_task(
                    task,
                    provider_name=provider_name,
                    model=model,
                    env=env,
                    registry=v.registry,
                    max_iterations=v.max_iterations,
                    timeout_s=timeout_s,
                    system_prompt=v.system_prompt,
                    label=v.nome,
                    context_limit=v.context_limit,
                )
                risultati_per_variante[v.nome].append(r)
                if on_progress is not None:
                    try:
                        on_progress()
                    except Exception:
                        pass

    # Il punteggio va calcolato sull'insieme di TUTTE le varianti, perche'
    # `punteggio_unico` corregge per le prove scarse tirando verso la media
    # degli altri: calcolarlo variante per variante azzererebbe il confronto.
    tutti = [r for rs in risultati_per_variante.values() for r in rs]
    pu_globale = punteggio_unico(tutti)
    modelli_globali = pu_globale.get("modelli") or {}
    confrontabili_finale = bool(
        pu_globale.get("confrontabili", confrontabili)
    )

    metriche: dict[str, float] = {}
    dettagli: dict[str, dict[str, Any]] = {}
    for v in varianti:
        rs = risultati_per_variante[v.nome]
        p = modelli_globali.get(v.nome, {}).get("punteggio")
        metriche[v.nome] = float(p) if p is not None else 0.0
        usable = [r for r in rs if not r.unusable]
        dettagli[v.nome] = {
            "passed": sum(1 for r in usable if r.passed),
            "total": len(usable),
            "all_results": len(rs),
            "seconds": round(sum(r.seconds for r in rs), 1),
            "tokens": sum(r.total_tokens for r in rs),
            "unusable": sum(1 for r in rs if r.unusable),
            "confrontabili": confrontabili_finale,
            "motivo": pu_globale.get("motivo", ""),
        }

    return EvalReport(
        varianti=[v.nome for v in varianti],
        task_ids=[t.id for t in base_tasks
                  if t.id in {x.id for tls in task_lists.values() for x in tls}],
        repeat=repeat,
        metriche=metriche,
        confrontabili=confrontabili_finale,
        dettagli=dettagli,
        risultati_grezzi=tutti,
    )


def render_report(report: EvalReport) -> str:
    """Tabella leggibile del report eval."""
    lines = []
    head = f"{'variante':<20} {'valore':>7} {'passati':>8} {'prove':>6} {'secondi':>8} {'token':>8}"
    lines.append(head)
    lines.append("-" * len(head))
    for nome in report.varianti:
        d = report.dettagli.get(nome, {})
        valore = report.metriche.get(nome, 0.0)
        passati = d.get("passed", 0)
        totali = d.get("total", 0)
        secondi = d.get("seconds", 0)
        token = d.get("tokens", 0)
        lines.append(
            f"{nome:<20} {valore:>6.1f}% {passati:>4}/{totali:<3} "
            f"{d.get('all_results', 0):>6} {secondi:>8} {token:>8}"
        )
    lines.append("")
    if report.confrontabili:
        lines.append("confronto valido: tutte le varianti sugli stessi task")
    else:
        lines.append("confronto non valido: varianti su insiemi di task diversi")
    return "\n".join(lines)