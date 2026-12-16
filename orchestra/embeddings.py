"""I vettori dei fatti: lo strato semantico sopra l'indice FTS5.

Perché esiste
-------------
L'indice di memoria cerca le parole. Chi chiede "come si pubblica una
modifica?" non trova il fatto "il deploy passa da GitHub Actions",
perché `pubblicare` e `deploy` non condividono nemmeno una lettera. La
ricerca lessicale è giusta per ritrovare un termine già visto, inutile
per ritrovare un concetto.

Qui si aggiunge una rappresentazione vettoriale del testo, così la
ricerca può ordinare per vicinanza di significato invece che per
presenza di parola. Il vettore è un dato DERIVATO: si calcola dal testo
dei fatti, vive nell'indice SQLite accanto a loro e si può buttare e
rifare in qualsiasi momento. `memory.md` resta la verità.

Due implementazioni, stesso contratto
-------------------------------------
`EmbedderLocale` funziona sempre, senza rete e senza chiavi: norme
(radici delle parole), trigrammi di carattere e un piccolo thesaurus di
dominio — cioè sa che `deploy`, `rilascio` e `pubblicazione` sono lo
stesso concetto. Non è un modello linguistico: copre il vocabolario di
un assistente tecnico italiano (CI, deploy, errori, permessi, modelli,
    debug, performance, sicurezza, dati),
non il linguaggio in generale. Per questo è il default: meglio un
significato parziale che funziona offline di un significato pieno che
richiede una chiave.

`EmbedderHTTP` usa un endpoint di embeddings compatibile OpenAI
(`/embeddings`: OpenAI, Mistral, Google, Ollama, LM Studio). È il
significato vero, e si accende con due variabili d'ambiente:

    ORCHESTRA_EMBED_MODEL=text-embedding-3-small
    ORCHESTRA_EMBED_PROVIDER=openai      # default: openai
    OPENAI_API_KEY=...

Il nome dell'embedder entra nel database: se cambia il modello, i
vettori vecchi non sono confrontabili con i nuovi e vanno rifatti. Il
nome li distingue, e chi legge sa quale spazio vettoriale sta usando.

Perché non una dipendenza
-------------------------
`fastembed` o `sentence-transformers` porterebbero un modello da
centinaia di megabyte dentro un'app che oggi non ha dipendenze
obbligatorie, e i test dovrebbero scaricarlo. Il caso d'uso qui è una
memoria personale di qualche migliaio di fatti, non un motore di
ricerca: il thesaurus più i trigrammi bastano per il salto che serve —
da "parola identica" a "concetto".
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import unicodedata
import urllib.request
from array import array
from typing import Protocol

DIM = 256
# Le prime dimensioni sono riservate ai concetti, le altre al lessico.
# Non è un dettaglio: mescolati nello stesso spazio, i trigrammi di un
# testo lungo producono rumore con segno casuale che copre il segnale di
# un concetto condiviso (misurato: la domanda sulla pubblicazione dava
# coseno -0,09 al fatto sul deploy e +0,08 a uno che non c'entrava).
# Separati, il concetto è ortogonale al rumore e vince.
DIM_CONCETTO = 64
PESO_CONCETTO = 3.0
PESO_TRIGRAMMA = 0.3

# Il vocabolario del dominio. Non è un dizionario di sinonimi: sono i
# gruppi di parole che, in una memoria tecnica, vogliono dire la stessa
# cosa. Aggiungere un gruppo è l'unico modo di estendere il significato;
# una parola fuori da qui resta sé stessa, e la si trova solo se compare.
_GRUPPI: dict[str, tuple[str, ...]] = {
    "deploy": ("deploy", "deployment", "rilascio", "rilasciare", "pubblicazione",
               "pubblicare", "pubblica", "release", "distribuzione",
               "distribuire", "mettere online"),
    "ci": ("ci", "pipeline", "build", "integrazione", "runner", "workflow",
           "actions", "automazione"),
    "errore": ("errore", "fallire", "fallisce", "fallito", "fallimento",
               "guasto", "rompere", "rotto", "bug", "problema", "sbagliato",
               "eccezione", "crash"),
    "test": ("test", "suite", "verifica", "verificare", "controllo",
             "controllare", "prova", "prove", "regressione"),
    "memoria": ("memoria", "ricordo", "ricordare", "fatto", "fatti",
                "salvare", "salvato", "nota", "note"),
    "permesso": ("permesso", "permessi", "autorizzazione", "autorizzare",
                 "gate", "consenso", "consentire"),
    "file": ("file", "archivio", "documento", "cartella", "directory",
             "percorso", "path", "allegato"),
    "modello": ("modello", "modelli", "llm", "gpt", "claude", "gemini",
                "provider", "inferenza"),
    "chiave": ("chiave", "chiavi", "token", "credenziale", "credenziali",
               "segreto", "segreti", "api", "password"),
    "avvio": ("avvio", "avviare", "riavvio", "riavviare", "partenza",
              "start", "boot", "accendere"),
    "aggiornamento": ("aggiornamento", "aggiornare", "update", "versione",
                      "upgrade", "installazione"),
    "windows": ("windows", "win32", "powershell", "cmd"),
    "tempo": ("tempo", "durata", "lento", "lentezza", "veloce", "attesa",
              "timeout"),
    "costo": ("costo", "costi", "spesa", "spendere", "budget",
              "prezzo", "credito"),
    "utente": ("utente", "utenti", "persona", "persone", "account"),
    "debug": ("debug", "debugging", "debuggare", "debuggato", "breakpoint",
              "breakpoints", "ispezione", "ispezionare", "tracciamento",
              "tracciare", "logging", "stacktrace", "trace",
              "traccia"),
    "performance": ("performance", "prestazione", "prestazioni", "velocita",
                    "velocizzare", "ottimizzazione", "ottimizzare",
                    "ottimizzato", "cache", "caching", "memorizzazione",
                    "latenza", "throughput", "scalabilita", "scalare",
                    "bottleneck", "profilazione", "profilare"),
    "sicurezza": ("sicurezza", "sicuro", "sicura", "protezione",
                  "proteggere", "vulnerabilita", "vulnerabile", "attacco",
                  "minaccia", "crittografia", "crittografare", "cifrare",
                  "cifratura", "autenticazione", "autenticare",
                  "firewall", "exploit", "xss", "injection",
                  "iniezione"),
    "dati": ("dati", "dato", "database", "tabella", "tabelle", "riga",
             "righe", "colonna", "colonne", "record", "query", "indici",
             "indice", "schema", "migrazione", "migrare", "backup",
             "ripristino", "persistenza", "persistente"),
}

# Suffissi italiani più comuni, dal più lungo: servono a far cadere
# `pubblicare`, `pubblicazione` e `pubblica` sulla stessa radice. Non è
# uno stemmer vero (non conosce le eccezioni), ed è voluto: uno stemmer
# sbagliato è peggio di nessuno stemmer, un taglio di suffisso no.
_SUFFISSI = (
    "amente", "azioni", "azione", "mente", "zione", "zioni", "avano",
    "evano", "ivano", "erano", "iscono", "ando", "endo",
    "are", "ere", "ire", "ato", "ata", "ati", "ate", "ito", "ita",
    "iti", "ite", "uto", "uta", "uti", "ute", "iva", "ivo", "ivi",
    "ive", "ava", "avo", "avi", "ave", "isce", "isco", "isci",
    "iamo", "iate", "ano", "ono", "ità", "ale", "ali", "ari",
)


def _senza_accenti(testo: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", testo)
                   if unicodedata.category(c) != "Mn")


def normalizza(testo: str) -> str:
    """Minuscolo, senza accenti, solo lettere e cifre separate da spazi."""
    t = _senza_accenti((testo or "").lower())
    fuori = []
    for c in t:
        fuori.append(c if (c.isalnum() or c.isspace()) else " ")
    return " ".join("".join(fuori).split())


def radice(parola: str) -> str:
    """Taglia il primo suffisso dell'elenco che lascia almeno quattro lettere."""
    for suffisso in _SUFFISSI:
        if parola.endswith(suffisso) and len(parola) - len(suffisso) >= 4:
            return parola[: -len(suffisso)]
    return parola


