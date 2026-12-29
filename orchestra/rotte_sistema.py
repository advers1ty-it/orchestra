"""La salute dell'installazione: chiavi, autenticazione Nous, dipendenze,
diagnostica, profili dei tool.

I gestori sono metodi della classe `RotteSistema`, che `Rotte` compone
insieme alle altre. Le rotte si dichiarano con `@rotta` accanto al codice
che le serve; la tabella e il dispatch stanno in `rotte.py` e in
`webapp.Handler._instrada`.
"""

from __future__ import annotations

# `importlib`, `os` e `shutil` stavano qui per la lista delle dipendenze
# scritta a mano in questo file. Ora quella lista sta in `dipendenze.py`
# (che li usa per davvero) e qui non servono piu'.

import re
import secrets
import subprocess
import sys
import threading
from typing import Any

from .percorsi import percorso_env
from .providers import load_env
from .rotte import rotta
# /api/chiavi mostra anche il budget configurato, perche' e' la pagina in
# cui si decide quanto spendere: l'helper sta con la rotta del budget.
from .rotte_chat import _budget_per_pannello

# Override del percorso .env per i test; vuoto = .env dell'istanza.
ENV_PATH = ""


def _env_path() -> str:
    return ENV_PATH or percorso_env()


_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _senza_ansi(testo: str) -> str:
    """Toglie i codici colore prima di mandare l'output al pannello.

    La CLI li emette solo su un terminale vero (cli._colori_attivi), ma
    qui il testo finisce in una textarea: una rete di sicurezza per
    qualunque comando che li stampi lo stesso.
    """
    return _ANSI.sub("", testo)


