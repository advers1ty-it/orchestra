"""Loader e registro degli strumenti Orchestra.

Questo pacchetto raccoglie tutti i tool in moduli singoli:
- read_file, write_file, edit_file, list_dir, run_shell, processo, calculate
- memoria, web, storico, skill, browser, computer
- immagine (genera con un modello, oppure monta su una foto esistente)

default_registry() restituisce il registro completo con tutti i tool attivi.

Il prompt di sistema sta in `orchestra/prompt_sistema.py` e i profili in
`orchestra/profili.py`: qui si riesportano soltanto, perche' il codice e i
test li cercano in questo pacchetto da sempre.

Convenzione dei nomi dei parametri
----------------------------------
Nei tool di file generici — leggere, scrivere, elencare, spostare,
cancellare, confrontare, scaricare un file del progetto: read_file,
write_file, edit_file, list_dir, move_file, delete_file, compare_files,
analisi_python, find_files, search_text, scarica — il soggetto si chiama
`path`. I tool di dominio tengono il nome proprio (`percorso` in office,
`file` in calendario): li' il parametro non e' un file qualunque.
Il secondo parametro si chiama per il suo ruolo — `content`, `pattern`,
`destinazione` (dove finisce, in move_file), `altro` (l'altro file, in
compare_files), `trova`/`sostituisci` — mai una lettera o un `da`: un
nome che dice il ruolo si legge da solo, e `destinazione` in un
confronto sarebbe una bugia (compare_files non scrive niente).
Il controllo sta in `tests/test_tool_contratto.py`, sezione [4].
Un tool che risolve percorsi con `_safe_path` lo dichiara nel costruttore
`Tool` con `usa_safe_path=True`: e' il flag che dice "sono un tool di
file", senza doverlo indovinare dal sorgente dell'handler.

E' una regola per chi scrive i tool, non un'istruzione per il modello:
il modello i nomi dei parametri li legge nello schema di ogni tool, e
ripetere la convenzione in ogni description o nel prompt di sistema
costerebbe token a ogni richiesta per dire una cosa che i nomi dicono
gia'.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Root del progetto e guardie di percorso
# ---------------------------------------------------------------------------

# La cartella di lavoro vera non si definisce qui: si riesporta da
# `._guard`, che la rivaluta a ogni chiamata (progetto attivo del thread,
# poi ORCHESTRA_ROOT, poi <cartella dati>/lavoro).
#
# Prima in questo file c'era una `_root()` locale che restituiva
# `Path(__file__).parent.parent`, cioe' `orchestra/`, e OMBREGGIAVA quella
# di `_guard`. Tutti i tool che fanno `from . import _root` — screenshot,
# browser, computer, immagine — risolvevano i percorsi relativi DENTRO il
# pacchetto: `screenshot_view("foto.png")` rispondeva "non trovo" su un
# file che esisteva nella cartella di lavoro, e gli screenshot finivano
# dentro l'installazione (in un `pip install`, dentro `site-packages`, che
# e' di sola lettura). Due funzioni con lo stesso nome e due significati
# diversi sono il difetto, non la cura: qui si riesporta quella giusta.
from ._guard import _root  # noqa: E402,F401


# Il gate vero sta in ._guard: qui si riesporta solo, perche' webapp lo
# importa da qui (`from .tools import set_permission_gate`). La versione
# booleana che stava qui prima intercettava la chiamata e il gate vero
# restava None: tutti i tool negavano all'istante senza mai chiedere.
from ._guard import set_permission_gate  # noqa: E402,F401

# Le guardie della shell, riesportate perche' i test e il resto del
# codice le cercano da qui: sono il cuore del "la shell non esce
# dalla cartella di lavoro", e una funzione che sta in un posto e
# viene cercata in un altro e' una funzione che non si trova.
from ._guard import (  # noqa: E402,F401
    _check_shell_access,
    _detect_posix_shell,
)


# ---------------------------------------------------------------------------
# Import dei tool dai moduli singoli
# ---------------------------------------------------------------------------

from .read_file import tool_read_file  # noqa: E402
from .write_file import tool_write_file  # noqa: E402
from .edit_file import tool_edit_file  # noqa: E402
from .list_dir import tool_list_dir  # noqa: E402
from .move_file import tool_move_file  # noqa: E402
from .delete_file import tool_delete_file  # noqa: E402
from .compare_files import tool_compare_files  # noqa: E402
from .git import tool_git  # noqa: E402
from .ricerca import tool_find_files, tool_search_text  # noqa: E402
from .analisi_python import tool_analisi_python  # noqa: E402
from .esegui_test import tool_run_tests  # noqa: E402
from .ask_user import tool_ask_user  # noqa: E402
from .piano import tool_proponi_piano  # noqa: E402
from .run_shell import tool_run_shell  # noqa: E402
from .processo import tool_processo  # noqa: E402
from .calculate import tool_calculate  # noqa: E402
from .memoria import tool_memoria  # noqa: E402
from .progetti import tool_progetti  # noqa: E402
from .web import tool_web_cerca, tool_web_leggi  # noqa: E402
from .scarica import tool_scarica  # noqa: E402
from .pulizia import tool_pulizia  # noqa: E402
from .storico import tool_storico_cerca  # noqa: E402
from .cron import tool_cron  # noqa: E402
from .email import tool_email  # noqa: E402
from .telegram import tool_telegram  # noqa: E402
from .calendario import tool_calendario  # noqa: E402
from .rubrica import tool_rubrica  # noqa: E402
from .office import tool_office  # noqa: E402
from .mcp import tool_mcp  # noqa: E402
from .skill import (
    tool_skill_cerca,
    tool_skill_leggi,
    tool_skill_genera,
    tool_skill_importa,  # noqa: E402
)
from .browser import (
    tool_browser_apri,
    tool_browser_render,
    tool_browser_screenshot,
    tool_browser_click,
    tool_browser_digita,
    tool_browser_attendi,
    tool_browser_console,
    tool_browser_rete,  # noqa: E402
)
from .screenshot import tool_screenshot_view  # noqa: E402
from .immagine import tool_immagine  # noqa: E402
from .computer import (
    tool_computer_screenshot,
    tool_computer_click,
    tool_computer_drag,
    tool_computer_open,
    tool_computer_type,
    tool_computer_scroll,
    tool_computer_hotkey,
    tool_computer_clipboard,
    tool_computer_clipboard_read,
    tool_computer_clipboard_write,
    tool_computer_window,
    tool_computer_window_posizione,
    tool_computer_window_screenshot,
    tool_computer_screenshot_region,
    tool_computer_wait,  # noqa: E402
)

# ---------------------------------------------------------------------------
# Tool e ToolRegistry
# ---------------------------------------------------------------------------
# Le classi vere stanno in `types.py`: la definizione dei dati (campi di
# `Tool`, stato e comportamento del registro) vive in un posto solo.
#
# Qui restano i nomi italiani che il codice usa da sempre (`registra`,
# `attiva`, `elenco_attivi`) come adattatori di poche righe. Prima erano
# due classi complete con lo stesso nome e due API: `policy.py` doveva
# provare `hasattr(registro, "elenco_attivi")` per capire quale delle due
# avesse in mano, e chi chiamava `n in registro` funzionava con una e
# sollevava TypeError con l'altra.

from ..types import Tool  # noqa: E402
from ..types import ToolRegistry as _ToolRegistry  # noqa: E402


class ToolRegistry(_ToolRegistry):
    """Il registro di `types`, con i nomi italiani sopra.

    Adattatori, non una seconda implementazione: `_tools`, `_active`,
    `register`, `active`, `api_payload` e il resto vengono dalla classe
    base. Quello che cambia sono i nomi italiani e due tolleranze:
    `registra` sostituisce il doppione (dove `register` solleva) e
    `attiva` accetta un nome non registrato (dove `activate` solleva).
    """

    def registra(self, tool: Tool) -> None:
        """Registra il tool, sostituendo se il nome c'e' gia', e lo attiva.

        `register` della base rifiuta il doppione (ed e' giusto: un nome
        doppio e' quasi sempre un errore). Questa API no, e la differenza
        e' voluta: i server MCP si riconnettono e riregistrano gli stessi
        nomi, e la registrazione dei tool in `default_registry` deve
        restare idempotente.

        Attiva anche il tool: e' lo stesso default di `register`. Chi
        registra per tenerlo spento usa `register(..., active=False)`
        sul nome inglese.
        """
        self._tools[tool.name] = tool
        self._active.add(tool.name)

    def attiva(self, *nomi: str) -> None:
        """Attiva i nomi dati, anche se non sono (ancora) registrati.

        Non solleva: `applica_profilo` attiva ogni nome di un profilo, e
        un profilo che nomina un tool assente non deve far fallire il
        turno. Un nome senza tool resta in `_active` e `active` lo
        filtra, come faceva l'implementazione di prima.
        """
        self._active.update(nomi)

    # Stesso metodo della base sotto il nome italiano: nessuna logica
    # duplicata da tenere allineata.
    disattiva = _ToolRegistry.deactivate

    def elenco_attivi(self) -> list[Tool]:
        return self.active

    def nomi_attivi(self) -> list[str]:
        return sorted(self._active)


# ---------------------------------------------------------------------------
# Prompt di sistema e profili: riesportati, non definiti qui
# ---------------------------------------------------------------------------
# Il prompt e' contenuto (`orchestra/prompt_sistema.py`), i profili sono una
# scelta di capacita' (`orchestra/profili.py`). Stavano in questo file
# insieme alle guardie, ai 25 import dei tool e al registro: quattro
# responsabilita' in un modulo importato da tutto, e il prompt non era
# provabile in isolamento.
#
# I nomi restano raggiungibili da `orchestra.tools` perche' il codice e i
# test li hanno sempre cercati qui (e `orchestra/__init__.py` riesporta
# `SYSTEM_PROMPT` da qui): un'estrazione non deve spostare i nomi pubblici.
from ..profili import (  # noqa: E402,F401  # riesportati: i nomi pubblici restano qui
    _PROFILI,
    applica_profilo,
    profilo_per_testo,
)
from ..prompt_sistema import SYSTEM_PROMPT  # noqa: E402,F401  # riesportato: lo cerca orchestra/__init__

# ---------------------------------------------------------------------------
# default_registry
# ---------------------------------------------------------------------------

def default_registry() -> ToolRegistry:
    """Restituisce il registro con tutti i tool registrati, e ATTIVI.

    Nessun profilo viene applicato: un profilo e' una scelta, e chi la
    fa' la dichiara. "base" applicato qui disattivava i tool skill, i
    browser e i computer, e restava in vigore per sempre anche quando il
    chiamante ne chiedeva un altro (o nessuno). Vedere il commento poco
    sotto, che spiega perche' la riga c'era e perche' non c'e' piu'.
    """
    registry = ToolRegistry()

    # Ogni tool viene registrato, e `registra` lo attiva: lo stato di
    # partenza e' "tutti attivi".
    #
    # L'attivazione era un atto separato che faceva "base" (il profilo
    # applicato qui sotto). Se togli il profilo e lasci la sola
    # registrazione senza attivare, il registro ha tutti i tool e nessuno
    # attivo — che e' peggio del difetto che stai correggendo: il modello
    # non trova niente, e il sintomo e' lo stesso.
    #
    # Attivare qui NON significa "per sempre": un profilo scelto a mano
    # (applica_profilo) continua a poter disattivare quello che non
    # contiene, e session.py riapplica il profilo scelto a ogni turno.
    # "Attivo qui" vuol dire "attivo finche' nessuno dice il contrario".
    for tool in (tool_read_file(), tool_write_file(), tool_edit_file(),
                 tool_list_dir(), tool_move_file(), tool_delete_file(),
                 tool_compare_files(), tool_git(), tool_search_text(),
                 tool_find_files(),
                 tool_analisi_python(), tool_run_tests(),
                 tool_ask_user(), tool_proponi_piano(),
                 tool_run_shell(), tool_processo(), tool_calculate(),
                 tool_memoria(), tool_progetti(),
                 tool_web_cerca(), tool_web_leggi(),
                 tool_scarica(), tool_pulizia(),
                 tool_storico_cerca(), tool_cron(),
                 tool_skill_cerca(), tool_skill_leggi(),
                 tool_skill_genera(), tool_skill_importa(),
                 tool_browser_apri(), tool_browser_render(),
                 tool_browser_screenshot(), tool_browser_click(),
                 tool_browser_digita(), tool_browser_attendi(),
                 tool_browser_console(), tool_browser_rete(),
                 tool_screenshot_view(),
                 tool_immagine(),
                 tool_computer_screenshot(), tool_computer_click(),
                 tool_computer_drag(),
                 tool_computer_open(), tool_computer_type(),
                 tool_computer_scroll(), tool_computer_hotkey(),
                 tool_computer_clipboard(), tool_computer_clipboard_read(),
                 tool_computer_clipboard_write(), tool_computer_window(),
                 tool_computer_window_posizione(),
                 tool_computer_window_screenshot(),
                 tool_computer_screenshot_region(), tool_computer_wait(),
                 tool_mcp(), tool_email(), tool_telegram(),
                 tool_calendario(), tool_rubrica(), tool_office()):
        registry.registra(tool)

    # NESSUN profilo applicato qui. Prima si applicava "base", e
    # aveva due difetti:
    #
    # 1. "base" DISATTIVA i tool che non contiene (i 4 tool skill, i
    #    browser, i computer). Applica_profilo non e' un'aggiunta: e' lo
    #    STATO del registro. Quindi i tool skill finivano registrati ma
    #    disattivati, e il prompt di sistema li prometteva lo stesso
    #    (agent.py chiama skills.Indice().prompt() a ogni turno: li
    #    elenca con le righe "skill_leggi <nome>" e "skill_cerca"). Il
    #    modello leggeva l'istruzione, la eseguiva, e riceveva "tool
    #    inesistente": un'istruzione che il sistema stesso ha scritto e
    #    che il sistema rende impossibile da seguire.
    #
    # 2. Il profilo "base" restava lì per sempre, anche quando il
    #    chiamante diceva il contrario. LoopConfig.tool_profile=None
    #    significa "registro intatto" (agent.py lo documenta) e
    #    webapp.py passa None per default: allora session.py non
    #    applica NESSUN profilo e si aspetta il registro intatto. Ma
    #    "base" era gia' stato applicato qui, una volta sola, al momento
    #    della costruzione. Il profilo che valeva era un altro da quello
    #    che il resto del codice credeva.
    #
    # Il registro completo e' quello che i tool registrati fanno: sono
    # attivi. Chi vuole un profilo, lo chiede esplicitamente con
    # applica_profilo() — e lo fa' nel posto giusto, che e' a ogni
    # turno (session.py) e non una volta sola alla costruzione.
    try:
        from .. import mcp as _mcp_mod
        _mcp_mod.registra_tool_nel_registro(registry)
    except Exception:  # noqa: BLE001
        pass
    return registry


# La migrazione da `orchestra/tools.py` a `orchestra/tools/` non sta qui.
#
# C'era una `_pulizia_tools_obsoleti()` eseguita all'import di questo
# pacchetto: cancellava un file dentro `orchestra/` come effetto
# collaterale di un `import`. Due difetti, il secondo peggiore del primo:
# un modulo che importa non deve scrivere sul disco, e una libreria che
# cancella file all'import e' esattamente cio' che un antivirus, un
# pacchetto congelato o un utente prudente hanno ragione a fermare.
#
# La stessa pulizia esiste dove serve il contrario di un import: all'avvio
# dell'app (`webapp.OrchestraApp._pulizia_tools_obsoleti`), che e' il punto
# in cui l'utente ha gia' deciso di far girare Orchestra e la cartella di
# installazione e' la sua. La' non e' un effetto nascosto, e' una
# riparazione dichiarata.
