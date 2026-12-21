"""Backup e ripristino: un archivio che si puo' davvero riaprire.

La parte che conta non e' "lo zip esiste": e' che il database dentro lo
zip contenga le ultime scritture, e che il ripristino rimetta i file
senza lasciare mezzi dati. Per questo il test apre il .db ripristinato e
ci legge una riga, invece di controllare solo i nomi.
"""

import io
import json
import os
import sqlite3
import sys
import tempfile
import urllib.parse
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import orchestra.backup as bkp  # noqa: E402

_conta = 0
_falliti: list[str] = []


def check(nome: str, cond: bool, extra: str = "") -> None:
    global _conta
    if cond:
        _conta += 1
        print(f"  OK  {nome}")
    else:
        _falliti.append(nome)
        print(f"  FAIL  {nome}" + (f" — {extra}" if extra else ""))


def casa_nuova() -> str:
    casa = tempfile.mkdtemp(prefix="orch-backup-")
    os.environ["ORCHESTRA_HOME"] = casa
    bkp.ENV_PATH = os.path.join(casa, ".env")
    return casa


def _db_con_riga(percorso: str) -> str | None:
    con = sqlite3.connect(percorso)
    try:
        riga = con.execute("SELECT testo FROM turni LIMIT 1").fetchone()
        return riga[0] if riga else None
    finally:
        con.close()


def _prepara(casa: str) -> None:
    with open(os.path.join(casa, "memory.md"), "w", encoding="utf-8") as f:
        f.write("# memoria\nricordo questo\n")
    con = sqlite3.connect(os.path.join(casa, "storico.db"))
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA wal_autocheckpoint=0")
        con.execute("CREATE TABLE turni (testo TEXT)")
        con.execute("INSERT INTO turni VALUES ('una risposta che deve sopravvivere')")
        con.commit()
        # La connessione resta aperta: le ultime scritture sono nel WAL,
        # non ancora nel .db. E' il caso che una copia con shutil perde.
    finally:
        con.close()


print("[1] crea: lo zip contiene i dati, e il database e' completo")
casa = casa_nuova()
_prepara(casa)
esito = bkp.crea("", con_chiavi=False)
archivio = esito["percorso"]
check("lo zip esiste", os.path.isfile(archivio), archivio)
check("sta nella cartella backup della home",
      os.path.dirname(archivio) == os.path.join(casa, "backup"), archivio)
with zipfile.ZipFile(archivio) as z:
    nomi = z.namelist()
    check("c'e' il manifesto", "MANIFEST.json" in nomi)
    check("c'e' la memoria", "dati/memory.md" in nomi)
    check("c'e' lo storico", "dati/storico.db" in nomi)
    check("niente journal -wal nello zip",
          not any(n.endswith("-wal") for n in nomi), str(nomi))
    with tempfile.TemporaryDirectory() as tmp:
        z.extract("dati/storico.db", tmp)
        letto = _db_con_riga(os.path.join(tmp, "dati", "storico.db"))
    check("la riga scritta prima del backup c'e' ancora",
          letto == "una risposta che deve sopravvivere", repr(letto))
    check("il manifesto dichiara la versione",
          b'"versione"' in z.read("MANIFEST.json"))
check("l'archivio appena creato e' ammesso al ripristino web",
      bkp.archivio_ammesso(archivio), archivio)
estraneo = os.path.join(casa, "estraneo.zip")
with zipfile.ZipFile(estraneo, "w") as z:
    z.writestr("x.txt", "x")
check("un archivio fuori elenco non e' ammesso",
      not bkp.archivio_ammesso(estraneo), estraneo)

print("[2] elenco: dice cosa salva, e non elenca i journal")
voci = {v["nome"] for v in bkp.elenco(con_chiavi=False)}
check("memory.md nell'elenco", "memory.md" in voci, str(voci))
check("nessun -wal nell'elenco", not any(v.endswith("-wal") for v in voci), str(voci))

print("[3] ripristina: i file tornano in una home vuota")
prima = archivio
casa2 = casa_nuova()
# Un dato vecchio: il ripristino deve salvarlo prima di sovrascrivere.
with open(os.path.join(casa2, "vecchio.txt"), "w", encoding="utf-8") as f:
    f.write("questo c'era prima")
esito2 = bkp.ripristina(prima, con_chiavi=False)
check("ha scritto i file", esito2["ripristinati"] >= 2, str(esito2))
check("memory.md ripristinata",
      os.path.isfile(os.path.join(casa2, "memory.md")))
