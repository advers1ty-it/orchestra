"""Sandbox dei comandi: configurazione, backend e prova reale.

Tre livelli, perche' questa funzione tocca il sistema operativo:

1. spenta di default: nessun cambio di comportamento e nessun backend
   richiesto;
2. accesa senza backend: il comando viene RIFIUTATO, non eseguito senza
   protezione (fail-closed);
3. accesa con backend: il comando scrive dentro la cartella di lavoro,
   non legge i file fuori, eredita un ambiente minimo, rispetta il
   timeout e si ferma con l'annullamento.

La prova reale gira con il backend della piattaforma: AppContainer su
Windows, bubblewrap su Linux (se installato; altrimenti la parte reale
si salta e le altre suite restano verdi).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time

_RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _RADICE)

# Mai nella cronologia vera dell'utente.
_TMP_DATI = tempfile.mkdtemp(prefix="sandbox-dati-")
os.environ["ORCHESTRA_HOME"] = _TMP_DATI

from orchestra import sandbox  # noqa: E402

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


_salvati = {k: os.environ.get(k) for k in (
    "ORCHESTRA_SANDBOX", "ORCHESTRA_SANDBOX_RETE", "ORCHESTRA_SANDBOX_EXTRA",
    "ORCHESTRA_BWRAP", "ORCHESTRA_ROOT")}


def _metti_env(valori: dict) -> None:
    for k, v in valori.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


print("\n[1] Spenta di default")
_metti_env({"ORCHESTRA_SANDBOX": None, "ORCHESTRA_SANDBOX_RETE": None,
            "ORCHESTRA_BWRAP": None, "ORCHESTRA_SANDBOX_EXTRA": None})
check("senza variabile la sandbox e' spenta", sandbox.attivo() is False)
check("e non dichiara motivi di errore",
      sandbox.motivo_non_disponibile() == "")
# La sandbox letta dal .env dell'istanza: ORCHESTRA_HOME e' la nostra
# cartella di test, quindi non si tocca la configurazione vera.
with open(os.path.join(_TMP_DATI, ".env"), "w", encoding="utf-8") as _f:
    _f.write("ORCHESTRA_SANDBOX=1\n"
             "ORCHESTRA_SANDBOX_EXTRA=uno" + os.pathsep + "due\n")
check("ORCHESTRA_SANDBOX=1 nel .env accende la sandbox",
      sandbox.attivo() is True)
check("ORCHESTRA_SANDBOX_EXTRA nel .env si legge",
      sandbox.extra_utente() == ["uno", "due"], str(sandbox.extra_utente()))
os.remove(os.path.join(_TMP_DATI, ".env"))
# Senza sandbox popen non deve mai eseguire un processo normale.
try:
    sandbox.popen([sys.executable, "-c", "print('fuori')"],
                  radice=_TMP_DATI)
    rifiutato = False
except RuntimeError:
    rifiutato = True
check("spenta: popen rifiuta invece di eseguire fuori sandbox", rifiutato)

print("\n[2] Accesa senza backend: il comando si rifiuta, non parte scoperto")
if os.name != "nt":
    _metti_env({"ORCHESTRA_SANDBOX": "1",
                "ORCHESTRA_BWRAP": "/percorso/inesistente/bwrap"})
    if sys.platform.startswith("linux"):
        motivo = sandbox.motivo_non_disponibile()
        check("un ORCHESTRA_BWRAP errato si spiega nel motivo",
              "ORCHESTRA_BWRAP" in motivo and "inesistente" in motivo,
              motivo)
        # Senza override il motivo deve nominare il pacchetto: qui bwrap
        # puo' esserci, quindi si simula la sua assenza per un istante.
        _bwrap_vero = sandbox._bwrap
        sandbox._bwrap = lambda: ""
        _metti_env({"ORCHESTRA_BWRAP": None})
        motivo_senza = sandbox.motivo_non_disponibile()
        sandbox._bwrap = _bwrap_vero
        _metti_env({"ORCHESTRA_BWRAP": "/percorso/inesistente/bwrap"})
        check("senza bubblewrap il motivo lo nomina",
              "bubblewrap" in motivo_senza, motivo_senza)
        try:
            sandbox.popen(["true"], radice=_TMP_DATI)
            rifiutato = False
        except RuntimeError:
            rifiutato = True
        check("senza backend popen rifiuta invece di eseguire", rifiutato)
        from orchestra import tools as T
        T.set_permission_gate(None)
        os.environ["ORCHESTRA_ROOT"] = _TMP_DATI
        sh = T.default_registry().get("run_shell")
        r = sh.handler("echo non-deve-partire")
        check("run_shell rifiuta invece di eseguire",
              "NON ESEGUITO" in r and "non-deve-partire" not in r.split("\n")[0],
              r[:120])
    else:
        motivo = sandbox.motivo_non_disponibile()
        check("fuori da Linux/Windows la sandbox non e' disponibile",
              "solo su Linux" in motivo or "Windows" in motivo, motivo)
else:
    print("  SKIP — su Windows il backend e' sempre presente (AppContainer)")

print("\n[3] La riga di comando di bubblewrap (Linux)")
_metti_env({"ORCHESTRA_SANDBOX": "1", "ORCHESTRA_BWRAP": None,
            "ORCHESTRA_SANDBOX_EXTRA": None})
rad = "/home/prova/progetto"
args = sandbox._argomenti_bwrap(
    ["/bin/sh", "-c", "echo ciao"], rad, cwd=rad,
    rete_ok=True, extra=[])
testo = " ".join(args)
check("separa i namespace", "--unshare-all" in args)
check("con rete lascia la rete", "--share-net" in args)
check("la radice e' in scrittura", "--bind" in args
      and args[args.index("--bind") + 1] == rad
      and args[args.index("--bind") + 2] == rad, testo[:200])
check("crea le cartelle padre della radice",
      "--dir" in args and "/home/prova" in args, testo[:200])
check("monta il sistema in sola lettura",
      "--ro-bind" in args and "/usr" in args, testo[:200])
check("chiude con il comando dopo --",
      args[-4:] == ["--", "/bin/sh", "-c", "echo ciao"], str(args[-4:]))
args2 = sandbox._argomenti_bwrap(
    ["/bin/sh", "-c", "echo ciao"], rad, cwd=rad,
    rete_ok=False, extra=[])
check("senza rete non c'e' --share-net", "--share-net" not in args2)
check("la home del comando diventa /tmp",
      sandbox._env_bwrap({"HOME": "/home/prova"})["HOME"] == "/tmp")
args3 = sandbox._argomenti_bwrap(
    ["/bin/sh", "-c", "true"], rad, cwd=rad, rete_ok=True,
    extra=[rad + "/dentro", "/home/prova/altro"])
check("un extra fuori dalla radice si monta in sola lettura",
      "--ro-bind" in args3 and "/home/prova/altro" in args3, " ".join(args3))
check("un extra dentro la radice non viene doppiato",
      rad + "/dentro" not in args3, " ".join(args3))

print("\n[4] Prova reale con il backend della piattaforma")


def _prova_reale_posix(radice: str) -> None:
    _metti_env({"ORCHESTRA_SANDBOX": "1", "ORCHESTRA_BWRAP": None,
                "ORCHESTRA_SANDBOX_RETE": "1"})
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
           "HOME": "/home/utente-non-visibile"}
    interno = os.path.join(radice, "dentro.txt")
    with open(interno, "w", encoding="utf-8") as f:
        f.write("DENTRO-OK\n")
    cp = sandbox.esegui(["/bin/sh", "-lc", "cat dentro.txt"],
                        radice=radice, env=env, timeout=30)
    check("legge il file dentro la cartella di lavoro",
          cp.returncode == 0 and "DENTRO-OK" in (cp.stdout or ""),
          f"{cp.returncode} {cp.stdout!r} {cp.stderr!r}")
    cp = sandbox.esegui(
        ["/bin/sh", "-lc", "echo scritto > nuovo.txt && cat nuovo.txt"],
        radice=radice, env=env, timeout=30)
    check("scrive nella cartella di lavoro",
          cp.returncode == 0 and "scritto" in (cp.stdout or ""),
          f"{cp.returncode} {cp.stdout!r} {cp.stderr!r}")
    fuori = tempfile.mkdtemp(prefix="sandbox-fuori-")
    segreto = os.path.join(fuori, "segreto.txt")
    with open(segreto, "w", encoding="utf-8") as f:
        f.write("SEGRETO-UTENTE\n")
    try:
        cp = sandbox.esegui(["/bin/sh", "-lc",
                             "cat " + segreto + " ; echo fine"],
                            radice=radice, env=env, timeout=30)
        check("un file fuori dalla radice non si legge",
              "SEGRETO-UTENTE" not in (cp.stdout or "")
              and "SEGRETO-UTENTE" not in (cp.stderr or ""),
              f"{cp.stdout!r} {cp.stderr!r}")
    finally:
        shutil.rmtree(fuori, ignore_errors=True)
    # La home vera non esiste dentro la sandbox.
    cp = sandbox.esegui(["/bin/sh", "-lc", "test -e \"$HOME/../..\" ; "
                         "echo home=$HOME"], radice=radice, env=env,
                        timeout=30)
    check("HOME e' /tmp nella sandbox", "home=/tmp" in (cp.stdout or ""),
          repr(cp.stdout))
    # Timeout e annullamento.
    proc = sandbox.popen(["/bin/sh", "-lc", "sleep 30"], radice=radice,
                         env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, encoding="utf-8",
                         errors="replace")
    try:
        proc.communicate(timeout=1)
        check("il timeout scatta", False, "comando finito subito")
    except subprocess.TimeoutExpired:
        sandbox.termina(proc)
        try:
            proc.wait(timeout=5)
            check("il timeout scatta e il processo muore", True)
        except subprocess.TimeoutExpired:
            check("il timeout scatta e il processo muore", False,
                  "ancora vivo dopo il kill")


def _prova_reale_windows(radice: str) -> None:
    _metti_env({"ORCHESTRA_SANDBOX": "1", "ORCHESTRA_SANDBOX_RETE": "1"})
    env = {"SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
           "PATH": os.environ.get("PATH", ""),
           "COMSPEC": os.environ.get("COMSPEC",
                                     r"C:\Windows\System32\cmd.exe")}
    with open(os.path.join(radice, "dentro.txt"), "w",
              encoding="utf-8") as f:
        f.write("DENTRO-OK")
    cp = sandbox.esegui(["cmd.exe", "/c", "type dentro.txt"], radice=radice,
                        env=env, timeout=30)
    check("legge il file dentro la cartella di lavoro",
          cp.returncode == 0 and "DENTRO-OK" in (cp.stdout or ""),
          f"{cp.returncode} {cp.stdout!r} {cp.stderr!r}")
    cp = sandbox.esegui(
        ["cmd.exe", "/c", "echo scritto > nuovo.txt && type nuovo.txt"],
        radice=radice, env=env, timeout=30)
    check("scrive nella cartella di lavoro",
          cp.returncode == 0 and "scritto" in (cp.stdout or ""),
          f"{cp.returncode} {cp.stdout!r} {cp.stderr!r}")
    check("il file scritto esiste davvero",
          os.path.isfile(os.path.join(radice, "nuovo.txt")))

    fuori = tempfile.mkdtemp(prefix="sandbox-fuori-")
    segreto = os.path.join(fuori, "segreto.txt")
    with open(segreto, "w", encoding="utf-8") as f:
        f.write("SEGRETO-UTENTE")
    try:
        cp = sandbox.esegui(["cmd.exe", "/c", f'type "{segreto}"'],
                            radice=radice, env=env, timeout=30)
        check("un file fuori dalla radice non si legge",
              cp.returncode != 0
              and "SEGRETO-UTENTE" not in (cp.stdout or "")
              and "SEGRETO-UTENTE" not in (cp.stderr or ""),
              f"{cp.returncode} {cp.stdout!r} {cp.stderr!r}")
        cp = sandbox.esegui(
            ["cmd.exe", "/c", f'echo x >> "{segreto}"'],
            radice=radice, env=env, timeout=30)
        with open(segreto, encoding="utf-8") as f:
            contenuto = f.read()
        check("un file fuori dalla radice non si scrive",
              cp.returncode != 0 and contenuto == "SEGRETO-UTENTE",
              f"{cp.returncode} {contenuto!r}")
    finally:
        shutil.rmtree(fuori, ignore_errors=True)

    # Standard input: pipe verso il processo sandbox.
    proc = sandbox.popen(
        ["cmd.exe", "/c", "set /p X= & call echo got-%X%"],
        radice=radice, env=env, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-8", errors="replace")
    out, err = proc.communicate(input="mario\n", timeout=20)
    check("stdin arriva al processo sandbox",
          proc.returncode == 0 and "got-mario" in (out or ""),
          f"{proc.returncode} {out!r} {err!r}")

    # Python (installato nel profilo utente) parte: il permesso di sola
    # lettura per la sua cartella viene concesso dal sandbox.
    cp = sandbox.esegui([sys.executable, "-c", "print(40+2)"],
                        radice=radice, env=env, timeout=30)
    check("python parte dentro la sandbox",
          cp.returncode == 0 and "42" in (cp.stdout or ""),
          f"{cp.returncode} {cp.stdout!r} {cp.stderr!r}")

    # Timeout e annullamento.
    proc = sandbox.popen([sys.executable, "-c",
                          "import time; time.sleep(30)"],
                         radice=radice, env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE)
    try:
        proc.communicate(timeout=1)
        check("il timeout scatta", False, "comando finito subito")
    except subprocess.TimeoutExpired:
        sandbox.termina(proc)
        try:
            proc.wait(timeout=5)
            check("il timeout scatta e il processo muore", True)
        except subprocess.TimeoutExpired:
            check("il timeout scatta e il processo muore", False,
                  "ancora vivo dopo il kill")

    # Anche i figli devono morire con il padre, pure se il Job Object non
    # e' assegnabile: un figlio scrive un battito, si ferma il padre e si
    # controlla che il battito si fermi.
    with open(os.path.join(radice, "figlio.py"), "w", encoding="utf-8") as f:
        f.write("import time\nwhile True:\n"
                "    open('battito.txt', 'w').write(str(time.time()))\n"
                "    time.sleep(0.2)\n")
    proc = sandbox.popen(
        [sys.executable, "-c",
         "import subprocess, sys, time\n"
         "subprocess.Popen([sys.executable, 'figlio.py'])\n"
         "time.sleep(60)\n"],
        radice=radice, env=env, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE)
    battito = os.path.join(radice, "battito.txt")
    partito = False
    for _ in range(100):
        if os.path.exists(battito) and os.path.getsize(battito) > 0:
            partito = True
            break
        time.sleep(0.2)
    if not partito:
        check("il figlio della prova parte", False, "battito assente")
        sandbox.termina(proc)
        proc.wait(timeout=5)
    else:
        sandbox.termina(proc)
        proc.wait(timeout=5)
        time.sleep(0.8)
        prima = os.path.getmtime(battito)
        time.sleep(1.5)
        check("fermare il processo chiude anche i figli",
              os.path.getmtime(battito) == prima,
              "il figlio continua a scrivere")

    # Attraverso il tool vero: policy, gate e output come sempre.
    from orchestra import tools as T
    vecchio_root = os.environ.get("ORCHESTRA_ROOT")
    os.environ["ORCHESTRA_ROOT"] = radice
    T.set_permission_gate(None)
    try:
        sh = T.default_registry().get("run_shell")
        r = sh.handler("echo uno && echo due")
        check("run_shell in sandbox esegue con cmd.exe",
              r.startswith("exit=0") and "uno" in r and "due" in r,
              r[:140])
        r = sh.handler("echo fatto > dal_tool.txt")
        check("run_shell in sandbox scrive nel progetto",
              "exit=0" in r
              and os.path.isfile(os.path.join(radice, "dal_tool.txt")),
              r[:140])
        # Processo in background (tool processo -> processi.avvia).
        from orchestra.tools import processi as pr
        es = pr.avvia("echo ciao-background", cwd=".", attesa=1.5)
        uscita = es.get("uscita") or ""
        check("processo avvia in sandbox e scrive il log",
              "ciao-background" in uscita,
              f"{es.get('errore')} {uscita[:80]!r}")
        es2 = pr.avvia(f'"{sys.executable}" -c "import time; time.sleep(20)"',
                       cwd=".", attesa=1.0)
        check("il processo lungo in background resta vivo",
              bool(es2.get("vivo")) and bool(es2.get("id")),
              f"{es2.get('errore')} {es2.get('uscita', '')[:80]!r}")
        if es2.get("id"):
            fermato = pr.ferma(es2["id"])
            check("ferma chiude il processo sandbox",
                  fermato.get("vivo") is False, str(fermato.get("stato")))
    finally:
        os.environ.pop("ORCHESTRA_ROOT", None)
        if vecchio_root is not None:
            os.environ["ORCHESTRA_ROOT"] = vecchio_root
        T.set_permission_gate(None)


if os.name == "nt":
    _rad = tempfile.mkdtemp(prefix="sandbox-reale-")
    try:
        _prova_reale_windows(_rad)
    finally:
        shutil.rmtree(_rad, ignore_errors=True)
        # I permessi concessi agli interpreti restano nel sistema: la
        # prova li toglie per non lasciare tracce sulla macchina.
        try:
            from orchestra import _sandbox_win
            _sandbox_win.revoca_permessi_extra()
        except Exception:  # noqa: S110, BLE001  # pulizia best-effort
            pass
elif sys.platform.startswith("linux"):
    if sandbox._bwrap():
        _rad = tempfile.mkdtemp(prefix="sandbox-reale-")
        try:
            _prova_reale_posix(_rad)
        finally:
            shutil.rmtree(_rad, ignore_errors=True)
    else:
        print("  SKIP — bubblewrap (bwrap) non installato: la parte reale "
              "Linux si salta")
else:
    print("  SKIP — nessun backend sandbox su questa piattaforma")

# Ripristina l'ambiente.
_metti_env(_salvati)
shutil.rmtree(_TMP_DATI, ignore_errors=True)

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
