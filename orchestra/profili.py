"""I profili dei tool: quanta capacita' ha l'agente in questo turno.

Un profilo non e' un livello di fiducia ma di CAPACITA': i profili alti
AGGIUNGONO (skill, browser, computer), non tolgono. `run_shell` sta in tutti
perche' senza shell l'agente non puo' verificare cio' che scrive; il
confine non e' il profilo, e' il gate dei permessi.

Prima stavano dentro `tools/__init__.py`, fra le guardie e il registro. Qui
stanno da soli; `orchestra.tools` li riesporta, perche' il codice e i test
li hanno sempre cercati li'.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # solo per i tipi: importare `tools` a runtime sarebbe un ciclo
    from .tools import ToolRegistry

# ---------------------------------------------------------------------------
# Profili
# ---------------------------------------------------------------------------

# I profili, e la ragione per cui `run_shell` e' in TUTTI.
#
# Prima era solo in `pieno`, e la conseguenza era che Orchestra non
# poteva eseguire il codice che scriveva: poteva correggere un file e
# non poteva girare il test che diceva se la correzione era giusta.
# Un agente che non puo' verificare il proprio lavoro e' un agente che
# indovina — e il ciclo "scrivi, gira, correggi" e' metà del valore di
# un agente tecnico.
#
# Il confine non e' il profilo: e' il GUATE. `run_shell` chiede il
# permesso all'utente quando il comando tocca un percorso fuori dalla
# cartella di lavoro, con le stesse quattro scelte degli altri tool, e
# i percorsi sensibili (C:/Windows, .ssh, .env) sono negati senza
# domanda. Il vincolo e' sul TOOL, non sul PROFILO: se l'utente
# autorizza la lettura di una cartella, vale anche quando l'agente ci
# arriva con la shell, altrimenti basta chiedere la permesso giusta e
# usare quella sbagliata.
#
# Perche' allora il profilo esiste ancora? Perche' i profili alti
# AGGIUNGONO (skill, browser, computer), non tolgono: un profilo e' un
# livello di capacita', non un livello di fiducia.
#
# Da li' segue una regola che `test_documenti` controlla: `pieno`
# contiene TUTTI i tool del registro, senza eccezioni. `cron` e `mcp` non
# stavano in nessun profilo — nemmeno in questo — e con qualunque profilo
# scelto sparivano: lo scheduler e i server MCP si spegnevano al primo
# turno e niente lo diceva. Un tool che nessun profilo contiene e' un
# tool che si spegne da solo.
_PROFILI: dict[str, set[str]] = {
    "base": {
        "read_file", "write_file", "edit_file", "list_dir", "git", "calculate",
        "memoria", "web_cerca", "web_leggi", "scarica", "storico_cerca", "run_shell",
        "processo",
        "screenshot_view",
    },
    "ricerca": {
        "read_file", "write_file", "edit_file", "list_dir", "git", "calculate",
        "memoria", "web_cerca", "web_leggi", "scarica", "storico_cerca", "run_shell",
        "processo",
        "skill_cerca", "skill_leggi",
        "screenshot_view",
    },
    "skill": {
        "read_file", "write_file", "edit_file", "list_dir", "git", "calculate",
        "memoria", "web_cerca", "web_leggi", "scarica", "storico_cerca", "run_shell",
        "processo",
        "skill_cerca", "skill_leggi", "skill_genera", "skill_importa",
        "screenshot_view",
    },
    "pieno": {
        "read_file", "write_file", "edit_file", "list_dir", "git", "run_shell", "calculate",
        "processo",
        "memoria", "web_cerca", "web_leggi", "scarica", "storico_cerca",
        "skill_cerca", "skill_leggi", "skill_genera", "skill_importa",
        "browser_apri", "browser_render", "browser_screenshot",
        "browser_click", "browser_digita", "browser_attendi",
        "browser_console", "browser_rete",
        "screenshot_view", "immagine", "cron", "mcp",
        "computer_screenshot", "computer_click", "computer_drag",
        "computer_open", "computer_type",
        "computer_scroll", "computer_hotkey", "computer_clipboard",
        "computer_clipboard_read", "computer_clipboard_write",
        "computer_window", "computer_window_posizione",
        "computer_window_screenshot", "computer_screenshot_region",
        "computer_wait",
    },
}


# Ricerca: sta in OGNI profilo, non in uno.
#
# Non e' una capacita' che si guadagna salendo di profilo: cercare dentro
# i file e' il modo normale di non indovinare, e un profilo "base" senza
# ricerca costringe l'agente a leggere file interi per trovare una riga.
# Costa poco, non esce dalla root e non ha effetti collaterali.
#
# `ask_user` sta in ogni profilo per la stessa ragione: chiedere non e'
# una capacita' da sbloccare. Un profilo "base" che non puo' chiedere
# costringe l'agente a indovinare proprio quando ha meno strumenti per
# verificare, che e' il momento peggiore per indovinare.
for _nomi_profilo in _PROFILI.values():
    # `email` sta qui per la stessa ragione di `ask_user`: scrivere a una
    # persona e' un modo di comunicare, non una capacita' di sistema da
    # sbloccare salendo di profilo. Un profilo che la toglie costringe
    # l'agente a dire "non posso leggere la posta" a chi gliel'ha chiesto.
    # `telegram_invia` sta qui per la stessa ragione di `email`, e con la
    # prova che il ragionamento era giusto: senza, alla richiesta "mandami
    # le previsioni su Telegram" l'agente rispondeva "non posso inviarti
    # messaggi su Telegram" — mentre la risposta viaggiava su quel ponte.
    # Stessa regola per calendario, rubrica e office: sono il modo in cui
    # l'agente sa cosa hai in agenda, chi e' una persona e come si produce
    # un documento. Toglierli a un profilo vuol dire far rispondere "non
    # posso" a chi ha chiesto proprio quello — e un profilo non e' un
    # livello di fiducia, e' un livello di capacita'.
    _nomi_profilo.update({"search_text", "find_files", "ask_user",
                          "proponi_piano", "analisi_python", "run_tests",
                          "email", "telegram_invia", "calendario",
                          "rubrica", "office", "progetti", "pulizia",
                          # Spostare, cancellare e confrontare file sono
                          # operazioni di lavoro come scrivere: stanno nel
                          # profilo minimo come write_file, non sono una
                          # capacita' che si guadagna salendo.
                          "move_file", "delete_file", "compare_files"})
del _nomi_profilo


# ---------------------------------------------------------------------------
# I profili di capacita'
# ---------------------------------------------------------------------------
# Perche' stanno qui e non dentro `_PROFILI` piu' su: partono da `skill` (che
# a questo punto ha gia' i comuni, aggiunti dal ciclo) e portano una
# famiglia di tool. `pieno` resta l'unione di tutto: si prende quando il
# testo nomina due famiglie insieme o lo si sceglie a mano.
#
# Il peso e' il motivo: chiedere un sito non deve costare gli schemi di
# desktop, cron e MCP (60 tool, ~15k token); con `browser` ne servono 43 e
# ~11,5k.
_PROFILI["browser"] = set(_PROFILI["skill"]) | {
    "browser_apri", "browser_render", "browser_screenshot",
    "browser_click", "browser_digita", "browser_attendi",
    "browser_console", "browser_rete",
}
_PROFILI["automazione"] = set(_PROFILI["skill"]) | {"cron", "mcp"}
_PROFILI["computer"] = set(_PROFILI["skill"]) | {
    "computer_screenshot", "computer_click", "computer_drag",
    "computer_open", "computer_type", "computer_scroll",
    "computer_hotkey", "computer_clipboard", "computer_clipboard_read",
    "computer_clipboard_write", "computer_window",
    "computer_window_posizione", "computer_window_screenshot",
    "computer_screenshot_region", "computer_wait",
}
# `immagine` sta qui e non in `base`: e' un tool di dominio (genera o
# monta immagini) e il suo schema da solo costa ~1.800 token, il 17% del
# profilo minimo. Si accende quando il testo parla di immagini, foto,
# logo o montaggio, come browser e computer: chiedere di leggere un file
# non deve pagare gli schemi della grafica.
_PROFILI["immagine"] = set(_PROFILI["skill"]) | {"immagine"}


def applica_profilo(registry: ToolRegistry, profilo: str) -> None:
    """Attiva i tool del profilo specificato sul registro.

    Prima attivava e basta: un tool attivo restava attivo anche se il
    profilo successivo non lo includeva. Passando da `pieno` a `base`,
    browser e computer restavano in mano all'agente — e il profilo che
    l'utente aveva scelto non era quello che valeva.

    Ora il profilo e' LO STATO, non un'aggiunta: si disattiva tutto
    quello che non c'e' nel profilo e si attiva quello che c'e'. Il
    registro e' rifatto a ogni turno (`_esegui_turno` in `session.py`),
    quindi il profilo torna quello scelto.

    Un profilo che NON ESISTE non tocca niente. E' la differenza fra
    "l'utente ha scelto un profilo che non c'e'" (un errore da
    segnalare, e il registro resta com'era) e "l'utente ha scelto
    nessun profilo" (tutti i tool disattivati, l'agente che non puo'
    fare niente). La seconda e' un vicolo cieco: il modello chiama un
    tool, riceve "tool inesistente" e non capisce perche'.

    `run_shell` e' in tutti i profili, quindi nessun profilo lo
    toglie: la shell si puo' spegnere solo togliendola dal
    registro, e li' la decisione e' esplicita.
    """
    nomi = _PROFILI.get(profilo)
    if nomi is None:
        # profilo sconosciuto: non si tocca il registro. Scegliere
        # "nessuno" e' un'altra cosa, e si dice altrove.
        return
    for tool in registry.elenco_attivi():
        if tool.name not in nomi:
            registry.disattiva(tool.name)
    for nome in nomi:
        registry.attiva(nome)


# Profilo "auto": si parte da cosa serve, non da quale parola c'e'.
#
# La versione precedente cercava tre gruppi di sottostringhe e prendeva
# la prima che combaciava, quindi il profilo dipendeva da una parola
# qualsiasi del messaggio. Due casi veri, entrambi sbagliati:
#
# - "genera un'immagine di un gatto" conteneva "genera", che stava fra
#   le parole delle SKILL: diventava il profilo "skill". Li' `image_gen`
#   c'e', quindi per caso funzionava — ma la ragione era "genera", e
#   "genera un pdf" avrebbe portato al profilo delle procedure.
# - "apri https://esempio.it" non conteneva nessuna parola chiave: cadeva
#   su "base", che NON ha `browser_apri`. L'agente rispondeva "tool
#   inesistente" a un compito che il messaggio dichiarava per intero.
#
# Un profilo che toglie il tool che il testo richiede non e' una
# preferenza: e' una promessa rotta, e l'utente l'ha scelta proprio per
# farsi dare il minimo necessario. Qui si fa l'inverso: si riconoscono
# le CAPACITA' richieste e si prende il profilo piu' piccolo che le
# contiene tutte. Nessuna parola chiave nuova va aggiunta a occhio:
# questi gruppi sono quelli che i profili distinguono davvero.
_AUTO_BROWSER = (
    # "clic" non c'e': cliccare e' anche sul desktop, e da solo faceva
    # scattare browser + computer (cioe' pieno) per "clicca sul desktop".
    "browser", "sito", "url", "http", "https", "pagina",
    "modulo", "login", "cdp",
)
_AUTO_COMPUTER = ("desktop", "mouse", "finestra", "programma",
                  "scorri", "scroll", "tastiera", "scorciatoia", "hotkey",
                  "trascina", "drag", "doppio", "clipboard", "appunti",
                  "screenshot", "aspetta", "attesa", "attendere", "attendi",
                  "schermo", "ctrl+", "alt+", "shift+", "cmd+", "win+")
_AUTO_AUTOMAZIONE = ("cron", "schedulat", "mcp", "ogni giorno")
# Immagini: parole che dicono di un gesto grafico. "logo" non sta qui
# perche' come sottostringa vive dentro "catalogo" e "dialogo": quello
# si controlla a parola intera in `_famiglie_di_testo`.
_AUTO_IMMAGINE = ("immagine", "immagini", "foto", "fotografia",
                  "poster", "banner", "copertina", "ritaglia",
                  "ridimensiona", "watermark", "filigrana", "scontorna",
                  "sfondo", "grafica", "montaggio", "sticker",
                  "avatar", "thumbnail")
# "Collega Notion" non contiene la parola MCP, ma e' la richiesta piu'
# naturale per la skill mcp. Senza questo, il profilo restava "base" e il
# tool mcp non era nemmeno disponibile: la skill lo nominava e l'agente
# non poteva eseguirla.
_AUTO_MCP_VERBI = ("collega", "connetti", "configura", "integra")
_AUTO_MCP_SERVIZI = ("github", "gitlab", "supabase", "neon", "notion",
                     "linear", "sentry", "stripe", "datadog", "firecrawl",
                     "exa", "context7", "huggingface", "hugging face",
                     "cloudflare",
                     "airtable", "resend", "semgrep", "deepwiki", "posthog",
                     "pagerduty", "twilio", "atlassian", "clickup",
                     "netlify", "miro", "paypal", "elasticsearch",
                     "playwright", "filesystem", "unreal", "godot",
                     "blender", "unity", "freecad", "gimp", "krita",
                     "inkscape", "jetbrains", "obsidian", "postgres",
                     "mongodb", "redis", "sqlite", "grafana", "terraform",
                     "chrome", "sequential")
_AUTO_SKILL = ("skill", "procedura", "importa", "riusa", "come si fa")
_AUTO_WEB = ("cerca", "web", "storico", "passato", "internet",
             "documentazione")


def famiglia_di_tool(nome: str) -> str:
    """La famiglia di un tool ("" se non e' una famiglia di capacita').

    Una tabella sola per due usi: capire che capacita' chiede il testo
    (`profilo_per_testo`) e che capacita' era in uso nel turno prima
    (`ultimo_tool_usato`). `mcp_<server>__<tool>` e' automazione: i tool
    dei server MCP nascono a runtime, il prefisso non e' `mcp`.
    """
    n = (nome or "").strip()
    if n.startswith("browser_"):
        return "browser"
    if n.startswith("computer_"):
        return "computer"
    if n in {"cron", "mcp"} or n.startswith("mcp_"):
        return "automazione"
    if n.startswith("skill_"):
        return "skill"
    if n == "immagine":
        return "immagine"
    return ""


def ultimo_tool_usato(messaggi: Any) -> str:
    """Il nome dell'ultimo tool chiamato nella conversazione ("" se nessuno).

    Serve all'auto per "continua": senza, il turno dopo un browser ricade
    su `base` e i tool di quel browser spariscono proprio quando servono.
    """
    try:
        for m in reversed(list(messaggi or [])):
            chiamate = getattr(m, "tool_calls", None) or []
            if chiamate:
                nome = getattr(chiamate[-1], "name", "") or ""
                if nome:
                    return nome
    except Exception:  # noqa: BLE001 - l'auto non deve mai far cadere il turno
        return ""
    return ""


def _parola(t: str, parola: str) -> bool:
    """Vero se `parola` compare come parola intera, non dentro un'altra.

    Serve per "logo": come sottostringa sta dentro "catalogo" e
    "dialogo", e quelle due parole avrebbero acceso il profilo immagini a
    ogni richiesta che nominava un catalogo.
    """
    return re.search(rf"\b{parola}\b", t) is not None


def _famiglie_di_testo(t: str) -> set[str]:
    """Le famiglie di capacita' che il testo nomina."""
    famiglie: set[str] = set()
    if any(k in t for k in _AUTO_BROWSER):
        famiglie.add("browser")
    if any(k in t for k in _AUTO_IMMAGINE) or _parola(t, "logo"):
        famiglie.add("immagine")
    if any(k in t for k in _AUTO_COMPUTER):
        famiglie.add("computer")
    if any(k in t for k in _AUTO_AUTOMAZIONE):
        famiglie.add("automazione")
    if (any(v in t for v in _AUTO_MCP_VERBI)
            and any(s in t for s in _AUTO_MCP_SERVIZI)):
        famiglie.add("automazione")
    return famiglie


