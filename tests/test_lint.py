"""Il debito che ruff misura non deve crescere.

Perché esiste
-------------
Il 2 dicembre 2026 il runner è tornato verde su tutte le suite che possono
girare, e in CI. Il debito che l'audit aveva misurato — 505 `except
Exception`, 260 `except: pass`, import e variabili morti — non lo vedeva
però nessuno: senza un linter ogni commit poteva aggiungerne, e il primo ad
accorgersene sarebbe stato un guasto.

Qui non si ripulisce niente in un colpo. Si fissa una fotografia del debito
(`lint-baseline.json`) e si blocca lo SCOSTAMENTO, in tutte e due le
direzioni:

  * un rilievo in più               -> rosso;
  * un rilievo in meno              -> rosso, e si sistema rigenerando la
                                       fotografia con `--aggiorna`;
  * un `# noqa` nuovo senza motivo  -> rosso.

Perche' una discesa e' rossa e non "verde con un invito": se il conteggio
scende e la fotografia resta alta, quel margine diventa spazio libero per
un rilievo nuovo, che nessuno vedrebbe. La garanzia vale solo se il numero
scritto nel file e' quello vero, quindi la fotografia si abbassa nello
stesso momento in cui il debito cala — e `--aggiorna` e' il comando che lo
fa.

Perché una fotografia e non 380 `# noqa`: sarebbero 380 righe di «ho deciso
di non guardare», indistinguibili da un errore e illeggibili in review. Con
la fotografia il numero è scritto nel file, quindi il debito è visibile, e
per il codice nuovo la regola è una sola: si corregge, oppure si esenta con
`# noqa: CODICE  # perché` — e il perché è obbligatorio.

La fotografia è calibrata sulla versione di ruff in `requirements-dev.txt`:
con un'altra versione i conteggi non sono confrontabili, e il test lo dice
invece di dare un verde finto.

Rigenerarla dopo una pulizia vera:

    python tests/test_lint.py --aggiorna
"""

import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FOTOGRAFIA = os.path.join(ROOT, "lint-baseline.json")
SVILUPPO = os.path.join(ROOT, "requirements-dev.txt")

PASS, FAIL = [], []

# Le famiglie sorvegliate: se una di queste compare in un `noqa` senza
# motivo, il motivo manca. Le altre (es. `E402`, import dopo il codice che
# serve in mezza suite) non interessano a questo controllo.
FAMIGLIE = ("S110", "BLE001", "F", "E9", "B")

# Tutto quello che segue `noqa:` fino a fine riga, `#` compreso: il
# motivo può essere scritto in due modi, `# noqa: BLE001  # perché` e
# `# noqa: BLE001 perché`, e tagliare al primo `#` perderebbe il primo.
NOQA = re.compile(r"#\s*noqa\s*:\s*([^\n]+)")
CODICE = re.compile(r"^[A-Z]+[0-9]+$")


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def _comando():
    """Come invocare ruff: il binario, o il modulo dell'interprete corrente.

    Il modulo serve perché in CI ruff viene installato nell'interprete che
    lancia il test, e il binario può non essere sul PATH di quella shell.
    """
    trovato = shutil.which("ruff")
    if trovato:
        return [trovato]
    return [sys.executable, "-m", "ruff"]