# Ogni gruppo ha una dimensione FISSA, non hashata: con l'hash due
# gruppi diversi finivano nella stessa colonna (deploy e modello: 12 su
# 64), e una domanda sulla pubblicazione dava 0,50 a un fatto sui
# modelli. I gruppi sono diciannove e statici, l'hash qui non serve.
_INDICE_CONCETTO: dict[str, int] = {nome: i for i, nome in enumerate(_GRUPPI)}

# stem -> gruppo. Si costruisce una volta, all'import.
_GRUPPO_DI: dict[str, str] = {}
for _nome, _parole in _GRUPPI.items():
    for _parola in _parole:
        for _pezzo in normalizza(_parola).split():
            _GRUPPO_DI[radice(_pezzo)] = _nome


def _impronta(carattere: str, dimensioni: int) -> tuple[int, int]:
    """Indice e segno di una caratteristica, stabili tra processi.

    `hash()` di Python cambia a ogni avvio (PYTHONHASHSEED): usarlo
    significherebbe vettori diversi dopo un riavvio, cioè un indice da
    rifare a ogni avvio. blake2b è deterministico.
    """
    digest = hashlib.blake2b(carattere.encode("utf-8"), digest_size=8).digest()
    valore = int.from_bytes(digest, "big")
    return valore % dimensioni, 1 if (valore >> 63) & 1 else -1


