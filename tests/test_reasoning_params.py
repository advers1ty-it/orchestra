"""Il ragionamento si regola dove il modello lo accetta, e solo la'.

Due regole:

1. `preserve_thinking` e' un parametro Qwen-specifico. Va mandato solo
   ai modelli Qwen: un gateway che non lo conosce risponde 400, e lo
   manderebbe a Claude o a Beam per sbaglio.

2. Beam su Nous ragiona sempre, quindi ha i livelli di reasoning_effort:
   prima `nous` non era nella mappa e non si poteva regolarlo.
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["ORCHESTRA_ROOT"] = ROOT

from orchestra.agent import Agent, LoopConfig
from orchestra.providers import OpenAICompatAdapter
from orchestra.tools import default_registry
from orchestra.reasoning import (
    build_preserve_payload,
    build_reasoning_payload,
    get_model_levels,
    wants_preserve_thinking,
)


def test_preserve_thinking_solo_qwen():
    """Solo i modelli Qwen lo vogliono; gli altri non devono averlo."""
    for m in ("qwen/qwen3.8-27b:free", "qwen/qwen3-235b-a22b",
              "qwen/qwen3-coder"):
        assert wants_preserve_thinking(m), f"{m} deve averlo"
        assert build_preserve_payload(m) == {"preserve_thinking": True}

    for m in ("reflection/beam-1.0-501b-a23b", "Beam-1.0-501B-A23B",
              "anthropic/claude-sonnet-4", "gpt-4o-mini",
              "deepseek/deepseek-v4"):
        assert not wants_preserve_thinking(m), f"{m} non deve averlo"
        assert build_preserve_payload(m) == {}


def test_preserve_thinking_case_insensitive():
    """Il nome del modello arriva con prefissi e suffissi vari."""
    assert wants_preserve_thinking("Qwen/Qwen3-32B")
    assert wants_preserve_thinking("qwen3.8-27b")


def test_nous_ha_i_livelli_di_reasoning():
    """Beam su Nous: prima non c'era, quindi il livello non si poteva regolare."""
    livelli = get_model_levels("nous", "Beam-1.0-501B-A23B")
    assert livelli, "nous deve avere i livelli di reasoning"
    assert "medium" in livelli
    # Beam non ha un livello "none": ragiona sempre.
    assert "none" not in livelli, "Beam non puo' spegnere il ragionamento"


def test_nous_reasoning_payload():
    """Il payload di reasoning su nous e' quello che Beam aspetta."""
    assert build_reasoning_payload("nous", "Beam-1.0-501B-A23B", "medium") == {
        "reasoning_effort": "medium"
    }
    # "none" non esiste: non si manda nulla, invece di un parametro che
    # Beam rifiuterebbe con 400.
    assert build_reasoning_payload("nous", "Beam-1.0-501B-A23B", "none") == {}


def test_payload_qwen_non_rompe_gli_altri():
    """Un gateway severo che rifiuta parametri sconosciuti: solo Qwen li prende."""
    severi = {
        "reflection/beam-1.0-501b-a23b": {},
        "anthropic/claude-sonnet-4": {},
        "gpt-4o-mini": {},
    }
    for modello, atteso in severi.items():
        assert build_preserve_payload(modello) == atteso, modello


# --- End-to-end: il parametro arriva solo dove serve ---



def _gateway():
    """Un gateway che rifiuta `preserve_thinking` se il modello non e' Qwen.

    Risponde in SSE quando la richiesta chiede lo streaming: l'agente usa
    `chat_stream`, e un JSON intero al posto dei chunk viene letto come
    zero delta — la risposta risulta vuota e il turno si ferma su
    "risposta_vuota" senza che c'entri niente il parametro da provare.

    La porta la sceglie il sistema (0): due porte fisse potevano essere
    occupate da un'altra cosa sulla macchina, e il test avrebbe detto
    "connessione rifiutata" invece di quello che stava provando.
    """
    viste = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _invia(self, codice, tipo, corpo: bytes) -> None:
            self.send_response(codice)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def do_POST(self):
            corpo = json.loads(self.rfile.read(
                int(self.headers.get("Content-Length") or 0)))
            viste.append(corpo)
            if corpo.get("preserve_thinking") and "qwen" not in corpo.get("model", "").lower():
                out = json.dumps({"error": {"message":
                    "preserve_thinking not supported for this model"}}).encode()
                self._invia(400, "application/json", out)
                return
            if corpo.get("stream"):
                eventi = [
                    {"choices": [{"delta": {"role": "assistant",
                                             "content": "fatto"}}]},
                    {"choices": [{"delta": {"reasoning": "ok"}}]},
                    {"choices": [{"delta": {}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 10, "completion_tokens": 5}},
                ]
                sse = "".join(f"data: {json.dumps(e)}\n\n" for e in eventi)
                self._invia(200, "text/event-stream",
                            (sse + "data: [DONE]\n\n").encode())
                return
            msg = {"role": "assistant", "content": "fatto",
                   "reasoning_content": "ok"}
            out = json.dumps({"choices": [
                {"message": msg, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode()
            self._invia(200, "application/json", out)

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, viste


def _esegui(porta, modello):
    prov = OpenAICompatAdapter(base_url=f"http://127.0.0.1:{porta}",
                               api_key="x", model=modello, name="openrouter")
    ag = Agent(prov, default_registry(), "test", LoopConfig(max_iterations=3))
    return ag.run("ciao")


def test_beam_non_prende_preserve_thinking():
    """Beam su OpenRouter: niente `preserve_thinking`, altrimenti 400."""
    srv, viste = _gateway()
    try:
        st = _esegui(srv.server_address[1], "reflection/beam-1.0-501b-a23b")
    finally:
        srv.shutdown()
    assert st.stopped_because == "risposta_finale", (
        f"fermato: {st.stopped_because}"
    )
    assert viste, "nessuna richiesta"
    assert not any(v.get("preserve_thinking") for v in viste), (
        "Beam non deve ricevere preserve_thinking"
    )


def test_qwen_prende_preserve_thinking():
    """Qwen lo prende: senza, il ragionamento si perde tra i turni."""
    srv, viste = _gateway()
    try:
        st = _esegui(srv.server_address[1], "qwen/qwen3.8-27b:free")
    finally:
        srv.shutdown()
    assert st.stopped_because == "risposta_finale", (
        f"fermato: {st.stopped_because}"
    )
    assert viste, "nessuna richiesta"
    assert any(v.get("preserve_thinking") for v in viste), (
        "Qwen deve ricevere preserve_thinking"
    )


from _principale import principale  # noqa: E402


if __name__ == "__main__":
    sys.exit(principale(globals()))
