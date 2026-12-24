"""Le skill personali stanno nella cartella dati dell'istanza.

`scaricate`, `generate` e `.cestino` non stanno piu' nella cartella del
codice: due istanze con `ORCHESTRA_HOME` diversi devono avere skill
personali separate, mentre le skill incluse con il codice restano
visibili come ripiego quando le cartelle personali mancano.
"""

import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

TMP = tempfile.mkdtemp(prefix="orch-skill-istanza-")
INCLUSE = os.path.join(TMP, "incluse")
os.makedirs(INCLUSE)
os.environ["ORCHESTRA_HOME"] = os.path.join(TMP, "istanza-a")
os.environ["ORCHESTRA_SKILLS"] = INCLUSE

import orchestra.skills as sk  # noqa: E402
from orchestra import percorsi  # noqa: E402
from orchestra.rotte_skill import (  # noqa: E402
    _cestino_elenco,
    _skill_cancella,
    _skill_elenco,
    _skill_ripristina,
)

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def crea_inclusa(nome):
    p = os.path.join(INCLUSE, nome, "SKILL.md")
    sk._scrivi(p, {"name": nome, "description": f"Skill inclusa {nome}.",
                   "categoria": "base", "origine": "base"},
              "Procedura inclusa. " * 30)
    return p


print("[1] Le cartelle personali stanno nella cartella dati")
check("la sorgente di prova e' temporanea, non la cartella skills del workspace",
      os.path.normcase(os.path.abspath(sk.RADICE))
      != os.path.normcase(os.path.abspath(os.path.join(ROOT, "skills")))
      and os.path.normcase(os.path.abspath(sk.RADICE))
      == os.path.normcase(os.path.abspath(INCLUSE)),
      sk.RADICE)
dati_skill = percorsi.cartella_skill_utente()
atteso = os.path.join(os.environ["ORCHESTRA_HOME"], "skills")
check("cartella_skill_utente e' sotto ORCHESTRA_HOME",
      os.path.normcase(dati_skill) == os.path.normcase(atteso), dati_skill)
check("non e' nella cartella del codice",
      not os.path.normcase(dati_skill).startswith(
          os.path.normcase(ROOT) + os.sep), dati_skill)

p_inclusa = crea_inclusa("base-inclusa")
i = sk.Indice()
check("Indice usa la cartella dati per le skill personali",
      os.path.normcase(i.radice) == os.path.normcase(atteso), i.radice)
check("Indice legge le incluse dalla radice del codice",
      os.path.normcase(i.radice_incluse) == os.path.normcase(INCLUSE),
      i.radice_incluse)

print("\n[2] Ripiego sulle skill incluse")
check("senza cartelle personali vede le incluse",
      i.get("base-inclusa") is not None)
check("e il percorso nel pannello e' relativo",
      i.percorso_relativo(p_inclusa) == "base-inclusa/SKILL.md",
      i.percorso_relativo(p_inclusa))

print("\n[3] Importare scrive nella cartella dati")
store = os.path.join(TMP, "store")
p_store = os.path.join(store, "scaricata-a", "SKILL.md")
sk._scrivi(p_store, {"name": "scaricata-a",
                     "description": "Skill scaricata di prova.",
                     "origine": "scaricata"},
           "Procedura scaricata. " * 30)
n, nomi = i.importa(store, categoria="prove")
check("importata una skill", n == 1 and nomi == ["scaricata-a"],
      f"{n} {nomi}")
p_imp = os.path.join(atteso, "scaricate", "prove", "scaricata-a",
                     "SKILL.md")
check("il file sta nella cartella dati dell'istanza",
      os.path.isfile(p_imp), p_imp)
check("non scrive scaricate/ nella radice delle incluse",
      not os.path.exists(os.path.join(INCLUSE, sk.CARTELLA_SCARICATE)))
check("l'indice la trova",
      i.get("scaricata-a") is not None)
check("il percorso e' relativo alla radice utente",
      i.percorso_relativo(p_imp) ==
      "scaricate/prove/scaricata-a/SKILL.md",
      i.percorso_relativo(p_imp))

