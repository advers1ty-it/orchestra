"""Aggiornamento dal web con server vero, download finto e pagina ricaricata.

Il test copia l'installazione in una cartella temporanea, avvia il server
su quella copia e mette su GitHub finto una release nuova. Lo zip della
release arriva da un piccolo server HTTP locale, con il suo sha256: il
codice vero di `update.scarica` lo scarica, `update.applica` lo applica
alla copia, il server si riavvia e la nuova pagina viene servita. Un probe
Node esegue il bundle della UI contro il server vero, clicca «Aggiorna e
riavvia», aspetta `location.reload()` e controlla che la pagina nuova sia
quella della versione aggiornata. Nessuna rete esterna e nessun dato
dell'utente vengono toccati.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HELPER = os.path.join(HERE, "_aggiornamento_web_serve.py")
sys.path.insert(0, HERE)

from _ordine import ORDER  # noqa: E402

PASS: list[str] = []
FAIL: list[str] = []

# File dell'installazione che non vanno copiati nella prova: segreti,
# stato runtime e cache del compilatore.
_IGNORA = (
    "__pycache__", "*.pyc", "*.pyo", ".env", "token.txt", "nous_auth.json",
    ".remote_state.json", "budget_global.json", "goals.json",
    "goals.json.tmp", "memory.md", "memoria_config.json", "*.db",
    "*.db-wal", "*.db-shm", "*.log", "*.zip", "*.backup", "*.tmp",
)

BASE = ""
HOME = ""
PROGETTO = ""
INSTALL = ""
PIDFILE = ""
LOG = ""
ZIP_PATH = ""


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def _porta_libera() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _log() -> str:
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            return f.read()[-2500:]
    except OSError:
        return ""


def _leggi_versione(cartella: str) -> str:
    with open(os.path.join(cartella, "orchestra", "__init__.py"),
              encoding="utf-8") as f:
        testo = f.read()
    m = re.search(r"""__version__\s*=\s*["']([^"']+)["']""", testo)
    return m.group(1) if m else ""


def _prossima_versione(vecchia: str) -> str:
    parti = vecchia.split(".")
    if parti and parti[-1].isdigit():
        parti[-1] = str(int(parti[-1]) + 1)
        return ".".join(parti)
    return "99.99.99"


def _marca_html(testo: str, versione: str) -> str:
    marker = f"<!-- versione-prova: {versione} -->"
    if marker in testo:
        return testo
    if "</body>" in testo:
        return testo.replace("</body>", marker + "\n</body>", 1)
    return testo + "\n" + marker + "\n"


def _prepara(porta: int) -> tuple[str, str]:
    global HOME, PROGETTO, INSTALL, PIDFILE, LOG, ZIP_PATH, BASE
    BASE = tempfile.mkdtemp(prefix="orch-update-web-")
    HOME = os.path.join(BASE, "home")
    PROGETTO = os.path.join(BASE, "progetto")
    INSTALL = os.path.join(BASE, "install")
    PIDFILE = os.path.join(BASE, "server.pid")
    LOG = os.path.join(BASE, "server.log")
    for cartella in (HOME, PROGETTO, INSTALL):
        os.makedirs(cartella, exist_ok=True)
    os.makedirs(os.path.join(INSTALL, "skills"), exist_ok=True)
    shutil.copytree(
        os.path.join(ROOT, "orchestra"),
        os.path.join(INSTALL, "orchestra"),
        ignore=shutil.ignore_patterns(*_IGNORA),
    )
    vecchia = _leggi_versione(INSTALL)
    nuova = _prossima_versione(vecchia)
    if not vecchia or not nuova:
        raise RuntimeError("versione dell'installazione non leggibile")
    index_path = os.path.join(INSTALL, "orchestra", "web", "index.html")
    with open(index_path, encoding="utf-8") as f:
        html_originale = f.read()
    with open(index_path, "w", encoding="utf-8", newline="") as f:
        f.write(_marca_html(html_originale, vecchia))

    ZIP_PATH = os.path.join(BASE, f"orchestra-{nuova}.zip")
    radice_zip = f"orchestra-{nuova}"
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as z:
        base_orchestra = os.path.join(INSTALL, "orchestra")
        for dp, dirs, files in os.walk(base_orchestra):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for fn in files:
                if fn.endswith((".pyc", ".pyo")):
                    continue
                pieno = os.path.join(dp, fn)
                rel = os.path.relpath(pieno, INSTALL).replace(os.sep, "/")
                if rel == "orchestra/__init__.py":
                    with open(pieno, encoding="utf-8") as f:
                        testo = f.read()
                    testo = re.sub(
                        r"""(__version__\s*=\s*["'])[^"']+(["'])""",
                        lambda m: m.group(1) + nuova + m.group(2),
                        testo, count=1)
                    z.writestr(f"{radice_zip}/{rel}", testo.encode("utf-8"))
                elif rel == "orchestra/web/index.html":
                    z.writestr(f"{radice_zip}/{rel}",
                               _marca_html(html_originale, nuova).encode("utf-8"))
                else:
                    with open(pieno, "rb") as f:
                        z.writestr(f"{radice_zip}/{rel}", f.read())
        z.writestr(f"{radice_zip}/orchestra/_prova_aggiornamento.txt",
                   nuova + "\n")

    with open(os.path.join(HOME, ".env"), "w", encoding="utf-8") as f:
        f.write("ORCHESTRA_PROVIDER=openrouter\n"
                "ORCHESTRA_MODEL=prova/modello\n"
                "OPENROUTER_API_KEY=chiave-di-prova\n"
                f"ORCHESTRA_PORT={porta}\n"
                f"ORCHESTRA_ROOT={PROGETTO}\n")
    with open(os.path.join(HOME, "memory.md"), "w", encoding="utf-8") as f:
        f.write("memoria iniziale del test\n")
    return vecchia, nuova


def _env_server(porta: int, zip_url: str, zip_sha: str,
                versione: str, note: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("ORCHESTRA_")}
    env.update({
        "ORCHESTRA_HOME": HOME,
        "ORCHESTRA_ROOT": PROGETTO,
        "ORCHESTRA_TEST_PORT": str(porta),
        "ORCHESTRA_TEST_PIDFILE": PIDFILE,
        "ORCHESTRA_TEST_INSTALL": INSTALL,
        "ORCHESTRA_TEST_ZIP_URL": zip_url,
        "ORCHESTRA_TEST_ZIP_SHA": zip_sha,
        "ORCHESTRA_TEST_VERSION": versione,
        "ORCHESTRA_TEST_NOTE": note,
        "PYTHONPATH": INSTALL,
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
    })
    return env


def _leggi(percorso: str) -> str | None:
    try:
        with open(percorso, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _http(porta: int, metodo: str, percorso: str, *,
          body: object = None, headers: dict[str, str] | None = None,
          timeout: float = 30.0) -> tuple[int, bytes, dict[str, str]]:
    intestazioni = {"Connection": "close"}
    if headers:
        intestazioni.update(headers)
    corpo = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            corpo = bytes(body)
        else:
            corpo = json.dumps(body).encode("utf-8")
            intestazioni.setdefault("Content-Type", "application/json")
    try:
        conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=timeout)
        try:
            conn.request(metodo, percorso, body=corpo, headers=intestazioni)
            risposta = conn.getresponse()
            letto = risposta.read()
            stato = risposta.status
            testa = {k.lower(): v for k, v in risposta.getheaders()}
        finally:
            conn.close()
    except (OSError, http.client.HTTPException) as e:
        return 0, str(e).encode("utf-8"), {}
    return stato, letto, testa


def _json_http(porta: int, metodo: str, percorso: str, *,
               body: object = None, timeout: float = 30.0) -> tuple[int, dict]:
    stato, letto, _ = _http(porta, metodo, percorso, body=body,
                            timeout=timeout)
    try:
        dati = json.loads(letto.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        dati = {}
    return stato, dati if isinstance(dati, dict) else {}


def _attendi_avvio(porta: int, processo: subprocess.Popen | None,
                   secondi: float = 40.0) -> tuple[bool, str]:
    fine = time.monotonic() + secondi
    while time.monotonic() < fine:
        if processo is not None and processo.poll() is not None:
            return False, (f"il processo e' uscito con codice "
                           f"{processo.returncode}: {_log()}")
        stato, _ = _json_http(porta, "GET", "/api/state", timeout=2.0)
        if stato == 200:
            return True, ""
        time.sleep(0.15)
    return False, f"nessuna risposta entro {secondi}s: {_log()}"


def _pid_corrente() -> int:
    try:
        with open(PIDFILE, encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


def _pid_vivo(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        esito = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
            capture_output=True, text=True, timeout=10)
        return f'"{pid}"' in (esito.stdout or "")
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _ferma(processo: subprocess.Popen | None) -> None:
    pid = _pid_corrente()
    if os.name == "nt":
        if pid:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=20)
    elif pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if processo is not None and processo.poll() is None:
        try:
            processo.terminate()
            processo.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            try:
                processo.kill()
                processo.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
    if pid:
        for _ in range(25):
            if not _pid_vivo(pid):
                break
            time.sleep(0.2)


def _rimuovi_base() -> bool:
    for _ in range(15):
        try:
            shutil.rmtree(BASE)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.3)
    return not os.path.exists(BASE)


def _avvia_download(zip_bytes: bytes, zip_nome: str):
    scarichi: list[str] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/" + zip_nome:
                self.send_error(404)
                return
            scarichi.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(len(zip_bytes)))
            self.end_headers()
            try:
                self.wfile.write(zip_bytes)
            except OSError:
                pass

        def log_message(self, *a: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, int(server.server_address[1]), scarichi


def _probe_node(porta: int, vecchia: str, nuova: str,
                old_marker: str, new_marker: str) -> tuple[dict, str]:
    dom = open(os.path.join(HERE, "_dom_provider.js"),
               encoding="utf-8").read()
    sorgenti = {
        nome: open(os.path.join(INSTALL, "orchestra", "web", nome),
                   encoding="utf-8").read()
        for nome in ORDER
    }
    prelude = r"""
