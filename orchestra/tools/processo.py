"""Tool processo: avviare, leggere, scrivere e fermare un comando vivo."""

from __future__ import annotations

from ..types import Tool
from . import processi
from ._guard import verifica_comando


def _testo_avvio(esito: dict) -> str:
    """Il messaggio di un avvio, che deve dire subito la verita' vera.

    Un id valido non vuol dire un server che risponde. Se il processo e'
    morto durante l'attesa, il tool lo dice adesso e allega l'output:
    altrimenti l'agente apre la pagina, non trova niente, e spende tre
    iterazioni a cercare un difetto nel codice che invece e' un
    `EADDRINUSE` gia' scritto nel log.
    """
    righe = [f"Comando: {esito.get('comando') or ''}",
             f"Cartella: {esito['cwd']}",
             f"Log: {esito['log']}"]
    if esito.get("vivo"):
        testa = (f"AVVIATO {esito['id']} (pid {esito['pid']}), ancora vivo "
                 f"dopo {esito['durata']}s.")
        corpo = "\n".join(righe)
        corpo += (f"\nScrivi sul suo stdin con processo(azione=\"scrivi\", "
                  f"id=\"{esito['id']}\", testo=\"...\").")
        corpo += (f"\nLeggi l'output con processo(azione=\"leggi\", "
                  f"id=\"{esito['id']}\"); fermalo con "
                  f"processo(azione=\"ferma\", id=\"{esito['id']}\").")
    else:
        testa = (f"USCITO SUBITO {esito['id']} (codice {esito['codice']}) "
                 f"dopo {esito['durata']}s.\n"
                 f"Il comando e' morto durante l'avvio, quindi non c'e' "
                 f"niente da leggere piu' tardi: la ragione e' nell'output "
                 f"qui sotto.")
        corpo = "\n".join(righe)
    uscita = (esito.get("uscita") or "").strip()
    if uscita:
        corpo += f"\n--- output ---\n{uscita}"
    if esito.get("nota"):
        corpo += f"\n[{esito['nota']}]"
    return f"{testa}\n{corpo}"


def _testo_lettura(esito: dict) -> str:
    righe = [f"{esito['id']}, {esito['stato']}",
             f"Comando: {esito['cmd']}" if esito.get("cmd") else "",
             f"Log: {esito['log']}"]
    righe = [r for r in righe if r]
    uscita = (esito.get("uscita") or "").strip()
    if uscita:
        righe.append("--- output ---")
        righe.append(uscita)
    else:
        righe.append("(nessun output finora)")
    if esito.get("nota"):
        righe.append(f"[{esito['nota']}]")
    return "\n".join(righe)


def _testo_scrittura(esito: dict) -> str:
    """La conferma di `scrivi`: quanti caratteri, non il testo inviato."""
    righe = [
        f"SCRITTO su {esito['id']}: {esito['scritti']} caratteri"
        f"{' con a capo' if esito.get('a_capo') else ' senza a capo'}.",
        f"Stato: {esito['stato']}",
        f"Log: {esito['log']}",
        f"Leggi la risposta con processo(azione=\"leggi\", "
        f"id=\"{esito['id']}\").",
    ]
    if not esito.get("vivo"):
        righe.append("Il processo non e' piu' vivo: il log dice perche'.")
    return "\n".join(righe)