print("\n[4] Generare scrive nella cartella dati")
c = sk.Candidato(nome="generata-a",
                 descrizione="Skill generata di prova.",
                 corpo="Passi della procedura. " * 30,
                 prove=[{"ts": 1, "comandi": ["x"], "esito": "ok"}])
p_gen = sk.salva_generata(i, c)
p_gen_atteso = os.path.join(atteso, "generate", "generata-a", "SKILL.md")
check("la generata sta nella cartella dati dell'istanza",
      os.path.normcase(os.path.abspath(p_gen)) ==
      os.path.normcase(os.path.abspath(p_gen_atteso)), p_gen)
check("non scrive generate/ nella radice delle incluse",
      not os.path.exists(os.path.join(INCLUSE, sk.CARTELLA_GENERATE)))
i._invalida()
check("l'indice la trova", i.get("generata-a") is not None)

print("\n[5] Il pannello riceve percorsi relativi")
elenco = _skill_elenco(i)
voci = elenco["lista_scaricate"] + elenco["lista_generate"]
base_voce = next((v for v in elenco["lista_scaricate"]
                  if v["nome"] == "base-inclusa"), {})
check("la inclusa ha il percorso relativo",
      base_voce.get("percorso") == "base-inclusa/SKILL.md",
      str(base_voce.get("percorso")))
imp_voce = next((v for v in elenco["lista_scaricate"]
                 if v["nome"] == "scaricata-a"), {})
check("la importata ha il percorso relativo",
      imp_voce.get("percorso") == "scaricate/prove/scaricata-a/SKILL.md",
      str(imp_voce.get("percorso")))
check("nessuna voce espone percorsi assoluti o ..",
      all(not os.path.isabs(v.get("percorso", ""))
          and not str(v.get("percorso", "")).startswith("..")
          for v in voci),
      str([v.get("percorso") for v in voci]))

print("\n[6] Cancellare e ripristinare restano nella cartella dati")
ok = _skill_cancella(i, "scaricata-a")
check("la skill utente si cancella", ok)
check("non e' piu' nell'indice", i.get("scaricata-a") is None)
cestino = os.path.join(atteso, ".cestino")
check("il cestino e' nella cartella dati", os.path.isdir(cestino), cestino)
check("non crea .cestino nella radice delle incluse",
      not os.path.exists(os.path.join(INCLUSE, ".cestino")))
check("la voce compare nel cestino dell'istanza",
      any(v["nome"] == "scaricata-a" for v in _cestino_elenco(i.radice)))
ok_r, msg = _skill_ripristina(i, "scaricata-a")
check("si ripristina", ok_r, msg)
check("e torna nella cartella dati", os.path.isfile(p_imp), p_imp)

print("\n[7] Le skill incluse non si cancellano dal codice")
check("cancellare una inclusa viene rifiutato",
      not _skill_cancella(i, "base-inclusa"))
check("il file incluso resta dov'e'", os.path.isfile(p_inclusa), p_inclusa)

print("\n[8] Due istanze non condividono le skill personali")
casa_b = os.path.join(TMP, "istanza-b")
os.makedirs(casa_b)
os.environ["ORCHESTRA_HOME"] = casa_b
ib = sk.Indice()
atteso_b = os.path.join(casa_b, "skills")
check("B usa la propria cartella dati",
      os.path.normcase(ib.radice) == os.path.normcase(atteso_b), ib.radice)
check("B vede comunque le skill incluse",
      ib.get("base-inclusa") is not None)
check("B non vede le skill personali di A",
      ib.get("scaricata-a") is None and ib.get("generata-a") is None,
      str(ib.nomi()))

