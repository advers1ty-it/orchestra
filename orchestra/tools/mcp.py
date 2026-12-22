"""Tool `mcp`: gestione client MCP (server, connessioni, tool)."""
from __future__ import annotations

import json

from ..mcp import (
    list_servers, add_server, remove_server, connect, disconnect,
    connect_all, list_tools, list_resources, list_prompts, read_resource,
    get_prompt, stato, policy_of, conferma_server,
)


def _config_pubblica(cfg: dict) -> dict:
    """La config senza segreti: il risultato del tool torna nel contesto.

    `env` e `headers` possono contenere token. Non si stampano mai: si
    dice solo quali chiavi sono state configurate, cosi' il modello puo'
    controllare il risultato senza ricevere il segreto in chat.
    """
    fuori = {k: cfg.get(k) for k in
             ("id", "name", "transport", "enabled", "url", "preset",
              "policy")
             if cfg.get(k) not in (None, "")}
    for chiave in ("env", "headers"):
        valore = cfg.get(chiave) or {}
        if isinstance(valore, dict) and valore:
            fuori[chiave + "_keys"] = sorted(str(k) for k in valore)
    return fuori


def tool_mcp():
    def handler(azione: str = "lista", **kwargs) -> str:
        a = (azione or "lista").strip().lower()
        if a in ("preset", "presets", "catalogo", "modelli"):
            from ..mcp_preset import catalogo, per_id

            pid = str(kwargs.get("preset") or "").strip()
            if not pid:
                return json.dumps(catalogo(), ensure_ascii=False, indent=2)
            p = per_id(pid)
            if p is None:
                return f"ERRORE: preset sconosciuto: {pid}"
            uno = next((x for x in catalogo() if x["id"] == p["id"]), None)
            return json.dumps(uno, ensure_ascii=False, indent=2)
        if a in ("lista", "list", "servers"):
            return json.dumps(list_servers(), ensure_ascii=False, indent=2)
        if a in ("tools", "strumenti"):
            return json.dumps(list_tools(), ensure_ascii=False, indent=2)
        if a in ("risorse", "resources"):
            return json.dumps(list_resources(kwargs.get("id")),
                              ensure_ascii=False, indent=2)
        if a in ("risorsa", "leggi_risorsa", "read_resource"):
            uri = kwargs.get("uri") or kwargs.get("risorsa")
            if not uri:
                return "ERRORE: uri richiesto"
            return read_resource(str(uri), kwargs.get("id"))
        if a in ("prompt", "prompts"):
            if kwargs.get("nome") or kwargs.get("prompt"):
                nome = kwargs.get("nome") or kwargs.get("prompt")
                return get_prompt(str(nome),
                                  kwargs.get("argomenti") or {},
                                  kwargs.get("id"))
            return json.dumps(list_prompts(kwargs.get("id")),
                              ensure_ascii=False, indent=2)
        if a in ("stato", "status"):
            return json.dumps(stato(), ensure_ascii=False, indent=2)
        if a in ("aggiungi", "add"):
            preset = str(kwargs.get("preset") or "").strip()
            if preset:
                from ..mcp_preset import configura

                try:
                    cfg = configura(preset, kwargs.get("valori") or {},
                                    nome=kwargs.get("nome"))
                except ValueError as e:
                    return f"ERRORE: {e}"
                if kwargs.get("enabled") is False:
                    cfg["enabled"] = False
                # Un extra esplicito non sostituisce il preset: si aggiunge.
                for chiave in ("env", "headers"):
                    extra = kwargs.get(chiave)
                    if isinstance(extra, dict) and extra:
                        cfg[chiave] = {**(cfg.get(chiave) or {}), **extra}
            else:
                cfg = {
                    "name": kwargs.get("nome") or kwargs.get("name"),
                    "transport": kwargs.get("transport") or "stdio",
                    "command": kwargs.get("command") or kwargs.get("comando"),
                    "args": kwargs.get("args") or kwargs.get("argomenti") or [],
                    "env": kwargs.get("env") or {},
                    "url": kwargs.get("url"),
                    "headers": kwargs.get("headers") or {},
                    "enabled": kwargs.get("enabled", True),
                }
                if not cfg["name"]:
                    return "ERRORE: nome richiesto"
                if cfg["transport"] == "stdio" and not cfg["command"]:
                    return "ERRORE: command richiesto per stdio"
                if cfg["transport"] in ("http", "sse") and not cfg["url"]:
                    return f"ERRORE: url richiesto per {cfg['transport']}"
            if cfg["transport"] == "stdio":
                # Un server stdio e' un processo locale: la policy della
                # shell vale anche qui, e serve una conferma esplicita
                # dell'utente. Senza, un bot senza `run_shell` poteva
                # aggiungere un server e farsi eseguire un comando.
                from .. import policy as policy_mod
                from ._guard import _gate
                comando = str(cfg.get("command") or "").strip()
                argomenti = [str(a) for a in (cfg.get("args") or [])]
                blocco = policy_mod.motivo_blocco(" ".join([comando] + argomenti))
                if blocco:
                    return f"NON AGGIUNTO: {blocco}"
                gate = _gate()
                if gate is None:
                    return ("NON AGGIUNTO: un server MCP stdio esegue un "
                            "programma locale; serve una conferma dell'utente.")
                dettaglio = (f"{cfg['name']}: {comando} "
                             f"{' '.join(argomenti)}")[:200]
                # Il soggetto della domanda e' il server, non il percorso
                # dell'eseguibile: un Python in Program Files non e' un
                # file di sistema che il gate deve vietare a priori.
                if not gate.chiedi_all_utente(str(cfg["name"]),
                                              "eseguire un server MCP",
                                              dettaglio):
                    return "NON AGGIUNTO: permesso non concesso."
            c = add_server(cfg)
            return "aggiunto: " + json.dumps(_config_pubblica(c),
                                              ensure_ascii=False)
        if a in ("rimuovi", "remove", "delete"):
            sid = kwargs.get("id") or kwargs.get("nome")
            if not sid:
                return "ERRORE: id/nome richiesto"
            ok = remove_server(str(sid))
            return "rimosso" if ok else "non trovato"
        if a in ("connetti", "connect"):
            sid = kwargs.get("id") or kwargs.get("nome")
            if not sid:
                return "ERRORE: id/nome richiesto"
            sid = str(sid)
            potente = policy_of(sid) == "confirm"
            if potente:
                from ._guard import _gate
                gate = _gate()
                if gate is None:
                    return ("NON CONNESSO: un server MCP con policy "
                            "'confirm' richiede una conferma esplicita "
                            "dell'utente; in questa modalita' non c'e' "
                            "nessuno a cui chiederla.")
                dettaglio = f"server: {sid} (policy confirm)"
                if not gate.chiedi_all_utente(sid, "connettere un server MCP",
                                              dettaglio):
                    return "NON CONNESSO: permesso non concesso."
            r = connect(sid)
            if potente and r.get("ok"):
                # La conferma vale per questa connessione: senza, una
                # chiamata successiva verrebbe fermata dalla policy.
                conferma_server(sid)
            return json.dumps(r, ensure_ascii=False)
        if a in ("disconnetti", "disconnect"):
            sid = kwargs.get("id") or kwargs.get("nome")
            if not sid:
                return "ERRORE: id/nome richiesto"
            ok = disconnect(str(sid))
            return "disconnesso" if ok else "non connesso"
        if a in ("connetti_tutti", "connect_all"):
            return json.dumps(connect_all(), ensure_ascii=False, indent=2)
        return ("azioni: preset, lista, tools, risorse, risorsa, prompt, "
                "stato, aggiungi, rimuovi, connetti, disconnetti, "
                "connetti_tutti")

    # Ogni parametro qui sotto aveva il TIPO e niente descrizione: lo
    # schema diceva al modello che `args` era una lista di stringhe, ma
    # non che fossero gli argomenti del processo del server. Un
    # parametro senza descrizione e' un parametro che il modello
    # riempie a caso, o omette.
    schema = {
        "type": "object",
        "properties": {
            "azione": {"type": "string", "default": "lista",
                       "enum": ["preset", "lista", "tools", "risorse",
                                "risorsa", "prompt", "stato", "aggiungi",
                                "rimuovi", "connetti", "disconnetti",
                                "connetti_tutti"],
                       "description": (
                           "What to do: preset (list ready-made bridges), "
                           "lista (list servers), tools, risorse "
                           "(resources), risorsa (read one resource), prompt, "
                           "stato (status), aggiungi (add), rimuovi (remove), "
                           "connetti (connect; for powerful local presets "
                           "requires explicit user confirmation), disconnetti (disconnect), "
                           "connetti_tutti (connect all). Default: lista."
                       )},
            "preset": {"type": "string",
                       "description": (
                           "Preset id from azione=preset, e.g. github, "
                           "supabase, notion, linear, sentry, stripe, "
                           "playwright, filesystem, remoto. With "
                           "azione=aggiungi it fills transport, command, "
                           "args, url and headers."
                       )},
            "valori": {"type": "object",
                       "description": (
                           "Values required by the preset, e.g. "
                           "{\"token\": \"...\"} or "
                           "{\"cartella\": \"D:/progetti/app\"}. Only the "
                           "fields shown by azione=preset; never invent "
                           "extra ones."
                       )},
            "nome": {"type": "string",
                     "description": (
                         "Server name (for aggiungi) or prompt name (for "
                         "prompt)."
                     )},
            "id": {"type": "string",
                   "description": (
                       "Id of an already configured server, to target it "
                       "with the other actions."
                   )},
            "transport": {"type": "string",
                          "enum": ["stdio", "http", "sse"],
                          "description": (
                              "How to reach the server: stdio (a local "
                              "process), http or sse (a URL)."
                          )},
            "command": {"type": "string",
                        "description": (
                            "Executable to launch (stdio only), e.g. "
                            "`npx` or `python`."
                        )},
            "args": {"type": "array", "items": {"type": "string"},
                     "description": (
                         "Arguments of `command`, one per item, e.g. "
                         "['-y', '@modelcontextprotocol/server-filesystem', "
                         "'D:/progetti']"
                     )},
            "env": {"type": "object",
                    "description": (
                        "Extra environment variables for the server "
                        "process, e.g. {\"API_KEY\": \"...\"}."
                    )},
            "url": {"type": "string",
                    "description": "Server URL (http and sse only)."},
            "headers": {"type": "object",
                        "description": (
                            "HTTP headers sent with every request (http "
                            "and sse), e.g. an Authorization token."
                        )},
            "uri": {"type": "string",
                    "description": (
                        "URI of the resource to read, for azione=risorsa."
                    )},
            "argomenti": {"type": "object",
                          "description": (
                              "Arguments of the prompt, for azione=prompt: "
                              "{name: value} as the prompt declares them."
                          )},
            "enabled": {"type": "boolean",
                        "description": (
                            "Whether the server starts enabled (default "
                            "true)."
                        )},
        },
    }
    from ..types import Tool
    return Tool(name="mcp", description=(
        "MCP client management: list, add and remove servers (stdio, http, "
        "sse), connect and disconnect them, list their tools, resources and "
        "prompts. Over 50 ready-made presets cover online services (GitHub, "
        "GitLab, Supabase, Neon, Notion, Atlassian, Sentry, Datadog, "
        "Cloudflare, PostHog, Stripe, PayPal), local programs (Unreal, Unity, "
        "Godot, Blender, FreeCAD, GIMP, JetBrains, Obsidian), databases "
        "(PostgreSQL, MongoDB, Redis, SQLite, Grafana) and utilities. Use "
        "azione=preset and ask only for the token, folder or project. Tools "
        "of connected servers become native tools with the mcp_ prefix."),
        schema=schema, handler=handler)
