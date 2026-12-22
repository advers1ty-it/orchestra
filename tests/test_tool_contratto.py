"""Il contratto dei tool: schema, firma, profili e liste in un posto solo.

La sonda dell'audit ha trovato in pochi secondi due scostamenti (`memoria`
con un parametro `utile` fuori schema, `immagine` con un alias non
dichiarato) e ha confermato che il resto e' allineato. Il difetto non era
nei singoli tool: era che **nessun test confrontava schema e firma**. Qui
il confronto e' la regola, e un tool nuovo non puo' divergere in silenzio.

C'e' anche il comportamento del loop che nessun test copriva: un tool che
riporta `ERRORE: ...` come TESTO e' un fallimento, non un successo. Senza,
il circuit breaker non lo vede, la card nella chat mostra "ok" verde e
`tool_errors` non lo conta — la stessa famiglia del figlio fermo a zero
passi, un guasto che a monte sembra un successo.
"""

import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra import parallelo, piano, profili  # noqa: E402
from orchestra.agent import Agent, LoopConfig  # noqa: E402
from orchestra.cache_tool import TOOL_PURI  # noqa: E402
from orchestra.tools import default_registry  # noqa: E402
from orchestra.types import Tool, ToolRegistry, ToolResult  # noqa: E402

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


registry = default_registry()
nomi = set(registry.all_names())

print(f"[1] Il registro ({len(nomi)} tool), i profili e le liste per nome")
check("ogni tool ha una descrizione",
      all((registry.get(n).description or "").strip() for n in nomi))
check("ogni nome e' nel formato dei tool",
      all(n.replace("_", "").isalnum() and n == n.lower() for n in nomi))
for profilo, insieme in profili._PROFILI.items():
    check(f"profilo '{profilo}': nessun nome ignoto", not (insieme - nomi),
          str(sorted(insieme - nomi)))
check("'pieno' contiene tutti i tool", nomi <= profili._PROFILI["pieno"],
      str(sorted(nomi - profili._PROFILI["pieno"])))
check("nessun tool resta fuori da ogni profilo",
      not (nomi - set().union(*profili._PROFILI.values())),
      str(sorted(nomi - set().union(*profili._PROFILI.values()))))
for etichetta, insieme in (
        ("piano", piano.TOOL_CHE_CAMBIANO),
        ("parallelo", parallelo.SOLA_LETTURA),
        ("cache", TOOL_PURI)):
    check(f"{etichetta}: nessun nome fantasma", not (set(insieme) - nomi),
          str(sorted(set(insieme) - nomi)))
check("un tool che scrive non sta fra quelli in parallelo",
      not (parallelo.SOLA_LETTURA & piano.TOOL_CHE_CAMBIANO),
      str(sorted(parallelo.SOLA_LETTURA & piano.TOOL_CHE_CAMBIANO)))
# I tool del browser navigano UNA sessione CDP condivisa: in parallelo si
# ruberebbero la pagina. La regressione ha un controllo esplicito.
check("i tool del browser non girano in parallelo",
      not ({"browser_render", "browser_screenshot"} &
           parallelo.SOLA_LETTURA))

print("\n[2] Lo schema dichiara quello che la firma accetta")
for nome in sorted(nomi):
    tool = registry.get(nome)
    schema = tool.schema or {}
    check(f"{nome}: schema object", schema.get("type") == "object",
          str(schema.get("type")))
    proprieta = set((schema.get("properties") or {}).keys())
    obbligatori_schema = set(schema.get("required") or [])
    check(f"{nome}: required dichiarati",
          obbligatori_schema <= proprieta,
          str(sorted(obbligatori_schema - proprieta)))
    try:
        parametri = inspect.signature(tool.handler).parameters
    except (TypeError, ValueError):
        continue
    if any(p.kind == p.VAR_KEYWORD for p in parametri.values()):
        continue
    accettati = {p for p, v in parametri.items()
                 if v.kind in (v.POSITIONAL_OR_KEYWORD, v.KEYWORD_ONLY)}
    check(f"{nome}: lo schema e la firma hanno gli stessi nomi",
          proprieta == accettati,
          f"schema={sorted(proprieta)} firma={sorted(accettati)}")
    obbligatori_python = {p for p, v in parametri.items()
                          if v.kind in (v.POSITIONAL_OR_KEYWORD,
                                        v.KEYWORD_ONLY)
                          and v.default is v.empty}
    check(f"{nome}: un obbligatorio in Python e' required",
          obbligatori_python <= obbligatori_schema,
          str(sorted(obbligatori_python - obbligatori_schema)))

