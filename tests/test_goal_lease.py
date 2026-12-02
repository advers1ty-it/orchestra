"""Lease dei goal: scadenza, protezione e riconciliazione.

Test offline: nessun provider. Verifica che un lease ancora valido non
venga reclamato e che un lease scaduto faccia tornare il goal pending.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


TMP = tempfile.mkdtemp(prefix="goal-lease-")
os.environ["ORCHESTRA_HOME"] = TMP
root = os.path.join(TMP, "progetto")
os.makedirs(root)

from orchestra import goal as G  # noqa: E402
from orchestra import progetti as PR  # noqa: E402

PR.registra("Lease", root)

# 1. lease scaduto -> riconciliato
gid = G.create("lease scaduto", root=root)
with G._lock():
    goals = G._load()
    for g in goals:
        if g.get("id") == gid:
            g["status"] = "running"
            g["lease_expires"] = time.time() - 10.0
            g["attempts"] = 2
    G._save(goals)
    G._ATTIVI.discard(gid)
n = G.riconcilia_running()
g = G.get(gid)
check("lease scaduto viene reclamato", n == 1, f"n={n}")
check("lease scaduto torna pending", bool(g) and g.get("status") == "pending",
      str(g.get("status") if g else None))
check("lease scaduto azzera il lease", bool(g) and not g.get("lease_expires"),
      str(g.get("lease_expires") if g else None))
check("lease scaduto non consuma tentativo",
      bool(g) and int(g.get("attempts") or 0) == 1,
      str(g.get("attempts") if g else None))

# 2. lease valido -> non toccato
gid2 = G.create("lease valido", root=root)
with G._lock():
    goals = G._load()
    for g in goals:
        if g.get("id") == gid2:
            g["status"] = "running"
            g["lease_expires"] = time.time() + 60.0
            g["attempts"] = 3
    G._save(goals)
    G._ATTIVI.discard(gid2)
n2 = G.riconcilia_running()
g2 = G.get(gid2)
check("lease valido non viene reclamato", n2 == 0, f"n={n2}")
check("lease valido resta running",
      bool(g2) and g2.get("status") == "running",
      str(g2.get("status") if g2 else None))

# 3. _prenota acquisisce un lease
gid3 = G.create("prenotazione", root=root)
prenotato = G._prenota(gid3)
g3 = G.get(gid3)
check("_prenota riesce", prenotato is not None)
check("_prenota mette running", bool(g3) and g3.get("status") == "running")
check("_prenota imposta lease futuro",
      bool(g3) and float(g3.get("lease_expires") or 0) > time.time())
G._rilascia_goal(gid3)

# 4. batti rinnova lease e heartbeat
gid4 = G.create("heartbeat manuale", root=root)
with G._lock():
    goals = G._load()
    for g in goals:
        if g.get("id") == gid4:
            g["status"] = "running"
            g["lease_expires"] = time.time() + 1.0
            g["heartbeat_at"] = time.time() - 5.0
    G._save(goals)
    G._ATTIVI.add(gid4)
ok = G.batti(gid4)
g4 = G.get(gid4)
check("batti su running va a buon fine", ok is True)
check("batti rinnova il lease",
      bool(g4) and float(g4.get("lease_expires") or 0) > time.time() + 20.0)
check("batti aggiorna heartbeat",
      bool(g4) and float(g4.get("heartbeat_at") or 0) > time.time() - 2.0)
G._rilascia_goal(gid4)

# pulizia
try:
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
except Exception:
    pass

print()
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", ", ".join(FAIL))
    sys.exit(1)