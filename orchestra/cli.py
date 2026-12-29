"""CLI di Orchestra.

Uso:
    python -m orchestra.cli run "il tuo compito"
    python -m orchestra.cli chat          (sessione interattiva)
    python -m orchestra.cli doctor        (verifica chiavi e provider)
    python -m orchestra.cli models        (modelli disponibili, filtro :free)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any

from . import __version__
from .agent import Agent, LoopConfig, valore_da_env
from .dati import CartellaVietata
from .providers import ambiente, KNOWN_PROVIDERS, NO_KEY_PROVIDERS, base_url_for, ProviderError, build_provider, load_env
from .tools import SYSTEM_PROMPT, default_registry

from .percorsi import percorso_env, porta_istanza

def _env() -> dict[str, str]:
    """Chiavi di configurazione: l'ambiente vince sul .env.

    Prima era il contrario, e la ragione era scritta li': «il file di
    config del progetto deve poter sovrascrivere senza rompere la
    shell». Era una buona intenzione, ma faceva una cosa che costa
    piu' di quanto proteggeva: non si poteva cambiare provider ne'
    modello per un comando solo, senza editare il file.

    E' successo: un test voleva provare la delega su Groq perche'
    OpenRouter rispondeva 429, e non ci e' riuscito perche' il .env
    decideva al suo posto. Non si puo' correggere da terminale una cosa
    che dipende da un file.

    Una variabile esportata per sbaglio e' un evento raro, e si vede
    subito. Il bisogno di un comando diverso dal default e' un evento
    continuo, e senza questo non c'e' modo di soddisfarlo.
    """
    return ambiente(percorso_env())


def _config(env: dict[str, str]) -> LoopConfig:
    # Precedenza (ambiente sopra il `.env`) e conversione stanno in un
    # posto solo: `agent.valore_da_env`. Questa funzione ne aveva la sua
    # copia, e la sessione web un'altra ancora.
    def num(key: str, default: int) -> int:
        return valore_da_env(env, key, default, int)

    def flt(key: str, default: float) -> float:
        return valore_da_env(env, key, default, float)

    return LoopConfig(
        max_iterations=num("ORCHESTRA_MAX_ITERATIONS", 20),
        context_limit=num("ORCHESTRA_CONTEXT_LIMIT", 120_000),
        keep_recent=num("ORCHESTRA_KEEP_RECENT", 8),
        temperature=flt("ORCHESTRA_TEMPERATURE", 0.7),
        max_tokens=num("ORCHESTRA_MAX_TOKENS", 4096),
        # Tetto di orologio al turno: le iterazioni limitavano le chiamate,
        # non il tempo. 0 lo spegne (per chi lancia lavori lunghi di
        # proposito), 900 secondi e' il default prudente.
        max_secondi_turno=flt("ORCHESTRA_MAX_SECONDI_TURNO", 900.0),
        reasoning_level=env.get("ORCHESTRA_REASONING", None),
        tool_profile=env.get("ORCHESTRA_TOOL_PROFILE") or "auto",
    )


# --------------------------------------------------------------------------
# rendering degli eventi
# --------------------------------------------------------------------------

def _colori_attivi() -> bool:
    """I colori solo su un terminale vero.

    Il pannello Diagnosi lancia `doctor` in un subprocess e ne mostra
    l'output in una textarea: i codici ANSI arrivavano all'utente come
    testo (`[1m`, `[32m`). In un tubo o in un file i colori non servono
    a nessuno, e chi cattura l'output li legge.
    """
    if os.environ.get("NO_COLOR"):
        return False
    try:
        return bool(sys.stdout.isatty())
    except Exception:  # noqa: BLE001 - uno stdout chiuso non e' un terminale
        return False


C = {
    "dim": "\033[2m", "b": "\033[1m", "g": "\033[32m", "y": "\033[33m",
    "r": "\033[31m", "c": "\033[36m", "x": "\033[0m",
} if _colori_attivi() else {
    "dim": "", "b": "", "g": "", "y": "", "r": "", "c": "", "x": "",
}


def _on_event(kind: str, data: dict[str, Any]) -> None:
    t0 = time.time()
    if kind == "assistant":
        if data.get("content"):
            print(f"\n{C['b']}{data['content']}{C['x']}")
        for tc in data.get("tool_calls") or []:
            args = ", ".join(f"{k}={str(v)[:40]!r}" for k, v in tc["args"].items())
            print(f"{C['c']}  -> {tc['name']}({args}){C['x']}")
    elif kind == "tool_end":
        mark = f"{C['g']}ok{C['x']}" if data.get("ok") else f"{C['r']}err{C['x']}"
        preview = " ".join((data.get("result") or "").split())[:110]
        print(f"{C['dim']}  [{mark}] {data['name']}: {preview}{C['x']}")
    elif kind == "tool_error":
        print(f"{C['r']}  [eccezione] {data['tool']}: {data['error']}{C['x']}")
    elif kind == "compaction_start":
        print(f"{C['y']}  [contesto] sto compattando ({data.get('tokens', 0)} token)...{C['x']}")
    elif kind == "compaction":
        r = data
        print(
            f"{C['y']}  [contesto] {r['tokens_before']} -> {r['tokens_after']} token "
            f"(potati {r['tools_pruned']} tool, fusi {r['history_merged']} turni){C['x']}"
        )
    elif kind == "retry":
        print(f"{C['y']}  [retry {data['attempt']}] {data['error'][:90]}{C['x']}")


def _footer(agent: Agent) -> None:
    st = agent.state
    per_model = ", ".join(f"{k}:{v}" for k, v in st.usage_by_model.items())
    print(
        f"\n{C['dim']}── {st.iterations} iterazioni | {st.tool_calls_made} tool | "
        f"{st.tool_errors} errori | {st.total_tokens} token ({per_model}) | "
        f"stop: {st.stopped_because}{C['x']}"
    )


# --------------------------------------------------------------------------
# comandi
# --------------------------------------------------------------------------


def _progetto_da_cartella(env: dict[str, str]) -> tuple[str, str]:
    """Il progetto attivo per un avvio da cartella, e la sua root.

    La CLI non ha il selettore della UI: nessuno imposta il nome nel
    thread, e senza questo il tool `progetti` e la memoria lavoravano
    senza progetto mentre i file si scrivevano dentro un progetto.

    Prima vince `ORCHESTRA_PROGETTO` (esplicito); altrimenti si cerca
    il progetto registrato che contiene la cartella corrente. Nessun
    match = nessun progetto: non si registra niente di nascosto.
    """
    from . import progetti as _pr

    nome = (env.get("ORCHESTRA_PROGETTO") or "").strip()
    if nome:
        return nome, _pr.percorso_di(nome)
    try:
        return _pr.per_percorso(os.getcwd())
    except Exception:  # noqa: BLE001 - senza progetto la CLI funziona lo stesso
        return "", ""


def _build_agent(env: dict[str, str], extra_prompt: str = "") -> Agent:
    provider_name = env.get("ORCHESTRA_PROVIDER", "openrouter")
    model = env.get("ORCHESTRA_MODEL", "")
    if not model:
        raise SystemExit(
            "ORCHESTRA_MODEL non impostato. Copia orchestra/.env.example "
            "nel .env della cartella dati e scegli un modello."
        )
    provider = build_provider(provider_name, model=model, env=env)
    # Il progetto va impostato PRIMA delle istruzioni: `blocco_prompt`
    # legge la radice del thread, e da una sottocartella senza questa
    # riga non troverebbe l'AGENTS.md del progetto.
    nome_progetto, percorso_progetto = _progetto_da_cartella(env)
    try:
        from . import progetti as _pr

        if nome_progetto and percorso_progetto:
            _pr._set_root_sessione(percorso_progetto, nome_progetto)
        else:
            # Nessun progetto: si azzera la root del thread, o resterebbe
            # quella di un agent costruito prima nello stesso processo.
            _pr._set_root_sessione("", "")
    except Exception:  # noqa: BLE001
        pass
    reg = default_registry()
    prompt = SYSTEM_PROMPT + (f"\n\n{extra_prompt}" if extra_prompt else "")
    # Le istruzioni del repository valgono anche da CLI: chi lancia
    # Orchestra dentro un progetto si aspetta che legga AGENTS.md, non
    # solo che lo faccia la web UI.
    from .istruzioni_progetto import blocco_prompt as _blocco_progetto

    istruzioni = _blocco_progetto()
    if istruzioni:
        prompt = f"{prompt}\n\n{istruzioni}"
    agente = Agent(provider, reg, prompt, _config(env), on_event=_on_event)
    if nome_progetto:
        # L'agente deve saperlo per il blocco progetto e per il filtro
        # della memoria; il thread per la root e' gia' impostato sopra.
        try:
            agente.progetto = nome_progetto
            agente._aggiorna_prompt()
        except Exception:  # noqa: BLE001
            pass
    # La catena di fallback e' la stessa della web UI: il modello in uso
    # piu' i ripieghi scelti in Opzioni → Modello, al massimo tre. Spenta,
    # resta il solo primario e l'errore che arriva e' quello vero.
    #
    # Prima veniva da `DEFAULT_CHAINS`, che nomina servizi che chi usa
    # Orchestra puo' non avere (Together, Cerebras) e non conosce `nous`:
    # con `nous` la catena era di un elemento, e con OpenRouter i turni
    # finivano su provider senza chiave prima di arrendersi.
    from .fallback import catena_per_agente

    agente.fallback_chain = catena_per_agente(agente, env)
    return agente


def cmd_run(args: argparse.Namespace) -> int:
    env = _env()
    try:
        agent = _build_agent(env, args.system or "")
    except ProviderError as e:
        print(f"{C['r']}errore provider: {e}{C['x']}", file=sys.stderr)
        return 2
    t = time.time()
    agent.run(args.prompt)
    _footer(agent)
    print(f"{C['dim']}in {time.time() - t:.1f}s{C['x']}")
    return 0


def cmd_chat(args: argparse.Namespace) -> int:
    env = _env()
    try:
        agent = _build_agent(env, args.system or "")
    except ProviderError as e:
        print(f"{C['r']}errore provider: {e}{C['x']}", file=sys.stderr)
        return 2

    print(f"{C['b']}Orchestra {__version__}{C['x']}, modello {env.get('ORCHESTRA_MODEL')}")
    print(f"{C['dim']}/esci per uscire{C['x']}\n")
    while True:
        try:
            line = input(f"{C['c']}tu >{C['x']} ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line in ("/esci", "/exit", "/quit"):
            break
        agent.run(line)
        _footer(agent)
        print()
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    env = _env()
    print(f"{C['b']}Orchestra {__version__}, doctor{C['x']}\n")
    ok = True

    print("Configurazione")
    print(f"  .env letto:       {'sì' if load_env(percorso_env()) else 'NO'}")
    print(f"  provider:         {env.get('ORCHESTRA_PROVIDER', '(non impostato)')}")
    print(f"  modello:          {env.get('ORCHESTRA_MODEL', '(non impostato)')}")
    from . import residenza as _residenza
    if _residenza.in_region(env):
        print("  residenza:        UE/SEE in-region via eu.openrouter.ai "
              "(piano OpenRouter Business/Enterprise; ammessi: "
              + ", ".join(_residenza.PROVIDER_AMMESSI) + ")")
    elif _residenza.attiva(env):
        print("  residenza:        UE/SEE (endpoint diretti; ammessi: "
              + ", ".join(_residenza.PROVIDER_AMMESSI) + ")")
    else:
        print("  residenza:        spenta (nessun vincolo)")
    cfg = _config(env)
    print(f"  max_iterations:   {cfg.max_iterations}")
    print(f"  context_limit:    {cfg.context_limit}")
    print(f"  keep_recent:      {cfg.keep_recent}")
    from .dati import cartella_lavoro
    _radice_doctor = os.environ.get("ORCHESTRA_ROOT") or cartella_lavoro()
    print(f"  root:             {_radice_doctor}")

    print("\nChiavi")
    dim, reset = C["dim"], C["x"]
    for name, (_, key_env, _) in KNOWN_PROVIDERS.items():
        if not key_env:
            continue  # i provider locali non hanno chiave: vedi sotto
        present = bool(env.get(key_env))
        if key_env == "NOUS_API_KEY" and not present:
            try:
                from . import nous_auth
                tok, _ = nous_auth.get_nous_credentials(env)
                present = bool(tok)
            except CartellaVietata:
                raise
            except Exception:
                present = False
        # stampiamo solo se presente, mai il valore
        stato = "presente" if present else f"{dim}assente{reset}"
        print(f"  {key_env:<24} {stato}")

    # Motori locali: l'unica via per usare un LLM senza account e senza
    # chiave. Se c'e' un motore in ascolto, si dice con quali modelli:
    # e' l'informazione che serve per iniziare senza pagare nulla.
    print("\nModelli locali (nessuna chiave richiesta)")
    from .providers import local_models
    trovato = False
    for name in sorted(NO_KEY_PROVIDERS):
        try:
            ms = local_models(name, env, timeout=1.5)
        except Exception:  # noqa: BLE001
            ms = []
        if ms:
            trovato = True
            print(f"  {C['g']}{name}{reset} su {base_url_for(name, env)}")
            for m in ms[:8]:
                print(f"    {m['id']}")
            if len(ms) > 8:
                print(f"    {dim}… e altri {len(ms) - 8}{reset}")
    if not trovato:
        print(f"  {dim}nessun motore locale in ascolto{reset}")
        print(f"  Per usarne uno serve installarlo una volta sola:")
        print(f"    ollama   -> https://ollama.com   (poi: ollama pull qwen2.5-coder:7b)")
        print(f"    LM Studio -> https://lmstudio.com")
        print("    colibri  -> https://github.com/JustVugg/colibri  (poi: coli serve)")
        print(f"  Una volta in ascolto, Orchestra lo trova da solo: nessuna chiave,")
        print(f"  nessun account, funziona anche senza rete.")

    print("\nProvider")
    name = env.get("ORCHESTRA_PROVIDER", "")
    if name not in KNOWN_PROVIDERS:
        print(f"  {C['r']}provider sconosciuto: {name}{C['x']}")
        ok = False
    else:
        _, key_env, _ = KNOWN_PROVIDERS[name]
        if name == "nous":
            try:
                from . import nous_auth
                token, _ = nous_auth.get_nous_credentials(env)
                has_key = bool(token)
            except CartellaVietata:
                raise
            except Exception:
                has_key = False
        elif not key_env:
            # motore locale (ollama, lmstudio, colibri): la chiave non
            # esiste, e la sua assenza non e' un requisito. Prima qui
            # `env.get("")` tornava None, il doctor stampava "manca " con
            # il nome vuoto e chiudeva con "configurazione incompleta".
            has_key = True
        else:
            has_key = bool(env.get(key_env))
        if not has_key:
            print(f"  {C['r']}manca {key_env}{C['x']}")
            ok = False
        else:
            try:
                p = build_provider(name, model=env.get("ORCHESTRA_MODEL", ""), env=env)
                models = p.list_models()
                if not models:
                    # Un elenco vuoto non e' "connesso": e' un motore
                    # spento, un indirizzo sbagliato, o un provider che
                    # non espone /models (Anthropic). Dire "connesso a
                    # 0 modelli" era una risposta che non rispondeva.
                    print(f"  {C['y']}nessun modello elencato da {name}: "
                          f"motore spento o /models non disponibile{C['x']}")
                else:
                    free = [m for m in models if m.endswith(":free")]
                    print(f"  connesso a {name}: {len(models)} modelli, {len(free)} gratuiti")
                    for m in free[:8]:
                        print(f"    {C['g']}{m}{C['x']}")
                    if len(free) > 8:
                        print(f"    ... altri {len(free) - 8}")
                    # Il modello configurato deve stare in quell'elenco: un
                    # refuso qui non lo dice nessuno finche' il turno non
                    # fallisce. Avviso, non errore: /models non e' detto che
                    # elenchi tutto (e alcuni provider lo tengono corto).
                    _mod = env.get("ORCHESTRA_MODEL", "")
                    if _mod and _mod not in models:
                        print(f"  {C['y']}il modello configurato non risulta "
                              f"nell'elenco: {_mod}{C['x']}")
            except Exception as e:
                print(f"  {C['y']}non verificato: {e}{C['x']}")

    print(f"\n{C['g'] if ok else C['r']}{'pronto' if ok else 'configurazione incompleta'}{C['x']}")
    return 0 if ok else 1


def cmd_models(args: argparse.Namespace) -> int:
    env = _env()
    name = args.provider or env.get("ORCHESTRA_PROVIDER", "openrouter")
    try:
        p = build_provider(name, model=env.get("ORCHESTRA_MODEL", ""), env=env)
    except ProviderError as e:
        print(f"errore: {e}", file=sys.stderr)
        return 2
    models = p.list_models()
    if not models:
        print("nessun modello ottenuto (il provider potrebbe non esporre /models)")
        return 1
    if args.free:
        models = [m for m in models if m.endswith(":free")]
    print(f"{len(models)} modelli su {name}\n")
    for m in models:
        print(f"  {m}")
    return 0


def cmd_model(args: argparse.Namespace) -> int:
    """Elenca i modelli e quello in uso, e permette di cambiarlo."""
    env = _env()
    provider_name = args.provider or env.get("ORCHESTRA_PROVIDER", "openrouter")
    from .catalog import Catalog

    try:
        cat = Catalog.fetch(provider_name)
    except Exception as e:  # noqa: BLE001
        print(f"{C['r']}errore: {e}{C['x']}", file=sys.stderr)
        return 2

    if not cat.models:
        print("nessun modello con tool-calling trovato")
        return 1

    current = env.get("ORCHESTRA_MODEL", "")
    if args.set:
        if args.set not in cat.models:
            print(f"{C['r']}modello sconosciuto: {args.set}{C['x']}")
            print(f"disponibili: {len(cat.models)}")
            return 1
        _write_model(args.set)
        print(f"{C['g']}modello impostato su {args.set}{C['x']}")
        return 0

    if args.list:
        print(f"{len(cat.models)} modelli con tool-calling su {provider_name}\n")
        for p in sorted(cat.with_tools(), key=lambda x: x.info.id):
            mark = f"{C['g']}*{C['x']} " if p.info.id == current else "  "
            price = "free" if p.info.is_free else (
                f"${p.info.prompt_price:.2f}/1M in"
            )
            ctx = f"{p.info.context_length // 1000}k" if p.info.context_length else "?"
            print(f" {mark}{p.info.id:<48} {price:>12}  ctx {ctx:>5}")
        print(f"\n{'*' } = in uso. Cambia con: orchestra model --set <id>")
        return 0

    # default: riepilogo + misurazioni
    print(f"in uso: {current}\n")
    measured = cat.measured()
    if not measured:
        print(f"{C['y']}nessun modello misurato ancora.{C['x']}")
        print(f"Misura con: orchestra bench --sample 3")
        print(f"\n{C['dim']}{len(cat.models)} modelli disponibili, "
              f"{len(cat.free())} gratuiti con tool-calling{C['x']}")
        return 0

    print(f"{C['b']}misurati{C['x']} (fatto, non ipotesi)\n")
    for cat_name in sorted({c for p in measured for c in p.scores}):
        board = cat.leaderboard(cat_name)
        if not board:
            continue
        print(f"{C['b']}{cat_name}{C['x']}")
        for name, s in board:
            bar = "#" * int(s * 20)
            print(f"  {name:<28} {s:.2f}  {C['c']}{bar}{C['x']}")
        print()
    return 0


def _write_model(model_id: str) -> None:
    """Scrive ORCHESTRA_MODEL nel .env, sostituendo la riga se c'è."""
    import re

    path = percorso_env()
    try:
        with open(path, encoding="utf-8") as f:
            content = f.read()
    except OSError:
        return
    if re.search(r"^ORCHESTRA_MODEL=.*$", content, re.M):
        content = re.sub(r"^ORCHESTRA_MODEL=.*$", f"ORCHESTRA_MODEL={model_id}",
                         content, flags=re.M)
    else:
        content += f"\nORCHESTRA_MODEL={model_id}\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def cmd_bench(args: argparse.Namespace) -> int:
    env = _env()
    provider_name = args.provider or env.get("ORCHESTRA_PROVIDER", "openrouter")

    from .benchmark import  render_table, run_task, summarize, tasks_for, perché, salva_punteggi
    from .catalog import Catalog

    try:
        cat = Catalog.fetch(provider_name)
    except Exception as e:  # noqa: BLE001
        print(f"{C['r']}errore catalogo: {e}{C['x']}", file=sys.stderr)
        return 2

    if args.show:
        tasks = tasks_for(args.category)
        if not tasks:
            print(f"nessun task nella categoria {args.category}", file=sys.stderr)
            return 1
        print(f"{len(tasks)} task\n")
        for t in tasks:
            print(f"  {C['b']}{t.id}{C['x']}  [{C['c']}{t.category}{C['x']}]")
            print(f"    {C['dim']}{t.prompt[:100]}...{C['x']}\n")
        return 0

    # Scelta dei modelli. Tre modi, in ordine di precisione:
    # lista esplicita, filtro per prezzo, campione.
    #   --models a b c      proprio quelli che scelgo
    #   --free / --paid     tutta la fascia, niente casuale'
    #   (default)           campione di free
    #   --all               tutto, free e a pagamento
    if args.models:
        ids = list(args.models)
    else:
        if args.free or args.paid:
            # fascia intera: niente campionamento, niente ordine arbitrario
            scelti = cat.select(free=args.free, paid=args.paid)
            if args.batch:
                scelti = scelti[:args.batch]
                print(f"{C['dim']}batch: {len(scelti)} modelli, ordine alfabetico."
                      f" Prosegui con --batch {len(scelti)} per il giro successivo.{C['x']}\n")
            ids = [p.info.id for p in scelti]
            if not ids:
                fascia = "gratuiti" if args.free else "a pagamento"
                print(f"{C['r']}nessun modello {fascia} con tool-calling{C['x']}", file=sys.stderr)
                return 1
        elif args.all:
            ids = sorted(cat.models)
        else:
            free = sorted(cat.free(), key=lambda p: p.info.id)
            if not free:
                print(f"{C['r']}nessun modello gratuito con tool-calling{C['x']}", file=sys.stderr)
                return 1
            # campione: primo, uno medio, uno con contesto grande. Non e'
            # casuale perche' il confronto deve essere leggibile.
            free.sort(key=lambda p: -(p.info.context_length or 0))
            step = max(1, len(free) // max(1, args.sample))
            ids = [m.info.id for m in free[::step]][:args.sample]

    if not ids:
        print("nessun modello da testare", file=sys.stderr)
        return 1


    tasks = tasks_for(args.category)
    if getattr(args, 'tasks', None):
        voluti = [t.strip() for t in args.tasks.split(',') if t.strip()]
        # un nome che non esiste viene detto, non ignorato: un
        # --tasks con un refuso sembrerebbe un confronto fatto su
        # meno task di quanti chiesti, e i due numeri del
        # riepilogo non corrisponderebbero a quello che ho scritto
        per_id = {t.id: t for t in tasks}
        mancanti = [v for v in voluti if v not in per_id]
        if mancanti:
            print('task inesistenti: ' + ', '.join(mancanti))
            print('disponibili: ' + ', '.join(sorted(per_id)[:12])
                  + ' (' + str(len(per_id)) + ' in tutto)')
            sys.exit(1)
        tasks = [per_id[v] for v in voluti]

    if not tasks:
        print(f"categoria sconosciuta: {args.category}", file=sys.stderr)
        return 1

    total = len(ids) * len(tasks) * args.repeat
    print(f"{C['b']}Benchmark{C['x']}: {len(ids)} modelli × {len(tasks)} task"
          f"{f' × {args.repeat} ripetizioni' if args.repeat > 1 else ''}")
    print(f"{C['dim']}{total} run. Costo reale: consumo token del provider."
          f" I modelli :free non costano nulla.{C['x']}\n")
    print(f"{C['dim']}n=1 per task: indicazione, non statistica. "
          f"Usa --repeat per confronti che contano.{C['x']}\n")
    if args.throttle:
        print(f"{C['dim']}pausa {args.throttle}s fra i run: i free tier di OpenRouter "
              f"rispondono 429 se vai troppo veloce.{C['x']}\n")

    from .benchmark import RunResult

    results: list[RunResult] = []
    t0 = time.time()
    done = 0
    # un modello che il provider riserva ad altri client fallisce su OGNI
    # task: inutile insistere. Lo scopriamo al primo run.
    dead: set[str] = set()
    for mid in ids:
        if mid in dead:
            print(f"{C['b']}{cat.models[mid].info.short if mid in cat.models else mid}{C['x']}"
                  f"  {C['dim']}saltato: non raggiungibile{C['x']}\n")
            continue
        name = cat.models[mid].info.short if mid in cat.models else mid
        print(f"{C['b']}{name}{C['x']}")
        for rep in range(args.repeat):
            for task in tasks:
                # Pausa fra i run. I free tier di OpenRouter rispondono 429
                # se spari troppo veloce, e un benchmark interamente
                # "errore 429" non misura niente. Meglio aspettare che
                # misurare male.
                if done and args.throttle:
                    time.sleep(args.throttle)
                done += 1
                sys.stdout.write(f"  {task.id:<18} ")
                sys.stdout.flush()
                r = run_task(task, provider_name=provider_name, model=mid,
                             env=env, max_iterations=args.max_iterations)
                results.append(r)
                # Un 429 / rate limit non rende il modello irraggiungibile:
                # e' un limite del free tier, e il task va solo escluso dal
                # punteggio (unusable=True), non saltato per i task successivi.
                _rate_limited = ("429" in (r.error or "")
                                 or "rate" in (r.error or "").lower())
                if r.unusable and not _rate_limited:
                    # il modello è riservato ad altri client: inutile
                    # continuare, e segnarlo 0.00 farebbe sembrare che sia
                    # scarso quando è solo irraggiungibile da qui
                    dead.add(mid)
                    print(f"{C['y']}non raggiungibile{C['x']}  {C['dim']}"
                          f"{r.error[:70]}{C['x']}")
                    break
                if r.unusable and _rate_limited:
                    print(f"{C['y']}rate limit{C['x']}  {C['dim']}"
                          f"{r.error[:70]}{C['x']}")
                if r.error:
                    mark = f"{C['r']}errore{C['x']}"
                    note = r.error[:110]
                elif r.passed:
                    mark = f"{C['g']}ok{C['x']}"
                    note = f"{r.seconds:.0f}s {r.completion_tokens}tok"
                else:
                    mark = f"{C['y']}fail{C['x']}"
                    # 60 caratteri tagliavano via metà del messaggio di
                    # errore, e il dettaglio è l'unica cosa che serve per
                    # capire se il fallo è del modello o del benchmark
                    note = perché(r)
                print(f"{mark}  {C['dim']}{note}{C['x']}")
            if mid in dead:
                break
        if mid in dead:
            continue
        passed = sum(1 for r in results if r.model == mid and r.passed)
        n = len([r for r in results if r.model == mid])
        print(f"  {C['dim']}-> {passed}/{n}{C['x']}\n")

    summary = summarize(results)
    print(f"\n{C['b']}risultati ({time.time() - t0:.0f}s){C['x']}\n")
    print(render_table(summary, cat))

    # persistenza: i punteggi alimentano il routing
    #
    # La scrittura sta in salva_punteggi, in benchmark.py: qui c'era una
    # copia inline, e dentro c'era `for cat, d in ...` in una funzione
    # dove `cat` è il CATALOGO. Dichiarare una locale con quel nome la
    # rende locale per tutto il corpo, anche per le righe precedenti:
    # il benchmark finiva tutti i task e poi moriva con
    # "AttributeError: 'str' object has no attribute 'models'" — cioe'
    # dopo quarantatre minuti di lavoro buttati.
    #
    # E' la terza volta che questa variabile viene omessa, dopo
    # _ripara_modello_iniziale e il ciclo in webapp. La causa comune non
    # e' la disattenzione: e' che il codice era in due copie, e di due
    # copie se ne corregge una. Ora c'e' una sola.
    scored = {mid: prof
              for mid, prof in ((m, cat.models.get(m))
                                for m in summary["per_model"])
              if prof is not None}
    salva_punteggi(cat, summary)

    if scored and not args.no_save:
        cat.save()
        print(f"\n{C['dim']}misurazioni salvate. "
              f"Routing: orchestra model{C['x']}")

    if args.json:
        from .benchmark import asdict as _ad
        out = os.path.join(os.getcwd(), "bench_result.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump([_ad(r) for r in results], f, indent=2, default=str)
        print(f"{C['dim']}JSON: {out}{C['x']}")

    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    env = _env()
    provider_name = args.provider or env.get("ORCHESTRA_PROVIDER", "openrouter")
    model = args.model or env.get("ORCHESTRA_MODEL")
    if not model:
        print(f"{C['r']}ORCHESTRA_MODEL non impostato.{C['x']} "
              f"Usa --model oppure imposta ORCHESTRA_MODEL", file=sys.stderr)
        return 2

    try:
        with open(args.variants, encoding="utf-8") as f:
            dati = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"{C['r']}varianti non leggibili: {e}{C['x']}", file=sys.stderr)
        return 2
    if not isinstance(dati, list) or not dati:
        print(f"{C['r']}il file varianti deve contenere un elenco non vuoto{C['x']}",
              file=sys.stderr)
        return 2

    from .benchmark import BENCH_PROMPT, tasks_for
    from .eval import VarianteEval, esegui_eval, render_report

    varianti: list[VarianteEval] = []
    for item in dati:
        if not isinstance(item, dict):
            print(f"{C['r']}variante non valida: {item!r}{C['x']}", file=sys.stderr)
            return 2
        nome = item.get("nome") or item.get("name")
        if not nome:
            print(f"{C['r']}manca il nome di una variante{C['x']}", file=sys.stderr)
            return 2
        prompt = item.get("system_prompt")
        if prompt is None:
            prompt = item.get("prompt", BENCH_PROMPT)
        task_ids = item.get("task_ids")
        if task_ids is not None and not isinstance(task_ids, list):
            print(f"{C['r']}task_ids deve essere un elenco{C['x']}", file=sys.stderr)
            return 2
        varianti.append(VarianteEval(
            nome=str(nome),
            system_prompt=str(prompt),
            max_iterations=int(item.get("max_iterations", args.max_iterations)),
            context_limit=int(item.get("context_limit", 60_000)),
            task_ids=[str(x) for x in task_ids] if task_ids is not None else None,
        ))

    tasks = tasks_for(args.category)
    if getattr(args, "tasks", None):
        voluti = [t.strip() for t in args.tasks.split(",") if t.strip()]
        per_id = {t.id: t for t in tasks}
        mancanti = [v for v in voluti if v not in per_id]
        if mancanti:
            print("task inesistenti: " + ", ".join(mancanti))
            print("disponibili: " + ", ".join(sorted(per_id)[:12])
                  + " (" + str(len(per_id)) + " in tutto)")
            return 1
        tasks = [per_id[v] for v in voluti]

    if not tasks:
        print(f"categoria sconosciuta: {args.category}", file=sys.stderr)
        return 1

    if args.show:
        print(f"{len(tasks)} task\n")
        for t in tasks:
            print(f"  {C['b']}{t.id}{C['x']}  [{C['c']}{t.category}{C['x']}]\n")
        print(f"{len(varianti)} varianti\n")
        for v in varianti:
            print(f"  {C['b']}{v.nome}{C['x']}")
        return 0

    task_totali = sum(len(v.task_ids) if v.task_ids is not None else len(tasks)
                      for v in varianti)
    total = task_totali * args.repeat
    print(f"{C['b']}Eval{C['x']}: {len(varianti)} varianti x {task_totali} task filtrati"
          f"{f' x {args.repeat} ripetizioni' if args.repeat > 1 else ''}")
    print(f"{C['dim']}{total} run. Costo reale: consumo token del provider.{C['x']}\n")

    report = esegui_eval(
        varianti,
        provider_name=provider_name,
        model=model,
        env=env,
        tasks=tasks,
        repeat=args.repeat,
        throttle=args.throttle,
        timeout_s=args.timeout,
    )

    print(f"\n{C['b']}risultati{C['x']}\n")
    print(render_report(report))

    if args.json:
        out = os.path.join(os.getcwd(), "eval_result.json")
        payload = {
            "varianti": report.varianti,
            "task_ids": report.task_ids,
            "repeat": report.repeat,
            "metriche": report.metriche,
            "confrontabili": report.confrontabili,
            "dettagli": report.dettagli,
        }
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, default=str)
        print(f"\n{C['dim']}JSON: {out}{C['x']}")

    return 0


