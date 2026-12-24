"""La proposta di AGENTS.md: le cose imparate, offerte all'utente.

PERCHE' ESISTE

L'AGENTS.md lo scrive l'utente, e resta la sua voce: e' il contratto del
progetto. Ma dopo un po' di lavoro su un progetto la memoria raccoglie
fatti che riguardano quel progetto — comandi, convenzioni, cose da non
toccare — e l'apprendimento conta i comandi che hanno funzionato piu'
volte. Se restano solo li', il progetto non le impara: chi arriva dopo
non le trova nel posto in cui le cerca.

Qui si costruisce una BOZZA meccanica: niente modello, niente token.
Si mostra, l'utente la corregge e la salva, oppure la scarta. Dopo uno
scarto si aspetta, per non insistere: una proposta ignorata e' peggio di
nessuna proposta.

COSA NON FA

Non scrive niente da solo. `maturata` guarda e propone; il salvataggio
passa dalla PUT delle istruzioni, che e' la stessa che usa l'utente.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Any

_FILE = "proposte_istruzioni.json"
_LOCK = threading.Lock()

# Soglie: un progetto con meno di queste cose imparate non ha ancora
# niente da dire in un AGENTS.md.
SOGLIA_FATTI = 8
SOGLIA_COMANDI = 3
# Dopo uno scarto si aspetta: insistere e' il modo piu' rapido per farsi
# ignorare.
GIORNI_DOPO_SCARTO = 7
# La proposta e' una bozza da leggere, non un dump della memoria: oltre
# questa lunghezza non la legge piu' nessuno, e i fatti smettono di essere
# un elenco per diventare un muro.
TETTO_CARATTERI = 6000


def _percorso() -> str:
    from .dati import cartella_dati
    return os.path.join(cartella_dati(), _FILE)


def leggi() -> dict[str, Any]:
    try:
        with open(_percorso(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {"progetti": {}}
    if not isinstance(d, dict) or not isinstance(d.get("progetti"), dict):
        return {"progetti": {}}
    return d


def _scrivi(d: dict[str, Any]) -> None:
    """Scrittura atomica: un crash a meta' non deve azzerare lo stato."""
    p = _percorso()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def _fatti_del_progetto(progetto: str) -> list[str]:
    """I fatti che vengono da QUESTO progetto, non quelli globali.

    `memoria.fatti_per_progetto` include anche i fatti senza progetto,
    perche' valgono ovunque. In un AGENTS.md di progetto quei fatti
    sarebbero rumore: il file parla di questo progetto, non di tutti.
    """
    from .memoria import memoria, _pulizia_riga

    progetto = (progetto or "").strip().lower()
    if not progetto:
        return []
    try:
        testo = memoria().leggi()
    except Exception:  # noqa: BLE001 - senza memoria non c'e' proposta
        return []
    fuori: list[str] = []
    for riga in str(testo or "").splitlines():
        r = riga.strip()
        if not r.startswith("-"):
            continue
        corpo = r.lstrip("-").strip()
        try:
            testo_fatto, _fonte, prog = _pulizia_riga(corpo)
        except Exception:  # noqa: BLE001 - una riga storta non ferma la lettura
            continue
        if testo_fatto and prog.strip().lower() == progetto:
            fuori.append(testo_fatto)
    return fuori