def tool_processo() -> Tool:
    def handler(azione: str = "elenca", comando: str = "", cwd: str = ".",
                id: str = "", righe: int = 80, attesa: float = 2.0,
                testo: str = "", a_capo: bool = True) -> str:
        azione = (azione or "").strip().lower()
        if azione in ("avvia", "start"):
            # Gli stessi controlli di `run_shell`, dalla stessa funzione:
            # un comando in background non e' una scorciatoia attorno ai
            # permessi, e `rm -rf src &` deve chiedere come `rm -rf src`.
            blocco = verifica_comando(comando)
            if blocco:
                return blocco
            esito = processi.avvia(comando, cwd=cwd, attesa=attesa)
            if esito.get("errore"):
                return f"NON AVVIATO: {esito['errore']}"
            return _testo_avvio(esito)
        if azione == "leggi":
            if not (id or "").strip():
                return ("MANCA L'ID: serve l'id del processo che vuoi "
                        "leggere (lo stampa 'avvia'; 'elenca' li mostra tutti).")
            esito = processi.leggi(id, righe=righe)
            if esito.get("errore"):
                return esito["errore"]
            return _testo_lettura(esito)
        if azione == "scrivi":
            if not (id or "").strip():
                return ("MANCA L'ID: serve l'id del processo a cui scrivere "
                        "(lo stampa 'avvia'; 'elenca' li mostra tutti).")
            esito = processi.scrivi(id, testo=testo, a_capo=a_capo)
            if esito.get("errore"):
                return f"NON SCRITTO: {esito['errore']}"
            return _testo_scrittura(esito)
        if azione == "ferma":
            if not (id or "").strip():
                return ("MANCA L'ID: serve l'id del processo da fermare "
                        "('elenca' li mostra tutti).")
            esito = processi.ferma(id)
            if esito.get("errore"):
                return esito["errore"]
            if esito.get("giafinito"):
                return f"{esito['id']}, {esito['stato']}: niente da fermare."
            righe_out = [f"FERMATO {esito['id']}, {esito['stato']}."]
            uscita = (esito.get("uscita") or "").strip()
            if uscita:
                righe_out.append("--- ultime righe ---")
                righe_out.append(uscita)
            if esito.get("nota"):
                righe_out.append(f"[{esito['nota']}]")
            return "\n".join(righe_out)
        if azione in ("elenca", "lista", "elenco"):
            esito = processi.elenca()
            if not esito["totale"]:
                return ("NESSUN PROCESSO: in questa sessione non hai avviato "
                        "niente con 'processo'. Per un comando breve usa "
                        "run_shell.")
            righe_out = [f"{esito['vivi']} vivi su {esito['totale']}:"]
            for p in esito["processi"]:
                righe_out.append(f"  {p['id']:5} {p['stato']:42} "
                                 f"{p['cmd']}")
            return "\n".join(righe_out)
        return (f"AZIONE NON VALIDA: '{azione}'. Usa avvia, leggi, scrivi, "
                f"ferma o elenca.")

    return Tool(
        name="processo",
        description=(
            "Starts a long-running command that stays alive across tool "
            "calls: dev servers, watchers, tunnels, commands that never "
            "finish. run_shell WAITS and kills at its timeout, so a server "
            "started there is gone before you can open it. azione='avvia' "
            "returns an id and says whether the process is alive (a startup "
            "death — port in use, missing module — shows its output right "
            "away); 'leggi' gives the last log lines without consuming "
            "them; 'scrivi' writes stdin (a_capo=False leaves a line open); "
            "'ferma' kills the whole process tree; 'elenca' lists what is "
            "running. Same permission checks as run_shell. Processes stop "
            "when Orchestra exits."
        ),
        schema={
            "type": "object",
            "properties": {
                "azione": {
                    "type": "string",
                    "enum": ["avvia", "leggi", "scrivi", "ferma", "elenca"],
                    "description": (
                        "avvia (start)|leggi (read log)|scrivi (stdin)|"
                        "ferma (stop)|elenca (list). Default 'elenca'."),
                },
                "comando": {
                    "type": "string",
                    "description": (
                        "The command to run (azione='avvia'). ABSOLUTE "
                        "paths outside the working directory ask the user, "
                        "as with run_shell."),
                },
                "cwd": {
                    "type": "string",
                    "description": (
                        "Working directory; relative to the project, or "
                        "ABSOLUTE (outside the root asks permission). "
                        "Default '.'."),
                    "default": ".",
                },
                "id": {
                    "type": "string",
                    "description": (
                        "Process id returned by azione='avvia' (like 'p1'). "
                        "Required for leggi, scrivi and ferma."),
                },
                "testo": {
                    "type": "string",
                    "description": (
                        "Text for the process's stdin (azione='scrivi'). "
                        "Max 4000 UTF-8 bytes per call; split longer input. "
                        "Not echoed back."),
                    "default": "",
                },
                "a_capo": {
                    "type": "boolean",
                    "description": (
                        "For azione='scrivi': newline after the text "
                        "(default true). False leaves the line open for a "
                        "later call."),
                    "default": True,
                },
                "righe": {
                    "type": "integer",
                    "description": (
                        "Lines from the end of the log (default 80). Output "
                        "is not consumed: two reads give the same lines."),
                    "default": 80,
                },
                "attesa": {
                    "type": "number",
                    "description": (
                        "Seconds to wait after starting, to catch a command "
                        "that dies immediately (default 2). Only for "
                        "'avvia'."),
                    "default": 2.0,
                },
            },
            "required": ["azione"],
        },
        handler=handler,
    )
