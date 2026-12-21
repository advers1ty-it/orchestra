"""Aggiornamenti dall'interfaccia: controllo, changelog e riavvio.

Il changelog non e' un file dell'app: sono le note delle release gia'
pubblicate su GitHub, lette con lo stesso modulo che usa `orchestra
update`. La risposta viene tenuta in cache per non chiedere GitHub a ogni
apertura della pagina.
"""

from __future__ import annotations

import threading
import time
import urllib.parse
from typing import Any

from . import update as upd
from .rotte import rotta

TTL_CACHE = 30 * 60
TTL_ERRORE = 60
MAX_RELEASE = 8

_CACHE_LOCK = threading.Lock()


def _voce_release(info: upd.InfoRelease, locale: str) -> dict[str, Any]:
    ver = str(info.versione or "")
    return {
        "tag": str(info.tag or ""),
        "versione": ver,
        "nome": str(info.nome or ""),
        "pubblicata": str(info.pubblicata or ""),
        "url": str(info.url or ""),
        "blocchi": upd.note_in_blocchi(info.note),
        "installata": bool(ver and ver == locale),
    }


def _scopri_aggiornamento() -> dict[str, Any]:
    from . import webapp as webapp_mod

    locale = upd.versione_locale()
    try:
        elenco = upd.elenco_release(webapp_mod.REPO_AGGIORNAMENTO,
                                    quante=MAX_RELEASE)
    except upd.UpdateError as e:
        return {"ok": False, "errore": str(e), "locale": locale,
                "release": []}
    if not elenco:
        return {"ok": False, "errore": "nessuna release pubblicata su GitHub",
                "locale": locale, "release": []}
    prima = elenco[0]
    controllo = upd.esito_release(prima, locale)
    return {
        "ok": True,
        "locale": locale,
        "remota": controllo["remota"],
        "tag": controllo["tag"],
        "aggiornamento": controllo["aggiornamento"],
        "release": [_voce_release(rel, locale) for rel in elenco],
    }


class RotteAggiornamento:
    def _info_aggiornamento(self, forza: bool = False) -> dict[str, Any]:
        app = self.app
        with _CACHE_LOCK:
            cache = getattr(app, "_aggiornamento_cache", None)
            if isinstance(cache, dict) and not forza:
                eta = time.monotonic() - float(cache.get("quando", 0.0) or 0.0)
                dati = cache.get("dati") or {}
                limite = TTL_CACHE if dati.get("ok") else TTL_ERRORE
                if eta < limite:
                    return dict(dati)
            dati = _scopri_aggiornamento()
            app._aggiornamento_cache = {"quando": time.monotonic(),
                                        "dati": dati}
            return dict(dati)

    @rotta("GET", "/api/aggiornamento")
    def _r_get_aggiornamento(self, path: str, body: dict[str, Any],
                             s: Any) -> None:
        q = urllib.parse.parse_qs(
            urllib.parse.urlparse(self.path).query)
        forza = (q.get("forza") or [""])[0] == "1"
        try:
            self._json(self._info_aggiornamento(forza=forza))
        except Exception as e:  # noqa: BLE001 - il pannello resta vivo
            self._json({
                "ok": False,
                "errore": f"{type(e).__name__}: {e}",
                "locale": "",
                "release": [],
            }, 500)

    @rotta("POST", "/api/aggiornamento/installa")
    def _r_post_aggiornamento_installa(self, path: str, body: dict[str, Any],
                                       s: Any) -> None:
        from . import webapp as webapp_mod

        app = self.app
        if getattr(app.session, "busy", False):
            self._json({
                "error": "c'e' un turno in corso: fermalo prima di aggiornare",
            }, 409)
            return
        if not app._prende_manutenzione():
            self._json({
                "error": "un aggiornamento o un riavvio e' gia' in corso: "
                         "riprova fra poco",
            }, 409)
            return

        try:
            esito = upd.aggiorna(webapp_mod.REPO_AGGIORNAMENTO)
        except upd.UpdateError as e:
            app._lascia_manutenzione()
            self._json({"error": f"Aggiornamento non riuscito: {e}"}, 502)
            return
        except Exception as e:  # noqa: BLE001 - errore imprevisto
            app._lascia_manutenzione()
            self._json({
                "error": f"Aggiornamento non riuscito: "
                         f"{type(e).__name__}: {e}",
            }, 500)
            return

        app._aggiornamento_cache = None
        if not esito.get("aggiornato"):
            app._lascia_manutenzione()
            self._json({
                "ok": True,
                "aggiornato": False,
                "locale": str(esito.get("locale") or ""),
                "remota": str(esito.get("remota") or ""),
                "riavvio": False,
            })
            return

        try:
            app._programma_riavvio()
        except Exception as e:  # noqa: BLE001 - il riavvio non e' partito
            app._lascia_manutenzione()
            self._json({
                "error": "aggiornamento applicato, ma riavvio non "
                         f"programmato: {e}",
                "aggiornato": True,
                "remota": str(esito.get("remota") or ""),
            }, 500)
            return
        self._json({
            "ok": True,
            "aggiornato": True,
            "locale": str(esito.get("locale") or ""),
            "remota": str(esito.get("remota") or ""),
            "riavvio": True,
        })
