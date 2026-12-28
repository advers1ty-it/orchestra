"""Automazione del computer su Windows e Linux.

Su Windows non richiede dipendenze: usa PowerShell + System.Drawing e
System.Windows.Forms. Su Linux usa, se presenti, `xdotool` per mouse,
rotella, tastiera e finestre, `xclip` o `xsel` per gli appunti, e
`grim`/`gnome-screenshot`/`scrot`/ImageMagick per lo schermo. Sono
opzionali: se mancano, il tool dice quale comando installare invece di far
finta che l'operazione sia riuscita.

Oltre a click, testo e apertura di programmi, i tool coprono la rotella,
le scorciatoie da tastiera e la finestra attiva. Ogni azione che tocca il
sistema passa da `_consento`: senza permesso non parte, come per click e
tastiera.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from ..types import Tool

LINUX = sys.platform.startswith("linux")


def _comando_linux(nome: str) -> str:
    return shutil.which(nome) or ""


def _messaggio_linux(manca: str) -> str:
    return (f"Automazione del computer non disponibile: manca {manca}. "
            "Su Linux servono xdotool (X11) per mouse, tastiera e finestre, "
            "xclip o xsel per gli appunti, e uno tra grim, gnome-screenshot, "
            "scrot o ImageMagick per lo schermo.")


def _run_linux(argv: list[str], timeout: int = 30,
               input_testo: str | None = None,
               strip_output: bool = True) -> tuple[int, str, str]:
    try:
        r = subprocess.run(
            argv, input=input_testo, text=True, capture_output=True,
            timeout=timeout, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return 1, "", f"programma non trovato: {argv[0]}"
    except subprocess.TimeoutExpired:
        return 1, "", f"timeout {timeout}s"
    except Exception as e:  # noqa: BLE001
        return 1, "", f"{type(e).__name__}: {e}"
    out = r.stdout or ""
    return (r.returncode, out.strip() if strip_output else out,
            (r.stderr or "").strip())


def _consento(azione: str, dettagli: str) -> bool:
    """Chiede il permesso dove c'e' qualcuno; altrimenti nega.

    Negare senza canale e' il default sicuro: nessun automatismo da tastiera
    o click su un sistema senza un utente che ha visto la finestra.
    """
    # `_gate` sta in `._guard`, non in `orchestra.tools`: importarlo da li'
    # sollevava ImportError, l'except lo leggeva come "nessun gate" e il
    # gate della web UI non veniva mai consultato. Ogni azione finiva
    # negata con "abilita ORCHESTRA_COMPUTER_USE=1" e la domanda
    # all'utente non partiva mai.
    try:
        from ._guard import _gate
        gate = _gate()
    except Exception:  # noqa: BLE001
        gate = None
    if gate is None:
        return _da_env()
    try:
        return bool(gate.chiedi_all_utente("computer", azione, dettagli))
    except Exception:  # noqa: BLE001
        return False


def _da_env() -> bool:
    """Il consenso senza gate (CLI, benchmark): solo la variabile.

    Si guarda anche il .env dell'istanza: e' li' che l'utente la scrive,
    e os.environ da solo non lo legge.
    """
    valore = os.environ.get("ORCHESTRA_COMPUTER_USE", "")
    if not valore.strip():
        try:
            from ..percorsi import percorso_env
            from ..providers import load_env
            valore = load_env(percorso_env()).get("ORCHESTRA_COMPUTER_USE", "")
        except Exception:  # noqa: BLE001  # .env assente o illeggibile: resta negato
            valore = ""
    return valore.strip().lower() in {"1", "true", "yes", "si"}


# Il messaggio comune quando un'azione desktop viene negata. Dice il nome
# giusto della variabile (chi scrive `computer_use=1` nel .env non viene
# letto) e, per la web UI, dove sta il permesso: il pannello Permessi.
_NEGATO_HINT = (
    "Nella web UI il permesso passa dal pannello Permessi "
    "(Strumenti > Sistema > Permessi); da riga di comando serve "
    "ORCHESTRA_COMPUTER_USE=1 nel .env dell'istanza "
    "(il nome e' tutto maiuscolo con il prefisso ORCHESTRA_: "
    "computer_use=1 non viene letto)."
)


def _powershell(exe: str = 'powershell.exe') -> str | None:
    return shutil.which(exe) or shutil.which('powershell')


def _run_pw(script: str, timeout: int = 30) -> tuple[int, str, str]:
    ps = _powershell()
    if not ps:
        return 1, "", "PowerShell non trovato"
    try:
        r = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-Command", script],
            text=True, capture_output=True, timeout=timeout,
            encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return 1, "", f"timeout {timeout}s"
    except Exception as e:  # noqa: BLE001
        return 1, "", f"{type(e).__name__}: {e}"
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def _scratch_path(name: str) -> Path:
    """Screenshot e catture stanno nella cartella temporanea dell'istanza.

    Prima finivano nella cartella di lavoro: dopo qualche settimana la
    radice del progetto era piena di schermo.png, finestra.png e simili.
    La cartella temporanea viene pulita da sola all'avvio del server.
    """
    from .. import pulizia

    return pulizia.percorso_temporaneo(name)


def _cattura_linux(comandi: tuple[tuple[str, list[str]], ...], out: Path,
                   manca: str) -> None:
    for nome, argv in comandi:
        if not _comando_linux(nome):
            continue
        rc, testo, err = _run_linux(argv)
        if rc == 0 and out.exists():
            return
        if err or testo:
            raise RuntimeError(err or testo)
    raise RuntimeError(_messaggio_linux(manca))


def _cattura_schermo_linux(out: Path) -> None:
    _cattura_linux((
        ("grim", ["grim", str(out)]),
        ("gnome-screenshot", ["gnome-screenshot", "-f", str(out)]),
        ("scrot", ["scrot", "-o", str(out)]),
        ("import", ["import", "-window", "root", str(out)]),
    ), out, "uno strumento per lo screenshot")


def _cattura_schermo_windows(out: Path) -> str:
    out_s = str(out).replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        "$img=New-Object System.Drawing.Bitmap($b.Width,$b.Height); "
        "$g=[System.Drawing.Graphics]::FromImage($img); "
        "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); "
        "$img.Save('%s', [System.Drawing.Imaging.ImageFormat]::Png); "
        "$g.Dispose(); $img.Dispose(); "
        "Write-Output ($b.Width.ToString()+'x'+$b.Height.ToString())"
    ) % out_s
    rc, out_txt, err = _run_pw(script)
    if rc != 0 or err or not out.exists():
        raise RuntimeError(err or out_txt or "motivo sconosciuto")
    return out_txt


def tool_computer_screenshot() -> Tool:
    def handler(nome_file: str = "") -> str:
        if not nome_file:
            nome_file = "schermo.png"
        if not str(nome_file).lower().endswith((".png", ".jpg", ".jpeg")):
            nome_file += ".png"
        out = _scratch_path(nome_file)
        os.makedirs(out.parent, exist_ok=True)
        try:
            if LINUX:
                _cattura_schermo_linux(out)
            else:
                out_txt = _cattura_schermo_windows(out)
        except RuntimeError as e:
            msg = str(e)
            if msg.startswith("Automazione del computer non disponibile"):
                return msg
            return f"Screenshot fallito: {msg}"
        if LINUX:
            return (f"Screenshot salvato: {out} "
                    f"({out.stat().st_size} byte)")
        return (f"Screenshot salvato: {out} ({out_txt}, "
                f"{out.stat().st_size} byte)")

    return Tool(
        name="computer_screenshot",
        description=(
            "Captures the main screen to a PNG file. Use it only to check "
            "how something looks, or when the text cannot be read any "
            "other way."
        ),
        schema={"type": "object",
                "properties": {"nome_file": {
                    "type": "string",
                    "description": "PNG file name to create (optional)."}},
                "required": []},
        handler=handler,
    )


# ---------------------------------------------------------------------------
# Screenshot di una regione
# ---------------------------------------------------------------------------

def _cattura_regione_windows(x: int, y: int, larghezza: int, altezza: int,
                            out: Path) -> None:
    out_s = str(out).replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        f"if ({x} -lt 0 -or {y} -lt 0 -or ({x}+{larghezza}) -gt $b.Width -or "
        f"({y}+{altezza}) -gt $b.Height) {{ throw 'regione fuori dallo schermo' }}; "
        f"$img=New-Object System.Drawing.Bitmap({larghezza},{altezza}); "
        "$g=[System.Drawing.Graphics]::FromImage($img); "
        f"$g.CopyFromScreen({x},{y},0,0,$img.Size); "
        f"$img.Save('{out_s}', [System.Drawing.Imaging.ImageFormat]::Png); "
        "$g.Dispose(); $img.Dispose(); "
        f"Write-Output '{larghezza}x{altezza}'"
    )
    rc, out_txt, err = _run_pw(script)
    if rc != 0 or err or not out.exists() or out.stat().st_size == 0:
        raise RuntimeError(err or out_txt or "cattura regione fallita")


def _dimensioni_schermo_linux() -> tuple[int, int] | None:
    """Dimensioni dello schermo X11, se xdotool e' disponibile."""
    xdotool = _comando_linux("xdotool")
    if not xdotool:
        return None
    rc, testo, _ = _run_linux([xdotool, "getdisplaygeometry"])
    if rc != 0:
        return None
    parti = testo.split()
    if len(parti) < 2:
        return None
    try:
        larghezza, altezza = int(parti[0]), int(parti[1])
    except (TypeError, ValueError):
        return None
    if larghezza <= 0 or altezza <= 0:
        return None
    return larghezza, altezza


