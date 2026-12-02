"""La porta del server di test: obbligatoria, senza valori predefiniti.

Dentro `run_all.py` la variabile `ORCHESTRA_TEST_PORT` e' sempre impostata:
il runner avvia un server usa-e-getta su una porta libera e la passa alle
suite. Fuori dal runner puo' mancare, e un valore predefinito di 8737 fa
parlare la suite con quello che risponde su quella porta — su una macchina
di sviluppo, l'istanza dell'utente accesa in locale.

E' successo davvero: una suite lanciata a mano, senza la variabile, ha
importato skill di prova nell'istanza vera e ne ha svuotato il cestino.
`AGENTS.md` vieta di scrivere nella cronologia dell'utente; qui il divieto
diventa meccanico. Senza la variabile la suite esce subito e dice come si
lancia, invece di indovinare una porta.

Il codice di uscita e' 2, distinto da 1: un test che non ha l'ambiente
non ha dato nessun verdetto sul codice.
"""

from __future__ import annotations

import os
import sys

CODICE_USCITA = 2

_ISTRUZIONI = """\
ORCHESTRA_TEST_PORT non e' impostata: questa suite parla con un server
Orchestra e senza la variabile non sa quale.

Non uso la 8737 di proposito: se c'e' un'istanza accesa, il test
scriverebbe sull'istanza vera (skill, cestino, cronologia dell'utente).

Lanciala cosi', con un server di prova su una porta libera:

    ORCHESTRA_TEST_PORT=<porta> python tests/{nome}

oppure, per tutte le suite con un server usa-e-getta:

    python tests/run_all.py
"""


def _esci(dettaglio: str = "") -> None:
    nome = os.path.basename(sys.argv[0] or "") or "tests/<suite>.py"
    testo = _ISTRUZIONI.format(nome=nome)
    if dettaglio:
        testo = dettaglio + "\n\n" + testo
    sys.stderr.write(testo)
    sys.stderr.flush()
    raise SystemExit(CODICE_USCITA)


def porta_test() -> int:
    """La porta passata dal runner. Se manca, esce spiegando cosa fare."""
    grezzo = (os.environ.get("ORCHESTRA_TEST_PORT") or "").strip()
    if not grezzo:
        _esci()
    try:
        porta = int(grezzo)
    except ValueError:
        _esci(f"ORCHESTRA_TEST_PORT non e' un numero: {grezzo!r}")
    if not 1 <= porta <= 65535:
        _esci(f"ORCHESTRA_TEST_PORT fuori intervallo: {porta}")
    return porta


def base_test() -> str:
    """L'indirizzo del server di test, per chi costruisce un URL."""
    return f"http://127.0.0.1:{porta_test()}"
