"""API esterne (messaggi e budget residuo), con il token di ogni istanza.

Le due rotte (`POST /api/messaggio` e `GET /api/budget/residuo`) devono
funzionare da sole per un programma esterno — uno script, un'automazione
o un altro programma — ma solo con il token dell'istanza giusta. Qui si
avviano server veri con due cartelle dati diverse: il token di A non apre
B, e il budget di A non e' quello di B.
"""

from __future__ import annotations

import datetime
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import time

BASE = tempfile.mkdtemp(prefix="orch-api-esterna-")
HOME_A = os.path.join(BASE, "cliente-a")
HOME_B = os.path.join(BASE, "cliente-b")
HOME_C = os.path.join(BASE, "cliente-c")
for _casa in (HOME_A, HOME_B, HOME_C):
    os.makedirs(_casa)
os.environ["ORCHESTRA_HOME"] = HOME_A
os.environ["ORCHESTRA_ROOT"] = os.path.join(BASE, "progetto")
os.makedirs(os.environ["ORCHESTRA_ROOT"], exist_ok=True)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra import LLMResponse, budget, domande, webapp  # noqa: E402
from orchestra.rotte_api import MAX_TENTATIVI_TOKEN  # noqa: E402
from orchestra.session import Session  # noqa: E402
from orchestra.tools import default_registry  # noqa: E402
from orchestra.types import ToolCall  # noqa: E402

PASS, FAIL = [], []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


def _prepara_casa(casa: str, *, token: str = "",
                  limiti: dict | None = None,
                  speso: tuple[float, float] = (0.0, 0.0)) -> None:
    righe = {"ORCHESTRA_PROVIDER": "finto", "ORCHESTRA_MODEL": "m"}
    if token:
        righe["ORCHESTRA_API_TOKEN"] = token
    if limiti is not None:
        righe["ORCHESTRA_BUDGET"] = json.dumps(limiti)
    with open(os.path.join(casa, ".env"), "w", encoding="utf-8") as f:
        for k, v in righe.items():
            f.write(f"{k}={v}\n")
    if speso != (0.0, 0.0):
        oggi = datetime.date.today()
        with open(os.path.join(casa, "budget_global.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"daily_cost": speso[0], "monthly_cost": speso[1],
                       "last_day": oggi.isoformat(),
                       "last_month": oggi.replace(day=1).isoformat()}, f)


class ProviderEco:
    name = "finto"
    model = "m"

    def __init__(self) -> None:
        self.delay = 0.0
        self.messaggi: list[str] = []

    def chat(self, messages, tools=None, **kw):
        ultimo = ""
        for m in reversed(messages):
            if getattr(m, "role", "") == "user":
                ultimo = getattr(m, "content", "")
                break
        self.messaggi.append(ultimo)
        if self.delay:
            time.sleep(self.delay)
        return LLMResponse(content=f"eco: {ultimo}", model=self.model,
                           prompt_tokens=10, completion_tokens=5)


class ProviderChiede(ProviderEco):
    """Al primo giro chiama `ask_user`, poi risponde col testo del tool."""

    def __init__(self) -> None:
        super().__init__()
        self.giri = 0

    def chat(self, messages, tools=None, **kw):
        self.giri += 1
        if self.giri == 1:
            return LLMResponse(
                content="",
                tool_calls=[ToolCall(
                    id="chiamata-1", name="ask_user",
                    arguments=json.dumps(
                        {"domanda": "Come si chiama il campo?",
                         "opzioni": ["nome", "name"]}))],
                model=self.model, prompt_tokens=10, completion_tokens=5)
        ultimo = ""
        for m in reversed(messages):
            if getattr(m, "role", "") == "tool":
                ultimo = getattr(m, "content", "")
                break
        return LLMResponse(content=f"fatto: {ultimo}", model=self.model,
                           prompt_tokens=10, completion_tokens=5)


