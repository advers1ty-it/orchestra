"""move_file, delete_file e compare_files: i tre tool delle operazioni sui file.

Cosa verificano, e perche':

- spostare e rinominare sono la stessa operazione con due nomi, e
  `destinazione` e' sempre il percorso finale (mai "la cartella in cui
  metterlo": quella forma ambigua e' rifiutata, non indovinata);
- cancellare un file lascia un checkpoint (l'undo lo riporta), mentre una
  directory non si cancella per sbaglio: serve `ricorsivo=true`;
- il confine della root tiene anche qui: un percorso fuori non si sposta
  e non si cancella nemmeno se il file esiste davvero;
- il diff e' leggibile: header, @@, +/-, riassunto, e un file cp1252 non
  produce caratteri rotti.
"""

from __future__ import annotations

import os
import sys
import tempfile

RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RADICE)

TMP = tempfile.mkdtemp(prefix="orchestra_fileops_")
PROGETTO = os.path.join(TMP, "progetto")
os.makedirs(PROGETTO)
os.environ["ORCHESTRA_HOME"] = os.path.join(TMP, "dati")
os.environ["ORCHESTRA_ROOT"] = PROGETTO

from orchestra import checkpoint, piano  # noqa: E402
from orchestra import parallelo  # noqa: E402
from orchestra.tools import default_registry  # noqa: E402
from orchestra.types import testo_e_errore  # noqa: E402

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


registry = default_registry()
sposta = registry.get("move_file").handler
cancella = registry.get("delete_file").handler
confronta = registry.get("compare_files").handler


def p(rel: str) -> str:
    return os.path.join(PROGETTO, rel.replace("/", os.sep))


def scrivi(rel: str, testo: str, encoding: str = "utf-8") -> None:
    os.makedirs(os.path.dirname(p(rel)), exist_ok=True)
    with open(p(rel), "w", encoding=encoding) as f:
        f.write(testo)


def esiste(rel: str) -> bool:
    return os.path.exists(p(rel))


def leggi(rel: str, encoding: str = "utf-8") -> str:
    with open(p(rel), encoding=encoding) as f:
        return f.read()


print("\n[1] I tre tool sono registrati, attivi, con il loro posto nei profili")
check("move_file registrato", registry.get("move_file") is not None)
check("delete_file registrato", registry.get("delete_file") is not None)
check("compare_files registrato", registry.get("compare_files") is not None)
check("sono tutti attivi",
      all(n in [t.name for t in registry.active]
          for n in ("move_file", "delete_file", "compare_files")))
check("move_file e delete_file cambiano lo stato (modalita' piano)",
      "move_file" in piano.TOOL_CHE_CAMBIANO
      and "delete_file" in piano.TOOL_CHE_CAMBIANO)
check("compare_files e' in sola lettura (parallelismo)",
      "compare_files" in parallelo.SOLA_LETTURA)
check("e non e' fra quelli che cambiano",
      "compare_files" not in piano.TOOL_CHE_CAMBIANO)
from orchestra.profili import _PROFILI  # noqa: E402
check("stanno in ogni profilo, anche il minimo",
      all({"move_file", "delete_file", "compare_files"} <= nomi
          for nomi in _PROFILI.values()))
# Una convenzione sola per i parametri: `path` e' il file su cui si
# lavora (come in read_file, write_file, edit_file, list_dir, find_files,
# search_text), e il secondo parametro si chiama per il suo ruolo.
check("tutti e tre chiamano `path` il file su cui lavorano",
      all("path" in (registry.get(n).schema["properties"] or {})
          for n in ("move_file", "delete_file", "compare_files")))
check("il secondo parametro ha il nome del suo ruolo",
      "destinazione" in registry.get("move_file").schema["properties"]
      and "altro" in registry.get("compare_files").schema["properties"])
check("e `delete_file` non ne ha un secondo se non il flag",
      set(registry.get("delete_file").schema["properties"]) == {"path", "ricorsivo"})
# `altro` in compare_files non e' una destinazione: il diff non scrive
# nulla, e il nome dice il ruolo (il secondo file da leggere), non "dove
# finisce". La regola dei nomi sta nel registro (`orchestra/tools/__init__.py`)
# e si controlla in `test_tool_contratto.py`, sezione [4]: qui resta solo
# quello che riguarda questi tre tool.
# La descrizione deve dire che il diff non scrive niente, ma in una
# forma qualsiasi: "read-only" e "writes nothing" dicono la stessa cosa,
# e pretendere una frase esatta legherebbe il test a una formulazione
# che nessun altro tool del repo usa.
_descrizione = registry.get("compare_files").description.lower()
check("compare_files non promette una destinazione",
      "destinazione" not in registry.get("compare_files").schema["properties"]
      and ("read-only" in _descrizione or "writes nothing" in _descrizione))

