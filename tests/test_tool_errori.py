"""Il test di verifica degli errori dei tool: dalla frase al flag `ok`.

Perché esiste
-------------
`test_tool_contratto` controlla che schema e firma vadano d'accordo, ma non
che un errore detto in italiano — `NON ESISTE:`, `NESSUNA CORRISPONDENZA in
...`, `SCRITTURA FALLITA:`, `NON ESEGUITO:` — venga contato come errore.
Era il buco: `Agent._execute_tool` riconosceva solo `ERRORE`, `TIMEOUT` e
`Errore `, quindi tutto il resto tornava `ok=True`:

- il circuit breaker non vedeva il modello che sbagliava dieci volte di
  fila lo stesso percorso;
- `tool_errors` non lo contava e la card nella chat mostrava "ok" verde;
- i tool puri (`skill_leggi`, `skill_cerca`) mettevano l'errore in cache
  per cinque minuti: una skill che non c'era restava inesistente anche
  dopo che qualcuno l'aveva scritta.

Qui si prova la catena intera: la frase di un tool vero, chiamato con un
caso che deve fallire attraverso `Agent._execute_tool`, deve tornare
`ok=False`; un risultato vuoto legittimo (`Nessun file corrisponde...`)
deve restare `ok=True`.

L'ultima sezione fa il controllo di forma: nessun tool può dichiarare
un'azione in un `enum` che il suo handler rifiuta.
"""

from __future__ import annotations

import os
import sys
import tempfile

RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RADICE)

TMP = tempfile.mkdtemp(prefix="orchestra_errori_")
PROGETTO = os.path.join(TMP, "progetto")
os.makedirs(PROGETTO)
os.environ["ORCHESTRA_HOME"] = os.path.join(TMP, "dati")
os.environ["ORCHESTRA_ROOT"] = PROGETTO

from orchestra.agent import Agent, LoopConfig  # noqa: E402
from orchestra.cache_tool import cache_tool  # noqa: E402
from orchestra.tools import default_registry  # noqa: E402
from orchestra.types import PREFISSI_ERRORE, testo_e_errore  # noqa: E402

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


registry = default_registry()
agente = Agent(provider=None, registry=registry, system_prompt="SYS",
               config=LoopConfig())


def esito(tool, **args):
    # il parametro non si chiama `nome`: tanti tool hanno un argomento
    # `nome` (skill_leggi, skill_cerca...) e la collisione farebbe
    # arrivare due valori per lo stesso parametro.
    testo, ok, _, _ = agente._execute_tool(tool, args)
    return testo, ok


def p(rel: str) -> str:
    return os.path.join(PROGETTO, rel.replace("/", os.sep))


print("\n[1] testo_e_errore legge il fallimento anche in italiano")
for frase in (
    "NON ESISTE: foo.txt",
    "NON RIESCO A LEGGERLO: foo.txt: permesso negato",
    "NESSUNA CORRISPONDENZA in a.py: la stringa cercata non c'e'.",
    "NESSUNA SOSTITUZIONE in a.py (modifica 0)",
    "SCRITTURA FALLITA: foo.txt: disco pieno",
    "MODIFICA FALLITA: foo.txt",
    "NON ESEGUITO: comando fuori dalla cartella di lavoro",
    "NON È UNA DIRECTORY: foo.txt",
    "NON È UN REPOSITORY GIT: D:\\progetto",
    "VUOTO OLTRE LA RIGA 5: foo.txt ha 2 righe.",
    "Non riesco a leggere https://esempio.it: Timeout",
    "Non l'ho trovato in memoria: ciao",
    "Non salvata: troppo corta.",
    "Nessuna skill chiamata 'x'.",
    "NESSUN PROCESSO con id 'p9'. Id di questa sessione: nessuno.",
    "MANCA L'ID: serve l'id del processo",
    "AZIONE NON VALIDA: 'boh'",
    "Download fallito: 404",
    "Tempo scaduto: la finestra non e' comparsa",
    "Fatto vuoto: non ho niente da ricordare.",
):
    check(f"errore: {frase[:44]!r}", testo_e_errore(frase) is True, frase)

print("\n[2] Un risultato vuoto non e' un errore")
for frase in (
    "Nessun file corrisponde a '*.yml' in .",
    "Nessuna corrispondenza per 'x' in . (3 file di testo letti).",
    "Nessun fatto trovato per: ciao",
    "Nessuna skill su 3 parla di 'x'.",
    "Nessun job cron.",
    "Nessun messaggio con questi filtri.",
    "Nessuna conversazione passata parla di: x",
    "File creato: a.txt (12 caratteri, 1 righe)",
    "Screenshot salvato: s.png",
    "Spostato: a.txt -> b.txt",
    "Cancellato: a.txt",
    "Nessuna differenza: a.txt e b.txt sono identici (3 righe).",
):
    check(f"non errore: {frase[:44]!r}", testo_e_errore(frase) is False, frase)