def _cattura_regione_linux(x: int, y: int, larghezza: int, altezza: int,
                           out: Path) -> None:
    limiti = _dimensioni_schermo_linux()
    if limiti is not None:
        schermo_w, schermo_h = limiti
        if x + larghezza > schermo_w or y + altezza > schermo_h:
            raise RuntimeError("regione fuori dallo schermo")
    _cattura_linux((
        ("grim", ["grim", "-g", f"{x},{y} {larghezza}x{altezza}",
                   str(out)]),
        ("scrot", ["scrot", "-o", "-a",
                   f"{x},{y},{larghezza},{altezza}", str(out)]),
    ), out, "uno tra grim o scrot per lo screenshot di una regione")


def tool_computer_screenshot_region() -> Tool:
    def handler(x: int, y: int, larghezza: int, altezza: int,
                nome_file: str = "") -> str:
        try:
            x = int(x); y = int(y)
            larghezza = int(larghezza); altezza = int(altezza)
        except (TypeError, ValueError):
            return "ERRORE: x, y, larghezza e altezza devono essere interi."
        if x < 0 or y < 0:
            return "ERRORE: x e y devono essere maggiori o uguali a zero."
        if larghezza <= 0 or altezza <= 0:
            return "ERRORE: larghezza e altezza devono essere positive."
        nome = str(nome_file or "regione.png").strip() or "regione.png"
        if not nome.lower().endswith(".png"):
            nome += ".png"
        if not _consento("computer_screenshot_region",
                         f"catturare la regione {larghezza}x{altezza} "
                         f"in ({x},{y})"):
            return _negato("screenshot regione")
        try:
            out = _scratch_path(nome)
            os.makedirs(out.parent, exist_ok=True)
            if LINUX:
                _cattura_regione_linux(x, y, larghezza, altezza, out)
            else:
                _cattura_regione_windows(x, y, larghezza, altezza, out)
            if not out.exists() or out.stat().st_size == 0:
                raise RuntimeError("file screenshot non creato")
            return (f"Screenshot regione salvato: {out} "
                    f"({out.stat().st_size} byte)")
        except Exception as e:  # noqa: BLE001 - un tool non fa cadere il turno
            return f"Screenshot regione fallito: {type(e).__name__}: {e}"

    return Tool(
        name="computer_screenshot_region",
        description=(
            "Captures only a screen region to a PNG file. Give absolute x and "
            "y coordinates plus width and height. It does not capture the "
            "rest of the screen. It asks for permission like the other "
            "desktop tools."
        ),
        schema={"type": "object", "properties": {
            "x": {"type": "integer",
                  "description": "Left X coordinate on the screen."},
            "y": {"type": "integer",
                  "description": "Top Y coordinate on the screen."},
            "larghezza": {"type": "integer",
                          "description": "Region width in pixels."},
            "altezza": {"type": "integer",
                        "description": "Region height in pixels."},
            "nome_file": {"type": "string",
                          "description": "PNG file name to create (optional)."}},
            "required": ["x", "y", "larghezza", "altezza"]},
        handler=handler,
    )


def _esc_type(s: str) -> str:
    """Escape per SendKeys: le parentesi/brace sono speciali."""
    # SendKeys richiede { } per i tasti speciali; le parentesi graffe
    # della stringa utente vanno raddoppiate.
    return s.replace("{", "{{").replace("}", "}}")


_PS_MOUSE_TYPES = r'''
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class CU {
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint dx, uint dy, uint dw, UIntPtr ex);
}
"@
'''


def tool_computer_click() -> Tool:
    def handler(x: int, y: int, bottone: str = "sinistro",
                doppio: bool = False) -> str:
        try:
            x = int(x); y = int(y)
        except (TypeError, ValueError):
            return "x e y devono essere interi"
        doppio = bool(doppio)
        azione = "doppio click" if doppio else "click"
        if not _consento("computer_click",
                         f"{azione} {bottone} in ({x},{y})"):
            return ("Azione negata: click su sistema non autorizzato. "
                    + _NEGATO_HINT)
        btn = "LEFT" if str(bottone).lower() in ("sinistro", "left",
                                                  "sx") else "RIGHT"
        if LINUX:
            xdotool = _comando_linux("xdotool")
            if not xdotool:
                return _messaggio_linux("xdotool")
            comando = [xdotool, "mousemove", str(x), str(y), "click"]
            if doppio:
                comando += ["--repeat", "2", "--delay", "100"]
            comando.append("1" if btn == "LEFT" else "3")
            rc, out_txt, err = _run_linux(comando)
            if rc != 0:
                return f"{azione} fallito: {err or out_txt}"
            return f"{azione} {btn.lower()} in ({x},{y}) eseguito"
        if btn == "LEFT":
            flag_down, flag_up = 2, 4
        else:
            flag_down, flag_up = 8, 16
        click_once = (
            f'[CU]::mouse_event({flag_down},{x},{y},0,[UIntPtr]::Zero); '
            f'[CU]::mouse_event({flag_up},{x},{y},0,[UIntPtr]::Zero); '
        )
        click_script = click_once
        if doppio:
            click_script = (click_once + "Start-Sleep -Milliseconds 100; "
                            + click_once)
        script = (
            _PS_MOUSE_TYPES
            + f'[CU]::SetCursorPos({x},{y}) | Out-Null; Start-Sleep -ms 100; '
            + click_script
            + '"click_ok"'
        )
        rc, out_txt, err = _run_pw(script)
        if rc != 0 or err:
            return f"{azione} fallito: {err or out_txt}"
        return f"{azione} {btn.lower()} in ({x},{y}) eseguito"

    return Tool(
        name="computer_click",
        description=(
            "Moves the cursor and clicks at absolute screen coordinates. "
            "Set the double-click flag for two clicks. Use it only when "
            "there is no other way: wrong coordinates can trigger actions "
            "nobody asked for."
        ),
        schema={"type": "object", "properties": {
            "x": {"type": "integer", "description": "X coordinate on the screen."},
            "y": {"type": "integer", "description": "Y coordinate on the screen."},
            "bottone": {"type": "string",
                        "description": "left (default) or right."},
            "doppio": {"type": "boolean",
                       "description": "True for a double click."}},
            "required": ["x", "y"]},
        handler=handler,
    )