def vettore_locale(testo: str) -> array:
    """Vettore hashato e normalizzato: il significato senza modello.

    Tre sorgenti, tre ruoli:

    - i **concetti** (thesaurus) entrano nelle prime `DIM_CONCETTO`
      dimensioni, sempre con segno positivo: due testi che parlano dello
      stesso gruppo si somigliano lì, e nessun'altra caratteristica può
      cancellare quel contributo;
    - le **radici** delle parole dicono quali parole ci sono, tolte le
      desinenze;
    - i **trigrammi** di carattere sono il ripiego per le parole
      sconosciute e per gli errori di battitura, e pesano poco: sono
      tanti e rumorosi, e contarli come le radici faceva vincere il
      testo più lungo invece di quello più vicino.
    """
    vettore = [0.0] * DIM
    for parola in normalizza(testo).split():
        r = radice(parola)
        indice, segno = _impronta(f"t:{r}", DIM - DIM_CONCETTO)
        vettore[DIM_CONCETTO + indice] += segno
        if len(r) >= 4:
            for i in range(len(r) - 2):
                indice, segno = _impronta(f"c:{r[i:i + 3]}",
                                          DIM - DIM_CONCETTO)
                vettore[DIM_CONCETTO + indice] += PESO_TRIGRAMMA * segno
        gruppo = _GRUPPO_DI.get(r)
        if gruppo:
            vettore[_INDICE_CONCETTO[gruppo]] += PESO_CONCETTO
    norma = math.sqrt(sum(v * v for v in vettore))
    if norma:
        vettore = [v / norma for v in vettore]
    return array("f", vettore)


def coseno(a: array, b: array) -> float:
    """Coseno di due vettori già normalizzati (quindi: prodotto scalare)."""
    if len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=True))


class Embedder(Protocol):
    """Il contratto: un nome (identifica lo spazio) e i vettori."""

    nome: str

    def embed(self, testi: list[str]) -> list[array]: ...


class EmbedderLocale:
    """L'embedder che c'è sempre: norme, trigrammi, thesaurus."""

    nome = "locale-it-v1"

    def embed(self, testi: list[str]) -> list[array]:
        return [vettore_locale(t) for t in testi]


