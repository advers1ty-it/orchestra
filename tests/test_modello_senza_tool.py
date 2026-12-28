"""Un modello che non regge i tool: riconoscerlo, segnarlo, mostrarlo.

Colibri risponde HTTP 400 a un motore che non ha il blocco dei tool
(Inkling, OLMoE) senza usare la frase "tool calling": il riconoscimento
deve vederlo, altrimenti il recupero non parte e l'errore arriva
grezzo. E il "no" resta scritto nel catalogo, cosi' il menu lo mostra
invece di riproporre lo stesso modello a ogni turno.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra.session import Session  # noqa: E402
from orchestra.catalog import Catalog, ModelInfo, ModelProfile  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def rifiutato(testo):
    """Il metodo non usa self: si chiama sulla classe."""
    return Session._modello_rifiutato(None, RuntimeError(testo))


print("[1] Il 400 di colibri viene riconosciuto")
for testo in (
    "colibri: HTTP 400, tools are not supported by this engine",
    "colibri: HTTP 400, {\"error\": \"tool_choice is not supported\"}",
    "HTTP 400: tool use is not supported for this model",
    "HTTP 400, this engine does not support tools",
    "HTTP 400, unsupported parameter: tools",
):
    check(f"riconosciuto: {testo[:52]}", rifiutato(testo), testo)

print("\n[2] Un 400 qualsiasi non viene mascherato")
for testo in (
    "HTTP 400, context length exceeded",
    "HTTP 400, bad request",
    "HTTP 400, invalid_request: messages[0] is missing",
    "HTTP 500, internal error",
):
    check(f"non riconosciuto: {testo[:52]}", not rifiutato(testo), testo)

print("\n[3] Uno schema di tool sbagliato non e' un modello incapace")
# E' un nostro errore: rimandare a un altro modello nasconderebbe il guasto.
check("invalid_request su tools non e' 'modello rifiutato'",
      not rifiutato("HTTP 400, invalid_request: tools[0].function.name is required"))

print("\n[4] Il 'no' resta scritto nel catalogo e si rilegge")
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "catalog_colibri.json")
    cat = Catalog("colibri")
    cat._path = path
    cat.models["qwen3.6"] = ModelProfile(info=ModelInfo(id="qwen3.6", supports_tools=None))
    check("il modello parte come 'non lo so'",
          cat.models["qwen3.6"].info.supports_tools is None)
    check("segnala_senza_tool lo salva", cat.segnala_senza_tool("qwen3.6"))
    check("e in memoria e' un no", cat.models["qwen3.6"].info.supports_tools is False)

    cat2 = Catalog("colibri")
    cat2._path = path
    cat2.models["qwen3.6"] = ModelProfile(info=ModelInfo(id="qwen3.6", supports_tools=None))
    cat2.load_measurements()
    check("dopo un riavvio il no si rilegge",
          cat2.models["qwen3.6"].info.supports_tools is False)
    check("e il modello non e' piu' fra quelli con i tool",
          all(p.info.id != "qwen3.6" for p in cat2.with_tools()))

print("\n[5] Il menu Opzioni lo mostra")
with open(os.path.join(ROOT, "orchestra", "web", "panels-opzioni.js"),
          encoding="utf-8") as fh:
    js = fh.read()
check("il pannello scrive [niente tool] sulla riga",
      "[niente tool]" in js and "m.tool_calling === false" in js)

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
