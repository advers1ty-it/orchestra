"""Token delle API esterne dell'istanza.

Le rotte per le integrazioni (messaggi, budget residuo) non usano il token
del remoto: quello apre l'interfaccia completa. Qui c'e' un token a
parte, `ORCHESTRA_API_TOKEN`, che sta nel `.env` della singola istanza e
vale solo per lei.

Il token si presenta come `Authorization: Bearer <token>` oppure con
l'header `X-API-Key: <token>`.
"""

from __future__ import annotations

import hmac
from typing import Any

from .percorsi import percorso_env
from .providers import load_env

VARIABILE = "ORCHESTRA_API_TOKEN"


def token_istanza(app: Any, env_path: str = "") -> str:
    """Il token configurato per questa istanza, o "" se manca."""
    env = getattr(app, "env", None) or {}
    tok = str(env.get(VARIABILE) or "").strip()
    if tok:
        return tok
    try:
        letto = load_env(env_path or percorso_env())
    except Exception:  # noqa: BLE001  # un .env illeggibile non autentica
        return ""
    return str(letto.get(VARIABILE) or "").strip()


def token_richiesta(headers: Any) -> str:
    """Il token arrivato dalla richiesta: Bearer oppure X-API-Key."""
    auth = str(headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return str(headers.get("X-API-Key") or "").strip()


def verifica_token(app: Any, headers: Any,
                   env_path: str = "") -> tuple[int, str]:
    """Controlla il token per l'istanza.

    Restituisce `(0, "")` se va bene, altrimenti il codice HTTP e il
    messaggio da dare al chiamante. Senza token configurato si risponde
    503, non 401: non e' il client che ha sbagliato, manca la chiave.
    """
    atteso = token_istanza(app, env_path)
    if not atteso:
        return 503, ("token API non configurato: generalo da "
                     "Opzioni → API → Genera token (oppure imposta "
                     f"{VARIABILE} nel .env dell'istanza)")
    ricevuto = token_richiesta(headers)
    if not ricevuto or not hmac.compare_digest(
            ricevuto.encode("utf-8"), atteso.encode("utf-8")):
        return 401, "token non valido"
    return 0, ""