check("storico.db ripristinato e leggibile",
      _db_con_riga(os.path.join(casa2, "storico.db")) ==
      "una risposta che deve sopravvivere")
check("la sicurezza esiste prima del ripristino",
      os.path.isfile(esito2["sicurezza"]), esito2["sicurezza"])

print("[4] ripristina: rifiuta un archivio che non e' un backup")
straniero = os.path.join(casa2, "straniero.zip")
with zipfile.ZipFile(straniero, "w") as z:
    z.writestr("x.txt", "ciao")
try:
    bkp.ripristina(straniero, con_chiavi=False)
    check("archivio estraneo rifiutato", False, "nessuna eccezione")
except RuntimeError as e:
    check("archivio estraneo rifiutato", "MANIFEST" in str(e), str(e))
check("nessun file estraneo scritto",
      not os.path.exists(os.path.join(casa2, "x.txt")))

print("[5] ripristina: non esce dalla cartella dati")
cattivo = os.path.join(casa2, "cattivo.zip")
with zipfile.ZipFile(cattivo, "w") as z:
    z.writestr("MANIFEST.json", '{"formato": 1, "versione": "x", "file": []}')
    z.writestr("dati/../fuggito.txt", "non doveva finire qui")
try:
    bkp.ripristina(cattivo, con_chiavi=False)
    check("archivio con percorso che esce rifiutato", False, "nessuna eccezione")
except RuntimeError as e:
    check("archivio con percorso che esce rifiutato", "non contiene dati" in str(e), str(e))
check("il file fuori posto non e' stato scritto",
      not os.path.exists(os.path.join(casa2, "fuggito.txt")))

print("[5b] ripristina: un dati/.env non entra senza chiavi")
casa_env = casa_nuova()
with open(os.path.join(casa_env, "memory.md"), "w", encoding="utf-8") as f:
    f.write("memoria\n")
iniettato = os.path.join(casa_env, "iniettato.zip")
with zipfile.ZipFile(iniettato, "w") as z:
    z.writestr("MANIFEST.json", '{"formato": 1, "versione": "x", "file": []}')
    z.writestr("dati/memory.md", "memoria\n")
    z.writestr("dati/.env", "ORCHESTRA_PROVIDER=iniettato\n")
bkp.ripristina(iniettato, con_chiavi=False)
check("dati/.env ignorato con con_chiavi=False",
      not os.path.exists(bkp.ENV_PATH), bkp.ENV_PATH)

print("[6] ripristina: archivio inesistente e formato sconosciuto")
try:
    bkp.ripristina(os.path.join(casa2, "non-c-e.zip"), con_chiavi=False)
    check("archivio inesistente segnalato", False)
except RuntimeError as e:
    check("archivio inesistente segnalato", "non trovato" in str(e), str(e))
futuro = os.path.join(casa2, "futuro.zip")
with zipfile.ZipFile(futuro, "w") as z:
    z.writestr("MANIFEST.json", '{"formato": 99}')
    z.writestr("dati/memory.md", "x")
try:
    bkp.ripristina(futuro, con_chiavi=False)
    check("formato sconosciuto rifiutato", False)
except RuntimeError as e:
    check("formato sconosciuto rifiutato", "formato" in str(e), str(e))

print("[7] chiavi: il .env entra nell'archivio solo se richiesto")
casa3 = casa_nuova()
with open(bkp.ENV_PATH, "w", encoding="utf-8") as f:
    f.write("ORCHESTRA_PROVIDER=nous\n")
with open(os.path.join(casa3, "memory.md"), "w", encoding="utf-8") as f:
    f.write("memoria\n")
senza = bkp.crea("", con_chiavi=False)
with zipfile.ZipFile(senza["percorso"]) as z:
    check("senza --con-chiavi non c'e' il .env",
          "config/.env" not in z.namelist())
    check("il manifesto lo dice", b'"con_chiavi": false' in z.read("MANIFEST.json"))
con = bkp.crea("", con_chiavi=True)
with zipfile.ZipFile(con["percorso"]) as z:
    check("con le chiavi c'e' config/.env", "config/.env" in z.namelist())
casa4 = casa_nuova()
ripristino = bkp.ripristina(con["percorso"], con_chiavi=True)
check("le chiavi sono tornate", ripristino["chiavi"])
with open(bkp.ENV_PATH, "r", encoding="utf-8") as f:
    check("il contenuto e' quello salvato",
          "ORCHESTRA_PROVIDER=nous" in f.read())

