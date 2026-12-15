"""Modalita' endpoint UE diretto per OpenRouter, con criterio stretto.

Un endpoint OpenRouter e' ammesso solo se il provider dell'endpoint dichiara
`datacenters` non vuoto e TUTTI i paesi elencati stanno in UE/SEE (UE-27 piu'
Islanda, Liechtenstein e Norvegia). Se il dato manca, e' vuoto o contiene
anche un solo paese fuori area, l'endpoint resta fuori.

I metadati vengono dall'API pubblica di OpenRouter: `/api/v1/providers` per i
paesi dichiarati da ciascun provider e `/api/v1/models/{id}/endpoints` per i
tag degli endpoint del modello. Gli errori di lettura non aprono mai la
strada: un modello di cui non si conoscono gli endpoint non e' ammesso.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any

VAR_ENV = "ORCHESTRA_RESIDENZA"
VALORE_EU = "eu"

# UE-27 piu' Islanda, Liechtenstein e Norvegia (SEE).
PAESI_UE_SEE: frozenset[str] = frozenset({
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR",
    "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK",
    "SI", "ES", "SE", "IS", "LI", "NO",
})

NOMI_PAESI: dict[str, str] = {
    "AT": "Austria", "BE": "Belgio", "BG": "Bulgaria", "HR": "Croazia",
    "CY": "Cipro", "CZ": "Cechia", "DK": "Danimarca", "EE": "Estonia",
    "FI": "Finlandia", "FR": "Francia", "DE": "Germania", "GR": "Grecia",
    "HU": "Ungheria", "IE": "Irlanda", "IT": "Italia", "LV": "Lettonia",
    "LT": "Lituania", "LU": "Lussemburgo", "MT": "Malta", "NL": "Paesi Bassi",
    "PL": "Polonia", "PT": "Portogallo", "RO": "Romania", "SK": "Slovacchia",
    "SI": "Slovenia", "ES": "Spagna", "SE": "Svezia", "IS": "Islanda",
    "LI": "Liechtenstein", "NO": "Norvegia",
}

# Provider utilizzabili con la modalita' attiva. Mistral e i motori locali non
# passano da OpenRouter; OpenRouter viene vincolato al solo endpoint UE/SEE.
PROVIDER_AMMESSI: tuple[str, ...] = (
    "openrouter", "mistral", "ollama", "lmstudio",
)
_PROVIDER_AMMESSI_SET = frozenset(PROVIDER_AMMESSI)

_TTL_PROVIDER = 24 * 3600
_TTL_ENDPOINT = 3600

_cache_provider: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_cache_endpoint: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}
_lock = threading.RLock()


class ResidenzaErrore(RuntimeError):
    """Metadati UE non leggibili o non validi: il richiedente deve fermarsi."""

    def __init__(self, message: str, *, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


def valore(env: dict[str, str] | None) -> str:
    """Valore canonico dell'impostazione: 'eu' oppure '' (spenta)."""
    grezzo = str((env or {}).get(VAR_ENV, "") or "").strip().lower()
    return VALORE_EU if grezzo == VALORE_EU else ""


def attiva(env: dict[str, str] | None) -> bool:
    return valore(env) == VALORE_EU


def provider_ammesso(nome: str) -> bool:
    return str(nome or "").strip().lower() in _PROVIDER_AMMESSI_SET


def svuota_cache() -> None:
    """Dimentica metadati e endpoint letti: serve al cambio impostazione."""
    with _lock:
        _cache_provider.clear()
        _cache_endpoint.clear()


def _base_openrouter(env: dict[str, str] | None) -> str:
    from .providers import base_url_for

    return base_url_for("openrouter", env or {}).rstrip("/")


def _get_json(url: str, timeout: float = 8.0) -> Any:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "Orchestra/0.2 (residenza UE)",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            grezzo = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        raise ResidenzaErrore(
            f"HTTP {e.code} da OpenRouter", status=e.code) from e
    except urllib.error.URLError as e:
        raise ResidenzaErrore(f"rete non raggiungibile: {e.reason}") from e
    except Exception as e:  # noqa: BLE001  # timeout e guasti imprevisti: errore chiaro
        raise ResidenzaErrore(f"lettura fallita: {type(e).__name__}: {e}") from e
    try:
        return json.loads(grezzo)
    except json.JSONDecodeError as e:
        raise ResidenzaErrore("risposta non JSON da OpenRouter") from e


