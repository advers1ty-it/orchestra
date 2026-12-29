"""Layer provider: normalizzazione delle differenze reali tra API.

Obiettivo dichiarato: NON fingere che le API siano identiche. Ogni adapter
espone le differenze che cambiano il comportamento del loop, invece di
appiattirle in un'interfaccia che mente.

Ad oggi: OpenAI-compatibili (OpenRouter, Groq, NVIDIA, Together, vLLM...).
Il punto di innesto per Anthropic nativo è `AnthropicAdapter`.
"""

from __future__ import annotations

import json
import re
import os
import shutil
import sys
import urllib.request
import urllib.error
from collections.abc import Callable
from typing import Any

from .types import LLMResponse, Message, ToolCall, new_id
from .reasoning import build_preserve_payload, build_reasoning_payload
from . import nous_auth
from . import residenza


class ProviderError(RuntimeError):
    """Errore del provider. Tre flag, non uno:

    - `retryable`  ha senso ritentare (429, 5xx, rete)?
    - `unusable`   il modello non e' raggiungibile da noi, e ritentare non
                   serve. Esempio reale: OpenRouter riserva alcuni modelli
                   free a un elenco chiuso di harness e risponde 403 "only
                   available on agentic harnesses". Senza questo flag quel
                   modello segna 0.00 su ogni task e sembra scarso, quando
                   e' semplicemente irraggiungibile — e il benchmark
                   finisce per consigliare il modello sbagliato.
    - `status`     il codice HTTP, se c'e'.
    """

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        status: int = 0,
        unusable: bool = False,
        retry_after: float = 0.0,
    ):
        super().__init__(message)
        self.retryable = retryable
        self.status = status
        self.unusable = unusable
        # Quanto il server chiede di aspettare, in secondi. Su un 429
        # OpenRouter scrive "Please try again in 8.13s" nel corpo e
        # rimette anche l'header: noi lo leggevamo e non lo usiavamo,
        # e il backoff di mezzo secondo faceva quattro tentativi
        # dentro la finestra che il provider aveva chiesto di non
        # toccare. Il server dice quanto aspettare e noi indoviniamo
        # di meno.
        self.retry_after = retry_after


# Status che valgono la pena ritentare: rete intasata o quota esaurita.
RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}


class _StreamNonSupportato(Exception):
    """Il provider non fa lo streaming su questo modello.

    Non è un errore: è una capacità che non c'è. Distinguerla serve a
    tornare alla richiesta in blocco invece di propagare un'eccezione che
    sembra un guasto di rete.
    """

def _unisci_system(messages: list[Message]) -> list[Message]:
    """Un solo messaggio di sistema, quello di partenza; gli altri si fondono.

    Orchestra ne manda due (il prompt stabile e il blocco volatile
    `__contesto__`) per non invalidare la cache del prefisso. Alcuni
    motori non li reggono: Colibri con Qwen3 risponde 400 "System message
    must be at the beginning" appena un system compare dopo il primo.
    Qui i successivi si fondono nel primo, nell'ordine in cui stanno.
    """
    primo = next((m for m in messages if m.role == "system"), None)
    if primo is None:
        return list(messages)
    pezzi = [primo.content or ""]
    for m in messages:
        if m is not primo and m.role == "system" and m.content:
            pezzi.append(m.content)
    unito = Message(role="system", content="\n\n".join(p for p in pezzi if p),
                    name=primo.name, uid=primo.uid)
    fuori: list[Message] = []
    for m in messages:
        if m is primo:
            fuori.append(unito)
        elif m.role == "system":
            continue
        else:
            fuori.append(m)
    return fuori


def _system_non_in_testa(e: "ProviderError") -> bool:
    """Il 400 di chi vuole un solo messaggio di sistema, in testa."""
    if getattr(e, "status", 0) != 400:
        return False
    testo = str(e).lower()
    return "system" in testo and ("beginning" in testo or "at the start" in testo)


def _blocco_immagine(url: str) -> dict[str, Any] | None:
    """Una data URL diventa un blocco immagine Anthropic. None se non si puo'.

    Anthropic vuole `{"type": "image", "source": {"type": "base64",
    "media_type": ..., "data": ...}}`; gli allegati e gli screenshot
    arrivano come `data:image/png;base64,....`. La traduzione e' meccanica,
    ma se il prefisso non e' quello si scarta invece di mandare un blocco
    a meta': un'immagine troncata viene rifiutata con un errore che sembra
    di rete.
    """
    if not isinstance(url, str) or not url.startswith("data:"):
        return None
    try:
        head, b64 = url.split(",", 1)
        media = (head.split(";")[0].split(":")[1] if ";" in head
                 else head.split(":")[1])
    except (ValueError, IndexError):
        return None
    if not b64 or not media:
        return None
    return {"type": "image",
            "source": {"type": "base64", "media_type": media, "data": b64}}


def _retry_after(corpo: str, headers=None) -> float:
    """Quanti secondi chiede il server di aspettare. Zero se non lo dice.

    OpenRouter scrive la richiesta in due modi: l'header
    `Retry-After` e, dentro il corpo, frasi come "Please try again in
    8.13s". Li leggevamo entrambi senza usarne nessuno, e il backoff
    di mezzo secondo faceva quattro tentativi dentro la finestra che
    il provider aveva chiesto di lasciare stare.

    Si guardano entrambi perche' non tutti i gateway mandano l'header,
    e alcuni non scrivono niente. Zero significa "non lo ha detto" e il
    chiamante usa il suo backoff: nessun numero inventato.
    """
    try:
        if headers is not None:
            v = headers.get("Retry-After") or headers.get("retry-after")
            if v:
                return max(0.0, min(float(str(v).strip()), 300.0))
    except (TypeError, ValueError, AttributeError):
        pass
    m = re.search(r"try again in\s+([\d.]+)\s*s", corpo or "", re.I)
    if m:
        try:
            return max(0.0, min(float(m.group(1)), 300.0))
        except ValueError:
            pass
    m = re.search(r"retry[_ ]after[^\d]{0,12}(\d+)", corpo or "", re.I)
    if m:
        try:
            return max(0.0, min(float(m.group(1)), 300.0))
        except ValueError:
            pass
    return 0.0