# Endpoint compatibili OpenAI. Le chiavi sono quelle che il progetto già
# usa per i provider: qui non si inventa un secondo posto per i segreti.
_BASE = {
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "google": ("https://generativelanguage.googleapis.com/v1beta/openai",
               "GOOGLE_API_KEY"),
    "ollama": ("http://127.0.0.1:11434/v1", ""),
    "lmstudio": ("http://127.0.0.1:1234/v1", ""),
}


class EmbedderHTTP:
    """Un vero modello di embeddings, se c'è configurato.

    Non viene mai usato dai test: parla con la rete. L'oggetto si
    costruisce senza rete (l'URL e la chiave bastano), e la chiamata
    avviene solo quando si calcola un vettore.
    """

    def __init__(self, provider: str, modello: str,
                 base_url: str = "", api_key: str = "",
                 timeout: float = 30.0) -> None:
        base, variabile = _BASE.get(provider, ("", ""))
        self.provider = provider
        self.base_url = (base_url or base or "").rstrip("/")
        self.api_key = api_key or (os.environ.get(variabile, "")
                                   if variabile else "")
        self.modello = modello
        self.timeout = timeout
        self.nome = f"http:{provider}:{modello}"

    def embed(self, testi: list[str]) -> list[array]:
        if not testi:
            return []
        _controllo_residenza_ue(self.provider)
        if not self.base_url:
            raise RuntimeError(f"embedder HTTP senza endpoint: {self.nome}")
        vettori: list[array] = []
        for i in range(0, len(testi), 32):
            vettori.extend(self._lotto(testi[i:i + 32]))
        return vettori

    def _lotto(self, testi: list[str]) -> list[array]:
        corpo = json.dumps({"model": self.modello, "input": testi}).encode()
        richiesta = urllib.request.Request(
            self.base_url + "/embeddings", data=corpo,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        with urllib.request.urlopen(richiesta, timeout=self.timeout) as risposta:
            dati = json.loads(risposta.read().decode("utf-8"))
        # L'ordine di `data` non è garantito per contratto: `index` sì.
        righe = sorted(dati.get("data") or [], key=lambda r: r.get("index", 0))
        fuori: list[array] = []
        for riga in righe:
            v = [float(x) for x in riga.get("embedding") or []]
            norma = math.sqrt(sum(x * x for x in v))
            if norma:
                v = [x / norma for x in v]
            fuori.append(array("f", v))
        if len(fuori) != len(testi):
            raise RuntimeError(
                f"embeddings incompleti da {self.nome}: "
                f"{len(fuori)} su {len(testi)}")
        return fuori


def _controllo_residenza_ue(provider: str) -> None:
    """Blocca gli embedder HTTP non coperti dalla modalita' endpoint UE."""
    from . import residenza
    from .percorsi import percorso_env
    from .providers import ambiente

    if residenza.attiva(ambiente(percorso_env())) \
            and not residenza.provider_ammesso(provider):
        raise RuntimeError(
            f"modalità endpoint UE attiva: l'embedder '{provider}' non è "
            "ammesso. Usa mistral, ollama o lmstudio, oppure disattivala "
            "in Opzioni → Modello."
        )


def embedder() -> Embedder:
    """L'embedder configurato, o quello locale.

    `ORCHESTRA_EMBED_MODEL` è l'unica cosa che accende il modello vero:
    senza, si usa quello locale. Non si prova la rete qui — costruire
    l'oggetto non chiama nessuno — e non si ripiega in silenzio se il
    modello configurato fallisce: un errore di configurazione deve
    vedersi, non diventare una ricerca più stupida.
    """
    modello = (os.environ.get("ORCHESTRA_EMBED_MODEL") or "").strip()
    if not modello:
        return EmbedderLocale()
    provider = (os.environ.get("ORCHESTRA_EMBED_PROVIDER") or "openai").strip()
    _controllo_residenza_ue(provider)
    return EmbedderHTTP(provider, modello)