def provider_meta(env: dict[str, str] | None) -> list[dict[str, Any]]:
    """Elenco provider OpenRouter con `datacenters`, con cache di 24 ore."""
    base = _base_openrouter(env)
    adesso = time.time()
    with _lock:
        salvato = _cache_provider.get(base)
        if salvato is not None and adesso - salvato[0] < _TTL_PROVIDER:
            return salvato[1]
    dati = _get_json(base + "/providers")
    elenco = dati.get("data") if isinstance(dati, dict) else None
    if not isinstance(elenco, list):
        raise ResidenzaErrore("elenco provider OpenRouter non valido")
    lista = [m for m in elenco if isinstance(m, dict)]
    with _lock:
        _cache_provider[base] = (time.time(), lista)
    return lista


def _richiesta_endpoint(model_id: str, base: str) -> list[dict[str, Any]]:
    url = f"{base}/models/{urllib.parse.quote(model_id, safe='/')}/endpoints"
    dati = _get_json(url)
    corpo = dati.get("data") if isinstance(dati, dict) else None
    endpoint = corpo.get("endpoints") if isinstance(corpo, dict) else None
    if not isinstance(endpoint, list):
        raise ResidenzaErrore(f"elenco endpoint non valido per {model_id}")
    return [e for e in endpoint if isinstance(e, dict)]


def endpoint_modello(model_id: str, env: dict[str, str] | None) -> list[dict[str, Any]]:
    """Endpoint dichiarati per il modello, con cache di un'ora.

    Se il modello ha un suffisso (`:free`, `:beta`...) e l'API non lo
    conosce o non dichiara endpoint, si riprova con l'id senza suffisso:
    gli endpoint sono quelli del modello base. Un errore di lettura si
    propaga: chi chiama non deve scambiare "non lo so" per "nessun
    endpoint".
    """
    base = _base_openrouter(env)
    chiave = (base, model_id)
    adesso = time.time()
    with _lock:
        salvato = _cache_endpoint.get(chiave)
        if salvato is not None and adesso - salvato[0] < _TTL_ENDPOINT:
            return salvato[1]

    def endpoint_o_vuoto(mid: str) -> list[dict[str, Any]]:
        # Un 404 significa "nessun endpoint dichiarato" (modello ritirato o
        # sconosciuto): resta fuori dal criterio, non e' un guasto di lettura.
        try:
            return _richiesta_endpoint(mid, base)
        except ResidenzaErrore as e:
            if e.status == 404:
                return []
            raise

    endpoint = endpoint_o_vuoto(model_id)
    base_id = model_id.split(":", 1)[0]
    if not endpoint and base_id != model_id:
        endpoint = endpoint_o_vuoto(base_id)

    with _lock:
        _cache_endpoint[chiave] = (time.time(), endpoint)
        if base_id != model_id:
            _cache_endpoint[(base, base_id)] = (time.time(), endpoint)
    return endpoint