def cmd_web(args: argparse.Namespace) -> int:
    env = _env()
    if not env.get("ORCHESTRA_MODEL"):
        print(f"{C['r']}ORCHESTRA_MODEL non impostato.{C['x']} Copia orchestra/.env.example nel .env della cartella dati")
        return 2
    from .webapp import serve

    if getattr(args, "port", None) is None:
        porta = porta_istanza(env)
    else:
        porta = int(args.port)
        if not 1 <= porta <= 65535:
            print(f"Porta non valida: {porta} (deve essere fra 1 e 65535)",
                  file=sys.stderr)
            return 2

    serve(args.host, porta, open_browser=not args.no_browser,
          remoto=getattr(args, "remote", False),
          tunnel=getattr(args, "tunnel", False),
          tls_cert=getattr(args, "tls_cert", "") or "",
          tls_key=getattr(args, "tls_key", "") or "",
          proxy=bool(getattr(args, "proxy", False)))
    return 0


def cmd_auth(args: argparse.Namespace) -> int:
    provider = getattr(args, "provider", "nous")
    if provider != "nous":
        print(f"provider non supportato: {provider}", file=sys.stderr)
        return 2
    try:
        from . import nous_auth
        auth = nous_auth.login(open_browser=not getattr(args, "no_browser", False),
                               env=dict(os.environ))
    except Exception as e:
        print(f"errore: {e}", file=sys.stderr)
        return 1
    print(f"token scade: {auth.get('expires_at')}")
    # prova subito la connessione
    try:
        from .providers import build_provider
        env = _env()
        p = build_provider("nous", model="", env=env)
        print(f"modelli disponibili: {len(p.list_models())}")
    except Exception as e:
        print(f"avviso connessione: {e}", file=sys.stderr)
    return 0