# Le righe che non sono conoscenza del progetto ma la conversazione
# intorno al lavoro: chi ha chiesto cosa, cosa resta da fare, com'e'
# andata una release. In un AGENTS.md sarebbero rumore, e riempiono il
# file fino a nascondere le righe che servono.
_CRONACA = (
    r"\bl['\u2019]utente\b",
    r"\b(decisione|da decidere|da fare|da verificare|da controllare|"
    r"da chiarire|da capire|da implementare|da applicare|da aggiungere|"
    r"da sistemare|da rivedere|da valutare|da eseguire|da riportare|"
    r"da scegliere|da confermare|da chiedere|da tenere presente|"
    r"da aggiornare)\b",
    r"\b(resta da|resta aperto|resta aperta|restano da|rimane da)\b",
    r"\b(va deciso|va verificato|va fatto|va scelto|va aggiunto|"
    r"va rilanciato|va controllato|va implementato|va applicato|"
    r"va sistemato|va valutato|va esposto|va fissato|va tolto|"
    r"va decisa|va verificata|va fatta|va scelta|va aggiunta|"
    r"va tenuto|va tenuta)\b",
    r"^obiettivo\b",
    r"\b(commit e push|fare commit|fare push|dopo le modifiche fare|"
    r"\u00e8 stato richiesto|e' stato richiesto|richiesto di fare)\b",
    r"\b(test verdi|test passat|test superat|suite verde|"
    r"suite frontend verde|tutti i test)\b",
    r"\b(working tree|non committat|untracked)\b",
    r"\b(versione corrente|commit corrente|versione del progetto|"
    r"versione progetto|commit, push, tag)\b",
    r"\b(release v|rilasciat[ao]|pubblicat[ao] su github)\b",
    r"\b(in corso|al momento|per ora)\b",
    r"\b(verificare se|verificato se|verificato con|"
    r"\u00e8 stato verificato|e' stato verificato)\b",
    r"\b(fix implementato|fix applicato|fix aggiunto|"
    r"\u00e8 stato aggiunto|e' stato aggiunto|\u00e8 stata aggiunta|"
    r"e' stata aggiunta)\b",
)


