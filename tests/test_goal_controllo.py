"""Controllo dei goal: contesto esplicito, stop e ripresa dopo un riavvio.

Questi test non chiamano un provider: sostituiscono `Agent` con un finto
che registra la root e puo' annullare il goal mentre il turno gira. E'
l'integrazione che conta — un `should_continue` solo dichiarato ma mai
passato a `agent.run` non fermerebbe niente, e un `running` rimasto nel
file non verrebbe mai ripreso.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


TMP = tempfile.mkdtemp(prefix="goal-controllo-")
os.environ["ORCHESTRA_HOME"] = TMP
# La configurazione dell'istanza sta nella sua cartella dati: senza
# ORCHESTRA_MODEL il goal si ferma prima di costruire l'agente finto.
with open(os.path.join(TMP, ".env"), "w", encoding="utf-8") as _fh:
    _fh.write("ORCHESTRA_PROVIDER=openrouter\n"
              "ORCHESTRA_MODEL=prova/modello\n"
              "OPENROUTER_API_KEY=chiave-di-prova\n")
root_a = os.path.join(TMP, "progetto-a")
root_b = os.path.join(TMP, "progetto-b")
os.makedirs(root_a)
os.makedirs(root_b)

from orchestra import goal as G  # noqa: E402
from orchestra import progetti as PR  # noqa: E402

PR.registra("Controllo", root_a)


class Stato:
    def __init__(self, fermo="risposta_finale"):
        self.stopped_because = fermo
        self.total_tokens = 7
        self.messages = [SimpleNamespace(role="assistant", content="fatto")]


class AgentFinto:
    mode = "ok"
    visto: dict = {}

    def __init__(self, *args, **kwargs):
        self.progetto = ""
        self.on_event = kwargs.get("on_event") or (lambda *a, **k: None)

    def run(self, testo, should_continue=None):
        from orchestra.tools._guard import _root
        gid = AgentFinto.visto.get("gid")
        AgentFinto.visto = {
            "gid": gid,
            "root": str(_root()),
            "project": getattr(self, "progetto", ""),
            "should_continue": callable(should_continue),
        }
        if AgentFinto.mode == "cancel":
            G.cancel(gid)
            if should_continue is not None and not should_continue(None):
                return Stato("canceled_da_should_continue")
        if AgentFinto.mode in ("cancel_tool", "fail_tool"):
            # Un tool parte e non arriva mai il suo `tool_end`: e' il caso
            # che lasciava la voce aperta nella timeline.
            self.on_event("tool_start", {"name": "shell", "id": "t-open",
                                          "args": {"command": "sleep 30"}})
            if AgentFinto.mode == "cancel_tool":
                G.cancel(gid)
                return Stato("canceled_da_should_continue")
            raise RuntimeError("provider caduto durante il tool")
        # Il testo finale lo produce l'evento, come nel loop vero. Il
        # provider non-streaming invece non emette niente: il suo testo
        # resta nel messaggio assistant dello stato.
        if AgentFinto.mode == "iterazioni":
            # Stessa sequenza del loop reale: `thinking` a ogni giro,
            # poi i tool con il loro esito.
            self.on_event("thinking", {"iteration": 1})
            self.on_event("tool_start", {"name": "read_file", "id": "t1",
                                          "args": {"percorso": "a.txt"}})
            self.on_event("tool_end", {"name": "read_file", "ok": True,
                                      "id": "t1",
                                      "result": "contenuto del file"})
            self.on_event("thinking", {"iteration": 2})
            self.on_event("tool_start", {"name": "shell", "id": "t2",
                                          "args": {"command": "false"}})
            self.on_event("tool_end", {"name": "shell", "ok": False,
                                      "id": "t2",
                                      "result": "comando fallito"})
            self.on_event("testo", {"testo": "due passi"})
        elif AgentFinto.mode != "senza_eventi":
            self.on_event("testo", {"testo": "lavoro fatto"})
        return Stato()


print("\n[1] Progetto e root espliciti")
try:
    G.create("contesto sbagliato", project="Controllo", root=root_b)
    check("progetto e root diversi rifiutati", False, "accettato")
except ValueError as e:
    check("progetto e root diversi rifiutati", "non coincidono" in str(e), str(e))

try:
    G.create("progetto fantasma", project="NonEsiste")
    check("progetto sconosciuto rifiutato", False, "accettato")
except ValueError as e:
    check("progetto sconosciuto rifiutato", "sconosciuto" in str(e), str(e))

g_proj = G.create("lavora nel progetto", project="Controllo")
riga = G.get(g_proj) or {}
check("il goal salva il progetto",
      riga.get("project") == "Controllo", str(riga.get("project")))
check("il goal salva la root del progetto",
      os.path.realpath(str(riga.get("root"))) == os.path.realpath(root_a),
      str(riga.get("root")))
check("il record non salva piu' il campo morto scope",
      "scope" not in riga, str(riga.get("scope")))
try:
    G.create("scope rimosso", scope="code")
    check("scope non e' piu' accettato da create", False, "accettato")
except TypeError:
    check("scope non e' piu' accettato da create", True)

g_root = G.create("lavora in una cartella", root=root_b)
riga_root = G.get(g_root) or {}
check("la root esplicita resta nel goal",
      os.path.realpath(str(riga_root.get("root"))) == os.path.realpath(root_b),
      str(riga_root.get("root")))

print("\n[2] Annullamento di pending e running")
p = G.create("pending da annullare", root=root_b)
check("cancel accetta un pending", G.cancel(p) is True)
check("il pending diventa cancelled",
      (G.get(p) or {}).get("status") == "cancelled")
check("una seconda cancel non trova piu' niente", G.cancel(p) is False)

r = G.create("running da annullare", root=root_b)
G.update(r, status="running")
check("cancel accetta un running", G.cancel(r) is True)
rr = G.get(r) or {}
check("il running diventa cancelled",
      rr.get("status") == "cancelled" and rr.get("cancelled") is True)

print("\n[3] Riavvio: running orfano riconciliato")
s = G.create("interrotto dal riavvio", root=root_b)
G.update(s, status="running", attempts=1)
check("un running senza thread viene trovato", G.riconcilia_running() >= 1)
sg = G.get(s) or {}
check("torna pending dopo il riavvio", sg.get("status") == "pending",
      str(sg.get("status")))
check("l'errore dice perche'", "riavvio" in str(sg.get("error")),
      str(sg.get("error")))
check("il tentativo interrotto non viene consumato",
      sg.get("attempts") == 0, str(sg.get("attempts")))
check("riparte subito", float(sg.get("not_before") or 0) == 0.0,
      str(sg.get("not_before")))

attivo = G.create("ancora in esecuzione", root=root_b)
G.update(attivo, status="running")
G._ATTIVI.add(attivo)
G.riconcilia_running()
check("un running vivo non viene toccato",
      (G.get(attivo) or {}).get("status") == "running")
G._ATTIVI.discard(attivo)
G.update(attivo, status="cancelled")

print("\n[4] should_continue ferma il turno e la root arriva all'agente")
import orchestra.agent as agent_mod  # noqa: E402
import orchestra.providers as providers_mod  # noqa: E402
import orchestra.fallback as fallback_mod  # noqa: E402

originale_agent = agent_mod.Agent
originale_provider = providers_mod.build_provider
originale_delega = G._attacca_delega
originale_catena = fallback_mod.catena_per_agente
agent_mod.Agent = AgentFinto
providers_mod.build_provider = lambda *a, **k: object()
G._attacca_delega = lambda *a, **k: False
fallback_mod.catena_per_agente = lambda *a, **k: []
try:
    AgentFinto.mode = "ok"
    g_run = G.create("gira nella root giusta", project="Controllo")
    G.run_goal(g_run, env={})
    check("l'agente gira nella root del goal",
          AgentFinto.visto.get("root") == os.path.realpath(root_a),
          str(AgentFinto.visto.get("root")))
    check("l'agente conosce il progetto",
          AgentFinto.visto.get("project") == "Controllo",
          str(AgentFinto.visto.get("project")))
    check("il goal completa con la risposta finale",
          (G.get(g_run) or {}).get("status") == "done",
          str((G.get(g_run) or {}).get("status")))

    AgentFinto.mode = "senza_eventi"
    g_noevent = G.create("provider senza streaming", root=root_b)
    G.run_goal(g_noevent, env={})
    riga_noevent = G.get(g_noevent) or {}
    check("un provider senza eventi usa il messaggio assistant",
          riga_noevent.get("last_output") == "fatto",
          str(riga_noevent.get("last_output")))
    check("e il goal non chiude con un risultato vuoto",
          riga_noevent.get("status") == "done",
          str(riga_noevent.get("status")))

    AgentFinto.mode = "iterazioni"
    g_steps = G.create("racconta i passi veri", root=root_b)
    G.run_goal(g_steps, env={})
    riga_steps = G.get(g_steps) or {}
    check("turns conta le iterazioni reali",
          riga_steps.get("turns") == 2, str(riga_steps.get("turns")))
    check("tool_calls conta i tool conclusi",
          riga_steps.get("tool_calls") == 2,
          str(riga_steps.get("tool_calls")))
    check("last_tool e' l'ultimo eseguito",
          riga_steps.get("last_tool") == "shell",
          str(riga_steps.get("last_tool")))
    check("last_tool_ok registra l'esito",
          riga_steps.get("last_tool_ok") is False,
          str(riga_steps.get("last_tool_ok")))
    timeline = riga_steps.get("tool_timeline") or []
    check("la timeline persiste i due tool",
          len(timeline) == 2, str(timeline))
    if len(timeline) == 2:
        primo, secondo = timeline
        check("la timeline ha nome, argomenti e orario",
              primo.get("name") == "read_file"
              and "a.txt" in str(primo.get("args"))
              and isinstance(primo.get("ts"), (int, float)),
              str(primo))
        check("la timeline registra esito, durata e fine",
              primo.get("ok") is True
              and primo.get("esito") == "ok"
              and isinstance(primo.get("ms"), int)
              and primo.get("ms") >= 0
              and isinstance(primo.get("ended_at"), (int, float))
              and primo.get("ended_at") >= primo.get("ts"),
              str(primo))
        check("la timeline registra anche il fallimento",
              secondo.get("name") == "shell"
              and secondo.get("ok") is False
              and secondo.get("esito") == "errore"
              and "fallito" in str(secondo.get("result")),
              str(secondo))

    # Lo scheduler prenota (running) e poi chiama `run_goal`: il percorso
    # prenotato deve eseguire, non essere scambiato per un goal gia' chiuso.
    AgentFinto.mode = "ok"
    g_sched = G.create("prenotato dallo scheduler", root=root_b, priority=50)
    prenotato = G.prenota_prossimo() or {}
    check("lo scheduler prenota il goal piu' urgente",
          prenotato.get("id") == g_sched, str(prenotato.get("id")))
    G.run_goal(g_sched, env={})
    check("un goal prenotato viene eseguito",
          (G.get(g_sched) or {}).get("status") == "done",
          str((G.get(g_sched) or {}).get("status")))

    AgentFinto.mode = "cancel"
    g_stop = G.create("fermati durante il turno", root=root_b)
    AgentFinto.visto["gid"] = g_stop
    G.run_goal(g_stop, env={})
    check("should_continue viene passato ad agent.run",
          AgentFinto.visto.get("should_continue") is True)
    fermo = G.get(g_stop) or {}
    check("il turno annullato chiude il goal come cancelled",
          fermo.get("status") == "cancelled", str(fermo))
    check("il goal annullato non resta attivo",
          g_stop not in G._ATTIVI)

    AgentFinto.mode = "cancel_tool"
    g_cancel_open = G.create("annulla con un tool in corso", root=root_b)
    AgentFinto.visto["gid"] = g_cancel_open
    G.run_goal(g_cancel_open, env={})
    fermo_open = G.get(g_cancel_open) or {}
    check("cancel con tool aperto chiude il goal",
          fermo_open.get("status") == "cancelled", str(fermo_open))
    tl_cancel = fermo_open.get("tool_timeline") or []
    voce_cancel = tl_cancel[0] if tl_cancel else {}
    check("cancel chiude la voce del tool in corso",
          len(tl_cancel) == 1
          and voce_cancel.get("name") == "shell"
          and voce_cancel.get("ok") is False
          and voce_cancel.get("esito") == "interrotto"
          and voce_cancel.get("result") == "interrotto"
          and isinstance(voce_cancel.get("ended_at"), (int, float))
          and isinstance(voce_cancel.get("ms"), int)
          and voce_cancel.get("ms") >= 0,
          str(voce_cancel))

    AgentFinto.mode = "fail_tool"
    g_fail_open = G.create("fallisce con un tool in corso", root=root_b)
    AgentFinto.visto["gid"] = g_fail_open
    G.run_goal(g_fail_open, env={})
    fallito_open = G.get(g_fail_open) or {}
    check("il fallimento con tool aperto chiude il goal",
          fallito_open.get("status") == "failed", str(fallito_open))
    check("il fallimento registra il motivo",
          "RuntimeError" in str(fallito_open.get("error"))
          and "provider caduto" in str(fallito_open.get("error")),
          str(fallito_open.get("error")))
    tl_fail = fallito_open.get("tool_timeline") or []
    voce_fail = tl_fail[0] if tl_fail else {}
    check("il fallimento chiude la voce del tool in corso",
          len(tl_fail) == 1
          and voce_fail.get("ok") is False
          and voce_fail.get("esito") == "interrotto"
          and voce_fail.get("result") == "interrotto"
          and isinstance(voce_fail.get("ended_at"), (int, float))
          and isinstance(voce_fail.get("ms"), int)
          and voce_fail.get("ms") >= 0,
          str(voce_fail))
finally:
    agent_mod.Agent = originale_agent
    providers_mod.build_provider = originale_provider
    G._attacca_delega = originale_delega
    fallback_mod.catena_per_agente = originale_catena
    AgentFinto.mode = "ok"

print("\n[5] Delega nel goal: eredita il modello del padre, niente catalogo")
from orchestra import catalog as catalog_mod  # noqa: E402
from orchestra import routing as routing_mod  # noqa: E402


class ProviderDelega:
    name = "nous"

    def __init__(self, modello):
        self.model = modello


class AgenteDelega:
    def __init__(self, provider, registry, prompt, config, on_event=None):
        self.provider = provider
        self.registry = registry
        self.fallback_chain = []
        self.on_event = on_event or (lambda kind, data: None)

    def run(self, testo):
        self.on_event("tool_start", {"name": "shell", "id": "c1",
                                     "args": {"command": "false"}})
        self.on_event("tool_end", {"name": "shell", "id": "c1",
                                   "ok": False,
                                   "result": "comando figlio fallito"})
        return SimpleNamespace(
            messages=[SimpleNamespace(role="assistant", content="fatto")],
            iterations=1,
            total_tokens=0,
            stopped_because="risposta_finale",
        )


class CatalogoDelega:
    models = {"qualcosa": object()}
    letture = []

    @classmethod
    def fetch(cls, nome):
        # Sentinella: il figlio non ha piu' bisogno del catalogo. La
        # lettura era una chiamata di rete all'avvio solo per instradare.
        cls.letture.append(nome)
        return cls()


class RegistroDelega:
    def __init__(self):
        self.tools = {}

    def register(self, tool):
        self.tools[tool.name] = tool


originale_catalogo = catalog_mod.Catalog
originale_instrada = routing_mod.instrada
provider_costruiti = []
routing_chiamate = []


def build_provider_delega(nome, model="", env=None):
    provider_costruiti.append(model)
    return ProviderDelega(model)


def instrada_delega(catalogo, obiettivo):
    # Sentinella: il figlio non passa piu' dal routing. Se qualcuno ce lo
    # rimettesse, questo contatore lo direbbe invece di lasciar passare
    # un modello che il provider del padre non sa servire.
    routing_chiamate.append(obiettivo)
    return SimpleNamespace(modello=None)


try:
    catalog_mod.Catalog = CatalogoDelega
    routing_mod.instrada = instrada_delega
    agent_mod.Agent = AgenteDelega
    providers_mod.build_provider = build_provider_delega
    fallback_mod.catena_per_agente = lambda *a, **k: []

    reg = RegistroDelega()
    eventi_figlio = []
    attiva = G._attacca_delega(
        reg, {"ORCHESTRA_PROVIDER": "nous",
              "ORCHESTRA_MODEL": "padre/modello"}, 5,
        on_event=lambda kind, data: eventi_figlio.append((kind, dict(data))))
    check("la delega si collega al goal", attiva is True and
          "delega" in reg.tools, str(sorted(reg.tools)))
    check("anche delega_multi e' registrato", "delega_multi" in reg.tools,
          str(sorted(reg.tools)))

    uscita = reg.tools["delega"].handler("compito")
    check("senza scelta del routing il figlio parte col modello del padre",
          provider_costruiti == ["padre/modello"], str(provider_costruiti))
    check("il figlio risponde al padre", "fatto" in uscita, uscita[:80])
    check("il figlio non passa piu' dal routing", not routing_chiamate,
          str(routing_chiamate))
    check("e il catalogo non viene letto per sceglierlo",
          not CatalogoDelega.letture, str(CatalogoDelega.letture))

    # La scelta esplicita in Opzioni: vince sul modello del padre.
    provider_costruiti.clear()
    reg2 = RegistroDelega()
    attiva2 = G._attacca_delega(
        reg2, {"ORCHESTRA_PROVIDER": "nous",
               "ORCHESTRA_MODEL": "padre/modello",
               "ORCHESTRA_MODEL_FIGLIO": "figlio/scelto"}, 5)
    reg2.tools["delega"].handler("compito")
    check("un modello scelto per i figli vince su quello del padre",
          attiva2 is True and provider_costruiti == ["figlio/scelto"],
          str(provider_costruiti))
    check("il figlio manda al goal il suo tool_start",
          any(k == "tool_start" and d.get("figlio") is True
              and str(d.get("id", "")).startswith("figlio:")
              for k, d in eventi_figlio), str(eventi_figlio))
    check("il figlio manda al goal anche il tool_end",
          any(k == "tool_end" and d.get("figlio") is True
              and d.get("ok") is False for k, d in eventi_figlio),
          str(eventi_figlio))
    check("il figlio usa un namespace breve e stabile",
          {d.get("figlio_ns") for _, d in eventi_figlio} == {"f1"}
          and all(str(d.get("id", "")).startswith("figlio:f1:")
                  for _, d in eventi_figlio), str(eventi_figlio))
finally:
    catalog_mod.Catalog = originale_catalogo
    routing_mod.instrada = originale_instrada
    agent_mod.Agent = originale_agent
    providers_mod.build_provider = originale_provider
    fallback_mod.catena_per_agente = originale_catena

print("\n[6] Il figlio del goal entra nella timeline con i suoi tool")
from orchestra.prompt_figlio import PROMPT_FIGLIO  # noqa: E402


class AgenteConFiglio:
    """Il padre delega; il figlio esegue un tool e fallisce."""

    def __init__(self, provider, registry, prompt, config, on_event=None):
        self.provider = provider
        self.registry = registry
        self.on_event = on_event or (lambda kind, data: None)
        self.figlio = prompt == PROMPT_FIGLIO

    def run(self, testo, should_continue=None):
        if self.figlio:
            self.on_event("tool_start", {
                "name": "shell", "id": "c-figlio",
                "args": {"command": "false"}})
            self.on_event("tool_end", {
                "name": "shell", "id": "c-figlio", "ok": False,
                "result": "comando figlio fallito"})
            return SimpleNamespace(
                messages=[SimpleNamespace(role="assistant",
                                          content="risposta figlio")],
                iterations=1, total_tokens=0,
                stopped_because="risposta_finale")
        tool = self.registry.get("delega")
        if tool is not None:
            tool.handler("compito del figlio")
        return SimpleNamespace(
            messages=[SimpleNamespace(role="assistant", content="fatto")],
            iterations=1, total_tokens=0,
            stopped_because="risposta_finale")


originale_catalogo2 = catalog_mod.Catalog
originale_instrada2 = routing_mod.instrada
provider_costruiti.clear()
routing_chiamate.clear()
try:
    catalog_mod.Catalog = CatalogoDelega
    routing_mod.instrada = instrada_delega
    agent_mod.Agent = AgenteConFiglio
    providers_mod.build_provider = build_provider_delega
    fallback_mod.catena_per_agente = lambda *a, **k: []

    g_figlio = G.create("osserva il figlio", root=root_b)
    G.run_goal(g_figlio, env={"ORCHESTRA_PROVIDER": "nous",
                              "ORCHESTRA_MODEL": "padre/modello"})
    riga_figlio = G.get(g_figlio) or {}
    check("il goal col figlio termina done",
          riga_figlio.get("status") == "done", str(riga_figlio))
    tl_figlio = riga_figlio.get("tool_timeline") or []
    voce_figlio = tl_figlio[0] if tl_figlio else {}
    check("la timeline contiene il tool del figlio",
          len(tl_figlio) == 1
          and voce_figlio.get("figlio") is True
          and voce_figlio.get("figlio_ns") == "f1"
          and voce_figlio.get("name") == "shell", str(tl_figlio))
    check("l'errore del figlio e' visibile nella timeline",
          voce_figlio.get("ok") is False
          and "fallito" in str(voce_figlio.get("result")),
          str(voce_figlio))
    etichetta_figlio = "figlio f1:shell"
    check("la scheda riporta il tool del figlio col namespace",
          riga_figlio.get("last_tool") == etichetta_figlio
          and riga_figlio.get("last_tool_ok") is False
          and riga_figlio.get("tool_calls") == 1, str({
              "last_tool": riga_figlio.get("last_tool"),
              "last_tool_ok": riga_figlio.get("last_tool_ok"),
              "tool_calls": riga_figlio.get("tool_calls")}))
finally:
    catalog_mod.Catalog = originale_catalogo2
    routing_mod.instrada = originale_instrada2
    agent_mod.Agent = originale_agent
    providers_mod.build_provider = originale_provider
    fallback_mod.catena_per_agente = originale_catena

print("\n[7] Due figli paralleli: stessa id, voci e padre separati")

# Anche con lo stesso id, padre e figlio non sono la stessa voce. Il
# caso e' artificiale qui, ma e' la seconda difesa se un id del padre
# somiglia a quello gia' prefissato di un figlio.
tl_chiave = []
G._tool_inizio(tl_chiave, {"name": "shell", "id": "x", "figlio": True})
G._tool_inizio(tl_chiave, {"name": "shell", "id": "x", "figlio": False})
G._tool_fine(tl_chiave, {"name": "shell", "id": "x", "figlio": True,
                         "ok": False, "result": "esito figlio"})
G._tool_fine(tl_chiave, {"name": "shell", "id": "x", "figlio": False,
                         "ok": True, "result": "esito padre"})
check("lo stesso id non confonde padre e figlio",
      len(tl_chiave) == 2
      and tl_chiave[0].get("figlio") is True
      and tl_chiave[0].get("result") == "esito figlio"
      and tl_chiave[1].get("figlio") is False
      and tl_chiave[1].get("result") == "esito padre", str(tl_chiave))


class AgenteDueFigli:
    """Due figli emettono lo stesso id, mentre il padre ha il suo tool."""

    barriera = threading.Barrier(2, timeout=5)

    def __init__(self, provider, registry, prompt, config, on_event=None):
        self.provider = provider
        self.registry = registry
        self.on_event = on_event or (lambda kind, data: None)
        self.figlio = prompt == PROMPT_FIGLIO

    def run(self, testo, should_continue=None):
        if self.figlio:
            quale = "uno" if "uno" in testo else "due"
            self.on_event("tool_start", {
                "name": "shell", "id": "c1",
                "args": {"command": f"comando {quale}"}})
            # Entrambi partono prima che uno chiuda: e' la condizione
            # che distingue due timeline davvero separate da due righe
            # che si chiudono per caso.
            try:
                self.barriera.wait()
            except threading.BrokenBarrierError:
                pass
            self.on_event("tool_end", {
                "name": "shell", "id": "c1", "ok": quale == "uno",
                "result": f"esito {quale}"})
            return SimpleNamespace(
                messages=[SimpleNamespace(role="assistant",
                                          content=f"risposta {quale}")],
                iterations=1, total_tokens=0,
                stopped_because="risposta_finale")

        self.on_event("tool_start", {
            "name": "shell", "id": "c1", "args": {"command": "padre"}})
        tool = self.registry.get("delega_multi")
        if tool is not None:
            tool.handler(["compito uno", "compito due"])
        self.on_event("tool_end", {
            "name": "shell", "id": "c1", "ok": True,
            "result": "esito padre"})
        return SimpleNamespace(
            messages=[SimpleNamespace(role="assistant", content="fatto")],
            iterations=1, total_tokens=0,
            stopped_because="risposta_finale")


originale_catalogo3 = catalog_mod.Catalog
originale_instrada3 = routing_mod.instrada
try:
    catalog_mod.Catalog = CatalogoDelega
    routing_mod.instrada = instrada_delega
    agent_mod.Agent = AgenteDueFigli
    providers_mod.build_provider = build_provider_delega
    fallback_mod.catena_per_agente = lambda *a, **k: []

    g_due = G.create("due figli in parallelo", root=root_b)
    G.run_goal(g_due, env={"ORCHESTRA_PROVIDER": "nous",
                           "ORCHESTRA_MODEL": "padre/modello"})
    riga_due = G.get(g_due) or {}
    voci_due = [e for e in (riga_due.get("tool_timeline") or [])
                if isinstance(e, dict)]
    figli_due = [e for e in voci_due if e.get("figlio")]
    padre_due = [e for e in voci_due if not e.get("figlio")]
    check("i due figli entrano entrambi nella timeline",
          len(figli_due) == 2, str(voci_due))
    ns_due = {str(e.get("figlio_ns") or "") for e in figli_due}
    check("i due figli hanno id e nomi brevi distinti",
          len({e.get("id") for e in figli_due}) == 2
          and ns_due == {"f1", "f2"}, str(figli_due))
    check("i due figli chiudono ciascuno la propria voce",
          all(e.get("ok") is not None for e in figli_due)
          and {e.get("result") for e in figli_due} == {"esito uno", "esito due"},
          str(figli_due))
    check("il tool del padre resta separato e chiuso",
          len(padre_due) == 1 and padre_due[0].get("ok") is True
          and padre_due[0].get("result") == "esito padre", str(padre_due))
    check("la scheda resta sul tool del padre",
          riga_due.get("last_tool") == "shell"
          and riga_due.get("last_tool_ok") is True
          and riga_due.get("tool_calls") == 3, str({
              "last_tool": riga_due.get("last_tool"),
              "last_tool_ok": riga_due.get("last_tool_ok"),
              "tool_calls": riga_due.get("tool_calls")}))
finally:
    catalog_mod.Catalog = originale_catalogo3
    routing_mod.instrada = originale_instrada3
    agent_mod.Agent = originale_agent
    providers_mod.build_provider = originale_provider
    fallback_mod.catena_per_agente = originale_catena

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
