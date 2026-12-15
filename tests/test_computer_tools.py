"""I tool desktop nuovi: rotella, scorciatoie, finestre, click, drag,
appunti e screenshot di una finestra.

Il test non tocca il desktop vero: sostituisce `_run_pw` e `_run_linux` e
controlla i comandi costruiti. La parte che conta e' che ogni azione passi
ancora da `_consento`, che i tool siano nel profilo "pieno", che una
finestra ambigua non venga chiusa a caso e che gli script PowerShell delle
azioni finestra siano sintatticamente validi.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault(
    "ORCHESTRA_ROOT", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra import piano, profili  # noqa: E402
from orchestra.tools import default_registry, profilo_per_testo  # noqa: E402
from orchestra.tools import computer as C  # noqa: E402

PASS, FAIL = [], []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


r = default_registry()
NOMI = ("computer_scroll", "computer_hotkey", "computer_window",
        "computer_drag", "computer_clipboard", "computer_window_screenshot")

print("\n[1] Registro, profili e modalita' piano")
for nome in NOMI:
    check(f"{nome} registrato", nome in r.all_names())
    check(f"{nome} attivo", r.get(nome) in r.active)
    check(f"{nome} nel profilo pieno", nome in profili._PROFILI["pieno"])
    check(f"{nome} bloccato in modalita' piano",
          nome in piano.TOOL_CHE_CAMBIANO)
check("auto: 'scorri la pagina' sceglie pieno",
      profilo_per_testo("scorri la pagina") == "pieno")
check("auto: 'premi ctrl+c' sceglie pieno",
      profilo_per_testo("premi ctrl+c") == "pieno")
check("auto: 'attiva la finestra' sceglie pieno",
      profilo_per_testo("attiva la finestra di Notepad") == "pieno")
check("auto: 'trascina la finestra' sceglie pieno",
      profilo_per_testo("trascina la finestra") == "pieno")
check("auto: 'doppio click' sceglie pieno",
      profilo_per_testo("fai doppio click") == "pieno")
check("auto: 'usa il clipboard' sceglie pieno",
      profilo_per_testo("usa il clipboard") == "pieno")
check("auto: 'screenshot della finestra' sceglie pieno",
      profilo_per_testo("fai uno screenshot della finestra") == "pieno")

print("\n[2] I permessi restano davanti a ogni azione")
permessi: list[tuple[str, str]] = []
chiamate_piattaforma: list[tuple[str, object]] = []
consento_originale = C._consento
run_pw_originale = C._run_pw
run_linux_originale = C._run_linux
C._consento = lambda azione, dettagli: (permessi.append((azione, dettagli))
                                        or False)
C._run_pw = lambda script, timeout=30: (
    chiamate_piattaforma.append(("pw", script)) or (0, "", ""))
C._run_linux = lambda argv, timeout=30: (
    chiamate_piattaforma.append(("linux", argv)) or (0, "", ""))
try:
    for nome, argomenti in (
        ("computer_scroll", {"direzione": "giu", "quantita": 2}),
        ("computer_hotkey", {"tasti": "ctrl+c"}),
        ("computer_click", {"x": 1, "y": 2, "doppio": True}),
        ("computer_drag", {"x1": 1, "y1": 2, "x2": 3, "y2": 4}),
        ("computer_clipboard", {"azione": "copia"}),
        ("computer_clipboard", {"azione": "incolla"}),
        ("computer_window_screenshot", {"titolo": "Documento"}),
        *(("computer_window", {"azione": azione})
          for azione in ("info", "elenca", "attiva", "riduci",
                         "ingrandisci", "ripristina", "chiudi")),
    ):
        esito = r.get(nome).handler(**argomenti)
        etichetta = nome + (f" {argomenti['azione']}"
                            if "azione" in argomenti else "")
        check(f"{etichetta}: nega senza permesso",
              "negata" in esito.lower(), esito)
finally:
    C._consento = consento_originale
    C._run_pw = run_pw_originale
    C._run_linux = run_linux_originale
check("i tool desktop usano il gate 'computer'",
      {azione for azione, _ in permessi} == set(NOMI) | {"computer_click"},
      str(permessi))
check("nessuna chiamata di sistema prima del permesso",
      not chiamate_piattaforma, str(chiamate_piattaforma)[:300])

C._consento = lambda azione, dettagli: True

print("\n[3] Rotella")
C.LINUX = False
pw: list[str] = []
C._run_pw = lambda script, timeout=30: (pw.append(script)
                                        or (0, "scroll_ok", ""))
scroll = r.get("computer_scroll").handler
esito = scroll(direzione="giu", quantita=2, x=10, y=20)
check("Windows: scroll eseguito", "eseguito" in esito, esito)
check("Windows: sposta il puntatore", "SetCursorPos(10,20)" in pw[-1],
      pw[-1][:200])
check("Windows: rotella verticale e delta",
      "0x0800" in pw[-1] and "-240" in pw[-1], pw[-1][:300])
esito = scroll(direzione="destra", quantita=1)
check("Windows: rotella orizzontale",
      "0x01000" in pw[-1] and "120" in pw[-1], pw[-1][:300])
check("direzione non valida rifiutata",
      "ERRORE" in scroll(direzione="strano"))
check("quantita' fuori range rifiutata",
      "ERRORE" in scroll(quantita=0))
check("x senza y rifiutato", "ERRORE" in scroll(x=10))

C.LINUX = True
C._comando_linux = lambda nome: "/usr/bin/xdotool" if nome == "xdotool" else ""
linux: list[list[str]] = []
C._run_linux = lambda argv, timeout=30: (linux.append(argv) or (0, "", ""))
esito = scroll(direzione="su", quantita=3)
check("Linux: scroll eseguito", "eseguito" in esito, esito)
check("Linux: xdotool click 4 per tre volte",
      linux[-1] == ["/usr/bin/xdotool", "click", "--repeat", "3",
                    "--delay", "20", "4"], str(linux[-1]))

print("\n[4] Scorciatoie")
C.LINUX = False
pw.clear()
hotkey = r.get("computer_hotkey").handler
esito = hotkey(tasti="ctrl+shift+t")
check("Windows: scorciatoia eseguita", "eseguita" in esito, esito)
check("Windows: SendKeys con i modificatori",
      "SendWait('^+t')" in pw[-1], pw[-1])
esito = hotkey(tasti="alt+tab")
check("Windows: tasto speciale tradotto",
      "%{TAB}" in pw[-1], pw[-1])
check("scorciatoia vuota rifiutata", "ERRORE" in hotkey(tasti="ctrl+"))
check("tasto sconosciuto rifiutato",
      "ERRORE" in hotkey(tasti="ctrl+unknown"))

C.LINUX = True
linux.clear()
esito = hotkey(tasti="ctrl+alt+delete")
check("Linux: scorciatoia eseguita", "eseguita" in esito, esito)
check("Linux: xdotool key con i nomi giusti",
      linux[-1] == ["/usr/bin/xdotool", "key", "--clearmodifiers",
                    "ctrl+alt+Delete"], str(linux[-1]))

print("\n[5] Finestre su Windows")
C.LINUX = False
finestre = [
    {"id": 101, "titolo": "Documento - Editor", "processo": "notepad",
     "pid": 111, "x": 10, "y": 20, "larghezza": 800, "altezza": 600},
    {"id": 202, "titolo": "Browser", "processo": "chrome",
     "pid": 222, "x": 0, "y": 0, "larghezza": 1200, "altezza": 900},
]
pw.clear()


def fake_pw(script: str, timeout: int = 30):
    pw.append(script)
    # La finestra attiva usa Get-Process per il nome del processo: il
    # controllo sul marcatore dell'active deve venire prima dell'elenco.
    if "$h = [OrchestraWin]::GetForegroundWindow()" in script:
        return 0, json.dumps(finestre[0]), ""
    if "Get-Process" in script:
        return 0, json.dumps(finestre), ""
    if "switch ('" in script:
        return 0, "ok", ""
    return 0, "", ""


C._run_pw = fake_pw
window = r.get("computer_window").handler
esito = window(azione="info")
check("Windows: info legge la finestra attiva",
      "Documento" in esito and "notepad" in esito, esito)
esito = window(azione="elenca")
check("Windows: elenca le finestre",
      "Browser" in esito and "chrome" in esito, esito)
esito = window(azione="elenca", titolo="Browser")
check("Windows: elenca filtra per titolo",
      "Browser" in esito and "Documento" not in esito, esito)
esito = window(azione="elenca", processo="notepad")
check("Windows: elenca filtra per processo",
      "Documento" in esito and "Browser" not in esito, esito)
esito = window(azione="elenca", titolo="Assente")
check("Windows: elenca senza corrispondenze",
      "Nessuna" in esito, esito)
pw.clear()
esito = window(azione="attiva", titolo="Documento")
check("Windows: attiva la finestra scelta",
      "attiva" in esito and "Documento" in esito, esito)
check("Windows: attiva usa SetForegroundWindow",
      any("SetForegroundWindow" in script for script in pw), str(pw)[:300])
pw.clear()
esito = window(azione="chiudi", titolo="Documento")
check("Windows: chiudi chiede la chiusura",
      "Chiusura" in esito, esito)
check("Windows: chiudi usa PostMessage",
      any("PostMessage" in script for script in pw), str(pw)[:300])

doppie = [dict(finestre[0]), dict(finestre[0], id=303)]


def fake_pw_doppie(script: str, timeout: int = 30):
    if "Get-Process" in script:
        return 0, json.dumps(doppie), ""
    if "switch ('" in script:
        return 0, "ok", ""
    return 0, "", ""


C._run_pw = fake_pw_doppie
esito = window(azione="chiudi", titolo="Documento")
check("Windows: finestra ambigua non viene chiusa",
      "ERRORE" in esito and "piu'" in esito.lower(), esito)
check("azione finestra sconosciuta rifiutata",
      "ERRORE" in window(azione="strano"))

# Dopo `attiva` la finestra non e' piu' ridotta: il risultato deve mostrare
# la geometria nuova, non quella letta prima dell'azione.
stato_rilettura = {"n": 0}


def fake_pw_rilettura(script: str, timeout: int = 30):
    if "Get-Process" in script:
        stato_rilettura["n"] += 1
        f = dict(finestre[0])
        if stato_rilettura["n"] == 1:
            f.update(x=-25600, y=-25600, larghezza=159, altezza=27)
        else:
            f.update(x=96, y=96, larghezza=1436, altezza=656)
        return 0, json.dumps([f]), ""
    if "switch ('" in script:
        return 0, "ok", ""
    return 0, "", ""


C._run_pw = fake_pw_rilettura
esito = window(azione="attiva", titolo="Documento")
check("Windows: dopo attiva rilegge la geometria",
      "96,96 1436x656" in esito, esito)

print("\n[6] Finestre su Linux")
C.LINUX = True
C._comando_linux = lambda nome: "/usr/bin/xdotool" if nome == "xdotool" else ""
C._nome_processo_linux = lambda pid: "notepad" if pid == 456 else ""
linux.clear()


def fake_linux(argv: list[str], timeout: int = 30):
    linux.append(argv)
    comando = argv[1] if len(argv) > 1 else ""
    if comando == "getactivewindow":
        return 0, "123", ""
    if comando == "search":
        return 0, "123\n", ""
    if comando == "getwindowname":
        return 0, "Documento", ""
    if comando == "getwindowpid":
        return 0, "456", ""
    if comando == "getwindowgeometry":
        return 0, "WINDOW=123\nX=1\nY=2\nWIDTH=800\nHEIGHT=600\n", ""
    if comando in ("windowmap", "windowactivate", "windowminimize",
                   "windowstate", "windowclose"):
        return 0, "", ""
    return 0, "", ""


C._run_linux = fake_linux
esito = window(azione="info")
check("Linux: info legge la finestra attiva",
      "Documento" in esito and "notepad" in esito, esito)
linux.clear()
esito = window(azione="attiva", titolo="Documento")
check("Linux: attiva la finestra scelta",
      "attiva" in esito and "Documento" in esito, esito)
check("Linux: attiva usa windowactivate",
      any(argomenti[1] == "windowactivate" for argomenti in linux),
      str(linux)[:300])
linux.clear()
esito = window(azione="ingrandisci", titolo="Documento")
check("Linux: ingrandisci la finestra scelta",
      "ingrandisci" in esito, esito)
check("Linux: ingrandisci usa windowstate --add",
      any(argomenti[1] == "windowstate" and "--add" in argomenti
          for argomenti in linux), str(linux)[:300])

print("\n[7] Sintassi PowerShell delle azioni finestra")
AZIONI_FINESTRA = ("attiva", "riduci", "ingrandisci", "ripristina", "chiudi")
script_per_azione: dict[str, str] = {}
azione_corrente = ""


def fake_pw_sintassi(script: str, timeout: int = 30):
    script_per_azione[azione_corrente] = script
    return 0, "ok", ""


C._run_pw = fake_pw_sintassi
for azione in AZIONI_FINESTRA:
    azione_corrente = azione
    C._azione_finestra_windows(101, azione)
check("PowerShell: script per tutte le azioni finestra",
      set(script_per_azione) == set(AZIONI_FINESTRA), str(script_per_azione))


def ripristino_nel_ramo_attiva(script: str) -> bool:
    inizio = script.find("'attiva' {")
    fine = script.find("'riduci' {")
    posizione = script.find("[OrchestraWin]::IsIconic(")
    return inizio != -1 and fine != -1 and inizio < posizione < fine


check("PowerShell: il ripristino sta solo nel ramo attiva",
      ripristino_nel_ramo_attiva(script_per_azione["chiudi"]),
      script_per_azione["chiudi"][:300])


def errore_sintassi_powershell(ps: str, script: str) -> str:
    """Fa analizzare lo script senza eseguirlo."""
    codice = (
        "$s=[Console]::In.ReadToEnd(); "
        "$t=$null; $e=$null; "
        "[System.Management.Automation.Language.Parser]::ParseInput("
        "$s,[ref]$t,[ref]$e) | Out-Null; "
        "if ($e.Count -gt 0) { $e | ForEach-Object { $_.Message }; exit 1 }; "
        "'ok'"
    )
    try:
        r = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-Command", codice],
            input=script, text=True, capture_output=True, timeout=30,
            encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return "timeout"
    except Exception as e:  # noqa: BLE001 - errore locale del parser
        return f"{type(e).__name__}: {e}"
    if r.returncode != 0:
        return (r.stdout or "") + (r.stderr or "")
    return ""


ps = C._powershell()
if not ps:
    print("  OK   PowerShell assente: sintassi non verificata")
else:
    for azione in AZIONI_FINESTRA:
        errore = errore_sintassi_powershell(ps, script_per_azione[azione])
        check(f"PowerShell: sintassi {azione} valida", not errore, errore[:300])
    # Controllo negativo: il verificatore deve accorgersi di uno script rotto.
    errore_rotto = errore_sintassi_powershell(ps, "if (")
    check("PowerShell: rileva uno script rotto", bool(errore_rotto),
          errore_rotto[:300])

print("\n[8] Click doppio e trascinamento")
C.LINUX = False
pw.clear()
C._run_pw = lambda script, timeout=30: (pw.append(script)
                                        or (0, "ok", ""))
click = r.get("computer_click").handler
drag = r.get("computer_drag").handler
esito = click(x=10, y=20, doppio=True)
script_doppio = pw[-1]
check("Windows: doppio click eseguito", "doppio click" in esito, esito)
check("Windows: doppio click preme due volte",
      pw[-1].count("mouse_event(2") == 2
      and pw[-1].count("mouse_event(4") == 2, pw[-1][:400])
check("Windows: doppio click sposta il puntatore",
      "SetCursorPos(10,20)" in pw[-1], pw[-1][:200])
esito = click(x=10, y=20)
check("Windows: click singolo resta singolo",
      pw[-1].count("mouse_event(2") == 1, pw[-1][:300])
esito = drag(x1=10, y1=20, x2=30, y2=40)
script_drag = pw[-1]
check("Windows: trascinamento eseguito", "trascinamento" in esito, esito)
check("Windows: drag preme e rilascia",
      "mouse_event(2" in pw[-1] and "mouse_event(4" in pw[-1],
      pw[-1][:400])
check("Windows: drag parte e arriva",
      "SetCursorPos(10,20)" in pw[-1]
      and "SetCursorPos(30,40)" in pw[-1], pw[-1][:400])
check("drag: coordinate non intere rifiutate",
      "interi" in drag(x1="a", y1=20, x2=30, y2=40))
if ps:
    for etichetta, script in (("doppio click", script_doppio),
                              ("trascinamento", script_drag)):
        errore = errore_sintassi_powershell(ps, script)
        check(f"PowerShell: sintassi {etichetta} valida", not errore,
              errore[:300])

C.LINUX = True
C._comando_linux = lambda nome: "/usr/bin/xdotool" if nome == "xdotool" else ""
linux.clear()
C._run_linux = lambda argv, timeout=30: (linux.append(argv) or (0, "", ""))
esito = click(x=10, y=20, doppio=True)
check("Linux: doppio click eseguito", "doppio click" in esito, esito)
check("Linux: xdotool click --repeat 2",
      linux[-1] == ["/usr/bin/xdotool", "mousemove", "10", "20",
                    "click", "--repeat", "2", "--delay", "100", "1"],
      str(linux[-1]))
esito = drag(x1=10, y1=20, x2=30, y2=40)
check("Linux: trascinamento eseguito", "trascinamento" in esito, esito)
check("Linux: xdotool mousedown/mouseup",
      linux[-1] == ["/usr/bin/xdotool", "mousemove", "10", "20",
                    "mousedown", "1", "mousemove", "--sync", "30", "40",
                    "mouseup", "1"], str(linux[-1]))

print("\n[9] Appunti")
C.LINUX = False
pw.clear()
C._run_pw = lambda script, timeout=30: (pw.append(script)
                                        or (0, "clipboard_ok", ""))
clip = r.get("computer_clipboard").handler
esito = clip(azione="copia")
script_copia = pw[-1]
check("Windows: copia negli appunti eseguita", "copiata" in esito, esito)
check("Windows: copia usa Ctrl+C", "SendWait('^c')" in pw[-1], pw[-1][:300])
esito = clip(azione="incolla")
script_incolla = pw[-1]
check("Windows: incolla dagli appunti eseguito", "incollato" in esito, esito)
check("Windows: incolla usa Ctrl+V", "SendWait('^v')" in pw[-1], pw[-1][:300])
check("clipboard: azione non valida rifiutata",
      "ERRORE" in clip(azione="strano"))
if ps:
    for etichetta, script in (("copia", script_copia),
                              ("incolla", script_incolla)):
        errore = errore_sintassi_powershell(ps, script)
        check(f"PowerShell: sintassi clipboard {etichetta} valida",
              not errore, errore[:300])

C.LINUX = True
C._comando_linux = lambda nome: "/usr/bin/xdotool" if nome == "xdotool" else ""
linux.clear()
C._run_linux = lambda argv, timeout=30: (linux.append(argv) or (0, "", ""))
esito = clip(azione="copia")
check("Linux: copia negli appunti eseguita", "copiata" in esito, esito)
check("Linux: xdotool ctrl+c",
      linux[-1] == ["/usr/bin/xdotool", "key", "--clearmodifiers", "ctrl+c"],
      str(linux[-1]))
esito = clip(azione="incolla")
check("Linux: incolla dagli appunti eseguito", "incollato" in esito, esito)
check("Linux: xdotool ctrl+v",
      linux[-1] == ["/usr/bin/xdotool", "key", "--clearmodifiers", "ctrl+v"],
      str(linux[-1]))

print("\n[10] Screenshot di una sola finestra")
finestra_shot = {"id": 101, "titolo": "Documento", "processo": "notepad",
                 "pid": 1, "x": 10, "y": 20,
                 "larghezza": 800, "altezza": 600}
C.LINUX = False
with tempfile.TemporaryDirectory() as tmp:
    uscita = Path(tmp) / "finestra.png"
    pw.clear()

    def fake_pw_shot(script: str, timeout: int = 30):
        pw.append(script)
        uscita.write_bytes(b"png")
        return 0, "800 x 600", ""

    C._run_pw = fake_pw_shot
    visti: list[tuple[str, str]] = []
    C._finestra_corrente = lambda t, p: (visti.append((t, p))
                                         or finestra_shot)
    C._scratch_path = lambda nome: uscita
    shot = r.get("computer_window_screenshot").handler
    esito = shot(nome_file="prova", titolo="Documento")
    check("Windows: screenshot finestra eseguito",
          "salvato" in esito and "finestra" in esito, esito)
    check("Windows: screenshot usa PrintWindow",
          "PrintWindow" in pw[-1] and "CopyFromScreen" not in pw[-1],
          pw[-1][:300])
    check("Windows: screenshot sceglie la finestra",
          bool(visti) and visti[-1] == ("Documento", ""), str(visti))
    if ps:
        errore = errore_sintassi_powershell(ps, pw[-1])
        check("PowerShell: sintassi screenshot finestra valida",
              not errore, errore[:300])

C.LINUX = True
with tempfile.TemporaryDirectory() as tmp:
    uscita = Path(tmp) / "finestra.png"
    linux.clear()

    def fake_linux_shot(argv: list[str], timeout: int = 30):
        linux.append(argv)
        uscita.write_bytes(b"png")
        return 0, "", ""

    C._run_linux = fake_linux_shot
    C._comando_linux = lambda nome: "/usr/bin/import" if nome == "import" else ""
    C._finestra_corrente = lambda t, p: finestra_shot
    C._scratch_path = lambda nome: uscita
    esito = shot(nome_file="prova.png")
    check("Linux: screenshot finestra eseguito", "salvato" in esito, esito)
    check("Linux: import usa solo la finestra",
          linux[-1] == ["/usr/bin/import", "-window", "101", str(uscita)],
          str(linux[-1]))

print("\n" + "=" * 60)
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
    sys.exit(1)