def _json_arg(valore: str | None, nome: str) -> Any:
    if not valore:
        return None
    try:
        return json.loads(valore)
    except json.JSONDecodeError as e:
        print(f"{nome} non e' JSON valido: {e}", file=sys.stderr)
        raise SystemExit(2)


def cmd_goal(args: argparse.Namespace) -> int:
    objective = " ".join(args.objective or []).strip()
    if not objective:
        print("indica l'obiettivo", file=sys.stderr)
        return 2
    from .goal import start_goal
    env = _env()
    project = getattr(args, "project", None)
    root = getattr(args, "root", None)
    if not project and not root:
        project = _progetto_da_cartella(env)[0] or None
    try:
        gid = start_goal(
            objective, env=env,
            project=project, root=root,
            profile=getattr(args, "profile", None),
            max_iterations=getattr(args, "max_iterations", 60),
            parent_id=getattr(args, "parent", None),
            depends_on=getattr(args, "depends_on", None),
            priority=getattr(args, "priority", 0),
            not_before=getattr(args, "not_before", None),
            kind=getattr(args, "kind", "goal"),
            max_attempts=getattr(args, "max_attempts", 1),
            consenti_parziale=bool(getattr(args, "consenti_parziale", False)),
            criteri=_json_arg(getattr(args, "criteri", None), "criteri"),
            recovery=_json_arg(getattr(args, "recovery", None), "recovery"),
        )
    except (RuntimeError, ValueError) as e:
        print(f"goal non avviato: {e}", file=sys.stderr)
        return 3
    print(f"goal avviato: {gid}")
    if getattr(args, "kind", "goal") != "goal":
        print("piano creato: lo scheduler lo chiude quando i figli finiscono")
        return 0
    # attende terminazione per dare feedback sincrono
    while True:
        g = __import__("orchestra.goal", fromlist=["get"]).get(gid)
        if g is None:
            break
        if g["status"] not in ("pending", "running"):
            print(f"{g['status']}: {g.get('last_output','')[:1000]}")
            if g.get("error"):
                print(f"errore: {g.get('error')}", file=sys.stderr)
            break
        time.sleep(1)
    return 0