def _avvia(casa: str, provider=None):
    os.environ["ORCHESTRA_HOME"] = casa
    budget.BudgetGuard._instance = None
    provider = provider or ProviderEco()
    sessione = Session(provider=provider, registry=default_registry(),
                       system_prompt="SYS",
                       config=webapp.LoopConfig(max_iterations=2))
    app = webapp.OrchestraApp({}, session=sessione)
    app.env = {"ORCHESTRA_PROVIDER": "finto", "ORCHESTRA_MODEL": "m"}
    app.ready = True
    app.error = ""
    webapp.Handler.app = app
    httpd = webapp.OrchestraServer(("127.0.0.1", 0), webapp.Handler)
    porta = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return app, provider, httpd, porta


def _ferma(httpd) -> None:
    httpd.shutdown()
    httpd.server_close()


def _azzera_tentativi() -> None:
    with webapp.Handler._RATE_LOCK:
        webapp.Handler._RATE.clear()


def _voci_tentativi() -> list[float]:
    with webapp.Handler._RATE_LOCK:
        return list(webapp.Handler._RATE.get("api_token:127.0.0.1", []))


def _chiama(porta: int, metodo: str, percorso: str, *,
            token: str = "", header: str = "bearer",
            body=None, host: str = ""):
    conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=20)
    conn.putrequest(metodo, percorso, skip_host=True, skip_accept_encoding=True)
    conn.putheader("Host", host or f"127.0.0.1:{porta}")
    conn.putheader("Connection", "close")
    if token:
        if header == "x-api-key":
            conn.putheader("X-API-Key", token)
        else:
            conn.putheader("Authorization", f"Bearer {token}")
    corpo = None
    if body is not None:
        corpo = json.dumps(body).encode("utf-8")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(len(corpo)))
    conn.endheaders(corpo)
    risposta = conn.getresponse()
    letto = risposta.read()
    conn.close()
    try:
        dati = json.loads(letto.decode("utf-8"))
    except Exception:  # noqa: BLE001  # risposta non JSON nel test
        dati = {}
    return risposta.status, dati


_prepara_casa(HOME_A, token="token-a",
              limiti={"day_cost": 5, "month_cost": 50},
              speso=(1.25, 20.0))
_prepara_casa(HOME_B, token="token-b",
              limiti={"day_cost": 0, "month_cost": 30},
              speso=(0.10, 40.0))
_prepara_casa(HOME_C)