print("[8] crea: una home vuota non produce un archivio vuoto")
casa5 = casa_nuova()
try:
    bkp.crea("", con_chiavi=False)
    check("home vuota segnalata", False)
except RuntimeError as e:
    check("home vuota segnalata", "niente da salvare" in str(e), str(e))

print("[9] piu' installazioni: elenco per percorso, e scelta quale salvare")
import orchestra.dati as dati_mod  # noqa: E402

base = tempfile.mkdtemp(prefix="orch-base-")
prima_inst = os.path.join(base, "aaaa1111")
seconda_inst = os.path.join(base, "bbbb2222")
os.makedirs(prima_inst)
os.makedirs(seconda_inst)
for cartella, percorso in ((prima_inst, r"C:\prova\a"),
                           (seconda_inst, r"D:\orchestra")):
    with open(os.path.join(cartella, "memory.md"), "w", encoding="utf-8") as f:
        f.write("memoria di " + percorso + "\n")
    with open(os.path.join(cartella, dati_mod.SEGNAPOSTO), "w", encoding="utf-8") as f:
        json.dump({"percorso": percorso, "versione": "0.5.90",
                   "creato": "2026-11-01T10:00:00"}, f)

# Rumore accanto alle installazioni: succede davvero. Sotto
# %LOCALAPPDATA%\orchestra ci finiscono una copia del codice, i test e un
# Python — e "Salva tutti" non deve prenderli per installazioni.
rumore_codice = os.path.join(base, "orchestra")
rumore_moduli = os.path.join(base, "node_modules")
os.makedirs(rumore_codice)
os.makedirs(rumore_moduli)
with open(os.path.join(rumore_codice, "budget_global.json"), "w", encoding="utf-8") as f:
    f.write("{}")
with open(os.path.join(rumore_moduli, "x.js"), "w", encoding="utf-8") as f:
    f.write("// nulla")

# Un'installazione vecchia, senza segnaposto: si riconosce dal nome
# esadecimale e dai file di dati.
vecchia_inst = os.path.join(base, "cccc33334444")
os.makedirs(vecchia_inst)
with open(os.path.join(vecchia_inst, "memory.md"), "w", encoding="utf-8") as f:
    f.write("memoria vecchia\n")

# Si sostituiscono le funzioni che scelgono la cartella dati: il test non
# deve poter guardare (e meno che mai scrivere) i dati veri dell'utente.
vecchi = (dati_mod.base_dati, dati_mod.cartella_dati,
          bkp.cartella_dati, bkp.installazioni)
