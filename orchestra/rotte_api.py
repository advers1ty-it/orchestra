"""API esterne dell'istanza: messaggi sincroni e budget residuo.

Sono rotte per programmi esterni: uno script, un'altra automazione
o un altro programma.

`POST /api/messaggio` manda un messaggio all'agente e aspetta la
risposta, invece di aprire lo stream come `/api/send`.
`GET /api/budget/residuo` dice quanto si e' speso e quanto resta oggi e
questo mese.

Tutte e due richiedono il token dell'istanza (`ORCHESTRA_API_TOKEN`) e
valgono solo per l'istanza che lo contiene: due clienti sullo stesso
codice hanno token e budget diversi.
"""

from __future__ import annotations

import math
from typing import Any

from . import api_token
from .percorsi import percorso_env
from .rotte import rotta

# Override del percorso .env per i test; vuoto = .env dell'istanza.
ENV_PATH = ""

# Rotte protette dal token dell'istanza; webapp le riconosce per lasciarle
# passare al gestore anche quando l'accesso remoto e' attivo.
PERCORSI_API = ("/api/messaggio", "/api/budget/residuo")

TIMEOUT_MESSAGGIO = 120.0
MIN_TIMEOUT_MESSAGGIO = 0.1
MAX_TIMEOUT_MESSAGGIO = 300.0
ERRORE_OCCUPATO = "occupato: attendi la fine del turno o annulla"
# Tentativi falliti di ORCHESTRA_API_TOKEN per IP: oltre questo tetto si
# risponde 429 senza controllare altri token.
MAX_TENTATIVI_TOKEN = 10
FINESTRA_TENTATIVI_TOKEN = 60.0


def _env_path() -> str:
    return ENV_PATH or percorso_env()


def _testo_messaggio(body: dict[str, Any]) -> str:
    for chiave in ("messaggio", "testo", "text"):
        valore = body.get(chiave)
        if isinstance(valore, str) and valore.strip():
            return valore.strip()
    return ""


def _timeout_messaggio(body: dict[str, Any]) -> float:
    valore = body.get("timeout_secondi")
    if valore is None:
        return TIMEOUT_MESSAGGIO
    if isinstance(valore, bool):
        raise ValueError("timeout_secondi non valido")
    try:
        secondi = float(valore)
    except (TypeError, ValueError):
        raise ValueError("timeout_secondi non valido") from None
    if not math.isfinite(secondi) or secondi <= 0:
        raise ValueError("timeout_secondi deve essere maggiore di zero")
    return max(MIN_TIMEOUT_MESSAGGIO,
               min(secondi, MAX_TIMEOUT_MESSAGGIO))


class RotteApi:
    def _autorizza_api(self) -> bool:
        ip = (self.client_address[0] or "") if self.client_address else ""
        chiave = f"api_token:{ip}"
        attesa = self._limite(chiave, MAX_TENTATIVI_TOKEN,
                              FINESTRA_TENTATIVI_TOKEN, registra=False)
        if attesa:
            self._json({"error": "troppi tentativi falliti",
                        "riprova": int(attesa) + 1}, 429)
            return False
        codice, errore = api_token.verifica_token(
            self.app, self.headers, _env_path())
        if codice == 401:
            self._limite(chiave, MAX_TENTATIVI_TOKEN,
                         FINESTRA_TENTATIVI_TOKEN)
        if codice:
            self._json({"error": errore}, codice)
            return False
        return True

    @rotta("POST", "/api/messaggio")
    def _r_post_messaggio(self, path: str, body: dict[str, Any],
                          s: Any) -> None:
        # Il token si controlla prima della sessione: una richiesta senza
        # credenziali non deve nemmeno sapere se il server e' pronto.
        if not self._autorizza_api():
            return
        s = self._need_session()
        if s is None:
            return
        body = body if isinstance(body, dict) else {}
        testo = _testo_messaggio(body)
        if not testo:
            self._json({"error": "messaggio vuoto"}, 400)
            return
        try:
            timeout = _timeout_messaggio(body)
        except ValueError as e:
            self._json({"error": str(e)}, 400)
            return
        prima = len((s.snapshot() or {}).get("messages") or [])
        if not s.send(testo):
            self._json({"error": ERRORE_OCCUPATO, "busy": True}, 409)
            return
        if not s.wait(timeout=timeout):
            s.cancel()
            self._json({"error": f"tempo scaduto ({timeout:g}s): "
                                 "l'agente non ha finito il turno"}, 504)
            return
        snap = s.snapshot() or {}
        messaggi = snap.get("messages") or []
        risposta = ""
        for m in messaggi[prima:]:
            if not isinstance(m, dict) or m.get("role") != "assistant":
                continue
            contenuto = str(m.get("content") or "").strip()
            if contenuto:
                risposta = contenuto
        if not risposta:
            self._json({
                "error": "l'agente non ha prodotto una risposta",
                "motivo": str(snap.get("stopped_because") or ""),
            }, 502)
            return
        provider = getattr(getattr(s, "agent", None), "provider", None)
        self._json({
            "ok": True,
            "risposta": risposta,
            "modello": s.modello_in_uso(),
            "provider": str(getattr(provider, "name", "") or ""),
            "sessione_id": snap.get("sessione_id"),
        })

    @rotta("GET", "/api/budget/residuo")
    def _r_get_budget_residuo(self, path: str, body: dict[str, Any],
                              s: Any) -> None:
        if not self._autorizza_api():
            return
        from .budget import budget_guard

        self._json({"ok": True, **budget_guard().residuo()})
