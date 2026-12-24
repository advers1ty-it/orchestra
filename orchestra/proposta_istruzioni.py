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
    fatti = _fatti_del_progetto(progetto)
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
        for f in fatti:
            righe.append(f"- {f}")
        righe.append("")
    return "\n".join(righe).rstrip() + "\n"


def maturata(progetto: str) -> dict[str, Any] | None:
    """La proposta, se ce n'e' una da fare; altrimenti None.

    Non c'e' una proposta quando: le cose imparate sono poche, oppure
    sono le stesse dell'ultima proposta, oppure l'ultima e' stata
    scartata da poco.
    """
    progetto = (progetto or "").strip()
    if not progetto:
        return None
    fatti = _fatti_del_progetto(progetto)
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
            "fatti_visti": len(_fatti_del_progetto(progetto)),
            "esito": esito,
        }
        _scrivi(stato)