app, prov, httpd, porta = _avvia(HOME_A)
try:
    print("\n[1] Il token dell'istanza protegge le rotte API")
    stato, d = _chiama(porta, "POST", "/api/messaggio",
                       body={"messaggio": "ciao"})
    check("POST /api/messaggio senza token: 401", stato == 401, f"{stato} {d}")
    stato, d = _chiama(porta, "POST", "/api/messaggio",
                       token="token-sbagliato", body={"messaggio": "ciao"})
    check("POST /api/messaggio con token errato: 401",
          stato == 401, f"{stato} {d}")
    stato, d = _chiama(porta, "GET", "/api/budget/residuo")
    check("GET /api/budget/residuo senza token: 401",
          stato == 401, f"{stato} {d}")
    check("senza token il provider non viene chiamato",
          prov.messaggi == [], str(prov.messaggi))

    print("\n[2] POST /api/messaggio manda il messaggio e torna la risposta")
    stato, d = _chiama(porta, "POST", "/api/messaggio",
                       token="token-a", body={"messaggio": "ciao"})
    check("Bearer: risposta dell'agente",
          stato == 200 and d.get("risposta") == "eco: ciao"
          and d.get("provider") == "finto" and d.get("modello") == "m",
          f"{stato} {d}")

    stato, d = _chiama(porta, "POST", "/api/messaggio",
                       token="token-a", header="x-api-key",
                       body={"testo": "secondo"})
    check("X-API-Key e campo testo: 200",
          stato == 200 and d.get("risposta") == "eco: secondo",
          f"{stato} {d}")
    check("i messaggi arrivano all'agente",
          "ciao" in prov.messaggi and "secondo" in prov.messaggi,
          str(prov.messaggi))

    for corpo, motivo in (
        ({"messaggio": "   "}, "vuoto"),
        ({"messaggio": 123}, "non stringa"),
        ([], "corpo non oggetto"),
        ({"messaggio": "ciao", "timeout_secondi": "x"}, "timeout non numero"),
        ({"messaggio": "ciao", "timeout_secondi": 0}, "timeout zero"),
    ):
        stato, d = _chiama(porta, "POST", "/api/messaggio",
                           token="token-a", body=corpo)
        check(f"messaggio rifiutato ({motivo}): 400", stato == 400,
              f"{stato} {d}")


    print("\n[3] GET /api/budget/residuo legge il budget dell'istanza")
    stato, d = _chiama(porta, "GET", "/api/budget/residuo", token="token-a")
    check("budget/residuo: 200", stato == 200, f"{stato} {d}")
    check("giorno: speso, limite, residuo, percentuale",
          d.get("giorno") == {"speso_usd": 1.25, "limite_usd": 5.0,
                              "residuo_usd": 3.75, "percentuale": 25.0,
                              "superato": False}, str(d.get("giorno")))
    check("mese: speso, limite, residuo, percentuale",
          d.get("mese") == {"speso_usd": 20.0, "limite_usd": 50.0,
                            "residuo_usd": 30.0, "percentuale": 40.0,
                            "superato": False}, str(d.get("mese")))

    stato, d = _chiama(porta, "GET", "/api/budget/residuo",
                       token="token-a", header="x-api-key")
    check("budget/residuo accetta X-API-Key", stato == 200, f"{stato} {d}")

    print("\n[3b] Allegati con il messaggio: percorso o data URL")
    import base64 as _b64
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    foto = os.path.join(BASE, "scontrino.png")
    with open(foto, "wb") as f:
        f.write(png)
    stato, d = _chiama(porta, "POST", "/api/messaggio", token="token-a",
                       body={"messaggio": "che vedi?",
                             "allegati": [foto]})
    check("allegato per percorso: 200 e l'immagine arriva",
          stato == 200 and d.get("ok") is True
          and d.get("risposta") == "eco: che vedi?"
          and d.get("allegati", [{}])[0].get("kind") == "image"
          and d.get("allegati", [{}])[0].get("immagini") == 1
          and d.get("token", 0) > 0,
          f"{stato} {d}")

    data_url = "data:image/png;base64," + _b64.b64encode(png).decode("ascii")
    stato, d = _chiama(porta, "POST", "/api/messaggio", token="token-a",
                       body={"messaggio": "e questa?",
                             "allegati": [{"nome": "foto.png",
                                           "data_url": data_url}]})
    check("allegato per data URL: 200",
          stato == 200 and d.get("allegati", [{}])[0].get("nome") == "foto.png",
          f"{stato} {d}")

    stato, d = _chiama(porta, "POST", "/api/messaggio", token="token-a",
                       body={"allegati": [foto]})
    check("solo allegato, senza testo: 200",
          stato == 200 and d.get("risposta") == "eco:", f"{stato} {d}")

    stato, d = _chiama(porta, "POST", "/api/messaggio", token="token-a",
                       body={"messaggio": "ciao",
                             "allegati": [os.path.join(BASE, "manca.png")]})
    check("percorso inesistente: 400 e 'file non trovato'",
          stato == 400 and "file non trovato" in d.get("error", ""),
          f"{stato} {d}")

    stato, d = _chiama(porta, "POST", "/api/messaggio", token="token-a",
                       body={"messaggio": "ciao",
                             "allegati": [{"nome": "x.png",
                                           "data_url": "data:image/png;base64,@@@"}]})
    check("base64 storto: 400", stato == 400 and "base64" in d.get("error", ""),
          f"{stato} {d}")

    stato, d = _chiama(porta, "POST", "/api/messaggio", token="token-a",
                       body={"messaggio": "ciao", "allegati": 42})
    check("allegati non lista: 400",
          stato == 400 and "lista" in d.get("error", ""), f"{stato} {d}")

    originale = app.modello_legge_immagini
    app.modello_legge_immagini = lambda sess=None: False  # noqa: ARG005  # firma della sessione
    try:
        stato, d = _chiama(porta, "POST", "/api/messaggio", token="token-a",
                           body={"messaggio": "guarda", "allegati": [foto]})
        check("modello senza visione: 400 serve_visione",
              stato == 400 and d.get("serve_visione") is True,
              f"{stato} {d}")
    finally:
        app.modello_legge_immagini = originale

    print("\n[4] Sessione occupata e tempo scaduto")
    prov.delay = 0.5
    check("turno di prova partito", app.session.send("occupa la sessione"))
    stato, d = _chiama(porta, "POST", "/api/messaggio",
                       token="token-a", body={"messaggio": "in coda"})
    check("messaggio con sessione occupata: 409", stato == 409, f"{stato} {d}")
    check("la sessione resta occupata", app.session.busy is True)
    app.session.cancel()
    app.session.wait(timeout=10)
    check("dopo l'annullamento la sessione torna libera",
          app.session.busy is False)

    prov.delay = 0.8
    stato, d = _chiama(porta, "POST", "/api/messaggio", token="token-a",
                       body={"messaggio": "lento", "timeout_secondi": 0.2})
    check("messaggio oltre il tempo massimo: 504",
          stato == 504 and "tempo scaduto" in d.get("error", ""),
          f"{stato} {d}")
    app.session.wait(timeout=10)
    check("dopo il timeout la sessione torna libera",
          app.session.busy is False)

    print("\n[5] Con il remoto attivo basta il token dell'istanza")
    prov.delay = 0.0
    app.remoto_attivo = True
    app.token_remoto = "token-remoto"
    stato, d = _chiama(porta, "GET", "/api/budget/residuo",
                       token="token-a", host="tunnel.example")
    check("da fuori con il token dell'istanza: 200", stato == 200,
          f"{stato} {d}")
    stato, d = _chiama(porta, "POST", "/api/messaggio",
                       host="tunnel.example", body={"messaggio": "fuori"})
    check("da fuori senza token dell'istanza: 401", stato == 401,
          f"{stato} {d}")

    print("\n[6] I tentativi falliti a raffica vengono fermati")
    _azzera_tentativi()
    stato, d = _chiama(porta, "GET", "/api/budget/residuo", token="token-a")
    check("token valido: 200 e nessuna voce nella tabella",
          stato == 200 and not _voci_tentativi(),
          f"{stato} {d} {_voci_tentativi()}")

    stati = []
    for _ in range(MAX_TENTATIVI_TOKEN):
        stato, _ = _chiama(porta, "GET", "/api/budget/residuo",
                           token="token-sbagliato")
        stati.append(stato)
    check(f"{MAX_TENTATIVI_TOKEN} falliti: 401 e registrati",
          set(stati) == {401}
          and len(_voci_tentativi()) == MAX_TENTATIVI_TOKEN,
          f"{stati} {len(_voci_tentativi())}")
    stato, d = _chiama(porta, "POST", "/api/messaggio", token="token-a",
                       body={"messaggio": "bloccato"})
    check("tentativi esauriti: 429 anche con POST e token giusto",
          stato == 429 and d.get("error") == "troppi tentativi falliti"
          and int(d.get("riprova") or 0) > 0
          and "bloccato" not in prov.messaggi
          and len(_voci_tentativi()) == MAX_TENTATIVI_TOKEN,
          f"{stato} {d} {prov.messaggi}")

    with webapp.Handler._RATE_LOCK:
        webapp.Handler._RATE["api_token:127.0.0.1"] = [time.monotonic() - 120.0]
    stato, d = _chiama(porta, "GET", "/api/budget/residuo", token="token-a")
    check("finestra scaduta: 200 e voce rimossa",
          stato == 200 and not _voci_tentativi(),
          f"{stato} {d} {_voci_tentativi()}")
