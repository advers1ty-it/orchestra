"""Domande dell'agente all'utente, con una risposta libera.

PERCHE' ESISTE

I permessi hanno gia' un canale: una modale, quattro scelte, il tool
fermo. Ma le quattro scelte rispondono a "posso toccare questo file?",
non a "questo campo si chiama `nome` o `name`?" — e a quella domanda
non si risponde con un si' o un no.

Senza un canale, il modello ha due strade: indovinare, e scoprire dopo
tre file che aveva scelto l'ipotesi sbagliata, oppure fermarsi e
scrivere "mi serve sapere X" come testo, lasciando il turno finito. La
seconda e' onesta ma costosa: l'utente deve riformulare tutto, e il
contesto del lavoro in corso e' andato.

Qui il tool si ferma come per un permesso, la domanda arriva in chat, e
la risposta torna al modello dentro lo stesso turno.

COSA NON E'

Non e' una chat: una domanda per volta, testo libero, nessuna storia.
Se non c'e' nessuno a rispondere (CLI, benchmark, test) il tool lo
dice subito e il modello deve scegliere un'ipotesi e dichiararla,
invece di aspettare cinque minuti un utente che non esiste.

La scadenza e' la stessa dei permessi: cinque minuti, poi la domanda
muore. Una domanda lasciata aperta non deve tenere fermo un thread per
sempre.
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Callable

# Oltre questo una "domanda" non e' una domanda: e' il prompt di sistema
# incollato per sbaglio, e nella modale non si legge.
MAX_TESTO = 2000
# Un piano invece e' lungo per natura: otto passi con i file toccati
# superano i 2000 caratteri, e troncarlo taglierebbe proprio la fine,
# cioe' l'ultimo passo — quello che l'utente deve approvare.
MAX_TESTO_PIANO = 6000
MAX_OPZIONI = 6
MAX_OPZIONE = 200
# Quanto si aspetta una risposta. Lo stesso dei permessi: chi non
# risponde in cinque minuti non sta guardando, e il turno deve poter
# finire.
TIMEOUT = 300.0

_LOCK = threading.RLock()
_attesa: dict[str, dict[str, Any]] = {}
_risposte: dict[str, str] = {}
# Le domande chiuse di recente: id -> {sessione, motivo, quando}.
# Serve a distinguere «questa domanda e' scaduta» (410 con l'esito) da
# «questo id non e' mai esistito» (404). Si potano per tempo e per numero:
# tenerle per sempre sarebbe una perdita di memoria lenta.
MAX_CHIUSE = 256
TENUTA_CHIUSE = 900.0
_chiuse: dict[str, dict[str, Any]] = {}
# Il canale per raggiungere la UI. Lo imposta la webapp: senza, il tool
# sa che non c'e' nessuno a cui chiedere e non aspetta.
_emetti: Callable[[dict[str, Any]], None] | None = None


def imposta_canale(fn: Callable[[dict[str, Any]], None] | None) -> None:
    global _emetti
    _emetti = fn


def canale_attivo() -> bool:
    return _emetti is not None


def crea(testo: str, opzioni: list[str] | None = None,
         tipo: str = "domanda") -> dict[str, Any]:
    """Registra una domanda in attesa e restituisce il suo evento.

    Le opzioni sono suggerimenti, non una scelta obbligata: la UI le
    mostra come bottoni che riempiono il campo, e la risposta resta
    libera. Un elenco chiuso sarebbe un permesso travestito.

    `tipo="piano"` conserva le righe e alza il tetto: un piano si legge
    per passi, e schiacciarlo in una riga lo rende illeggibile proprio
    nel momento in cui l'utente deve decidere.
    """
    piano = tipo == "piano"
    domanda = (str(testo or "").replace("\r\n", "\n").strip()
               if piano else " ".join(str(testo or "").split()).strip())
    if not domanda:
        raise ValueError("la domanda e' vuota")
    limite = MAX_TESTO_PIANO if piano else MAX_TESTO
    if len(domanda) > limite:
        domanda = domanda[:limite].rstrip() + "…"
    pulite = []
    for o in (opzioni or [])[:MAX_OPZIONI]:
        testo_opzione = " ".join(str(o or "").split()).strip()
        if testo_opzione:
            pulite.append(testo_opzione[:MAX_OPZIONE])
    # La sessione che ha fatto la domanda: serve a chi la deve consegnare
    # (l'API esterna che sta aspettando il turno) per riconoscere la
    # propria, invece di prendere quella di un altro turno o di un bot.
    # Fuori da un turno (CLI, test) resta 0: nessuna sessione da cercare.
    try:
        from .session import sessione_corrente
        _sess = sessione_corrente()
    except Exception:  # noqa: BLE001 - senza sessione la domanda vive lo stesso
        _sess = None

    d: dict[str, Any] = {
        "id": uuid.uuid4().hex,
        "testo": domanda,
        "opzioni": pulite,
        "tipo": "piano" if piano else "domanda",
        "ts": time.time(),
        "sessione": id(_sess) if _sess is not None else 0,
    }
    with _LOCK:
        _attesa[d["id"]] = d
    return d


def invia(d: dict[str, Any]) -> bool:
    """Manda la domanda alla UI. False se non c'e' un canale o fallisce.

    Si emette FUORI dal lock: l'emit puo' fare I/O, e tenerlo fermo
    mentre un altro thread risponde e' il modo di trasformare una
    domanda in un blocco.
    """
    fn = _emetti
    if fn is None:
        return False
    try:
        fn(d)
    except Exception:  # noqa: BLE001 - un canale rotto non ferma il tool
        return False
    return True


def rispondi(domanda_id: str, testo: str) -> bool:
    """Registra la risposta. False se la domanda non e' piu' in attesa.

    Togliere la domanda dall'attesa QUI e' quello che rende un secondo
    clic innocuo: la prima risposta vince, la seconda trova il posto
    vuoto e non sovrascrive niente.
    """
    domanda_id = str(domanda_id or "").strip()
    risposta = str(testo or "").strip()
    if not domanda_id or not risposta:
        return False
    with _LOCK:
        if domanda_id not in _attesa:
            return False
        voce = _attesa.pop(domanda_id, None)
        _risposte[domanda_id] = risposta[:MAX_TESTO]
        if voce is not None:
            _chiudi(voce, "risposta")
    return True


def attendi(domanda_id: str, timeout: float = TIMEOUT) -> str | None:
    """Aspetta la risposta. None se scade o la domanda sparisce."""
    scadenza = time.monotonic() + timeout
    while True:
        with _LOCK:
            risposta = _risposte.pop(domanda_id, None)
            viva = domanda_id in _attesa
        if risposta is not None:
            return risposta
        if not viva:
            # annullata (o mai esistita): non c'e' niente da aspettare.
            return None
        if time.monotonic() >= scadenza:
            with _LOCK:
                voce = _attesa.pop(domanda_id, None)
                _risposte.pop(domanda_id, None)
                if voce is not None:
                    _chiudi(voce, "scaduta")
            return None
        time.sleep(0.05)


def annulla(domanda_id: str) -> bool:
    with _LOCK:
        voce = _attesa.pop(str(domanda_id or ""), None)
        _risposte.pop(str(domanda_id or ""), None)
        if voce is not None:
            _chiudi(voce, "annullata")
    return voce is not None


def in_attesa() -> list[dict[str, Any]]:
    with _LOCK:
        return list(_attesa.values())


def in_attesa_di(sessione: Any) -> dict[str, Any] | None:
    """La domanda in attesa di questa sessione, se ce n'e' una.

    Serve all'API esterna: il turno che sta aspettando e' suo, e la
    domanda che deve consegnare al client e' quella nata dentro quel
    turno — non quella di un bot o di un altro lavoro partito insieme.
    """
    if sessione is None:
        return None
    cercata = id(sessione)
    with _LOCK:
        for d in _attesa.values():
            if d.get("sessione") == cercata:
                return dict(d)
    return None


def _pota_chiuse() -> None:
    """Tiene il registro delle chiuse piccolo: per tempo e per numero."""
    ora = time.time()
    for k in [k for k, v in _chiuse.items()
              if ora - float(v.get("quando") or 0.0) > TENUTA_CHIUSE]:
        _chiuse.pop(k, None)
    if len(_chiuse) > MAX_CHIUSE:
        vecchie = sorted(_chiuse.items(),
                         key=lambda kv: float(kv[1].get("quando") or 0.0))
        for k, _ in vecchie[:len(_chiuse) - MAX_CHIUSE]:
            _chiuse.pop(k, None)


def _chiudi(voce: dict[str, Any], motivo: str) -> None:
    """Ricorda che una domanda non e' piu' aperta, e perche'.

    Chiamata dentro `_LOCK` (e' un RLock, quindi si puo' rientrare).
    """
    ident = str(voce.get("id") or "").strip()
    if not ident:
        return
    _chiuse[ident] = {
        "id": ident,
        "sessione": voce.get("sessione") or 0,
        "testo": voce.get("testo") or "",
        "motivo": motivo,
        "quando": time.time(),
    }
    _pota_chiuse()


def chiusa(domanda_id: str) -> dict[str, Any] | None:
    """La domanda chiusa di recente con quell'id, o None se non e' mai esistita."""
    with _LOCK:
        voce = _chiuse.get(str(domanda_id or "").strip())
        return dict(voce) if voce else None