# ORCHESTRA_HOME dice "questa e' l'unica installazione": finche' resta
# impostata (le sezioni precedenti la usano) l'elenco non guarda le
# cartelle sorelle, ed e' giusto cosi'.
home_prima = os.environ.pop("ORCHESTRA_HOME", None)
dati_mod.base_dati = lambda: base
dati_mod.cartella_dati = lambda: seconda_inst
bkp.cartella_dati = dati_mod.cartella_dati
bkp.installazioni = dati_mod.installazioni
try:
    voci = dati_mod.installazioni()
    check("il codice accanto non e' un'installazione",
          all(v["id"] not in ("orchestra", "node_modules") for v in voci),
          str([v["id"] for v in voci]))
    check("un'installazione vecchia senza segnaposto viene riconosciuta",
          any(v["id"] == "cccc33334444" for v in voci),
          str([v["id"] for v in voci]))
    check("la corrente viene per prima",
          voci[0]["corrente"] and voci[0]["dati"] == seconda_inst, str(voci[0]))
    check("trova tre installazioni", len(voci) == 3, str(len(voci)))
    check("il percorso si legge dal segnaposto",
          voci[0]["percorso"] == r"D:\orchestra", voci[0]["percorso"])
    check("l'altra non e' segnata come corrente", not voci[1]["corrente"])
    check("l'elenco misura i dati", voci[0]["file"] >= 1 and voci[0]["byte"] > 0,
          str(voci[0]))

    scelta = bkp.crea("", con_chiavi=False, installazione=r"C:\prova\a")
    check("si sceglie per percorso", scelta["dati"] == prima_inst, scelta["dati"])
    check("l'archivio sta nella cartella di quella installazione",
          scelta["percorso"].startswith(os.path.join(prima_inst, "backup")),
          scelta["percorso"])

    esiti = bkp.crea_tutte(con_chiavi=False)
    check("un archivio per installazione, e nessuna in piu'",
          len(esiti) == 3 and all(e["esito"] == "ok" for e in esiti), str(esiti))

    elenco_archivi = bkp.archivi()
    check("gli archivi si elencano per profilo",
          len(elenco_archivi) >= 4
          and any("D:\\orchestra" in (a.get("profilo") or "")
                  for a in elenco_archivi),
          str([a.get("profilo") for a in elenco_archivi]))

    os.remove(os.path.join(prima_inst, "memory.md"))
    ripristino = bkp.ripristina(scelta["percorso"], con_chiavi=False,
                                installazione=r"C:\prova\a")
    check("si ripristina nell'installazione indicata",
          ripristino["dati"] == prima_inst
          and os.path.isfile(os.path.join(prima_inst, "memory.md")),
          str(ripristino))
    check("il ripristino dice da dove viene l'archivio",
          "prova" in (ripristino.get("da") or ""), ripristino.get("da"))

    try:
        bkp.crea("", con_chiavi=False, installazione="non-esiste")
        check("profilo sconosciuto segnalato", False)
    except bkp.InstallazioneSconosciuta as e:
        check("profilo sconosciuto segnalato", "--elenco" in str(e), str(e))

    # Un percorso esistente non basta: altrimenti `--profilo D:\` zippava
    # qualunque cartella (documenti compresi) e un ripristino ci scriveva
    # dentro.
    estranea = os.path.join(base, "documenti")
    os.makedirs(estranea)
    with open(os.path.join(estranea, "note.txt"), "w", encoding="utf-8") as f:
        f.write("non sono dati di Orchestra")
    try:
        bkp.crea("", con_chiavi=False, installazione=estranea)
        check("una cartella qualsiasi non si salva", False, estranea)
    except bkp.InstallazioneSconosciuta as e:
        check("una cartella qualsiasi non si salva", "cartella dati" in str(e), str(e))

    # Le chiavi di un profilo non devono finire nel .env di un altro.
    radice_a = os.path.join(base, "radice-a")
    os.makedirs(os.path.join(radice_a, "orchestra"))
    with open(os.path.join(radice_a, "orchestra", ".env"), "w",
              encoding="utf-8") as f:
        f.write("ORCHESTRA_PROVIDER=nous\n")
    with open(os.path.join(prima_inst, dati_mod.SEGNAPOSTO), "w",
              encoding="utf-8") as f:
        json.dump({"percorso": radice_a, "versione": "0.5.90"}, f)
    con_chiavi = bkp.crea("", con_chiavi=True, installazione=radice_a)
    check("il backup del profilo prende il suo .env",
          con_chiavi["con_chiavi"])
    # Un .env nell'installazione in uso: serve a provare che il ripristino
    # di un ALTRO profilo non lo tocca.
    with open(bkp.ENV_PATH, "w", encoding="utf-8") as f:
        f.write("ORCHESTRA_PROVIDER=mio\n")
    with open(bkp.ENV_PATH, "r", encoding="utf-8") as f:
        env_prima = f.read()
    # Il ripristino va in una installazione DIVERSA dalla corrente: le sue
    # chiavi vanno nel .env DI QUELL'installazione (nella sua cartella
    # dati), mai in quello di questa.
    chiavi = bkp.ripristina(con_chiavi["percorso"], con_chiavi=True,
                            installazione="cccc33334444")
    with open(bkp.ENV_PATH, "r", encoding="utf-8") as f:
        env_dopo = f.read()
    check("il .env dell'installazione in uso non viene toccato",
          env_prima == env_dopo)
    check("le chiavi tornano nell'installazione indicata",
          chiavi["chiavi"] is True and chiavi["chiavi_saltate"] is False,
          str(chiavi))
    env_ripristinato = os.path.join(vecchia_inst, ".env")
    check("il .env viene scritto nella cartella dati di destinazione",
          os.path.isfile(env_ripristinato), env_ripristinato)
    if os.path.isfile(env_ripristinato):
        with open(env_ripristinato, encoding="utf-8") as f:
            check("contenuto del .env ripristinato",
                  "ORCHESTRA_PROVIDER=nous" in f.read())
    check("il segnaposto dell'installazione non viene sovrascritto",
          not os.path.isfile(os.path.join(vecchia_inst, dati_mod.SEGNAPOSTO)),
          os.path.join(vecchia_inst, dati_mod.SEGNAPOSTO))
    check("il profilo ripristinato resta quello di destinazione",
          chiavi["profilo"] == vecchia_inst, chiavi["profilo"])
    # Un'installazione vecchia con il .env ancora nel codice: il ripristino
    # deve scrivere nella sua cartella dati, non nel vecchio file del codice.
    radice_c = os.path.join(base, "radice-c")
    os.makedirs(os.path.join(radice_c, "orchestra"))
    with open(os.path.join(radice_c, "orchestra", ".env"), "w",
              encoding="utf-8") as f:
        f.write("ORCHESTRA_PROVIDER=vecchio\n")
    nuova_legacy = os.path.join(base, "dddd55556666")
    os.makedirs(nuova_legacy)
    with open(os.path.join(nuova_legacy, "memory.md"), "w",
              encoding="utf-8") as f:
        f.write("memoria legacy\n")
    with open(os.path.join(nuova_legacy, dati_mod.SEGNAPOSTO), "w",
              encoding="utf-8") as f:
        json.dump({"percorso": radice_c, "versione": "0.5.90"}, f)
    bkp.ripristina(con_chiavi["percorso"], con_chiavi=True,
                   installazione="dddd55556666")
    env_legacy = os.path.join(nuova_legacy, ".env")
    check("il ripristino legacy scrive nella cartella dati",
          os.path.isfile(env_legacy), env_legacy)
    if os.path.isfile(env_legacy):
        with open(env_legacy, encoding="utf-8") as f:
            check("nel .env della cartella dati ci sono le chiavi ripristinate",
                  "ORCHESTRA_PROVIDER=nous" in f.read())
    with open(os.path.join(radice_c, "orchestra", ".env"),
              encoding="utf-8") as f:
        check("il vecchio .env del codice non viene toccato",
              "ORCHESTRA_PROVIDER=vecchio" in f.read())
    check("per id si trova l'installazione giusta",
          bkp.crea("", con_chiavi=False,
                   installazione="aaaa1111")["dati"] == prima_inst)

    formato = os.path.join(base, "formato-strano.zip")
    with zipfile.ZipFile(formato, "w") as z:
        z.writestr("MANIFEST.json", '{"formato": "abc"}')
        z.writestr("dati/memory.md", "x")
    try:
        bkp.ripristina(formato, con_chiavi=False)
        check("formato non numerico rifiutato con un messaggio", False)
    except RuntimeError as e:
        check("formato non numerico rifiutato con un messaggio",
              "formato" in str(e), str(e))