finally:
    app.remoto_attivo = False
    _azzera_tentativi()
    _ferma(httpd)

app_b, prov_b, httpd_b, porta_b = _avvia(HOME_B)
try:
    print("\n[7] Il token e' per istanza: quello di A non apre B")
    stato, d = _chiama(porta_b, "POST", "/api/messaggio",
                       token="token-a", body={"messaggio": "ciao"})
    check("token di A su B: 401", stato == 401, f"{stato} {d}")
    check("B non ha chiamato il provider con il token di A",
          prov_b.messaggi == [], str(prov_b.messaggi))
    stato, d = _chiama(porta_b, "GET", "/api/budget/residuo",
                       token="token-a")
    check("token di A sul budget di B: 401", stato == 401, f"{stato} {d}")

    stato, d = _chiama(porta_b, "GET", "/api/budget/residuo",
                       token="token-b")
    check("token di B: 200", stato == 200, f"{stato} {d}")
    check("limite 0 = illimitato, residuo None",
          d.get("giorno") == {"speso_usd": 0.1, "limite_usd": 0.0,
                              "residuo_usd": None, "percentuale": 0.0,
                              "superato": False}, str(d.get("giorno")))
    check("speso oltre il tetto: residuo 0 e superato",
          d.get("mese") == {"speso_usd": 40.0, "limite_usd": 30.0,
                            "residuo_usd": 0.0, "percentuale": 133.3,
                            "superato": True}, str(d.get("mese")))
