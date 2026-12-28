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
import time
from typing import Any

from . import api_token
from .percorsi import percorso_env
from .rotte import rotta

# Override del percorso .env per i test; vuoto = .env dell'istanza.
ENV_PATH = ""

# Rotte protette dal token dell'istanza; webapp le riconosce per lasciarle
# passare al gestore anche quando l'accesso remoto e' attivo.
PERCORSI_API = ("/api/messaggio", "/api/budget/residuo", "/api/risposta")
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


def _allegati_messaggio(body: dict[str, Any]) -> tuple[list, str]:
    """Gli allegati di /api/messaggio: percorsi di file o data URL.

    Un programma esterno non ha il registro degli allegati del browser:
    manda il file per nome (percorso sul disco) oppure in base64. Il
    percorso si legge qui, il data URL si decodifica qui; poi la stessa
    validazione della chat (`allega`): firma del file, PDF con testo
    letto come testo, tetto di 12 MB.
    """
    import base64
    import os

    from .attachments import LIMITE_MB, allega

    voci = body.get("allegati")
    if voci is None:
        return [], ""
    if isinstance(voci, str):
        voci = [voci]
    if not isinstance(voci, list):
        return [], "'allegati' deve essere una lista"
    fuori: list = []
    for voce in voci:
        if isinstance(voce, str):
            voce = ({"nome": "allegato", "data_url": voce}
                    if voce.startswith("data:") else {"percorso": voce})
        if not isinstance(voce, dict):
            return [], "allegato non valido"
        nome = str(voce.get("nome") or "").strip()
        percorso = str(voce.get("percorso") or voce.get("path") or "")
        url = str(voce.get("data_url") or "")
        grezzo = b""
        if percorso:
            nome = nome or os.path.basename(percorso) or "allegato"
            if not os.path.isfile(percorso):
                return [], f"{nome}: file non trovato"
            try:
                with open(percorso, "rb") as f:
                    grezzo = f.read(LIMITE_MB * 1024 * 1024 + 1)
            except OSError as e:
                return [], f"{nome}: non riesco a leggerlo ({e})"
        elif url:
            nome = nome or "allegato"
            if "," not in url or not url.startswith("data:"):
                return [], f"{nome}: allegato malformato"
            try:
                grezzo = base64.b64decode(url.split(",", 1)[1],
                                          validate=True)
            except Exception:  # noqa: BLE001  # base64 non decodificabile
                return [], f"{nome}: base64 non valido"
        else:
            return [], f"{nome or 'allegato'}: serve 'percorso' o 'data_url'"
        if len(grezzo) > LIMITE_MB * 1024 * 1024:
            return [], (f"{nome}: troppo grande, il limite e' "
                        f"{LIMITE_MB} MB")
        try:
            fuori.append(allega(nome, grezzo))
        except ValueError as e:   # AttachmentError
            return [], str(e)
    return fuori, ""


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


def _domanda_di(s: Any) -> dict[str, Any] | None:
    """La domanda che il turno di questa sessione sta aspettando, se c'e'."""
    from . import domande

    return domande.in_attesa_di(s)


def _attendi_turno(s: Any, timeout: float, *,
                   domanda_id: str = "") -> tuple[str, Any]:
    """Aspetta la fine del turno, una domanda dell'agente, o il tempo.

    Torna `("domanda", d)` se l'agente sta chiedendo qualcosa a chi ha
    chiamato l'API (una domanda diversa da `domanda_id`, quando e' dato),
    `("chiusa", voce)` se la domanda `domanda_id` non e' piu' aperta
    (scaduta, gia' risposta o annullata), `("fine", None)` se il turno e'
    finito, `("tempo", None)` se il tempo e' scaduto. Il giro e' corto
    (200 ms) perche' una domanda non deve restare invisibile per tutto il
    timeout: chi chiama la vede quasi subito e puo' rispondere.
    """
    from . import domande

    scadenza = time.monotonic() + timeout
    while True:
        d = _domanda_di(s)
        if d is not None and (not domanda_id or d.get("id") != domanda_id):
            return "domanda", d
        resto = scadenza - time.monotonic()
        if resto <= 0:
            return "tempo", None
        if s.wait(timeout=min(0.2, resto)):
            # Il turno e' finito: un'ultima occhiata alla domanda, che
            # potrebbe essere nata nell'ultimo giro.
            d = _domanda_di(s)
            if d is not None and (not domanda_id or d.get("id") != domanda_id):
                return "domanda", d
            if domanda_id:
                voce = domande.chiusa(domanda_id)
                if voce is not None:
                    return "chiusa", voce
            return "fine", None


