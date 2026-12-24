"""Modificare e togliere un progetto: i campi si cambiano uno alla volta.

Il difetto che questi controlli prevengono: un progetto registrato con la
cartella sbagliata (o con un alias di troppo) si poteva solo cancellare e
rifare. E "crea un progetto" pretendeva un percorso scelto prima, mentre
il progetto e' una cartella e Orchestra puo' crearla da sola.

Qui si verifica:
- registrare senza percorso crea la cartella in Documenti/Orchestra/<slug>;
- la modifica tocca solo i campi presenti: un campo assente resta com'e';
- alias vuoto cancella gli alias, alias assente no;
- un percorso che non esiste si rifiuta, uno che esiste si accetta;
- eliminare il progetto non cancella la cartella ne' i fatti di memoria.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="orchestra_progetti_mod_")
os.environ["ORCHESTRA_HOME"] = os.path.join(TMP, "dati")
os.makedirs(os.environ["ORCHESTRA_HOME"], exist_ok=True)
os.environ["ORCHESTRA_ROOT"] = TMP

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra import progetti as pr   # noqa: E402
from orchestra import webapp           # noqa: E402

PASS, FAIL = [], []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def sezione(titolo: str) -> None:
    print(f"\n== {titolo} ==")


def app_leggera():
    """Un'app senza __init__: le rotte dei progetti non usano la sessione."""
    return webapp.OrchestraApp.__new__(webapp.OrchestraApp)


# --------------------------------------------------------------------------
# 1. senza percorso, la cartella si crea da sola
# --------------------------------------------------------------------------
sezione("crea la cartella")
base = os.path.join(TMP, "Documenti", "Orchestra")
pr.cartella_default = lambda nome: os.path.join(base, pr._slug(nome))
percorso = pr.registra("Sito Ristorante", "")
atteso = os.path.join(base, "sito-ristorante")
check("il percorso e' Documenti/Orchestra/<slug>",
      os.path.normcase(percorso) == os.path.normcase(atteso), percorso)
check("la cartella esiste davvero", os.path.isdir(atteso))
check("lo slug toglie accenti e spazi", pr._slug("Città  Nuova!") == "citt-nuova",
      pr._slug("Città  Nuova!"))

# --------------------------------------------------------------------------
# 2. la modifica tocca solo i campi presenti
# --------------------------------------------------------------------------
sezione("la modifica")
app = app_leggera()
pr.registra("Alfa", os.path.join(TMP, "cartella-alfa"),
            note="prima nota", alias="a1, a2")
os.makedirs(os.path.join(TMP, "cartella-alfa"), exist_ok=True)
pr.registra("Alfa", os.path.join(TMP, "cartella-alfa"),
            note="prima nota", alias="a1, a2")

r = app._api_progetti_modifica({"nome": "Alfa", "note": "nuova nota"})
check("la nota si cambia", r.get("ok") is True, str(r))
riga = pr.per_nome("Alfa")
check("la nota e' quella nuova", riga["note"] == "nuova nota", str(riga))
check("gli alias restano", pr.alias_di(riga) == ["a1", "a2"],
      str(pr.alias_di(riga)))
check("il percorso resta",
      os.path.normcase(riga["percorso"]) == os.path.normcase(
          os.path.join(TMP, "cartella-alfa")))

r = app._api_progetti_modifica({"nome": "Alfa", "alias": ""})
riga = pr.per_nome("Alfa")
check("alias vuoto cancella gli alias", pr.alias_di(riga) == [],
      str(pr.alias_di(riga)))
check("la nota non e' stata toccata", riga["note"] == "nuova nota")

r = app._api_progetti_modifica({"nome": "Alfa", "note": "ancora"})
riga = pr.per_nome("Alfa")
check("alias assente non riporta gli alias",
      pr.alias_di(riga) == [], str(pr.alias_di(riga)))

# --------------------------------------------------------------------------
# 3. il percorso: solo se esiste
# --------------------------------------------------------------------------
sezione("il percorso")
r = app._api_progetti_modifica({"nome": "Alfa", "percorso": os.path.join(TMP, "non-c-e")})
check("una cartella che non esiste si rifiuta", r.get("ok") is False, str(r))
check("il percorso resta quello di prima",
      pr.per_nome("Alfa")["percorso"].endswith("cartella-alfa"))

nuova = os.path.join(TMP, "cartella-nuova")
os.makedirs(nuova, exist_ok=True)
r = app._api_progetti_modifica({"nome": "Alfa", "percorso": nuova})
check("una cartella che esiste si accetta", r.get("ok") is True, str(r))
check("il percorso e' cambiato",
      os.path.normcase(pr.per_nome("Alfa")["percorso"]) == os.path.normcase(nuova))

r = app._api_progetti_modifica({"nome": "Alfa", "percorso": "   "})
check("un percorso vuoto si rifiuta", r.get("ok") is False, str(r))
r = app._api_progetti_modifica({"nome": "NonEsiste", "note": "x"})
check("un progetto sconosciuto si rifiuta", r.get("ok") is False, str(r))
r = app._api_progetti_modifica({"note": "x"})
check("senza nome si rifiuta", r.get("ok") is False, str(r))

# --------------------------------------------------------------------------
# 4. eliminare non cancella la cartella
# --------------------------------------------------------------------------
sezione("elimina")
r = app._api_progetti_elimina({"nome": "Alfa"})
check("elimina risponde ok", r.get("ok") is True, str(r))
check("il progetto non c'e' piu'", pr.per_nome("Alfa") is None)
check("la cartella resta sul disco", os.path.isdir(nuova))

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