def cmd_goals(args: argparse.Namespace) -> int:
    from . import goal as goal_mod
    goals = goal_mod.list_goals()
    if getattr(args, "pronti", False):
        goals = [g for g in goals if not goal_mod.motivo_non_pronto(g)]
    for g in goals:
        print(f"{g.get('id')} [{g.get('kind', 'goal')}/{g.get('status')}] "
              f"prio={g.get('priority', 0)} tent={g.get('attempts', 0)}/"
              f"{g.get('max_attempts', 1)} dip={','.join(g.get('depends_on') or [])} "
              f"{(g.get('objective') or '')[:100]}")
    return 0


def cmd_goal_next(args: argparse.Namespace) -> int:
    from . import goal as goal_mod
    env = _env()
    g = goal_mod.esegui_prossimo(env=env)
    if not g:
        print("nessun goal pronto")
        return 1
    print(f"{g.get('status')}: {g.get('id')}: {(g.get('last_output') or '')[:1000]}")
    if g.get("error"):
        print(f"errore: {g.get('error')}", file=sys.stderr)
    return 0 if g.get("status") == "done" else 1


def cmd_backup(args: argparse.Namespace) -> int:
    from . import backup as bkp
    from . import dati as dati_mod

    # L'elenco esiste perche' ogni installazione ha una cartella dati con
    # un nome che e' un hash: senza percorsi, "quale salvo" non e' una
    # domanda a cui l'utente possa rispondere.
    if getattr(args, "elenco", False):
        for voce in dati_mod.installazioni():
            segno = "*" if voce["corrente"] else " "
            print(f"{segno} {voce['percorso'] or '(percorso non registrato)'}")
            print(f"    id {voce['id']} | {voce['file']} file | "
                  f"{max(1, voce['byte'] // 1024)} KB")
            print(f"    dati: {voce['dati']}")
            if voce.get("versione"):
                print(f"    versione {voce['versione']}")
        return 0

    con_chiavi = not getattr(args, "senza_chiavi", False)
    if getattr(args, "tutte", False):
        if (getattr(args, "out", "") or "").strip():
            print("--out vale per una sola installazione: con --tutte ogni "
                  "archivio va nella cartella backup della sua", file=sys.stderr)
            return 2
        errori = 0
        for esito in bkp.crea_tutte(con_chiavi=con_chiavi):
            if esito["esito"] == "ok":
                print(f"ok   {esito['profilo']}: {esito['percorso']} "
                      f"({max(1, esito['byte'] // 1024)} KB)")
            else:
                errori += 1
                print(f"errore {esito['profilo']}: {esito['errore']}",
                      file=sys.stderr)
        return 1 if errori else 0

    try:
        esito = bkp.crea(args.out or "", con_chiavi=con_chiavi,
                         installazione=getattr(args, "profilo", "") or None)
    except Exception as e:  # noqa: BLE001 - un errore va detto, non tracciato
        print(f"backup: {e}", file=sys.stderr)
        return 1
    print(f"backup scritto: {esito['percorso']}")
    print(f"installazione: {esito['profilo']}")
    print(f"{esito['file']} file, {max(1, esito['byte'] // 1024)} KB")
    if esito["con_chiavi"]:
        print("contiene il .env: dentro ci sono le chiavi, tienilo al sicuro")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    from . import backup as bkp
    try:
        esito = bkp.ripristina(
            args.archivio,
            con_chiavi=not getattr(args, "senza_chiavi", False),
            installazione=getattr(args, "profilo", "") or None)
    except Exception as e:  # noqa: BLE001
        print(f"ripristino: {e}", file=sys.stderr)
        return 1
    print(f"ripristinati {esito['ripristinati']} file in {esito['profilo']}"
          + (f" da un backup della {esito['versione']}" if esito["versione"] else ""))
    if esito.get("da"):
        print(f"l'archivio viene da: {esito['da']}")
    if esito["chiavi"]:
        print("ripristinato anche il .env (chiavi comprese)")
    elif esito.get("chiavi_saltate"):
        print("chiavi non ripristinate: quella installazione non ha un .env "
              "dove scriverle, e non le si mette in quello di un'altra")
    if esito["sicurezza"]:
        print(f"prima di toccare: {esito['sicurezza']}")
    print("riavvia Orchestra: i dati nuovi si leggono all'avvio")
    return 0