finally:
    (dati_mod.base_dati, dati_mod.cartella_dati,
     bkp.cartella_dati, bkp.installazioni) = vecchi
    if home_prima is not None:
        os.environ["ORCHESTRA_HOME"] = home_prima

print("[10] con la cartella dati scelta a mano non si registra il percorso")
casa10 = tempfile.mkdtemp(prefix="orch-home-")
os.environ["ORCHESTRA_HOME"] = casa10
try:
    scritto = dati_mod.registra_installazione()
    check("nessun segnaposto scritto con ORCHESTRA_HOME",
          scritto is False
          and not os.path.isfile(os.path.join(casa10, dati_mod.SEGNAPOSTO)),
          str(scritto))
finally:
    os.environ.pop("ORCHESTRA_HOME", None)

print("\n[11] caricamento e download dal pannello")
casa11 = casa_nuova()
_prepara(casa11)
primo = bkp.crea("", con_chiavi=False)["percorso"]
copia = os.path.join(casa11, "arrivo.zip")
with open(primo, "rb") as src, open(copia, "wb") as dst:
    dst.write(src.read())
info = bkp.salva_archivio_caricato(copia, "mio-backup.zip")
cartella11 = os.path.join(casa11, "backup")
check("lo zip caricato entra nella cartella backup",
      os.path.isfile(info["percorso"])
      and os.path.dirname(info["percorso"]) == cartella11,
      str(info))
check("il nome viene ripulito e resta .zip",
      info["nome"] == "mio-backup.zip", info["nome"])
check("lo zip caricato compare nell'elenco",
      any(a["percorso"] == info["percorso"] for a in bkp.archivi()))