def _risposta_dal_snapshot(snap: dict[str, Any], prima: int = -1) -> str:
    """L'ultima risposta dell'agente nel turno.

    `prima` e' l'indice del primo messaggio del turno (lo sa chi ha
    chiamato `send`); senza, si parte dall'ultimo messaggio utente: e' il
    caso di chi risponde a una domanda, dove il turno e' gia' in corso.
    """
    messaggi = snap.get("messages") or []
    if prima < 0:
        prima = 0
        for i in range(len(messaggi) - 1, -1, -1):
            m = messaggi[i]
            if isinstance(m, dict) and m.get("role") == "user":
                prima = i
                break
    risposta = ""
    for m in messaggi[prima:]:
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        contenuto = str(m.get("content") or "").strip()
        if contenuto:
            risposta = contenuto
    return risposta


def _esito_domanda(s: Any, d: dict[str, Any], *, stato: str = "aperta",
                   motivo: str = "", risposta: str = "") -> dict[str, Any]:
    """Il corpo della risposta su una domanda dell'agente.

    `stato="aperta"` e' il 202: la domanda da mostrare a chi ha chiamato
    l'API. `stato="chiusa"` e' il 410: la domanda non e' piu' aperta
    (scaduta, gia' risposta o annullata) e il turno e' finito — il corpo
    porta l'esito, con la stessa forma di /api/messaggio, cosi' chi
    arriva tardi non perde il lavoro gia' fatto.
    """
    sessione_id = (s.snapshot() or {}).get("sessione_id")
    if stato == "chiusa":
        provider = getattr(getattr(s, "agent", None), "provider", None)
        return {
            "ok": False,
            "scaduta": motivo == "scaduta",
            "motivo": motivo or "chiusa",
            "domanda": {"id": d.get("id") or "",
                        "testo": d.get("testo") or ""},
            "risposta": risposta,
            "modello": s.modello_in_uso(),
            "provider": str(getattr(provider, "name", "") or ""),
            "sessione_id": sessione_id,
        }
    return {
        "ok": False,
        "in_attesa": True,
        "domanda": {
            "id": d.get("id") or "",
            "testo": d.get("testo") or "",
            "opzioni": list(d.get("opzioni") or []),
            "tipo": d.get("tipo") or "domanda",
        },
        "sessione_id": sessione_id,
        "rispondi": "/api/risposta",
    }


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
        allegati, problema = _allegati_messaggio(body)
        if problema:
            self._json({"error": problema}, 400)
            return
        if not testo and not allegati:
            self._json({"error": "messaggio vuoto"}, 400)
            return
        if any(a.immagini for a in allegati) \
                and self.app.modello_legge_immagini(s) is False:
            modello = s.modello_in_uso()
            servizio = self.app.provider_in_uso(s)
            smentita = self.app.vista_smentita(s)
            if smentita:
                difetto = (f"{modello}: la scheda dice che legge le "
                           f"immagini, ma {smentita}.")
            else:
                difetto = f"{modello} non legge le immagini."
            self._json({
                "error": f"{difetto} "
                         f"{self.app.consiglio_visione(servizio)} "
                         "Se non ti serve guardarla, allega un file "
                         "di testo.",
                "serve_visione": True,
            }, 400)
            return
        try:
            timeout = _timeout_messaggio(body)
        except ValueError as e:
            self._json({"error": str(e)}, 400)
            return
        prima = len((s.snapshot() or {}).get("messages") or [])
        if not s.send(testo, allegati or None):
            self._json({"error": ERRORE_OCCUPATO, "busy": True}, 409)
            return
        attesa, domanda = _attendi_turno(s, timeout)
        if attesa == "domanda":
            # Il turno resta vivo: l'agente sta chiedendo qualcosa a chi
            # ha chiamato l'API. Si risponde 202 con la domanda; chi la
            # riceve risponde su /api/risposta e riceve li' l'esito.
            self._json(_esito_domanda(s, domanda), 202)
            return
        if attesa == "tempo":
            s.cancel()
            self._json({"error": f"tempo scaduto ({timeout:g}s): "
                                 "l'agente non ha finito il turno"}, 504)
            return
        snap = s.snapshot() or {}
        risposta = _risposta_dal_snapshot(snap, prima)
        if not risposta:
            self._json({
                "error": "l'agente non ha prodotto una risposta",
                "motivo": str(snap.get("stopped_because") or ""),
            }, 502)
            return
        provider = getattr(getattr(s, "agent", None), "provider", None)
        esito = {
            "ok": True,
            "risposta": risposta,
            "modello": s.modello_in_uso(),
            "provider": str(getattr(provider, "name", "") or ""),
            "sessione_id": snap.get("sessione_id"),
        }
        if allegati:
            esito["allegati"] = [{"nome": a.nome, "kind": a.kind,
                                  "immagini": len(a.immagini),
                                  "token": a.token_stimati}
                                 for a in allegati]
            esito["token"] = sum(a.token_stimati for a in allegati)
        self._json(esito)

    @rotta("GET", "/api/budget/residuo")
    def _r_get_budget_residuo(self, path: str, body: dict[str, Any],
                              s: Any) -> None:
        if not self._autorizza_api():
            return
        from .budget import budget_guard

        self._json({"ok": True, **budget_guard().residuo()})
