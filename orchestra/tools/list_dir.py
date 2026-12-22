"""Tool list_dir: elencare una directory."""

from __future__ import annotations

from fnmatch import fnmatch
from pathlib import Path

from ..types import Tool
from ._guard import _root, _safe_path

# Quanti file si contano al massimo dentro una sottocartella. Serve perche'
# il conteggio ricorsivo di ogni voce costa O(tutto l'albero della voce):
# elencare una cartella che contiene `node_modules` o `.git` faceva
# scandire decine di migliaia di file per stampare una riga di riepilogo,
# e il tempo cresceva con l'albero invece che con la cartella elencata.
# Oltre il tetto si dice "2000+": il numero esatto non serve a nessuno, il
# "e' enorme" si'.
_TETTO_CONTEGGIO = 2000


def _conta(cartella: Path) -> str:
    n = 0
    try:
        for _ in cartella.rglob("*"):
            n += 1
            if n >= _TETTO_CONTEGGIO:
                return f"{_TETTO_CONTEGGIO}+"
    except OSError:
        return "?"
    return str(n)


def tool_list_dir() -> Tool:
    def handler(path: str = ".", max_items: int = 300,
                pattern: str = "") -> str:
        p = _safe_path(path)
        if not p.is_dir():
            return f"NON È UNA DIRECTORY: {path}"
        # max_items era già applicato (tagliava a 300) ma non era nello
        # schema: il modello lo passava per buon senso e moriva con
        # "unexpected keyword argument". Esposto = il modello lo può
        # chiedere e gli si risponde.
        try:
            max_items = max(1, min(int(max_items or 300), 5000))
        except (TypeError, ValueError):
            max_items = 300
        out = []
        # _root() e non la costante ROOT: ROOT viene congelata all'import,
        # e se il processo cambia ORCHESTRA_ROOT dopo, il confronto
        # fallirebbe sempre e ogni percorso — anche interno — uscirebbe
        # per esteso. Meglio una riga lunga che un elenco illeggibile.
        base = _root()
        for x in sorted(p.iterdir()):
            # pattern (es. '*.py'): su una cartella grande non si vuole
            # tutto, si vuole quel tipo. Filtro sul NOME, come il glob che
            # l'agente scriverebbe a mano in `run_shell`.
            if pattern and not fnmatch(x.name, pattern):
                continue
            # relative_to(base) solleva quando l'utente ha autorizzato
            # una cartella FUORI dalla root e l'agente la elenca: senza
            # questo, il permesso concesso non serve a nulla perche' il
            # listing muore con un ValueError. Fuori dalla root mostriamo
            # il percorso per esteso, che e' anche l'unica forma che
            # l'agente puo' riaprire.
            # as_posix(): su Windows `str(Path)` usa la barra rovescia, e
            # l'elenco usciva con `[dir]  .github\workflows/` — due
            # separatori nella stessa riga, contro il `a/b/c` che usano
            # find_files, search_text e read_file. Un percorso si scrive
            # in un modo solo, o il modello lo ricopia sbagliato.
            try:
                rel = x.relative_to(base).as_posix()
            except ValueError:
                # Fuori dalla root il percorso si mostra per esteso, nel
                # formato del sistema: e' quello che l'utente riconosce.
                rel = str(x)
            if x.is_dir():
                out.append(f"[dir]  {rel}/  ({_conta(x)} elementi)")
            else:
                out.append(f"[file] {rel}  ({x.stat().st_size} byte)")
        if not out and pattern:
            return f"NESSUN ELEMENTO '{pattern}' in {path}"
        # Il taglio si dice. Un elenco che si ferma a 300 voci senza una
        # riga che lo dichiari sembra completo, e il modello conclude che
        # il file che cercava non c'e': e' la stessa bugia di un output di
        # shell tagliato, con lo stesso costo.
        voci = out[:max_items]
        testo = "\n".join(voci) or "(vuota)"
        if len(out) > len(voci):
            testo += (f"\n... [{len(out) - len(voci)} voci in piu' non "
                      f"mostrate: alza max_items o filtra con pattern]")
        return testo

    return Tool(
        name="list_dir",
        description=(
            "Lists the content of one directory with sizes. To find files "
            "by name anywhere in the tree use find_files instead."
        ),
        schema={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": (
                        "Directory, default '.'. It may be ABSOLUTE: outside "
                        "the root the user is asked for permission."
                    ),
                    "default": ".",
                },
                "max_items": {
                    "type": "integer",
                    "description": "Maximum entries to list (default 300).",
                    "default": 300,
                },
                "pattern": {
                    "type": "string",
                    "description": "Filter by name with a glob, e.g. '*.py'. Empty = everything.",
                    "default": "",
                },
            },
        },
        usa_safe_path=True,
        handler=handler,
    )