print("\n[3] Un ERRORE riportato come testo e' un fallimento")
agente = Agent(provider=None, registry=ToolRegistry(), system_prompt="SYS",
               config=LoopConfig())


def prova(handler, args=None):
    reg = ToolRegistry()
    reg.register(Tool(name="prova", description="x",
                      schema={"type": "object", "properties": {}},
                      handler=handler))
    agente.registry = reg
    return agente._execute_tool("prova", args or {})


_, ok, _, _ = prova(lambda: "ERRORE: file non trovato")
check("un 'ERRORE: ...' e' un fallimento", ok is False)
_, ok, _, _ = prova(lambda: "TIMEOUT dopo 60s: comando interrotto")
check("un 'TIMEOUT ...' e' un fallimento", ok is False)
_, ok, _, _ = prova(lambda: "Errore nella memoria: indice assente")
check("un 'Errore ...' e' un fallimento", ok is False)
testo, ok, _, _ = prova(lambda: "fatto")
check("un risultato normale e' un successo", ok is True and testo == "fatto")
_, ok, _, _ = prova(lambda: ToolResult(text="ERRORE: non trovo l'immagine",
                                       ok=False))
check("un ToolResult con ok=False e' un fallimento", ok is False)
_, ok, _, _ = prova(lambda: ToolResult(text="immagine montata"))
check("un ToolResult senza ok e' un successo", ok is True)


def scoppia():
    return "x" + 1  # noqa: B018 - un TypeError DENTRO il tool, non nella firma


testo, ok, _, _ = prova(scoppia)
check("un TypeError dentro il tool non e' un errore di argomenti",
      ok is False and "DI ARGOMENTI" not in testo
      and "ERRORE durante l'esecuzione" in testo, testo[:80])


def firma(nome: str = "") -> str:
    return nome


testo, ok, _, _ = prova(firma, {"nome_sbagliato": "x"})
check("un argomento davvero sbagliato lo dice con il nome giusto",
      ok is False and "ERRORE DI ARGOMENTI" in testo and "Accetta: nome" in testo,
      testo[:90])

print("\n[4] Il nome dei parametri: `path` e il ruolo")
# La regola sta in un posto solo, la docstring del registro
# (`orchestra/tools/__init__.py`): nei tool di file il soggetto si chiama
# `path` e il secondo parametro dice il suo ruolo — `destinazione` in
# move_file, `altro` in compare_files, `pattern` in search_text. Prima
# viveva in una description e in due check di test_file_ops: una
# convenzione scritta dentro un tool non e' una convenzione, e' un caso.
import orchestra.tools as _tools  # noqa: E402

doc_registro = _tools.__doc__ or ""
check("la regola e' scritta nel registro",
      "`path`" in doc_registro and "ruolo" in doc_registro,
      "manca la convenzione dei nomi nella docstring di orchestra.tools")
check("ed e' dichiarata regola interna, non istruzione per il modello",
      "per chi scrive i tool" in doc_registro
      and "non un'istruzione per il modello" in doc_registro,
      "la docstring non dice a chi parla la convenzione")
# L'insieme dei tool di file non si scrive a mano: sono i tool che il
# progetto classifica come "leggono" (`parallelo.SOLA_LETTURA`) o
# "scrivono" (`piano.TOOL_CHE_CAMBIANO`) e che dichiarano di passare
# dalla guardia dei percorsi (`Tool.usa_safe_path`). Il flag e' una
# dichiarazione, non un grep sul sorgente: un handler che delega a un
# helper (calendario chiama `_file`, che chiama `_safe_path`) o che
# nomina `_safe_path` in un commento verrebbe classificato per caso.
# Cosi' un tool di file nuovo senza `path` entra qui da solo e fa
# fallire il check; e se qualcuno dimentica il flag, il controllo "il
# criterio trova i tool di file" lo dice invece di lasciare il check
# vuoto.
check("ogni tool dichiara usa_safe_path (bool)",
      all(isinstance(registry.get(n).usa_safe_path, bool) for n in nomi))