def tool_computer_drag() -> Tool:
    def handler(x1: int, y1: int, x2: int, y2: int,
                bottone: str = "sinistro") -> str:
        try:
            x1 = int(x1); y1 = int(y1); x2 = int(x2); y2 = int(y2)
        except (TypeError, ValueError):
            return "x1, y1, x2 e y2 devono essere interi"
        btn = "LEFT" if str(bottone).lower() in ("sinistro", "left",
                                                  "sx") else "RIGHT"
        if not _consento(
                "computer_drag",
                f"trascinare {btn.lower()} da ({x1},{y1}) a ({x2},{y2})"):
            return _negato("trascinamento")
        if LINUX:
            xdotool = _comando_linux("xdotool")
            if not xdotool:
                return _messaggio_linux("xdotool")
            pulsante = "1" if btn == "LEFT" else "3"
            rc, out_txt, err = _run_linux([
                xdotool, "mousemove", str(x1), str(y1),
                "mousedown", pulsante,
                "mousemove", "--sync", str(x2), str(y2),
                "mouseup", pulsante,
            ])
            if rc != 0:
                return f"trascinamento fallito: {err or out_txt}"
            return (f"trascinamento {btn.lower()} da ({x1},{y1}) "
                    f"a ({x2},{y2}) eseguito")
        if btn == "LEFT":
            flag_down, flag_up = 2, 4
        else:
            flag_down, flag_up = 8, 16
        passi = 5
        movimento = "".join(
            f"[CU]::SetCursorPos({x1 + (x2 - x1) * i // passi},"
            f"{y1 + (y2 - y1) * i // passi}) | Out-Null; "
            "Start-Sleep -Milliseconds 30; "
            for i in range(1, passi + 1)
        )
        script = (
            _PS_MOUSE_TYPES
            + f'[CU]::SetCursorPos({x1},{y1}) | Out-Null; '
            + 'Start-Sleep -Milliseconds 100; '
            + f'[CU]::mouse_event({flag_down},{x1},{y1},0,[UIntPtr]::Zero); '
            + 'Start-Sleep -Milliseconds 100; '
            + movimento
            + f'[CU]::mouse_event({flag_up},{x2},{y2},0,[UIntPtr]::Zero); '
            + '"drag_ok"'
        )
        rc, out_txt, err = _run_pw(script)
        if rc != 0 or err:
            return f"trascinamento fallito: {err or out_txt}"
        return (f"trascinamento {btn.lower()} da ({x1},{y1}) "
                f"a ({x2},{y2}) eseguito")

    return Tool(
        name="computer_drag",
        description=(
            "Drags the mouse from one absolute screen point to another. "
            "Use it only when there is no other way: wrong coordinates can "
            "move or drop something nobody asked for. It asks for "
            "permission like the other desktop tools."
        ),
        schema={"type": "object", "properties": {
            "x1": {"type": "integer", "description": "Start X coordinate."},
            "y1": {"type": "integer", "description": "Start Y coordinate."},
            "x2": {"type": "integer", "description": "End X coordinate."},
            "y2": {"type": "integer", "description": "End Y coordinate."},
            "bottone": {"type": "string",
                        "description": "left (default) or right."}},
            "required": ["x1", "y1", "x2", "y2"]},
        handler=handler,
    )


def tool_computer_type() -> Tool:
    def handler(testo: str = "") -> str:
        t = testo if isinstance(testo, str) else str(testo or "")
        if not t:
            return "serve testo da scrivere"
        if not _consento("computer_type", f"scrivere {len(t)} caratteri"):
            return ("Azione negata: scrittura su sistema non autorizzata. "
                    + _NEGATO_HINT)
        if LINUX:
            xdotool = _comando_linux("xdotool")
            if not xdotool:
                return _messaggio_linux("xdotool")
            # `--` separa le opzioni dal testo: una frase che inizia con
            # '-' non deve diventare un'opzione di xdotool.
            rc, out_txt, err = _run_linux([
                xdotool, "type", "--clearmodifiers", "--delay", "1",
                "--", t])
            if rc != 0:
                return f"scrittura fallita: {err or out_txt}"
            return f"scritti {len(t)} caratteri"
        # non inviamo caratteri che SendKeys interpreta come sequenze per il
        # controllo (es. +, ^, %): li mettiamo letterali via @{} non e'
        # supportato, quindi li escapovamo come testo; SendKeys tratta %+^
        # come modificatori solo se li si passa singoli, nel testo normale
        # non servono caratteri speciali ulteriori.
        safe = _esc_type(t)
        cmd = ("Add-Type -AssemblyName System.Windows.Forms; "
               f"[System.Windows.Forms.SendKeys]::SendWait('{safe}')")
        # SendKeys non tollera apostrofo singolo; lo gestiamo aparte.
        if "'" in safe:
            # usa il modulo alternative: salvato nel clipboard, poi Ctrl+V
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$c=Get-Clipboard -Raw; Set-Clipboard -Value '%s'; "
                "[System.Windows.Forms.SendKeys]::SendWait('^v'); "
                "Set-Clipboard -Value $c"
            ) % safe.replace("'", "''")
            rc, out, err = _run_pw(ps)
        else:
            rc, out, err = _run_pw(cmd)
        if rc != 0 or err:
            return f"scrittura fallita: {err or out}"
        return f"scritti {len(t)} caratteri"

    return Tool(
        name="computer_type",
        description=(
            "Types text as if from the keyboard (SendKeys) into the active "
            "window. Use it only after the field has focus."
        ),
        schema={"type": "object", "properties": {
            "testo": {"type": "string", "description": "Text to type."}},
            "required": ["testo"]},
        handler=handler,
    )


def tool_computer_open() -> Tool:
    def handler(app: str = "") -> str:
        a = (app or "").strip()
        if not a:
            return "serve nome/programma o varle"
        if not _consento("computer_open", f"avviare app: {a}"):
            return ("Azione negata: apertura sistema non autorizzata. "
                    + _NEGATO_HINT)
        if LINUX:
            if _comando_linux(a) or (os.path.isfile(a) and os.access(a, os.X_OK)):
                try:
                    proc = subprocess.Popen([a], start_new_session=True)
                    return f"processo avviato: {proc.pid}"
                except Exception as e:  # noqa: BLE001
                    return f"apertura fallita: {type(e).__name__}: {e}"
            if _comando_linux("xdg-open"):
                rc, out_txt, err = _run_linux(["xdg-open", a])
                if rc != 0:
                    return f"apertura fallita: {err or out_txt}"
                return "aperto con xdg-open"
            return _messaggio_linux("xdg-open")
        escaped = a.replace("'", "''")
        script = f"Start-Process '{escaped}' -PassThru | Select-Object -ExpandProperty Id"
        rc, out_txt, err = _run_pw(script)
        if rc != 0 or err:
            return f"apertura fallita: {err or out_txt}"
        return f"processo avviato: {out_txt}" if out_txt else "processo avviato"

    return Tool(
        name="computer_open",
        description=(
            "Opens a program or a local site through the system. Use known "
            "names (notepad, calc) or a path/URL the system understands."
        ),
        schema={"type": "object", "properties": {
            "app": {"type": "string",
                    "description": "Name or path to open."}},
                "required": ["app"]},
        handler=handler,
    )


def _negato(azione: str) -> str:
    return f"Azione negata: {azione} non autorizzata. " + _NEGATO_HINT


def _pulisci(testo: Any) -> str:
    """Titoli e nomi su una riga sola: un titolo con \\n rompe l'elenco."""
    return " ".join(str(testo or "").split())


# ---------------------------------------------------------------------------
# Rotella del mouse
# ---------------------------------------------------------------------------

_PS_INPUT = r'''
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class OrchestraInput {
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint flags, uint dx, uint dy, int data, UIntPtr extra);
}
"@
'''


def _scroll_windows(direzione: str, quantita: int,
                    x: int | None, y: int | None) -> None:
    verticale = direzione in ("su", "giu")
    flag = "0x0800" if verticale else "0x01000"
    segno = 1 if direzione in ("su", "destra") else -1
    delta = segno * 120 * quantita
    posizione = ""
    if x is not None and y is not None:
        posizione = (f"[OrchestraInput]::SetCursorPos({x},{y}) | Out-Null; "
                     "Start-Sleep -Milliseconds 100; ")
    script = (_PS_INPUT + posizione
              + f"[OrchestraInput]::mouse_event({flag}, 0, 0, {delta}, "
                "[UIntPtr]::Zero); 'scroll_ok'")
    rc, out, err = _run_pw(script)
    if rc != 0 or err:
        raise RuntimeError(err or out or "PowerShell non ha eseguito lo scroll")


def _scroll_linux(direzione: str, quantita: int,
                  x: int | None, y: int | None) -> None:
    xdotool = _comando_linux("xdotool")
    if not xdotool:
        raise RuntimeError(_messaggio_linux("xdotool"))
    if x is not None and y is not None:
        rc, out, err = _run_linux([xdotool, "mousemove", str(x), str(y)])
        if rc != 0:
            raise RuntimeError(err or out or "mousemove fallito")
    pulsante = {"su": "4", "giu": "5", "sinistra": "6", "destra": "7"}[direzione]
    rc, out, err = _run_linux([
        xdotool, "click", "--repeat", str(quantita), "--delay", "20", pulsante,
    ])
    if rc != 0:
        raise RuntimeError(err or out or "scroll fallito")


