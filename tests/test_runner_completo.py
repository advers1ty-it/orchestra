"""Nessuna suite resta fuori dal runner senza una ragione scritta.

Il difetto che questo test chiude: trentuno file `test_*.py` esistevano e
non erano in `SUITES`. Erano verdi quando eseguiti a mano — circa 2.400
asserzioni — e in CI non giravano mai. `AGENTS.md` dice che un test nuovo
va aggiunto al runner, ma nessun controllo lo imponeva, e la regola e'
stata dimenticata trenta volte.

Qui la regola diventa meccanica. Ogni `test_*.py` deve stare in uno dei
due posti:

  - registrato in `SUITES` dentro `run_all.py`;
  - elencato in `ESCLUSE`, qui sotto, con il motivo per cui non puo'
    girare in CI (provider vero, browser, asserzione rossa...).

Un motivo vuoto non vale: l'elenco delle esclusioni e' la parte che si
legge quando qualcuno si chiede "perche' questo test non gira?".

Il file e' letto con `ast`, non importato: importare `run_all` vorrebbe
dire eseguire l'intera suite per controllare un elenco.
"""

import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, "run_all.py")

# Le suite che NON girano nel runner, e il motivo. Ogni voce va tenuta
# vera: un test che smette di essere rosso va registrato, non lasciato
# qui per inerzia.
ESCLUSE = {
    "test_allegato_browser.py":
        "guida Chrome con CDP su 9333: senza un browser la prova non esiste",
    "test_allegato_vero.py":
        "provider vero: costa un turno di inferenza, si lancia a mano",
    "test_browser_rete_locale.py":
        "richiede un browser con canale CDP",
    "test_delega_vera.py":
        "provider vero: delega reale, costa un turno",
}

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def registrate():
    """Gli script elencati in SUITES, letti dal sorgente di run_all.py."""
    with open(RUNNER, encoding="utf-8") as f:
        albero = ast.parse(f.read(), filename=RUNNER)
    for nodo in ast.walk(albero):
        if not isinstance(nodo, ast.Assign):
            continue
        if not any(getattr(t, "id", "") == "SUITES" for t in nodo.targets):
            continue
        return {voce[1] for voce in ast.literal_eval(nodo.value)}
    return None


presenti = {n for n in os.listdir(HERE)
            if n.startswith("test_") and n.endswith(".py")}
nel_runner = registrate()

print("[1] L'elenco del runner si legge")
check("SUITES esiste ed e' literalmente una lista", nel_runner is not None)
nel_runner = nel_runner or set()
check("ci sono suite registrate", len(nel_runner) > 100, str(len(nel_runner)))

print("\n[2] Nessuna suite e' orfana")
orfane = sorted(presenti - nel_runner - set(ESCLUSE))
check("ogni test_*.py e' registrato o escluso con motivo",
      not orfane,
      "fuori da entrambi: " + ", ".join(orfane[:12]))

print("\n[3] Le esclusioni sono motivate e coerenti")
for nome, motivo in sorted(ESCLUSE.items()):
    check(f"{nome}: file esiste", nome in presenti)
    check(f"{nome}: motivo scritto", bool((motivo or "").strip()),
          "il motivo e' vuoto")
    check(f"{nome}: non e' anche registrata", nome not in nel_runner,
          "una suite esclusa e registrata e' un elenco incoerente")
    check(f"{nome}: il motivo dice qualcosa", len((motivo or "").strip()) >= 25,
          f"motivo troppo corto: {motivo!r}")

print("\n[4] Questo test e' sorvegliato da se stesso")
check("test_runner_completo.py e' in SUITES",
      "test_runner_completo.py" in nel_runner)
check("non e' anche in ESCLUSE",
      "test_runner_completo.py" not in ESCLUSE)

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