check("lo zip caricato si rilegge", bkp.valida_archivio(info["percorso"])["file"] >= 2)
# Stesso nome di nuovo: non si sovrascrive l'archivio precedente.
copia2 = os.path.join(casa11, "arrivo2.zip")
with open(primo, "rb") as src, open(copia2, "wb") as dst:
    dst.write(src.read())
info2 = bkp.salva_archivio_caricato(copia2, "mio-backup.zip")
check("un secondo caricamento con lo stesso nome non sovrascrive",
      info2["nome"] == "mio-backup-2.zip"
      and os.path.isfile(info["percorso"]), info2["nome"])

straniero11 = os.path.join(casa11, "straniero.zip")
with zipfile.ZipFile(straniero11, "w") as z:
    z.writestr("x.txt", "x")
try:
    bkp.salva_archivio_caricato(straniero11, "straniero.zip")
    check("zip senza manifesto rifiutato al caricamento", False)
except RuntimeError as e:
    check("zip senza manifesto rifiutato al caricamento",
          "MANIFEST" in str(e), str(e))
check("il file rifiutato non entra negli archivi",
      not any(a["nome"] == "straniero.zip" for a in bkp.archivi()))
cattivo11 = os.path.join(casa11, "cattivo11.zip")
with zipfile.ZipFile(cattivo11, "w") as z:
    z.writestr("MANIFEST.json", '{"formato": 1, "versione": "x"}')
    z.writestr("dati/../fuggito.txt", "no")
try:
    bkp.valida_archivio(cattivo11)
    check("zip con percorso che esce rifiutato al caricamento", False)
except RuntimeError as e:
    check("zip con percorso che esce rifiutato al caricamento",
          "percorso non valido" in str(e), str(e))

from orchestra import rotte_backup  # noqa: E402


class _FintoDownload:
    def __init__(self, query):
        self.path = "/api/backup/scarica?" + query
        self.out = None
        self.code = None
        self.headers_out = {}
        self.wfile = io.BytesIO()

    def _json(self, obj, code=200):
        self.out, self.code = obj, code

    def send_response(self, code):
        self.code = code

    def send_header(self, nome, valore):
        self.headers_out[nome.lower()] = valore

    def end_headers(self):
        pass


finto = _FintoDownload("archivio=" + urllib.parse.quote(info["percorso"]))
rotte_backup.RotteBackup._r_get_backup_scarica(
    finto, "/api/backup/scarica", {}, None)
with open(info["percorso"], "rb") as src:
    atteso_zip = src.read()
check("download: risponde 200", finto.code == 200, f"{finto.code} {finto.out}")
check("download: manda lo stesso zip", finto.wfile.getvalue() == atteso_zip)
check("download: e' un allegato zip",
      finto.headers_out.get("content-type") == "application/zip"
      and "attachment" in finto.headers_out.get("content-disposition", ""),
      str(finto.headers_out))
finto2 = _FintoDownload("archivio=" + urllib.parse.quote(straniero11))
rotte_backup.RotteBackup._r_get_backup_scarica(
    finto2, "/api/backup/scarica", {}, None)
check("download: un file fuori elenco viene rifiutato",
      finto2.code == 400 and "error" in (finto2.out or {}), str(finto2.out))


class _FintoUpload:
    def __init__(self, corpo, profilo="", nome="da-browser.zip"):
        self.path = "/api/backup/carica?" + urllib.parse.urlencode(
            {"profilo": profilo, "nome": nome})
        self.headers = {"Content-Length": str(len(corpo))}
        self.rfile = io.BytesIO(corpo)
        self.out = None
        self.code = None
        self.close_connection = False

    def _json(self, obj, code=200):
        self.out, self.code = obj, code


finto_up = _FintoUpload(atteso_zip, profilo=casa11, nome="da-browser.zip")
rotte_backup.RotteBackup._r_post_backup_carica(
    finto_up, "/api/backup/carica", {}, None)
archivio_up = (finto_up.out or {}).get("archivio") or {}
check("carica: risponde 200 con l'archivio",
      finto_up.code == 200 and (finto_up.out or {}).get("ok") is True
      and archivio_up.get("nome") == "da-browser.zip", str(finto_up.out))
check("carica: lo mette nella cartella backup dell'installazione",
      os.path.dirname(str(archivio_up.get("percorso") or "")) == cartella11,
      str(archivio_up))
finto_up2 = _FintoUpload(b"non sono uno zip", profilo=casa11, nome="rotto.zip")
rotte_backup.RotteBackup._r_post_backup_carica(
    finto_up2, "/api/backup/carica", {}, None)