finally:
    _ferma(httpd_b)

app_c, prov_c, httpd_c, porta_c = _avvia(HOME_C)
try:
    print("\n[8] Senza token configurato le API rifiutano con 503")
    stato, d = _chiama(porta_c, "POST", "/api/messaggio",
                       token="qualsiasi", body={"messaggio": "ciao"})
    check("messaggio senza token configurato: 503", stato == 503,
          f"{stato} {d}")
    stato, d = _chiama(porta_c, "GET", "/api/budget/residuo",
                       token="qualsiasi")
    check("budget/residuo senza token configurato: 503",
          stato == 503 and "ORCHESTRA_API_TOKEN" in d.get("error", ""),
          f"{stato} {d}")
    check("il 503 dice dove generarlo (Opzioni / API)",
          "Opzioni" in d.get("error", "") and "API" in d.get("error", ""),
          str(d.get("error", "")).encode("ascii", "replace").decode("ascii"))
    check("nessun turno partito senza token",
          prov_c.messaggi == [], str(prov_c.messaggi))

    app_c.env["ORCHESTRA_API_TOKEN"] = "token-da-env"
    stato, d = _chiama(porta_c, "GET", "/api/budget/residuo",
                       token="token-da-env")
    check("token in app.env (senza .env): 200", stato == 200, f"{stato} {d}")
finally:
    _ferma(httpd_c)

print("\n[9] L'agente chiede (ask_user): l'API riceve la domanda, poi l'esito")
_azzera_tentativi()
app_ch, prov_ch, httpd_ch, porta_ch = _avvia(HOME_A, ProviderChiede())
try:
    stato, d = _chiama(porta_ch, "POST", "/api/messaggio", token="token-a",
                       body={"messaggio": "sistema il file",
                             "timeout_secondi": 20})
    dom = d.get("domanda") or {}
    check("domanda in sospeso: 202 con id, testo e opzioni",
          stato == 202 and d.get("in_attesa") is True
          and dom.get("id") and dom.get("testo") == "Come si chiama il campo?"
          and dom.get("opzioni") == ["nome", "name"],
          f"{stato} {d}")
    check("il turno resta vivo (non annullato)",
          app_ch.session.busy is True, str(app_ch.session.busy))
    stato, d2 = _chiama(porta_ch, "POST", "/api/risposta", token="token-a",
                        body={"id": dom.get("id"), "testo": "nome",
                              "timeout_secondi": 20})
    check("risposta via API: 200 con l'esito del turno",
          stato == 200 and d2.get("ok") is True
          and "nome" in str(d2.get("risposta")),
          f"{stato} {d2}")
    check("la domanda non resta in attesa", domande.in_attesa() == [],
          str(domande.in_attesa()))
    stato, d3 = _chiama(porta_ch, "POST", "/api/risposta", token="token-a",
                        body={"id": dom.get("id"), "testo": "nome"})
    check("rispondere due volte: 410 con l'esito, non un secondo turno",
          stato == 410 and d3.get("motivo") == "risposta"
          and d3.get("scaduta") is False
          and "nome" in str(d3.get("risposta")),
          f"{stato} {d3}")
    stato, d4 = _chiama(porta_ch, "POST", "/api/risposta",
                        token="token-sbagliato",
                        body={"id": "x", "testo": "nome"})
    check("risposta API con token sbagliato: 401", stato == 401,
          f"{stato} {d4}")
finally:
    _ferma(httpd_ch)

