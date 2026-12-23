"""Il profilo automatico: famiglia giusta, contesto, rete di sicurezza.

Perché esiste
-------------
`auto` sceglie i tool a ogni turno. Il difetto che questo test chiude:
guardava solo l'ultimo messaggio, quindi "e adesso?" o "continua" dopo un
turno di browser ricadevano su `base` e i tool sparivano a metà
conversazione. Ora legge anche la finestra dei messaggi recenti e l'ultimo
tool usato, chiede la famiglia giusta (browser, automazione, computer) e,
se il modello chiama un tool che esiste ma il profilo non lo prevede, lo
riaccende (rete di sicurezza).

Il default è `auto` per chi installa e usa così com'è: qui si verifica che
venga chiesto, che i profili di capacità esistano, che `pieno` resti
l'unione di tutti e che nessuno dei profili bassi perda quello che
promette.
"""

from __future__ import annotations

import os
import sys
import tempfile

RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RADICE)

TMP = tempfile.mkdtemp(prefix="orchestra_auto_")
os.environ["ORCHESTRA_HOME"] = os.path.join(TMP, "dati")
os.environ["ORCHESTRA_ROOT"] = os.path.join(TMP, "progetto")
os.makedirs(os.environ["ORCHESTRA_ROOT"], exist_ok=True)

from orchestra import profili  # noqa: E402
from orchestra.agent import Agent, LoopConfig  # noqa: E402
from orchestra.bots import PROFILI_VALIDI  # noqa: E402
from orchestra.cli import _config  # noqa: E402
from orchestra.tools import (  # noqa: E402
    _PROFILI, applica_profilo, default_registry, profilo_per_testo,
)
from orchestra.types import Message, ToolCall  # noqa: E402

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


r = default_registry()

print("\n[1] I profili di capacita' esistono e contengono il lavoro")
for fam in ("browser", "automazione", "computer", "immagine"):
    check(f"{fam}: la famiglia c'e'", fam in _PROFILI)
    check(f"{fam}: parte da skill", _PROFILI["skill"] <= _PROFILI[fam])
check("base non ha i tool skill", not ({"skill_cerca", "skill_leggi"} & _PROFILI["base"]))
check("ricerca ha i due tool skill di lettura",
      {"skill_cerca", "skill_leggi"} <= _PROFILI["ricerca"])
check("skill ha tutti e quattro i tool skill",
      {"skill_cerca", "skill_leggi", "skill_genera", "skill_importa"} <= _PROFILI["skill"])
check("browser ha gli 8 tool browser_*",
      len([n for n in _PROFILI["browser"] if n.startswith("browser_")]) == 8)
check("automazione ha cron e mcp", {"cron", "mcp"} <= _PROFILI["automazione"])
check("computer ha i 15 tool computer_*",
      len([n for n in _PROFILI["computer"] if n.startswith("computer_")]) == 15)
check("pieno e' ancora l'unione di tutti",
      set(r.all_names()) == _PROFILI["pieno"],
      f"mancanti: {sorted(set(r.all_names()) - _PROFILI['pieno'])}")

print("\n[2] famiglia_di_tool e ultimo_tool_usato")
for nome, fam in (
    ("browser_apri", "browser"), ("computer_click", "computer"),
    ("cron", "automazione"), ("mcp", "automazione"),
    ("mcp_github__issue", "automazione"), ("skill_leggi", "skill"),
    ("immagine", "immagine"),
    ("read_file", ""), ("web_cerca", ""), ("", ""),
):
    check(f"famiglia {nome or '(vuoto)'} -> {fam or '(nessuna)'}",
          profili.famiglia_di_tool(nome) == fam)
m_utente = Message(role="user", content="ciao")
m_tool = Message(role="assistant", content="",
                 tool_calls=[ToolCall(id="1", name="browser_apri", arguments="{}")])
check("ultimo tool letto dai messaggi",
      profili.ultimo_tool_usato([m_utente, m_tool]) == "browser_apri")
check("senza tool -> vuoto", profili.ultimo_tool_usato([m_utente]) == "")
check("messaggi None -> vuoto", profili.ultimo_tool_usato(None) == "")

print("\n[3] auto sceglie la famiglia giusta e legge il contesto")
for testo, atteso in (
    ("apri https://esempio.it e dimmi cosa c'e'", "browser"),
    ("clicca sul desktop", "computer"),
    ("ogni giorno alle 8 fai il riepilogo", "automazione"),
    ("collega Notion al mio workspace", "automazione"),
    ("usa la skill del deploy", "skill"),
    ("cerca sul web quanto costa", "ricerca"),
    ("sistema il bug in src/app.py", "base"),
    ("genera un'immagine di un gatto", "immagine"),
    ("metti il logo sulla foto", "immagine"),
    ("ritaglia la foto e ridimensionala", "immagine"),
    ("aggiorna il catalogo prodotti", "base"),
):
    check(f"'{testo[:34]}' -> {atteso}", profilo_per_testo(testo) == atteso,
          profilo_per_testo(testo))
check("finestra: 'e adesso?' dopo una richiesta di browser -> browser",
      profilo_per_testo("e adesso?",
                        recenti=["apri il sito e dimmi cosa c'e'"]) == "browser")
check("finestra: 'e adesso?' dopo un saluto -> base",
      profilo_per_testo("e adesso?", recenti=["ciao"]) == "base")
check("ultimo tool: 'continua' dopo browser_apri -> browser",
      profilo_per_testo("continua", ultimo_tool="browser_apri") == "browser")
check("ultimo tool: 'vai avanti' dopo computer_click -> computer",
      profilo_per_testo("vai avanti", ultimo_tool="computer_click") == "computer")