def cmd_istanze(args: argparse.Namespace) -> int:
    """Gestisce piu' istanze: crea, avvia, ferma, rimuove, stato e menu."""
    from . import istanze as gestore

    azione = getattr(args, "azione", None) or "menu"
    try:
        if azione in ("stato", "elenco"):
            nome = getattr(args, "nome", "") or ""
            if nome:
                print(gestore.formatta_dettaglio(gestore.stato(nome)))
            else:
                elenco_stati = gestore.stati()
                print(gestore.formatta_elenco(elenco_stati))
            return 0
        if azione == "crea":
            s = gestore.crea(
                args.nome,
                porta=getattr(args, "porta", None),
                cartella=getattr(args, "cartella", "") or "",
                progetto=getattr(args, "progetto", "") or "",
                token=getattr(args, "token", "") or "",
            )
            print(f"Istanza '{s['nome']}' creata.")
            print(gestore.formatta_dettaglio(s))
            print(f"Configurazione: {os.path.join(s['home'], '.env')}")
            print("Aggiungi la chiave del provider in quel .env, poi avviala con "
                  f"`python -m orchestra.cli istanze avvia {s['nome']}`.")
            return 0
        if azione == "avvia":
            s = gestore.avvia(
                args.nome,
                attesa=float(getattr(args, "attesa", 40.0) or 40.0),
            )
            if s.get("gia_avviata"):
                print(f"L'istanza '{s['nome']}' e' gia' accesa.")
            else:
                print(f"Istanza '{s['nome']}' avviata.")
            print(gestore.formatta_dettaglio(s))
            return 0
        if azione == "ferma":
            s = gestore.ferma(
                args.nome,
                attesa=float(getattr(args, "attesa", 10.0) or 10.0),
            )
            if s.get("gia_ferma"):
                print(f"L'istanza '{s['nome']}' era gia' ferma.")
            else:
                print(
                    f"Istanza '{s['nome']}' fermata "
                    f"(PID {s.get('pid_fermato')})."
                )
            print(gestore.formatta_dettaglio(s))
            return 0
        if azione == "rimuovi":
            s = gestore.controlla_rimozione(args.nome)
            cancella = bool(getattr(args, "cancella_dati", False))
            if cancella:
                domanda = (f"Rimuovere l'istanza '{s['nome']}' e cancellare "
                           f"i dati in {s['home']}?")
            else:
                domanda = (f"Rimuovere l'istanza '{s['nome']}' dal gestore? "
                           f"I dati restano in {s['home']}.")
            if not gestore.chiedi_conferma(domanda):
                print("Rimozione annullata.")
                return 0
            r = gestore.rimuovi(args.nome, cancella_dati=cancella)
            print(gestore.formatta_rimozione(r))
            return 0
        return gestore.menu()
    except gestore.GestoreError as e:
        print(f"istanze: {e}", file=sys.stderr)
        return 1


