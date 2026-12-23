"""Tool pulizia: elencare e cancellare i file temporanei dell'agente."""

from __future__ import annotations

from typing import Any

from .. import pulizia as _pul
from ..types import Tool
from ._guard import _root


def tool_pulizia() -> Tool:
    def handler(azione: str = "elenca", giorni: int = _pul.GIORNI_PREDEFINITI,
                tipo: str = "tutti", estensioni: Any = "",
                cartella: str = "", ricorsivo: bool = False,
                file: Any = None, conferma: bool = False) -> str:
        az = str(azione or "elenca").strip().lower()
        if az not in ("elenca", "pulisci"):
            return ("ERRORE: azione non valida. Usa `elenca` per vedere i "
                    "candidati o `pulisci` con conferma=true per cancellarli.")
        try:
            giorni_int = int(giorni)
        except (TypeError, ValueError):
            return "ERRORE: giorni deve essere un numero intero."
        if giorni_int < 0:
            return "ERRORE: giorni non puo' essere negativo."

        elenco_file: list[str] = []
        if file:
            if isinstance(file, str):
                elenco_file = [file]
            elif isinstance(file, (list, tuple)):
                elenco_file = [str(x) for x in file]
            else:
                return "ERRORE: file deve essere un elenco di percorsi."

        radice = _root()
        applica = az == "pulisci" and bool(conferma)
        try:
            esito = _pul.pulisci(
                radice, giorni=giorni_int, tipo=tipo,
                estensioni=estensioni, cartella=cartella,
                ricorsivo=bool(ricorsivo), file=elenco_file or None,
                applica=applica)
        except (ValueError, OSError) as e:
            return f"ERRORE: {e}"
        testo = _pul.formatta_esito(esito, radice)
        if az == "pulisci" and not applica:
            testo += ("\nPer cancellare davvero richiama il tool con "
                      "azione=\"pulisci\" e conferma=true.")
        return testo

    return Tool(
        name="pulizia",
        description=(
            "Lists or removes temporary files the agent left behind: "
            "screenshots, downloads, generated test files. azione='elenca' "
            "previews; azione='pulisci' deletes only with conferma=true. "
            "Default: the agent's registry and temp folder, files older "
            "than giorni (7). With estensioni (e.g. \"png,jpg,pdf\") it "
            "also scans the working directory; cartella and ricorsivo "
            "narrow or widen that scan. Never deletes secrets or the app's "
            "own files."
        ),
        schema={
            "type": "object",
            "properties": {
                "azione": {
                    "type": "string",
                    "enum": ["elenca", "pulisci"],
                    "description": "elenca (preview) or pulisci (delete).",
                },
                "giorni": {
                    "type": "integer",
                    "description": "Minimum age in days (default 7; 0 = all).",
                },
                "tipo": {
                    "type": "string",
                    "description": (
                        "File types: tutti (default) or a comma list of "
                        "creato, scaricato, screenshot, temporaneo."
                    ),
                },
                "estensioni": {
                    "type": "string",
                    "description": (
                        "Optional comma-separated extensions (e.g. "
                        "\"png,jpg,pdf\") for old files not in the registry."
                    ),
                },
                "cartella": {
                    "type": "string",
                    "description": (
                        "Subfolder to scan (default the working directory)."
                    ),
                },
                "ricorsivo": {
                    "type": "boolean",
                    "description": "Scan subfolders too (default false).",
                },
                "file": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Explicit paths to clean, relative to the working "
                        "directory."
                    ),
                },
                "conferma": {
                    "type": "boolean",
                    "description": (
                        "Must be true to delete with azione='pulisci'."
                    ),
                },
            },
            "required": [],
        },
        handler=handler,
    )
