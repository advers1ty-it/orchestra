"""Tool compare_files: il diff fra due file di testo.

Perché esiste
-------------
"Qual è la differenza fra questi due file?" è una domanda da agente, e
la risposta era `run_shell` con `diff` (che su Windows non c'è) o la
lettura di entrambi i file per intero, con il confronto fatto a occhio
dal modello. Due letture costano, e il modello che confronta a occhio
salta le righe che non si aspetta.

`compare_files` stampa un diff unificato — quello di `git diff`, con
`---`/`+++`, gli `@@` e il contesto — e un riassunto in testa: quante
righe aggiunte, quante tolte. È lo stesso formato che l'agente già
legge altrove, quindi non c'è niente di nuovo da imparare.

Il confronto è fra testo: i file binari si rifiutano (non c'è un diff
utile fra due PNG), e la decodifica è quella di `read_file` — un file
cp1252 non produce caratteri rotti nel diff.
"""

from __future__ import annotations

import difflib

from ..testo import decodifica, tipo_binario
from ..types import Tool
from ._guard import _safe_path

# Un diff più lungo di così non lo legge nessuno, e riempie il contesto
# al posto del lavoro. Il taglio si dichiara, come in ogni altro tool.
MAX_RIGHE = 400
MAX_CARATTERI = 40_000
# Oltre questo numero di righe il diff è lavoro sprecato (e lento).
MAX_RIGHE_FILE = 20_000


def _righe(p, nome: str):
    """Le righe del file, o il messaggio che spiega perché no."""
    try:
        dati = p.read_bytes()
    except OSError as e:
        return None, f"ERRORE: non riesco a leggere {nome}: {e}"
    tipo = tipo_binario(dati)
    if tipo:
        return None, (f"ERRORE: {nome} non è un file di testo ({tipo}): "
                      f"compare_files confronta testo.")
    testo, _ = decodifica(dati)
    righe = testo.splitlines()
    if len(righe) > MAX_RIGHE_FILE:
        return None, (f"ERRORE: {nome} ha {len(righe)} righe, oltre il "
                      f"limite di {MAX_RIGHE_FILE} per un diff.")
    return righe, ""


def tool_compare_files() -> Tool:
    def handler(path: str = "", altro: str = "", contesto: int = 3) -> str:
        path = str(path or "").strip()
        altro = str(altro or "").strip()
        if not path or not altro:
            return ("ERRORE: servono i due file da confrontare, `path` (il "
                    "vecchio) e `altro` (il nuovo).")
        if path == altro:
            return "ERRORE: `path` e `altro` sono lo stesso percorso."
        try:
            pa = _safe_path(path, "leggere")
            pb = _safe_path(altro, "leggere")
        except (ValueError, PermissionError) as e:
            return f"ERRORE: {e}"
        for nome, p in ((path, pa), (altro, pb)):
            if not p.exists():
                return f"NON ESISTE: {nome}"
            if p.is_dir():
                return (f"ERRORE: {nome} è una directory: compare_files "
                        f"confronta due file.")
        try:
            contorno = max(0, min(int(contesto if contesto is not None else 3),
                                  10))
        except (TypeError, ValueError):
            contorno = 3
        righe_a, errore = _righe(pa, path)
        if righe_a is None:
            return errore
        righe_b, errore = _righe(pb, altro)
        if righe_b is None:
            return errore
        if righe_a == righe_b:
            return (f"Nessuna differenza: {path} e {altro} sono identici "
                    f"({len(righe_a)} righe).")
        diff = list(difflib.unified_diff(righe_a, righe_b, fromfile=path,
                                         tofile=altro, lineterm="",
                                         n=contorno))
        aggiunte = sum(1 for r in diff
                       if r.startswith("+") and not r.startswith("+++"))
        rimosse = sum(1 for r in diff
                      if r.startswith("-") and not r.startswith("---"))
        tagliato = ""
        if len(diff) > MAX_RIGHE:
            tagliato = (f"\n... [diff tagliato: {len(diff)} righe in "
                        f"totale, mostro le prime {MAX_RIGHE}]")
            diff = diff[:MAX_RIGHE]
        corpo = "\n".join(diff)
        if len(corpo) > MAX_CARATTERI:
            tagliato = (f"\n... [diff tagliato: {len(corpo)} caratteri in "
                        f"totale, mostro i primi {MAX_CARATTERI}]")
            corpo = corpo[:MAX_CARATTERI]
        testa = (f"{path} -> {altro}: +{aggiunte} -{rimosse} "
                 f"({len(righe_a)} -> {len(righe_b)} righe)")
        return testa + "\n" + corpo + tagliato

    return Tool(
        name="compare_files",
        description=(
            "Shows the difference between two text files as a unified diff "
            "('---'/'+++', '@@' blocks, context lines) with a +added/-removed "
            "summary. `path` is the old file, `altro` the new one: the diff "
            "reads old -> new. Read-only: it writes nothing to either file. "
            "Use it instead of reading both files to spot what changed. "
            "Only text files: binaries are refused. An identical pair says "
            "so in one line."
        ),
        schema={
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "First file (the old one)."},
                "altro": {"type": "string",
                          "description": "Second file (the new one)."},
                "contesto": {
                    "type": "integer",
                    "description": ("Lines of context around each change "
                                    "(0-10, default 3)."),
                    "default": 3,
                },
            },
            "required": ["path", "altro"],
        },
        usa_safe_path=True,
        handler=handler,
    )
