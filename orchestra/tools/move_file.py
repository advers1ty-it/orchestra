"""Tool move_file: spostare o rinominare un file o una cartella.

Perché esiste
-------------
Per rinominare `vecchio.py` in `nuovo.py` l'agente doveva passare da
`run_shell` (`mv` su Linux, `move` su Windows: due sintassi diverse, e
il comando che funziona nella testa del modello non sempre è quello che
funziona qui). Oppure riscrivere il file con `write_file` e... il
vecchio restava lì, perché non esisteva un modo per toglierlo.

`move_file` fa una cosa sola, con due percorsi espliciti: `path` (cosa
sposto) e `destinazione` (dove finisce). Rinominare è uno spostamento
nella stessa cartella. Il resto — i permessi, il confine della root, il
checkpoint — è quello degli altri tool di scrittura.

I nomi dei parametri sono quelli del registro: `path` è il file su cui
si lavora in read_file, write_file, edit_file, list_dir, find_files,
search_text; il secondo si chiama per il suo ruolo (`destinazione` qui,
`altro` in compare_files).

Cosa non fa: spostare un file DENTRO una cartella esistente scrivendo
solo la cartella. `destinazione` è sempre il percorso finale:
`shutil.move` in quel caso sarebbe comodo ma ambiguo (una cartella con
lo stesso nome del file cambierebbe il risultato), e un tool che
indovina dove mettere le cose è un tool che sbaglia in silenzio.
"""

from __future__ import annotations

import shutil

from ..types import Tool
from ._guard import _root, _safe_path


def _registra(p, azione: str) -> None:
    """Segna il file come toccato nel progetto attivo (silenzioso)."""
    try:
        from .. import progetti as _pr
        try:
            rel = p.relative_to(_root()).as_posix()
        except Exception:  # noqa: BLE001
            rel = str(p)
        _pr.registra_file(_pr._root_progetto(), rel, azione)
    except Exception:  # noqa: BLE001
        pass


def _checkpoint(p, azione: str) -> None:
    """Salva com'era `p` prima di toccarlo; un errore qui non ferma tutto."""
    try:
        from ..checkpoint import registra

        registra(p, _root(), azione)
    except Exception:  # noqa: BLE001
        pass


def tool_move_file() -> Tool:
    def handler(path: str = "", destinazione: str = "",
                sovrascrivi: bool = False) -> str:
        path = str(path or "").strip()
        destinazione = str(destinazione or "").strip()
        if not path or not destinazione:
            return ("ERRORE: servono `path` (cosa sposto) e "
                    "`destinazione` (dove finisce: il percorso completo, "
                    "non la cartella).")
        try:
            src = _safe_path(path, "spostare")
            dst = _safe_path(destinazione, "spostare")
        except (ValueError, PermissionError) as e:
            return f"ERRORE: {e}"
        if not src.exists():
            return f"NON ESISTE: {path}"
        if src == dst:
            return ("ERRORE: `path` e `destinazione` sono lo stesso "
                    "percorso. Per rinominare, cambia il nome in "
                    "`destinazione`.")
        esisteva = dst.exists()
        if esisteva:
            if dst.is_dir():
                return (f"ERRORE: `destinazione` ({destinazione}) è una "
                        f"directory: indica il percorso finale, per "
                        f"esempio '{destinazione}/{src.name}'.")
            if not sovrascrivi:
                return (f"ERRORE: {destinazione} esiste già. Scegli un "
                        f"altro nome, oppure passa sovrascrivi=true per "
                        f"sostituirlo (quello attuale viene salvato in un "
                        f"checkpoint).")
        # Checkpoint PRIMA del movimento: dopo, il vecchio contenuto non
        # esiste più da nessuna parte. Due voci, così l'undo rimette il
        # file dov'era e toglie la copia dalla destinazione.
        _checkpoint(src, "spostamento")
        _checkpoint(dst, "spostamento")
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
        except OSError as e:
            return (f"ERRORE: spostamento fallito: {path} -> "
                    f"{destinazione}: {e}")
        _registra(dst, "spostato")
        verbo = "Rinominato" if src.parent == dst.parent else "Spostato"
        extra = " (sovrascritto)" if esisteva else ""
        return f"{verbo}: {path} -> {destinazione}{extra}"

    return Tool(
        name="move_file",
        description=(
            "Moves or renames a file or a folder. `path` is what to move, "
            "`destinazione` the final path, not the folder to move into: to "
            "put 'report.txt' inside 'doc/' write "
            "destinazione='doc/report.txt'. Missing parent folders are "
            "created. Refuses to overwrite an existing destination unless "
            "sovrascrivi=true. Same path rules as the other file tools: a "
            "path outside the root asks the user for permission."
        ),
        schema={
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "Path to move or rename (relative "
                                        "to the project root, or absolute)."},
                "destinazione": {"type": "string",
                                 "description": "Final path, e.g. "
                                                "'doc/report.txt'. For a "
                                                "rename, same folder with a "
                                                "new name."},
                "sovrascrivi": {
                    "type": "boolean",
                    "description": ("Overwrite the destination if it exists "
                                    "(default false)."),
                    "default": False,
                },
            },
            "required": ["path", "destinazione"],
        },
        usa_safe_path=True,
        handler=handler,
    )
