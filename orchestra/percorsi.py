"""Dove stanno i file dell'installazione.

`webapp.py` e i gestori delle rotte hanno bisogno degli stessi percorsi.
Due copie della stessa derivazione (`dirname(abspath(__file__))`) sono due
posti in cui sbagliare, e sbagliare qui vuol dire leggere il `.env` di
un'altra cartella — che non fallisce: restituisce un file vuoto, e l'app
sembra senza chiavi.

CONFIGURAZIONE PER ISTANZA

Il `.env` (chiavi, modello, budget, token remoto) e i contatori di spesa
(`budget_global.json`) stanno nella cartella dati dell'istanza, non piu'
nella cartella del codice. Con `ORCHESTRA_HOME` diverso per ogni cliente,
due istanze che usano lo stesso codice hanno configurazione separata.
"""

from __future__ import annotations

import os

HERE = os.path.dirname(os.path.abspath(__file__))
PORTA_PREDEFINITA = 8737


def cartella_istanza() -> str:
    """La cartella dati di questa istanza (creata se manca)."""
    from .dati import cartella_dati

    return cartella_dati()


def percorso_env() -> str:
    """Il `.env` dell'istanza: nella sua cartella dati."""
    return os.path.join(cartella_istanza(), ".env")


def percorso_budget_globale() -> str:
    """I contatori di spesa dell'istanza, giorno e mese."""
    return os.path.join(cartella_istanza(), "budget_global.json")


def percorso_stato_remoto() -> str:
    """Stato del processo remoto dell'istanza (pid, porta, token)."""
    return os.path.join(cartella_istanza(), ".remote_state.json")


def percorso_log_remoto() -> str:
    """Log del processo remoto dell'istanza."""
    return os.path.join(cartella_istanza(), ".remote.log")


def cartella_skill_utente() -> str:
    """Le skill dell'istanza: scaricate, generate e cestino.

    Le skill incluse con il codice restano nella cartella del codice e
    fanno da ripiego; le cartelle utente stanno qui, sotto `skills/`,
    cosi' due istanze con `ORCHESTRA_HOME` diversi non condividono le
    skill importate o imparate.
    """
    return os.path.join(cartella_istanza(), "skills")


def porta_istanza(env: dict[str, str] | None = None) -> int:
    """La porta del server per questo avvio: configurabile per istanza.

    La priorita' e' la stessa delle altre impostazioni: ambiente, poi il
    `.env` della cartella dati, poi 8737. Un valore vuoto o non valido torna
    al default invece di impedire l'avvio; la porta esplicita di `--port`
    resta la scelta di chi lancia il comando.
    """
    if env is None:
        grezzo = os.environ.get("ORCHESTRA_PORT")
        if grezzo is None:
            try:
                from .providers import load_env

                grezzo = load_env(percorso_env()).get("ORCHESTRA_PORT")
            except (OSError, ImportError):
                grezzo = None
    else:
        grezzo = env.get("ORCHESTRA_PORT")
    try:
        numero = int(str(grezzo).strip())
    except (TypeError, ValueError):
        return PORTA_PREDEFINITA
    return numero if 1 <= numero <= 65535 else PORTA_PREDEFINITA


def _cartella_teorica() -> str:
    """La cartella dati senza crearla, per la costante di compatibilita'."""
    esplicita = os.environ.get("ORCHESTRA_HOME")
    if esplicita:
        return os.path.abspath(esplicita)
    from . import dati

    return os.path.join(dati.base_dati(), dati._hash_installazione())


# Compatibilita' per chi importa la costante: vale la cartella dell'istanza
# al momento dell'import. Il codice interno usa le funzioni qui sopra, che
# seguono ORCHESTRA_HOME anche se cambia dopo l'import.
ENV_PATH = os.path.join(_cartella_teorica(), ".env")
BUDGET_PATH = os.path.join(_cartella_teorica(), "budget_global.json")