print("\n[2] move_file: rinomina")
scrivi("uno.txt", "contenuto uno\n")
out = sposta(path="uno.txt", destinazione="due.txt")
check("dice che ha rinominato", out.startswith("Rinominato"), out[:90])
check("il nuovo nome c'e'", esiste("due.txt"))
check("il vecchio nome non c'e' piu'", not esiste("uno.txt"))
check("il contenuto e' rimasto", leggi("due.txt") == "contenuto uno\n")

print("\n[3] move_file: sposta, creando le cartelle che mancano")
out = sposta(path="due.txt", destinazione="sub/dir/tre.txt")
check("dice che ha spostato", out.startswith("Spostato"), out[:90])
check("il file e' nel posto nuovo", esiste("sub/dir/tre.txt"))
check("e cita i due percorsi", "due.txt" in out and "sub/dir/tre.txt" in out,
      out[:110])

print("\n[4] move_file: non sovrascrive per sbaglio")
scrivi("quattro.txt", "quattro\n")
out = sposta(path="sub/dir/tre.txt", destinazione="quattro.txt")
check("rifiuta senza sovrascrivi", out.startswith("ERRORE"), out[:110])
check("il file di partenza e' ancora la'", esiste("sub/dir/tre.txt"))
check("e quello di arrivo non e' cambiato", leggi("quattro.txt") == "quattro\n")
out = sposta(path="sub/dir/tre.txt", destinazione="quattro.txt", sovrascrivi=True)
check("con sovrascrivi=true lo sostituisce", esiste("quattro.txt")
      and not esiste("sub/dir/tre.txt"), out[:110])
check("e il contenuto e' quello spostato",
      leggi("quattro.txt") == "contenuto uno\n")
check("e lo dichiara", "sovrascritto" in out, out[:110])

print("\n[5] move_file: la destinazione non e' una cartella in cui infilarsi")
os.makedirs(p("vuota"), exist_ok=True)
out = sposta(path="quattro.txt", destinazione="vuota")
check("rifiuta una directory come `destinazione`", out.startswith("ERRORE"), out[:110])
check("e dice come si scrive", "vuota/quattro.txt" in out, out[:140])
check("il file e' rimasto dov'era", esiste("quattro.txt"))

print("\n[6] move_file: i casi che non si fanno")
out = sposta(path="non-esiste.txt", destinazione="x.txt")
check("path inesistente: NON ESISTE", out.startswith("NON ESISTE"), out[:80])
out = sposta(path="quattro.txt", destinazione="quattro.txt")
check("stesso percorso: ERRORE", out.startswith("ERRORE"), out[:80])
out = sposta(path="quattro.txt", destinazione="")
check("senza `destinazione`: ERRORE", out.startswith("ERRORE"), out[:80])

print("\n[7] move_file: sposta anche una cartella")
scrivi("cartella/x.txt", "x\n")
out = sposta(path="cartella", destinazione="cartella2")
check("la cartella si sposta",
      out.startswith(("Spostato", "Rinominato")) and not esiste("cartella"),
      out[:90])
check("con il contenuto dentro", leggi("cartella2/x.txt") == "x\n")

print("\n[8] move_file: il confine della root tiene")
with open(os.path.join(TMP, "fuori.txt"), "w", encoding="utf-8") as f:
    f.write("segreto\n")
out = sposta(path="../fuori.txt", destinazione="dentro.txt")
check("non sposta da fuori la root", out.startswith("ERRORE"), out[:110])
check("il file fuori e' rimasto la'",
      os.path.exists(os.path.join(TMP, "fuori.txt")))
check("e non e' comparso dentro", not esiste("dentro.txt"))

print("\n[9] delete_file: cancella un file, e l'undo lo riporta")
checkpoint.svuota()
scrivi("da-cancellare.txt", "ciao\n")
out = cancella(path="da-cancellare.txt")
check("dice che ha cancellato", out.startswith("Cancellato"), out[:90])
check("il file non c'e' piu'", not esiste("da-cancellare.txt"))
voce = checkpoint.annulla_ultima()
check("il checkpoint lo ripristina",
      bool(voce) and voce.get("azione_fatta") == "ripristinato", str(voce)[:90])
