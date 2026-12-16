"""La configurazione appartiene all'istanza: .env e budget_global.json
stanno nella cartella dati (ORCHESTRA_HOME), non piu' nella cartella del
codice.

Due clienti che usano lo stesso codice con ORCHESTRA_HOME diversi devono
avere chiavi, modello, budget e token separati. Qui si avviano processi
veri, uno per istanza, perche' il percorso si decide all'import e un test
in-process non proverebbe il caso reale.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

PASS, FAIL = [], []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


BASE = tempfile.mkdtemp(prefix="orch-config-istanza-")
PACKAGE = os.path.join(ROOT, "orchestra")


def _env(casa: str) -> dict[str, str]:
    env = dict(os.environ)
    env["ORCHESTRA_HOME"] = casa
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    return env


def _python(casa: str, codice: str) -> dict:
    r = subprocess.run([sys.executable, "-c", codice], cwd=ROOT,
                       env=_env(casa), capture_output=True, text=True,
                       timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"script fallito: {r.stderr[-800:]}")
    riga = [x for x in r.stdout.splitlines() if x.startswith("{")]
    if not riga:
        raise RuntimeError(f"nessun JSON: {r.stdout[-500:]} {r.stderr[-500:]}")
    return json.loads(riga[-1])


print("\n[1] I percorsi stanno nella cartella dell'istanza")
casa_a = os.path.join(BASE, "cliente-a")
casa_b = os.path.join(BASE, "cliente-b")
os.makedirs(casa_a)
os.makedirs(casa_b)

CODICE_PERCORSI = """
import json
from orchestra import percorsi
print(json.dumps({
    "env": percorsi.percorso_env(),
    "budget": percorsi.percorso_budget_globale(),
    "stato_remoto": percorsi.percorso_stato_remoto(),
    "log_remoto": percorsi.percorso_log_remoto(),
    "env_costante": percorsi.ENV_PATH,
    "budget_costante": percorsi.BUDGET_PATH,
}))
"""
p_a = _python(casa_a, CODICE_PERCORSI)
p_b = _python(casa_b, CODICE_PERCORSI)
check("percorso_env e' nella home dell'istanza",
      os.path.normcase(p_a["env"]) ==
      os.path.normcase(os.path.join(casa_a, ".env")), p_a["env"])
check("percorso_budget_globale e' nella home dell'istanza",
      os.path.normcase(p_a["budget"]) ==
      os.path.normcase(os.path.join(casa_a, "budget_global.json")),
      p_a["budget"])
check("i percorsi non stanno nella cartella del codice",
      not os.path.normcase(p_a["env"]).startswith(
          os.path.normcase(os.path.join(PACKAGE, ""))), p_a["env"])
check("la costante di compatibilita' segue ORCHESTRA_HOME",
      os.path.normcase(p_a["env_costante"]) ==
      os.path.normcase(os.path.join(casa_a, ".env")), p_a["env_costante"])
check("anche il budget ha la costante giusta",
      os.path.normcase(p_a["budget_costante"]) ==
      os.path.normcase(os.path.join(casa_a, "budget_global.json")),
      p_a["budget_costante"])
check("due istanze hanno percorsi diversi",
      os.path.normcase(p_a["env"]) != os.path.normcase(p_b["env"]))
check("stato e log del remoto stanno nella home dell'istanza",
      os.path.normcase(p_a["stato_remoto"]) ==
      os.path.normcase(os.path.join(casa_a, ".remote_state.json"))
      and os.path.normcase(p_a["log_remoto"]) ==
      os.path.normcase(os.path.join(casa_a, ".remote.log")),
      f"{p_a['stato_remoto']} {p_a['log_remoto']}")
check("stato e log del remoto non stanno nella cartella del codice",
      not os.path.normcase(p_a["stato_remoto"]).startswith(
          os.path.normcase(os.path.join(PACKAGE, "")))
      and not os.path.normcase(p_a["log_remoto"]).startswith(
          os.path.normcase(os.path.join(PACKAGE, ""))),
      f"{p_a['stato_remoto']} {p_a['log_remoto']}")
check("stato e log del remoto sono diversi fra A e B",
      os.path.normcase(p_a["stato_remoto"]) !=
      os.path.normcase(p_b["stato_remoto"])
      and os.path.normcase(p_a["log_remoto"]) !=
      os.path.normcase(p_b["log_remoto"]))

print("\n[2] Chiavi e modello separati fra due istanze")
CODICE_SCRIVE = """
import json
from orchestra import keys, percorsi
modello = %r
chiave = %r
env = percorsi.percorso_env()
keys.scrivi(env, "ORCHESTRA_MODEL", modello)
keys.scrivi(env, "OPENROUTER_API_KEY", chiave)
keys.scrivi(env, "ORCHESTRA_BUDGET", '{"month_cost": %d}')
print(json.dumps({"ok": True}))
"""
_python(casa_a, CODICE_SCRIVE % ("modello-a", "chiave-a", 100))
_python(casa_b, CODICE_SCRIVE % ("modello-b", "chiave-b", 7))

with open(os.path.join(casa_a, ".env"), encoding="utf-8") as f:
    testo_a = f.read()
with open(os.path.join(casa_b, ".env"), encoding="utf-8") as f:
    testo_b = f.read()
check("A ha il suo modello", "ORCHESTRA_MODEL=modello-a" in testo_a, testo_a)
check("A non ha il modello di B", "modello-b" not in testo_a)
check("B ha il suo modello", "ORCHESTRA_MODEL=modello-b" in testo_b)
check("B non ha il modello di A", "modello-a" not in testo_b)
check("A ha la sua chiave e non quella di B",
      "chiave-a" in testo_a and "chiave-b" not in testo_a)
check("B ha la sua chiave e non quella di A",
      "chiave-b" in testo_b and "chiave-a" not in testo_b)

print("\n[3] Il budget letto e' quello dell'istanza")
CODICE_BUDGET = """
import json
from orchestra import budget
lim = budget.budget_guard().limits_da_env()
print(json.dumps({"mese": lim.max_cost_usd_per_month}))
"""
lim_a = _python(casa_a, CODICE_BUDGET)
lim_b = _python(casa_b, CODICE_BUDGET)
check("A legge il proprio limite mensile", lim_a["mese"] == 100.0,
      str(lim_a))
check("B legge il proprio limite mensile", lim_b["mese"] == 7.0, str(lim_b))

print("\n[4] I contatori di spesa finiscono nella cartella dell'istanza")
CODICE_SPESA = """
import json
from orchestra import budget, percorsi
budget.budget_guard().record_usage(10, 20, 0.5, "modello-prova", "test")
print(json.dumps({"file": percorsi.percorso_budget_globale()}))
"""
_python(casa_a, CODICE_SPESA)
file_spesa_a = os.path.join(casa_a, "budget_global.json")
file_spesa_b = os.path.join(casa_b, "budget_global.json")
check("il contatore di A e' nella home di A", os.path.isfile(file_spesa_a))
check("il contatore di B non esiste finche' B non spende",
      not os.path.isfile(file_spesa_b))
with open(file_spesa_a, encoding="utf-8") as f:
    contatori = json.load(f)
check("il contatore registra la spesa",
      abs(float(contatori.get("monthly_cost", 0)) - 0.5) < 1e-9,
      str(contatori))

print("\n[5] Le rotte e il backup usano il .env dell'istanza")
CODICE_ROTTE = """
import json
from orchestra import webapp, rotte_chat, rotte_sistema, backup, tools
from orchestra.tools import web as web_tool
print(json.dumps({
    "webapp": webapp._env_path(),
    "chat": rotte_chat._env_path(),
    "sistema": rotte_sistema._env_path(),
    "backup": backup._env_path(),
    "web_tool": web_tool._env_path(),
    "stato_remoto": webapp._stato_remoto_path(),
    "log_remoto": webapp._log_remoto_path(),
}))
"""
rotte = _python(casa_a, CODICE_ROTTE)
atteso = os.path.normcase(os.path.join(casa_a, ".env"))
check("webapp usa il .env dell'istanza",
      os.path.normcase(rotte["webapp"]) == atteso, rotte["webapp"])
check("rotte_chat usa il .env dell'istanza",
      os.path.normcase(rotte["chat"]) == atteso, rotte["chat"])
check("rotte_sistema usa il .env dell'istanza",
      os.path.normcase(rotte["sistema"]) == atteso, rotte["sistema"])
check("backup usa il .env dell'istanza",
      os.path.normcase(rotte["backup"]) == atteso, rotte["backup"])
check("il tool web usa il .env dell'istanza",
      os.path.normcase(rotte["web_tool"]) == atteso, rotte["web_tool"])
check("webapp usa stato e log remoti dell'istanza",
      os.path.normcase(rotte["stato_remoto"]) ==
      os.path.normcase(os.path.join(casa_a, ".remote_state.json"))
      and os.path.normcase(rotte["log_remoto"]) ==
      os.path.normcase(os.path.join(casa_a, ".remote.log")),
      f"{rotte['stato_remoto']} {rotte['log_remoto']}")

print("\n[6] Backup: il .env e' un segreto solo, e torna nella home giusta")
CODICE_BACKUP = """
import json, os
from orchestra import backup
voci = backup.elenco(con_chiavi=True)
nomi = [v["nome"] for v in voci]
ris = backup.crea("", con_chiavi=True)
print(json.dumps({
    "voci": voci, "quante_env": nomi.count(".env"),
    "percorso": ris["percorso"],
}))
"""
# Nella home di A il .env esiste gia' dal punto [2].
with open(os.path.join(casa_a, "memory.md"), "w", encoding="utf-8") as f:
    f.write("# memoria\n")
bk = _python(casa_a, CODICE_BACKUP)
check("il .env compare una volta sola nell'elenco",
      bk["quante_env"] == 1, str(bk["voci"]))
voci_env = [v for v in bk["voci"] if v["nome"] == ".env"]
check("il .env e' marcato come segreto",
      bool(voci_env) and voci_env[0]["chiavi"] is True, str(voci_env))

casa_c = os.path.join(BASE, "cliente-c")
os.makedirs(casa_c)
CODICE_RIPRISTINO = """
import json
from orchestra import backup
ris = backup.ripristina(%r, con_chiavi=True)
print(json.dumps({"chiavi": ris["chiavi"],
                  "saltate": ris["chiavi_saltate"]}))
