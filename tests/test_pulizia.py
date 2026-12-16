"""La pulizia dei file temporanei creati dall'agente.

Verifica tre cose: gli screenshot finiscono nella cartella temporanea
dell'istanza e non nella radice del progetto; i file vecchi di quella
cartella vengono rimossi da soli; il registro dei file creati e il tool
`pulizia` cancellano solo quello che e' stato chiesto, mai i segreti.
"""

from __future__ import annotations

import base64
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TMP = tempfile.mkdtemp(prefix="orch_pulizia_")
DATI = os.path.join(TMP, "dati")
PROGETTO = os.path.join(TMP, "progetto")
os.makedirs(PROGETTO, exist_ok=True)
os.environ["ORCHESTRA_HOME"] = DATI
os.environ["ORCHESTRA_ROOT"] = PROGETTO
os.environ.pop("ORCHESTRA_PULIZIA_GIORNI", None)

from orchestra import piano, profili  # noqa: E402
from orchestra import pulizia  # noqa: E402
from orchestra.tools import default_registry  # noqa: E402
from orchestra.tools import computer as computer_mod  # noqa: E402

PASS, FAIL = [], []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def invecchia(p: Path, giorni: int) -> None:
    vecchio = time.time() - giorni * 86400
    os.utime(p, (vecchio, vecchio))


PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4"
    "2mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)

