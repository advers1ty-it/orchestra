"""Il timeout dei motori locali e' piu' lungo di quello dei servizi cloud.

Il difetto che questo test difende: con Colibri il prefill di un prompt
di ~6.000 token dura piu' di 120 secondi. Colibri manda l'HTTP 200 solo
quando il motore ACCETTA il prompt: prima di allora non arriva un byte,
il socket di Orchestra va in timeout, il client chiude, il motore annulla
("the client left while the engine was reading the prompt") e la chat
resta in lettura perenne fino al fallimento. Traccia misurata: tre
"timed out" da 120s, poi fallback esaurito dopo 493s.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault(
    "ORCHESTRA_ROOT", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# La variabile d'ambiente dell'utente non deve decidere l'esito del test.
os.environ.pop("ORCHESTRA_TIMEOUT_LOCALE", None)

from orchestra.fallback import catena_manuale  # noqa: E402
from orchestra.providers import (  # noqa: E402
    TIMEOUT_LOCALE, build_provider, timeout_per_provider,
)

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


print("\n[1] I motori locali hanno il timeout lungo")
for nome in ("colibri", "ollama", "lmstudio"):
    check(f"{nome}: timeout locale",
          timeout_per_provider(nome, {}) == TIMEOUT_LOCALE,
          str(timeout_per_provider(nome, {})))
check("TIMEOUT_LOCALE copre il prefill lento", TIMEOUT_LOCALE >= 600,
      str(TIMEOUT_LOCALE))

print("\n[2] I servizi cloud restano a 120s")
check("openrouter: 120", timeout_per_provider("openrouter", {}) == 120,
      str(timeout_per_provider("openrouter", {})))
check("anthropic: 120", timeout_per_provider("anthropic", {}) == 120,
      str(timeout_per_provider("anthropic", {})))

print("\n[3] ORCHESTRA_TIMEOUT_LOCALE sovrascrive solo i locali")
check("colibri: vince l'override",
      timeout_per_provider("colibri",
                           {"ORCHESTRA_TIMEOUT_LOCALE": "1500"}) == 1500,
      str(timeout_per_provider("colibri", {"ORCHESTRA_TIMEOUT_LOCALE": "1500"})))
check("openrouter: l'override non lo tocca",
      timeout_per_provider("openrouter",
                           {"ORCHESTRA_TIMEOUT_LOCALE": "1500"}) == 120,
      str(timeout_per_provider("openrouter",
                               {"ORCHESTRA_TIMEOUT_LOCALE": "1500"})))
check("valore non numerico: si torna al default",
      timeout_per_provider("colibri",
                           {"ORCHESTRA_TIMEOUT_LOCALE": "boh"}) == TIMEOUT_LOCALE,
      str(timeout_per_provider("colibri", {"ORCHESTRA_TIMEOUT_LOCALE": "boh"})))

print("\n[4] Il provider costruito porta il timeout")
prov = build_provider("colibri", model="", env={})
check("colibri costruito: timeout lungo", prov.timeout == TIMEOUT_LOCALE,
      str(prov.timeout))
prov2 = build_provider("openrouter", model="x",
                       env={"OPENROUTER_API_KEY": "chiave-di-prova"})
check("openrouter costruito: 120", prov2.timeout == 120, str(prov2.timeout))

print("\n[5] La catena di fallback porta lo stesso timeout")
cat = catena_manuale("colibri", "inkling-2-mini-colibri", [], attivo=False)
check("primario locale: timeout lungo", cat[0].timeout == TIMEOUT_LOCALE,
      str(cat[0].timeout))
cat = catena_manuale("openrouter", "x", [("ollama", "llama3.2")], attivo=True)
check("primario cloud 120, ripiego locale lungo",
      [e.timeout for e in cat] == [120, TIMEOUT_LOCALE],
      str([e.timeout for e in cat]))

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