print("\n[9] Migrazione esplicita dalla cartella del codice")
vecchia = os.path.join(TMP, "codice-vecchio", "skills")
nuova = os.path.join(TMP, "istanza-migrata", "skills")
contenuti = {
    "scaricate/prova/vecchia/SKILL.md": "---\nname: vecchia\n---\nProva.\n",
    "generate/generata-vecchia/SKILL.md": "---\nname: generata-vecchia\n---\nProva.\n",
    ".cestino/123456/scartata/SKILL.md": "---\nname: scartata\n---\nProva.\n",
}
for rel, testo in contenuti.items():
    p = os.path.join(vecchia, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(testo)
migrati = sk.migra_skill_da_vecchio(vecchia, nuova)
check("copia scaricate, generate e .cestino",
      set(migrati) == {"scaricate", "generate", ".cestino"}, str(migrati))
check("la copia esplicita funziona anche con ORCHESTRA_HOME impostata",
      bool(os.environ.get("ORCHESTRA_HOME")) and bool(migrati),
      str(os.environ.get("ORCHESTRA_HOME")))
check("tutti i file sono nella destinazione",
      all(os.path.isfile(os.path.join(nuova, rel))
          and open(os.path.join(nuova, rel), encoding="utf-8").read()
          == testo for rel, testo in contenuti.items()))
check("gli originali restano al loro posto",
      all(os.path.isfile(os.path.join(vecchia, rel))
          for rel in contenuti))
shutil.rmtree(os.path.join(nuova, "scaricate"))
check("al secondo avvio non ricopia",
      sk.migra_skill_da_vecchio(vecchia, nuova) == []
      and not os.path.exists(os.path.join(nuova, "scaricate")))

# Una cartella gia' presente nella destinazione si fonde senza
# sovrascrivere quello che l'utente ha gia' scritto.
vecchia2 = os.path.join(TMP, "codice-vecchio-2", "skills")
nuova2 = os.path.join(TMP, "istanza-migrata-2", "skills")
for base, rel, testo in (
    (vecchia2, "generate/comune.txt", "vecchio"),
    (vecchia2, "generate/solo-vecchio.txt", "vecchio"),
    (vecchia2, "scaricate/a/SKILL.md", "da copiare"),
    (nuova2, "generate/comune.txt", "locale"),
):
    p = os.path.join(base, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(testo)
sk.migra_skill_da_vecchio(vecchia2, nuova2)
check("non sovrascrive un file gia' presente",
      open(os.path.join(nuova2, "generate", "comune.txt"),
           encoding="utf-8").read() == "locale")
check("copia lo stesso i file mancanti",
      os.path.isfile(os.path.join(nuova2, "generate", "solo-vecchio.txt"))
      and os.path.isfile(os.path.join(nuova2, "scaricate", "a", "SKILL.md")))

print("\n[10] Copia automatica: solo installazione normale, non con ORCHESTRA_HOME")
vecchia_auto = os.path.join(TMP, "codice-auto", "skills")
p_auto = os.path.join(vecchia_auto, "scaricate", "auto", "SKILL.md")
os.makedirs(os.path.dirname(p_auto), exist_ok=True)
with open(p_auto, "w", encoding="utf-8") as f:
    f.write("---\nname: auto\n---\nProva automatica.\n")

# Con ORCHESTRA_HOME la chiamata automatica non tocca nemmeno la sorgente.
casa_auto = os.path.join(TMP, "istanza-auto")
nuova_auto = os.path.join(casa_auto, "skills")
prima_home = os.environ.get("ORCHESTRA_HOME")
prima_radice = sk.RADICE
try:
    os.environ["ORCHESTRA_HOME"] = casa_auto
    sk.RADICE = vecchia_auto
    migrati_bloccata = sk.migra_skill_da_vecchio()
finally:
    sk.RADICE = prima_radice
    if prima_home is None:
        os.environ.pop("ORCHESTRA_HOME", None)
    else:
        os.environ["ORCHESTRA_HOME"] = prima_home
check("con ORCHESTRA_HOME la copia automatica non parte",
      migrati_bloccata == []
      and not os.path.exists(os.path.join(nuova_auto, "scaricate"))
      and not os.path.exists(os.path.join(nuova_auto, ".skill_migrati")),
      str(migrati_bloccata))

# Senza ORCHESTRA_HOME (installazione normale) la copia automatica parte.
nuova_normale = os.path.join(TMP, "installazione-normale", "skills")
prima_home = os.environ.get("ORCHESTRA_HOME")
prima_radice = sk.RADICE
prima_radice_utente = sk.radice_utente
try:
    os.environ.pop("ORCHESTRA_HOME", None)
    sk.RADICE = vecchia_auto
    sk.radice_utente = lambda: nuova_normale
    migrati_normale = sk.migra_skill_da_vecchio()
finally:
    sk.RADICE = prima_radice
    sk.radice_utente = prima_radice_utente
    if prima_home is None:
        os.environ.pop("ORCHESTRA_HOME", None)
    else:
        os.environ["ORCHESTRA_HOME"] = prima_home
check("senza ORCHESTRA_HOME la copia automatica parte",
      "scaricate" in migrati_normale
      and os.path.isfile(os.path.join(nuova_normale, "scaricate",
                                      "auto", "SKILL.md")),
      str(migrati_normale))
check("e segna la copia come gia' fatta",
      os.path.isfile(os.path.join(nuova_normale, ".skill_migrati")))

# L'import di Orchestra e' il vero "primo avvio": con ORCHESTRA_HOME non
# deve copiare le vecchie skill condivise, e non deve leggere il workspace.
vecchia3 = os.path.join(TMP, "codice-avvio", "skills")
nuova3 = os.path.join(TMP, "istanza-avvio")
p_old = os.path.join(vecchia3, "scaricate", "avvio", "SKILL.md")
os.makedirs(os.path.dirname(p_old), exist_ok=True)
with open(p_old, "w", encoding="utf-8") as f:
    f.write("---\nname: avvio\n---\nProva.\n")
env = dict(os.environ)
env["ORCHESTRA_HOME"] = nuova3
env["ORCHESTRA_SKILLS"] = vecchia3
env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
r = subprocess.run([sys.executable, "-c", "import orchestra"],
                   cwd=ROOT, env=env, capture_output=True, text=True,
                   timeout=60)
check("l'import di Orchestra parte", r.returncode == 0, r.stderr[-300:])
check("con ORCHESTRA_HOME l'import NON copia le vecchie skill",
      not os.path.exists(os.path.join(nuova3, "skills", "scaricate",
                                      "avvio", "SKILL.md"))
      and not os.path.exists(os.path.join(nuova3, "skills",
                                          ".skill_migrati")),
      str(nuova3))
check("e l'originale resta nella cartella del codice di prova",
      os.path.isfile(p_old), p_old)

# L'import di Orchestra senza ORCHESTRA_HOME e' l'avvio di una normale
# installazione: qui la copia deve partire da sola, altrimenti le skill
# personali lasciate nella cartella del codice non si vedono piu'.
vecchia4 = os.path.join(TMP, "codice-avvio-normale", "skills")
p_old4 = os.path.join(vecchia4, "scaricate", "avvio-normale", "SKILL.md")
os.makedirs(os.path.dirname(p_old4), exist_ok=True)
with open(p_old4, "w", encoding="utf-8") as f:
    f.write("---\nname: avvio-normale\n---\nProva.\n")
finta_casa = os.path.join(TMP, "casa-finta")
os.makedirs(os.path.join(finta_casa, "local"), exist_ok=True)
os.makedirs(os.path.join(finta_casa, "home"), exist_ok=True)
env4 = dict(os.environ)
env4.pop("ORCHESTRA_HOME", None)
env4["ORCHESTRA_SKILLS"] = vecchia4
env4["PYTHONPATH"] = ROOT + os.pathsep + env4.get("PYTHONPATH", "")
env4["LOCALAPPDATA"] = os.path.join(finta_casa, "local")
env4["HOME"] = os.path.join(finta_casa, "home")
env4["USERPROFILE"] = os.path.join(finta_casa, "home")
r4 = subprocess.run([sys.executable, "-c", "import orchestra"],
                    cwd=ROOT, env=env4, capture_output=True, text=True,
                    timeout=60)
check("l'import di Orchestra senza ORCHESTRA_HOME parte",
      r4.returncode == 0, r4.stderr[-300:])
_trovati = []
for _r, _d, _f in os.walk(finta_casa):
    if os.path.basename(_r) == "avvio-normale" and "SKILL.md" in _f:
        _trovati.append(os.path.join(_r, "SKILL.md"))
check("l'import di Orchestra copia da solo le vecchie skill nella cartella dati",
      len(_trovati) == 1 and os.path.normcase(_trovati[0]).startswith(
          os.path.normcase(finta_casa) + os.sep),
      str(_trovati))
check("e l'originale resta dov'e' (copia, non spostamento)",
      os.path.isfile(p_old4), p_old4)

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAIL else 0)
