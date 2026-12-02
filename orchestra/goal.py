"""Obiettivi persistenti per Orchestra.

Un obiettivo è un lavoro lungo che l'agente è invitato a completare in
autonomia. La persistenza serve a un motivo solo: se il processo si
chiude (errore, riavvio, utente che va a dormire) l'obiettivo non
sparisce, e si può riprendere o interrompere da fuori.

Il modulo tiene due cose insieme: il registro su disco e lo scheduler che
preleva i goal pronti. Un goal può dipendere da altri, avere priorità e
una finestra di avvio, oppure essere un `piano` che raggruppa figli.
L'esecuzione usa un Agent con la root del progetto del goal; la delega a
sotto-agenti è opzionale e resta confinata al goal che la chiede. Lo
scheduler vive nel processo di Orchestra: senza processo non riparte da
solo; un `running` rimasto da un avvio precedente viene rimesso in coda
alla prima lettura del registro (vedi `riconcilia_running`).
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from itertools import count
from typing import Any, Callable
from . import redazione
from .dati import cartella_dati, percorso


def _path() -> str:
    return percorso("goals.json")

def _lock() -> threading.Lock:
    global _GOAL_LOCK
    try:
        return _GOAL_LOCK
    except NameError:
        _GOAL_LOCK = threading.Lock()
        return _GOAL_LOCK


_GOAL_LOCK = threading.Lock()

# I goal che questo processo sta eseguendo davvero. Un `running` che non
# compare qui e' un residuo di un processo precedente: al riavvio nessun
# thread lo sta portando avanti, e lasciarlo `running` significherebbe
# aspettare per sempre un lavoro che non esiste piu'.
_ATTIVI: set[str] = set()

# Chi possiede un goal attivo. La prenotazione nasce in un thread e
# l'esecuzione parte in un altro: senza proprietario, un secondo
# `run_goal` sullo stesso id crederebbe di essere lui a doverlo eseguire.
# Assente = prenotato ma non ancora reclamato.
_TITOLARI: dict[str, int] = {}

# Durata del lease di un goal in esecuzione. Un processo che non batte
# il cuore entro questo tempo viene considerato morto e il goal torna
# disponibile per la ripresa.
LEASE_DURATA = 30.0

# La timeline dei tool vive nel record del goal: e' quello che la scheda
# mostra mentre il goal gira e che resta leggibile dopo un riavvio. E'
# limitata perche' un goal lungo puo' fare centinaia di chiamate e
# `goals.json` viene riscritto a ogni evento.
_MAX_TOOL_TIMELINE = 50
_MAX_TOOL_ARGS = 300
_MAX_TOOL_RESULT = 200


def _load() -> list[dict[str, Any]]:
    path = _path()
    if not os.path.exists(path):
        return []
    try:
        goals = json.load(open(path, encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    if isinstance(goals, list):
        # `scope` era un campo salvato e mai letto. I record vecchi lo
        # hanno ancora: si toglie qui, cosi' sparisce anche dalle API e
        # dalla prossima riscrittura del file.
        for g in goals:
            if isinstance(g, dict):
                g.pop("scope", None)
    return goals


def _save(goals: list[dict[str, Any]]) -> None:
    # La cartella dei dati la crea `dati.py`, che e' l'unico che sa
    # dove sta (ORCHESTRA_HOME, o l'hash dell'installazione). Qui
    # prima c'era un `_home()` che non esisteva: il NameError arrivava
    # alla prima scrittura, cioe' al primo obiettivo creato.
    cartella_dati()
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(goals, f, indent=2, ensure_ascii=False)
    os.replace(tmp, _path())


def _testo_breve(valore: Any, limite: int) -> str:
    """Redige e taglia un valore destinato alla timeline.

    Gli argomenti di un tool possono contenere una chiave (un `curl` con
    l'header di autorizzazione, un `export` in shell): la timeline finisce
    su disco, quindi si redige qui una volta, non a ogni lettura.
    """
    try:
        testo = (valore if isinstance(valore, str)
                 else json.dumps(redazione.redigi_dati(valore),
                                 ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        testo = str(valore)
    testo = redazione.redigi(testo)
    if len(testo) > limite:
        testo = testo[: max(0, limite - 1)].rstrip() + "…"
    return testo


def _tool_inizio(timeline: list[dict[str, Any]],
                 data: dict[str, Any]) -> None:
    nome = str(data.get("name") or "").strip() or "tool"
    timeline.append({
        "id": str(data.get("id") or ""),
        "name": nome,
        "args": _testo_breve(data.get("args") or {}, _MAX_TOOL_ARGS),
        "ts": time.time(),
        "ended_at": None,
        "ok": None,
        "esito": None,
        "figlio": bool(data.get("figlio")),
        "figlio_ns": str(data.get("figlio_ns") or ""),
        "ms": None,
        "result": "",
    })
    if len(timeline) > _MAX_TOOL_TIMELINE:
        del timeline[:-_MAX_TOOL_TIMELINE]


def _etichetta_tool(data: dict[str, Any]) -> str:
    """Il nome che la scheda mostra per un tool, padre o figlio.

    La timeline ripete la stessa forma in JS: i test verificano che le
    due viste restino allineate.
    """
    nome = str(data.get("name") or "").strip() or "tool"
    if not data.get("figlio"):
        return nome
    ns = str(data.get("figlio_ns") or "").strip()
    return "figlio" + (f" {ns}" if ns else "") + ":" + nome


def _tool_fine(timeline: list[dict[str, Any]],
               data: dict[str, Any]) -> None:
    """Chiude la voce aperta corrispondente all'evento `tool_end`.

    L'`id` e' la chiave giusta: in un turno possono girare piu' tool con
    lo stesso nome, e chiuderli per nome darebbe la durata al primo che
    capita. Il ripiego sul nome serve solo per gli eventi di tool mai
    partiti (tempo scaduto, cancel): li' non c'e' una voce da chiudere e
    la si crea conclusa.
    """
    ident = str(data.get("id") or "")
    nome = str(data.get("name") or "").strip() or "tool"
    voce = None
    for e in reversed(timeline):
        if e.get("ok") is not None:
            continue
        if ((ident and e.get("id") == ident
             and bool(e.get("figlio")) == bool(data.get("figlio")))
                or (not ident and e.get("name") == nome
                    and bool(e.get("figlio")) == bool(data.get("figlio")))):
            voce = e
            break
    now = time.time()
    if voce is None:
        voce = {"id": ident, "name": nome, "args": "", "ts": now,
                "ended_at": None, "ok": None, "esito": None,
                "figlio": bool(data.get("figlio")),
                "figlio_ns": str(data.get("figlio_ns") or ""), "ms": None,
                "result": ""}
        timeline.append(voce)
        if len(timeline) > _MAX_TOOL_TIMELINE:
            del timeline[:-_MAX_TOOL_TIMELINE]
    inizio = float(voce.get("ts") or now)
    voce["ended_at"] = now
    voce["ok"] = bool(data.get("ok"))
    voce["esito"] = "ok" if voce["ok"] else "errore"
    voce["figlio"] = bool(data.get("figlio"))
    if data.get("figlio_ns"):
        voce["figlio_ns"] = str(data["figlio_ns"])
    voce["ms"] = max(0, int((now - inizio) * 1000))
    voce["result"] = _testo_breve(data.get("result") or "", _MAX_TOOL_RESULT)


def _chiudi_timeline(timeline: list[dict[str, Any]],
                     esito: str = "interrotto") -> int:
    """Chiude le voci rimaste aperte quando il goal si ferma.

    Un tool puo' essere ancora in corso quando il goal viene annullato o
    quando un'eccezione interrompe il turno: `tool_end` non arriva e la
    voce resta con `ok` a None. La scheda la mostrerebbe "in corso" per
    sempre, anche a goal fermo. Qui si chiude con un esito esplicito,
    lasciando intatte le voci gia' concluse.
    """
    now = time.time()
    chiuse = 0
    for voce in timeline:
        if not isinstance(voce, dict) or voce.get("ok") is not None:
            continue
        inizio = float(voce.get("ts") or now)
        voce["ended_at"] = now
        voce["ok"] = False
        voce["esito"] = esito
        voce["ms"] = max(0, int((now - inizio) * 1000))
        voce["result"] = _testo_breve(esito, _MAX_TOOL_RESULT)
        chiuse += 1
    return chiuse


def riconcilia_running() -> int:
    """Rimette in coda i `running` rimasti da un processo precedente.

    Un goal interrotto da un riavvio non ha piu' nessun thread che lo
    esegue, ma il file dice ancora `running`: la UI lo mostra occupato e
    lo scheduler non lo seleziona mai. Qui torna `pending`, con il motivo
    scritto e senza consumare un tentativo — il tentativo interrotto non
    e' un fallimento del goal.
    """
    toccati = 0
    adesso = time.time()
    with _lock():
        goals = _load()
        for g in goals:
            gid = g.get("id")
            if g.get("status") != "running" or not gid or gid in _ATTIVI:
                continue
            # Un lease ancora valido appartiene a un altro processo (o allo
            # stesso, ma allora sarebbe in _ATTIVI): non si tocca.
            lease = float(g.get("lease_expires") or 0.0)
            if lease and lease > adesso:
                continue
            tentativi = int(g.get("attempts") or 0)
            g["attempts"] = max(0, tentativi - 1)
            g["status"] = "pending"
            g["not_before"] = 0.0
            g["lease_id"] = ""
            g["lease_expires"] = 0.0
            g["heartbeat_at"] = 0.0
            g["error"] = "interrotto da un riavvio: riprogrammato"
            g["updated_at"] = adesso
            toccati += 1
        if toccati:
            _save(goals)
    return toccati


def list_goals() -> list[dict[str, Any]]:
    riconcilia_running()
    return _load()


def get(goal_id: str) -> dict[str, Any] | None:
    riconcilia_running()
    for g in _load():
        if g.get("id") == goal_id:
            return g
    return None


def _normalizza_lista_id(valori: Any) -> list[str]:
    if valori is None:
        return []
    if isinstance(valori, str):
        valori = [v.strip() for v in valori.split(",")]
    if not isinstance(valori, (list, tuple)):
        raise ValueError("dipendenze non in lista")
    out = []
    for v in valori:
        s = str(v or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def _mappa(goals: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {g.get("id"): g for g in goals if g.get("id")}


def _ha_ciclo(goals: list[dict[str, Any]]) -> bool:
    by_id = _mappa(goals)
    visitati: set[str] = set()
    in_corso: set[str] = set()

    def visita(gid: str) -> bool:
        if gid in in_corso:
            return True
        if gid in visitati:
            return False
        in_corso.add(gid)
        g = by_id.get(gid) or {}
        for dip in (g.get("depends_on") or []):
            if dip in by_id and visita(dip):
                return True
        in_corso.remove(gid)
        visitati.add(gid)
        return False

    return any(visita(gid) for gid in by_id)


def _valida_collegamenti(
    goals: list[dict[str, Any]],
    *,
    goal_id: str,
    parent_id: str | None,
    depends_on: list[str],
    kind: str,
) -> None:
    if kind not in ("goal", "piano"):
        raise ValueError("kind deve essere 'goal' o 'piano'")
    by_id = _mappa(goals)
    if parent_id is not None:
        if parent_id == goal_id:
            raise ValueError("un goal non puo' essere padre di se stesso")
        if parent_id not in by_id:
            raise ValueError(f"padre sconosciuto: {parent_id}")
    for dip in depends_on:
        if dip == goal_id:
            raise ValueError("un goal non puo' dipendere da se stesso")
        if dip not in by_id:
            raise ValueError(f"dipendenza sconosciuta: {dip}")
    provvisori = []
    for g in goals:
        if g.get("id") == goal_id:
            copia = dict(g)
            copia["parent_id"] = parent_id
            copia["depends_on"] = list(depends_on)
            provvisori.append(copia)
        else:
            provvisori.append(g)
    if _ha_ciclo(provvisori):
        raise ValueError("dipendenze circolari non ammesse")


def _canonico(percorso: str) -> str:
    return os.path.normcase(os.path.realpath(
        os.path.abspath(os.path.expanduser(percorso or ""))))


def _contesto(project: str | None, root: str | None) -> tuple[str, str]:
    """Risolve il progetto e la root ESpliciti di un goal.

    Il goal non deve dipendere dalla cartella corrente del processo che
    lo lancia: quella, in un server, e' la cartella di installazione. Se
    il progetto e' indicato, la sua root registrata e' l'unica valida; se
    sono indicati entrambi, devono coincidere. Un progetto sconosciuto o
    una root inesistente sono errori espliciti, non fallback silenziosi.
    """
    from . import progetti as _pr

    nome = str(project or "").strip()
    percorso = str(root or "").strip()
    if nome:
        registrato = _pr.percorso_di(nome)
        if not registrato:
            raise ValueError(f"progetto sconosciuto: {nome}")
        if percorso and _canonico(percorso) != _canonico(registrato):
            raise ValueError(
                f"progetto e root non coincidono: {nome} e' in {registrato}")
        percorso = registrato
    if not percorso:
        percorso = os.getcwd()
    percorso = os.path.abspath(os.path.expanduser(percorso))
    if not os.path.isdir(percorso):
        raise ValueError(f"root inesistente: {percorso}")
    return nome, percorso


def create(objective: str, *, profile: str | None = None,
           max_iterations: int = 60,
           parent_id: str | None = None, depends_on: Any = None,
           priority: int = 0, not_before: float | None = None,
           kind: str = "goal", max_attempts: int = 1,
           consenti_parziale: bool = False,
           criteri: list[dict[str, Any]] | None = None,
           recovery: dict[str, Any] | None = None,
           project: str | None = None,
           root: str | None = None) -> str:
    project, root = _contesto(project, root)
    goal_id = f"g{uuid.uuid4().hex[:16]}"
    now = time.time()
    depends = _normalizza_lista_id(depends_on)
    try:
        priority = int(priority or 0)
    except (TypeError, ValueError):
        raise ValueError("priority deve essere un intero")
    if not_before is not None:
        try:
            not_before = float(not_before)
        except (TypeError, ValueError):
            raise ValueError("not_before deve essere un epoch")
    try:
        max_attempts = max(1, int(max_attempts or 1))
    except (TypeError, ValueError):
        raise ValueError("max_attempts deve essere >= 1")
    if criteri is not None and not isinstance(criteri, list):
        raise ValueError("criteri deve essere una lista")
    if recovery is not None and not isinstance(recovery, dict):
        raise ValueError("recovery deve essere un oggetto")
    goal = {
        "id": goal_id,
        "objective": objective,
        "profile": profile,
        "project": project,
        "root": root,
        "kind": kind,
        "max_iterations": max(1, int(max_iterations or 1)),
        "parent_id": parent_id,
        "depends_on": depends,
        "priority": priority,
        "not_before": not_before or 0.0,
        "max_attempts": max_attempts,
        "attempts": 0,
        "consenti_parziale": bool(consenti_parziale),
        "criteri": list(criteri or []),
        "recovery": dict(recovery or {}),
        "status": "pending",
        "created_at": now,
        "updated_at": now,
        "turns": 0,
        "tool_calls": 0,
        "last_tool": "",
        "last_tool_ok": None,
        "tool_timeline": [],
        "tokens": 0,
        "last_output": "",
        "error": "",
        "cancelled": False,
        "paused_at": 0.0,
        "lease_id": "",
        "lease_owner": "",
        "lease_expires": 0.0,
        "heartbeat_at": 0.0,
    }
    with _lock():
        goals = _load()
        _valida_collegamenti(goals, goal_id=goal_id, parent_id=parent_id,
                             depends_on=depends, kind=kind)
        goals.append(goal)
        _save(goals)
    return goal_id


def update(goal_id: str, **fields: Any) -> None:
    with _lock():
        goals = _load()
        for g in goals:
            if g.get("id") == goal_id:
                g.update(fields)
                g["updated_at"] = time.time()
                break
        _save(goals)


def cancel(goal_id: str) -> bool:
    """Annulla un goal pending o running.

    Un pending non ha nessun thread da fermare: si marca e basta. Un
    running riceve anche `cancelled=True`, che il suo `should_continue`
    legge al prossimo punto sicuro del loop.
    """
    with _lock():
        goals = _load()
        for g in goals:
            if (g.get("id") == goal_id
                    and g.get("status") in ("pending", "running", "paused")):
                g["cancelled"] = True
                g["status"] = "cancelled"
                g["lease_id"] = ""
                g["lease_expires"] = 0.0
                g["updated_at"] = time.time()
                _save(goals)
                return True
    return False


def pausa(goal_id: str) -> bool:
    """Mette in pausa un goal pending o running.

    Un pending si ferma subito; un running viene fermato al prossimo
    punto sicuro del loop, come per cancel, ma resta `paused` invece di
    `cancelled` e puo' essere ripreso.
    """
    with _lock():
        goals = _load()
        for g in goals:
            if (g.get("id") == goal_id
                    and g.get("status") in ("pending", "running")):
                g["cancelled"] = False
                g["status"] = "paused"
                g["paused_at"] = time.time()
                g["updated_at"] = time.time()
                g["lease_id"] = ""
                g["lease_expires"] = 0.0
                g["heartbeat_at"] = 0.0
                _save(goals)
                break
        else:
            return False
    _rilascia_goal(goal_id)
    return True


def riprendi(goal_id: str, env: dict[str, str] | None = None,
            avvia: bool = True) -> bool:
    """Riprende un goal in pausa.

    Torna `pending`; con `avvia=True` (default) avvia anche il thread,
    come `start_goal`, senza ricreare il goal.
    """
    with _lock():
        goals = _load()
        ripreso = False
        for g in goals:
            if g.get("id") == goal_id and g.get("status") == "paused":
                g["status"] = "pending"
                g["cancelled"] = False
                g["paused_at"] = 0.0
                g["error"] = ""
                g["updated_at"] = time.time()
                ripreso = True
                break
        if ripreso:
            _save(goals)
    if not ripreso:
        return False
    if avvia:
        try:
            goal = get(goal_id) or {}
            motivo = motivo_non_pronto(goal)
            if motivo:
                return False
            env = env or _env()
            threading.Thread(target=run_goal,
                            args=(goal_id, env),
                            daemon=True).start()
        except Exception:
            return False
    return True


def batti(goal_id: str) -> bool:
    """Aggiorna heartbeat e lease di un goal running."""
    adesso = time.time()
    with _lock():
        goals = _load()
        for g in goals:
            if g.get("id") == goal_id and g.get("status") == "running":
                g["heartbeat_at"] = adesso
                g["lease_expires"] = adesso + LEASE_DURATA
                g["updated_at"] = adesso
                _save(goals)
                return True
    return False


def lease_valido(goal_id: str) -> bool:
    g = get(goal_id)
    if not g or g.get("status") != "running":
        return False
    lease = float(g.get("lease_expires") or 0.0)
    return bool(lease and lease > time.time())


def annulla(goal_id: str) -> bool:
    """Alias italiano di `cancel`."""
    return cancel(goal_id)

# alias inglesi
pause = pausa
resume = riprendi
heartbeat = batti
riconcilia_lease = riconcilia_running


def aggiorna(goal_id: str, *, depends_on: Any = None,
             parent_id: Any = "__invariato__", priority: Any = None,
             not_before: Any = None) -> dict[str, Any]:
    """Ripianifica un goal pending: dipendenze, padre, priorita', schedulazione."""
    with _lock():
        goals = _load()
        by_id = _mappa(goals)
        g = by_id.get(goal_id)
        if not g:
            raise ValueError(f"goal sconosciuto: {goal_id}")
        if g.get("status") not in ("pending",):
            raise ValueError("si ripianifica solo un goal pending")
        nuove_dip = (list(g.get("depends_on") or []) if depends_on is None
                     else _normalizza_lista_id(depends_on))
        nuovo_padre = g.get("parent_id") if parent_id == "__invariato__" else parent_id
        if priority is None:
            nuova_priorita = int(g.get("priority") or 0)
        else:
            try:
                nuova_priorita = int(priority or 0)
            except (TypeError, ValueError):
                raise ValueError("priority deve essere un intero")
        if not_before is None:
            nuovo_quando = float(g.get("not_before") or 0.0)
        else:
            try:
                nuovo_quando = float(not_before)
            except (TypeError, ValueError):
                raise ValueError("not_before deve essere un epoch")
        _valida_collegamenti(goals, goal_id=goal_id, parent_id=nuovo_padre,
                             depends_on=nuove_dip, kind=g.get("kind") or "goal")
        g["depends_on"] = nuove_dip
        g["parent_id"] = nuovo_padre
        g["priority"] = nuova_priorita
        g["not_before"] = nuovo_quando
        g["updated_at"] = time.time()
        _save(goals)
        return dict(g)


def _figli(goals: list[dict[str, Any]], goal_id: str) -> list[dict[str, Any]]:
    return [g for g in goals if (g.get("parent_id") == goal_id)]


def aggiorna_piani() -> int:
    """Chiude automaticamente i contenitori `piano` con figli tutti done.

    Un piano non gira mai un agente: e' un contenitore osservabile. Se un
    figlio fallisce/cancella e non ne restano in pending/running, il piano
    fallisce con il motivo esplicito invece di restare appeso.
    """
    toccati = 0
    with _lock():
        goals = _load()
        by_id = _mappa(goals)
        for g in goals:
            if (g.get("kind") or "goal") != "piano":
                continue
            if g.get("status") not in ("pending", "running", "paused"):
                continue
            figli = _figli(goals, g.get("id"))
            if not figli:
                continue
            stati = {f.get("status") for f in figli}
            if stati <= {"done"}:
                g["status"] = "done"
                g["error"] = ""
                g["updated_at"] = time.time()
                toccati += 1
            elif stati & {"failed", "cancelled"} and not (stati & {"pending", "running", "paused"}):
                primi = [f for f in figli if f.get("status") in ("failed", "cancelled")]
                g["status"] = "failed"
                g["error"] = ("figlio fallito: " + ", ".join(
                    f"{f.get('id')}:{f.get('status')}" for f in primi[:3]))
                g["updated_at"] = time.time()
                toccati += 1
        if toccati:
            _save(goals)
    return toccati


def dipendenze_mancanti(
    goal: dict[str, Any],
    by_id: dict[str, dict[str, Any]] | None = None,
) -> list[str]:
    if by_id is None:
        by_id = _mappa(_load())
    mancanti = []
    for dip in (goal.get("depends_on") or []):
        d = by_id.get(dip)
        if d is None or d.get("status") != "done":
            mancanti.append(dip)
    return mancanti


def bloccato_da_fallimento(
    goal: dict[str, Any],
    by_id: dict[str, dict[str, Any]] | None = None,
) -> list[str]:
    if by_id is None:
        by_id = _mappa(_load())
    rotti = []
    for dip in (goal.get("depends_on") or []):
        d = by_id.get(dip)
        if d is not None and d.get("status") in ("failed", "cancelled"):
            rotti.append(dip)
    return rotti


def motivo_non_pronto(
    goal: dict[str, Any],
    by_id: dict[str, dict[str, Any]] | None = None,
    now: float | None = None,
) -> str:
    if (goal.get("kind") or "goal") != "goal":
        return "i piani contenitore non si eseguono direttamente"
    if goal.get("status") != "pending":
        return f"stato {goal.get('status')}, non pending"
    now = time.time() if now is None else float(now)
    if float(goal.get("not_before") or 0.0) > now:
        return "schedulato nel futuro"
    rotti = bloccato_da_fallimento(goal, by_id)
    if rotti:
        return "dipendenza fallita/cancellata: " + ", ".join(rotti)
    mancanti = dipendenze_mancanti(goal, by_id)
    if mancanti:
        return "in attesa di: " + ", ".join(mancanti)
    return ""


def prossimo_pronto(now: float | None = None) -> dict[str, Any] | None:
    riconcilia_running()
    aggiorna_piani()
    now = time.time() if now is None else float(now)
    goals = _load()
    by_id = _mappa(goals)
    candidati = []
    for g in goals:
        if not motivo_non_pronto(g, by_id, now):
            candidati.append(g)
    if not candidati:
        return None
    candidati.sort(key=lambda g: (-int(g.get("priority") or 0),
                                  float(g.get("created_at") or 0.0),
                                  str(g.get("id"))))
    return dict(candidati[0])


def _prenota(gid: str) -> dict[str, Any] | None:
    with _lock():
        goals = _load()
        by_id = _mappa(goals)
        g = by_id.get(gid)
        if not g:
            return None
        if motivo_non_pronto(g, by_id):
            return None
        g["attempts"] = int(g.get("attempts") or 0) + 1
        g["status"] = "running"
        g["error"] = ""
        g["paused_at"] = 0.0
        adesso = time.time()
        g["updated_at"] = adesso
        g["lease_id"] = uuid.uuid4().hex
        g["lease_owner"] = f"{os.getpid()}:{threading.get_ident()}"
        g["lease_expires"] = adesso + LEASE_DURATA
        g["heartbeat_at"] = adesso
        # La prenotazione e' gia' un'esecuzione in corso: la
        # riconciliazione non deve scambiarla per un running orfano nel
        # breve tratto fra questo punto e l'avvio del thread.
        _ATTIVI.add(gid)
        _TITOLARI.pop(gid, None)
        _save(goals)
        return dict(g)


def _rilascia_goal(goal_id: str) -> None:
    with _lock():
        titolare = _TITOLARI.get(goal_id)
        if titolare not in (None, threading.get_ident()):
            return
        _ATTIVI.discard(goal_id)
        _TITOLARI.pop(goal_id, None)


def prenota_prossimo() -> dict[str, Any] | None:
    """Seleziona e prenota il prossimo goal pronto, senza eseguirlo."""
    prossimo = prossimo_pronto()
    if not prossimo:
        return None
    return _prenota(prossimo["id"])


def esegui_prossimo(env: dict[str, str] | None = None,
                    extra_prompt: str = "") -> dict[str, Any] | None:
    """Esegue in modo sincrono il prossimo goal pronto. Torna il goal finale."""
    prenotato = prenota_prossimo()
    if not prenotato:
        return None
    run_goal(prenotato["id"], env=env, extra_prompt=extra_prompt)
    aggiorna_piani()
    return get(prenotato["id"])


def accoda_prossimo(env: dict[str, str] | None = None,
                    extra_prompt: str = "") -> dict[str, Any] | None:
    """Prenota il prossimo goal e lo avvia in un thread daemon."""
    prenotato = prenota_prossimo()
    if not prenotato:
        return None
    env = env or _env()
    threading.Thread(target=run_goal,
                     args=(prenotato["id"], env, extra_prompt),
                     daemon=True).start()
    return prenotato


# --------------------------------------------------------------------------
# Coda automatica: un loop che svuota i goal pronti, uno alla volta.
#
# Uno alla volta, non in parallelo: due agenti sullo stesso registro e
# sullo stesso budget si pestano i piedi, e due run concorrenti sullo
# stesso goals.json si rubano la prenotazione. La coda e' un singolo
# consumatore, e resta spenta di default: accenderla spende token veri.
# --------------------------------------------------------------------------

_sched_lock = threading.Lock()
_sched = {"running": False, "interval": 5.0, "last_id": None,
          "last_status": "", "rounds": 0, "error": ""}


def scheduler_status() -> dict[str, Any]:
    with _sched_lock:
        return dict(_sched)


def scheduler_start(env: dict[str, str] | None = None,
                    interval: float = 5.0) -> bool:
    """Avvia la coda automatica in un thread daemon. False se gia' attiva."""
    with _sched_lock:
        if _sched["running"]:
            return False
        try:
            interval = max(1.0, float(interval or 5.0))
        except (TypeError, ValueError):
            interval = 5.0
        _sched["running"] = True
        _sched["interval"] = interval
        _sched["error"] = ""
    env = env or _env()
    threading.Thread(target=_scheduler_loop, args=(env,), daemon=True).start()
    return True


def scheduler_stop() -> bool:
    with _sched_lock:
        _sched["running"] = False
    return True


def _scheduler_loop(env: dict[str, str]) -> None:
    while True:
        with _sched_lock:
            if not _sched["running"]:
                return
            interval = _sched["interval"]
        try:
            g = esegui_prossimo(env=env)
        except Exception as e:  # noqa: BLE001 - la coda non deve morire
            with _sched_lock:
                _sched["error"] = f"{type(e).__name__}: {e}"
            time.sleep(interval)
            continue
        with _sched_lock:
            _sched["rounds"] += 1
            if g:
                _sched["last_id"] = g.get("id")
                _sched["last_status"] = g.get("status", "")
        time.sleep(0 if g else interval)


def svuota_coda(env: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Esegue tutti i goal pronti, in ordine, finche' ce ne sono.

    Versione sincrona per CLI e test: torna la lista dei goal finali.
    """
    env = env or _env()
    fatti = []
    while True:
        g = esegui_prossimo(env=env)
        if not g:
            return fatti
        fatti.append(g)


def _env(path: str = "orchestra/.env") -> dict[str, str]:
    try:
        from .providers import ambiente
        return ambiente(path)
    except Exception:
        import os as _os
        return dict(_os.environ)


def _backoff_retry(attempts: int) -> float:
    try:
        n = max(1, int(attempts or 1))
    except (TypeError, ValueError):
        n = 1
    return float(min(300, 5 * n))


def _aggiorna_dopo_fallimento(goal_id: str, motivo: str) -> dict[str, Any]:
    """Registra un fallimento con retry limitato, senza eccezioni.

    Torna il goal aggiornato. Se restano tentativi, il goal torna pending
    con backoff; altrimenti diventa failed con il motivo esplicito.
    """
    with _lock():
        goals = _load()
        by_id = _mappa(goals)
        g = by_id.get(goal_id)
        if not g:
            return {}
        tentativi = int(g.get("attempts") or 0)
        massimi = max(1, int(g.get("max_attempts") or 1))
        now = time.time()
        if tentativi < massimi:
            g["status"] = "pending"
            g["not_before"] = now + _backoff_retry(tentativi)
            g["error"] = f"{motivo} (retry {tentativi}/{massimi})"
        else:
            g["status"] = "failed"
            g["error"] = motivo
        g["updated_at"] = now
        _save(goals)
        return dict(g)


def run_goal(goal_id: str, env: dict[str, str] | None = None,
             extra_prompt: str = "") -> None:
    """Esegue l'obiettivo in autonomia. Aggiorna lo stato mentre gira."""
    goal = get(goal_id)
    if not goal:
        return
    if (goal.get("kind") or "goal") != "goal":
        _rilascia_goal(goal_id)
        update(goal_id, status="failed",
               error="i piani contenitore non si eseguono: usare lo scheduler")
        return
    root = str(goal.get("root") or "").strip()
    if not root or not os.path.isdir(root):
        _rilascia_goal(goal_id)
        update(goal_id, status="failed",
               error=f"root del goal inesistente: {root or '(mancante)'}")
        return
    io = threading.get_ident()
    if goal.get("status") == "running" and goal_id in _ATTIVI:
        # Prenotato da `_prenota`: e' gia' running, e la sua dipendenza e'
        # stata verificata al momento della prenotazione. Si reclama, non
        # si ri-prenota.
        with _lock():
            titolare = _TITOLARI.get(goal_id)
            if titolare not in (None, io):
                return
            _TITOLARI[goal_id] = io
            g = _mappa(_load()).get(goal_id)
            if not g or g.get("status") != "running":
                _ATTIVI.discard(goal_id)
                _TITOLARI.pop(goal_id, None)
                return
            goal = dict(g)
    else:
        if goal.get("status") != "paused":
            motivo = motivo_non_pronto(goal)
            if motivo:
                # Lo scheduler seleziona solo goal pronti; un avvio diretto con
                # dipendenze insoddisfatte non bypassa il piano, resta pending.
                update(goal_id, error=motivo)
                return
        env = env or _env()
        with _lock():
            goals = _load()
            by_id = _mappa(goals)
            g = by_id.get(goal_id)
            if not g or g.get("status") not in ("pending", "paused"):
                return
            g["attempts"] = int(g.get("attempts") or 0) + 1
            g["status"] = "running"
            g["error"] = ""
            g["paused_at"] = 0.0
            adesso = time.time()
            g["updated_at"] = adesso
            g["lease_id"] = uuid.uuid4().hex
            g["lease_owner"] = f"{os.getpid()}:{io}"
            g["lease_expires"] = adesso + LEASE_DURATA
            g["heartbeat_at"] = adesso
            _ATTIVI.add(goal_id)
            _TITOLARI[goal_id] = io
            _save(goals)
            goal = dict(g)
    if goal.get("cancelled"):
        timeline = [
            dict(e) for e in (goal.get("tool_timeline") or [])
            if isinstance(e, dict)
        ][-_MAX_TOOL_TIMELINE:]
        _chiudi_timeline(timeline)
        _rilascia_goal(goal_id)
        update(goal_id, status="cancelled", last_output="",
               tool_timeline=timeline[-_MAX_TOOL_TIMELINE:])
        return
    env = env or _env()
    # La root viaggia con il goal, non con il processo: il thread dei goal
    # non e' quello della richiesta HTTP, e senza questa riga i tool
    # scriverebbero nella cartella sbagliata (spesso quella di Orchestra).
    try:
        from . import progetti as _pr
        _pr._set_root_sessione(root, goal.get("project") or "")
    except Exception:  # noqa: BLE001 - la guardia ha comunque root/assenza
        pass
    last_output: list[str] = []
    state: Any = None
    iterations = {"n": 0}
    strumenti = {"n": 0}
    cancelled = {"f": False}
    timeline: list[dict[str, Any]] = [
        dict(e) for e in (goal.get("tool_timeline") or [])
        if isinstance(e, dict)
    ][-_MAX_TOOL_TIMELINE:]
    # `delega_multi` emette gli eventi dei figli da piu' thread: la
    # timeline e' una sola e va protetta, altrimenti due append
    # simultanee possono perdere una voce o leggerla a meta'.
    timeline_lock = threading.Lock()
    # Chiusura esplicita: gli eventi dei figli possono continuare dopo
    # un timeout di `delega_multi`, ma non devono piu' entrare quando il
    # goal ha chiuso la timeline.
    timeline_chiusa = threading.Event()

    def _cancelled() -> bool:
        g = get(goal_id)
        return bool(g and (g.get("cancelled")
                           or g.get("status") == "cancelled"))

    def _paused() -> bool:
        g = get(goal_id)
        return bool(g and g.get("status") == "paused")

    def _should_continue(_state: Any) -> bool:
        """Il loop si ferma appena il goal non e' piu' running."""
        g = get(goal_id)
        return bool(g and not g.get("cancelled")
                    and g.get("status") == "running"
                    and not _paused())

    def _pubblica(**campi: Any) -> None:
        """Scrive sul record quello che si deve vedere mentre il goal gira.

        Un aggiornamento per iterazione e per tool: la scheda legge
        `turns`, `last_tool`, `tool_calls` e `tool_timeline`, e senza
        queste righe mostrava sempre un turno solo anche dopo decine di
        passi. La timeline e' limitata: `goals.json` viene riscritto a
        ogni evento, e un goal lungo puo' fare centinaia di chiamate. Un
        errore di scrittura non ferma il goal: il lavoro vale piu' della
        scheda.
        """
        try:
            update(goal_id,
                   last_output="\n\n".join(last_output[-3:]),
                   **campi)
        except Exception:
            pass

    def _registra_tool(kind: str, data: dict[str, Any]) -> None:
        """Aggiunge o chiude un tool sotto lo stesso lock della chiusura.

        Tenere insieme modifica e pubblicazione evita che la chiusura
        finale pubblichi la timeline chiusa e un evento in ritardo la
        sovrascriva con uno snapshot ancora aperto.
        """
        nome = str(data.get("name") or "").strip()
        if kind == "tool_start" and not nome:
            return
        etichetta = _etichetta_tool(data)
        with timeline_lock:
            if timeline_chiusa.is_set():
                return
            if kind == "tool_start":
                _tool_inizio(timeline, data)
                campi = {"last_tool": etichetta,
                         "last_tool_ok": None}
            else:
                strumenti["n"] += 1
                _tool_fine(timeline, data)
                campi = {
                    "tool_calls": strumenti["n"],
                    "last_tool": etichetta,
                    "last_tool_ok": bool(data.get("ok")),
                }
            snapshot = [dict(e) for e in timeline[-_MAX_TOOL_TIMELINE:]]
            _pubblica(tool_timeline=snapshot, **campi)
            try:
                batti(goal_id)
            except Exception:
                pass

    def on_event(kind: str, data: dict[str, Any] | None) -> None:
        data = data or {}
        figlio = bool(data.get("figlio"))
        # Il figlio serve alla timeline per i suoi tool. I suoi turni,
        # invece, non sono i turni del goal: contarle qui gonfierebbe la
        # scheda e confonderebbe il padre.
        if figlio and kind not in ("tool_start", "tool_end"):
            return
        if kind in ("contenuto", "testo", "ragionamento"):
            # L'agente emette con la chiave "testo" (agent.py); "text" e
            # "contenuto" restano per compatibilita' con emettitori piu'
            # vecchi. Cercare solo una chiave lasciava last_output vuoto
            # e il goal risultava "done" senza risultato.
            t = (data.get("testo") or data.get("text")
                 or data.get("contenuto") or "")
            if isinstance(t, str) and t.strip():
                last_output.append(t.strip())
                if len(last_output) > 12:
                    last_output.pop(0)
        elif kind == "thinking":
            # L'iterazione vera del loop. `turn_start` arriva una volta
            # sola per turno: contare quello dava sempre "1 turno".
            try:
                n = int(data.get("iteration") or 0)
            except (TypeError, ValueError):
                n = 0
            if n > 0:
                iterations["n"] = max(iterations["n"], n)
                if iterations["n"] <= int(goal.get("max_iterations") or 60):
                    _pubblica(turns=iterations["n"])
                try:
                    batti(goal_id)
                except Exception:
                    pass
        elif kind in ("user_message", "turn_start"):
            # Ripiego per chi non emette `thinking`: il turno esiste lo
            # stesso, e senza almeno questo la scheda resterebbe a zero.
            if iterations["n"] < 1:
                iterations["n"] = 1
                _pubblica(turns=1)
        elif kind in ("tool_start", "tool_end"):
            _registra_tool(kind, data)

    def _testo() -> str:
        testo = "\n\n".join(last_output[-5:])
        if testo.strip():
            return testo
        # Con un provider senza streaming non arriva nessun evento
        # `contenuto`: il testo finale esiste solo nel messaggio assistant
        # dello stato. Senza questo ripiego il goal risultava `done` con
        # `last_output` vuoto.
        if state is not None:
            for m in reversed(getattr(state, "messages", []) or []):
                if getattr(m, "role", "") == "assistant":
                    contenuto = (getattr(m, "content", "") or "").strip()
                    if contenuto:
                        return contenuto
        return ""

    try:
        from .agent import Agent, LoopConfig, parametri_da_env
        from .tools import default_registry, applica_profilo, profilo_per_testo
        from .providers import build_provider, ProviderError

        provider_name = (env.get("ORCHESTRA_PROVIDER") or "openrouter").strip()
        model = env.get("ORCHESTRA_MODEL", "")
        if not model:
            raise RuntimeError(
                "imposta ORCHESTRA_MODEL (e la chiave provider) prima di "
                "lanciare un obiettivo")
        provider = build_provider(provider_name, model=model, env=env)
        reg = default_registry()
        delega_attiva = _attacca_delega(
            reg, env, int(goal.get("max_iterations") or 60),
            recovery=goal.get("recovery") or {}, on_event=on_event)
        profile = goal.get("profile")
        if profile == "auto":
            profile = profilo_per_testo(goal["objective"])
        if profile and profile != "pieno":
            try:
                applica_profilo(reg, profile)
            except Exception:
                pass
        # `delega` e `delega_multi` sono registrati a runtime e non
        # compaiono in nessun profilo: il profilo li spegnerebbe, e un
        # goal con un profilo scelto perderebbe la delega senza che
        # niente lo dica.
        if delega_attiva:
            from .delega import riattiva_delega
            riattiva_delega(reg)
        prompt = (
            "Hai un obiettivo da raggiungere. Lavora in autonomia: analizza, "
            "modifica i file, verifica con comandi oggettivi, e termina solo "
            "quando l'obiettivo è raggiunto oppure quando non puoi più "
            "avanzare.\n\n"
            "Obiettivo:\n" + goal["objective"]
        )
        if extra_prompt and extra_prompt.strip():
            prompt += "\n\nContesto extra:\n" + extra_prompt.strip()
        # `**parametri_da_env` porta temperatura e tetto di output dalla
        # configurazione: senza, un goal restava a 4096 e
        # ORCHESTRA_MAX_TOKENS non valeva qui.
        agent = Agent(provider, reg, prompt, LoopConfig(
            max_iterations=int(goal["max_iterations"]),
            context_limit=int(env.get("ORCHESTRA_CONTEXT_LIMIT", "120000")),
            keep_recent=8,
            reasoning_level=env.get("ORCHESTRA_REASONING", None),
            tool_profile=profile,
            **parametri_da_env(env),
        ), on_event=on_event)
        # Stessa catena manuale di CLI e web: primario + i ripieghi scelti
        # (ORCHESTRA_FALLBACK / ORCHESTRA_FALLBACK_MODELS). Senza, un goal
        # continuava a usare la tabella `DEFAULT_CHAINS`, che nomina
        # servizi che chi usa Orchestra puo' non avere e non conosce
        # `nous`: l'errore del modello arrivava dritto, o finiva in
        # "Nessun provider disponibile" dopo tentativi a porte chiuse.
        from .fallback import catena_per_agente
        agent.fallback_chain = catena_per_agente(agent, env)
        try:
            agent.progetto = goal.get("project") or ""
        except Exception:  # noqa: BLE001
            pass
        # Heartbeat in background: un tool lungo non deve far scadere il
        # lease solo perche' il thread principale e' bloccato.
        _heartbeat_stop = threading.Event()

        def _heartbeat_loop() -> None:
            intervallo = max(1.0, LEASE_DURATA / 3.0)
            while not _heartbeat_stop.wait(intervallo):
                try:
                    g = get(goal_id)
                    if not g or g.get("status") != "running":
                        break
                    batti(goal_id)
                except Exception:  # noqa: BLE001
                    pass

        _heartbeat_thread = threading.Thread(
            target=_heartbeat_loop, name=f"goal-hb-{goal_id}",
            daemon=True)
        _heartbeat_thread.start()
        state = agent.run(goal["objective"],
                          should_continue=_should_continue)
        if _paused() or state.stopped_because == "canceled_da_should_continue" and _paused():
            _rilascia_goal(goal_id)
            update(goal_id, status="paused", cancelled=False,
                   last_output=_testo(),
                   lease_id="", lease_expires=0.0, heartbeat_at=time.time())
            return
        if _cancelled() or state.stopped_because == "canceled_da_should_continue":
            update(goal_id, status="cancelled", cancelled=True,
                   last_output=_testo(),
                   lease_id="", lease_expires=0.0, heartbeat_at=0.0)
            return
        from .accettazione import valuta_goal as _valuta

        esito = _valuta(
            state,
            consenti_parziale=bool(goal.get("consenti_parziale")),
            criteri=goal.get("criteri") or [],
            radice=root,
        )
        if _paused():
            _rilascia_goal(goal_id)
            update(goal_id, status="paused", cancelled=False,
                   last_output=_testo(),
                   lease_id="", lease_expires=0.0, heartbeat_at=time.time())
            return
        if not esito.ok:
            update(goal_id, last_output=_testo(),
                   tokens=getattr(state, "total_tokens", 0) or 0)
            _aggiorna_dopo_fallimento(goal_id, f"accettazione fallita: {esito.motivo}")
            return
        if _paused():
            _rilascia_goal(goal_id)
            update(goal_id, status="paused", cancelled=False,
                   last_output=_testo(),
                   lease_id="", lease_expires=0.0, heartbeat_at=time.time())
            return
        if _cancelled():
            update(goal_id, status="cancelled", cancelled=True,
                   last_output=_testo(),
                   lease_id="", lease_expires=0.0, heartbeat_at=0.0)
            return
        attuale = get(goal_id) or {}
        if attuale.get("status") != "running":
            return
        testo = _testo()
        if esito.dettagli.get("stop_anomalo"):
            testo = f"[parziale accettato: {esito.motivo}]\n\n{testo}".strip()
        update(goal_id, status="done", last_output=testo,
               tokens=getattr(state, "total_tokens", 0) or 0)
    except Exception as e:
        if _paused():
            _rilascia_goal(goal_id)
            update(goal_id, status="paused", cancelled=False,
                   last_output=_testo(),
                   lease_id="", lease_expires=0.0, heartbeat_at=time.time())
            return
        if _cancelled():
            update(goal_id, status="cancelled", cancelled=True,
                   last_output=_testo(),
                   lease_id="", lease_expires=0.0, heartbeat_at=0.0)
            return
        update(goal_id, last_output=_testo())
        _aggiorna_dopo_fallimento(goal_id, f"{type(e).__name__}: {e}")
    finally:
        # Anche un'eccezione o un cancel possono lasciare un tool senza
        # `tool_end`: la voce non deve restare "in corso" a goal fermo.
        try:
            with timeline_lock:
                timeline_chiusa.set()
                chiuse = _chiudi_timeline(timeline)
                snapshot = ([dict(e) for e in timeline[-_MAX_TOOL_TIMELINE:]]
                            if chiuse else [])
                if chiuse:
                    update(goal_id, tool_timeline=snapshot)
        except Exception:
            pass
        try:
            _heartbeat_stop.set()
        except Exception:  # noqa: BLE001
            pass
        _rilascia_goal(goal_id)


def _attacca_delega(reg: Any,
                     env: dict[str, str],
                     max_iterations: int,
                     recovery: dict[str, Any] | None = None,
                     on_event: Callable[[str, dict[str, Any]], None] | None = None) -> bool:
    """Collega il tool `delega` a un registro, se possibile.

    Migliore sforzo: se una delle tre difese salta, resta un agente
    senza delega invece di bloccare il goal. Il multi-agente è da
    considerare un'opzionalità, non una dipendenza.
    """
    try:
        from .delega import Delegatore
        from .types import Tool
        from .prompt_figlio import PROMPT_FIGLIO
        from .agent import Agent, LoopConfig, parametri_da_env
        from .providers import build_provider
    except Exception:
        return False

    nome_provider = env.get("ORCHESTRA_PROVIDER", "openrouter")
    env_chiavi = env

    # Il catalogo serve al figlio per scegliere il modello. Se non ce la
    # fa, il figlio eredita il modello del goal: il default del provider
    # non basta, perche' Nous non ne ha uno e il figlio partirebbe con
    # `model=""`.
    _cat = None
    try:
        from .catalog import Catalog
        from .tools import default_registry
        _cat = Catalog.fetch(nome_provider)
    except Exception:
        _cat = None

    passi_padre = max(1, int(max_iterations or 1))
    passi_figlio = max(1, min(passi_padre, 50))
    modello_forzato: dict[str, Any] = {"id": None}
    # Nomi brevi e stabili per i figli dello stesso goal: f1, f2, ...
    # `fabbrica` e' chiamata da piu' thread in `delega_multi`; `next`
    # su un contatore itertools e' atomico nell'implementazione CPython.
    figli_ns = count(1)

    def fabbrica(obiettivo: str):
        modello = modello_forzato.get("id") or ""
        if not modello and _cat is not None:
            try:
                from .routing import instrada as _instrada
                scelta = _instrada(_cat, obiettivo)
                modello = scelta.modello or ""
            except Exception:
                modello = ""
        if not modello:
            modello = str(env.get("ORCHESTRA_MODEL", "") or "")
        if not modello:
            raise RuntimeError(
                "delega: nessun modello per il figlio. Il routing non ha "
                "scelto e il goal non dichiara ORCHESTRA_MODEL.")
        namespace = f"f{next(figli_ns)}"

        def evento_figlio(kind: str, data: dict[str, Any] | None) -> None:
            """Porta al goal i tool del figlio, senza confonderli coi suoi.

            Il namespace e' per figlio: due figli paralleli possono usare
            lo stesso id di tool, e senza di lui i loro `tool_end`
            chiuderebbero la voce l'uno dell'altro. Anche il confronto
            per id in `_tool_fine` controlla `figlio`, come seconda
            difesa contro una collisione col padre.
            """
            if on_event is None or kind not in ("tool_start", "tool_end"):
                return
            dati = dict(data or {})
            dati["figlio"] = True
            dati["figlio_ns"] = namespace
            ident = str(dati.get("id") or "")
            if ident:
                dati["id"] = f"figlio:{namespace}:{ident}"
            on_event(kind, dati)

        figlio = Agent(
            build_provider(nome_provider, model=modello, env=env_chiavi),
            default_registry(),
            PROMPT_FIGLIO,
            LoopConfig(max_iterations=passi_figlio,
                       context_limit=60_000, keep_recent=6,
                       **parametri_da_env(env)),
            on_event=evento_figlio,
        )
        # Anche il figlio della delega: se il suo modello cade, i
        # ripieghi sono quelli scelti, non la tabella di servizi
        # altrui. Il primario resta il SUO modello, deciso dal
        # routing o dal recupero.
        from .fallback import catena_per_agente
        figlio.fallback_chain = catena_per_agente(figlio, env)
        return figlio

    try:
        deleg = Delegatore(fabbrica)
    except Exception:
        return False

    def _delega(obiettivo: str, contesto: str = "") -> str:
        try:
            from .recupero import PoliticaRecupero, delega_con_recupero

            def _forza(modello: str | None) -> None:
                modello_forzato["id"] = modello

            f = delega_con_recupero(
                deleg, obiettivo, contesto,
                policy=PoliticaRecupero(
                    max_retry=(recovery or {}).get("max_retry", 0),
                    modelli_alternativi=(recovery or {}).get("modelli_alternativi", []),
                    accorcia_contesto=(recovery or {}).get("accorcia_contesto", False),
                    max_contesto_chars=(recovery or {}).get("max_contesto_chars", 2000),
                ),
                imposta_modello=_forza,
            )
            return f.per_il_padre()
        except Exception as e:
            return f"[delega fallita: {e}]"

    reg.register(Tool(
        name="delega",
        description=("Affida un compito preciso e circoscritto a un "
                     "sub-agente che parte con una finestra vuota."),
        schema={"type": "object", "properties": {
            "obiettivo": {"type": "string"},
            "contesto": {"type": "string"}},
            "required": ["obiettivo"]},
        handler=_delega,
    ))

    def _delega_multi(obiettivi: list[str], contesto: str = "",
                      timeout_s: int | None = None) -> str:
        """Più compiti insieme, senza retry automatico.

        Il retry di `delega_con_recupero` forza un modello alternativo
        per il tentativo successivo, e lo fa con un dizionario condiviso
        (`modello_forzato`) che `fabbrica` legge: in parallelo i figli si
        vedrebbero il modello l'uno dell'altro, e il confronto non
        sarebbe più fra modelli ma fra due corse. Quindi qui il recovery
        non si applica: chi vuole riprovare un figlio lo delega di
        nuovo con `delega`.
        """
        try:
            if not isinstance(obiettivi, list) or not obiettivi:
                return "[delega_multi: serve una lista di obiettivi]"
            timeout = None
            if timeout_s:
                try:
                    timeout = max(30.0, min(900.0, float(timeout_s)))
                except (TypeError, ValueError):
                    timeout = None
            figli = deleg.delega_multi([str(o) for o in obiettivi],
                                       contesto, timeout=timeout)
            from .delega import resoconto_multi
            return (resoconto_multi([str(o) for o in obiettivi], figli)
                    + "\n\n" + deleg.resoconto())
        except Exception as e:  # noqa: BLE001
            return f"[delega multipla fallita: {e}]"

    reg.register(Tool(
        name="delega_multi",
        description=("Affida PIÙ compiti indipendenti insieme a "
                     "sub-agenti e aspetta che finiscano: un resoconto "
                     "per figlio, risultati separati. Il retry con "
                     "modelli alternativi non si applica qui."),
        schema={"type": "object", "properties": {
            "obiettivi": {"type": "array", "items": {"type": "string"}},
            "contesto": {"type": "string"},
            "timeout_s": {"type": "integer"}},
            "required": ["obiettivi"]},
        handler=_delega_multi,
    ))
    return True
def start_goal(objective: str, env: dict[str, str] | None = None,
               profile: str | None = None,
               max_iterations: int = 60, parent_id: str | None = None,
               depends_on: Any = None, priority: int = 0,
               not_before: float | None = None, kind: str = "goal",
               max_attempts: int = 1, consenti_parziale: bool = False,
               criteri: list[dict[str, Any]] | None = None,
               recovery: dict[str, Any] | None = None,
               project: str | None = None,
               root: str | None = None) -> str:
    goal_id = create(objective, profile=profile,
                    max_iterations=max_iterations, parent_id=parent_id,
                    depends_on=depends_on, priority=priority,
                    not_before=not_before, kind=kind,
                    max_attempts=max_attempts,
                    consenti_parziale=consenti_parziale,
                    criteri=criteri, recovery=recovery,
                    project=project, root=root)
    if kind != "goal":
        # Un piano e' un contenitore: si crea e lo scheduler lo chiude
        # quando i figli finiscono. Non parte nessun thread.
        return goal_id
    goal = get(goal_id) or {}
    motivo = motivo_non_pronto(goal)
    if motivo:
        raise RuntimeError(f"goal non pronto: {motivo}")
    env = env or _env()
    threading.Thread(target=run_goal,
                    args=(goal_id, env),
                    daemon=True).start()
    return goal_id