"""
rip = _python(casa_c, CODICE_RIPRISTINO % bk["percorso"])
check("il ripristino riporta le chiavi",
      rip["chiavi"] is True and rip["saltate"] is False, str(rip))
env_c = os.path.join(casa_c, ".env")
check("il .env ripristinato sta nella home di destinazione",
      os.path.isfile(env_c), env_c)
if os.path.isfile(env_c):
    with open(env_c, encoding="utf-8") as f:
        tc = f.read()
    check("il .env ripristinato e' quello di A",
          "ORCHESTRA_MODEL=modello-a" in tc, tc)
with open(os.path.join(casa_a, ".env"), encoding="utf-8") as f:
    check("il .env di A non e' stato toccato",
          "ORCHESTRA_MODEL=modello-a" in f.read())

print("\n[7] L'override dei test su ENV_PATH continua a funzionare")
CODICE_OVERRIDE = """
import json, os, tempfile
from orchestra import webapp, rotte_chat
finto = os.path.join(tempfile.mkdtemp(), ".env")
webapp.ENV_PATH = finto
rotte_chat.ENV_PATH = finto
print(json.dumps({"webapp": webapp._env_path(),
                  "chat": rotte_chat._env_path(), "finto": finto}))
"""
ov = _python(casa_a, CODICE_OVERRIDE)
check("webapp rispetta l'override", ov["webapp"] == ov["finto"], str(ov))
check("rotte_chat rispetta l'override", ov["chat"] == ov["finto"], str(ov))

print("\n[8] Migrazione: solo l'installazione normale eredita il vecchio .env")
import orchestra.dati as dati_mod  # noqa: E402

vecchio_pkg = os.path.join(BASE, "vecchio-pacchetto")
os.makedirs(vecchio_pkg)
with open(os.path.join(vecchio_pkg, ".env"), "w", encoding="utf-8") as f:
    f.write("ORCHESTRA_MODEL=vecchio\n")

def _migra(nuova: str, con_home: bool) -> list[str]:
    vecchie = (dati_mod.cartella_dati, dati_mod._percorsi_vecchi,
               os.environ.get("ORCHESTRA_HOME"))
    dati_mod.cartella_dati = lambda: nuova
    dati_mod._percorsi_vecchi = lambda: [vecchio_pkg]
    if con_home:
        os.environ["ORCHESTRA_HOME"] = nuova
    else:
        os.environ.pop("ORCHESTRA_HOME", None)
    try:
        return dati_mod.migra_da_vecchio()
    finally:
        dati_mod.cartella_dati, dati_mod._percorsi_vecchi, prima_home = vecchie
        if prima_home is None:
            os.environ.pop("ORCHESTRA_HOME", None)
        else:
            os.environ["ORCHESTRA_HOME"] = prima_home

nuova_normale = os.path.join(BASE, "normale")
os.makedirs(nuova_normale)
migrati = _migra(nuova_normale, False)
check("senza ORCHESTRA_HOME il vecchio .env viene copiato",
      os.path.isfile(os.path.join(nuova_normale, ".env")) and ".env" in migrati,
      str(migrati))
nuova_istanza = os.path.join(BASE, "istanza")
os.makedirs(nuova_istanza)
check("con ORCHESTRA_HOME il vecchio .env NON viene ereditato",
      not _migra(nuova_istanza, True)
      and not os.path.isfile(os.path.join(nuova_istanza, ".env")))
check("il .env originale non viene cancellato",
      os.path.isfile(os.path.join(vecchio_pkg, ".env")))
# Una destinazione gia' piena non si sovrascrive: la migrazione e' idempotente.
with open(os.path.join(vecchio_pkg, ".env"), "w", encoding="utf-8") as f:
    f.write("ORCHESTRA_MODEL=vecchio-nuovo\n")
with open(os.path.join(nuova_normale, ".env"), "w", encoding="utf-8") as f:
    f.write("ORCHESTRA_MODEL=locale\n")
_migra(nuova_normale, False)
with open(os.path.join(nuova_normale, ".env"), encoding="utf-8") as f:
    contenuto = f.read()
check("un .env gia' presente non viene sovrascritto",
      contenuto == "ORCHESTRA_MODEL=locale\n", contenuto)

print("\n[9] Stato remoto scritto e letto nella home giusta")
CODICE_REMOTO = """
import json
from orchestra import webapp
finto = object()
webapp.Handler._scrivi_stato_remoto(finto, {"pid": 4242, "port": 9000})
print(json.dumps({
    "letto": webapp.Handler._leggi_stato_remoto(finto),
    "stato": webapp._stato_remoto_path(),
    "log": webapp._log_remoto_path(),
}))
"""
remoto_a = _python(casa_a, CODICE_REMOTO)
remoto_b = _python(casa_b, CODICE_REMOTO.replace(
    "webapp.Handler._scrivi_stato_remoto(finto, {\"pid\": 4242, \"port\": 9000})",
    "pass"))
file_remoto_a = os.path.join(casa_a, ".remote_state.json")
file_remoto_b = os.path.join(casa_b, ".remote_state.json")
check("scrivere lo stato remoto crea il file nella home di A",
      os.path.isfile(file_remoto_a)
      and remoto_a["letto"] == {"pid": 4242, "port": 9000}, str(remoto_a))
check("B non vede lo stato remoto di A",
      not os.path.isfile(file_remoto_b) and remoto_b["letto"] == {},
      str(remoto_b))
check("lo stato remoto non viene scritto nella cartella del codice",
      not os.path.isfile(os.path.join(PACKAGE, ".remote_state.json")))

print("\n[10] La porta e' per istanza: .env, ambiente e --port")
casa_porta = os.path.join(BASE, "porta")
os.makedirs(casa_porta)
with open(os.path.join(casa_porta, ".env"), "w", encoding="utf-8") as f:
    f.write("ORCHESTRA_MODEL=finto\nORCHESTRA_PORT=8741\n")
CODICE_PORTA = """
import argparse
import json
import os