print("\n[3] I tool veri: un fallimento torna ok=False")
with open(p("a.txt"), "w", encoding="utf-8") as f:
    f.write("uno\ndue\n")
with open(p("copia.txt"), "w", encoding="utf-8") as f:
    f.write("uno\ndue\n")
os.makedirs(p("sub"), exist_ok=True)

casi_errore = [
    ("read_file", {"path": "non-esiste.txt"}),
    ("list_dir", {"path": "a.txt"}),
    ("edit_file", {"path": "a.txt", "trova": "stringa-che-non-c-e",
                   "sostituisci": "x"}),
    ("edit_file", {"path": "non-esiste.txt", "trova": "a",
                   "sostituisci": "b"}),
    ("write_file", {"path": "sub", "content": "x"}),
    ("find_files", {"pattern": "*.py", "path": "non-esiste"}),
    ("search_text", {"pattern": "("}),
    ("search_text", {"pattern": ""}),
    ("move_file", {"path": "non-esiste.txt",
                   "destinazione": "x.txt"}),
    ("delete_file", {"path": "non-esiste.txt"}),
    ("delete_file", {"path": "sub"}),
    ("compare_files", {"path": "a.txt", "altro": "non-esiste.txt"}),
    ("skill_leggi", {"nome": ""}),
    ("skill_cerca", {"parole": ""}),
    ("processo", {"azione": "leggi", "id": "p99"}),
    ("processo", {"azione": "boh"}),
    ("calendario", {"azione": "today"}),
    ("email", {"azione": "boh"}),
    ("cron", {"azione": "boh"}),
    ("rubrica", {"azione": "boh"}),
    ("immagine", {"azione": ""}),
    ("analisi_python", {"path": "a.txt", "cosa": "usi"}),
]
for nome, args in casi_errore:
    testo, ok = esito(nome, **args)
    check(f"{nome}{args}: ok=False", ok is False, testo[:110])

print("\n[4] I tool veri: il successo e i risultati vuoti restano ok=True")
casi_ok = [
    ("read_file", {"path": "a.txt"}),
    ("list_dir", {"path": "."}),
    ("search_text", {"pattern": "stringa-che-non-esiste-xyz"}),
    ("find_files", {"pattern": "*.nonesiste"}),
    ("compare_files", {"path": "a.txt", "altro": "copia.txt"}),
]
for nome, args in casi_ok:
    testo, ok = esito(nome, **args)
    check(f"{nome}: ok=True", ok is True, testo[:110])

print("\n[5] Un errore non finisce in cache")
c = cache_tool()
c.svuota()
nome_skill = "__skill_che_non_esiste__"
testo, ok = esito("skill_leggi", nome=nome_skill)
check("skill_leggi inesistente e' un errore", ok is False, testo[:90])
check("e non e' in cache",
      c.prendi("skill_leggi", {"nome": nome_skill}) is None)
testo, ok = esito("calculate", expression="2+2")
check("calculate resta un successo", ok is True and "4" in testo, testo[:60])

print("\n[6] Ogni valore in un enum e' un'azione che l'handler conosce")
# L'enum dice al modello quali valori sono validi; se l'handler ne rifiuta
# uno, l'enum e' un elenco di trappole. Il caso che c'era: calendario
# dichiarava `today`/`week`/`add` e l'handler accettava solo l'italiano.
# Il controllo e' statico: per ogni valore dell'enum di `azione`, la
# stringa deve comparire nel sorgente dell'handler. Niente chiamate vere
# (su `manda`, `elimina`, `connetti` avrebbero effetti).
import inspect  # noqa: E402

enum_azioni = []
for tool in registry.active:
    prop = (tool.schema.get("properties") or {}).get("azione") or {}
    if prop.get("enum"):
        enum_azioni.append((tool.name, prop["enum"]))
check("gli enum delle azioni ci sono", len(enum_azioni) >= 9,
      str(len(enum_azioni)))
check("calendario non promette piu' 'today'",
      "today" not in dict(enum_azioni).get("calendario", []),
      str(dict(enum_azioni).get("calendario")))
for nome, valori in enum_azioni:
    tool = registry.get(nome)
    try:
        sorgente = inspect.getsource(tool.handler)
    except (OSError, TypeError):
        sorgente = ""
    if not sorgente:
        continue
    mancanti = [v for v in valori
                if f'"{v}"' not in sorgente and f"'{v}'" not in sorgente]
    check(f"{nome}: ogni valore dell'enum e' nominato dall'handler",
          not mancanti, str(mancanti))

print("\n[7] Il messaggio d'errore si riconosce da tutti i prefissi dichiarati")
for pref in PREFISSI_ERRORE:
    check(f"prefisso {pref!r} riconosciuto", testo_e_errore(pref + "x"),
          pref)

print("\n" + "=" * 60)
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
    sys.exit(1)
