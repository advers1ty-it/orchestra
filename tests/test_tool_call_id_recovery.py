"""400 tool_call_id: deve riprovare, non saltare al fallback.

Il difetto: un 400 con "Missing required parameter: tool_call_id" non è in
RETRYABLE_STATUS e non fa scattare should_fallback. Quindi il turno si
interrompe e non si riprende finché non si riavvia il server.

Questo test fallisce col codice attuale (bug) e passa dopo il fix.
"""
import os
import sys
import tempfile

# La radice del repository, come fanno le altre suite: eseguita dal runner
# (`python tests/test_x.py`) la suite ha in sys.path la propria cartella,
# non la radice, e `import orchestra` non risolve.
RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RADICE)

# Il caso end-to-end costruisce un agente vero, che ricalcola il prompt
# leggendo le skill: una cartella temporanea, cosi' la suite non tocca
# l'installazione dell'utente.
os.environ.setdefault("ORCHESTRA_HOME",
                      tempfile.mkdtemp(prefix="orchestra_tcid_"))

from orchestra.providers import ProviderError, RETRYABLE_STATUS  # noqa: E402
from orchestra.fallback import should_fallback, FallbackReason  # noqa: E402
from orchestra.agent import Agent, LoopConfig  # noqa: E402


def test_400_tool_call_id_non_e_un_fallback():
    """Un 400 su tool_call_id NON deve far saltare al prossimo provider.

    Dopo il fix, should_fallback deve ritornare un FallbackReason diverso
    da UNAVAILABLE (es. TRANSIENT) così il codice sa di poter riprovare
    la stessa conversazione invece di abbandonarla.
    """
    e = ProviderError(
        "nous: HTTP 400 — Missing required parameter: 'messages[968].tool_call_id'",
        status=400,
    )
    fb = should_fallback(e)
    assert fb is not None, (
        f"atteso un fallback (perche' il codice puo' riprovare), trovato None"
    )
    assert fb != FallbackReason.UNAVAILABLE, (
        f"non deve saltare al prossimo provider, ma ritentare: trovato {fb}"
    )


def test_400_tool_call_id_e_riproducibile():
    """Lo stesso errore su un altro messaggio è riconosciuto."""
    e = ProviderError(
        "nous: HTTP 400 — Missing required parameter: 'messages[12].tool_call_id'",
        status=400,
    )
    fb = should_fallback(e)
    assert fb is not None
    assert fb != FallbackReason.UNAVAILABLE


def test_400_altro_e_fallback():
    """Un 400 su modello non trovato fa scattare il fallback (comportamento esistente)."""
    e = ProviderError(
        "nous: HTTP 400 — model not found",
        status=400,
    )
    assert should_fallback(e) == FallbackReason.UNAVAILABLE


def test_il_loop_ripara_e_riprova_lo_stesso_provider():
    """Il 400 col tool_call_id non cambia modello: toglie l'orfano e riprova.

    Il segnale da solo non basta: se il loop ritentasse la stessa
    richiesta identica, il provider risponderebbe con lo stesso 400 fino
    a esaurire i tentativi. La prova e' che al secondo tentativo l'orfano
    non c'e' piu', e che il provider chiamato e' lo stesso.
    """
    from orchestra.agent import Agent
    from orchestra.types import LLMResponse, Message, ToolRegistry

    class ProviderFinto:
        name = "finto"
        model = "finto-1"

        def __init__(self):
            self.chiamate = 0
            self.orfano_alla_prima = False

        def chat(self, messages, tools=None, **kw):
            self.chiamate += 1
            if self.chiamate == 1:
                self.orfano_alla_prima = any(
                    m.role == "tool" and not m.tool_call_id for m in messages)
                raise ProviderError(
                    "finto: HTTP 400 — Missing required parameter: "
                    "'messages[3].tool_call_id'", status=400)
            return LLMResponse(content="riparato", model="finto-1")

    prov = ProviderFinto()
    ag = Agent(prov, ToolRegistry(), "SYS", LoopConfig(max_iterations=3))
    # L'orfano c'e' prima della richiesta: e' esattamente il messaggio
    # che il provider stretto rifiuta.
    ag.state.messages.append(
        Message(role="tool", content="orfano", tool_call_id=""))
    ag.run("prova")

    assert prov.orfano_alla_prima, (
        "il primo tentativo doveva portare l'orfano al provider")
    assert prov.chiamate == 2, f"tentativi: {prov.chiamate}"
    assert not any(m.role == "tool" and not m.tool_call_id
                   for m in ag.state.messages), "l'orfano e' rimasto"
    assert ag.final_text() == "riparato", ag.final_text()


from _principale import principale


if __name__ == "__main__":
    sys.exit(principale(globals()))