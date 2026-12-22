"""Tool cron: gestire job programmati (crea, modifica, elimina, esegui, lista).

Un solo tool con un parametro `azione` per non moltiplicare i tool nel prompt.
"""

from __future__ import annotations

import json
from typing import Any

from ..types import Tool
import orchestra.cron as cron_mod


def _j(obj: Any) -> str:
    try:
        return json.dumps(obj, ensure_ascii=False, indent=2)
    except Exception:
        return str(obj)


def tool_cron() -> Tool:
    def handler(
        azione: str = "lista",
        id: str = "",
        nome: str = "",
        schedule: str = "",
        action_type: str = "",
        objective: str = "",
        profile: str | None = None,
        command: str = "",
        enabled: bool | None = None,
    ) -> str:
        azione = (azione or "lista").strip().lower()
        try:
            if azione in ("lista", "list", "elenca"):
                jobs = cron_mod.list_jobs()
                if not jobs:
                    return "Nessun job cron."
                out = []
                for j in jobs:
                    out.append(f"{j.get('id')} | {j.get('nome')} | {j.get('schedule')} | "
                               f"{'on' if j.get('enabled') else 'off'} | next={j.get('next_run')} | "
                               f"last={j.get('last_status')} ({j.get('last_run')})")
                return "\n".join(out)

            if azione in ("stato", "status", "scheduler"):
                return _j(cron_mod.scheduler_status())
            if azione in ("autostart_stato", "autostart_status", "autostart"):
                import orchestra.autostart as as_mod
                return _j(as_mod.info())
            if azione in ("autostart_on", "autostart_attiva", "autostart_enable"):
                import orchestra.autostart as as_mod
                ok = as_mod.abilita()
                return "autostart attivato" if ok else "autostart non disponibile"
            if azione in ("autostart_off", "autostart_disattiva", "autostart_disable"):
                import orchestra.autostart as as_mod
                ok = as_mod.disabilita()
                return "autostart disattivato" if ok else "autostart non disponibile"

            if azione in ("avvia_scheduler", "start_scheduler", "avvia"):
                ok = cron_mod.scheduler_start()
                return "scheduler cron avviato" if ok else "scheduler cron gia' attivo"

            if azione in ("ferma_scheduler", "stop_scheduler", "ferma"):
                cron_mod.scheduler_stop()
                return "scheduler cron fermato"

            if azione in ("crea", "create", "aggiungi", "add"):
                tipo = action_type or "goal"
                if tipo == "shell":
                    action = {"command": command}
                else:
                    action = {"objective": objective,
                              "profile": profile or "auto"}
                job = cron_mod.crea(
                    nome, schedule, tipo, action,
                    enabled=True if enabled is None else enabled)
                return f"job creato: {job.get('id')} ({job.get('nome')}) next={job.get('next_run')}"

            if azione in ("modifica", "update", "mod"):
                if not id:
                    return "ERRORE: id richiesto"
                campi = {}
                if nome:
                    campi["nome"] = nome
                if schedule:
                    campi["schedule"] = schedule
                if action_type:
                    campi["action_type"] = action_type
                if objective or command:
                    # Il tipo si deduce da cosa e' stato passato: cambiare
                    # solo il comando di un job shell non deve trasformarlo
                    # in un goal (e fallire con "obiettivo mancante").
                    tipo = action_type or ("shell" if command else "goal")
                    campi["action_type"] = tipo
                    if tipo == "shell":
                        campi["action"] = {"command": command}
                    else:
                        # `profile` e' None quando non e' stato passato:
                        # in quel caso cron.aggiorna conserva quello del
                        # job invece di riportarlo al default "auto".
                        nuova = {"objective": objective}
                        if profile:
                            nuova["profile"] = profile
                        campi["action"] = nuova
                # Solo se e' stato chiesto: `enabled` e' un booleano, e un
                # default True rimetteva in moto un job che l'utente aveva
                # spento, senza che la modifica lo riguardasse.
                if enabled is not None:
                    campi["enabled"] = bool(enabled)
                j = cron_mod.aggiorna(id, **campi)
                if j is None:
                    return "ERRORE: job sconosciuto"
                return f"job aggiornato: {j.get('id')} next={j.get('next_run')}"

            if azione in ("elimina", "delete", "rimuovi", "remove"):
                if not id:
                    return "ERRORE: id richiesto"
                ok = cron_mod.elimina(id)
                return "eliminato" if ok else "ERRORE: job sconosciuto"

            if azione in ("abilita", "enable"):
                if not id:
                    return "ERRORE: id richiesto"
                ok = cron_mod.abilita(id, True)
                return "abilitato" if ok else "ERRORE: job sconosciuto"

            if azione in ("disabilita", "disable"):
                if not id:
                    return "ERRORE: id richiesto"
                ok = cron_mod.abilita(id, False)
                return "disabilitato" if ok else "ERRORE: job sconosciuto"

            if azione in ("esegui", "run", "run_now", "esegui_ora"):
                if not id:
                    return "ERRORE: id richiesto"
                r = cron_mod.esegui_job(id)
                return _j(r)

            if azione in ("dettagli", "get", "dettaglio"):
                if not id:
                    return "ERRORE: id richiesto"
                j = cron_mod.get(id)
                if not j:
                    return "ERRORE: job sconosciuto"
                return _j(j)

            return ("ERRORE: azione sconosciuta. Usa: lista, crea, modifica, elimina, "
                    "abilita, disabilita, esegui, dettagli, stato, avvia_scheduler, "
                    "ferma_scheduler.")
        except Exception as e:  # noqa: BLE001
            return f"ERRORE: {type(e).__name__}: {e}"

    return Tool(
        name="cron",
        description=("Manages scheduled jobs (cron): create, edit and delete jobs that "
                     "run objectives or shell commands on a schedule (5-field cron "
                     "expression, or the shortcuts @daily, @hourly, @weekly, @monthly, "
                     "@yearly, @reboot). Actions: lista, crea, modifica, elimina, abilita, "
                     "disabilita, esegui, dettagli, stato, avvia_scheduler, "
                     "ferma_scheduler (list, create, edit, delete, enable, disable, run "
                     "now, details, status, start/stop scheduler)."),
        schema={
            "type": "object",
            "properties": {
                "azione": {"type": "string",
                           "enum": ["lista", "crea", "modifica", "elimina",
                                    "abilita", "disabilita", "esegui",
                                    "dettagli", "stato", "avvia_scheduler",
                                    "ferma_scheduler", "autostart_stato",
                                    "autostart_on", "autostart_off"],
                           "description": "The action to run: lista|crea|modifica|elimina|abilita|disabilita|esegui|dettagli|stato|avvia_scheduler|ferma_scheduler|autostart_* (list|create|edit|delete|enable|disable|run|details|status|start/stop scheduler; autostart_* is the start-at-login entry)."},
                "id": {"type": "string", "description": "Job id (for modifica/elimina/esegui/dettagli)."},
                "nome": {"type": "string", "description": "Job name."},
                "schedule": {"type": "string", "description": "5-field cron expression or a shortcut (@daily, @hourly, @weekly, @monthly, @yearly, @reboot)."},
                "action_type": {"type": "string", "description": "goal or shell: what the job runs. For crea the default is goal; for modifica omit it to leave the job type unchanged."},
                "objective": {"type": "string", "description": "Objective to run (when action_type=goal)."},
                "profile": {"type": "string", "description": "Tool profile for the goal (auto/base/ricerca/skill/pieno). For modifica, omit it to leave the job's current profile unchanged."},
                "command": {"type": "string", "description": "Shell command (when action_type=shell)."},
                "enabled": {"type": "boolean", "description": "Whether the job is enabled. For crea the default is true; for modifica omit it to leave the job as it is."},
            },
            "required": [],
        },
        handler=handler,
    )
