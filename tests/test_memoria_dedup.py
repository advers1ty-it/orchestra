"""Dedup semantica in `Memoria.aggiungi`.

Oltre all'uguaglianza esatta, un fatto che dice lo stesso concetto di
uno già in memoria non si aggiunge una seconda volta. La soglia è 0.92
di coseno sull'embedder configurato (locale di default).

Niente rete: si usa l'embedder locale.
"""

from __future__ import annotations

import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

os.environ["ORCHESTRA_HOME"] = tempfile.mkdtemp(prefix="orch-test-dedup-")

from orchestra.memoria import SOGLIA_DEDUP_SEMANTICO, memoria  # noqa: E402

PASS, FAIL = [], []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


# ---------------------------------------------------------------------------
print("\n[1] Costante soglia")

check("soglia è 0.92", SOGLIA_DEDUP_SEMANTICO == 0.92,
      str(SOGLIA_DEDUP_SEMANTICO))

# ---------------------------------------------------------------------------
print("\n[2] Duplicato esatto resta False")

m = memoria()
m.aggiungi("Il deploy passa da GitHub Actions", origine="t", progetto="")
secondo = m.aggiungi("Il deploy passa da GitHub Actions", origine="t", progetto="")
check("duplicato esatto non si aggiunge", secondo is False, str(secondo))

# ---------------------------------------------------------------------------
print("\n[3] Duplicato semantico (coseno > 0.92) non si aggiunge")

m2 = memoria()
# cartella dati diversa non serve: si usa lo stesso singleton? Forza nuovo
# file pulito creando una nuova istanza su percorso temporaneo.
import orchestra.memoria as _mm
percorso = os.path.join(os.environ["ORCHESTRA_HOME"], "mem2.md")
m2 = _mm.Memoria(percorso=percorso)
m2.aggiungi("Il deploy passa da GitHub Actions", origine="t", progetto="")
nuovo2 = m2.aggiungi("Il rilascio passa da GitHub Actions", origine="t", progetto="")
check("parafrafo semantico non si aggiunge", nuovo2 is False, str(nuovo2))
check("resta un solo fatto",
      len(m2.fatti()) == 1, str(m2.fatti()))

# ---------------------------------------------------------------------------
print("\n[4] Fatto diverso si aggiunge")

m3 = _mm.Memoria(percorso=os.path.join(os.environ["ORCHESTRA_HOME"], "mem3.md"))
m3.aggiungi("Il deploy passa da GitHub Actions", origine="t", progetto="")
nuovo3 = m3.aggiungi("Il colore preferito e' il blu", origine="t", progetto="")
check("fatto diverso si aggiunge", nuovo3 is True, str(nuovo3))
check("due fatti in memoria", len(m3.fatti()) == 2, str(m3.fatti()))

# ---------------------------------------------------------------------------
print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
PY