tool_di_file = sorted(
    n for n in (parallelo.SOLA_LETTURA | piano.TOOL_CHE_CAMBIANO)
    if n in nomi and registry.get(n).usa_safe_path)
ATTESI = {"read_file", "write_file", "edit_file", "list_dir",
          "move_file", "delete_file", "compare_files",
          "analisi_python", "find_files", "search_text", "scarica"}
check("il criterio trova i tool di file", ATTESI <= set(tool_di_file),
      str(sorted(ATTESI - set(tool_di_file))))
senza_path = [n for n in tool_di_file
              if "path" not in ((registry.get(n).schema or {}).get(
                  "properties") or {})]
check("i tool di file chiamano `path` il soggetto", not senza_path,
      str(senza_path))
generici = []
for nome in tool_di_file:
    proprieta = set(((registry.get(nome).schema or {}).get("properties")
                     or {}).keys())
    for brutto in ("a", "b", "da"):
        if brutto in proprieta:
            generici.append(f"{nome}.{brutto}")
check("nessun tool di file usa una lettera o `da` come parametro",
      not generici, str(generici))
check("il secondo parametro ha il nome del suo ruolo",
      "destinazione" in (registry.get("move_file").schema["properties"])
      and "altro" in (registry.get("compare_files").schema["properties"]))

print("\n[5] Il flag usa_safe_path non e' una promessa: il percorso fuori si rifiuta")
# La sezione [4] verifica il flag dove il soggetto e' `path`. Restano i
# tool con il flag che non sono tool di file — calendario, office,
# screenshot_view — e il tool `immagine`, che delega a image_edit e
# image_gen (quei due moduli non sono tool del registro: sono gli handler
# che `immagine` smista). Per loro la dichiarazione si prova sul
# comportamento: un file che esiste DAVVERO fuori dalla root, passato al
# tool, deve essere rifiutato da _safe_path. Se il flag fosse una
# promessa vuota, il tool lo leggerebbe.
import tempfile  # noqa: E402

from orchestra.types import testo_e_errore  # noqa: E402

tmp = tempfile.mkdtemp(prefix="orchestra_fuori_")
root = os.path.join(tmp, "progetto")
os.makedirs(root)
os.environ["ORCHESTRA_HOME"] = os.path.join(tmp, "dati")
os.environ["ORCHESTRA_ROOT"] = root
with open(os.path.join(tmp, "fuori.ics"), "w", encoding="utf-8") as f:
    f.write("BEGIN:VCALENDAR\nEND:VCALENDAR\n")
PNG_FUORI = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
with open(os.path.join(tmp, "fuori.png"), "wb") as f:
    f.write(PNG_FUORI)

FUORI_ROOT = [
    ("calendario", {"azione": "oggi", "file": "../fuori.ics"}),
    ("office", {"azione": "scrivi", "percorso": "../fuori.docx",
                "titolo": "x", "paragrafi": ["x"]}),
    ("screenshot_view", {"nome_file": "../fuori.png"}),
    ("immagine", {"azione": "modifica", "riferimento": "../fuori.png",
                  "operazioni": [{"tipo": "ridimensiona", "scala": "50%"}]}),
    # Anche `genera` con un riferimento fuori: il percorso si risolve
    # prima di chiedere qualunque cosa al provider, quindi il rifiuto
    # arriva senza spendere credito e senza scrivere in immagini/.
    ("immagine", {"azione": "genera", "prompt": "un gatto",
                  "riferimento": "../fuori.png"}),
]
for nome, args in FUORI_ROOT:
    uscita = registry.get(nome).handler(**args)
    testo_uscita = getattr(uscita, "text", uscita)
    check(f"{nome} {args.get('azione') or ''}: un percorso fuori dalla root "
          f"e' rifiutato",
          testo_e_errore(testo_uscita) and "fuori" in testo_uscita.lower(),
          testo_uscita[:120])
check("e il file fuori non e' stato creato",
      not os.path.exists(os.path.join(tmp, "fuori.docx")))
check("e `immagine` non ha scritto niente nella root",
      not os.path.exists(os.path.join(root, "immagini")))
check("e il riferimento fuori e' rimasto com'era",
      os.path.getsize(os.path.join(tmp, "fuori.png")) == len(PNG_FUORI))

print("\n" + "=" * 60)
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
    sys.exit(1)