class OpenAICompatAdapter:
    """Adapter per qualunque endpoint che parli la chat-completions di OpenAI.

    Copre la maggior parte dei provider che ci serviranno. La normalizzazione
    che facciamo qui è minima ma sufficiente: prendiamo `tool_calls` e
    ricostruiamo `ToolCall`, tollerando i provider che mandano campi extra.

    User-Agent. Non è un dettaglio: alcuni modelli gratuiti su OpenRouter
    sono rifiutati con 403 se il client non si dichiara un agente. Il
    messaggio è esplicito — "only available on agentic harnesses" — ma
    nel benchmark arrivava come 403 generico, e un modello che funziona
    perfettamente nella chat segnava 0.00 su ogni task. Dichiararsi è
    anche la cosa giusta da fare: siamo un agente.
    """

    UA = "Orchestra/0.2 (agentic CLI; +https://github.com/local/orchestra)"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        name: str = "openai-compat",
        timeout: int = 120,
        extra_headers: dict[str, str] | None = None,
        refresh_key: Callable[[], str | None] | None = None,
        residenza_ue: bool = False,
        residenza_env: dict[str, str] | None = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.extra_headers = extra_headers or {}
        # Chiave di scorta: su 401 la si prova una volta prima di
        # arrendersi (token Nous scaduto a server acceso, vedi sotto).
        self.refresh_key = refresh_key
        # In modalita' UE l'adapter rifiuta i provider non ammessi; per
        # OpenRouter vincola anche il routing, Mistral e i locali no.
        self.residenza_ue = bool(residenza_ue)
        self.residenza_env = residenza_env if residenza_env is not None else {}
        # Alcuni motori (Colibri con Qwen3, llama.cpp) vogliono UN solo
        # messaggio di sistema, in testa: al primo 400 "System message
        # must be at the beginning" si fondono e si ricorda per il resto
        # della sessione, invece di sbattere ogni turno.
        self.system_unico = False

    def _messaggi_api(self, messages: list[Message]) -> list[dict[str, Any]]:
        if self.system_unico:
            messages = _unisci_system(messages)
        return [m.to_api() for m in messages]

    def _ripara_system(self, e: ProviderError) -> bool:
        """True se il 400 e' quello dei system in testa e si puo' ritentare."""
        if self.system_unico or not _system_non_in_testa(e):
            return False
        self.system_unico = True
        return True

    def imposta_residenza_ue(self, attiva: bool,
                             env: dict[str, str] | None = None) -> None:
        """Aggiorna l'adapter vivo senza ricostruire la sessione."""
        self.residenza_ue = bool(attiva)
        if env is not None:
            self.residenza_env = env
            # Il livello in-region cambia il dominio di OpenRouter: l'adapter
            # vivo deve seguirlo subito, non solo dopo un riavvio.
            if self.name == "openrouter":
                self.base_url = base_url_for("openrouter", env).rstrip("/")

    def _blocco_provider_ue(self) -> dict[str, Any] | None:
        """Blocco `provider` da mandare a OpenRouter, o errore prima della POST."""
        if not self.residenza_ue:
            return None
        if not residenza.provider_ammesso(self.name):
            raise ProviderError(
                f"{self.name}: modalità endpoint UE attiva: provider non "
                "ammesso. Usa OpenRouter, Mistral o un motore locale, "
                "oppure disattivala in Opzioni → Modello."
            )
        if self.name != "openrouter":
            return None
        try:
            return residenza.payload_provider(self.model, self.residenza_env)
        except residenza.ResidenzaErrore as e:
            raise ProviderError(f"{self.name}: residenza UE: {e}") from e

    def _chiave_fresca(self) -> bool:
        """Chiede una chiave nuova e la installa. True se e' cambiata.

        Solo per provider con rinnovo (Nous): gli altri non passano
        refresh_key e qui non si fa niente. Non solleva mai: se il
        rinnovo fallisce, il chiamante segnala il 401 originale.
        """
        if self.refresh_key is None:
            return False
        try:
            nuova = self.refresh_key()
        except Exception:
            return False
        if nuova and nuova != self.api_key:
            self.api_key = nuova
            return True
        return False

    # -- trasporto ---------------------------------------------------------

    def _post(self, path: str, payload: dict[str, Any],
              _retry: bool = True) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": self.extra_headers.pop("User-Agent", self.UA),
            **self.extra_headers,
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8")[:500]
            except Exception:
                pass
            # 401 con rinnovo: il token e' scaduto mentre il server era
            # acceso (l'adapter nasce col token di allora). Una sola
            # seconda chance con la chiave fresca, poi l'errore vero.
            if e.code == 401 and _retry and self._chiave_fresca():
                return self._post(path, payload, _retry=False)
            # "only available on agentic harnesses": il provider riserva il
            # modello a un elenco chiuso di client. Non e' un errore da
            # ritentare e non dice niente sulla qualita' del modello, quindi
            # lo marchiamo a parte (vedi ProviderError.unusable).
            harness_locked = "agentic harnesses" in (detail or "").lower()
            # quanto aspettare: l'header e la frase dentro il corpo. Su
            # un 429 il provider scrive "try again in 8.13s" e noi
            # ripartivamo dopo mezzo secondo — quattro tentativi dentro
            # la sua finestra, e poi un rate limit finiva nel
            # benchmark come un modello scarso.
            attesa = _retry_after(
                detail or "",
                getattr(e, "headers", None))
            raise ProviderError(
                f"{self.name}: HTTP {e.code}, {detail or e.reason}",
                retryable=e.code in RETRYABLE_STATUS,
                status=e.code,
                unusable=harness_locked,
                retry_after=attesa,
            ) from e
        except urllib.error.URLError as e:
            # errori di rete: quasi sempre transitori
            raise ProviderError(
                f"{self.name}: errore di rete, {e.reason}", retryable=True
            ) from e

        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            raise ProviderError(f"{self.name}: risposta non-JSON: {raw[:200]}") from e

    # -- API pubblica ------------------------------------------------------

    def chat(
            self,
            messages: list[Message],
            tools: list[dict[str, Any]] | None = None,
            *,
            temperature: float = 0.7,
            max_tokens: int = 4096,
            stop: list[str] | None = None,
            reasoning_level: str | None = None,
        ) -> LLMResponse:
            payload: dict[str, Any] = {
                "model": self.model,
                "messages": self._messaggi_api(messages),
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            # Provider-specific reasoning payload (no-op if unsupported)
            reasoning_payload = build_reasoning_payload(self.name, self.model, reasoning_level)
            if reasoning_payload:
                payload.update(reasoning_payload)
            # Qwen thinking: senza `preserve_thinking` il modello scarta
            # il ragionamento ai turni successivi e i tool call degrado.
            payload.update(build_preserve_payload(self.model))
            if tools:
                payload["tools"] = tools
                payload["tool_choice"] = "auto"
            if stop:
                payload["stop"] = stop
            blocco_ue = self._blocco_provider_ue()
            if blocco_ue:
                payload["provider"] = blocco_ue

            try:
                data = self._post("/chat/completions", payload)
            except ProviderError as e:
                if not self._ripara_system(e):
                    raise
                payload["messages"] = self._messaggi_api(messages)
                data = self._post("/chat/completions", payload)
            return self._normalize(data)

    def chat_stream(
            self,
            messages: list[Message],
            tools: list[dict[str, Any]] | None = None,
            *,
            temperature: float = 0.7,
            max_tokens: int = 4096,
            stop: list[str] | None = None,
            reasoning_level: str | None = None,
            on_event=None,
    ) -> LLMResponse:
        """Come `chat`, ma i pezzi arrivano man mano che il modello li scrive.

        Metodo SEPARATO, e non un flag su `chat`: l'agent loop, il
        benchmark e la delega ragionano su `LLMResponse` completo — token
        totali, durata, `finish_reason`. Aggiungere lo streaming lì
        significava toccare tutti quelli, e un rialzo di costo in cambio
        di niente.

        Qui serve una cosa sola: mostrare il ragionamento mentre accade.
        Verificato su un modello gratuito con `reasoning: high` — 328
        chunk, 2044 caratteri, tutti prima del primo carattere di
        contenuto. È quel vuoto che l'utente guardava senza sapere se
        fosse rotto.

        `on_event(kind, data)` riceve `ragionamento` e `contenuto`. Se
        manca, lo streaming degrada a `chat` con una richiesta in blocco.
        """
        def emetti(kind: str, data: dict) -> None:
            if on_event is None:
                return
            try:
                on_event(kind, data)
            except Exception:
                # La UI non deve poter far cadere una risposta già pagata.
                pass

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._messaggi_api(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        # Con lo streaming si chiedono anche gli usage: senza, i token
        # totali non arrivano nei chunk e il budget di spesa non li vede.
        payload["stream_options"] = {"include_usage": True}
        reasoning_payload = build_reasoning_payload(self.name, self.model,
                                                    reasoning_level)
        if reasoning_payload:
            payload.update(reasoning_payload)
        # Qwen thinking: senza `preserve_thinking` il modello scarta il
        # ragionamento ai turni successivi e i tool call degrado.
        payload.update(build_preserve_payload(self.model))
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if stop:
            payload["stop"] = stop
        blocco_ue = self._blocco_provider_ue()
        if blocco_ue:
            payload["provider"] = blocco_ue

        # Se il provider rifiuta lo streaming si torna al blocco: la
        # risposta giusta conta più del modo in cui arriva.
        def chiama() -> LLMResponse:
            try:
                return self._post_stream("/chat/completions", payload, emetti)
            except _StreamNonSupportato:
                payload.pop("stream", None)
                payload.pop("stream_options", None)
                data = self._post("/chat/completions", payload)
                risposta = self._normalize(data)
                if risposta.reasoning:
                    emetti("ragionamento", {"testo": risposta.reasoning})
                if risposta.content:
                    emetti("contenuto", {"testo": risposta.content})
                return risposta

        try:
            return chiama()
        except ProviderError as e:
            # Il 400 dei system in testa (Colibri + Qwen3): si fondono in
            # uno e si rimanda, invece di lasciare il turno a meta'.
            if not self._ripara_system(e):
                raise
            payload["messages"] = self._messaggi_api(messages)
            return chiama()

    def _post_stream(self, path: str, payload: dict[str, Any],
                     emetti, _retry: bool = True) -> LLMResponse:
        """Fa la chiamata in streaming e ricompone la risposta.

        I chunk arrivano come `data: {...}` e finiscono con `data: [DONE]`.
        I tool call arrivano a pezzi, per indice: vanno accumulati e non
        presi uno per uno, o una chiamata con tre argomenti diventa tre
        chiamate con un argomento ciascuna.
        """
        import urllib.request
        url = self.base_url.rstrip("/") + path
        corpo = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        headers.update(self.extra_headers)
        req = urllib.request.Request(url, data=corpo, headers=headers,
                                     method="POST")
        try:
            resp = urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8")[:500]
            except Exception:
                pass
            # Un 400 che parla di `stream` vuol dire "non lo faccio": si
            # torna al blocco invece di morire su una capacità che il
            # provider non ha.
            if e.code == 400 and "stream" in (detail or "").lower():
                raise _StreamNonSupportato(detail)
            # Come in _post: un 401 puo' essere il token scaduto a server
            # acceso. Nessun chunk e' ancora partito, quindi si puo'
            # riaprire lo stream da capo con la chiave fresca, una volta.
            if e.code == 401 and _retry and self._chiave_fresca():
                return self._post_stream(path, payload, emetti, _retry=False)
            raise ProviderError(
                f"{self.name}: HTTP {e.code}, {detail or e.reason}",
                retryable=e.code in RETRYABLE_STATUS,
                status=e.code,
                retry_after=_retry_after(detail or "", getattr(e, "headers", None)),
            )

        contenuto: list[str] = []
        ragionamento: list[str] = []
        tool_per_indice: dict[int, dict[str, Any]] = {}
        modello = payload.get("model", "")
        finish = ""
        uso: dict[str, Any] = {}

        with resp:
            grezzo = resp.readline()
            while grezzo:
                riga = grezzo.decode("utf-8", "replace").strip()
                grezzo = resp.readline()
                if not riga or not riga.startswith("data:"):
                    continue
                dati = riga[5:].strip()
                if dati == "[DONE]":
                    break
                try:
                    d = json.loads(dati)
                except Exception:
                    continue
                if d.get("error"):
                    msg = d["error"]
                    if isinstance(msg, dict):
                        msg = msg.get("message") or json.dumps(msg)[:300]
                    raise ProviderError(f"{self.name}: {msg}", retryable=True)
                if d.get("model"):
                    modello = d["model"]
                if d.get("usage"):
                    uso = d["usage"]
                scelte = d.get("choices") or []
                if not scelte:
                    continue
                delta = scelte[0].get("delta") or {}
                # Il ragionamento arriva in `reasoning` (OpenRouter), in
                # `reasoning_content` (Reflection/DeepSeek) oppure in
                # `reasoning_details` (altri gateway): si guardano tutti, o
                # su metà dei provider il vuoto resta.
                pezzo = delta.get("reasoning") or delta.get("reasoning_content")
                if not pezzo:
                    dettagli = delta.get("reasoning_details")
                    if isinstance(dettagli, list):
                        pezzo = "".join(
                            str(x.get("text") or x.get("summary") or "")
                            for x in dettagli if isinstance(x, dict))
                if pezzo:
                    ragionamento.append(pezzo)
                    emetti("ragionamento", {"testo": pezzo})
                testo = delta.get("content")
                if testo:
                    contenuto.append(testo)
                    emetti("contenuto", {"testo": testo})
                for tc in (delta.get("tool_calls") or []):
                    i = tc.get("index", 0)
                    acc = tool_per_indice.setdefault(
                        i, {"id": "", "name": "", "arguments": ""})
                    if tc.get("id"):
                        acc["id"] = tc["id"]
                    fun = tc.get("function") or {}
                    if fun.get("name"):
                        acc["name"] += fun["name"]
                    if fun.get("arguments"):
                        acc["arguments"] += fun["arguments"]
                if scelte[0].get("finish_reason"):
                    finish = scelte[0]["finish_reason"]

        tool_calls = []
        for i in sorted(tool_per_indice):
            t = tool_per_indice[i]
            if t["name"]:
                tool_calls.append(ToolCall(
                    id=t["id"] or f"call_{i}",
                    name=t["name"],
                    arguments=t["arguments"] or "{}",
                ))

        return LLMResponse(
            content="".join(contenuto),
            tool_calls=tool_calls,
            model=modello,
            prompt_tokens=int(uso.get("prompt_tokens") or 0),
            completion_tokens=int(uso.get("completion_tokens") or 0),
            finish_reason=finish,
            reasoning="".join(ragionamento),
            raw={"streamed": True},
        )

    def _normalize(self, data: dict[str, Any]) -> LLMResponse:
        # Gatekeeper: alcuni gateway (OpenRouter incluso) rispondono HTTP 200
        # e nascondono l'errore dentro il corpo JSON, es.
        #   {"error": {"message": "Provider returned an empty response",
        #              "code": 502, ...}}
        # Senza questo controllo il fallimento si presenta come "nessuna
        # choice" e il retry non scatta, perché non è un errore di rete.
        # In produzione è la differenza fra recuperare da solo e no.
        err = data.get("error")
        if err:
            if isinstance(err, str):
                msg, code = err, 0
            else:
                msg = err.get("message") or json.dumps(err)[:300]
                code = err.get("code") or 0
            # 502/503/429 del provider sono transitori anche se HTTP era 200
            transient = code in (408, 409, 425, 429, 500, 502, 503, 504, 529)
            raise ProviderError(
                f"{self.name}: errore nel corpo della risposta "
                f"(code={code or 'n/a'}): {msg}",
                retryable=transient,
                status=int(code) if isinstance(code, int) else 0,
                # 403 "only available on agentic harnesses" NON e' un errore
                # nostro: quel modello e' riservato a un elenco chiuso di
                # client. Segnalarlo permette al benchmark di escluderlo
                # invece di segnare 0.00 e farlo sembrare un modello scarso.
                unusable="only available on agentic harnesses" in str(msg).lower(),
            )

        choices = data.get("choices") or []
        if not choices:
            raise ProviderError(
                f"{self.name}: nessuna choice nella risposta, "
                f"{json.dumps(data)[:300]}"
            )
        ch = choices[0]
        msg = ch.get("message") or {}

        calls: list[ToolCall] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            name = fn.get("name")
            if not name:
                continue
            calls.append(
                ToolCall(
                    id=tc.get("id") or new_id(),
                    name=name,
                    arguments=fn.get("arguments") or "{}",
                )
            )

        usage = data.get("usage") or {}
        # Il ragionamento: `reasoning` (OpenRouter), `reasoning_content`
        # (Reflection/DeepSeek/altri) oppure `reasoning_details` (gateway
        # che lo mandano come lista). Non si puo' fidarsi del primo solo:
        # su Beam 1.0 arriva `reasoning_content` e senza leggerlo il campo
        # resta vuoto, e i turni successivi non hanno piu' il ragionamento
        # da rimandare.
        ragionamento = msg.get("reasoning") or msg.get("reasoning_content") or ""
        if not ragionamento:
            dettagli = msg.get("reasoning_details")
            if isinstance(dettagli, list):
                ragionamento = "".join(
                    str(x.get("text") or x.get("summary") or "")
                    for x in dettagli if isinstance(x, dict))
        return LLMResponse(
            content=msg.get("content") or "",
            tool_calls=calls,
            model=data.get("model") or self.model,
            prompt_tokens=usage.get("prompt_tokens") or 0,
            completion_tokens=usage.get("completion_tokens") or 0,
            finish_reason=ch.get("finish_reason") or "",
            reasoning=ragionamento,
            raw=data,
        )

    def list_models(self) -> list[str]:
        """Elenco modeli, se il provider lo espone. Utile per il discovery."""
        return [m.get("id", "") for m in self._list_models_raw() if m.get("id")]

    def _list_models_raw(self) -> list[dict[str, Any]]:
        """JSON grezzo di /models: prezzi, contesto, parametri supportati.

        `list_models` tiene solo gli id, ma il catalogo ha bisogno del
        resto per stimare i costi e filtrare chi supporta i tool.

        Il timeout e' corto e non e' quello della chat. Questa chiamata
        parte anche senza che l'utente l'abbia chiesta — per esempio
        mentre si compone la frase di un rifiuto "questo modello non
        legge le immagini" — e con i 30 secondi di prima un servizio
        lento riusciva a tenere ferma la risposta per mezzo minuto. Un
        elenco di modelli e' un GET piccolo: dieci secondi sono gia'
        generosi, e se non risponde si dice "non lo so" invece di
        aspettare.
        """
        if self.residenza_ue and not residenza.provider_ammesso(self.name):
            raise ProviderError(
                f"{self.name}: modalità endpoint UE attiva: provider non "
                "ammesso. Usa OpenRouter, Mistral o un motore locale, "
                "oppure disattivala in Opzioni → Modello."
            )
        usa_ue = self.residenza_ue and self.name == "openrouter"
        # Sul dominio in-region (`eu.openrouter.ai`) l'elenco e' gia' filtrato
        # per regione; il parametro `region` serve sul dominio globale.
        region_query = (usa_ue and not residenza.in_region(self.residenza_env))
        url = f"{self.base_url}/models" + ("?region=eu" if region_query else "")
        try:
            r = urllib.request.Request(
                url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "User-Agent": "Mozilla/5.0 (compatible; orchestra/0.1)",
                },
            )
            with urllib.request.urlopen(r, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            out = data.get("data")
            out = out if isinstance(out, list) else []
        except Exception as e:
            if usa_ue:
                raise ProviderError(
                    f"{self.name}: residenza UE: impossibile leggere "
                    f"l'elenco modelli: {e}"
                ) from e
            return []
        if usa_ue:
            try:
                out = residenza.filtra_modelli(out, self.residenza_env)
            except residenza.ResidenzaErrore as e:
                raise ProviderError(f"{self.name}: residenza UE: {e}") from e
        return out


class AnthropicAdapter:
    """Adapter nativo per l'API Messages di Anthropic.

    Differenza fondamentale rispetto all'OpenAI-compat: i tool vengono
    mandati in un formato proprio (`input_schema` invece di
    `function.parameters`), il system prompt va nel campo top-level e non
    dentro i messaggi, e le risposte separano `text` blocks da `tool_use`
    blocks dentro l'array `content`.

    Non implementiamo lo streaming: `chat_stream` resta assente e l'agent
    cade su `chat`, che è il caso corretto per i provider-memo (reasoning)
    non è disponibile qui.
    """

    UA = "Orchestra/0.2 (agentic CLI; +https://github.com/local/orchestra)"

    def __init__(self, *, base_url: str, api_key: str, model: str,
                timeout: int = 120, extra_headers: dict[str, str] | None = None) -> None:
        self.name = "anthropic"
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.extra_headers = extra_headers or {}
        self.residenza_ue = False

    def imposta_residenza_ue(self, attiva: bool,
                             env: dict[str, str] | None = None) -> None:
        """Aggiorna l'adapter vivo senza ricostruire la sessione."""
        self.residenza_ue = bool(attiva)

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}/messages"
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": self.UA,
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        }
        headers.update(self.extra_headers)
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8")[:500]
            except Exception:
                pass
            raise ProviderError(
                f"anthropic: HTTP {e.code}, {detail or e.reason}",
                retryable=e.code in RETRYABLE_STATUS,
                status=e.code,
            ) from e
        except urllib.error.URLError as e:
            raise ProviderError(f"anthropic: errore di rete, {e.reason}",
                               retryable=True) from e
        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            raise ProviderError(f"anthropic: risposta non-JSON: {raw[:200]}") from e

    def _convert_messages(self, messages: list[Message]):
        system: list[str] = []
        out: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                if m.content:
                    system.append(m.content)
                continue
            if m.role == "assistant":
                content: list[dict[str, Any]] = []
                if m.content:
                    content.append({"type": "text", "text": m.content})
                for tc in m.tool_calls:
                    try:
                        inp = json.loads(tc.arguments or "{}")
                    except json.JSONDecodeError:
                        inp = {"_raw": tc.arguments}
                    if not isinstance(inp, dict):
                        inp = {"_raw": inp}
                    content.append({"type": "tool_use",
                                   "id": tc.id, "name": tc.name, "input": inp})
                if not content:
                    content.append({"type": "text", "text": ""})
                out.append({"role": "assistant", "content": content})
            elif m.role == "tool":
                # Un risultato di tool puo' portare un'immagine (uno
                # screenshot letto con screenshot_view). In formato
                # OpenAI `Message.to_api` la attacca; qui no, e senza
                # questa riga il modello Anthropic riceve il percorso e
                # non vede nulla — lo strumento esiste ma e' muto.
                imgs = [
                    _blocco_immagine(url) for url in (getattr(m, "images", []) or [])
                    if isinstance(url, str) and url.startswith("data:")
                ]
                if imgs:
                    contenuto: list[dict[str, Any]] = imgs
                    if m.content:
                        # il testo va DOPO le immagini: e' la
                        # conferma di cio' che si sta vedendo
                        contenuto.append({"type": "text", "text": m.content})
                    out.append({"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": m.tool_call_id,
                         "content": contenuto}]})
                else:
                    out.append({"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": m.tool_call_id,
                         "content": m.content}]})
            else:
                content = []
                if m.content:
                    content.append({"type": "text", "text": m.content})
                # immagini data URL -> base64 source
                for url in getattr(m, "images", []) or []:
                    blocco = _blocco_immagine(url)
                    if blocco is not None:
                        content.append(blocco)
                if not content:
                    content.append({"type": "text", "text": ""})
                out.append({"role": "user", "content": content})
        # Lista, non stringa: il primo blocco e' il prefisso stabile e
        # va marcato per la cache da solo; il secondo (skill, istruzioni
        # del progetto) cambia con l'ultimo messaggio e non deve
        # invalidare il primo.
        return ([s.strip() for s in system if s.strip()], out)

    def _convert_tools(self, tools):
        out = []
        for t in tools or []:
            f = t.get("function", t) if isinstance(t, dict) else t
            if not isinstance(f, dict):
                continue
            out.append({
                "name": f["name"],
                "description": f.get("description", ""),
                "input_schema": f.get("parameters", {"type": "object"}),
            })
        # Anthropic non ha caching automatico: un prefisso si riusa solo
        # se lo si marca. I tool non cambiano da un turno all'altro e sono
        # la parte piu' grande del prompt iniziale, quindi il punto di
        # cache va sull'ultimo. La prima scrittura costa 1.25x, le
        # letture 0.1x: conviene quando la conversazione continua, che e'
        # il caso normale di un agente; una singola domanda paga un 25%
        # in piu' su quella parte. La misura vera va fatta con una chiave,
        # non dedotta da qui.
        if out:
            out[-1]["cache_control"] = {"type": "ephemeral"}
        return out

    @staticmethod
    def _marca_coda(converted: list[dict[str, Any]]) -> None:
        """Marca l'ultimo blocco dell'ultimo messaggio.

        Dentro un turno l'agente fa piu' giri: il prefisso di system e
        tool e' gia' in cache, ma senza questo ogni giro ripaga anche
        tutta la conversazione (letture di file, output dei test). Con
        la coda marcata il giro successivo la legge a 0.1x e scrive solo
        quello che ha aggiunto.
        """
        if not converted:
            return
        content = converted[-1].get("content")
        if isinstance(content, list) and content:
            ultimo = content[-1]
            if isinstance(ultimo, dict):
                ultimo["cache_control"] = {"type": "ephemeral"}

    @staticmethod
    def _system_blocks(parti: list[str]) -> list[dict[str, Any]]:
        """I blocchi di system, con la cache solo sul prefisso stabile.

        Anthropic mette in cache il prefisso fino a ogni `cache_control`.
        Marcando solo il primo blocco, il secondo (skill e istruzioni del
        progetto, che cambiano con l'ultimo messaggio) resta fuori dalla
        cache e cambiarlo non invalida regole e memoria.
        """
        blocchi = []
        for i, testo in enumerate(parti):
            blocco: dict[str, Any] = {"type": "text", "text": testo}
            if i == 0:
                blocco["cache_control"] = {"type": "ephemeral"}
            blocchi.append(blocco)
        return blocchi

    def chat(self, messages, tools=None, *, temperature=0.7, max_tokens=4096,
             stop=None, reasoning_level=None) -> LLMResponse:
        if self.residenza_ue:
            raise ProviderError(
                "anthropic: modalità endpoint UE attiva: provider non ammesso. "
                "Usa OpenRouter, Mistral o un motore locale, oppure "
                "disattivala in Opzioni → Modello."
            )
        system, converted = self._convert_messages(messages)
        self._marca_coda(converted)
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": converted,
            "temperature": temperature,
        }
        if system:
            payload["system"] = self._system_blocks(system)
        converted_tools = self._convert_tools(tools) if tools else []
        if converted_tools:
            payload["tools"] = converted_tools
        try:
            data = self._post(payload)
        except Exception:
            raise

        blocks = data.get("content") or []
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for b in blocks:
            if not isinstance(b, dict):
                continue
            bt = b.get("type")
            if bt == "text":
                text_parts.append(b.get("text") or "")
            elif bt == "tool_use":
                calls.append(ToolCall(
                    id=b.get("id") or new_id(),
                    name=b.get("name") or "",
                    arguments=json.dumps(b.get("input") or {}),
                ))
        usage = data.get("usage") or {}
        return LLMResponse(
            content="".join(text_parts),
            tool_calls=calls,
            model=data.get("model") or self.model,
            prompt_tokens=usage.get("input_tokens") or 0,
            completion_tokens=usage.get("output_tokens") or 0,
            finish_reason=data.get("stop_reason") or "",
            raw=data,
        )

    def list_models(self) -> list[str]:
        return []