print("\n[10] Domanda scaduta: /api/risposta risponde 410 con l'esito")
_azzera_tentativi()
app_sc, prov_sc, httpd_sc, porta_sc = _avvia(HOME_A, ProviderChiede())
try:
    stato, d = _chiama(porta_sc, "POST", "/api/messaggio", token="token-a",
                       body={"messaggio": "altra richiesta",
                             "timeout_secondi": 20})
    dom = d.get("domanda") or {}
    check("domanda in sospeso: 202", stato == 202 and dom.get("id"),
          f"{stato} {d}")
    # Nessuno risponde: la domanda scade (qui 50 ms invece di 300 s).
    scaduta = domande.attendi(str(dom.get("id")), timeout=0.05)
    check("la domanda scade senza risposta", scaduta is None, str(scaduta))
    stato, d2 = _chiama(porta_sc, "POST", "/api/risposta", token="token-a",
                        body={"id": dom.get("id"), "testo": "nome",
                              "timeout_secondi": 20})
    check("domanda scaduta: 410 con l'esito del turno",
          stato == 410 and d2.get("motivo") == "scaduta"
          and d2.get("scaduta") is True
          and "fatto:" in str(d2.get("risposta")),
          f"{stato} {d2}")
    stato, d3 = _chiama(porta_sc, "POST", "/api/risposta", token="token-a",
                        body={"id": "id-che-non-esiste", "testo": "nome"})
    check("id sconosciuto: 404, non 410", stato == 404, f"{stato} {d3}")
finally:
    _ferma(httpd_sc)

print("\n[11] Il token si genera dal pannello, si vede una volta, si rigenera")
_azzera_tentativi()
app_g, prov_g, httpd_g, porta_g = _avvia(HOME_C)
try:
    stato, d = _chiama(porta_g, "GET", "/api/api-token")
    check("senza token: configurato false", stato == 200
          and d.get("configurato") is False, f"{stato} {d}")
    stato, d = _chiama(porta_g, "POST", "/api/api-token/genera", body={})
    tok1 = str(d.get("token") or "")
    check("genera: 200 con il token, una volta sola",
          stato == 200 and d.get("ok") is True and len(tok1) >= 32,
          f"{stato} {d}")
    stato, d = _chiama(porta_g, "GET", "/api/api-token")
    check("dopo: configurato true e indizio, mai il valore",
          stato == 200 and d.get("configurato") is True
          and d.get("indizio") == "..." + tok1[-4:]
          and tok1 not in json.dumps(d), f"{stato} {d}")
    stato, d = _chiama(porta_g, "GET", "/api/budget/residuo", token=tok1)
    check("il token generato apre le API: 200", stato == 200, f"{stato} {d}")
    with open(os.path.join(HOME_C, ".env"), encoding="utf-8") as f:
        scritto = f.read()
    check("il token e' nel .env dell'istanza",
          f"ORCHESTRA_API_TOKEN={tok1}" in scritto)
    stato, d = _chiama(porta_g, "POST", "/api/api-token/genera", body={})
    tok2 = str(d.get("token") or "")
    check("rigenera: token diverso", stato == 200 and tok2 and tok2 != tok1,
          f"{stato} {tok2[:6]}")
    stato, d = _chiama(porta_g, "GET", "/api/budget/residuo", token=tok1)
    check("il vecchio token non vale piu': 401", stato == 401, f"{stato} {d}")
    stato, d = _chiama(porta_g, "GET", "/api/budget/residuo", token=tok2)
    check("il nuovo token vale: 200", stato == 200, f"{stato} {d}")
    stato, d = _chiama(porta_g, "POST", "/api/api-token/elimina", body={})
    check("elimina: 200 e configurato false",
          stato == 200 and d.get("configurato") is False, f"{stato} {d}")
    stato, d = _chiama(porta_g, "GET", "/api/budget/residuo", token=tok2)
    check("senza token le API tornano 503", stato == 503, f"{stato} {d}")
    with open(os.path.join(HOME_C, ".env"), encoding="utf-8") as f:
        dopo = f.read()
    check("la riga del token e' sparita dal .env",
          "ORCHESTRA_API_TOKEN" not in dopo, dopo[-200:])
finally:
    _ferma(httpd_g)

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
