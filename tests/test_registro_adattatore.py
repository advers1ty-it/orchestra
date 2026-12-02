"""Le due differenze volute fra il registro di `tools` e la sua classe base.

`tools.ToolRegistry` e' `types.ToolRegistry` con i nomi italiani sopra: lo
stato (`_tools`, `_active`), `register`, `active`, `api_payload` vengono
dalla base. Restano due punti in cui NON si comporta come lei, e sono
scelte, non residui:

1. `registra` sostituisce un tool con lo stesso nome, invece di
   rifiutarlo. I server MCP si riconnettono e riregistrano gli stessi
   nomi, e `default_registry` deve restare idempotente.
2. `attiva` non solleva su un nome non (ancora) registrato.
   `applica_profilo` attiva ogni nome di un profilo, e un profilo che
   nomina un tool assente non deve far fallire il turno.

Senza questo test le due differenze sono invisibili. Chi "semplifica"
l'adattatore in un alias — `registra = register`, `attiva = activate` —
le toglie senza accorgersene: il primo caso diventa un ValueError al
primo riconnect MCP, il secondo un KeyError dentro un turno. Qui si
fissa sia il comportamento dell'adattatore sia quello della base, cosi'
si vede che la differenza e' voluta e da che parte sta.

Nell'altro senso, il nome inglese deve restare quello severo della
base: un doppione silenzioso nasconde una doppia registrazione, e i
chiamanti interni che possono ripassare di li' sono stati resi
idempotenti apposta (`Session.attiva_delega`).
"""

import os
import sys

RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RADICE)

from orchestra.tools import Tool, ToolRegistry  # noqa: E402
from orchestra.types import ToolRegistry as RegistroBase  # noqa: E402

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def strumento(nome, descrizione, risposta):
    """Un tool minimo: serve solo il nome per il registro."""
    return Tool(name=nome, description=descrizione,
                schema={"type": "object", "properties": {}},
                handler=lambda: risposta)


print("[1] `registra` sostituisce un doppione, senza sollevare")
registro = ToolRegistry()
primo = strumento("doppio", "prima versione", "1")
secondo = strumento("doppio", "seconda versione", "2")
registro.registra(primo)
check("registra attiva il tool", [t.name for t in registro.active] == ["doppio"],
      str([t.name for t in registro.active]))

errore = ""
try:
    registro.registra(secondo)
except Exception as e:  # noqa: BLE001 - il punto e' proprio che non arriva
    errore = f"{type(e).__name__}: {e}"
check("non solleva", errore == "", errore)
check("il secondo sostituisce il primo", registro.get("doppio") is secondo,
      repr(registro.get("doppio")))
check("non restano due voci", len(registro) == 1, str(len(registro)))
check("il registro serve la versione nuova",
      registro.get("doppio").description == "seconda versione"
      and registro.get("doppio").handler() == "2")
check("e la sostituzione arriva fino all'API",
      registro.api_payload() == [{
          "type": "function",
          "function": {"name": "doppio", "description": "seconda versione",
                       "parameters": {"type": "object", "properties": {}}},
      }],
      str(registro.api_payload())[:160])

# La differenza si vede solo accanto alla base: se `registra` fosse un
# alias di `register`, qui non ci sarebbe nessuna differenza da provare.
base = RegistroBase()
base.register(primo)
sollevato = False
try:
    base.register(secondo)
except ValueError:
    sollevato = True
check("la classe base invece rifiuta il doppione", sollevato,
      "se la base non solleva, il test non sta distinguendo niente")

# Il nome inglese non e' stato ammorbidito insieme a quello italiano:
# `register` resta quello di `types`, e sul doppione solleva.
severo = ToolRegistry()
severo.register(primo)
sollevato = False
try:
    severo.register(secondo)
except ValueError:
    sollevato = True
check("`register` invece rifiuta il doppione", sollevato,
      "se anche lui sostituisse, una doppia registrazione passerebbe muta")

print("\n[2] `attiva` non solleva su un nome non registrato")
attesa = ToolRegistry()
errore = ""
try:
    attesa.attiva("mai-registrato")
except Exception as e:  # noqa: BLE001
    errore = f"{type(e).__name__}: {e}"
check("non solleva", errore == "", errore)
check("ma non compare fra i tool attivi", attesa.active == [],
      str([t.name for t in attesa.active]))
check("e `nomi_attivi` lo riporta",
      "mai-registrato" in attesa.nomi_attivi(), str(attesa.nomi_attivi()))

# Il caso vero di `applica_profilo`: un nome attivato prima che il tool
# esista deve valere appena il tool viene registrato.
tardi = ToolRegistry()
tardi.attiva("tardi")
tardi.register(strumento("tardi", "arriva dopo", "ok"), active=False)
check("un nome attivato in anticipo vale quando il tool arriva",
      [t.name for t in tardi.active] == ["tardi"],
      str([t.name for t in tardi.active]))

base2 = RegistroBase()
base2.register(primo)
sollevato = False
try:
    base2.activate("mai-registrato")
except KeyError:
    sollevato = True
check("la classe base invece solleva KeyError", sollevato,
      "se la base non solleva, il test non sta distinguendo niente")

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