check("carica: un file non zip viene rifiutato",
      finto_up2.code == 400
      and "zip" in str((finto_up2.out or {}).get("error", "")), str(finto_up2.out))
check("carica: nessun temporaneo lasciato nella cartella",
      not any(n.startswith(".carica-") for n in os.listdir(cartella11)),
      str(os.listdir(cartella11)))

print("\n[12] ripristino web dell'istanza in uso: si applica al riavvio")
casa12 = casa_nuova()
_prepara(casa12)
with open(bkp.ENV_PATH, "w", encoding="utf-8") as f:
    f.write("ORCHESTRA_PROVIDER=prima\n")
archivio12 = bkp.crea("", con_chiavi=True)["percorso"]
with open(os.path.join(casa12, "memory.md"), "w", encoding="utf-8") as f:
    f.write("memoria cambiata dopo il backup\n")
with open(bkp.ENV_PATH, "w", encoding="utf-8") as f:
    f.write("ORCHESTRA_PROVIDER=dopo\n")
class _AppFinta:
    session = None

    def __init__(self):
        self.riavvio = 0
        self.manutenzione = False

    def _prende_manutenzione(self):
        self.manutenzione = True
        return True

    def _programma_riavvio(self):
        self.riavvio += 1

    def _lascia_manutenzione(self):
        self.manutenzione = False


class _FintoRipristino:
    def __init__(self, app):
        self.app = app
        self.out = None
        self.code = None

    def _json(self, obj, code=200):
        self.out, self.code = obj, code


app12 = _AppFinta()
finto_rip = _FintoRipristino(app12)
rotte_backup.RotteBackup._r_post_backup_ripristina(
    finto_rip, "/api/backup/ripristina",
    {"archivio": archivio12, "profilo": "", "con_chiavi": True}, None)
check("l'istanza in uso programma il riavvio invece di rifiutare",
      finto_rip.code == 200 and (finto_rip.out or {}).get("riavvio") is True
      and app12.riavvio == 1, str(finto_rip.out))
check("la rotta lascia la richiesta di ripristino pronta",
      os.path.isfile(os.path.join(casa12, bkp.PENDENTE)))
bkp.annulla_ripristino_pendente()
programma = bkp.programma_ripristino(archivio12, con_chiavi=True)
check("la richiesta di ripristino viene scritta",
      os.path.isfile(os.path.join(casa12, bkp.PENDENTE))
      and programma["nome"] == os.path.basename(archivio12), str(programma))
applicato = bkp.applica_ripristino_pendente()
check("il ripristino in sospeso si applica",
      bool(applicato) and applicato.get("ok") is True
      and applicato.get("ripristinati", 0) >= 2, str(applicato))
with open(os.path.join(casa12, "memory.md"), encoding="utf-8") as f:
    check("la memoria torna quella del backup",
          "ricordo questo" in f.read())
with open(bkp.ENV_PATH, encoding="utf-8") as f:
    check("con le chiavi torna anche il .env",
          "ORCHESTRA_PROVIDER=prima" in f.read())
check("la richiesta viene consumata",
      not os.path.exists(os.path.join(casa12, bkp.PENDENTE)))
check("la sicurezza esiste",
      os.path.isfile(str((applicato or {}).get("sicurezza") or "")))
ultimo = bkp.ultimo_ripristino()
check("l'ultimo esito si rilegge dal pannello",
      bool(ultimo) and ultimo.get("ok") is True
      and ultimo.get("ripristinati") == (applicato or {}).get("ripristinati"),
      str(ultimo))
check("senza richiesta in sospeso non succede nulla",
      bkp.applica_ripristino_pendente() is None)
con_errore = os.path.join(casa12, bkp.PENDENTE)
with open(con_errore, "w", encoding="utf-8") as f:
    f.write(json.dumps({"archivio": os.path.join(casa12, "manca.zip")}))
fallito = bkp.applica_ripristino_pendente()
check("un ripristino in sospeso che fallisce scrive l'errore",
      bool(fallito) and fallito.get("ok") is False
      and "non trovato" in str(fallito.get("errore")), str(fallito))
check("l'errore resta visibile nel pannello",
      (bkp.ultimo_ripristino() or {}).get("ok") is False)

print(f"\n{_conta} check, {len(_falliti)} falliti")
if _falliti:
    print("FALLITI: " + ", ".join(_falliti))
    sys.exit(1)