def tool_computer_scroll() -> Tool:
    def handler(direzione: str = "giu", quantita: int = 3,
                x: int | None = None, y: int | None = None) -> str:
        d = str(direzione or "").strip().lower()
        d = {"down": "giu", "up": "su", "left": "sinistra",
             "right": "destra"}.get(d, d)
        if d not in ("su", "giu", "sinistra", "destra"):
            return ("ERRORE: direzione non valida. Usa su, giu, sinistra "
                    "o destra.")
        try:
            q = int(quantita)
        except (TypeError, ValueError):
            return "ERRORE: quantita deve essere un intero."
        if not 1 <= q <= 20:
            return "ERRORE: quantita deve stare fra 1 e 20."
        if (x is None) != (y is None):
            return "ERRORE: x e y vanno dati insieme, oppure nessuno dei due."
        if x is not None:
            try:
                x = int(x)
                y = int(y)
            except (TypeError, ValueError):
                return "ERRORE: x e y devono essere interi."
        dettaglio = f"scorrere {d} di {q} scatti"
        if x is not None:
            dettaglio += f" in ({x},{y})"
        if not _consento("computer_scroll", dettaglio):
            return _negato("scroll")
        try:
            if LINUX:
                _scroll_linux(d, q, x, y)
            else:
                _scroll_windows(d, q, x, y)
        except Exception as e:  # noqa: BLE001 - un tool non fa cadere il turno
            return f"ERRORE: {type(e).__name__}: {e}"
        return f"scroll {d} di {q} scatti eseguito" + (
            f" in ({x},{y})" if x is not None else "")

    return Tool(
        name="computer_scroll",
        description=(
            "Scrolls the mouse wheel at the current pointer position, or at "
            "the given screen coordinates. Use it to move inside a page or "
            "a list without clicking. It asks for permission like the other "
            "desktop tools."
        ),
        schema={"type": "object", "properties": {
            "direzione": {"type": "string",
                          "description": "up, down, left or right (Italian names are accepted too)."},
            "quantita": {"type": "integer",
                         "description": "Number of wheel steps, 1-20. Default 3."},
            "x": {"type": "integer",
                  "description": "Optional X coordinate; give it together with y."},
            "y": {"type": "integer",
                  "description": "Optional Y coordinate; give it together with x."}},
            "required": []},
        handler=handler,
    )


# ---------------------------------------------------------------------------
# Scorciatoie da tastiera
# ---------------------------------------------------------------------------

_MODS = {
    "ctrl": "ctrl", "control": "ctrl",
    "alt": "alt",
    "shift": "shift",
    "win": "win", "super": "win", "meta": "win", "cmd": "win",
}

_KEYS = {
    "enter": "enter", "return": "enter",
    "tab": "tab",
    "esc": "esc", "escape": "esc",
    "space": "space",
    "backspace": "backspace", "back": "backspace",
    "delete": "delete", "del": "delete",
    "insert": "insert", "ins": "insert",
    "home": "home", "end": "end",
    "pageup": "pageup", "pgup": "pageup",
    "pagedown": "pagedown", "pgdn": "pagedown",
    "up": "up", "arrowup": "up",
    "down": "down", "arrowdown": "down",
    "left": "left", "arrowleft": "left",
    "right": "right", "arrowright": "right",
}
for _lettera in "abcdefghijklmnopqrstuvwxyz0123456789":
    _KEYS[_lettera] = _lettera
for _numero in range(1, 13):
    _KEYS[f"f{_numero}"] = f"f{_numero}"
del _lettera, _numero

_WIN_MOD = {"ctrl": "^", "alt": "%", "shift": "+", "win": "#"}
_WIN_KEY = {
    "enter": "{ENTER}", "tab": "{TAB}", "esc": "{ESC}",
    "space": " ", "backspace": "{BACKSPACE}", "delete": "{DELETE}",
    "insert": "{INSERT}", "home": "{HOME}", "end": "{END}",
    "pageup": "{PGUP}", "pagedown": "{PGDN}",
    "up": "{UP}", "down": "{DOWN}", "left": "{LEFT}", "right": "{RIGHT}",
}
for _numero in range(1, 13):
    _WIN_KEY[f"f{_numero}"] = f"{{F{_numero}}}"
del _numero

_LINUX_MOD = {"ctrl": "ctrl", "alt": "alt", "shift": "shift", "win": "super"}
_LINUX_KEY = {
    "enter": "Return", "tab": "Tab", "esc": "Escape",
    "space": "space", "backspace": "BackSpace", "delete": "Delete",
    "insert": "Insert", "home": "Home", "end": "End",
    "pageup": "Prior", "pagedown": "Next",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
}
for _numero in range(1, 13):
    _LINUX_KEY[f"f{_numero}"] = f"F{_numero}"
del _numero


def _parse_hotkey(tasti: Any) -> tuple[list[str], str, str]:
    """Divide 'ctrl+shift+t' in modificatori e tasto finale.

    Solo nomi noti: una stringa arbitraria non deve arrivare a SendKeys o a
    xdotool. Il tasto finale e' obbligatorio; i modificatori da soli non
    sono una scorciatoia.
    """
    grezzo = str(tasti or "").strip().lower()
    if not grezzo:
        return [], "", "serve una scorciatoia, per esempio ctrl+c"
    parti = [p.strip() for p in grezzo.split("+")]
    if any(not p for p in parti):
        return [], "", "scorciatoia non valida: controlla i '+'"
    mods: list[str] = []
    tasto = ""
    for parte in parti:
        if parte in _MODS:
            mod = _MODS[parte]
            if mod not in mods:
                mods.append(mod)
            continue
        if tasto:
            return [], "", "serve un solo tasto finale"
        tasto = _KEYS.get(parte, "")
        if not tasto:
            return [], "", f"tasto non riconosciuto: {parte}"
    if not tasto:
        return [], "", "serve un tasto finale, non solo modificatori"
    return mods, tasto, ""


def _hotkey_windows(mods: list[str], tasto: str) -> None:
    sequenza = "".join(_WIN_MOD[m] for m in mods) + _WIN_KEY.get(tasto, tasto)
    script = ("Add-Type -AssemblyName System.Windows.Forms; "
              f"[System.Windows.Forms.SendKeys]::SendWait('{sequenza}')")
    rc, out, err = _run_pw(script)
    if rc != 0 or err:
        raise RuntimeError(err or out or "PowerShell non ha premuto i tasti")


def _hotkey_linux(mods: list[str], tasto: str) -> None:
    xdotool = _comando_linux("xdotool")
    if not xdotool:
        raise RuntimeError(_messaggio_linux("xdotool"))
    sequenza = "+".join([_LINUX_MOD[m] for m in mods]
                        + [_LINUX_KEY.get(tasto, tasto)])
    rc, out, err = _run_linux([xdotool, "key", "--clearmodifiers", sequenza])
    if rc != 0:
        raise RuntimeError(err or out or "scorciatoia fallita")


def tool_computer_hotkey() -> Tool:
    def handler(tasti: str = "") -> str:
        mods, tasto, errore = _parse_hotkey(tasti)
        if errore:
            return f"ERRORE: {errore}"
        grezzo = str(tasti or "").strip()
        if not _consento("computer_hotkey", f"premere {grezzo}"):
            return _negato("scorciatoia")
        try:
            if LINUX:
                _hotkey_linux(mods, tasto)
            else:
                _hotkey_windows(mods, tasto)
        except Exception as e:  # noqa: BLE001 - un tool non fa cadere il turno
            return f"ERRORE: {type(e).__name__}: {e}"
        return f"scorciatoia {grezzo} eseguita"

    return Tool(
        name="computer_hotkey",
        description=(
            "Presses a keyboard shortcut in the active window, for example "
            "ctrl+c, alt+tab or ctrl+shift+t. It accepts letters, digits, "
            "F1-F12, enter, tab, esc, space, backspace, delete, insert, "
            "home, end, pageup, pagedown and the arrow keys. It asks for "
            "permission like the other desktop tools."
        ),
        schema={"type": "object", "properties": {
            "tasti": {"type": "string",
                      "description": "Shortcut with '+' between keys, e.g. ctrl+shift+t."}},
            "required": ["tasti"]},
        handler=handler,
    )


# ---------------------------------------------------------------------------
# Appunti
# ---------------------------------------------------------------------------

_CLIPBOARD_MARKER = "ORCHESTRA_CLIPBOARD_B64:"


def _clipboard_read_windows() -> str:
    script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$t = [System.Windows.Forms.Clipboard]::GetText(); "
        f"'{_CLIPBOARD_MARKER}' + "
        "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($t))"
    )
    rc, out, err = _run_pw(script)
    if rc != 0 or err:
        raise RuntimeError(err or out or "PowerShell non ha letto gli appunti")
    if not out.startswith(_CLIPBOARD_MARKER):
        raise RuntimeError("risposta di PowerShell non valida")
    return base64.b64decode(out[len(_CLIPBOARD_MARKER):]).decode("utf-8")


def _clipboard_write_windows(testo: str) -> None:
    b64 = base64.b64encode(testo.encode("utf-8")).decode("ascii")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        f"$t = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}')); "
        "if ($t.Length -eq 0) { [System.Windows.Forms.Clipboard]::Clear() } "
        "else { [System.Windows.Forms.Clipboard]::SetDataObject($t, $true) }"
    )
    rc, out, err = _run_pw(script)
    if rc != 0 or err:
        raise RuntimeError(err or out or "PowerShell non ha scritto gli appunti")


