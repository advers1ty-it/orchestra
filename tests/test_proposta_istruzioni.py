"""La proposta di AGENTS.md: le cose imparate, offerte all'utente.

Il difetto che questi controlli prevengono: la memoria raccoglie fatti su
un progetto e l'apprendimento conta i comandi che funzionano, ma restano
solo li' — chi arriva dopo non li trova in AGENTS.md.

La proposta e' MECCANICA (niente modello, niente token) e non scrive
niente da sola: si mostra, l'utente corregge e salva, oppure scarta.
Qui si verifica: la soglia, la bozza, il non-insistere dopo uno scarto,
il non riproporre gli stessi fatti dopo un'accettazione.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time

TMP = tempfile.mkdtemp(prefix="orchestra_proposta_")
os.environ["ORCHESTRA_HOME"] = os.path.join(TMP, "dati")
os.makedirs(os.environ["ORCHESTRA_HOME"], exist_ok=True)
os.environ["ORCHESTRA_ROOT"] = TMP

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra import proposta_istruzioni as pi   # noqa: E402
from orchestra.memoria import memoria       # noqa: E402

PASS, FAIL = [], []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def sezione(titolo: str) -> None:
    print(f"\n== {titolo} ==")


def svuota() -> None:
    """Riparte da zero: memoria, apprendimento e stato delle proposte."""
    for p in (os.path.join(TMP, "dati", "proposte_istruzioni.json"),
              os.path.join(TMP, "dati", "apprendimento.json")):
        try:
            os.remove(p)
        except OSError:
            pass
    # La memoria si azzera riscrivendo l'intestazione: cancellare il file
    # lascerebbe la cache del singleton com'era, e i fatti nuovi
    # sembrerebbero duplicati di quelli vecchi. Si azzera anche il
    # confronto sull'mtime: due scritture nello stesso istante non si
    # distinguono, e la cache resterebbe quella di prima.
    m = memoria()
    m.scrivi_intestazione()
    m._ultimo_mtime = 0.0
    m._cache = ""
    m._visti = None
    m._cache_fatti_chiave = None
    m._rileggi_se_cambiato()


FATTI_DIVERSI = [
    "il deploy passa da tools/rilascia.py e non da git push",
    "le migrazioni del database stanno in orchestra/migrazioni",
    "la porta di sviluppo e 8737 e non si cambia",
    "i test girano con python tests/run_all.py",
    "il frontend e diviso in moduli sotto orchestra/web",
    "le chiavi stanno nel .env e non nel codice",
    "il branch di lavoro e master",
    "gli screenshot di prova finiscono in tmp",
    "la cronologia utente non si tocca nei test",
    "il rilascio pubblica tag e release, chiedere prima",
    "la memoria si cerca con il tool memoria prima di chiedere",
    "i piani si scrivono in plans e non nel codice",
]


def aggiungi_fatti(progetto: str, quanti: int, da: int = 0) -> None:
    m = memoria()
    for i in range(da, da + quanti):
        m.aggiungi(FATTI_DIVERSI[i % len(FATTI_DIVERSI)], progetto=progetto)


def scrivi_comandi(quanti: int, volte: int = 3) -> None:
    firme = {}
    for i in range(quanti):
        firme[f"firma{i}"] = {
            "volte": volte,
            "comandi": [f"python tests/suite_{i}.py"],
        }
    with open(os.path.join(TMP, "dati", "apprendimento.json"), "w",
              encoding="utf-8") as f:
        json.dump({"firme": firme}, f)


# --------------------------------------------------------------------------
# 1. sotto la soglia non c'e' niente da proporre
# --------------------------------------------------------------------------
sezione("sotto la soglia")
svuota()
aggiungi_fatti("Alfa", 3)
check("3 fatti non bastano", pi.maturata("Alfa") is None)

# --------------------------------------------------------------------------
# 2. sopra la soglia, la proposta c'e' e la bozza e' meccanica
# --------------------------------------------------------------------------
sezione("sopra la soglia")
aggiungi_fatti("Alfa", 6, da=3)   # totale 9
proposta = pi.maturata("Alfa")
check("9 fatti bastano", proposta is not None)
if proposta:
    check("la bozza nomina il progetto", "Alfa" in proposta["testo"],
          proposta["testo"][:120])
    check("la bozza elenca i fatti", "run_all.py" in proposta["testo"])
    check("il motivo dice quanti fatti", "9" in proposta["motivo"],
          proposta["motivo"])
    check("i fatti di un altro progetto non entrano",
          "Beta" not in proposta["testo"])

# --------------------------------------------------------------------------
# 3. i comandi ricorrenti: da soli bastano, e compaiono nella bozza
# --------------------------------------------------------------------------
sezione("comandi ricorrenti")
svuota()
scrivi_comandi(3)
p2 = pi.maturata("Alfa")
check("3 comandi ricorrenti bastano", p2 is not None)
if p2:
    check("la bozza ha la sezione Comandi", "## Comandi" in p2["testo"])
    check("la bozza cita il comando", "python tests/suite_0.py" in p2["testo"])
scrivi_comandi(3, volte=1)
check("un comando visto una volta non basta", pi.maturata("Alfa") is None)

# --------------------------------------------------------------------------
# 4. dopo uno scarto si aspetta
# --------------------------------------------------------------------------
sezione("dopo uno scarto")
svuota()
aggiungi_fatti("Alfa", 9)
pi.segna("Alfa", "scartata")
check("scartata da poco: non si ripropone", pi.maturata("Alfa") is None)
# Sette giorni dopo, si ripropone.
stato = pi.leggi()
stato["progetti"]["alfa"]["proposta_il"] = time.time() - 8 * 86400
pi._scrivi(stato)
check("dopo una settimana si ripropone", pi.maturata("Alfa") is not None)

# --------------------------------------------------------------------------
# 5. dopo un'accettazione, gli stessi fatti non si ripropongono
# --------------------------------------------------------------------------
sezione("dopo un'accettazione")
svuota()
aggiungi_fatti("Alfa", 9)
pi.segna("Alfa", "accettata")
check("accettata con gli stessi fatti: niente proposta",
      pi.maturata("Alfa") is None)
aggiungi_fatti("Alfa", 1, da=9)
check("un fatto nuovo riapre la proposta", pi.maturata("Alfa") is not None)

# --------------------------------------------------------------------------
# 6. stato su disco: esiti separati per progetto, nomi normalizzati
# --------------------------------------------------------------------------
sezione("lo stato")
svuota()
aggiungi_fatti("Alfa", 9)
pi.segna("ALFA", "scartata")
check("il nome si normalizza in minuscolo",
      "alfa" in (pi.leggi().get("progetti") or {}))
check("lo stato di Alfa non tocca Beta", pi.maturata("Beta") is None)

# --------------------------------------------------------------------------
# 7. il filtro: la cronaca non entra nella proposta
# --------------------------------------------------------------------------
sezione("filtro dei fatti")
svuota()
m = memoria()
for f in [
    "il deploy passa da tools/rilascia.py e non da git push",
    "l'utente vuole confrontare i consumi con altri orchestratori",
    "Decisione ancora aperta: aggiungere la voce nel menu o no",
    "Resta da verificare se il fix e' stato applicato",
    "Commit e push richiesti per queste modifiche",
    "Suite frontend verde e test passati",
    "Il working tree contiene due modifiche non committate",
    "L'utente considera trova una ricerca e sostituisci una modifica",
    "Va deciso se esporre la convenzione al modello",
    "Da fare: verificare cosa non e' committato",
]:
    m.aggiungi(f, progetto="Filtro")
utili = pi._fatti_utili("Filtro")
check("la cronaca resta fuori dalla proposta", len(utili) == 1, str(utili))
check("il fatto di conoscenza resta", any("rilascia.py" in u for u in utili))

svuota()
m = memoria()
m.aggiungi("la porta di sviluppo e 8737 e non si cambia", progetto="Dup")
m.aggiungi("La porta di sviluppo e 8737 e non si cambia.", progetto="Dup")
m.aggiungi("la porta di sviluppo e 8737 e non si cambia mai", progetto="Dup")
check("lo stesso fatto scritto due volte entra una volta",
      len(pi._fatti_utili("Dup")) == 1, str(pi._fatti_utili("Dup")))

# --------------------------------------------------------------------------
# 8. il tetto: la proposta resta leggibile
# --------------------------------------------------------------------------
sezione("tetto della proposta")
svuota()
m = memoria()
# Righe scritte a mano: `aggiungi` unisce i fatti troppo simili, e qui
# servono 200 fatti distinti per superare il tetto.
righe = [
    f"- convenzione {i:03d}: le righe di codice stanno sotto gli ottanta "
    f"caratteri e i nomi sono in italiano [progetto:Tetto]"
    for i in range(200)
]
m.scrivi("## Fatti\n\n" + "\n".join(righe) + "\n")
testo = pi.bozza("Tetto")
check("la proposta non supera il tetto",
      len(testo) <= pi.TETTO_CARATTERI, f"{len(testo)} caratteri")
check("il tetto dice quanti fatti restano fuori", "… e altri" in testo)
check("i fatti che ci stanno sono elencati", "- convenzione 000" in testo)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