os.environ.pop("ORCHESTRA_PORT", None)
from orchestra import cli, percorsi, webapp


def prova(porta):
    visti = {}

    def finto(host, p, **kw):
        visti["porta"] = p

    webapp.serve = finto
    args = argparse.Namespace(
        host="127.0.0.1", port=porta, no_browser=True,
        remote=False, tunnel=False, tls_cert="", tls_key="", proxy=False)
    esito = cli.cmd_web(args)
    return {"codice": esito, "porta": visti.get("porta")}


dal_file = percorsi.porta_istanza()
cli_dal_file = prova(None)
os.environ["ORCHESTRA_PORT"] = "8743"
da_ambiente = percorsi.porta_istanza()
cli_da_ambiente = prova(None)
esplicita = prova(8750)
os.environ["ORCHESTRA_PORT"] = "zero"
invalida = percorsi.porta_istanza()
print(json.dumps({
    "dal_file": dal_file,
    "cli_dal_file": cli_dal_file,
    "da_ambiente": da_ambiente,
    "cli_da_ambiente": cli_da_ambiente,
    "esplicita": esplicita,
    "invalida": invalida,
}))
"""
porta = _python(casa_porta, CODICE_PORTA)
check("senza ambiente si legge ORCHESTRA_PORT dal .env",
      porta["dal_file"] == 8741, str(porta))
check("la CLI web usa la porta del .env se manca --port",
      porta["cli_dal_file"] == {"codice": 0, "porta": 8741}, str(porta))
check("ORCHESTRA_PORT nell'ambiente vince sul .env",
      porta["da_ambiente"] == 8743
      and porta["cli_da_ambiente"] == {"codice": 0, "porta": 8743},
      str(porta))
check("--port esplicito vince su ORCHESTRA_PORT e su .env",
      porta["esplicita"] == {"codice": 0, "porta": 8750}, str(porta))
check("una porta non valida torna al default 8737",
      porta["invalida"] == 8737, str(porta))

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