def _indici(meta: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    per_slug: dict[str, dict[str, Any]] = {}
    per_nome: dict[str, dict[str, Any]] = {}
    for m in meta:
        slug = str(m.get("slug") or "").strip().lower()
        if slug:
            per_slug[slug] = m
        nome = str(m.get("name") or "").strip().lower()
        if nome:
            per_nome[nome] = m
    return per_slug, per_nome


def _paesi_provider(meta: dict[str, Any] | None) -> list[str] | None:
    """Paesi UE/SEE dichiarati, o None se il provider non rispetta il criterio."""
    if not isinstance(meta, dict):
        return None
    grezzi = meta.get("datacenters")
    if not isinstance(grezzi, list) or not grezzi:
        return None
    paesi: list[str] = []
    for voce in grezzi:
        if not isinstance(voce, str):
            return None
        codice = voce.strip().upper()
        if codice not in PAESI_UE_SEE:
            return None
        if codice not in paesi:
            paesi.append(codice)
    return paesi or None


def _ammessi_con_indici(
    model_id: str,
    env: dict[str, str] | None,
    per_slug: dict[str, dict[str, Any]],
    per_nome: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    endpoint = endpoint_modello(model_id, env)
    fuori: list[dict[str, Any]] = []
    visti: set[str] = set()
    for ep in endpoint:
        tag = str(ep.get("tag") or "").strip()
        if not tag or tag in visti:
            continue
        prefisso = tag.split("/", 1)[0].strip().lower()
        meta = per_slug.get(prefisso)
        if meta is None:
            nome_ep = str(ep.get("provider_name") or "").strip().lower()
            meta = per_nome.get(nome_ep)
        paesi = _paesi_provider(meta)
        if not paesi:
            continue
        nome = str(meta.get("name") or ep.get("provider_name")
                   or tag.split("/", 1)[0]).strip()
        fuori.append({
            "tag": tag,
            "provider": nome,
            "paesi_nomi": [NOMI_PAESI.get(p, p) for p in paesi],
        })
        visti.add(tag)
    return fuori


def endpoint_ammessi(model_id: str, env: dict[str, str] | None) -> list[dict[str, Any]]:
    """Endpoint del modello che superano il criterio stretto UE/SEE."""
    meta = provider_meta(env)
    per_slug, per_nome = _indici(meta)
    return _ammessi_con_indici(model_id, env, per_slug, per_nome)


def etichetta_provider(endpoint: list[dict[str, Any]]) -> str:
    """Nome del provider e paese del datacenter, es. 'Inceptron (Finlandia)'."""
    parti: list[str] = []
    visti: set[tuple[str, tuple[str, ...]]] = set()
    for e in endpoint:
        nome = str(e.get("provider") or "").strip()
        paesi = tuple(e.get("paesi_nomi") or [])
        if not nome:
            continue
        chiave = (nome, paesi)
        if chiave in visti:
            continue
        visti.add(chiave)
        parti.append(f"{nome} ({', '.join(paesi)})")
    return " · ".join(parti)


def etichetta_per_modello(model_id: str, env: dict[str, str] | None) -> str:
    """Etichetta degli endpoint ammessi, o '' se non ammesso o non leggibile."""
    if not attiva(env):
        return ""
    try:
        return etichetta_provider(endpoint_ammessi(model_id, env))
    except ResidenzaErrore:
        return ""


def filtra_modelli(raw_models: list[Any], env: dict[str, str] | None) -> list[Any]:
    """Tiene solo i modelli con almeno un endpoint ammesso.

    Fail-closed: un modello i cui endpoint non si leggono resta fuori. Se non
    si legge l'elenco dei provider si solleva `ResidenzaErrore`, cosi' il
    catalogo non diventa vuoto per un errore di rete sembrando "nessun
    modello conforme".
    """
    if not isinstance(raw_models, list):
        return []
    meta = provider_meta(env)
    per_slug, per_nome = _indici(meta)
    ids = [str(m.get("id") or "") for m in raw_models
           if isinstance(m, dict) and m.get("id")]
    if not ids:
        return []

    def controlla(mid: str) -> bool:
        try:
            return bool(_ammessi_con_indici(mid, env, per_slug, per_nome))
        except ResidenzaErrore:
            return False

    with ThreadPoolExecutor(max_workers=min(8, len(ids))) as ex:
        esiti = list(ex.map(controlla, ids))
    ammessi = {mid for mid, ok in zip(ids, esiti, strict=True) if ok}
    return [m for m in raw_models
            if isinstance(m, dict) and str(m.get("id") or "") in ammessi]


def payload_provider(model_id: str, env: dict[str, str] | None) -> dict[str, Any]:
    """Blocco `provider` per la richiesta OpenRouter, o errore se nessuno e' ammesso."""
    endpoint = endpoint_ammessi(model_id, env)
    if not endpoint:
        raise ResidenzaErrore(
            f"nessun endpoint in UE/SEE per il modello «{model_id}». "
            "Il provider deve dichiarare tutti i datacenter in UE/SEE "
            "(UE-27, Islanda, Liechtenstein, Norvegia)."
        )
    return {
        "only": [e["tag"] for e in endpoint],
        "allow_fallbacks": False,
        "data_collection": "deny",
    }


def controllo_ripiego(provider: str, model: str,
                      env: dict[str, str] | None) -> str:
    """'' se il ripiego e' conforme alla modalita' UE, altrimenti il motivo.

    Un errore di lettura dei metadati si propaga come `ResidenzaErrore`: il
    chiamante lo distingue da un ripiego semplicemente non ammesso.
    """
    if not attiva(env):
        return ""
    if not provider_ammesso(provider):
        return (
            f"modalità endpoint UE attiva: il servizio '{provider}' non è "
            "ammesso. Usa OpenRouter, Mistral o un motore locale."
        )
    if provider != "openrouter":
        return ""
    if not endpoint_ammessi(model, env):
        return (
            f"residenza UE: il modello «{model}» non ha endpoint in UE/SEE "
            "(il provider deve dichiarare tutti i datacenter in UE/SEE)."
        )
    return ""