# --------------------------------------------------------------------------
# Configurazione provider da .env
# --------------------------------------------------------------------------

# name -> (base_url, env var della chiave, modello di default)
#
# Una env var CHIAVE VUOTA significa "questo provider non vuole una
# chiave". E' il caso dei modelli locali: Ollama, LM Studio, llama.cpp,
# vLLM espongono tutti un'API OpenAI-compatible su localhost e chiedono
# nessuna autenticazione. Senza questo, l'unico modo di usarli sarebbe
# inventare una chiave finta — e la chiave finta in un prodotto e' una
# bug che aspetta di essere scoperta da un cliente.
#
# I modelli locali sono l'unica risposta vera alla domanda "gratis senza
# API key": il free tier dei provider cloud funziona, ma chiede un
# account, e un account non e' gratis per tutti. Un modello sul proprio
# computer non chiede nulla, non ha limiti di rate e funziona offline.
KNOWN_PROVIDERS: dict[str, tuple[str, str, str]] = {
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", ""),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", ""),
    "nvidia": ("https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY", ""),
    "together": ("https://api.together.xyz/v1", "TOGETHER_API_KEY", ""),
    "cerebras": ("https://api.cerebras.ai/v1", "CEREBRAS_API_KEY", ""),
    # Hugging Face: l'Inference API e' OpenAI-compatible e il free tier
    # con token e' il piu' generoso in numero di richieste fra i
    # provider che accettano una carta. Funziona anche senza account
    # con crediti, quindi resta raggiungibile quando gli altri no.
    "huggingface": ("https://router.huggingface.co/v1", "HF_TOKEN", ""),
    # Google AI Studio: Gemini su un endpoint OpenAI-compatible.
    # Non confonderlo con Vertex AI, che e' un'altra cosa e ha bisogno
    # di un progetto GCP. Qui si parla solo di aistudio.
    "google": ("https://generativelanguage.googleapis.com/v1beta/openai",
               "GEMINI_API_KEY", "gemini-2.0-flash"),
    "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY", ""),
    "anthropic": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "claude-3-5-sonnet-latest"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-4o-mini"),
    # Nous Research: accesso diretto all'inference API tramite il
    # device code OAuth Nous (JWT), oppure NOUS_API_KEY.
    "nous": ("https://inference-api.nousresearch.com/v1", "NOUS_API_KEY", ""),
    # Z.ai (Zhipu): GLM su un endpoint OpenAI-compatibile. Le versioni
    # Flash sono gratis con limiti; le altre si pagano a token.
    "zai": ("https://api.z.ai/api/paas/v4", "ZAI_API_KEY", "glm-5.3-flash"),
    # Cohere: API compatibile OpenAI. La chiave di prova non scade e da'
    # 1.000 richieste al mese (20 al minuto), per prototipi.
    "cohere": ("https://api.cohere.ai/compatibility/v1", "COHERE_API_KEY",
               "command-a-03-2025"),
    # Alibaba Model Studio (DashScope): Qwen e altri, endpoint
    # OpenAI-compatibile di Singapore. Circa 1M di token gratis per
    # modello per i primi 90 giorni.
    "alibaba": ("https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                "DASHSCOPE_API_KEY", "qwen-plus"),
    # --- locali, senza chiave ---
    "ollama": ("http://127.0.0.1:11434/v1", "", "llama3.2"),
    "lmstudio": ("http://127.0.0.1:1234/v1", "", "local-model"),
    # Colibri: motore in C per modelli MoE grandi (esperti hot su GPU,
    # warm in RAM, cold streamati da NVMe). `coli serve` espone un'API
    # OpenAI-compatibile su 127.0.0.1:8000, senza chiave: COLI_API_KEY
    # serve solo se lo si espone oltre localhost. Il model-id di default
    # di `coli serve` e' qwen3.6. Non ha /embeddings.
    "colibri": ("http://127.0.0.1:8000/v1", "", "qwen3.6"),
}