def _clipboard_linux_comando() -> tuple[str, list[str]]:
    xclip = _comando_linux("xclip")
    if xclip:
        return "xclip", [xclip, "-selection", "clipboard"]
    xsel = _comando_linux("xsel")
    if xsel:
        return "xsel", [xsel, "--clipboard"]
    raise RuntimeError(_messaggio_linux("xclip o xsel"))


def _clipboard_read_linux() -> str:
    nome, comando = _clipboard_linux_comando()
    argomenti = comando + (["-o"] if nome == "xclip" else ["--output"])
    rc, out, err = _run_linux(argomenti, strip_output=False)
    if rc != 0:
        raise RuntimeError(err or out or f"{nome} non ha letto gli appunti")
    return out


def _clipboard_write_linux(testo: str) -> None:
    nome, comando = _clipboard_linux_comando()
    argomenti = comando + (["-i"] if nome == "xclip" else ["--input"])
    rc, out, err = _run_linux(argomenti, input_testo=testo)
    if rc != 0:
        raise RuntimeError(err or out or f"{nome} non ha scritto gli appunti")


def tool_computer_clipboard_read() -> Tool:
    def handler() -> str:
        if not _consento("computer_clipboard_read", "leggere il testo negli appunti"):
            return _negato("lettura appunti")
        try:
            testo = (_clipboard_read_linux() if LINUX
                     else _clipboard_read_windows())
        except Exception as e:  # noqa: BLE001 - un tool non fa cadere il turno
            return f"ERRORE: {type(e).__name__}: {e}"
        if not testo:
            return "Appunti vuoti."
        return f"Testo negli appunti:\n{testo}"

    return Tool(
        name="computer_clipboard_read",
        description=(
            "Reads the clipboard as text without sending keyboard shortcuts. "
            "It asks for permission like the other desktop tools."
        ),
        schema={"type": "object", "properties": {}, "required": []},
        handler=handler,
    )


def tool_computer_clipboard_write() -> Tool:
    def handler(testo: str = "") -> str:
        contenuto = "" if testo is None else str(testo)
        if not _consento("computer_clipboard_write",
                         "scrivere il testo negli appunti"):
            return _negato("scrittura appunti")
        try:
            if LINUX:
                _clipboard_write_linux(contenuto)
            else:
                _clipboard_write_windows(contenuto)
        except Exception as e:  # noqa: BLE001 - un tool non fa cadere il turno
            return f"ERRORE: {type(e).__name__}: {e}"
        return f"Testo scritto negli appunti ({len(contenuto)} caratteri)."

    return Tool(
        name="computer_clipboard_write",
        description=(
            "Writes text to the clipboard without sending keyboard shortcuts. "
            "It asks for permission like the other desktop tools."
        ),
        schema={"type": "object", "properties": {
            "testo": {"type": "string",
                      "description": "Text to write to the clipboard."}},
            "required": ["testo"]},
        handler=handler,
    )


def tool_computer_clipboard() -> Tool:
    def handler(azione: str = "copia") -> str:
        a = str(azione or "").strip().lower()
        a = {"copy": "copia", "paste": "incolla"}.get(a, a)
        if a not in ("copia", "incolla"):
            return "ERRORE: azione non valida. Usa copia o incolla."
        dettaglio = ("copiare la selezione negli appunti" if a == "copia"
                     else "incollare dagli appunti nella finestra attiva")
        if not _consento("computer_clipboard", dettaglio):
            return _negato("clipboard")
        try:
            tasto = "c" if a == "copia" else "v"
            if LINUX:
                _hotkey_linux(["ctrl"], tasto)
            else:
                _hotkey_windows(["ctrl"], tasto)
        except Exception as e:  # noqa: BLE001 - un tool non fa cadere il turno
            return f"ERRORE: {type(e).__name__}: {e}"
        return ("selezione copiata negli appunti" if a == "copia"
                else "incollato dagli appunti")

    return Tool(
        name="computer_clipboard",
        description=(
            "Copies the selection from the active window to the clipboard, "
            "or pastes the clipboard into the active window. Use action copy "
            "or paste. It asks for permission like the other desktop tools."
        ),
        schema={"type": "object", "properties": {
            "azione": {"type": "string",
                       "enum": ["copia", "incolla"],
                       "description": "copy or paste."}},
            "required": ["azione"]},
        handler=handler,
    )


# ---------------------------------------------------------------------------
# Finestre
# ---------------------------------------------------------------------------

_PS_WIN_TYPES = r'''
Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class OrchestraWin {
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int count);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter, int X, int Y, int cx, int cy, uint uFlags);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
    public struct RECT { public int Left; public int Top; public int Right; public int Bottom; }
}
"@
'''

_PS_LIST = r'''
$out = @()
Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle } | ForEach-Object {
    $p = $_
    $r = New-Object 'OrchestraWin+RECT'
    [OrchestraWin]::GetWindowRect($p.MainWindowHandle, [ref]$r) | Out-Null
    $out += [pscustomobject]@{
        id = $p.MainWindowHandle.ToInt64()
        titolo = $p.MainWindowTitle
        processo = $p.ProcessName
        pid = [int]$p.Id
        x = [int]$r.Left
        y = [int]$r.Top
        larghezza = [int]($r.Right - $r.Left)
        altezza = [int]($r.Bottom - $r.Top)
    }
}
$out | ConvertTo-Json -Compress
'''

_PS_ACTIVE = r'''
$h = [OrchestraWin]::GetForegroundWindow()
$sb = New-Object System.Text.StringBuilder 512
[OrchestraWin]::GetWindowText($h, $sb, 512) | Out-Null
$procId = [uint32]0
[OrchestraWin]::GetWindowThreadProcessId($h, [ref]$procId) | Out-Null
$p = Get-Process -Id $procId -ErrorAction SilentlyContinue
$procName = ""
if ($p) { $procName = $p.ProcessName }
$r = New-Object 'OrchestraWin+RECT'
[OrchestraWin]::GetWindowRect($h, [ref]$r) | Out-Null
[pscustomobject]@{
    id = $h.ToInt64()
    titolo = $sb.ToString()
    processo = $procName
    pid = [int]$procId
    x = [int]$r.Left
    y = [int]$r.Top
    larghezza = [int]($r.Right - $r.Left)
    altezza = [int]($r.Bottom - $r.Top)
} | ConvertTo-Json -Compress
'''


def _json_da_pw(script: str) -> Any:
    rc, out, err = _run_pw(script)
    if rc != 0 or err:
        raise RuntimeError(err or out or "PowerShell non ha risposto")
    grezzo = (out or "").lstrip("\ufeff").strip()
    if not grezzo:
        return []
    try:
        return json.loads(grezzo)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"risposta PowerShell non JSON: {e}") from e


def _finestre_windows() -> list[dict[str, Any]]:
    dati = _json_da_pw(_PS_WIN_TYPES + _PS_LIST)
    if isinstance(dati, dict):
        dati = [dati]
    return [d for d in dati if isinstance(d, dict)]


def _finestra_attiva_windows() -> dict[str, Any]:
    dati = _json_da_pw(_PS_WIN_TYPES + _PS_ACTIVE)
    if not isinstance(dati, dict):
        raise RuntimeError("PowerShell non ha restituito la finestra attiva")
    return dati


def _azione_finestra_windows(hwnd: int, azione: str) -> None:
    script = _PS_WIN_TYPES + f'''
$h = [IntPtr]{int(hwnd)}
$ok = $false
switch ('{azione}') {{
    'attiva' {{
        # Solo attiva deve ripristinare: chiudi e riduci non devono
        # cambiare lo stato di una finestra gia' ridotta.
        if ([OrchestraWin]::IsIconic($h)) {{ [OrchestraWin]::ShowWindowAsync($h, 9) | Out-Null; Start-Sleep -Milliseconds 150 }}
        $ok = [OrchestraWin]::SetForegroundWindow($h)
        if (-not $ok) {{
            [OrchestraWin]::ShowWindowAsync($h, 5) | Out-Null
            $ok = [OrchestraWin]::SetForegroundWindow($h)
        }}
    }}
    'riduci' {{ $ok = [OrchestraWin]::ShowWindowAsync($h, 6) }}
    'ingrandisci' {{ $ok = [OrchestraWin]::ShowWindowAsync($h, 3) }}
    'ripristina' {{ $ok = [OrchestraWin]::ShowWindowAsync($h, 9) }}
    'chiudi' {{ $ok = [OrchestraWin]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero) }}
}}
if ($ok) {{ 'ok' }} else {{ 'no' }}
'''
    rc, out, err = _run_pw(script)
    if rc != 0 or err:
        raise RuntimeError(err or out or "PowerShell non ha eseguito l'azione")
    if (out or "").strip().lower() != "ok":
        raise RuntimeError("Windows non ha confermato l'azione")


