"""Tool delete_file: cancellare un file o una cartella.

Perché esiste
-------------
Non c'era modo di togliere un file. `write_file` svuota, non cancella;
`pulizia` rimuove solo i temporanei che ha creato l'agente; per il resto
si finiva in `run_shell` con `rm` o `del` — che su Windows non esiste
(`del` è un comando della shell, non un programma) e che comunque
chiede il permesso ogni volta.

Qui la cancellazione chiede lo stesso permesso degli altri tool (la
root è il confine) e in più:
- un file cancellato passa dal checkpoint: l'undo lo rimette dov'era;
- una cartella NON si cancella per sbaglio: serve `ricorsivo=true`, e
  il messaggio dice quanti elementi contiene;
- la cartella di lavoro e i suoi antenati non si toccano, qualunque
  cosa dica il percorso.

La cancellazione ricorsiva di una cartella non è annullabile: il
checkpoint copia file, non alberi. Meglio dirlo qui che far credere a
un undo che non c'è.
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


def tool_delete_file() -> Tool:
    def handler(path: str = "", ricorsivo: bool = False) -> str:
        path = str(path or "").strip()
        if not path:
            return "ERRORE: serve `path` (cosa cancello)."
        try:
            p = _safe_path(path, "cancellare")
        except (ValueError, PermissionError) as e:
            return f"ERRORE: {e}"
        if not p.exists():
            return f"NON ESISTE: {path}"
        root = _root().resolve()
        if p == root:
            return "ERRORE: non cancello la cartella di lavoro."
        if p in root.parents:
            return ("ERRORE: non cancello una cartella che contiene la "
                    "cartella di lavoro.")
        if p.is_dir():
            try:
                elementi = sum(1 for _ in p.rglob("*"))
            except OSError:
                elementi = 0
            if not ricorsivo:
                return (f"ERRORE: {path} è una directory ({elementi} "
                        f"elementi). Passa ricorsivo=true per cancellarla "
                        f"con tutto il contenuto.")
            try:
                shutil.rmtree(p)
            except OSError as e:
                return f"ERRORE: cancellazione fallita: {path}: {e}"
            _registra(p, "cancellato")
            return f"Cancellata: {path} ({elementi} elementi)"
        try:
            from ..checkpoint import registra as _ck

            _ck(p, root, "cancellazione")
        except Exception:  # noqa: BLE001
            pass
        try:
            p.unlink()
        except OSError as e:
            return f"ERRORE: cancellazione fallita: {path}: {e}"
        _registra(p, "cancellato")
        return f"Cancellato: {path}"

    return Tool(
        name="delete_file",
        description=(
            "Deletes a file, or a folder with ricorsivo=true. A deleted file "
            "goes through the checkpoint (undo can bring it back); deleting "
            "a folder recursively cannot be undone. Refuses to delete the "
            "working folder or a folder that contains it. Same path rules as "
            "the other file tools: a path outside the root asks the user for "
            "permission. To remove temporary files the agent created, use "
            "pulizia instead."
        ),
        schema={
            "type": "object",
            "properties": {
                "path": {"type": "string",
                         "description": "File or directory to delete "
                                        "(relative to the project root, or "
                                        "absolute)."},
                "ricorsivo": {
                    "type": "boolean",
                    "description": ("Delete a non-empty directory with all "
                                    "its content (default false)."),
                    "default": False,
                },
            },
            "required": ["path"],
        },
        usa_safe_path=True,
        handler=handler,
    )