def profilo_per_testo(testo: str, recenti: Any = None,
                      ultimo_tool: str = "") -> str:
    """Sceglie il profilo in base a quello che l'utente chiede di fare.

    Tre segnali, in ordine di fiducia:
    - il testo di questo turno: e' la richiesta vera;
    - la finestra dei messaggi precedenti dell'utente, quando il testo non
      dice niente da solo ("e adesso?" dopo una richiesta sul browser);
    - l'ultimo tool usato, per "continua": il turno dopo un browser deve
      restare sul browser.

    Le famiglie si sommano: una sola porta il suo profilo (`browser`,
    `computer`, `automazione`, che contengono gia' `skill`), due o piu'
    insieme portano a `pieno`, l'unico che le ha tutte. Senza famiglie si
    scende alla scala del lavoro: `skill`, `ricerca`, `base`.
    """
    t = (testo or "").lower()
    famiglie = _famiglie_di_testo(t)
    contesto = ""
    if not famiglie:
        # Il contesto si guarda solo quando il turno non dice niente: un
        # messaggio che parla chiaro vale piu' di uno di due righe fa.
        contesto = " ".join(str(r) for r in (recenti or [])).lower()
        famiglie = _famiglie_di_testo(contesto)
        f = famiglia_di_tool(ultimo_tool)
        if f in {"browser", "computer", "automazione", "immagine"}:
            famiglie.add(f)
    if len(famiglie) >= 2:
        return "pieno"
    if famiglie:
        return famiglie.pop()
    t = f"{t} {contesto}"
    if any(k in t for k in _AUTO_SKILL) or famiglia_di_tool(ultimo_tool) == "skill":
        return "skill"
    if any(k in t for k in _AUTO_WEB):
        return "ricerca"
    return "base"