try:
    print("\n[1] Screenshot nella cartella temporanea dell'istanza")
    tmp = pulizia.cartella_temporanea()
    check("e' dentro la cartella dati",
          pulizia.e_temporaneo(tmp),
          str(tmp))
    fuori = pulizia.percorso_temporaneo("../../fuori.png")
    check("un nome con .. non esce dalla cartella",
          fuori.parent == tmp and fuori.name == "fuori.png",
          str(fuori))
    check("_scratch_path usa la cartella temporanea",
          computer_mod._scratch_path("schermo.png").parent == tmp,
          str(computer_mod._scratch_path("schermo.png")))
    shot = tmp / "prova_vista.png"
    shot.write_bytes(PNG_1PX)
    r = default_registry()
    vis = r.get("screenshot_view").handler(nome_file=str(shot))
    check("screenshot_view legge dalla cartella temporanea",
          isinstance(vis, object) and bool(getattr(vis, "immagini", [])),
          str(getattr(vis, "text", ""))[:80])

    print("\n[2] Pulizia automatica all'avvio")
    vecchio = tmp / "vecchio.png"
    vecchio.write_bytes(b"x" * 10)
    invecchia(vecchio, 10)
    sub = tmp / "sotto"
    sub.mkdir(exist_ok=True)
    vecchio2 = sub / "vecchio2.png"
    vecchio2.write_bytes(b"y" * 10)
    invecchia(vecchio2, 10)
    fresco = tmp / "fresco.png"
    fresco.write_bytes(b"z")
    esito = pulizia.automatica()
    check("rimuove i file vecchi", not vecchio.exists() and not vecchio2.exists(),
          str(esito))
    check("tiene quelli recenti", fresco.exists())
    check("dice quanti ne ha rimossi", len(esito["rimossi"]) >= 2,
          str(esito))
    os.environ["ORCHESTRA_PULIZIA_GIORNI"] = "0"
    altro = tmp / "resta.png"
    altro.write_bytes(b"q")
    invecchia(altro, 30)
    spenta = pulizia.automatica()
    check("con ORCHESTRA_PULIZIA_GIORNI=0 non tocca niente",
          not spenta["attiva"] and altro.exists(), str(spenta))
    os.environ.pop("ORCHESTRA_PULIZIA_GIORNI", None)

    print("\n[3] Il registro dei file creati")
    scrivi = r.get("write_file").handler
    esito_w = scrivi(path="nuovo.txt", content="ciao")
    check("write_file crea il file", "creato" in esito_w.lower(), esito_w)
    creato = Path(PROGETTO) / "nuovo.txt"
    voci = pulizia.candidati(PROGETTO, giorni=7)
    check("un file appena creato non e' ancora candidato",
          all(Path(v["percorso"]) != creato for v in voci), str(voci))
    invecchia(creato, 10)
    voci = pulizia.candidati(PROGETTO, giorni=7)
    tipi = {Path(v["percorso"]).name: v["tipo"] for v in voci}
    check("dopo 10 giorni il file creato e' candidato",
          tipi.get("nuovo.txt") == "creato", str(tipi))
    esito_p = pulizia.pulisci(PROGETTO, giorni=7, applica=True)
    check("la pulizia lo cancella", not creato.exists(), str(esito_p))
    check("e lo toglie dal registro",
          all(Path(v["percorso"]) != creato
              for v in pulizia.candidati(PROGETTO, giorni=0)))
    esistente = Path(PROGETTO) / "esistente.txt"
    esistente.write_text("mio", encoding="utf-8")
    scrivi(path="esistente.txt", content="aggiornato")
    invecchia(esistente, 10)
    nomi_reg = {Path(v["percorso"]).name
                for v in pulizia.candidati(PROGETTO, giorni=7)}
    check("un file che c'era gia' non entra nel registro",
          "esistente.txt" not in nomi_reg, str(nomi_reg))
    esito_off = r.get("office").handler(
        azione="scrivi", percorso="tabella.xlsx",
        righe=[["nome", "valore"], ["a", 1]])
    tabella = Path(PROGETTO) / "tabella.xlsx"
    invecchia(tabella, 10)
    tipi_off = {Path(v["percorso"]).name: v["tipo"]
               for v in pulizia.candidati(PROGETTO, giorni=7)}
    check("office registra il file creato",
          "creato" in esito_off.lower()
          and tipi_off.get("tabella.xlsx") == "creato",
          esito_off[:120] + " " + str(tipi_off))
    pulizia.pulisci(PROGETTO, file=["tabella.xlsx"], applica=True)

    print("\n[4] Il tool pulizia: prima elenca, poi cancella con conferma")
    tool = r.get("pulizia")
    check("il tool e' registrato e attivo", tool in r.active)
    check("e' in tutti i profili",
          all("pulizia" in profili._PROFILI[p] for p in profili._PROFILI),
          str({p: "pulizia" in profili._PROFILI[p] for p in profili._PROFILI}))
    check("e' bloccato in modalita' piano", "pulizia" in piano.TOOL_CHE_CAMBIANO)
    scrivi(path="prova.txt", content="temporaneo")
    prova = Path(PROGETTO) / "prova.txt"
    invecchia(prova, 9)
    preview = tool.handler(azione="elenca", giorni=7)
    check("elenca mostra il candidato", "prova.txt" in preview, preview)
    check("elenca non cancella", prova.exists())
    senza = tool.handler(azione="pulisci", giorni=7)
    check("senza conferma non cancella", prova.exists() and "conferma" in senza.lower(),
          senza[:160])
    fatto = tool.handler(azione="pulisci", giorni=7, conferma=True)
    check("con conferma cancella", not prova.exists(), fatto)
    check("e lo dice", "Rimossi 1" in fatto, fatto)

    print("\n[5] Scansione per estensioni e file espliciti")
    vecchio_png = Path(PROGETTO) / "vecchio.png"
    vecchio_png.write_bytes(b"png")
    invecchia(vecchio_png, 9)
    nuovo_png = Path(PROGETTO) / "nuovo.png"
    nuovo_png.write_bytes(b"png")
    vecchio_txt = Path(PROGETTO) / "vecchio.txt"
    vecchio_txt.write_text("testo", encoding="utf-8")
    invecchia(vecchio_txt, 9)
    segreto = Path(PROGETTO) / ".env"
    segreto.write_text("OPENROUTER_API_KEY=x\n", encoding="utf-8")
    invecchia(segreto, 30)
    token = Path(PROGETTO) / "token.txt"
    token.write_text("segreto\n", encoding="utf-8")
    invecchia(token, 30)
    candidati = pulizia.candidati(PROGETTO, giorni=7, estensioni="png")
    nomi = {Path(v["percorso"]).name for v in candidati}
    check("per estensione trova il png vecchio",
          "vecchio.png" in nomi, str(nomi))
    check("non tocca il png recente", "nuovo.png" not in nomi, str(nomi))
    check("non tocca altre estensioni", "vecchio.txt" not in nomi, str(nomi))
    check("non tocca .env", ".env" not in nomi, str(nomi))
    per_tipo = {Path(v["percorso"]).name
                for v in pulizia.candidati(
                    PROGETTO, giorni=7, tipo="creato", estensioni="txt")}
    check("il filtro tipo vale anche per la scansione",
          "vecchio.txt" not in per_tipo and "token.txt" not in per_tipo,
          str(per_tipo))
    esito_est = pulizia.pulisci(
        PROGETTO, giorni=7, estensioni="png", applica=True)
    check("cancella solo il png vecchio",
          not vecchio_png.exists() and nuovo_png.exists()
          and vecchio_txt.exists() and segreto.exists(), str(esito_est))

    esplicito = Path(PROGETTO) / "fresco.tmp"
    esplicito.write_text("x", encoding="utf-8")
    out = tool.handler(azione="pulisci", file=["fresco.tmp"], conferma=True)
    check("un file esplicito si cancella subito", not esplicito.exists(), out)
    try:
        pulizia.candidati(PROGETTO, file=["../fuori.txt"])
        fuori_ok = False
    except ValueError:
        fuori_ok = True
    check("un percorso fuori dalla radice e' rifiutato", fuori_ok)
    for protetto in (".env", "token.txt"):
        try:
            pulizia.candidati(PROGETTO, file=[protetto])
            protetto_ok = False
        except ValueError:
            protetto_ok = True
        check(f"un file protetto e' rifiutato: {protetto}", protetto_ok)
    app_file = str(pulizia._RADICE_APP / "README.md")
    try:
        pulizia.candidati(PROGETTO, file=[app_file])
        app_ok = False
    except ValueError:
        app_ok = True
    check("un file dell'applicazione e' rifiutato", app_ok)

    print("\n[6] La cartella di lavoro stabile senza progetto attivo")
    from orchestra import progetti as progetti_mod
    from orchestra import dati as dati_mod
    from orchestra.tools import _guard
    from orchestra.permissions import Gate

    lavoro = Path(dati_mod.cartella_lavoro())
    check("la cartella lavoro e' dentro la cartella dati",
          lavoro == Path(DATI) / "lavoro", str(lavoro))
    check("ed e' separata da tmp/agente",
          not pulizia.e_temporaneo(lavoro)
          and lavoro != pulizia.cartella_temporanea(), str(lavoro))
    check("la cartella lavoro viene creata", lavoro.is_dir())

    vecchio_root = os.environ.pop("ORCHESTRA_ROOT", None)
    progetti_mod._set_root_sessione("", "")
    try:
        radice = _guard._root()
        check("senza progetto la root e' la cartella lavoro",
              radice == lavoro.resolve(), f"{radice} != {lavoro}")
        check("la root non e' la cartella di installazione",
              radice != pulizia._RADICE_APP, str(radice))
        check("_safe_path parte dalla cartella lavoro",
              _guard._safe_path("nota.txt").parent == lavoro.resolve(),
              str(_guard._safe_path("nota.txt")))
        gate_lavoro = Gate().root
        check("anche il gate parte dalla cartella lavoro",
              gate_lavoro == lavoro.resolve(), str(gate_lavoro))

        esito_lav = scrivi(path="prova_lavoro.txt", content="ciao")
        p_lav = lavoro / "prova_lavoro.txt"
        check("write_file senza progetto scrive nella cartella lavoro",
              p_lav.exists()
              and not (pulizia._RADICE_APP / "prova_lavoro.txt").exists(),
              esito_lav)

        progetti_mod._set_root_sessione(PROGETTO, "Progetto prova")
        check("un progetto attivo vince sulla cartella lavoro",
              _guard._root() == Path(PROGETTO).resolve(), str(_guard._root()))
        progetti_mod._set_root_sessione("", "")

        os.environ["ORCHESTRA_ROOT"] = PROGETTO
        check("ORCHESTRA_ROOT esplicito resta valido",
              _guard._root() == Path(PROGETTO).resolve(), str(_guard._root()))
    finally:
        progetti_mod._set_root_sessione("", "")
        if vecchio_root is None:
            os.environ.pop("ORCHESTRA_ROOT", None)
        else:
            os.environ["ORCHESTRA_ROOT"] = vecchio_root
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("\n" + "=" * 60)
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI: " + ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