check("con il contenuto di prima",
      esiste("da-cancellare.txt") and leggi("da-cancellare.txt") == "ciao\n")

print("\n[10] delete_file: una directory chiede ricorsivo=true")
scrivi("albero/a.txt", "a\n")
scrivi("albero/sub/b.txt", "b\n")
out = cancella(path="albero")
check("senza ricorsivo rifiuta", out.startswith("ERRORE"), out[:110])
check("e dice quanti elementi ci sono", "3 elementi" in out, out[:120])
check("e nomina il parametro", "ricorsivo" in out, out[:120])
check("la cartella e' ancora la'", esiste("albero/a.txt"))
out = cancella(path="albero", ricorsivo=True)
check("con ricorsivo=true la toglie", out.startswith("Cancellata"), out[:110])
check("con tutto il contenuto", not esiste("albero"))

print("\n[11] delete_file: non tocca la cartella di lavoro ne' quello che sta fuori")
out = cancella(path=".")
check("rifiuta la root", out.startswith("ERRORE") and "cartella di lavoro" in out,
      out[:110])
check("la root c'e' ancora", os.path.isdir(PROGETTO))
out = cancella(path="../fuori.txt")
check("rifiuta un file fuori dalla root", out.startswith("ERRORE"), out[:110])
check("e il file fuori e' ancora la'",
      os.path.exists(os.path.join(TMP, "fuori.txt")))
out = cancella(path="non-esiste.txt")
check("inesistente: NON ESISTE", out.startswith("NON ESISTE"), out[:80])

print("\n[12] compare_files: due file identici lo dicono in una riga")
scrivi("a.txt", "uno\ndue\ntre\n")
scrivi("b.txt", "uno\ndue\ntre\n")
out = confronta(path="a.txt", altro="b.txt")
check("identici", out.startswith("Nessuna differenza"), out[:90])
check("e dice quante righe", "(3 righe)" in out, out[:90])

print("\n[13] compare_files: il diff si legge")
scrivi("b.txt", "uno\nDUE\ntre\nquattro\n")
out = confronta(path="a.txt", altro="b.txt")
check("c'e' l'header del diff", "--- a.txt" in out and "+++ b.txt" in out, out[:150])
check("c'e' il blocco @@", "@@" in out, out[:150])
check("la riga tolta e quella aggiunta", "-due" in out and "+DUE" in out, out[:200])
check("la riga nuova", "+quattro" in out, out[:200])
check("il riassunto conta +2 -1", "+2 -1" in out, out[:90])
out0 = confronta(path="a.txt", altro="b.txt", contesto=0)
check("contesto=0 toglie le righe di contorno",
      len(out0.splitlines()) < len(out.splitlines()),
      f"{len(out0.splitlines())} vs {len(out.splitlines())}")

print("\n[14] compare_files: un file cp1252 non produce caratteri rotti")
with open(p("c1252.txt"), "wb") as f:
    f.write("perché così\n".encode("cp1252"))
scrivi("utf8.txt", "perché cosi\n")
out = confronta(path="c1252.txt", altro="utf8.txt")
check("l'accento si legge", "perché" in out, repr(out[:160]))
check("niente U+FFFD nel diff", "\ufffd" not in out, repr(out[:160]))

print("\n[15] compare_files: i casi che non si fanno")
out = confronta(path="a.txt", altro="non-esiste.txt")
check("file mancante: NON ESISTE", out.startswith("NON ESISTE"), out[:90])
out = confronta(path="a.txt", altro="sub")
check("directory: ERRORE", out.startswith("ERRORE"), out[:110])
with open(p("binario.png"), "wb") as f:
    f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 50)
out = confronta(path="a.txt", altro="binario.png")
check("binario: ERRORE", out.startswith("ERRORE") and "testo" in out, out[:120])
out = confronta(path="a.txt", altro="a.txt")
check("stesso percorso: ERRORE", out.startswith("ERRORE"), out[:90])
out = confronta(path="", altro="a.txt")
check("senza `path`: ERRORE", out.startswith("ERRORE"), out[:90])

print("\n[16] I messaggi d'errore dei tre tool sono errori anche per il loop")
for out in (sposta(path="non-esiste.txt", destinazione="x.txt"),
            cancella(path="non-esiste.txt"),
            confronta(path="non-esiste.txt", altro="a.txt")):
    check(f"riconosciuto come errore: {out[:40]!r}", testo_e_errore(out))

print("\n" + "=" * 60)
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
    sys.exit(1)