const __base = process.env.ORCHESTRA_TEST_BASE_URL;
globalThis.__fetchLog = [];
globalThis.fetch = function (u, o) {
  const url = String(u);
  globalThis.__fetchLog.push({url, method: (o && o.method) || "GET"});
  return __fetchNativoNode(url.startsWith("/") ? __base + url : url, o);
};
globalThis.__ricaricata = false;
globalThis.location = {
  reload: function () { globalThis.__ricaricata = true; }
};
"""
    probe = r"""
(async function () {
  const OUT = {errori: [], ricaricata: false};
  const attendi = (ms) => new Promise((r) => setTimeout(r, ms));
  try {
    const t0 = Date.now();
    while (!AGG_STATO.dati && Date.now() - t0 < 15000) await attendi(100);
    const box = document.getElementById("avviso-aggiornamento");
    OUT.bannerVisibile = !box.hidden;
    OUT.titolo = String(document.getElementById("avviso-agg-titolo").textContent || "");
    OUT.localePrima = AGG_STATO.dati ? String(AGG_STATO.dati.locale || "") : "";
    OUT.remota = AGG_STATO.dati ? String(AGG_STATO.dati.remota || "") : "";
    OUT.bottone = String(document.getElementById("avviso-agg-aggiorna").textContent || "");
    document.getElementById("avviso-agg-aggiorna").fire("click");
    const t1 = Date.now();
    while (!globalThis.__ricaricata && Date.now() - t1 < 50000) await attendi(100);
    OUT.ricaricata = globalThis.__ricaricata === true;
    OUT.postVisto = globalThis.__fetchLog.some((x) =>
      x.method === "POST" && x.url === "/api/aggiornamento/installa");
    const html = await (await globalThis.fetch("/")).text();
    OUT.paginaNuova = html.indexOf(process.env.ORCHESTRA_TEST_MARKER_NEW) >= 0;
    OUT.paginaVecchia = html.indexOf(process.env.ORCHESTRA_TEST_MARKER_OLD) >= 0;
    const stato = await (await globalThis.fetch("/api/state")).json();
    OUT.versioneDopo = String((stato && stato.version) || "");
    const rispostaAgg = await globalThis.fetch("/api/aggiornamento");
    OUT.aggStato = rispostaAgg.status;
    const aggTesto = await rispostaAgg.text();
    OUT.aggTesto = aggTesto.slice(0, 300);
    let agg = {};
    try { agg = JSON.parse(aggTesto); } catch (e) { OUT.aggParse = String(e); }
    OUT.aggDopo = {
      ok: agg.ok === true,
      locale: String(agg.locale || ""),
      remota: String(agg.remota || ""),
      aggiornamento: agg.aggiornamento === true,
      release: Array.isArray(agg.release) ? agg.release.length : -1,
    };
  } catch (e) {
    OUT.errori.push(String((e && e.stack) || e));
  }
  const riga = "AGGE2E" + JSON.stringify(OUT);
  process.stdout.write(riga + "\n", () => process.exit(0));
})();
"""
    script = os.path.join(BASE, "probe.js")
    with open(script, "w", encoding="utf-8") as f:
        # `_dom_provider.js` definisce un fetch finto: il fetch nativo di
        # Node va catturato prima, altrimenti il wrapper chiamerebbe quello.
        f.write("const __fetchNativoNode = globalThis.fetch.bind(globalThis);\n"
                + dom + "\n;\n" + prelude + "\n;\n"
                + "\n;\n".join(sorgenti[n] for n in ORDER)
                + "\n;\n" + probe)
    env = dict(os.environ)
    env.update({
        "ORCHESTRA_WEB_INDEX": os.path.join(INSTALL, "orchestra", "web",
                                             "index.html"),
        "ORCHESTRA_TEST_BASE_URL": f"http://127.0.0.1:{porta}",
        "ORCHESTRA_TEST_MARKER_OLD": old_marker,
        "ORCHESTRA_TEST_MARKER_NEW": new_marker,
    })
    proc = subprocess.run(["node", script], capture_output=True, text=True,
                          timeout=100, cwd=ROOT, env=env)
    uscita = proc.stdout or ""
    righe = [r for r in uscita.splitlines() if r.startswith("AGGE2E")]
    if not righe:
        return {}, (uscita[-800:] + "\n" + (proc.stderr or "")[-1200:])
    try:
        return json.loads(righe[-1][6:]), proc.stderr or ""
    except ValueError as e:
        return {}, f"output Node non valido: {e}: {righe[-1][:500]}"


def main() -> int:
    porta = _porta_libera()
    vecchia, nuova = _prepara(porta)
    old_marker = f"<!-- versione-prova: {vecchia} -->"
    new_marker = f"<!-- versione-prova: {nuova} -->"
    with open(ZIP_PATH, "rb") as f:
        zip_bytes = f.read()
    zip_nome = os.path.basename(ZIP_PATH)
    zip_sha = hashlib.sha256(zip_bytes).hexdigest()
    nota = "## Novità\n- Prova aggiornamento dal web\n"
    download_server, download_port, scarichi = _avvia_download(
        zip_bytes, zip_nome)
    gestore = open(LOG, "w", encoding="utf-8")
    processo: subprocess.Popen | None = None
    try:
        env = _env_server(
            porta, f"http://127.0.0.1:{download_port}/{zip_nome}",
            zip_sha, nuova, nota)
        processo = subprocess.Popen(
            [sys.executable, HELPER, str(porta)],
            cwd=BASE, env=env, stdout=gestore,
            stderr=subprocess.STDOUT, text=True,
        )
        print("\n[1] Il server parte dalla copia temporanea vecchia")
        pronto, errore = _attendi_avvio(porta, processo)
        check("il server risponde su localhost", pronto, errore)
        if pronto:
            stato, state = _json_http(porta, "GET", "/api/state")
            check("la versione iniziale e' quella vecchia",
                  stato == 200 and state.get("version") == vecchia,
                  f"{stato} {state.get('version')} vs {vecchia}")
            stato, html_iniziale, _ = _http(porta, "GET", "/")
            html_testo = html_iniziale.decode("utf-8", "replace")
            check("la pagina iniziale e' quella vecchia",
                  stato == 200 and old_marker in html_testo
                  and new_marker not in html_testo,
                  f"{stato} marker vecchio={old_marker in html_testo} "
                  f"nuovo={new_marker in html_testo}")
            check("prima dell'aggiornamento niente download",
                  not scarichi, str(scarichi))

            print("\n[2] La rotta di controllo vede la release nuova")
            stato, agg = _json_http(porta, "GET", "/api/aggiornamento")
            prima = (agg.get("release") or [{}])[0]
            check("controllo: versione nuova disponibile",
                  stato == 200 and agg.get("ok") is True
                  and agg.get("locale") == vecchia
                  and agg.get("remota") == nuova
                  and agg.get("aggiornamento") is True
                  and prima.get("tag") == "v" + nuova,
                  f"{stato} {agg}")
            check("controllo: il changelog viene dalle note finte",
                  any("Prova aggiornamento dal web" in str(b.get("testo"))
                      for b in (prima.get("blocchi") or [])),
                  str(prima.get("blocchi")))

            print("\n[3] La UI clicca Aggiorna, aspetta il riavvio e ricarica")
            pid_prima = _pid_corrente()
            dati_ui, errore_node = _probe_node(
                porta, vecchia, nuova, old_marker, new_marker)
            check("il probe Node ha girato",
                  bool(dati_ui), errore_node[-1200:])
            check("nessun errore nel probe della UI",
                  dati_ui.get("errori") == [], str(dati_ui.get("errori")))
            check("la notifica compare con la versione nuova",
                  dati_ui.get("bannerVisibile") is True
                  and nuova in str(dati_ui.get("titolo"))
                  and dati_ui.get("localePrima") == vecchia
                  and dati_ui.get("remota") == nuova,
                  str(dati_ui))
            check("il clic chiama la POST di installazione",
                  dati_ui.get("postVisto") is True, str(dati_ui))
            check("dopo il riavvio la pagina chiama location.reload()",
                  dati_ui.get("ricaricata") is True, str(dati_ui))
            check("la pagina ricaricata e' quella della versione nuova",
                  dati_ui.get("paginaNuova") is True
                  and dati_ui.get("paginaVecchia") is False,
                  str(dati_ui))
            check("dopo il riavvio /api/state riporta la versione nuova",
                  dati_ui.get("versioneDopo") == nuova, str(dati_ui))
            agg_dopo = dati_ui.get("aggDopo") or {}
            check("dopo il riavvio il controllo dice aggiornato",
                  agg_dopo.get("ok") is True
                  and agg_dopo.get("locale") == nuova
                  and agg_dopo.get("remota") == nuova
                  and agg_dopo.get("aggiornamento") is False
                  and int(agg_dopo.get("release", -1)) >= 1,
                  f"{agg_dopo} stato={dati_ui.get('aggStato')} "
                  f"testo={str(dati_ui.get('aggTesto'))[:300]!r} "
                  f"parse={dati_ui.get('aggParse')}")

            print("\n[4] Download finto, applicazione e file conservati")
            check("il download finto e' stato scaricato una volta",
                  len(scarichi) == 1 and scarichi[0] == "/" + zip_nome,
                  str(scarichi))
            init_dopo = _leggi(os.path.join(INSTALL, "orchestra", "__init__.py"))
            check("il codice applicato ha la versione nuova",
                  init_dopo is not None
                  and f'__version__ = "{nuova}"' in init_dopo
                  and f'__version__ = "{vecchia}"' not in init_dopo,
                  (init_dopo or "file mancante")[-500:])
            marker_file = _leggi(os.path.join(
                INSTALL, "orchestra", "_prova_aggiornamento.txt"))
            check("i file nuovi dello zip sono stati copiati",
                  marker_file is not None and marker_file.strip() == nuova,
                  str(marker_file))
            html_dopo = _leggi(os.path.join(INSTALL, "orchestra", "web",
                                            "index.html"))
            check("la pagina sul disco e' quella nuova",
                  html_dopo is not None and new_marker in html_dopo
                  and old_marker not in html_dopo)
            backup_dir = INSTALL + ".backup"
            init_backup = _leggi(os.path.join(backup_dir, "orchestra",
                                              "__init__.py"))
            check("il backup contiene il file vecchio prima di sostituirlo",
                  init_backup is not None
                  and f'__version__ = "{vecchia}"' in init_backup,
                  backup_dir)
            env_dopo = _leggi(os.path.join(HOME, ".env")) or ""
            memoria_dopo = _leggi(os.path.join(HOME, "memory.md")) or ""
            check("configurazione e dati dell'istanza restano intatti",
                  "OPENROUTER_API_KEY=chiave-di-prova" in env_dopo
                  and "memoria iniziale del test" in memoria_dopo,
                  env_dopo)
            pid_dopo = _pid_corrente()
            check("il server riavviato e' vivo",
                  pid_dopo > 0 and _pid_vivo(pid_dopo),
                  f"pid {pid_prima} -> {pid_dopo}")
            if os.name != "nt":
                check("su POSIX il riavvio tiene lo stesso pid",
                      pid_dopo == pid_prima,
                      f"pid {pid_prima} -> {pid_dopo}")

            stato, state_finale = _json_http(porta, "GET", "/api/state")
            check("il server risponde ancora dopo la ricarica",
                  stato == 200 and state_finale.get("version") == nuova,
                  f"{stato} {state_finale.get('version')}")
    finally:
        try:
            _ferma(processo)
        finally:
            try:
                download_server.shutdown()
                download_server.server_close()
            except OSError:
                pass
            try:
                gestore.close()
            except OSError:
                pass
        check("tutti i processi di prova sono fermi",
              not _pid_vivo(_pid_corrente()))
        check("la cartella temporanea e' stata rimossa", _rimuovi_base(), BASE)

    print("\n" + "=" * 60)
    print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
    if FAIL:
        print("FALLITI: " + ", ".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