def cmd_pulizia(args: argparse.Namespace) -> int:
    """Elenca o cancella i file temporanei creati dall'agente."""
    from . import pulizia as pul
    from .dati import cartella_lavoro

    _nome, percorso_progetto = _progetto_da_cartella(os.environ)
    radice = (percorso_progetto or os.environ.get("ORCHESTRA_ROOT")
              or cartella_lavoro())
    try:
        esito = pul.pulisci(
            radice, giorni=args.giorni, tipo=args.tipo or "tutti",
            estensioni=args.estensioni or "", cartella=args.cartella or "",
            ricorsivo=args.ricorsivo, file=args.file or None,
            applica=args.applica,
        )
    except (ValueError, OSError) as e:
        print(f"pulizia: {e}", file=sys.stderr)
        return 1
    if args.applica:
        print(pul.formatta_esito(esito, radice))
        return 0
    print(pul.formatta_elenco(esito.get("candidati") or [], radice))
    if esito.get("candidati"):
        print("Anteprima: nessun file cancellato. Per cancellare: --applica.")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    from . import update as upd
    repo = getattr(args, "repo", None) or "advers1ty-it/orchestra"
    token = getattr(args, "token", None)
    try:
        if getattr(args, "auto", False):
            info = upd.controlla(repo, token)
            if not info["aggiornamento"]:
                print(f"già aggiornato ({info['locale']})")
                return 0
            print(f"aggiornamento {info['locale']} -> {info['remota']}...")
            esito = upd.aggiorna(repo, token)
            print(f"aggiornato alla {esito['remota']} ({esito['file']} file)")
            return 0
        if getattr(args, "check", False):
            info = upd.controlla(repo, token)
            print(f"locale {info['locale']} · remota {info['remota']}"
                  + (" · AGGIORNAMENTO DISPONIBILE" if info["aggiornamento"]
                     else " · aggiornato"))
            return 0
        esito = upd.aggiorna(repo, token)
        if not esito["aggiornato"]:
            print(f"già aggiornato ({esito['locale']})")
            return 0
        print(f"aggiornato {esito['locale']} -> {esito['remota']} "
              f"({esito['file']} file)")
        if esito.get("backup"):
            print(f"backup: {esito['backup']}")
        return 0
    except upd.UpdateError as e:
        print(f"update: {e}", file=sys.stderr)
        return 1


