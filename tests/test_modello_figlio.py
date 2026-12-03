"""Il modello dei figli della delega.

Vince una regola sola: **se non hai scelto niente, il figlio usa il
modello del padre**. Prima lo sceglieva l'instradamento, e un modello
diverso — magari non servibile dal provider del padre, che e' quello che
costruisce il client — fermava la delega a zero passi. La scelta
esplicita, in Opzioni, e' l'unico modo per usare un altro modello.

Qui si prova la funzione che decide, la scrittura su `.env` (che passa
dalla whitelist: una chiave non dichiarata viene rifiutata in silenzio, e
la select sembrerebbe salvare), e che le due fabbriche dei figli
(webapp e goal) non instradino piu'.
"""

import inspect
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra import keys, webapp  # noqa: E402
from orchestra.delega import modello_figlio  # noqa: E402

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


print("[1] Senza scelta il figlio eredita il padre")
check("env vuoto -> modello del padre",
      modello_figlio({}, "padre/modello") == "padre/modello",
      modello_figlio({}, "padre/modello"))
check("chiave vuota -> modello del padre",
      modello_figlio({"ORCHESTRA_MODEL_FIGLIO": ""}, "padre/modello")
      == "padre/modello")
check("solo spazi -> modello del padre",
      modello_figlio({"ORCHESTRA_MODEL_FIGLIO": "   "}, "padre/modello")
      == "padre/modello")
check("env None -> modello del padre",
      modello_figlio(None, "padre/modello") == "padre/modello")
check("scelta esplicita vince",
      modello_figlio({"ORCHESTRA_MODEL_FIGLIO": "figlio/modello"},
                     "padre/modello") == "figlio/modello")
check("nessun modello da nessuna parte -> stringa vuota",
      modello_figlio({}, "") == "")

print("\n[2] La scelta si salva, e la chiave e' nella whitelist")
check("la chiave e' scrivibile",
      "ORCHESTRA_MODEL_FIGLIO" in keys.SOLO_SCRIVIBILI
      and "ORCHESTRA_MODEL_FIGLIO" in keys.WRITABLE)
check("non compare come credenziale nel pannello chiavi",
      "ORCHESTRA_MODEL_FIGLIO" not in
      [c.get("chiave") for c in keys.stato(
          os.path.join(tempfile.gettempdir(), "nessun-env-qui"),
          {"ORCHESTRA_MODEL_FIGLIO": "figlio/modello"})])

vecchio_env_path = webapp.ENV_PATH
tmp = tempfile.mkdtemp(prefix="orch_figlio_")
finto_env = os.path.join(tmp, ".env")
try:
    with open(finto_env, "w", encoding="utf-8") as fh:
        fh.write("ORCHESTRA_MODEL=padre/modello\n")
    webapp.ENV_PATH = finto_env
    app = object.__new__(webapp.OrchestraApp)
    # `catalog` e' una property che ricarica da sola: le si da' una copia
    # appena letta, cosi' il test non fa rete e non aspetta la TTL.
    app._catalog = None
    app._catalog_tried = True
    app._catalog_at = time.time()
    app._catalog_error = ""
    app.env = {"ORCHESTRA_MODEL": "padre/modello"}
    app.session = None

    avviso = app.imposta_modello_figlio("figlio/modello")
    check("nessun avviso quando il file si scrive", avviso == "", str(avviso))
    check("l'ambiente in memoria e' aggiornato subito",
          app.env.get("ORCHESTRA_MODEL_FIGLIO") == "figlio/modello",
          str(app.env.get("ORCHESTRA_MODEL_FIGLIO")))
    with open(finto_env, encoding="utf-8") as fh:
        testo = fh.read()
    check("la scelta e' scritta su disco",
          "ORCHESTRA_MODEL_FIGLIO=figlio/modello" in testo, testo)

    app.imposta_modello_figlio("")
    with open(finto_env, encoding="utf-8") as fh:
        testo = fh.read()
    check("svuotarla la toglie dal file (torna \"come il padre\")",
          "ORCHESTRA_MODEL_FIGLIO" not in testo, testo)
    check("e il modello del padre resta",
          "ORCHESTRA_MODEL=padre/modello" in testo, testo)

    class _Catalogo:
        models = {"padre/modello", "figlio/modello"}

    app._catalog = _Catalogo()
    app._catalog_at = time.time()
    try:
        app.imposta_modello_figlio("inesistente/modello")
        rifiutato = False
    except ValueError:
        rifiutato = True
    check("un modello fuori catalogo viene rifiutato", rifiutato)
    check("e il rifiuto non ha toccato la scelta",
          "ORCHESTRA_MODEL_FIGLIO" not in
          (open(finto_env, encoding="utf-8").read()))
finally:
    webapp.ENV_PATH = vecchio_env_path
    for nome in os.listdir(tmp):
        os.remove(os.path.join(tmp, nome))
    os.rmdir(tmp)

print("\n[3] La fabbrica della webapp non instrada piu'")
# La stessa regola nel goal si prova a runtime in test_goal_controllo (una
# sentinella sul catalogo e sull'instradamento). Qui resta la fabbrica del
# webapp, che di app ne ha bisogno una vera per girare.
sorgente_web = inspect.getsource(webapp.OrchestraApp._collega_delega)
check("webapp: la fabbrica usa modello_figlio",
      "modello_figlio" in sorgente_web)
check("webapp: niente instradamento per il figlio",
      "instrada(" not in sorgente_web)

print("\n[4] Le rotte")
presenti = {f"{r.metodo} {r.percorso}" for r in webapp.ROTTE.tutte()}
check("esiste POST /api/modello-figlio",
      "POST /api/modello-figlio" in presenti)

print("\n" + "=" * 60)
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
    sys.exit(1)
