"""Il gestore multi-istanza: menu, CLI e server separati.

Il test usa una cartella del gestore temporanea e avvia server veri solo
su localhost. Ogni istanza creata dal gestore ha la sua cartella dati,
la sua cartella progetto, la sua porta e il suo token API. Nessun dato
dell'installazione normale viene toccato.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

BASE = tempfile.mkdtemp(prefix="orch-istanze-test-")
GESTORE = os.path.join(BASE, "gestore")
HOME_TEST = os.path.join(BASE, "home-test")
os.environ["ORCHESTRA_ISTANZE_DIR"] = GESTORE
os.environ["ORCHESTRA_HOME"] = HOME_TEST

from orchestra import istanze  # noqa: E402

PASS, FAIL = [], []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def _env_cli() -> dict[str, str]:
    env = dict(os.environ)
    env["ORCHESTRA_ISTANZE_DIR"] = GESTORE
    env["ORCHESTRA_HOME"] = HOME_TEST
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    for chiave in ("ORCHESTRA_PROVIDER", "ORCHESTRA_MODEL",
                   "ORCHESTRA_API_TOKEN", "ORCHESTRA_BUDGET",
                   "ORCHESTRA_REMOTE_TOKEN", "ORCHESTRA_PROGETTO"):
        env.pop(chiave, None)
    return env


def _cli(*argomenti: str, input_text: str | None = None):
    return subprocess.run(
        [sys.executable, "-m", "orchestra.cli", "istanze", *argomenti],
        cwd=ROOT, env=_env_cli(), input=input_text,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=90,
    )


def _http(porta: int, percorso: str = "/api/state",
          token: str = "") -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=3)
    try:
        headers = {"Connection": "close"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        conn.request("GET", percorso, headers=headers)
        risposta = conn.getresponse()
        corpo = risposta.read()
        stato = risposta.status
    except (OSError, http.client.HTTPException) as e:
        return 0, {"errore_connessione": str(e)}
    finally:
        conn.close()
    try:
        dati = json.loads(corpo.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        dati = {}
    return stato, dati if isinstance(dati, dict) else {}


def _valore_env(casa: str, chiave: str) -> str:
    with open(os.path.join(casa, ".env"), encoding="utf-8") as f:
        for riga in f:
            testo = riga.strip()
            if testo.startswith(chiave + "="):
                return testo.split("=", 1)[1].strip()
    return ""


def _registro() -> dict:
    with open(os.path.join(GESTORE, "istanze.json"), encoding="utf-8") as f:
        return json.load(f)


def _porta_occupata_da_prova() -> tuple[socket.socket, int]:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    return s, s.getsockname()[1]


def _pulisci() -> None:
    for nome in ("cliente-a", "cliente-b", "cliente-c", "cliente-menu",
                 "cliente-rimuovi", "cliente-cancella"):
        with contextlib.suppress(istanze.GestoreError):
            istanze.ferma(nome)
    shutil.rmtree(BASE, ignore_errors=True)


print("\n[1] Il comando `istanze` e' registrato nella CLI")
r = _cli("--help")
check("help del gestore: exit 0", r.returncode == 0, r.stderr[-400:])
for parola in ("crea", "avvia", "ferma", "rimuovi", "stato", "elenco",
               "menu"):
    check(f"help del gestore nomina '{parola}'", parola in r.stdout,
          r.stdout[-400:])
r = _cli("stato")
check("senza istanze lo stato lo dice",
      r.returncode == 0 and "Nessuna istanza" in r.stdout,
      f"{r.returncode} {r.stdout[-300:]} {r.stderr[-300:]}")

try:
    print("\n[2] Creazione di due istanze con porte e cartelle separate")
    r_a = _cli("crea", "cliente-a")
    r_b = _cli("crea", "cliente-b")
    check("creazione di A: exit 0", r_a.returncode == 0, r_a.stderr[-500:])
    check("creazione di B: exit 0", r_b.returncode == 0, r_b.stderr[-500:])
    reg = _registro()
    voci = reg.get("istanze") or {}
    check("il registro contiene A e B",
          set(voci) == {"cliente-a", "cliente-b"}, str(sorted(voci)))
    if set(voci) == {"cliente-a", "cliente-b"}:
        a, b = voci["cliente-a"], voci["cliente-b"]
        p_a, p_b = int(a["porta"]), int(b["porta"])
        check("le porte sono valide e diverse",
              1 <= p_a <= 65535 and 1 <= p_b <= 65535 and p_a != p_b,
              f"{p_a} / {p_b}")
        check("le cartelle dati sono diverse e sotto il gestore",
              a["home"] != b["home"]
              and os.path.normcase(os.path.dirname(a["home"]))
              == os.path.normcase(os.path.join(GESTORE, "dati"))
              and os.path.normcase(os.path.dirname(b["home"]))
              == os.path.normcase(os.path.join(GESTORE, "dati")),
              f"{a['home']} / {b['home']}")
        check("le cartelle progetto sono diverse e sotto il gestore",
              a["root"] != b["root"]
              and os.path.normcase(os.path.dirname(a["root"]))
              == os.path.normcase(os.path.join(GESTORE, "progetti"))
              and os.path.normcase(os.path.dirname(b["root"]))
              == os.path.normcase(os.path.join(GESTORE, "progetti")),
              f"{a['root']} / {b['root']}")
        check("le cartelle dati e progetto esistono",
              all(os.path.isdir(v["home"]) and os.path.isdir(v["root"])
                  for v in (a, b)))
        check("ogni istanza ha il suo .env con la sua porta",
              _valore_env(a["home"], "ORCHESTRA_PORT") == str(p_a)
              and _valore_env(b["home"], "ORCHESTRA_PORT") == str(p_b),
              f"{_valore_env(a['home'], 'ORCHESTRA_PORT')} / "
              f"{_valore_env(b['home'], 'ORCHESTRA_PORT')}")
        tok_a = _valore_env(a["home"], "ORCHESTRA_API_TOKEN")
        tok_b = _valore_env(b["home"], "ORCHESTRA_API_TOKEN")
        check("i token API generati sono presenti e diversi",
              bool(tok_a) and bool(tok_b) and tok_a != tok_b,
              f"{tok_a!r} / {tok_b!r}")
        check("ogni .env ha provider e modello predefiniti",
              bool(_valore_env(a["home"], "ORCHESTRA_PROVIDER"))
              and bool(_valore_env(a["home"], "ORCHESTRA_MODEL")))
        check("ogni istanza ha la sua memoria",
              os.path.isfile(os.path.join(a["home"], "memory.md"))
              and os.path.isfile(os.path.join(b["home"], "memory.md")))
        check("i file di configurazione sono uno per istanza",
              os.path.normcase(os.path.join(a["home"], ".env"))
              != os.path.normcase(os.path.join(b["home"], ".env")))
        r_st = _cli("stato")
        check("`istanze stato` elenca A e B",
              r_st.returncode == 0
              and "cliente-a" in r_st.stdout and "cliente-b" in r_st.stdout
              and "spenta" in r_st.stdout,
              f"{r_st.returncode} {r_st.stdout[-500:]}")
        r_det = _cli("stato", "cliente-a")
        check("`istanze stato cliente-a` mostra porta, dati e progetto",
              r_det.returncode == 0 and str(p_a) in r_det.stdout
              and os.path.basename(a["home"]) in r_det.stdout
              and "spenta" in r_det.stdout,
              f"{r_det.returncode} {r_det.stdout[-500:]}")
    else:
        a = b = {}
        p_a = p_b = 0
        tok_a = tok_b = ""

    print("\n[3] Controlli sui dati e sulle porte doppie")
    r = _cli("crea", "cliente-a")
    check("lo stesso nome non si crea due volte",
          r.returncode != 0 and "esiste gia" in r.stderr,
          f"{r.returncode} {r.stderr[-300:]}")
    if p_a:
        r = _cli("crea", "cliente-c", "--porta", str(p_a))
        check("una porta gia' assegnata viene rifiutata",
              r.returncode != 0 and "gia' assegnata" in r.stderr,
              f"{r.returncode} {r.stderr[-300:]}")
    s_occ, p_occ = _porta_occupata_da_prova()
    try:
        r = _cli("crea", "cliente-c", "--porta", str(p_occ))
        check("una porta occupata da un altro processo viene rifiutata",
              r.returncode != 0 and "occupata" in r.stderr,
              f"{r.returncode} {r.stderr[-300:]}")
    finally:
        s_occ.close()
    if tok_a:
        # Con "=" e non con lo spazio: un token generato puo' iniziare con
        # '-', e argparse lo leggerebbe come un'opzione invece che come valore.
        r = _cli("crea", "cliente-c", f"--token={tok_a}")
        check("lo stesso token API non si riusa in un'altra istanza",
              r.returncode != 0 and "gia' usato" in r.stderr,
              f"{r.returncode} {r.stderr[-300:]}")
    r = _cli("crea", "Nome Con Spazi")
    check("un nome non valido viene rifiutato",
          r.returncode != 0 and "nome non valido" in r.stderr,
          f"{r.returncode} {r.stderr[-300:]}")
    casa_occupata = os.path.join(BASE, "casa-gia-usata")
    os.makedirs(casa_occupata)
    prezioso = os.path.join(casa_occupata, "prezioso.txt")
    with open(prezioso, "w", encoding="utf-8") as f:
        f.write("non toccare")
    r = _cli("crea", "cliente-c", "--cartella", casa_occupata)
    check("una cartella dati non vuota non viene sovrascritta",
          r.returncode != 0 and "non e' vuota" in r.stderr
          and open(prezioso, encoding="utf-8").read() == "non toccare",
          f"{r.returncode} {r.stderr[-300:]}")
    check("i tentativi falliti non aggiungono istanze",
          set((_registro().get("istanze") or {})) == {"cliente-a", "cliente-b"},
          str(sorted(_registro().get("istanze") or {})))

    casa_c = os.path.join(BASE, "cartella-custom-c")
    progetto_c = os.path.join(BASE, "progetto-custom-c")
    r = _cli("crea", "cliente-c", "--cartella", casa_c, "--progetto", progetto_c)
    check("creazione con cartelle scelte a mano: exit 0",
          r.returncode == 0, r.stderr[-400:])
    c = (_registro().get("istanze") or {}).get("cliente-c") or {}
    check("le cartelle scelte a mano vengono usate davvero",
          os.path.normcase(c.get("home", "")) == os.path.normcase(casa_c)
          and os.path.normcase(c.get("root", "")) == os.path.normcase(progetto_c)
          and os.path.isdir(casa_c) and os.path.isdir(progetto_c),
          str(c))
    check("anche la terza istanza ha una porta diversa",
          bool(c) and int(c.get("porta") or 0) not in (p_a, p_b)
          and 1 <= int(c.get("porta") or 0) <= 65535, str(c))

    print("\n[4] Avvio e fermata di due istanze insieme")
    r_av_a = _cli("avvia", "cliente-a", "--attesa", "25")
    check("avvio di A: exit 0", r_av_a.returncode == 0,
          f"{r_av_a.stdout[-500:]} {r_av_a.stderr[-500:]}")
    r_av_b = _cli("avvia", "cliente-b", "--attesa", "25")
    check("avvio di B: exit 0", r_av_b.returncode == 0,
          f"{r_av_b.stdout[-500:]} {r_av_b.stderr[-500:]}")
    s_a = istanze.stato("cliente-a") if p_a else {}
    s_b = istanze.stato("cliente-b") if p_b else {}
    check("A e B risultano accese insieme",
          s_a.get("stato") == "accesa" and s_b.get("stato") == "accesa",
          f"{s_a} / {s_b}")
    check("ogni istanza accesa ha un PID diverso",
          bool(s_a.get("pid")) and bool(s_b.get("pid"))
          and s_a.get("pid") != s_b.get("pid"),
          f"{s_a.get('pid')} / {s_b.get('pid')}")
    check("entrambe le porte rispondono su localhost",
          _http(p_a)[0] == 200 and _http(p_b)[0] == 200,
          f"{_http(p_a)[0]} / {_http(p_b)[0]}")
    check("i log stanno nella cartella dati di ciascuna istanza",
          os.path.isfile(os.path.join(a["home"], "orchestra.log"))
          and os.path.isfile(os.path.join(b["home"], "orchestra.log")))
    check("il file del PID sta nella cartella dati",
          os.path.isfile(os.path.join(a["home"], "orchestra.pid"))
          and os.path.isfile(os.path.join(b["home"], "orchestra.pid")))
    s_c = istanze.stato("cliente-c")
    check("la terza istanza resta ferma mentre A e B sono accese",
          s_c.get("stato") == "spenta", str(s_c))

    if tok_a and tok_b:
        check("il token di A apre la propria API",
              _http(p_a, "/api/budget/residuo", tok_a)[0] == 200)
        check("il token di B apre la propria API",
              _http(p_b, "/api/budget/residuo", tok_b)[0] == 200)
        check("il token di B non apre l'API di A",
              _http(p_a, "/api/budget/residuo", tok_b)[0] == 401)
        check("il token di A non apre l'API di B",
              _http(p_b, "/api/budget/residuo", tok_a)[0] == 401)

    r_rm_acc = _cli("rimuovi", "cliente-a", "--cancella-dati",
                    input_text="s\n")
    check("un'istanza accesa non si rimuove",
          r_rm_acc.returncode != 0 and "non e' ferma" in r_rm_acc.stderr
          and "cliente-a" in (_registro().get("istanze") or {})
          and os.path.isdir(a["home"]),
          f"{r_rm_acc.returncode} {r_rm_acc.stderr[-300:]}")

    pid_a = s_a.get("pid")
    r_di = _cli("avvia", "cliente-a", "--attesa", "5")
    s_a_di = istanze.stato("cliente-a")
    check("un secondo avvio di A non crea un altro server",
          r_di.returncode == 0 and "gia' accesa" in r_di.stdout
          and s_a_di.get("pid") == pid_a,
          f"{r_di.returncode} {r_di.stdout[-300:]} {s_a_di}")

    r_fa = _cli("ferma", "cliente-a")
    check("ferma A: exit 0", r_fa.returncode == 0,
          f"{r_fa.stdout[-400:]} {r_fa.stderr[-400:]}")
    s_a_f = istanze.stato("cliente-a")
    s_b_f = istanze.stato("cliente-b")
    check("dopo la fermata A e' spenta e B e' ancora accesa",
          s_a_f.get("stato") == "spenta" and s_a_f.get("pid") is None
          and s_b_f.get("stato") == "accesa",
          f"{s_a_f} / {s_b_f}")
    check("dopo la fermata la porta di A non risponde, quella di B si'",
          _http(p_a)[0] == 0 and _http(p_b)[0] == 200,
          f"{_http(p_a)[0]} / {_http(p_b)[0]}")
    check("la fermata toglie il file del PID di A",
          not os.path.exists(os.path.join(a["home"], "orchestra.pid")))
    r_fa2 = _cli("ferma", "cliente-a")
    check("fermare un'istanza gia' ferma non e' un errore",
          r_fa2.returncode == 0 and "gia' ferma" in r_fa2.stdout,
          f"{r_fa2.returncode} {r_fa2.stdout[-300:]}")
    r_fb = _cli("ferma", "cliente-b")
    check("ferma B: exit 0 e stato spento",
          r_fb.returncode == 0 and istanze.stato("cliente-b").get("stato") == "spenta",
          f"{r_fb.returncode} {r_fb.stdout[-300:]} {r_fb.stderr[-300:]}")
    check("nessuna delle due porte risponde piu'",
          _http(p_a)[0] == 0 and _http(p_b)[0] == 0)

    print("\n[5] Rimozione di un'istanza ferma")
    r_cr = _cli("crea", "cliente-rimuovi")
    r_crea_cd = _cli("crea", "cliente-cancella")
    check("creazione delle istanze da rimuovere: exit 0",
          r_cr.returncode == 0 and r_crea_cd.returncode == 0,
          f"{r_cr.stderr[-300:]} {r_crea_cd.stderr[-300:]}")
    voci_rm = _registro().get("istanze") or {}
    d_rm = voci_rm.get("cliente-rimuovi") or {}
    d_cd = voci_rm.get("cliente-cancella") or {}
    check("le due istanze da rimuovere sono registrate",
          bool(d_rm.get("home")) and bool(d_cd.get("home")))
    sentinella_cd = os.path.join(d_cd.get("root", ""), "prezioso.txt")
    with open(sentinella_cd, "w", encoding="utf-8") as f:
        f.write("da non cancellare")

    r_no = _cli("rimuovi", "cliente-rimuovi", input_text="\n")
    check("conferma vuota: l'istanza e i dati restano",
          r_no.returncode == 0 and "annullata" in r_no.stdout
          and "cliente-rimuovi" in (_registro().get("istanze") or {})
          and os.path.isdir(d_rm.get("home", "")),
          f"{r_no.returncode} {r_no.stdout[-300:]} {r_no.stderr[-300:]}")

    r_rm = _cli("rimuovi", "cliente-rimuovi", input_text="s\n")
    check("rimuove l'istanza dal gestore e lascia i dati",
          r_rm.returncode == 0
          and "cliente-rimuovi" not in (_registro().get("istanze") or {})
          and os.path.isfile(os.path.join(d_rm.get("home", ""), ".env"))
          and os.path.isdir(d_rm.get("root", ""))
          and "dati restano" in r_rm.stdout,
          f"{r_rm.returncode} {r_rm.stdout[-300:]} {r_rm.stderr[-300:]}")

    r_cd_no = _cli("rimuovi", "cliente-cancella", "--cancella-dati",
                   input_text="n\n")
    check("con --cancella-dati senza conferma non cancella niente",
          r_cd_no.returncode == 0 and "annullata" in r_cd_no.stdout
          and "cliente-cancella" in (_registro().get("istanze") or {})
          and os.path.isdir(d_cd.get("home", "")),
          f"{r_cd_no.returncode} {r_cd_no.stdout[-300:]} {r_cd_no.stderr[-300:]}")

    r_cd = _cli("rimuovi", "cliente-cancella", "--cancella-dati",
                input_text="s\n")
    check("con --cancella-dati cancella solo la cartella dati",
          r_cd.returncode == 0
          and "cliente-cancella" not in (_registro().get("istanze") or {})
          and not os.path.exists(d_cd.get("home", ""))
          and os.path.isfile(sentinella_cd)
          and os.path.isdir(d_cd.get("root", ""))
          and os.path.isdir(c.get("home", ""))
          and "dati cancellati" in r_cd.stdout,
          f"{r_cd.returncode} {r_cd.stdout[-300:]} {r_cd.stderr[-300:]}")

    r_nf = _cli("rimuovi", "istanza-inesistente", input_text="s\n")
    check("rimuovere un'istanza inesistente e' un errore",
          r_nf.returncode != 0 and "non trovata" in r_nf.stderr,
          f"{r_nf.returncode} {r_nf.stderr[-300:]}")

    print("\n[6] Menu interattivo")
    r_menu = _cli(input_text="1\n6\n")
    check("il menu si apre e si chiude con 6",
          r_menu.returncode == 0 and "gestore istanze" in r_menu.stdout
          and "cliente-a" in r_menu.stdout and "cliente-b" in r_menu.stdout
          and "rimuovi un'istanza ferma" in r_menu.stdout,
          f"{r_menu.returncode} {r_menu.stdout[-500:]} {r_menu.stderr[-300:]}")
    input_menu = "\n".join(
        ["2", "cliente-menu", "", "", "", "", "6"]
    ) + "\n"
    r_menu_crea = _cli(input_text=input_menu)
    check("il menu crea una nuova istanza con i valori predefiniti",
          r_menu_crea.returncode == 0
          and "cliente-menu" in r_menu_crea.stdout
          and "cliente-menu" in (_registro().get("istanze") or {}),
          f"{r_menu_crea.returncode} {r_menu_crea.stdout[-500:]} "
          f"{r_menu_crea.stderr[-300:]}")
    m = (_registro().get("istanze") or {}).get("cliente-menu") or {}
    if m:
        check("l'istanza del menu ha cartella, porta e token propri",
              os.path.isdir(m.get("home", ""))
              and os.path.isdir(m.get("root", ""))
              and os.path.normcase(os.path.dirname(m["home"]))
              == os.path.normcase(os.path.join(GESTORE, "dati"))
              and int(m.get("porta") or 0) not in (
                  p_a, p_b, int(c.get("porta") or 0))
              and bool(_valore_env(m["home"], "ORCHESTRA_API_TOKEN"))
              and _valore_env(m["home"], "ORCHESTRA_API_TOKEN") not in (
                  tok_a, tok_b),
              str(m))
    input_rm_menu = "\n".join(
        ["5", "cliente-menu", "s", "n", "6"]
    ) + "\n"
    r_menu_rm = _cli(input_text=input_rm_menu)
    check("il menu rimuove dopo conferma e lascia i dati",
          r_menu_rm.returncode == 0
          and "cliente-menu" not in (_registro().get("istanze") or {})
          and os.path.isdir(m.get("home", ""))
          and os.path.isdir(m.get("root", ""))
          and "dati restano" in r_menu_rm.stdout,
          f"{r_menu_rm.returncode} {r_menu_rm.stdout[-500:]} "
          f"{r_menu_rm.stderr[-300:]}")
finally:
    _pulisci()

print("\n" + "=" * 60)
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
