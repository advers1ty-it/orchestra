"""Il remoto diretto non parte in HTTP chiaro.

Tre strade legittime: tunnel (TLS lo fa cloudflared), certificato
(`--tls-cert` + `--tls-key`), oppure reverse proxy dichiarato
(`--proxy`). Senza una delle tre, `serve` e l'API della UI devono
rifiutare, non avvisare e proseguire.
"""

from __future__ import annotations

import http.client
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra import webapp  # noqa: E402

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


print("\n[1] La policy sceglie schema e rifiuto")
schema, errore = webapp._policy_remoto("127.0.0.1", False, False)
check("locale senza TLS resta HTTP", schema == "http" and not errore,
      f"{schema} {errore}")
schema, errore = webapp._policy_remoto("0.0.0.0", True, False)
check("remoto diretto senza TLS viene rifiutato", bool(errore), schema)
check("il rifiuto dice come risolvere",
      "tunnel" in errore and "tls-cert" in errore and "proxy" in errore,
      errore)
schema, errore = webapp._policy_remoto("0.0.0.0", False, False)
check("anche il bind manuale fuori localhost viene rifiutato",
      bool(errore), schema)
schema, errore = webapp._policy_remoto(
    "0.0.0.0", True, False, tls_cert="cert.pem", tls_key="key.pem")
check("certificato e chiave danno HTTPS",
      schema == "https" and not errore, f"{schema} {errore}")
schema, errore = webapp._policy_remoto("0.0.0.0", True, False,
                                       tls_cert="cert.pem")
check("un certificato senza chiave non basta", bool(errore), schema)
schema, errore = webapp._policy_remoto("0.0.0.0", True, False, proxy=True)
check("un reverse proxy dichiarato permette HTTP locale",
      schema == "http" and not errore, f"{schema} {errore}")
schema, errore = webapp._policy_remoto("0.0.0.0", False, True)
check("il tunnel non richiede un certificato locale",
      schema == "http" and not errore, f"{schema} {errore}")

print("\n[2] serve si ferma prima di aprire la porta")
for etichetta, kwargs in (
    ("remoto senza TLS", {"remoto": True}),
    ("certificato senza chiave", {"remoto": True,
                                  "tls_cert": "cert.pem"}),
    ("file TLS inesistenti", {"remoto": True,
                              "tls_cert": "cert-manca.pem",
                              "tls_key": "key-manca.pem"}),
    ("bind manuale senza TLS", {"host": "0.0.0.0"}),
):
    try:
        webapp.serve(open_browser=False, **kwargs)
        check(f"serve rifiuta: {etichetta}", False, "non ha rifiutato")
    except SystemExit as e:
        check(f"serve rifiuta: {etichetta}", bool(str(e)), str(e))

print("\n[3] L'API della UI rifiuta il LAN in chiaro")
# Il .env dell'utente non deve decidere l'esito di questo test: si
# sostituisce il lettore e si usa una cartella temporanea.
vecchio_load = webapp.load_env
vecchio_env = webapp.ENV_PATH
webapp.ENV_PATH = os.path.join(tempfile.mkdtemp(prefix="remoto-tls-"),
                              ".env")
webapp.load_env = lambda *a, **k: {}
try:
    app = SimpleNamespace(token_remoto="token-di-prova", env={})
    finto = SimpleNamespace(
        app=app,
        _leggi_stato_remoto=lambda: {},
        _pid_vivo=lambda pid: False,
        _porta_libera=lambda: 9999,
    )
    esito = webapp.Handler._api_remote_start(finto, {"mode": "remote"})
    check("l'API rifiuta il LAN senza TLS",
          esito.get("ok") is False and "tunnel" in str(esito.get("errore")),
          str(esito))
    esito = webapp.Handler._api_remote_start(
        finto, {"mode": "remote",
                "tls_cert": "cert-manca.pem", "tls_key": "key-manca.pem"})
    check("l'API rifiuta un certificato che non esiste",
          esito.get("ok") is False
          and "non trovato" in str(esito.get("errore")), str(esito))
finally:
    webapp.load_env = vecchio_load
    webapp.ENV_PATH = vecchio_env

print("\n[4] Il cookie e' Secure anche con TLS diretto")
class FintoHeader(dict):
    pass


class FintoHandler:
    def __init__(self, headers, connection):
        self.headers = FintoHeader(headers)
        self.connection = connection


check("il proxy HTTPS basta per il cookie Secure",
      webapp._https_effettivo(FintoHandler({"X-Forwarded-Proto": "https"},
                                           object())) is True)
check("senza TLS e senza proxy non e' Secure",
      webapp._https_effettivo(FintoHandler({}, object())) is False)

print("\n[5] Il contesto TLS serve davvero una richiesta HTTPS")
if not shutil.which("openssl"):
    print("  SKIP openssl non disponibile: handshake non provato")
else:
    tmp_tls = tempfile.mkdtemp(prefix="remoto-cert-")
    cert = os.path.join(tmp_tls, "cert.pem")
    key = os.path.join(tmp_tls, "key.pem")
    try:
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
             "-keyout", key, "-out", cert, "-days", "1",
             "-subj", "/CN=localhost"],
            check=True, capture_output=True, timeout=60)
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = b"https-ok"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.socket = webapp._contesto_tls(cert, key).wrap_socket(
            srv.socket, server_side=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            porta = srv.server_address[1]
            conn = http.client.HTTPSConnection(
                "127.0.0.1", porta, timeout=5,
                context=ssl._create_unverified_context())
            conn.request("GET", "/")
            risposta = conn.getresponse()
            corpo = risposta.read()
            conn.close()
            check("il certificato si carica e il client parla TLS",
                  risposta.status == 200 and corpo == b"https-ok",
                  f"{risposta.status} {corpo!r}")
        finally:
            srv.shutdown()
            srv.server_close()
    except Exception as e:  # noqa: BLE001
        check("il certificato si carica e il client parla TLS", False,
              f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(tmp_tls, ignore_errors=True)

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