def _normalizza(fatto: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", fatto.lower()).strip()


def _e_cronaca(fatto: str) -> bool:
    t = fatto.lower()
    return any(re.search(p, t) for p in _CRONACA)


def _fatti_utili(progetto: str) -> list[str]:
    """I fatti del progetto che meritano una riga in un AGENTS.md.

    Tre tagli: la cronaca (chi ha chiesto cosa, cosa resta da fare), i
    doppioni (la memoria ripete lo stesso fatto con parole diverse) e le
    righe troppo corte per dire qualcosa.
    """
    fuori: list[str] = []
    viste: set[str] = set()
    prime: set[str] = set()
    for grezzo in _fatti_del_progetto(progetto):
        fatto = " ".join(str(grezzo).split())
        if len(fatto) < 8 or _e_cronaca(fatto):
            continue
        n = _normalizza(fatto)
        if n in viste:
            continue
        # Stesse prime parole = stesso fatto raccontato due volte.
        chiave = " ".join(n.split()[:6])
        if chiave in prime:
            continue
        viste.add(n)
        prime.add(chiave)
        fuori.append(fatto)
    return fuori


def _comandi_ricorrenti() -> list[str]:
    """I comandi che hanno funzionato piu' volte (almeno 2).

    L'apprendimento non li lega a un progetto: sono quelli che hanno
    funzionato in questa installazione. Restano un buon punto di
    partenza per la sezione Comandi, e l'utente li corregge.
    """
    try:
        from . import apprendimento
        stato = apprendimento.leggi()
    except Exception:  # noqa: BLE001 - senza apprendimento restano solo i fatti
        return []
    fuori: list[str] = []
    for voce in (stato.get("firme") or {}).values():
        if not isinstance(voce, dict):
            continue
        try:
            volte = int(voce.get("volte") or 0)
        except (TypeError, ValueError):
            continue
        if volte < 2:
            continue
        comandi = voce.get("comandi") or []
        if not isinstance(comandi, list) or not comandi:
            continue
        primo = str(comandi[0]).strip()
        if primo and primo not in fuori:
            fuori.append(primo)
    return fuori[:10]


def bozza(progetto: str) -> str:
    """Il testo proposto per l'AGENTS.md del progetto.

    E' meccanico di proposito: i fatti e i comandi, in elenco. Il testo
    che vale e' quello che l'utente salva dopo averlo letto.
    """
    fatti = _fatti_utili(progetto)
    comandi = _comandi_ricorrenti()
    oggi = time.strftime("%d/%m/%Y")
    righe = [
        f"# AGENTS.md — {progetto}",
        "",
        f"Bozza proposta da Orchestra il {oggi} dalle cose imparate su "
        f"questo progetto ({len(fatti)} fatti, {len(comandi)} comandi). "
        "Correggila prima di salvare: l'AGENTS.md e' il contratto del "
        "progetto, e resta la tua voce.",
        "",
    ]
    if comandi:
        righe.append("## Comandi")
        righe.append("")
        for c in comandi:
            righe.append(f"- `{c}`")
        righe.append("")
    if fatti:
        righe.append("## Cosa sappiamo del progetto")
        righe.append("")
    testa = "\n".join(righe) + "\n"
    # Il tetto si applica mentre si aggiungono i fatti: cosi' la riga che
    # dice quanti ne restano fuori e' vera, e la bozza non supera mai il
    # limite. Una proposta da 45.000 caratteri non e' una proposta.
    corpo = ""
    for i, f in enumerate(fatti):
        riga = f"- {f}\n"
        resto = len(fatti) - i - 1
        coda = (f"\n… e altri {resto} fatti: non ci stanno in "
                f"{TETTO_CARATTERI} caratteri.\n") if resto else ""
        if len(testa) + len(corpo) + len(riga) + len(coda) > TETTO_CARATTERI:
            rimasti = len(fatti) - i
            corpo += (f"\n… e altri {rimasti} fatti: non ci stanno in "
                      f"{TETTO_CARATTERI} caratteri.\n")
            break
        corpo += riga
    return (testa + corpo).rstrip() + "\n"


def maturata(progetto: str) -> dict[str, Any] | None:
    """La proposta, se ce n'e' una da fare; altrimenti None.

    Non c'e' una proposta quando: le cose imparate sono poche, oppure
    sono le stesse dell'ultima proposta, oppure l'ultima e' stata
    scartata da poco.
    """
    progetto = (progetto or "").strip()
    if not progetto:
        return None
    fatti = _fatti_utili(progetto)
    comandi = _comandi_ricorrenti()
    if len(fatti) < SOGLIA_FATTI and len(comandi) < SOGLIA_COMANDI:
        return None
    with _LOCK:
        stato = leggi()
    voce = (stato.get("progetti") or {}).get(progetto.lower()) or {}
    if isinstance(voce, dict):
        esito = str(voce.get("esito") or "")
        quando = float(voce.get("proposta_il") or 0)
        if esito == "scartata" and quando and (
                time.time() - quando) < GIORNI_DOPO_SCARTO * 86400:
            return None
        visti = voce.get("fatti_visti")
        if visti is not None:
            try:
                if int(visti) == len(fatti) and esito == "accettata":
                    # Gia' accettata con questi fatti: niente di nuovo.
                    return None
            except (TypeError, ValueError):
                pass
    return {
        "progetto": progetto,
        "testo": bozza(progetto),
        "fatti": len(fatti),
        "comandi": len(comandi),
        "motivo": (f"{len(fatti)} cose imparate su questo progetto"
                   + (f" e {len(comandi)} comandi ricorrenti"
                      if comandi else "")),
    }


def segna(progetto: str, esito: str) -> None:
    """Ricorda com'e' finita la proposta: accettata o scartata."""
    progetto = (progetto or "").strip()
    if not progetto:
        return
    esito = "accettata" if esito == "accettata" else "scartata"
    with _LOCK:
        stato = leggi()
        progetti = stato.setdefault("progetti", {})
        progetti[progetto.lower()] = {
            "proposta_il": time.time(),
            "fatti_visti": len(_fatti_utili(progetto)),
            "esito": esito,
        }
        _scrivi(stato)