check("ultimo tool: 'continua' dopo skill_leggi -> skill",
      profilo_per_testo("continua", ultimo_tool="skill_leggi") == "skill")
check("ultimo tool: 'continua' dopo immagine -> immagine",
      profilo_per_testo("continua", ultimo_tool="immagine") == "immagine")
check("catalogo non e' un logo: resta base",
      profilo_per_testo("aggiorna il catalogo prodotti") == "base")
check("il testo del turno vince sulla finestra",
      profilo_per_testo("clicca sul desktop",
                        recenti=["apri il sito"]) == "computer")
check("due famiglie insieme -> pieno",
      profilo_per_testo("apri il sito e clicca sul desktop") == "pieno")
check("finestra + ultimo tool di famiglie diverse -> pieno",
      profilo_per_testo("e adesso?", recenti=["apri il sito"],
                        ultimo_tool="computer_click") == "pieno")

print("\n[4] rete di sicurezza: un tool spento dal profilo si riaccende")
reg = default_registry()
applica_profilo(reg, "base")
check("con 'base' skill_cerca non e' fra gli attivi",
      "skill_cerca" not in {t.name for t in reg.active})
ag = Agent(provider=None, registry=reg, system_prompt="SYS",
           config=LoopConfig())
testo, ok, _, _ = ag._execute_tool("skill_cerca", {"parole": "parolachiaveinesistente"})
check("tool inattivo: non risponde 'tool inesistente'",
      "tool inesistente" not in testo.lower(), testo[:120])
check("tool inattivo: viene riacceso nel registro",
      "skill_cerca" in {t.name for t in reg.active})

print("\n[5] Il default e' auto, per chi installa e usa subito")
check("LoopConfig(): tool_profile == 'auto'",
      LoopConfig().tool_profile == "auto", str(LoopConfig().tool_profile))
check("cli senza variabile: tool_profile == 'auto'",
      _config({}).tool_profile == "auto", str(_config({}).tool_profile))
check("cli con variabile esplicita: vince quella",
      _config({"ORCHESTRA_TOOL_PROFILE": "base"}).tool_profile == "base")
check("i bot accettano 'auto'", "auto" in PROFILI_VALIDI)
check("i bot accettano i profili di capacita'",
      {"browser", "automazione", "computer", "immagine"} <= set(PROFILI_VALIDI))

print("\n[6] Frasi vere dalla cronologia: skill sceglie skill, il cron"
      " nominato nel discorso non fa salire il turno")
# Le due richieste vere dell'utente sulle skill: 'auto' deve scegliere
# skill, non ripiegare su base.
FRASI_SKILL = (
    "ottimo ora lavoriamo al progetto orchestra, precisamente mi guardi le "
    "skill? sono chiare? ben fatte? ne mancano di utili per gli strumenti? "
    "o in generale ne mancano di utili?",
    "ok ottimo.. ora altra cosa.. su skill si possono aggiungere .. vedo "
    "che su opzioni ... skill c'è la possibilita di importare.. ma come "
    "funziona? metto il link di una skill e lui la scarica? tipo se la "
    "skill è su github devo darli cosa?",
)
for i, frase in enumerate(FRASI_SKILL, 1):
    scelto = profilo_per_testo(frase)
    check(f"frase skill #{i}: sceglie skill, non base",
          scelto == "skill", scelto)
    check(f"frase skill #{i}: skill_leggi e' nel profilo scelto",
          "skill_leggi" in _PROFILI[scelto])

# Le quattro frasi su servizi/hosting/wordpress: l'assistente NOMINAVA cron
# nel discorso ("nessun cron", "niente cron", "cron 03:30") parlando, non
# chiamandolo. La richiesta dell'utente non chiede niente di pianificato, e
# 'auto' deve restare bassa: salire ad automazione sarebbe un falso
# positivo (quei turni usano run_shell, che e' gia' in base).
FRASI_CRON_NEL_DISCORSO = (
    ("più che altro mi interessa sapere.. se i servizi che offriamo.. che "
     "diciamo di offrire ad enti /aziende.. sono già stati \"creati\"",
     {"base"}),
    ("ok ora tra le altre proposte che avevi detto.. quale proponi di "
     "aggiungere?", {"base", "ricerca"}),
    ("devo poter caricare anche il php quindi serve proprio un hosting "
     "gratis", {"base", "ricerca"}),
    ("ok ora altra cosa.. sempre sulla stessa macchina.. vorrei poter "
     "installare dei siti wordpress.. ma non voglio usare pannelli che o "
     "costano o fanno malanni.. puoi configurarmi la vps per poter "
     "ospitare siti worpdress? e ovviamente servirebbe poi anche un fine "
     "tuning dei servizi che installi in base ai dettagli della macchina",
     {"base"}),
)
for i, (frase, attesi) in enumerate(FRASI_CRON_NEL_DISCORSO, 1):
    scelto = profilo_per_testo(frase)
    check(f"frase cron-discorso #{i}: resta basso, non automazione",
          scelto in attesi, scelto)

# E se in uno di quei turni il modello chiedesse comunque cron, la rete di
# sicurezza lo riaccende: non serve allargare la parola chiave.
r2 = default_registry()
applica_profilo(r2, "base")
check("con 'base' cron non e' fra gli attivi",
      "cron" not in {t.name for t in r2.active})
ag2 = Agent(provider=None, registry=r2, system_prompt="SYS",
            config=LoopConfig())
testo2, _ok2, _, _ = ag2._execute_tool("cron", {"azione": "lista"})
check("cron spento dal profilo: niente 'tool inesistente'",
      "tool inesistente" not in testo2.lower(), testo2[:120])
check("cron spento dal profilo: la rete lo riaccende nel registro",
      "cron" in {t.name for t in r2.active})

print("\n" + "=" * 60)
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
    sys.exit(1)
