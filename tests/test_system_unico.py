"""Un solo messaggio di sistema, in testa: il 400 di Colibri con Qwen3.

Il difetto che questo test difende: Orchestra manda DUE messaggi system
(il prompt stabile e il blocco volatile `__contesto__`) per non invalidare
la cache del prefisso. Colibri con qwen3-8b-abliterated risponde 400:

    {"error": {"message": "System message must be at the beginning.",
               "param": "messages.1.role"}}

e il turno si ferma li'. Qui un motore finto fa la stessa cosa: rifiuta
il secondo system, accetta la richiesta riparata (i system fusi in uno)
e il test controlla che l'adapter si riprenda da solo, in streaming e
non, e che ricordi la riparazione per il turno dopo.
"""

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault(
    "ORCHESTRA_ROOT", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra.providers import (  # noqa: E402
    OpenAICompatAdapter, _unisci_system,
)
from orchestra.types import Message  # noqa: E402

RICHIESTE = []


class Finto(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        RICHIESTE.append(body)
        msgs = body.get("messages") or []
        if any(m.get("role") == "system" for m in msgs[1:]):
            corpo = json.dumps({"error": {
                "message": "System message must be at the beginning.",
                "type": "invalid_request_error",
                "param": "messages.1.role", "code": None}}).encode()
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)
            return
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.close_connection = True
            self.end_headers()
            pezzo = {"id": "x", "model": "qwen3-8b-abliterated",
                     "choices": [{"index": 0, "delta": {"content": "ok"},
                                  "finish_reason": None}]}
            fine = {"id": "x", "model": "qwen3-8b-abliterated",
                    "choices": [{"index": 0, "delta": {},
                                 "finish_reason": "stop"}]}
            self.wfile.write(b"data: " + json.dumps(pezzo).encode() + b"\n\n")
            self.wfile.write(b"data: " + json.dumps(fine).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        risposta = {"id": "x", "model": "qwen3-8b-abliterated",
                    "choices": [{"index": 0, "finish_reason": "stop",
                                 "message": {"role": "assistant", "content": "ok"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 1,
                              "total_tokens": 11}}
        corpo = json.dumps(risposta).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)


PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


srv = ThreadingHTTPServer(("127.0.0.1", 0), Finto)
porta = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

print("\n[1] _unisci_system: due system diventano uno")
msgs = [Message(role="system", content="stabile"),
        Message(role="system", content="volatile"),
        Message(role="user", content="ciao")]
uniti = _unisci_system(msgs)
check("resta un solo system", sum(1 for m in uniti if m.role == "system") == 1,
      str([m.role for m in uniti]))
check("il system e' in testa", uniti[0].role == "system", uniti[0].role)
check("i contenuti si fondono, nell'ordine",
      "stabile" in uniti[0].content and "volatile" in uniti[0].content
      and uniti[0].content.index("stabile") < uniti[0].content.index("volatile"),
      uniti[0].content)
check("il messaggio utente resta dopo", uniti[1].role == "user"
      and uniti[1].content == "ciao", str(uniti[1]))
check("senza system non cambia niente",
      [m.role for m in _unisci_system([Message(role="user", content="x")])]
      == ["user"])

print("\n[2] chat(): il 400 si ripara e la risposta arriva")
prov = OpenAICompatAdapter(base_url=f"http://127.0.0.1:{porta}/v1",
                           api_key="local", model="qwen3-8b-abliterated",
                           name="colibri")
RICHIESTE.clear()
r = prov.chat(msgs)
check("la risposta arriva dopo la riparazione", r.content == "ok", str(r)[:120])
check("il primo tentativo aveva due system",
      sum(1 for m in RICHIESTE[0]["messages"] if m["role"] == "system") == 2,
      str([m["role"] for m in RICHIESTE[0]["messages"]]))
check("il secondo ne ha uno solo, in testa",
      [m["role"] for m in RICHIESTE[1]["messages"]][:2] == ["system", "user"],
      str([m["role"] for m in RICHIESTE[1]["messages"]]))
check("l'adapter ricorda la riparazione", prov.system_unico is True)

print("\n[3] Il turno dopo non sbatte piu' sul 400")
RICHIESTE.clear()
r2 = prov.chat(msgs)
check("risponde al primo colpo", r2.content == "ok" and len(RICHIESTE) == 1,
      f"richieste: {len(RICHIESTE)}")

print("\n[4] chat_stream(): stesso recupero, in streaming")
prov2 = OpenAICompatAdapter(base_url=f"http://127.0.0.1:{porta}/v1",
                            api_key="local", model="qwen3-8b-abliterated",
                            name="colibri")
RICHIESTE.clear()
eventi = []
r3 = prov2.chat_stream(msgs, None, max_tokens=20,
                       on_event=lambda k, d: eventi.append((k, d)))
check("lo stream riparte dopo il 400 e arriva la risposta",
      r3.content == "ok", str(r3)[:120])
check("il primo tentativo dello stream aveva due system",
      sum(1 for m in RICHIESTE[0]["messages"] if m["role"] == "system") == 2)
check("il secondo ne ha uno solo",
      sum(1 for m in RICHIESTE[1]["messages"] if m["role"] == "system") == 1)
check("gli eventi arrivano", any(k == "contenuto" for k, _ in eventi), str(eventi)[:120])

srv.shutdown()
print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