def _nome_processo_linux(pid: int) -> str:
    if not pid:
        return ""
    try:
        return Path(f"/proc/{pid}/comm").read_text(
            encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _geometria_linux(wid: int, xdotool: str) -> dict[str, int]:
    rc, out, _ = _run_linux([
        xdotool, "getwindowgeometry", "--shell", str(wid),
    ])
    if rc != 0:
        return {"x": 0, "y": 0, "larghezza": 0, "altezza": 0}
    valori: dict[str, int] = {}
    for riga in out.splitlines():
        if "=" not in riga:
            continue
        chiave, valore = riga.split("=", 1)
        try:
            valori[chiave.strip().upper()] = int(valore.strip())
        except ValueError:
            continue
    return {
        "x": valori.get("X", 0),
        "y": valori.get("Y", 0),
        "larghezza": valori.get("WIDTH", 0),
        "altezza": valori.get("HEIGHT", 0),
    }


def _info_finestra_linux(wid: int, xdotool: str | None = None) -> dict[str, Any]:
    xdotool = xdotool or _comando_linux("xdotool")
    if not xdotool:
        raise RuntimeError(_messaggio_linux("xdotool"))
    rc, titolo, err = _run_linux([xdotool, "getwindowname", str(wid)])
    if rc != 0:
        raise RuntimeError(err or titolo or "titolo della finestra non leggibile")
    rc, pid_txt, _ = _run_linux([xdotool, "getwindowpid", str(wid)])
    pid = int(pid_txt.strip()) if rc == 0 and pid_txt.strip().isdigit() else 0
    geometria = _geometria_linux(wid, xdotool)
    return {
        "id": wid,
        "titolo": titolo.strip(),
        "processo": _nome_processo_linux(pid),
        "pid": pid,
        **geometria,
    }


def _finestre_linux() -> list[dict[str, Any]]:
    xdotool = _comando_linux("xdotool")
    if not xdotool:
        raise RuntimeError(_messaggio_linux("xdotool"))
    rc, out, _ = _run_linux([
        xdotool, "search", "--onlyvisible", "--name", ".*",
    ])
    if rc != 0:
        return []
    ids: list[int] = []
    for riga in out.splitlines():
        riga = riga.strip()
        if riga.isdigit() and int(riga) not in ids:
            ids.append(int(riga))
        if len(ids) >= 40:
            break
    finestre: list[dict[str, Any]] = []
    for wid in ids:
        try:
            finestra = _info_finestra_linux(wid, xdotool)
        except RuntimeError:
            continue
        if finestra.get("titolo"):
            finestre.append(finestra)
    return finestre


def _finestra_attiva_linux() -> dict[str, Any]:
    xdotool = _comando_linux("xdotool")
    if not xdotool:
        raise RuntimeError(_messaggio_linux("xdotool"))
    rc, out, err = _run_linux([xdotool, "getactivewindow"])
    if rc != 0 or not out.strip().isdigit():
        raise RuntimeError(err or out or "nessuna finestra attiva")
    return _info_finestra_linux(int(out.strip()), xdotool)


def _azione_finestra_linux(wid: int, azione: str) -> None:
    xdotool = _comando_linux("xdotool")
    if not xdotool:
        raise RuntimeError(_messaggio_linux("xdotool"))

    def esegui(*argomenti: str) -> None:
        rc, out, err = _run_linux([xdotool, *argomenti])
        if rc != 0:
            raise RuntimeError(err or out or f"xdotool {argomenti[0]} fallito")

    if azione == "attiva":
        _run_linux([xdotool, "windowmap", str(wid)])
        esegui("windowactivate", "--sync", str(wid))
    elif azione == "riduci":
        esegui("windowminimize", str(wid))
    elif azione == "ingrandisci":
        esegui("windowstate", "--add", "MAXIMIZED_VERT",
               "MAXIMIZED_HORZ", str(wid))
    elif azione == "ripristina":
        _run_linux([xdotool, "windowmap", str(wid)])
        esegui("windowstate", "--remove", "MAXIMIZED_VERT",
               "MAXIMIZED_HORZ", str(wid))
    elif azione == "chiudi":
        esegui("windowclose", str(wid))
    else:
        raise RuntimeError(f"azione finestra sconosciuta: {azione}")


def _posiziona_finestra_windows(hwnd: int, x: int | None,
                                 y: int | None, larghezza: int | None,
                                 altezza: int | None) -> None:
    nx_expr = "$r.Left" if x is None else str(int(x))
    ny_expr = "$r.Top" if y is None else str(int(y))
    nw_expr = "($r.Right - $r.Left)" if larghezza is None else str(int(larghezza))
    nh_expr = "($r.Bottom - $r.Top)" if altezza is None else str(int(altezza))
    script = _PS_WIN_TYPES + f'''
$h = [IntPtr]{int(hwnd)}
if ([OrchestraWin]::IsIconic($h) -or [OrchestraWin]::IsZoomed($h)) {{
    [OrchestraWin]::ShowWindowAsync($h, 9) | Out-Null
    Start-Sleep -Milliseconds 150
}}
$r = New-Object 'OrchestraWin+RECT'
[OrchestraWin]::GetWindowRect($h, [ref]$r) | Out-Null
$nx = {nx_expr}
$ny = {ny_expr}
$nw = {nw_expr}
$nh = {nh_expr}
if ($nw -le 0 -or $nh -le 0) {{ throw 'dimensioni non valide' }}
$ok = [OrchestraWin]::SetWindowPos($h, [IntPtr]::Zero, $nx, $ny, $nw, $nh, 0x0014)
if ($ok) {{ 'ok' }} else {{ 'no' }}
'''
    rc, out, err = _run_pw(script)
    if rc != 0 or err:
        raise RuntimeError(err or out
                           or "PowerShell non ha spostato la finestra")
    if (out or "").strip().lower() != "ok":
        raise RuntimeError("Windows non ha confermato lo spostamento")


def _posiziona_finestra_linux(wid: int, x: int | None, y: int | None,
                               larghezza: int | None,
                               altezza: int | None) -> None:
    xdotool = _comando_linux("xdotool")
    if not xdotool:
        raise RuntimeError(_messaggio_linux("xdotool"))
    _run_linux([xdotool, "windowmap", str(wid)])
    attuale = _geometria_linux(wid, xdotool)
    if x is not None or y is not None:
        nx = attuale["x"] if x is None else int(x)
        ny = attuale["y"] if y is None else int(y)
        rc, out, err = _run_linux([
            xdotool, "windowmove", "--sync", str(wid), str(nx), str(ny),
        ])
        if rc != 0:
            raise RuntimeError(err or out or "xdotool windowmove fallito")
    if larghezza is not None or altezza is not None:
        nw = attuale["larghezza"] if larghezza is None else int(larghezza)
        nh = attuale["altezza"] if altezza is None else int(altezza)
        if nw <= 0 or nh <= 0:
            raise RuntimeError("dimensioni non valide")
        rc, out, err = _run_linux([
            xdotool, "windowsize", "--sync", str(wid), str(nw), str(nh),
        ])
        if rc != 0:
            raise RuntimeError(err or out or "xdotool windowsize fallito")


def tool_computer_window_posizione() -> Tool:
    def handler(titolo: str = "", processo: str = "",
                x: int | None = None, y: int | None = None,
                larghezza: int | None = None,
                altezza: int | None = None) -> str:
        try:
            nx = None if x is None else int(x)
            ny = None if y is None else int(y)
            nw = None if larghezza is None else int(larghezza)
            nh = None if altezza is None else int(altezza)
        except (TypeError, ValueError):
            return "ERRORE: x, y, larghezza e altezza devono essere interi."
        if nx is None and ny is None and nw is None and nh is None:
            return "ERRORE: serve almeno x, y, larghezza o altezza."
        if (nw is not None and nw <= 0) or (nh is not None and nh <= 0):
            return "ERRORE: larghezza e altezza devono essere positive."
        t = str(titolo or "").strip()
        p = str(processo or "").strip()
        sposta = nx is not None or ny is not None
        ridimensiona = nw is not None or nh is not None
        if sposta and ridimensiona:
            operazione = "spostare e ridimensionare"
            risultato = "spostata e ridimensionata"
        elif sposta:
            operazione, risultato = "spostare", "spostata"
        else:
            operazione, risultato = "ridimensionare", "ridimensionata"
        dettaglio = f"{operazione} la finestra {t or p or 'attiva'}"
        if not _consento("computer_window_posizione", dettaglio):
            return _negato("posizione finestra")
        try:
            finestra = dict(_finestra_corrente(t, p))
            if not finestra.get("id"):
                raise RuntimeError("finestra senza identificatore")
            if LINUX:
                _posiziona_finestra_linux(int(finestra["id"]), nx, ny, nw, nh)
            else:
                _posiziona_finestra_windows(int(finestra["id"]), nx, ny, nw, nh)
            for chiave, valore in (("x", nx), ("y", ny),
                                   ("larghezza", nw), ("altezza", nh)):
                if valore is not None:
                    finestra[chiave] = valore
            return f"Finestra {risultato}: {_formatta_finestra(finestra)}"
        except Exception as e:  # noqa: BLE001 - un tool non fa cadere il turno
            return f"ERRORE: {type(e).__name__}: {e}"

    return Tool(
        name="computer_window_posizione",
        description=(
            "Moves, resizes or moves and resizes a desktop window. Choose a "
            "window with titolo or processo; without them it uses the active "
            "window. Give x and y to move, larghezza and altezza to resize; "
            "omitted values stay unchanged. It asks for permission like the "
            "other desktop tools."
        ),
        schema={"type": "object", "properties": {
            "titolo": {"type": "string",
                       "description": "Part of the window title, case-insensitive."},
            "processo": {"type": "string",
                         "description": "Part of the process name, case-insensitive."},
            "x": {"type": "integer",
                  "description": "New left X coordinate (optional)."},
            "y": {"type": "integer",
                  "description": "New top Y coordinate (optional)."},
            "larghezza": {"type": "integer",
                          "description": "New width in pixels (optional)."},
            "altezza": {"type": "integer",
                        "description": "New height in pixels (optional)."}},
            "required": []},
        handler=handler,
    )


def _formatta_finestra(finestra: dict[str, Any]) -> str:
    titolo = _pulisci(finestra.get("titolo")) or "(senza titolo)"
    processo = _pulisci(finestra.get("processo")) or "?"
    pid = finestra.get("pid") or "?"
    x = finestra.get("x", 0)
    y = finestra.get("y", 0)
    larghezza = finestra.get("larghezza", 0)
    altezza = finestra.get("altezza", 0)
    return (f"{titolo} | {processo} (pid {pid}) | "
            f"{x},{y} {larghezza}x{altezza}")


def _corrisponde_finestra(finestra: dict[str, Any], titolo: str,
                          processo: str) -> bool:
    t = str(titolo or "").strip().lower()
    p = str(processo or "").strip().lower()
    return ((not t or t in _pulisci(finestra.get("titolo")).lower())
            and (not p or p in _pulisci(finestra.get("processo")).lower()))


def _scegli_finestra(finestre: list[dict[str, Any]], titolo: str,
                     processo: str) -> dict[str, Any]:
    """Una sola finestra che corrisponde, o un errore leggibile.

    Con piu' corrispondenze non si sceglie la prima: chiudere o ridurre la
    finestra sbagliata e' peggio che fermarsi e chiedere un titolo piu'
    preciso.
    """
    t = str(titolo or "").strip()
    p = str(processo or "").strip()
    if not t and not p:
        raise RuntimeError("serve un titolo o un processo per scegliere la finestra")
    trovate = [f for f in finestre if _corrisponde_finestra(f, t, p)]
    if not trovate:
        raise RuntimeError("nessuna finestra corrisponde al titolo o al processo")
    if len(trovate) > 1:
        righe = "\n".join(f"- {_formatta_finestra(f)}" for f in trovate[:10])
        raise RuntimeError(
            f"piu' finestre corrispondono: specifica meglio.\n{righe}")
    return trovate[0]


def _finestra_corrente(titolo: str, processo: str) -> dict[str, Any]:
    if titolo or processo:
        finestre = _finestre_linux() if LINUX else _finestre_windows()
        return _scegli_finestra(finestre, titolo, processo)
    return _finestra_attiva_linux() if LINUX else _finestra_attiva_windows()


def tool_computer_window() -> Tool:
    def handler(azione: str = "info", titolo: str = "",
                processo: str = "") -> str:
        a = str(azione or "info").strip().lower()
        a = {"list": "elenca", "activate": "attiva", "minimize": "riduci",
             "maximize": "ingrandisci", "restore": "ripristina",
             "close": "chiudi"}.get(a, a)
        if a not in ("info", "elenca", "attiva", "riduci", "ingrandisci",
                     "ripristina", "chiudi"):
            return ("ERRORE: azione non valida. Usa info, elenca, attiva, "
                    "riduci, ingrandisci, ripristina o chiudi.")
        t = str(titolo or "").strip()
        p = str(processo or "").strip()
        if a == "elenca":
            dettaglio = "leggere l'elenco delle finestre"
            if t or p:
                dettaglio += f" per {t or p}"
        elif a == "info":
            dettaglio = ("leggere la finestra attiva" if not (t or p)
                         else f"leggere la finestra {t or p}")
        else:
            dettaglio = f"{a} la finestra {t or p or 'attiva'}"
        if not _consento("computer_window", dettaglio):
            return _negato("gestione finestra")
        try:
            if a == "elenca":
                finestre = _finestre_linux() if LINUX else _finestre_windows()
                filtrata = bool(t or p)
                if filtrata:
                    finestre = [f for f in finestre
                                if _corrisponde_finestra(f, t, p)]
                if not finestre:
                    if filtrata:
                        return ("Nessuna finestra corrisponde al titolo "
                                "o al processo.")
                    return "Nessuna finestra visibile."
                righe = [f"{i}. {_formatta_finestra(f)}"
                         for i, f in enumerate(finestre[:30], 1)]
                if len(finestre) > 30:
                    righe.append(f"... altre {len(finestre) - 30} finestre "
                                 "non mostrate")
                return "Finestre visibili:\n" + "\n".join(righe)
            finestra = _finestra_corrente(t, p)
            if a == "info":
                etichetta = "Finestra attiva" if not (t or p) else "Finestra"
                return f"{etichetta}: {_formatta_finestra(finestra)}"
            if not finestra.get("id"):
                raise RuntimeError("finestra senza identificatore")
            if LINUX:
                _azione_finestra_linux(int(finestra["id"]), a)
            else:
                _azione_finestra_windows(int(finestra["id"]), a)
            if a == "chiudi":
                return f"Chiusura richiesta per: {_formatta_finestra(finestra)}"
            # Dopo l'azione la geometria puo' essere cambiata: una finestra
            # ridotta ha coordinate -25600,-25600 e 159x27. Rileggere evita
            # di mostrare lo stato di PRIMA mentre l'azione e' gia' avvenuta.
            aggiornata = finestra
            titolo_f = str(finestra.get("titolo") or "").strip()
            processo_f = str(finestra.get("processo") or "").strip()
            if titolo_f or processo_f:
                try:
                    aggiornata = _finestra_corrente(titolo_f, processo_f)
                except Exception:  # noqa: BLE001 - il risultato resta valido
                    aggiornata = finestra
            return f"Finestra {a}: {_formatta_finestra(aggiornata)}"
        except Exception as e:  # noqa: BLE001 - un tool non fa cadere il turno
            return f"ERRORE: {type(e).__name__}: {e}"

    return Tool(
        name="computer_window",
        description=(
            "Reads and manages desktop windows. Actions: info (active "
            "window), list (elenca) visible windows, activate (attiva) "
            "focus, minimize (riduci), maximize (ingrandisci), restore "
            "(ripristina), close (chiudi) asks the window to close. Use "
            "titolo or processo to choose a window; for the list action they "
            "filter the list. Without them, info and actions use the active "
            "window. "
            "It asks for permission like the other desktop tools."
        ),
        schema={"type": "object", "properties": {
            "azione": {"type": "string",
                       "enum": ["info", "elenca", "attiva", "riduci",
                                "ingrandisci", "ripristina", "chiudi"],
                       "description": "info, elenca, attiva, riduci, ingrandisci, ripristina or chiudi."},
            "titolo": {"type": "string",
                       "description": "Part of the window title, case-insensitive."},
            "processo": {"type": "string",
                         "description": "Part of the process name, case-insensitive."}},
            "required": []},
        handler=handler,
    )


# ---------------------------------------------------------------------------
# Screenshot di una sola finestra
# ---------------------------------------------------------------------------

_PS_WINDOW_SHOT_TYPES = r'''
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class OrchestraWinShot {
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hWnd, IntPtr hdcBlt, uint nFlags);
    public struct RECT { public int Left; public int Top; public int Right; public int Bottom; }
}
"@
'''


def _screenshot_finestra_windows(hwnd: int, out: Path) -> None:
    out_s = str(out).replace("'", "''")
    script = _PS_WINDOW_SHOT_TYPES + f'''
$h = [IntPtr]{int(hwnd)}
$r = New-Object 'OrchestraWinShot+RECT'
[OrchestraWinShot]::GetWindowRect($h, [ref]$r) | Out-Null
$w = $r.Right - $r.Left
$hh = $r.Bottom - $r.Top
if ($w -le 0 -or $hh -le 0) {{ throw "finestra senza area visibile" }}
$bmp = New-Object System.Drawing.Bitmap($w, $hh)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$hdc = $g.GetHdc()
$ok = $false
try {{
    $ok = [OrchestraWinShot]::PrintWindow($h, $hdc, 2)
    if (-not $ok) {{ $ok = [OrchestraWinShot]::PrintWindow($h, $hdc, 0) }}
}} finally {{
    $g.ReleaseHdc($hdc)
    $g.Dispose()
}}
if (-not $ok) {{ $bmp.Dispose(); throw "PrintWindow non ha catturato la finestra" }}
$bmp.Save('{out_s}', [System.Drawing.Imaging.ImageFormat]::Png)
$bmp.Dispose()
"$w x $hh"
'''
    rc, out_txt, err = _run_pw(script)
    if rc != 0 or err:
        raise RuntimeError(err or out_txt or "cattura finestra fallita")
    if not out.exists() or out.stat().st_size == 0:
        raise RuntimeError("file screenshot non creato")


def _screenshot_finestra_linux(wid: int, out: Path) -> None:
    import_cmd = _comando_linux("import")
    if not import_cmd:
        raise RuntimeError(_messaggio_linux("ImageMagick (import)"))
    rc, out_txt, err = _run_linux([
        import_cmd, "-window", str(wid), str(out),
    ])
    if rc != 0:
        raise RuntimeError(err or out_txt or "ImageMagick non ha catturato la finestra")
    if not out.exists() or out.stat().st_size == 0:
        raise RuntimeError("file screenshot non creato")


def tool_computer_window_screenshot() -> Tool:
    def handler(nome_file: str = "", titolo: str = "",
                processo: str = "") -> str:
        nome = str(nome_file or "finestra.png").strip() or "finestra.png"
        if not nome.lower().endswith(".png"):
            nome += ".png"
        t = str(titolo or "").strip()
        p = str(processo or "").strip()
        dettaglio = (f"catturare la finestra {t or p}" if (t or p)
                     else "catturare la finestra attiva")
        if not _consento("computer_window_screenshot", dettaglio):
            return _negato("screenshot finestra")
        try:
            finestra = _finestra_corrente(t, p)
            if not finestra.get("id"):
                raise RuntimeError("finestra senza identificatore")
            if (not LINUX and int(finestra.get("x", 0)) <= -10000) \
                    or int(finestra.get("larghezza", 0)) <= 0 \
                    or int(finestra.get("altezza", 0)) <= 0:
                raise RuntimeError("la finestra e' ridotta o non visibile")
            out = _scratch_path(nome)
            os.makedirs(out.parent, exist_ok=True)
            if LINUX:
                _screenshot_finestra_linux(int(finestra["id"]), out)
            else:
                _screenshot_finestra_windows(int(finestra["id"]), out)
            return (f"Screenshot finestra salvato: {out} "
                    f"({out.stat().st_size} byte)")
        except Exception as e:  # noqa: BLE001 - un tool non fa cadere il turno
            return f"Screenshot finestra fallito: {type(e).__name__}: {e}"

    return Tool(
        name="computer_window_screenshot",
        description=(
            "Captures only one window to a PNG file. Choose a window with "
            "titolo or processo; without them it uses the active window. "
            "It does not capture the rest of the screen. It asks for "
            "permission like the other desktop tools."
        ),
        schema={"type": "object", "properties": {
            "nome_file": {"type": "string",
                          "description": "PNG file name to create (optional)."},
            "titolo": {"type": "string",
                       "description": "Part of the window title, case-insensitive."},
            "processo": {"type": "string",
                         "description": "Part of the process name, case-insensitive."}},
            "required": []},
        handler=handler,
    )


# ---------------------------------------------------------------------------
# Attesa per finestre e schermo
# ---------------------------------------------------------------------------

_WAIT_INTERVALLO = 0.25


def _adesso() -> float:
    return time.monotonic()


def _pausa(secondi: float) -> None:
    time.sleep(secondi)


def _firma_schermo(percorso: Path) -> bytes:
    try:
        percorso.unlink()
    except FileNotFoundError:
        pass
    if LINUX:
        _cattura_schermo_linux(percorso)
    else:
        _cattura_schermo_windows(percorso)
    if not percorso.exists() or percorso.stat().st_size == 0:
        raise RuntimeError("screenshot dello schermo non creato")
    return percorso.read_bytes()


def _attesa_finestra(t: str, p: str, secondi: float,
                     chiudi: bool) -> str:
    scadenza = _adesso() + secondi
    bersaglio = t or p
    while True:
        finestre = _finestre_linux() if LINUX else _finestre_windows()
        trovate = [f for f in finestre if _corrisponde_finestra(f, t, p)]
        if chiudi and not trovate:
            return f"Finestra chiusa: {bersaglio}."
        if not chiudi and trovate:
            return f"Finestra trovata: {_formatta_finestra(trovate[0])}"
        if _adesso() >= scadenza:
            if chiudi:
                return (f"Tempo scaduto: la finestra {bersaglio} "
                        "e' ancora aperta.")
            return f"Tempo scaduto: nessuna finestra corrisponde a {bersaglio}."
        _pausa(min(_WAIT_INTERVALLO, max(0.0, scadenza - _adesso())))


def _attesa_schermo(secondi: float) -> str:
    with tempfile.TemporaryDirectory(prefix="orchestra_wait_") as tmp:
        percorso = Path(tmp) / "schermo.png"
        prima = _firma_schermo(percorso)
        scadenza = _adesso() + secondi
        while True:
            if _adesso() >= scadenza:
                return (f"Tempo scaduto: schermo invariato dopo "
                        f"{secondi:g} secondi.")
            _pausa(min(_WAIT_INTERVALLO, max(0.0, scadenza - _adesso())))
            corrente = _firma_schermo(percorso)
            if corrente != prima:
                return "Schermo cambiato."


def tool_computer_wait() -> Tool:
    def handler(azione: str = "finestra", titolo: str = "",
                processo: str = "", secondi: float = 10) -> str:
        a = str(azione or "finestra").strip().lower()
        a = {"window": "finestra", "window_closed": "finestra_chiusa",
             "screen": "schermo", "chiusa": "finestra_chiusa"}.get(a, a)
        if a not in ("finestra", "finestra_chiusa", "schermo"):
            return ("ERRORE: azione non valida. Usa finestra, "
                    "finestra_chiusa o schermo.")
        try:
            durata = float(secondi)
        except (TypeError, ValueError):
            return "ERRORE: secondi deve essere un numero."
        if not 0 <= durata <= 60:
            return "ERRORE: secondi deve essere tra 0 e 60."
        t = str(titolo or "").strip()
        p = str(processo or "").strip()
        if a in ("finestra", "finestra_chiusa") and not (t or p):
            return ("ERRORE: serve titolo o processo per aspettare "
                    "una finestra.")
        if a == "schermo":
            dettaglio = "aspettare un cambiamento dello schermo"
        elif a == "finestra":
            dettaglio = f"aspettare la finestra {t or p}"
        else:
            dettaglio = f"aspettare la chiusura della finestra {t or p}"
        if not _consento("computer_wait", dettaglio):
            return _negato("attesa")
        try:
            if a == "schermo":
                return _attesa_schermo(durata)
            return _attesa_finestra(t, p, durata, a == "finestra_chiusa")
        except Exception as e:  # noqa: BLE001 - un tool non fa cadere il turno
            return f"ERRORE: {type(e).__name__}: {e}"

    return Tool(
        name="computer_wait",
        description=(
            "Waits for a desktop condition without clicking or typing. "
            "Actions: finestra waits for a window matching titolo or "
            "processo; finestra_chiusa waits until it is gone; schermo "
            "waits until the screen image changes. secondi is the maximum "
            "wait in seconds. It asks for permission like the other "
            "desktop tools."
        ),
        schema={"type": "object", "properties": {
            "azione": {"type": "string",
                       "enum": ["finestra", "finestra_chiusa", "schermo"],
                       "description": "finestra, finestra_chiusa or schermo."},
            "titolo": {"type": "string",
                       "description": "Part of the window title, case-insensitive."},
            "processo": {"type": "string",
                         "description": "Part of the process name, case-insensitive."},
            "secondi": {"type": "number",
                        "description": "Maximum wait in seconds (default 10, max 60)."}},
            "required": ["azione"]},
        handler=handler,
    )