# Provider che non chiedono autenticazione: la chiave vuota e' corretta,
# non un errore di configurazione.
NO_KEY_PROVIDERS: frozenset[str] = frozenset(
    name for name, (_, key_env, _) in KNOWN_PROVIDERS.items() if not key_env
)


# I motori locali (Colibri, Ollama, LM Studio) leggono il prompt PRIMA di
# mandare il primo byte: con i modelli grandi su disco ci vogliono minuti,
# non secondi. Il timeout di 120s pensato per i servizi cloud chiude la
# connessione a meta' prefill, il motore annulla il lavoro ("the client
# left while the engine was reading the prompt") e la chat resta in lettura
# perenne fino al fallimento. Visto dal vivo con Colibri e Inkling-2-Mini:
# 5.950 token di prompt, prefill oltre i 120s.
TIMEOUT_LOCALE = 900


def timeout_per_provider(name: str, env: dict[str, str] | None = None) -> int:
    """Il timeout di lettura del socket per questo provider, in secondi.

    I motori locali hanno un prefill lento e prendono TIMEOUT_LOCALE;
    gli altri restano ai 120s del default. ORCHESTRA_TIMEOUT_LOCALE
    sovrascrive il valore dei locali.
    """
    env = env if env is not None else os.environ
    if name not in NO_KEY_PROVIDERS:
        return 120
    grezzo = str(env.get("ORCHESTRA_TIMEOUT_LOCALE") or "").strip()
    if grezzo:
        try:
            return max(1, int(grezzo))
        except ValueError:
            pass
    return TIMEOUT_LOCALE


