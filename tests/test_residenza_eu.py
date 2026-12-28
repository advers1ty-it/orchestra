"""Test della modalita' endpoint UE diretto (criterio stretto).

Nessuna rete esterna: un server OpenRouter finto su 127.0.0.1 espone
`/providers`, `/models`, `/models/{id}/endpoints` e `/chat/completions`.
Nessun file reale dell'utente: `.env` e catalogo stanno in una cartella
temporanea, e la cronologia non viene toccata.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_HOME = tempfile.mkdtemp(prefix="orchestra_residenza_")
os.environ["ORCHESTRA_HOME"] = _HOME

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}" +
          (f" — {dettaglio}" if dettaglio and not cond else ""))


# ------------------------------------------------------------------ server
PROVIDER = [
    {"slug": "inceptron", "name": "Inceptron", "headquarters": "SE",
     "datacenters": ["FI"]},
    {"slug": "eu-multi", "name": "Eu Multi", "headquarters": "DE",
     "datacenters": ["DE", "NO", "IS"]},
    {"slug": "nextbit", "name": "Nextbit", "headquarters": "ES",
     "datacenters": ["ES"]},
    {"slug": "us-only", "name": "US Only", "headquarters": "US",
     "datacenters": ["US"]},
    {"slug": "mixed", "name": "Mixed", "headquarters": "DE",
     "datacenters": ["DE", "US"]},
    {"slug": "uk-only", "name": "UK Only", "headquarters": "GB",
     "datacenters": ["GB"]},
    {"slug": "no-dc", "name": "No DC", "headquarters": "FR",
     "datacenters": None},
    {"slug": "empty-dc", "name": "Empty DC", "headquarters": "FR",
     "datacenters": []},
    {"slug": "nonzdr", "name": "No ZDR", "headquarters": "DE",
     "datacenters": ["DE"]},
    {"slug": "safe-ret", "name": "Safe Ret", "headquarters": "FR",
     "datacenters": ["FR"]},
]
MODELLI = [
    {"id": "vendor/ue-model", "context_length": 128000,
     "pricing": {"prompt": "0", "completion": "0"},
     "supported_parameters": ["tools"]},
    {"id": "vendor/ue-free:free", "context_length": 64000,
     "pricing": {"prompt": "0", "completion": "0"},
     "supported_parameters": ["tools"]},
    {"id": "vendor/us-model", "context_length": 128000,
     "pricing": {"prompt": "0", "completion": "0"},
     "supported_parameters": ["tools"]},
    {"id": "vendor/mixed-model", "context_length": 128000,
     "pricing": {"prompt": "0", "completion": "0"},
     "supported_parameters": ["tools"]},
    {"id": "vendor/nodc-model", "context_length": 128000,
     "pricing": {"prompt": "0", "completion": "0"},
     "supported_parameters": ["tools"]},
    {"id": "vendor/uk-model", "context_length": 128000,
     "pricing": {"prompt": "0", "completion": "0"},
     "supported_parameters": ["tools"]},
    {"id": "vendor/no-endpoints", "context_length": 128000,
     "pricing": {"prompt": "0", "completion": "0"},
     "supported_parameters": ["tools"]},
    {"id": "vendor/errore", "context_length": 128000,
     "pricing": {"prompt": "0", "completion": "0"},
     "supported_parameters": ["tools"]},
    {"id": "vendor/empty-endpoints", "context_length": 128000,
     "pricing": {"prompt": "0", "completion": "0"},
     "supported_parameters": ["tools"]},
]
ENDPOINT = {
    "vendor/ue-model": [
        {"tag": "inceptron/fp8", "provider_name": "Inceptron"},
        {"tag": "eu-multi/bf16", "provider_name": "Eu Multi"},
        {"tag": "us-only/fp8", "provider_name": "US Only"},
        {"tag": "mixed/fp8", "provider_name": "Mixed"},
        {"tag": "uk-only/fp8", "provider_name": "UK Only"},
        {"tag": "no-dc/fp8", "provider_name": "No DC"},
        {"tag": "empty-dc/fp8", "provider_name": "Empty DC"},
        {"tag": "nonzdr/fp8", "provider_name": "No ZDR"},
        {"tag": "safe-ret/fp8", "provider_name": "Safe Ret"},
        {"tag": "sconosciuto/fp8", "provider_name": "Sconosciuto"},
    ],
    "vendor/ue-free": [
        {"tag": "nextbit/fp8", "provider_name": "Nextbit"},
    ],
    "vendor/us-model": [
        {"tag": "us-only/fp8", "provider_name": "US Only"},
    ],
    "vendor/mixed-model": [
        {"tag": "mixed/fp8", "provider_name": "Mixed"},
    ],
    "vendor/nodc-model": [
        {"tag": "no-dc/fp8", "provider_name": "No DC"},
    ],
    "vendor/uk-model": [
        {"tag": "uk-only/fp8", "provider_name": "UK Only"},
    ],
    "vendor/empty-endpoints": [],
}
ZDR_ENDPOINTS = [
    {"model_id": "vendor/ue-model", "tag": "inceptron/fp8",
     "safety_retention": False},
    {"model_id": "vendor/ue-model", "tag": "eu-multi/bf16",
     "safety_retention": False},
    # Safety Retention: conserva i prompt per il controllo abusi, va escluso.
    {"model_id": "vendor/ue-model", "tag": "safe-ret/fp8",
     "safety_retention": True},
    {"model_id": "vendor/ue-free", "tag": "nextbit/fp8",
     "safety_retention": False},
]
RICHESTE = []
STATO = {"errore_provider": False, "errore_modelli": False,
         "errore_zdr": False}


class FintoOpenRouter(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, code, dati):
        corpo = json.dumps(dati).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        RICHESTE.append({"metodo": "GET", "path": self.path,
                         "query": parsed.query, "body": None})
        if path.endswith("/providers"):
            if STATO["errore_provider"]:
                self._json(500, {"error": "provider giu"})
            else:
                self._json(200, {"data": PROVIDER})
            return
        if path.endswith("/models"):
            if STATO["errore_modelli"]:
                self._json(500, {"error": "modelli giu"})
            else:
                self._json(200, {"data": MODELLI})
            return
        if path.endswith("/endpoints/zdr"):
            if STATO["errore_zdr"]:
                self._json(500, {"error": "zdr giu"})
            else:
                self._json(200, {"data": ZDR_ENDPOINTS})
            return
        if "/models/" in path and path.endswith("/endpoints"):
            mid = urllib.parse.unquote(
                path.split("/models/", 1)[1][:-len("/endpoints")])
            if mid == "vendor/errore":
                self._json(500, {"error": "endpoint giu"})
                return
            if mid.endswith(":free"):
                self._json(404, {"error": "non trovato"})
                return
            if mid in ENDPOINT:
                self._json(200, {"data": {"endpoints": ENDPOINT[mid]}})
            else:
                self._json(404, {"error": "non trovato"})
            return
        self._json(404, {"error": "non trovato"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        body = json.loads(raw.decode("utf-8")) if raw else {}
        RICHESTE.append({"metodo": "POST", "path": self.path,
                         "query": "", "body": body})
        if not self.path.endswith("/chat/completions"):
            self._json(404, {"error": "non trovato"})
            return
        if body.get("stream"):
            eventi = (
                'data: {"choices":[{"delta":{"content":"ok"},'
                '"finish_reason":"stop"}]}\n\n'
                'data: {"usage":{"prompt_tokens":3,"completion_tokens":1}}\n\n'
                'data: [DONE]\n\n'
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(eventi)))
            self.end_headers()
            self.wfile.write(eventi)
            return
        self._json(200, {
            "id": "x", "model": body.get("model", ""),
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": "ok"}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 1},
        })


def libera_porta():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    porta = s.getsockname()[1]
    s.close()
    return porta


PORTA = libera_porta()
BASE = f"http://127.0.0.1:{PORTA}/api/v1"
# Base separata per il livello 2: i test verificano che ogni chiamata passi da qui.
BASE_EU = f"http://127.0.0.1:{PORTA}/api/v1-eu"
ENV_UE = {
    "ORCHESTRA_RESIDENZA": "eu",
    "OPENROUTER_API_KEY": "sk-test",
    "MISTRAL_API_KEY": "mk-test",
    "OPENAI_API_KEY": "ok-test",
    "ORCHESTRA_OPENROUTER_URL": BASE,
}
ENV_NO_UE = dict(ENV_UE, ORCHESTRA_RESIDENZA="")
ENV_EU_REGION = {**ENV_UE, "ORCHESTRA_RESIDENZA": "eu-region",
                 "ORCHESTRA_OPENROUTER_URL": BASE_EU}

srv = ThreadingHTTPServer(("127.0.0.1", PORTA), FintoOpenRouter)
threading.Thread(target=srv.serve_forever, daemon=True).start()

from orchestra import keys as K  # noqa: E402
from orchestra import residenza  # noqa: E402
from orchestra import catalog as catalog_mod  # noqa: E402
from orchestra import embeddings  # noqa: E402
from orchestra import image_gen  # noqa: E402
from orchestra import providers as providers_mod  # noqa: E402
from orchestra import webapp  # noqa: E402
from orchestra import rotte_sistema  # noqa: E402
from orchestra import rotte_chat  # noqa: E402
from orchestra.types import Message  # noqa: E402
from orchestra.providers import ProviderError, build_provider  # noqa: E402
from orchestra.catalog import Catalog, ModelInfo, ModelProfile  # noqa: E402

try:
    print("\n[1] Impostazione e criterio stretto")
    check("UE/SEE sono 30 paesi", len(residenza.PAESI_UE_SEE) == 30,
          str(len(residenza.PAESI_UE_SEE)))
    check("Italia, Finlandia, Islanda, Norvegia, Liechtenstein ci sono",
          {"IT", "FI", "IS", "NO", "LI"} <= residenza.PAESI_UE_SEE)
    check("Regno Unito, Svizzera e USA sono fuori",
          not ({"GB", "CH", "US"} & residenza.PAESI_UE_SEE))
    check("eu attiva", residenza.attiva({"ORCHESTRA_RESIDENZA": "eu"}))
    check("eu-region attiva",
          residenza.attiva({"ORCHESTRA_RESIDENZA": "eu-region"}))
    check("eu-region e' il livello in-region",
          residenza.in_region({"ORCHESTRA_RESIDENZA": "eu-region"})
          and not residenza.in_region({"ORCHESTRA_RESIDENZA": "eu"}))
    check("valore eu-region canonico",
          residenza.valore({"ORCHESTRA_RESIDENZA": "EU-REGION"})
          == "eu-region")
    check("vuoto spento", not residenza.attiva({}))
    check("maiuscolo accettato",
          residenza.valore({"ORCHESTRA_RESIDENZA": "EU"}) == "eu")
    check("valore ignoto = spento",
          residenza.valore({"ORCHESTRA_RESIDENZA": "us"}) == "")
    check("alias non canonici = spento",
          all(residenza.valore({"ORCHESTRA_RESIDENZA": v}) == ""
              for v in ("1", "on", "true", "si", "yes", "eu_region")))
    check("provider ammessi esatti",
          set(residenza.PROVIDER_AMMESSI) ==
          {"openrouter", "mistral", "ollama", "lmstudio", "colibri"})
    for p in ("openrouter", "mistral", "ollama", "lmstudio", "colibri"):
        check(f"{p} ammesso", residenza.provider_ammesso(p))
    for p in ("openai", "anthropic", "groq", "google", "nous", "together"):
        check(f"{p} bloccato", not residenza.provider_ammesso(p))
    tmp_env = os.path.join(_HOME, "env_keys")
    ok, msg = K.scrivi(tmp_env, "ORCHESTRA_RESIDENZA", "eu")
    check("ORCHESTRA_RESIDENZA e' scrivibile", ok, msg)
    check("ed e' in WRITABLE", "ORCHESTRA_RESIDENZA" in K.WRITABLE)
    check("ma non compare fra le chiavi mostrate",
          all(r["chiave"] != "ORCHESTRA_RESIDENZA"
              for r in K.stato(tmp_env, {"ORCHESTRA_RESIDENZA": "eu"})))

    print("\n[2] Criterio stretto sugli endpoint")
    residenza.svuota_cache()
    eps = residenza.endpoint_ammessi("vendor/ue-model", ENV_UE)
    tag = [e["tag"] for e in eps]
    check("solo endpoint di provider UE/SEE", tag ==
          ["inceptron/fp8", "eu-multi/bf16"], str(tag))
    check("US escluso", "us-only/fp8" not in tag)
    check("misto escluso", "mixed/fp8" not in tag)
    check("UK escluso", "uk-only/fp8" not in tag)
    check("datacenter nullo escluso", "no-dc/fp8" not in tag)
    check("datacenter vuoto escluso", "empty-dc/fp8" not in tag)
    check("provider sconosciuto escluso", "sconosciuto/fp8" not in tag)
    check("endpoint senza ZDR escluso", "nonzdr/fp8" not in tag)
    check("endpoint con Safety Retention escluso",
          "safe-ret/fp8" not in tag)
    if eps:
        check("Inceptron in Finlandia",
              eps[0]["provider"] == "Inceptron"
              and eps[0]["paesi_nomi"] == ["Finlandia"], str(eps[0]))
        check("Eu Multi in DE, NO, IS",
              eps[1]["paesi_nomi"] == ["Germania", "Norvegia", "Islanda"],
              str(eps[1]))
    eti = residenza.etichetta_provider(eps)
    check("etichetta con provider e paese",
          eti == "Inceptron (Finlandia) · "
                 "Eu Multi (Germania, Norvegia, Islanda)", eti)
    check("etichetta_per_modello coerente",
          residenza.etichetta_per_modello("vendor/ue-model", ENV_UE) == eti)
    check("modello US senza etichetta",
          residenza.etichetta_per_modello("vendor/us-model", ENV_UE) == "")
    for mid in ("vendor/mixed-model", "vendor/nodc-model",
                "vendor/uk-model", "vendor/no-endpoints",
                "vendor/empty-endpoints"):
        check(f"{mid} senza endpoint ammessi",
              residenza.endpoint_ammessi(mid, ENV_UE) == [])
    eps_free = residenza.endpoint_ammessi("vendor/ue-free:free", ENV_UE)
    check("suffisso :free usa l'id base",
          [e["tag"] for e in eps_free] == ["nextbit/fp8"], str(eps_free))
    check("nextbit in Spagna",
          residenza.etichetta_provider(eps_free) == "Nextbit (Spagna)",
          residenza.etichetta_provider(eps_free))

    n_prov = sum(1 for r in RICHESTE
                 if r["path"] == "/api/v1/providers")
    n_ep = sum(1 for r in RICHESTE
               if r["path"].endswith("/vendor/ue-model/endpoints"))
    residenza.endpoint_ammessi("vendor/ue-model", ENV_UE)
    residenza.etichetta_per_modello("vendor/ue-model", ENV_UE)
    check("metadata provider in cache",
          sum(1 for r in RICHESTE
              if r["path"] == "/api/v1/providers") == n_prov)
    check("endpoint modello in cache",
          sum(1 for r in RICHESTE
              if r["path"].endswith("/vendor/ue-model/endpoints")) == n_ep)

    print("\n[3] Fail-closed su errori di lettura")
    residenza.svuota_cache()
    STATO["errore_provider"] = True
    try:
        residenza.endpoint_ammessi("vendor/ue-model", ENV_UE)
        check("errore /providers non ammette niente", False,
              "ha restituito endpoint")
    except residenza.ResidenzaErrore:
        check("errore /providers non ammette niente", True)
    try:
        residenza.filtra_modelli(MODELLI, ENV_UE)
        check("errore /providers non svuota il catalogo in silenzio", False,
              "ha restituito una lista")
    except residenza.ResidenzaErrore:
        check("errore /providers non svuota il catalogo in silenzio", True)
    STATO["errore_provider"] = False
    residenza.svuota_cache()
    try:
        residenza.endpoint_ammessi("vendor/errore", ENV_UE)
        check("errore endpoint non ammette niente", False, "ha ammesso")
    except residenza.ResidenzaErrore:
        check("errore endpoint non ammette niente", True)
    residenza.svuota_cache()
    STATO["errore_zdr"] = True
    try:
        residenza.endpoint_ammessi("vendor/ue-model", ENV_UE)
        check("errore elenco ZDR non ammette niente", False,
              "ha restituito endpoint")
    except residenza.ResidenzaErrore:
        check("errore elenco ZDR non ammette niente", True)
    try:
        residenza.filtra_modelli(MODELLI, ENV_UE)
        check("errore ZDR non svuota il catalogo in silenzio", False,
              "ha restituito una lista")
    except residenza.ResidenzaErrore:
        check("errore ZDR non svuota il catalogo in silenzio", True)
    STATO["errore_zdr"] = False
    residenza.svuota_cache()
    grezzi = MODELLI + [{"id": "vendor/errore", "context_length": 100,
                         "pricing": {}, "supported_parameters": ["tools"]}]
    filtrati = residenza.filtra_modelli(grezzi, ENV_UE)
    ids_f = [m["id"] for m in filtrati]
    check("catalogo filtrato: solo i conformi",
          ids_f == ["vendor/ue-model", "vendor/ue-free:free"], str(ids_f))
    check("modello con errore endpoint escluso",
          "vendor/errore" not in ids_f)
    try:
        residenza.payload_provider("vendor/no-endpoints", ENV_UE)
        check("nessun endpoint = errore, non fallback", False, "nessun errore")
    except residenza.ResidenzaErrore as e:
        check("nessun endpoint = errore, non fallback",
              "nessun endpoint" in str(e), str(e))
    payload_atteso = {
        "only": ["inceptron/fp8", "eu-multi/bf16"],
        "allow_fallbacks": False,
        "data_collection": "deny",
        "zdr": True,
    }
    check("payload provider conforme",
          residenza.payload_provider("vendor/ue-model", ENV_UE)
          == payload_atteso)

    print("\n[4] Provider: blocco, payload chat e streaming")
    for bloccato in ("openai", "anthropic", "groq"):
        try:
            build_provider(bloccato, model="x", env=ENV_UE)
            check(f"{bloccato} bloccato in modalità UE", False,
                  "si e' costruito")
        except ProviderError as e:
            check(f"{bloccato} bloccato in modalità UE",
                  "modalità endpoint UE" in str(e), str(e)[:120])
    for ammesso, env_p in (("mistral", ENV_UE), ("ollama", ENV_UE),
                           ("lmstudio", ENV_UE), ("colibri", ENV_UE)):
        try:
            prov = build_provider(ammesso, model="m", env=env_p)
            check(f"{ammesso} costruibile in modalità UE",
                  getattr(prov, "name", "") == ammesso)
        except (ProviderError, KeyError, ValueError) as e:
            check(f"{ammesso} costruibile in modalità UE", False,
                  f"{type(e).__name__}: {e}")

    prov = build_provider("openrouter", model="vendor/ue-model", env=ENV_UE)
    r = prov.chat([Message(role="user", content="ciao")], tools=None)
    check("chat OpenRouter risponde", r.content == "ok", str(r)[:100])
    post = [x for x in RICHESTE if x["metodo"] == "POST"][-1]["body"]
    check("chat chiede solo gli endpoint UE",
          post.get("provider") == payload_atteso, str(post.get("provider")))
    r2 = prov.chat_stream([Message(role="user", content="ciao")],
                          tools=None, on_event=lambda *a: None)
    check("streaming OpenRouter risponde", r2.content == "ok", str(r2)[:100])
    post2 = [x for x in RICHESTE if x["metodo"] == "POST"][-1]["body"]
    check("anche lo streaming porta il blocco UE",
          post2.get("provider") == payload_atteso
          and post2.get("stream") is True, str(post2.get("provider")))

    prov_off = build_provider("openrouter", model="vendor/ue-model",
                              env=ENV_NO_UE)
    prov_off.chat([Message(role="user", content="ciao")], tools=None)
    post_off = [x for x in RICHESTE if x["metodo"] == "POST"][-1]["body"]
    check("modalità spenta: nessun blocco provider",
          "provider" not in post_off, str(post_off.get("provider")))
    prov_off.imposta_residenza_ue(True, ENV_UE)
    prov_off.chat([Message(role="user", content="ciao")], tools=None)
    post_on = [x for x in RICHESTE if x["metodo"] == "POST"][-1]["body"]
    check("attivazione a caldo: blocco UE applicato",
          post_on.get("provider") == payload_atteso,
          str(post_on.get("provider")))
    prov_off.imposta_residenza_ue(False, ENV_UE)
    prov_off.chat([Message(role="user", content="ciao")], tools=None)
    post_dopo = [x for x in RICHESTE if x["metodo"] == "POST"][-1]["body"]
    check("disattivazione a caldo: blocco rimosso",
          "provider" not in post_dopo)
    prov_off.imposta_residenza_ue(True, ENV_UE)

    n_post_prima = sum(1 for x in RICHESTE if x["metodo"] == "POST")
    prov_no = build_provider("openrouter", model="vendor/no-endpoints",
                             env=ENV_UE)
    try:
        prov_no.chat([Message(role="user", content="ciao")], tools=None)
        check("modello senza endpoint UE: errore prima della POST", False,
              "ha mandato la richiesta")
    except ProviderError as e:
        check("modello senza endpoint UE: errore prima della POST",
              "nessun endpoint" in str(e) and
              sum(1 for x in RICHESTE if x["metodo"] == "POST") == n_post_prima,
              str(e)[:140])
        check("messaggio residenza UE senza prefisso duplicato",
              "residenza UE: residenza UE" not in str(e)
              and str(e).count("residenza UE") == 1, str(e)[:140])
    prov_err = build_provider("openrouter", model="vendor/errore", env=ENV_UE)
    try:
        prov_err.chat([Message(role="user", content="ciao")], tools=None)
        check("errore metadati endpoint: errore prima della POST", False,
              "ha mandato la richiesta")
    except ProviderError as e:
        check("errore metadati endpoint: errore prima della POST",
              sum(1 for x in RICHESTE if x["metodo"] == "POST") == n_post_prima
              and "residenza UE" in str(e), str(e)[:140])

    anth = build_provider("anthropic", model="claude-3-5-sonnet-latest",
                          env=dict(ENV_NO_UE, ANTHROPIC_API_KEY="ak-test"))
    anth.imposta_residenza_ue(True, ENV_UE)
    try:
        anth.chat([Message(role="user", content="ciao")], tools=None)
        check("Anthropic bloccato se l'UE si accende a caldo", False,
              "ha risposto")
    except ProviderError as e:
        check("Anthropic bloccato se l'UE si accende a caldo",
              "modalità endpoint UE" in str(e), str(e)[:120])

    print("\n[5] Catalogo OpenRouter filtrato")
    residenza.svuota_cache()
    prima = len(RICHESTE)
    prov_eu = build_provider("openrouter", model="", env=ENV_UE)
    raw = prov_eu._list_models_raw()
    richieste_models = [r for r in RICHESTE[prima:]
                        if r["path"].startswith("/api/v1/models?")]
    check("chiama /models?region=eu",
          any(r["query"] == "region=eu" for r in richieste_models),
          str([r["path"] for r in richieste_models]))
    raw_ids = [m.get("id") for m in raw]
    check("elenco grezzo filtrato",
          raw_ids == ["vendor/ue-model", "vendor/ue-free:free"],
          str(raw_ids))
    vecchio_env = catalog_mod._env
    catalog_mod._env = lambda: dict(ENV_UE)
    try:
        residenza.svuota_cache()
        cat = Catalog.fetch("openrouter")
        check("Catalog.fetch tiene solo i modelli conformi",
              sorted(cat.models) == ["vendor/ue-free:free", "vendor/ue-model"],
              str(sorted(cat.models)))
        check("modello US assente dal catalogo",
              "vendor/us-model" not in cat.models)
    finally:
        catalog_mod._env = vecchio_env
    STATO["errore_modelli"] = True
    try:
        prov_eu._list_models_raw()
        check("errore /models: errore, non lista vuota", False,
              "ha restituito una lista")
    except ProviderError as e:
        check("errore /models: errore, non lista vuota",
              "residenza UE" in str(e), str(e)[:120])
    STATO["errore_modelli"] = False

    print("\n[5b] Livello 2: in-region via eu.openrouter.ai")
    check("default livello 2: eu.openrouter.ai",
          providers_mod.base_url_for(
              "openrouter", {"ORCHESTRA_RESIDENZA": "eu-region"})
          == "https://eu.openrouter.ai/api/v1")
    check("default livello 1: dominio globale",
          providers_mod.base_url_for("openrouter", {"ORCHESTRA_RESIDENZA": "eu"})
          == "https://openrouter.ai/api/v1")
    check("override esplicito rispettato anche in-region",
          providers_mod.base_url_for("openrouter", ENV_EU_REGION) == BASE_EU)
    residenza.svuota_cache()
    prima = len(RICHESTE)
    prov_r = build_provider("openrouter", model="vendor/ue-model",
                            env=ENV_EU_REGION)
    check("adapter livello 2 usa la base in-region",
          prov_r.base_url == BASE_EU, prov_r.base_url)
    r_r = prov_r.chat([Message(role="user", content="ciao")], tools=None)
    post_r = [x for x in RICHESTE if x["metodo"] == "POST"][-1]["body"]
    check("chat livello 2 risponde", r_r.content == "ok", str(r_r)[:80])
    check("payload livello 2 con UE/SEE e ZDR",
          post_r.get("provider") == payload_atteso,
          str(post_r.get("provider")))
    raw_r = prov_r._list_models_raw()
    richieste_r = [x for x in RICHESTE[prima:] if "/models" in x["path"]]
    check("livello 2 legge /models sul dominio in-region senza region=eu",
          any(x["path"] == "/api/v1-eu/models" and x["query"] == ""
              for x in richieste_r)
          and not any(x["query"] == "region=eu" for x in richieste_r),
          str([(x["path"], x["query"]) for x in richieste_r]))
    percorsi_r = {x["path"] for x in RICHESTE[prima:]}
    check("livello 2 usa il dominio in-region per metadati e chat",
          {"/api/v1-eu/providers", "/api/v1-eu/endpoints/zdr",
           "/api/v1-eu/models/vendor/ue-model/endpoints",
           "/api/v1-eu/chat/completions"} <= percorsi_r
          and all(x["path"].startswith("/api/v1-eu/")
                  for x in RICHESTE[prima:]),
          str(sorted(percorsi_r)))
    check("livello 2 filtra modelli UE/ZDR",
          [m.get("id") for m in raw_r]
          == ["vendor/ue-model", "vendor/ue-free:free"],
          str([m.get("id") for m in raw_r]))
    prov_sw = build_provider("openrouter", model="vendor/ue-model", env=ENV_UE)
    prov_sw.imposta_residenza_ue(
        True, {"ORCHESTRA_RESIDENZA": "eu-region",
               "ORCHESTRA_OPENROUTER_URL": "http://127.0.0.1:9/api/v1"})
    check("passaggio a caldo al livello 2 cambia la base",
          prov_sw.base_url == "http://127.0.0.1:9/api/v1", prov_sw.base_url)
    prov_sw.imposta_residenza_ue(True, ENV_UE)
    check("ritorno al livello 1 ripristina la base globale",
          prov_sw.base_url == BASE, prov_sw.base_url)

    print("\n[6] Webapp: impostazione, propaga, rotte e fallback")
    tmp_dir = tempfile.mkdtemp(prefix="orchestra_res_env_", dir=_HOME)
    env_file = os.path.join(tmp_dir, ".env")
    vecchio_webapp_env = webapp.ENV_PATH
    vecchio_sistema_env = rotte_sistema.ENV_PATH
    vecchio_chat_env = rotte_chat.ENV_PATH
    webapp.ENV_PATH = env_file
    rotte_sistema.ENV_PATH = env_file
    rotte_chat.ENV_PATH = env_file

    class ProvFinto:
        def __init__(self, name):
            self.name = name
            self.model = "vendor/ue-model"
            self.chiamate = []

        def imposta_residenza_ue(self, attiva, env=None):
            self.chiamate.append((bool(attiva), dict(env or {})))

    class CatFinta:
        def __init__(self):
            self.models = {}
            for mid in ("vendor/ue-model", "vendor/us-model"):
                info = ModelInfo(id=mid, context_length=64000,
                                 prompt_price=0.0, completion_price=0.0,
                                 supports_tools=True)
                self.models[mid] = ModelProfile(info=info)

        def with_tools(self):
            return list(self.models.values())

        def free(self):
            return list(self.models.values())

    app = webapp.OrchestraApp.__new__(webapp.OrchestraApp)
    app.env = {"ORCHESTRA_PROVIDER": "openai",
               "OPENAI_API_KEY": "ok-test"}
    app.session = None
    app._catalog = object()
    app._catalog_at = 1.0
    app._catalog_tried = True
    app._catalog_error = "vecchio"
    app._catalog_per_provider = {"openrouter": object()}
    app._sessione_principale = None
    app._bots_runtime = {}
    app._bot_attivo_id = 0
    app.ready = False
    app.error = ""
    esito = app.imposta_residenza("eu")
    testo_env = open(env_file, encoding="utf-8").read()
    check("imposta_residenza salva nel .env",
          "ORCHESTRA_RESIDENZA=eu" in testo_env, testo_env)
    check("aggiorna app.env",
          app.env.get("ORCHESTRA_RESIDENZA") == "eu")
    check("svuota le cache del catalogo",
          app._catalog is None and app._catalog_tried is False
          and app._catalog_per_provider == {})
    check("avvisa se il provider attuale e' bloccato",
          "openai" in esito.get("avviso_provider", "")
          and "modalità endpoint UE" in esito.get("avviso_provider", ""),
          str(esito))

    prov_vivo = ProvFinto("openrouter")
    sess_finta = types.SimpleNamespace(
        busy=False, agent=types.SimpleNamespace(provider=prov_vivo))
    app.session = sess_finta
    app.env["ORCHESTRA_PROVIDER"] = "openrouter"
    esito2 = app.imposta_residenza("eu")
    check("propaga l'attivazione al provider vivo",
          prov_vivo.chiamate and prov_vivo.chiamate[-1][0] is True,
          str(prov_vivo.chiamate))
    check("nessun avviso provider se OpenRouter e' ammesso",
          "avviso_provider" not in esito2, str(esito2))
    app.imposta_residenza("")
    check("propaga anche la disattivazione",
          prov_vivo.chiamate[-1][0] is False, str(prov_vivo.chiamate))
    check("spegnendo, la riga sparisce dal .env",
          "ORCHESTRA_RESIDENZA" not in open(env_file, encoding="utf-8").read())

    sess_finta.busy = True
    try:
        app.imposta_residenza("eu")
        check("sessione occupata: rifiutato", False, "ha accettato")
    except RuntimeError:
        check("sessione occupata: rifiutato", True)
    sess_finta.busy = False
    app.session = None
    try:
        app.imposta_residenza("us")
        check("valore non valido rifiutato", False, "ha accettato")
    except ValueError:
        check("valore non valido rifiutato", True)

    app.env = dict(ENV_UE)
    app.env["ORCHESTRA_PROVIDER"] = "openrouter"
    try:
        app.switch_provider("openai")
        check("switch_provider rifiuta provider bloccati", False,
              "ha cambiato")
    except ValueError as e:
        check("switch_provider rifiuta provider bloccati",
              "modalità endpoint UE" in str(e), str(e)[:120])

    # Rotte vere su HTTP locale, con catalogo finto in memoria.
    app.env = dict(ENV_UE)
    app.env.update({
        "ORCHESTRA_PROVIDER": "openrouter",
        "ORCHESTRA_MODEL": "vendor/ue-model",
        "GROQ_API_KEY": "gk-test",
        "ORCHESTRA_OLLAMA_URL": "http://127.0.0.1:1/v1",
    })
    app.session = None
    app._catalog = CatFinta()
    app._catalog_at = time.time()
    app._catalog_tried = True
    app._catalog_error = ""
    app._catalog_per_provider = {"openrouter": app._catalog}
    app._catalog_falliti = {}
    app._sessione_principale = None
    app._bots_runtime = {}
    app._bot_attivo_id = 0
    app.ready = False
    app.error = ""
    K.scrivi(env_file, "ORCHESTRA_RESIDENZA", "eu")
    residenza.svuota_cache()

    webapp.Handler.app = app
    httpd = webapp.ThreadingHTTPServer(("127.0.0.1", 0), webapp.Handler)
    httpd.daemon_threads = True
    thread_http = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread_http.start()
    base_http = f"http://127.0.0.1:{httpd.server_address[1]}"

    def http_get(path):
        try:
            with urllib.request.urlopen(base_http + path, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                corpo = json.loads(e.read().decode("utf-8"))
            except (OSError, ValueError):
                corpo = {}
            return e.code, corpo

    def http_post(path, payload):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            base_http + path, data=data,
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                corpo = json.loads(e.read().decode("utf-8"))
            except (OSError, ValueError):
                corpo = {}
            return e.code, corpo

    try:
        st, d = http_get("/api/chiavi")
        check("GET /api/chiavi espone residenza e provider_ue",
              st == 200 and d.get("residenza") == "eu"
              and d.get("provider_ue") == list(residenza.PROVIDER_AMMESSI),
              str(d)[:200])
        st, d = http_get("/api/models")
        per_id = {m["id"]: m for m in d.get("models", [])}
        check("GET /api/models espone residenza",
              st == 200 and d.get("residenza") == "eu", str(d)[:160])
        check("GET /api/models mette ue_provider accanto al modello",
              "Inceptron (Finlandia)" in
              per_id.get("vendor/ue-model", {}).get("ue_provider", ""),
              str(per_id.get("vendor/ue-model")))
        check("modello US senza ue_provider",
              per_id.get("vendor/us-model", {}).get("ue_provider") == "")
        app.env["ORCHESTRA_PROVIDER"] = "openai"
        st, d = http_get("/api/models")
        check("GET /api/models con provider bloccato non va in errore",
              st == 200 and d.get("models") == []
              and d.get("bloccato") is True and "error" not in d,
              f"{st} {str(d)[:160]}")
        app.env["ORCHESTRA_PROVIDER"] = "openrouter"
        visto_switch = {}
        switch_vero = app.switch_model

        def switch_finto(model_id, *, provider=None, scelta_utente=False):
            visto_switch.update(model=model_id, provider=provider)
            return ""

        app.switch_model = switch_finto
        app.session = types.SimpleNamespace(
            busy=False, agent=types.SimpleNamespace(provider=ProvFinto("openrouter")))
        app.ready = True
        try:
            st, d = http_post("/api/model", {"model": "local-model",
                                             "provider": "lmstudio"})
        finally:
            app.switch_model = switch_vero
            app.session = None
            app.ready = False
        check("POST /api/model porta il provider del menu",
              st == 200 and visto_switch.get("provider") == "lmstudio"
              and visto_switch.get("model") == "local-model",
              f"{st} {visto_switch}")
        st, d = http_get("/api/modelli?provider=openai")
        check("GET /api/modelli rifiuta provider non ammesso",
              st == 400 and "modalità endpoint UE" in d.get("error", ""),
              f"{st} {d}")
        st, d = http_get("/api/modelli?provider=openrouter")
        per_id = {m["id"]: m for m in d.get("modelli", [])}
        check("GET /api/modelli include residenza e ue_provider",
              st == 200 and d.get("residenza") == "eu"
              and "Inceptron (Finlandia)" in
              per_id.get("vendor/ue-model", {}).get("ue_provider", ""),
              str(d)[:200])

        st, d = http_get("/api/fallback")
        serv = d.get("servizi", [])
        check("GET /api/fallback filtra i servizi non ammessi",
              st == 200 and "openrouter" in serv and "mistral" in serv
              and "ollama" in serv and "openai" not in serv
              and "groq" not in serv, str(serv))
        # Le POST di configurazione passano dal controllo di sessione.
        prov_rotta = ProvFinto("openrouter")
        app.session = types.SimpleNamespace(
            busy=False, agent=types.SimpleNamespace(provider=prov_rotta))
        app.ready = True
        st, d = http_post("/api/fallback", {
            "attivo": True,
            "ripieghi": [{"provider": "openai", "model": "gpt-4o-mini"}],
        })
        check("POST /api/fallback rifiuta provider bloccato",
              st == 400 and "modalità endpoint UE" in d.get("error", ""),
              f"{st} {d}")
        st, d = http_post("/api/fallback", {
            "attivo": True,
            "ripieghi": [{"provider": "openrouter",
                          "model": "vendor/no-endpoints"}],
        })
        check("POST /api/fallback rifiuta modello senza endpoint UE",
              st == 400 and "non ha endpoint" in d.get("error", "")
              and "UE/SEE" in d.get("error", ""),
              f"{st} {d}")
        st, d = http_post("/api/fallback", {
            "attivo": True,
            "ripieghi": [{"provider": "openrouter",
                          "model": "vendor/ue-model"}],
        })
        check("POST /api/fallback accetta un ripiego conforme",
              st == 200 and d.get("ok") is True, f"{st} {d}")

        st, d = http_post("/api/residenza", {"residenza": "us"})
        check("POST /api/residenza rifiuta valori ignoti",
              st == 400, f"{st} {d}")
        app.session.busy = True
        st, d = http_post("/api/residenza", {"residenza": ""})
        check("POST /api/residenza risponde 409 se occupata",
              st == 409, f"{st} {d}")
        app.session.busy = False

        st, d = http_post("/api/residenza", {"residenza": ""})
        check("POST /api/residenza spegne",
              st == 200 and d.get("residenza") == ""
              and app.env.get("ORCHESTRA_RESIDENZA") == "",
              f"{st} {d}")
        st, d = http_post("/api/residenza", {"residenza": "eu"})
        check("POST /api/residenza riaccende",
              st == 200 and d.get("residenza") == "eu"
              and app.env.get("ORCHESTRA_RESIDENZA") == "eu",
              f"{st} {d}")
        testo_env = open(env_file, encoding="utf-8").read()
        check("POST /api/residenza salva nel .env della UI",
              "ORCHESTRA_RESIDENZA=eu" in testo_env, testo_env)
        st, d = http_post("/api/residenza", {"residenza": "eu-region"})
        check("POST /api/residenza attiva il livello 2",
              st == 200 and d.get("residenza") == "eu-region"
              and app.env.get("ORCHESTRA_RESIDENZA") == "eu-region",
              f"{st} {d}")
        testo_env = open(env_file, encoding="utf-8").read()
        check("POST /api/residenza salva eu-region nel .env",
              "ORCHESTRA_RESIDENZA=eu-region" in testo_env, testo_env)
        app.session = None
        app.ready = False
        st, d = http_get("/api/chiavi")
        check("GET /api/chiavi espone eu-region",
              st == 200 and d.get("residenza") == "eu-region", str(d)[:120])
        st, d = http_post("/api/residenza", {"residenza": "eu"})
        check("POST /api/residenza torna al livello 1",
              st == 200 and d.get("residenza") == "eu"
              and app.env.get("ORCHESTRA_RESIDENZA") == "eu",
              f"{st} {d}")
        st, d = http_get("/api/chiavi")
        check("GET /api/chiavi vede il nuovo valore",
              st == 200 and d.get("residenza") == "eu", str(d)[:120])
    finally:
        httpd.shutdown()
        httpd.server_close()
        webapp.ENV_PATH = vecchio_webapp_env
        rotte_sistema.ENV_PATH = vecchio_sistema_env
        rotte_chat.ENV_PATH = vecchio_chat_env

    print("\n[7] Blocchi su immagini ed embeddings")
    try:
        image_gen.genera("un gatto", env=dict(ENV_UE, OPENAI_API_KEY="k"))
        check("generazione immagini bloccata in modalità UE", False,
              "ha accettato")
    except image_gen.ImageGenError as e:
        check("generazione immagini bloccata in modalità UE",
              "modalità endpoint UE" in str(e), str(e)[:120])
    vecchia_ambiente = providers_mod.ambiente
    providers_mod.ambiente = lambda path: dict(ENV_UE)
    vecchi_embed = {k: os.environ.get(k) for k in
                    ("ORCHESTRA_EMBED_MODEL", "ORCHESTRA_EMBED_PROVIDER")}
    try:
        os.environ["ORCHESTRA_EMBED_MODEL"] = "text-embedding-3-small"
        os.environ["ORCHESTRA_EMBED_PROVIDER"] = "openai"
        try:
            embeddings.embedder()
            check("embedder OpenAI bloccato in modalità UE", False,
                  "ha costruito")
        except RuntimeError as e:
            check("embedder OpenAI bloccato in modalità UE",
                  "modalità endpoint UE" in str(e), str(e)[:120])
        os.environ["ORCHESTRA_EMBED_PROVIDER"] = "mistral"
        emb = embeddings.embedder()
        check("embedder Mistral ammesso",
              isinstance(emb, embeddings.EmbedderHTTP))
        emb_openai = embeddings.EmbedderHTTP("openai", "text-embedding-3-small")
        try:
            emb_openai.embed(["ciao"])
            check("EmbedderHTTP OpenAI bloccato prima della rete", False,
                  "ha chiamato")
        except RuntimeError as e:
            check("EmbedderHTTP OpenAI bloccato prima della rete",
                  "modalità endpoint UE" in str(e), str(e)[:120])
    finally:
        providers_mod.ambiente = vecchia_ambiente
        for k, v in vecchi_embed.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    print("\n[8] UI e documentazione")
    radice = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    web = os.path.join(radice, "orchestra", "web")
    html = open(os.path.join(web, "index.html"), encoding="utf-8").read()
    js_opz = open(os.path.join(web, "panels-opzioni.js"),
                  encoding="utf-8").read()
    js_lav = open(os.path.join(web, "panels-lavoro.js"),
                  encoding="utf-8").read()
    js_core = open(os.path.join(web, "core.js"), encoding="utf-8").read()
    doc = open(os.path.join(radice, "AI-ACT.md"), encoding="utf-8").read()
    check("select opt-residenza in Opzioni",
          'id="opt-residenza"' in html and 'value="eu-region"' in html)
    check("UI cita Business/Enterprise con i link",
          all(u in html for u in (
              "https://openrouter.ai/business",
              "https://openrouter.ai/enterprise/form",
              "https://openrouter.ai/docs/guides/features/in-region-routing")))
    check("nota UI su ZDR, Safety Retention e AI Act",
          all(k in html for k in ("zdr: true", "Safety Retention", "AI Act")))
    check("nota sui limiti nella UI", "/api/residenza" in js_opz
          and "optResidenza" in js_opz and "eu-region" in js_opz)
    check("valore residenza letto da /api/chiavi",
          "optResidenza.value = d.residenza" in js_lav)
    check("provider filtrati con provider_ue",
          "d.provider_ue" in js_opz)
    check("ue_provider mostrato accanto al modello",
          "m.ue_provider" in js_opz and "m.ue_provider" in js_core)
    check("AI-ACT descrive modalità, ZDR, piani e AI Act",
          all(k in doc for k in (
              "Modalità endpoint UE", "allow_fallbacks", "zdr",
              "Business", "Enterprise", "eu-region", "AI Act",
              "Safety Retention"))
          and "https://openrouter.ai/business" in doc
          and "https://openrouter.ai/enterprise/form" in doc)
finally:
    srv.shutdown()
    srv.server_close()
    shutil.rmtree(_HOME, ignore_errors=True)

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