# Le rotte: percorso e metodo nel decoratore, il corpo
# sotto. Il commento sopra ogni gestore dice perche' esiste.
class RotteSistema:
    @rotta("GET", "/api/dipendenze/stato")
    def _r_get_dipendenze_stato(self, path: str, body: dict[str, Any],
                                s: Any) -> None:
        # E' QUESTA la rotta che chiama il pannello (`fetch(".../stato")`
        # senza corpo e' una GET). La POST qui sotto fa la stessa cosa per
        # compatibilita': due copie della stessa risposta sono il modo in
        # cui sono nate due liste diverse, quindi entrambe delegano allo
        # stesso modulo.
        from . import dipendenze as _dep

        self._json({"python": sys.version.split()[0], "deps": _dep.stato()})
        return

    @rotta("GET", "/api/tools/profile")
    def _r_get_tools_profile(self, path: str, body: dict[str, Any],
                             s: Any) -> None:
        from .tools import _PROFILI
        prof = getattr(self.app.session.agent.config, "tool_profile", None)
        reg = self.app.session.agent.registry
        self._json({
            "profile": (prof or "none"),
            "valid": sorted(_PROFILI.keys()) + ["auto", "none"],
            "active": [t.name for t in reg.active],
            "total": len(reg.all_names()),
        })

    @rotta("GET", "/api/nous/auth/disconnect")
    def _r_get_nous_auth_disconnect(self, path: str, body: dict[str, Any],
                                    s: Any) -> None:
        # Scollega: dimentica il token device-flow. La chiave manuale
        # in .env non si tocca (e' configurazione, non collegamento).
        from . import nous_auth
        try:
            tolto = nous_auth.rimuovi_auth(self.app.env)
        except Exception:
            tolto = False
        self.app._nous_flow = None
        self._json({"ok": True, "disconnected": bool(tolto)})
        return

    @rotta("GET", "/api/nous/auth/status")
    def _r_get_nous_auth_status(self, path: str, body: dict[str, Any],
                                s: Any) -> None:
        from . import nous_auth
        token, base = nous_auth.get_nous_credentials(self.app.env)
        if token:
            self.app._nous_flow = None
            # se l'app era ferma per mancanza chiave, la connessione
            # a Nous la sblocca: si passa al provider nous e si crea
            # la sessione qui (stesso percorso di create() in caso ok).
            if not (self.app.ready and self.app.session is not None):
                self.app.env["ORCHESTRA_PROVIDER"] = "nous"
                try:
                    from . import keys as keys_mod
                    keys_mod.scrivi(_env_path(), "ORCHESTRA_PROVIDER", "nous")
                except Exception:
                    pass
                try:
                    self.app.session = self.app._make_session(
                        "nous", self.app.env.get("ORCHESTRA_MODEL", ""))
                    self.app.ready = self.app.session is not None
                    if self.app.ready:
                        self.app._collega_recupero_tool()
                        self.app._collega_delega()
                        self.app._ripara_modello_iniziale()
                        try:
                            self.app.allinea_finestra()
                        except Exception:
                            pass
                        self.app.error = ""
                except Exception as e:
                    self.app.ready = False
                    self.app.error = str(e)
            self._json({"connected": True, "base": base})
            return
        flow = getattr(self.app, "_nous_flow", None)
        if not flow:
            self._json({"connected": False, "flow": None})
            return
        dev = flow.get("device") or {}
        self._json({
            "connected": False,
            "verification_url": dev.get("verification_uri_complete"),
            "user_code": dev.get("user_code"),
            "error": flow.get("error"),
            "done": bool(flow.get("done", False)),
        })
        return

    @rotta("GET", "/api/chiavi")
    def _r_get_chiavi(self, path: str, body: dict[str, Any],
                      s: Any) -> None:
        # Solo stato, mai valori. La chiave non esce mai da qui:
        # questa risposta finisce nella cronologia del browser e
        # in qualunque log in mezzo.
        from . import keys as keys_mod
        from . import residenza
        from .providers import NO_KEY_PROVIDERS
        cat_ = self.app.catalog
        # Nous non ha una chiave da scrivere: si collega via Orchestra.
        # Senza questa riga il badge dice "nessuna chiave" anche quando
        # si e' collegati — e chi legge cerca una chiave che non esiste.
        servizi_gratis = []
        for _sg in keys_mod.FREE_SERVICES:
            if _sg.get("id") == "nous":
                try:
                    from . import nous_auth as _na
                    _tok, _base = _na.get_nous_credentials(self.app.env)
                except Exception:
                    _tok = None
                _sg = dict(_sg)
                _sg["connesso"] = bool(_tok)
            servizi_gratis.append(_sg)
        # Niente motori locali qui: sono una richiesta di rete a
        # localhost che puo' costare un timeout, e le chiavi non
        # devono aspettarle. Vengono in /api/locali, che il browser
        # chiede per conto suo.
        self._json({
            "chiavi": keys_mod.stato(_env_path(), self.app.env),
            "servizi_gratis": servizi_gratis,
            "nota_gratis": keys_mod.NOTA_FREE,
            "catalogo": {
                "modelli": len(cat_.models) if cat_ is not None else 0,
                "gratuiti": len(cat_.free()) if cat_ is not None else 0,
            },
            "motori": sorted(NO_KEY_PROVIDERS),
            "provider": self.app.env.get("ORCHESTRA_PROVIDER", ""),
            "model": self.app.env.get("ORCHESTRA_MODEL", ""),
            # Modalita' endpoint UE: valore salvato e provider che restano
            # utilizzabili. La UI filtra i menu con questa lista.
            "residenza": residenza.valore(self.app.env),
            "provider_ue": list(residenza.PROVIDER_AMMESSI),
            # Vuoto = i figli della delega usano il modello del padre.
            "model_figlio": self.app.env.get("ORCHESTRA_MODEL_FIGLIO", ""),
            "reasoning": self.app.env.get("ORCHESTRA_REASONING", ""),
            "tool_profile": (getattr(self.app.session.agent.config,
                                "tool_profile", None)
                       if self.app.session is not None else None),
            "budget": _budget_per_pannello(self.app.env),
            # Il progetto attivo. Va nello stato e non solo in un
            # endpoint dedicato: la UI deve poterlo mostrare senza
            # fare una richiesta in piu' a ogni aggiornamento, e il
            # modello deve sapere in che progetto e'.
            "progetto": (getattr(self.app.session, "progetto", "")
                         if self.app.session is not None else ""),
            "max_iterations": (self.app.session.agent.config.max_iterations
                               if self.app.session is not None else 12),
            # Tetto di orologio del turno, in secondi: e' lo stesso numero
            # che ferma il loop. Il pannello lo mostra in minuti, perche'
            # "15" si legge e "900" si calcola. Zero = nessun limite.
            "max_secondi_turno": (float(getattr(
                self.app.session.agent.config, "max_secondi_turno", 0) or 0)
                if self.app.session is not None else 0.0),
            "context_limit": (self.app.session.agent.config.context_limit
                              if self.app.session is not None else 120000),
            })

    @rotta("POST", "/api/dipendenze/stato")
    def _r_post_dipendenze_stato(self, path: str, body: dict[str, Any],
                                 s: Any) -> None:
        # La lista NON sta piu' qui: sta in `dipendenze.py`, che legge
        # `requirements.txt`. Prima era scritta a mano in questo metodo —
        # ddgs, faster-whisper, cloudflared — e una dipendenza aggiunta al
        # requirements (Pillow, pypdf) non compariva nel pannello e non si
        # poteva installare da li'. La cura non e' aggiungere due righe a
        # mano (la prossima si dimentica allo stesso modo): e' leggere il
        # file che il progetto gia' dichiara come la sua lista.
        from . import dipendenze as _dep

        self._json({"python": sys.version.split()[0], "deps": _dep.stato()})
        return

    @rotta("POST", "/api/dipendenze/installa")
    def _r_post_dipendenze_installa(self, path: str, body: dict[str, Any],
                                    s: Any) -> None:
        from . import dipendenze as _dep

        nome = (body.get("nome") if isinstance(body, dict) else None) or ""
        nome = str(nome).strip()
        comando = _dep.comando_installazione(nome)
        if comando is None:
            self._json({"error": "dipendenza sconosciuta: " + nome}, 400)
            return
        # winget scarica un installer, pkexec aspetta la finestra di
        # autorizzazione e i gestori di pacchetti possono essere lenti:
        # il timeout deve dire la stessa cosa del comando che lancia.
        timeout = (600 if comando[0] in (
            "winget", "pkexec", "sudo", "apt-get", "dnf", "yum",
            "pacman", "zypper", "apk") else 300)
        try:
            r = subprocess.run(comando, text=True, capture_output=True,
                               timeout=timeout)
            self._json({
                "ok": r.returncode == 0,
                "returncode": r.returncode,
                "comando": " ".join(comando),
                "output": ((r.stdout or "") + (r.stderr or ""))[-1800:],
            })
        except subprocess.TimeoutExpired:
            self._json({"error": f"timeout {timeout}s: " + " ".join(comando)},
                       504)
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        return

    @rotta("POST", "/api/diagnosi/stato")
    def _r_post_diagnosi_stato(self, path: str, body: dict[str, Any],
                               s: Any) -> None:
        self._json({
            "comandi": [
                {"id": "doctor", "desc": "Verifica config e connessione"},
                {"id": "model-list", "desc": "Lista modelli supportati"},
                {"id": "bench-show", "desc": "Mostra task del benchmark"},
                {"id": "dipendenze", "desc": "Stato dipendenze opzionali"},
            ]
        })
        return

    @rotta("POST", "/api/diagnosi/run")
    def _r_post_diagnosi_run(self, path: str, body: dict[str, Any],
                             s: Any) -> None:
        cmd_id = (body.get("comando") if isinstance(body, dict) else None) or ""
        import sys as _sys, subprocess
        from pathlib import Path as _P
        root = _P(__file__).resolve().parents[1]
        if cmd_id == "doctor":
            args = [_sys.executable, "-m", "orchestra.cli", "doctor"]
        elif cmd_id == "model-list":
            args = [_sys.executable, "-m", "orchestra.cli", "model", "--list"]
        elif cmd_id == "bench-show":
            args = [_sys.executable, "-m", "orchestra.cli", "bench", "--show"]
        elif cmd_id == "dipendenze":
            # Prima stampava il PERCORSO di requirements.txt come se fosse
            # un referto: un comando che promette "stato dipendenze" e
            # risponde con un nome di file non dice niente. Ora è la
            # tabella, la stessa che mostra il pannello.
            from . import dipendenze as _dep

            righe = []
            for d in _dep.stato():
                segno = "ok  " if d["stato"] == "ok" else "--  "
                ver = f" {d['versione']}" if d.get("versione") else ""
                cosa = f", {d['perche']}" if d.get("perche") else ""
                righe.append(f"{segno}{d['nome']}{ver} [{d['via']}]{cosa}")
            self._json({"comando": cmd_id, "ok": True,
                        "output": "\n".join(righe)})
            return
        else:
            self._json({"error": "comando non consentito"}, 400)
            return
        try:
            r = subprocess.run(args, cwd=str(root), text=True,
                              capture_output=True, timeout=150)
            out = _senza_ansi(str(r.stdout or "") + chr(10) + str(r.stderr or "")).strip()[-4000:]
            self._json({"ok": r.returncode == 0,
                        "returncode": r.returncode, "output": out})
            return
        except subprocess.TimeoutExpired:
            self._json({"error": "timeout 150s"}, 504)
            return
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)
            return

    @rotta("POST", "/api/tools/profile")
    def _r_post_tools_profile(self, path: str, body: dict[str, Any],
                              s: Any) -> None:
        from .tools import applica_profilo, profilo_per_testo, _PROFILI
        cfg = self.app.session.agent.config
        val = (body.get("profile") if isinstance(body, dict) else None)
        val = (val or "").strip() if isinstance(val, str) else ""
        if val in ("", "none"):
            # "nessun profilo" NON vuol dire "tutti i tool": vuol dire
            # che il registro resta com'e'. Il profilo e' lo stato di
            # un insieme di tool, e "nessuno" non e' un insieme.
            cfg.tool_profile = None
        elif val == "auto":
            cfg.tool_profile = "auto"
            # L'auto si specializza al primo turno con il testo
            # dell'utente: `profilo_per_testo` sceglie in base a
            # quello che sta per succedere.
        else:
            if val not in _PROFILI:
                self._json({"error": f"profilo sconosciuto: {val}. " +
                                     f"Validi: {', '.join(sorted(_PROFILI))}"}, 400)
                return
            cfg.tool_profile = val
            applica_profilo(self.app.session.agent.registry, val)
        self._json({
            "ok": True,
            "profile": cfg.tool_profile or "none",
            "active": [t.name for t in
                       self.app.session.agent.registry.active],
        })
        return

    @rotta("POST", "/api/nous/auth/start")
    def _r_post_nous_auth_start(self, path: str, body: dict[str, Any],
                                s: Any) -> None:
        from . import nous_auth
        # force=True richiede una riconnessione voluta: senza, chi e'
        # gia' collegato non puo' piu' rifare il flusso, perche' il primo
        # controllo del token risponde "connected" e il bottone
        # "Ricollega" non farebbe mai nulla. Scaduto o revocato il token,
        # force e' l'unico modo per ripartire senza toccare i file.
        forza = str(body.get("force") or "").lower() in ("1", "true", "yes", "si")
        token, base = nous_auth.get_nous_credentials(self.app.env)
        if token and not forza:
            self._json({"ok": True, "connected": True, "base": base})
            return
        if forza and token:
            try:
                nous_auth.rimuovi_auth(self.app.env)
            except Exception:
                pass
        flow = getattr(self.app, "_nous_flow", None)
        if flow and not flow.get("done") and not flow.get("error"):
            dev = flow["device"]
            self._json({"ok": True, "connected": False,
                       "verification_url": dev["verification_uri_complete"],
                       "user_code": dev["user_code"]})
            return
        try:
            dev = nous_auth.request_device_code(env=self.app.env)
        except Exception as ex:
            self._json({"error": str(ex)}, 502)
            return
        flow = {"device": dev, "done": False, "error": None, "auth": None}
        self.app._nous_flow = flow
        def _run():
            try:
                flow["auth"] = nous_auth.complete_device_flow(dev)
                flow["done"] = True
            except Exception as ex:
                flow["error"] = str(ex)
                flow["done"] = True
        threading.Thread(target=_run, daemon=True).start()
        self._json({"ok": True, "connected": False,
                   "verification_url": dev["verification_uri_complete"],
                   "user_code": dev["user_code"]})
        return

    @rotta("POST", "/api/chiavi")
    def _r_post_chiavi(self, path: str, body: dict[str, Any],
                       s: Any) -> None:
        # Scrive una chiave. Whitelist obbligatoria: senza, un POST
        # scriverebbe qualsiasi riga nel .env e avremmo dato una
        # scrittura arbitraria su disco a chiunque raggiunga la porta.
        from . import keys as keys_mod
        k = (body.get("chiave") or "").strip()
        v = body.get("valore")
        v = "" if v is None else str(v)
        if not k:
            self._json({"error": "indica quale chiave"}, 400)
            return
        ok, msg = keys_mod.scrivi(_env_path(), k, v)
        if not ok:
            self._json({"error": msg}, 400)
            return
        # ricarichiamo l'ambiente: senza, la chiave appena salvata
        # non verrebbe usata fino al prossimo avvio, e l'utente
        # proverebbe a chiamare e riceverebbe 401
        self.app.env.clear()
        self.app.env.update(load_env(_env_path()))
        self.app.env.setdefault("ORCHESTRA_PROVIDER", "openrouter")
        # la risposta porta solo lo stato, mai il valore
        # se la sessione mancava e abbiamo ora la chiave per il
        # provider attivo, si riprova ad avviarla: niente riavvio
        # server necessario, e l'utente vede la chat diventare viva.
        if not self.app.ready:
            prov = self.app.env.get("ORCHESTRA_PROVIDER", "openrouter")
            from .providers import KNOWN_PROVIDERS
            _, kenv, _ = KNOWN_PROVIDERS.get(prov, ("", "", ""))
            if not kenv or (kenv == k and v) or self.app.env.get(kenv):
                try:
                    self.app.session = self.app._make_session(
                        prov, self.app.env.get("ORCHESTRA_MODEL", ""))
                    self.app.ready = self.app.session is not None
                    if self.app.ready:
                        self.app._collega_recupero_tool()
                        self.app._collega_delega()
                        self.app._ripara_modello_iniziale()
                        try:
                            self.app.allinea_finestra()
                        except Exception:
                            pass
                        self.app.error = ""
                except Exception as e:
                    self.app.ready = False
                    self.app.error = str(e)
        self._json({"ok": True, "messaggio": msg,
                                "chiavi": keys_mod.stato(_env_path(), self.app.env),
                                "ready": self.app.ready})

    # ---- Token delle API esterne: si genera, si vede una volta, si rigenera.
    # Non e' una chiave di un provider: non si scrive a mano dal pannello.
    # Il valore esce dal server solo nella risposta di `genera`; dopo, come
    # per le altre chiavi, si dice solo "configurato" e gli ultimi 4
    # caratteri. Sta qui e non in rotte_api.py perche' sono rotte della UI
    # (gate remoto compreso), non dell'API esterna.

    @rotta("GET", "/api/api-token")
    def _r_get_api_token(self, path: str, body: dict[str, Any],
                         s: Any) -> None:
        from . import api_token
        tok = api_token.token_istanza(self.app, _env_path())
        self._json({
            "configurato": bool(tok),
            "indizio": ("..." + tok[-4:]) if len(tok) > 8 else "",
        })

    @rotta("POST", "/api/api-token/genera")
    def _r_post_api_token_genera(self, path: str, body: dict[str, Any],
                                 s: Any) -> None:
        from . import api_token
        from . import keys as keys_mod
        tok = secrets.token_urlsafe(32)
        ok, msg = keys_mod.scrivi(_env_path(), api_token.VARIABILE, tok)
        if not ok:
            self._json({"error": msg}, 400)
            return
        # a caldo: la richiesta dopo vale gia' con il token nuovo, senza
        # riavviare il server. E il vecchio smette subito di funzionare.
        self.app.env[api_token.VARIABILE] = tok
        self._json({"ok": True, "token": tok,
                    "indizio": "..." + tok[-4:]})

    @rotta("POST", "/api/api-token/elimina")
    def _r_post_api_token_elimina(self, path: str, body: dict[str, Any],
                                  s: Any) -> None:
        from . import api_token
        from . import keys as keys_mod
        ok, msg = keys_mod.scrivi(_env_path(), api_token.VARIABILE, "")
        if not ok:
            self._json({"error": msg}, 400)
            return
        self.app.env.pop(api_token.VARIABILE, None)
        self._json({"ok": True, "configurato": False})