def base_url_for(name: str, env: dict[str, str] | None = None) -> str:
    env = env if env is not None else os.environ
    if name == "nous":
        _, base = nous_auth.get_nous_credentials(env)
        if base:
            return base.rstrip("/")
        override = str(env.get("ORCHESTRA_NOUS_URL") or env.get("NOUS_INFERENCE_BASE_URL") or "").strip()
        return (override or "https://inference-api.nousresearch.com/v1").rstrip("/")
    if name not in KNOWN_PROVIDERS:
        raise KeyError(f"provider sconosciuto: {name}")
    default = KNOWN_PROVIDERS[name][0]
    if name == "openrouter" and residenza.in_region(env):
        # Livello 2: dominio in-region europeo (piano Business o Enterprise).
        default = "https://eu.openrouter.ai/api/v1"
    override = str(env.get(f"ORCHESTRA_{name.upper()}_URL") or "").strip()
    return (override or default).rstrip("/")


def local_models(name: str, env: dict[str, str] | None = None,
                 timeout: float = 3.0) -> list[dict[str, Any]]:
    """Elenco dei modelli gia' scaricati su un motore locale.

    Non solleva: se il motore non e' in ascolto torna una lista vuota, e
    il chiamante può dire "nessun modello locale" invece di crashare.
    """
    import json as _json
    import urllib.request as _req

    base = base_url_for(name, env).rstrip("/")
    url = base + "/models"
    req = _req.Request(url, headers={"Accept": "application/json"})
    try:
        with _req.urlopen(req, timeout=timeout) as r:
            dati = _json.loads(r.read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        return []
    out = []
    for m in (dati.get("data") or []):
        mid = m.get("id")
        if mid:
            out.append({"id": mid, "free": True, "context": 0,
                        "prompt_price": 0.0, "scores": {}})
    return sorted(out, key=lambda m: m["id"])


def local_models_multi(names: list[str], env: dict[str, str] | None = None,
                       timeout: float = 1.5) -> dict[str, list[dict[str, Any]]]:
    """Interroga piu' motori locali IN PARALLELA.

    In sequenza, due motori assenti costano 2 timeout: il pannello Opzioni
    impiegava tre secondi ad aprirsi, e sembrava rotto. Un timeout qui e'
    un'attesa, non un errore: se non arriva entro, quel motore non c'e' e
    va detto in un secondo momento, non bloccando la pagina.
    """
    from concurrent.futures import ThreadPoolExecutor

    if not names:
        return {}
    with ThreadPoolExecutor(max_workers=min(8, len(names))) as ex:
        risultati = list(ex.map(
            lambda n: local_models(n, env, timeout=timeout), names))
    return {n: r for n, r in zip(names, risultati)}


def load_env(path: str) -> dict[str, str]:
    """Legge un .env minimale (KEY=VALUE, # commenti, export ammesso)."""
    out: dict[str, str] = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            out[k.strip()] = v
    return out


def build_provider(
    name: str,
    *,
    model: str,
    env: dict[str, str] | None = None,
) -> Any:
    env = env if env is not None else os.environ
    modalita_ue = residenza.attiva(env)
    if modalita_ue and name in KNOWN_PROVIDERS \
            and not residenza.provider_ammesso(name):
        raise ProviderError(
            f"modalità endpoint UE attiva: il provider '{name}' non è "
            "ammesso. Usa OpenRouter, Mistral o un motore locale "
            "(Ollama, LM Studio, Colibri), oppure disattivala in Opzioni → Modello."
        )
    if name == "anthropic":
        api_key = (env.get("ANTHROPIC_API_KEY") or "").strip()
        if not api_key:
            raise ProviderError("manca la chiave ANTHROPIC_API_KEY per il provider 'anthropic'.")
        _, _, default_model = KNOWN_PROVIDERS[name]
        return AnthropicAdapter(
            base_url=base_url_for(name, env),
            api_key=api_key,
            model=model or default_model,
        )
    if name == "nous":
        token, base_url_override = nous_auth.get_nous_credentials(env)
        if not token:
            raise ProviderError(
                "nous: collegamento non disponibile. Esegui "
                "`python -m orchestra.cli auth nous` (oppure imposta NOUS_API_KEY), "
                "poi riprova."
            )
        _, _, default_model = KNOWN_PROVIDERS[name]
        return OpenAICompatAdapter(
            base_url=base_url_override or base_url_for(name, env),
            api_key=token,
            model=model or default_model,
            name=name,
            # Il token scade a server acceso: su 401 si rinnova e si
            # riprova una volta, invece di chiedere un riavvio.
            refresh_key=lambda: nous_auth.refresh_forzato(env),
        )
    if name not in KNOWN_PROVIDERS:
        raise KeyError(f"provider sconosciuto: {name}. Disponibili: {list(KNOWN_PROVIDERS)}")
    _, key_env, default_model = KNOWN_PROVIDERS[name]
    api_key = env.get(key_env, "") if key_env else ""
    # chiave vuota in un provider SENZA chiave e' normale: e' un motore
    # locale. Su un provider cloud significa configurazione mancante, e
    # li' conviene dirlo adesso invece di mandare una richiesta che
    # torna 401.
    if not api_key and name not in NO_KEY_PROVIDERS:
        raise ProviderError(
            f"manca la chiave {key_env} per il provider '{name}'. "
            f"Inseriscila dal pannello Opzioni (icona in alto) o in .env."
        )
    extra_headers = None
    if name == "openrouter":
        extra_headers = {}
        extra_headers["HTTP-Referer"] = (
            env.get("OPENROUTER_HTTP_REFERER") or
            "https://github.com/advers1ty-it/orchestra")
        extra_headers["X-OpenRouter-Title"] = (
            env.get("OPENROUTER_APP_TITLE") or "Orchestra")
        cats = env.get("OPENROUTER_CATEGORIES")
        if cats:
            extra_headers["X-OpenRouter-Categories"] = cats
    return OpenAICompatAdapter(
        base_url=base_url_for(name, env),
        api_key=api_key or "local",  # alcuni motori rifiutano un header vuoto
        model=model or default_model,
        name=name,
        timeout=timeout_per_provider(name, env),
        extra_headers=extra_headers,
        residenza_ue=modalita_ue,
        residenza_env=env,
    )

def ambiente(path: str) -> dict[str, str]:
    """Le chiavi per costruire un provider: .env + ambiente di sistema.

    Il .env riempie quello che manca; l'ambiente esplicito vince.
    Prima era il contrario — `dict(os.environ)` seguito da
    `update(load_env(...))` — e rendeva impossibile cambiare provider o
    modello dalla riga di comando senza editare il file. E' utile solo
    finche' non serve esattamente quello: e' servito a un test che
    voleva provare la delega su un provider diverso e non c'e' riuscito
    perche' il .env decideva al suo posto.

    Nota che le chiavi dei provider NON sono un caso speciale. Se
    qualcuno esporta una chiave volutamente, quella e' quella giusta:
    un .env con dentro una chiave scaduta non deve vincere su una
    chiave messa a posto per questa esecuzione.
    """
    # Primo avvio: se il .env non esiste ma c'e' l'esempio accanto, lo
    # si crea da soli. Cosi' l'installazione per i non esperti non puo'
    # restare senza file di configurazione: resta solo da riempire le
    # chiavi (dalla UI in Opzioni, o editando il file).
    if not os.path.exists(path):
        esempio = os.path.join(os.path.dirname(path), ".env.example")
        if os.path.exists(esempio):
            try:
                shutil.copy(esempio, path)
                print(f"creato {path} da .env.example: inserisci le chiavi API",
                      file=sys.stderr)
            except OSError:
                pass
    merged = dict(load_env(path))
    merged.update(os.environ)
    return merged