def cmd_scheduler(args: argparse.Namespace) -> int:
    from . import goal as goal_mod
    env = _env()
    if getattr(args, "una_volta", False):
        fatti = goal_mod.svuota_coda(env=env)
        for g in fatti:
            print(f"{g.get('status')}: {g.get('id')}: "
                  f"{(g.get('last_output') or '')[:200]}")
            if g.get("error"):
                print(f"  errore: {g.get('error')}", file=sys.stderr)
        if not fatti:
            print("nessun goal pronto")
        return 0
    interval = getattr(args, "interval", 5.0) or 5.0
    if not goal_mod.scheduler_start(env=env, interval=interval):
        print("scheduler gia' attivo", file=sys.stderr)
        return 1
    print(f"scheduler attivo (ogni {interval}s, Ctrl+C per fermare)")
    try:
        while goal_mod.scheduler_status()["running"]:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        goal_mod.scheduler_stop()
    st = goal_mod.scheduler_status()
    print(f"fermato dopo {st['rounds']} esecuzioni")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="orchestra", description="Orchestratore agentico")
    p.add_argument("--version", action="version", version=f"orchestra {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="esegui un compito e esci")
    r.add_argument("prompt")
    r.add_argument("--system", help="istruzioni extra di sistema")
    r.set_defaults(func=cmd_run)

    c = sub.add_parser("chat", help="sessione interattiva")
    c.add_argument("--system", help="istruzioni extra di sistema")
    c.set_defaults(func=cmd_chat)

    w = sub.add_parser("web", help="interfaccia web in locale")
    w.add_argument("--host", default="127.0.0.1",
                   help="default 127.0.0.1; non esporre su rete (nessuna autenticazione)")
    w.add_argument("--port", type=int, default=None,
                   help="porta del server (default: ORCHESTRA_PORT o 8737)")
    w.add_argument("--no-browser", action="store_true", help="non aprire il browser")
    w.add_argument("--remote", action="store_true",
                   help="abilita accesso remoto (auth con token) e bind su 0.0.0.0; richiede TLS o --proxy")
    w.add_argument("--tunnel", action="store_true",
                   help="apre un tunnel pubblico (richiede cloudflared) e stampa l'URL")
    w.add_argument("--tls-cert", default="", metavar="PEM",
                   help="certificato TLS per il remoto diretto (con --tls-key)")
    w.add_argument("--tls-key", default="", metavar="PEM",
                   help="chiave privata TLS per il remoto diretto")
    w.add_argument("--proxy", action="store_true",
                   help="dichiara che un reverse proxy HTTPS termina il TLS davanti al server")
    w.set_defaults(func=cmd_web)

    mo = sub.add_parser("model", help="modelli disponibili e cambio modello")
    mo.add_argument("--list", action="store_true", help="elenca i modelli")
    mo.add_argument("--set", metavar="ID", help="imposta il modello in uso")
    mo.add_argument("--provider")
    mo.set_defaults(func=cmd_model)

    b = sub.add_parser("bench", help="misura quale modello fa cosa")
    b.add_argument("--sample", type=int, default=3,
                   help="quanti modelli provare (default 3)")
    b.add_argument("--all", action="store_true", help="prova tutti i modelli")
    b.add_argument("--free", action="store_true",
                   help="solo i modelli gratuiti, tutti, in ordine alfabetico")
    b.add_argument("--paid", action="store_true",
                   help="solo i modelli a pagamento (costano token veri)")
    b.add_argument("--batch", type=int, metavar="N", default=0,
                   help="con --free/--paid, fermati dopo N modelli "
                        "(un batch alla volta invece di 17 in un colpo)")
    b.add_argument("--models", nargs="+", metavar="ID", help="modelli specifici")
    b.add_argument("--category", help="solo una categoria (code, reasoning, ...)")
    b.add_argument("--repeat", type=int, default=1,
                   help="ripetizioni per task; >1 per confronti che contano")
    b.add_argument("--max-iterations", type=int, default=10)
    b.add_argument("--throttle", type=float, default=3.0,
                   help="secondi di pausa fra i run (default 3, evita i 429)")
    b.add_argument("--provider")
    b.add_argument("--tasks",
                   help="solo questi task, separati da virgola: serve a "
                        "ripetere solo quelli che gia' discriminano")
    b.add_argument("--show", action="store_true", help="mostra i task senza eseguirli")
    b.add_argument("--json", action="store_true", help="salva i risultati in JSON")
    b.add_argument("--no-save", action="store_true", help="non salvare le misurazioni")
    b.set_defaults(func=cmd_bench)

    e = sub.add_parser("eval", help="confronta varianti di prompt/sistema sul benchmark")
    e.add_argument("--variants", required=True,
                   help="file JSON con le varianti da confrontare")
    e.add_argument("--model", help="modello da usare (default ORCHESTRA_MODEL)")
    e.add_argument("--category", help="solo una categoria (code, reasoning, ...)")
    e.add_argument("--tasks",
                   help="solo questi task, separati da virgola")
    e.add_argument("--repeat", type=int, default=1,
                   help="ripetizioni per task")
    e.add_argument("--max-iterations", type=int, default=10)
    e.add_argument("--throttle", type=float, default=3.0,
                   help="secondi di pausa fra i run")
    e.add_argument("--timeout", type=float, default=1500.0,
                   help="timeout per singolo task")
    e.add_argument("--provider")
    e.add_argument("--show", action="store_true",
                   help="mostra task e varianti senza eseguire")
    e.add_argument("--json", action="store_true",
                   help="salva il report in JSON")
    e.set_defaults(func=cmd_eval)

    d = sub.add_parser("doctor", help="verifica configurazione e connessione")
    d.set_defaults(func=cmd_doctor)

    m = sub.add_parser("models", help="elenca i modelli del provider")
    m.add_argument("--provider")
    m.add_argument("--free", action="store_true", help="solo modelli gratuiti")
    m.set_defaults(func=cmd_models)

    a = sub.add_parser("auth", help="collega un provider (OAuth device-code)")
    a.add_argument("provider", nargs="?", default="nous", help="provider da collegare (default: nous)")
    a.add_argument("--no-browser", action="store_true", help="non aprire il browser")
    a.set_defaults(func=cmd_auth)

    g = sub.add_parser("goal", help="lancia un obiettivo autonomo e aspetta il risultato")
    g.add_argument("objective", nargs="+", help="descrizione dell'obiettivo")
    g.add_argument("--profile", choices=["auto", "base", "ricerca", "skill", "pieno"],
                   default="auto", help="profilo strumenti")
    g.add_argument("--max-iterations", type=int, default=60,
                   help="massimo iterazioni (default 60)")
    g.add_argument("--parent", help="id del piano/contenitore padre")
    g.add_argument("--depends-on",
                   help="dipendenze separate da virgola: parte solo se sono done")
    g.add_argument("--priority", type=int, default=0,
                   help="priorita' scheduler: piu' alto parte prima")
    g.add_argument("--not-before", type=float, default=None,
                   help="epoch: non partire prima di questo istante")
    g.add_argument("--kind", choices=["goal", "piano"], default="goal",
                   help="piano = contenitore senza esecuzione diretta")
    g.add_argument("--max-attempts", type=int, default=1,
                   help="tentativi totali prima di marcare failed")
    g.add_argument("--consenti-parziale", action="store_true",
                   help="accetta un completamento parziale dopo stop anomalo")
    g.add_argument("--criteri", help="criteri di accettazione in JSON")
    g.add_argument("--recovery", help="politica retry delega in JSON")
    g.add_argument("--project", help="progetto registrato in cui lavorare")
    g.add_argument("--root", help="cartella di lavoro esplicita del goal")
    g.set_defaults(func=cmd_goal)

    gs = sub.add_parser("goals", help="elenca goal e piani con stato scheduler")
    gs.add_argument("--pronti", action="store_true",
                    help="mostra solo i goal pronti a partire")
    gs.set_defaults(func=cmd_goals)

    gn = sub.add_parser("goal-next", help="esegue il prossimo goal pronto")
    gn.set_defaults(func=cmd_goal_next)

    sc = sub.add_parser("scheduler", help="coda automatica: esegue i goal pronti uno alla volta")
    sc.add_argument("--interval", type=float, default=5.0,
                    help="secondi di attesa a coda vuota (default 5)")
    sc.add_argument("--una-volta", action="store_true",
                    help="svuota la coda e esci, senza restare in attesa")
    sc.set_defaults(func=cmd_scheduler)

    bk = sub.add_parser("backup", help="salva dati, memoria e chiavi in un archivio")
    bk.add_argument("--out", default="",
                    help="file .zip di destinazione (default: cartella dati/backup)")
    bk.add_argument("--senza-chiavi", action="store_true",
                    help="non includere il .env (l'archivio non contiene segreti)")
    bk.add_argument("--elenco", action="store_true",
                    help="elenca le installazioni con i loro percorsi, senza salvare")
    bk.add_argument("--tutte", action="store_true",
                    help="salva tutte le installazioni, un archivio per ciascuna")
    bk.add_argument("--profilo", default="",
                    help="quale installazione salvare: percorso, cartella dati o id")
    bk.set_defaults(func=cmd_backup)

    rs = sub.add_parser("restore", help="rimette i dati da un archivio di backup")
    rs.add_argument("archivio", help="il .zip creato da `orchestra backup`")
    rs.add_argument("--senza-chiavi", action="store_true",
                    help="non ripristinare il .env")
    rs.add_argument("--profilo", default="",
                    help="dove ripristinare (default: l'installazione corrente)")
    rs.set_defaults(func=cmd_restore)

    pu = sub.add_parser("pulizia", help="pulisce i file temporanei creati dall'agente")
    pu.add_argument("--giorni", type=int, default=7,
                    help="eta' minima in giorni (default 7; 0 = tutti)")
    pu.add_argument("--tipo", default="tutti",
                    help="tutti oppure creato, scaricato, screenshot, temporaneo")
    pu.add_argument("--estensioni", default="",
                    help="estensioni da cercare, separate da virgola (es. png,pdf)")
    pu.add_argument("--cartella", default="",
                    help="sottocartella della radice (default: la radice)")
    pu.add_argument("--ricorsivo", action="store_true",
                    help="cerca anche nelle sottocartelle")
    pu.add_argument("--file", action="append", default=[],
                    help="file esplicito da pulire (ripetibile)")
    pu.add_argument("--applica", action="store_true",
                    help="cancella davvero (senza: solo anteprima)")
    pu.set_defaults(func=cmd_pulizia)

    iz = sub.add_parser("istanze", help="gestisce piu' istanze con porte e cartelle separate")
    izs = iz.add_subparsers(dest="azione")
    izc = izs.add_parser("crea", help="crea una nuova istanza")
    izc.add_argument("nome", help="nome breve dell'istanza (es. cliente-a)")
    izc.add_argument("--porta", type=int, default=None,
                     help="porta del server (default: prima libera da 8737)")
    izc.add_argument("--cartella", default="",
                     help="cartella dati (default: cartella del gestore/dati/nome)")
    izc.add_argument("--progetto", default="",
                     help="cartella di lavoro (default: cartella del gestore/progetti/nome)")
    izc.add_argument("--token", default="",
                     help="token API (default: uno nuovo, distinto per istanza)")
    izc.set_defaults(func=cmd_istanze)
    iza = izs.add_parser("avvia", help="avvia l'istanza in background")
    iza.add_argument("nome", help="nome dell'istanza")
    iza.add_argument("--attesa", type=float, default=40.0,
                     help="secondi da aspettare per la porta (default 40)")
    iza.set_defaults(func=cmd_istanze)
    izf = izs.add_parser("ferma", help="ferma l'istanza")
    izf.add_argument("nome", help="nome dell'istanza")
    izf.add_argument("--attesa", type=float, default=10.0,
                     help="secondi da aspettare per l'uscita (default 10)")
    izf.set_defaults(func=cmd_istanze)
    izr = izs.add_parser("rimuovi", help="rimuove un'istanza ferma dal gestore")
    izr.add_argument("nome", help="nome dell'istanza")
    izr.add_argument("--cancella-dati", action="store_true",
                     help="cancella anche la cartella dati dell'istanza")
    izr.set_defaults(func=cmd_istanze)
    izst = izs.add_parser("stato", help="mostra lo stato di un'istanza o di tutte")
    izst.add_argument("nome", nargs="?", default="",
                      help="nome dell'istanza (vuoto = tutte)")
    izst.set_defaults(func=cmd_istanze)
    izel = izs.add_parser("elenco", help="elenca le istanze e il loro stato")
    izel.set_defaults(func=cmd_istanze, azione="elenco")
    izm = izs.add_parser("menu", help="apre il menu interattivo del gestore")
    izm.set_defaults(func=cmd_istanze, azione="menu")
    iz.set_defaults(func=cmd_istanze)

    u = sub.add_parser("update", help="aggiorna l'app dall'ultima release GitHub")
    u.add_argument("--check", action="store_true",
                   help="controlla soltanto se c'e' un aggiornamento")
    u.add_argument("--auto", action="store_true",
                   help="per gli script: aggiorna in silenzio se serve")
    u.add_argument("--repo", default="advers1ty-it/orchestra",
                   help="repo GitHub delle release")
    u.add_argument("--token", default=None,
                   help="token read-only (default: env ORCHESTRA_UPDATE_TOKEN o token.txt)")
    u.set_defaults(func=cmd_update)

    args = p.parse_args(argv)
    try:
        return args.func(args)
    except CartellaVietata as e:
        # Un rifiuto non e' un guasto: si stampa il motivo e si esce,
        # senza un traceback che seppellisca l'unica riga che conta.
        print(f"{C['r']}rifiuto: {e}{C['x']}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