def _versione(comando):
    try:
        esito = subprocess.run(comando + ["--version"], capture_output=True,
                               text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if esito.returncode != 0:
        return None
    parti = (esito.stdout or "").strip().split()
    return parti[-1] if parti else None


def _fissata():
    """La versione scritta in requirements-dev.txt: la fotografia vale per quella."""
    try:
        with open(SVILUPPO, encoding="utf-8") as f:
            testo = f.read()
    except OSError:
        return None
    trovato = re.search(r"^ruff==([0-9][\w.]*)$", testo, re.MULTILINE)
    return trovato.group(1) if trovato else None


def _rilievi(comando):
    """{codice: numero} e {codice: [primi esempi]} di quello che ruff vede."""
    esito = subprocess.run(
        comando + ["check", ".", "--no-cache", "--output-format", "json"],
        cwd=ROOT, capture_output=True, text=True, timeout=300,
        encoding="utf-8", errors="replace")
    if esito.returncode not in (0, 1):
        return None, (esito.stderr or "").strip()[:300]
    try:
        dati = json.loads(esito.stdout or "[]")
    except json.JSONDecodeError as e:
        return None, f"uscita non JSON da ruff: {e}"
    conteggio, esempi = {}, {}
    for v in dati:
        codice = v.get("code") or "?"
        conteggio[codice] = conteggio.get(codice, 0) + 1
        posizione = (v.get("location") or {}).get("row", "?")
        esempi.setdefault(codice, []).append(
            f"{v.get('filename', '?')}:{posizione}")
    return (conteggio, esempi), None


def _famiglia(codice):
    if codice in ("S110", "BLE001"):
        return codice
    if codice.startswith("E9"):
        return "E9"
    if codice.startswith("F"):
        return "F"
    if codice.startswith("B"):
        return "B"
    return None


def _noqa_senza_motivo(comando):
    """Quanti `# noqa: CODICE` dei codici sorvegliati non spiegano il perché.

    Un motivo è un token che non è un codice: `# noqa: BLE001  # il test
    deve continuare` ha un motivo, `# noqa: BLE001` non ce l'ha.
    """
    esito = subprocess.run(
        comando + ["check", ".", "--no-cache", "--show-files"],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
        encoding="utf-8", errors="replace")
    if esito.returncode != 0:
        return None, (esito.stderr or "").strip()[:300]
    conteggio, esempi = {}, {}
    for riga in (esito.stdout or "").splitlines():
        percorso = riga.strip()
        if not percorso.endswith(".py"):
            continue
        if os.path.basename(percorso) == os.path.basename(__file__):
            # Gli esempi di `noqa` in questo file sono testo che spiega il
            # controllo, non direttive da contare.
            continue
        try:
            with open(percorso, encoding="utf-8") as f:
                testo = f.read()
        except OSError:
            continue
        for numero, riga_testo in enumerate(testo.splitlines(), 1):
            for trovato in NOQA.finditer(riga_testo):
                codici = [c.strip() for c in trovato.group(1).split(",") if c.strip()]
                if any(not CODICE.match(c) for c in codici):
                    continue  # c'è un motivo
                for c in codici:
                    famiglia = _famiglia(c)
                    if famiglia:
                        conteggio[famiglia] = conteggio.get(famiglia, 0) + 1
                        esempi.setdefault(famiglia, []).append(
                            f"{percorso}:{numero}")
    return (conteggio, esempi), None


def _leggi_fotografia():
    try:
        with open(FOTOGRAFIA, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        return {"errore": str(e)}


def _scrivi_fotografia(versione, rilievi, noqa):
    dati = {
        "ruff": versione,
        "rilievi": dict(sorted(rilievi.items())),
        "noqa_senza_motivo": dict(sorted(noqa.items())),
    }
    with open(FOTOGRAFIA, "w", encoding="utf-8", newline="\n") as f:
        json.dump(dati, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    return dati


def _differenza(atteso, attuale, esempi, quanti=5):
    """I codici cresciuti, con il primo pugno di posizioni nuove.

    Il confronto è per codice e sul NUMERO, non sulle posizioni: spostare
    una funzione cambia le righe di tutti i rilievi che contiene, e un test
    che confronta le posizioni sarebbe rosso a ogni refactor. Le posizioni
    servono solo a dire dove guardare.

    Torna False se qualcosa è cresciuto. Le discese non si guardano qui: le
    controlla il punto [4], perché anche loro sono uno scostamento.
    """
    cresciuti = {c: (atteso.get(c, 0), n) for c, n in attuale.items()
                 if n > atteso.get(c, 0)}
    for codice, (prima, adesso) in sorted(cresciuti.items()):
        where = ", ".join(esempi.get(codice, [])[:quanti])
        print(f"    {codice}: {prima} -> {adesso}  ({where})")
    return not cresciuti


print("[1] Ruff c'è, ed è la versione della fotografia")
comando = _comando()
versione = _versione(comando)
if versione is None:
    print("RUFF NON DISPONIBILE: installa requirements-dev.txt "
          "(python -m pip install -r requirements-dev.txt)")
    sys.exit(1)
fissata = _fissata()
check("la versione fissata si legge", bool(fissata), str(fissata))
if fissata and versione != fissata:
    print(f"RUFF NON ALLINEATO: la fotografia è calibrata su {fissata}, "
          f"qui c'è {versione}. Allinea requirements-dev.txt, oppure "
          f"rigenera con --aggiorna.")
    sys.exit(1)
check(f"ruff {versione}", True)

aggiorna = "--aggiorna" in sys.argv
fotografia = _leggi_fotografia() if not aggiorna else {}
if "errore" in fotografia:
    print(f"  FAIL la fotografia si legge — {fotografia['errore']}")
    FAIL.append("la fotografia si legge")
    sys.exit(1)

print("\n[2] I rilievi non sono cresciuti")
risultato, errore = _rilievi(comando)
if risultato is None:
    check("ruff risponde", False, errore or "")
    sys.exit(1)
rilievi, esempi = risultato
totale = sum(rilievi.values())
print("    " + (", ".join(f"{c} {n}" for c, n in sorted(rilievi.items()))
                or "nessun rilievo"))
if not aggiorna:
    check(f"{totale} rilievi, nessuno oltre la fotografia",
          _differenza(fotografia.get("rilievi", {}), rilievi, esempi))

print("\n[3] I `noqa` dei codici sorvegliati spiegano il perché")
risultato, errore = _noqa_senza_motivo(comando)
if risultato is None:
    check("ruff elenca i file", False, errore or "")
    sys.exit(1)
noqa, esempi_noqa = risultato
totale_noqa = sum(noqa.values())
print("    " + (", ".join(f"{c} {n}" for c, n in sorted(noqa.items()))
                or "nessun noqa senza motivo"))
if not aggiorna:
    check(f"{totale_noqa} noqa senza motivo, nessuno oltre la fotografia",
          _differenza(fotografia.get("noqa_senza_motivo", {}), noqa,
                      esempi_noqa))

if aggiorna:
    dati = _scrivi_fotografia(versione, rilievi, noqa)
    print(f"\nFotografia scritta in {os.path.basename(FOTOGRAFIA)}: "
          f"{totale} rilievi, {totale_noqa} noqa senza motivo")
    print("Aggiorna requirements-dev.txt se hai cambiato versione di ruff.")
    sys.exit(0)

print("\n[4] La fotografia è al livello giusto: se il debito scende, si rigenera")
bassi = []
for sezione, attuale in (("rilievi", rilievi), ("noqa_senza_motivo", noqa)):
    for codice, numero in attuale.items():
        if numero < fotografia.get(sezione, {}).get(codice, 0):
            bassi.append(f"{sezione}.{codice}")
for sezione in ("rilievi", "noqa_senza_motivo"):
    for codice in fotografia.get(sezione, {}):
        if codice not in (rilievi if sezione == "rilievi" else noqa):
            bassi.append(f"{sezione}.{codice}")
check("nessun conteggio è sceso senza rigenerare la fotografia", not bassi,
      f"scesi: {', '.join(sorted(bassi)[:6])} — rilancia "
      "`python tests/test_lint.py --aggiorna`, altrimenti il margine "
      "resta libero per un rilievo nuovo")

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
    print("Un rilievo nuovo si corregge, oppure si esenta con "
          "`# noqa: CODICE  # perché`.")
    print("Un conteggio sceso si fotografa con "
          "`python tests/test_lint.py --aggiorna`.")
sys.exit(1 if FAIL else 0)
