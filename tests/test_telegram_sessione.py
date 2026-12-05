"""I comandi Telegram visti dal lato della sessione.

Il ponte, da solo, sa chi ha scritto e cosa rispondere; non sa fermare
un turno ne' cambiare un modello. Qui si prova quella meta', con una
sessione finta: nessun provider, nessuna chiave, nessuna rete.

Le cose che contano sono tre. `/stop` deve fermare un turno che dal
telefono non si fermerebbe altrimenti. `/modello` non deve poter
scrivere nel bot un nome che non esiste: un modello inventato non
risponde 400, costruisce un client valido che fallisce alla prima
chiamata, e sembra un problema di rete. E lo stato che si manda su
Telegram deve dire cosa sta succedendo, non ripetere il log del turno.
"""

import os
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

os.environ["ORCHESTRA_HOME"] = tempfile.mkdtemp(prefix="orch_tgc_")

import orchestra.bots as bots_mod  # noqa: E402
import orchestra.domande as domande  # noqa: E402
import orchestra.nous_auth as nous_auth  # noqa: E402
import orchestra.telegram as tg  # noqa: E402
import orchestra.webapp as webapp  # noqa: E402
from orchestra import session as session_mod  # noqa: E402


# Sul computer di chi sviluppa puo' esserci un collegamento Nous vero (il
# token sta in un file, non nell'env): un test che elenca i servizi
# cambierebbe risultato da una macchina all'altra. Qui "collegato" vuol
# dire solo "la chiave e' nel dizionario che il test ha costruito".
nous_auth.get_nous_credentials = lambda _env=None: ("", "")

PASS, FAIL = [], []


def check(nome, cond, dettaglio=""):
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" -- {dettaglio}" if dettaglio and not cond else ""))


def cp(testo):
    """Un testo stampabile: la console di Windows non e' UTF-8.

    Il menu dei modelli contiene il segno di spunta, che in cp1252 non
    esiste: un test che fallisce non deve morire mentre scrive perche'
    ha fallito.
    """
    return str(testo).encode("cp1252", "replace").decode("cp1252")


class Stato:
    def __init__(self):
        self.messages = []


class Agente:
    def __init__(self):
        self.state = Stato()
        self.modalita_piano = False


class BridgeEventiFinto:
    """Il `bridge` di una Session: qui vive `stream`, come in EventBridge.

    Prima questo metodo stava sulla sessione finta, e la sessione vera non
    ce l'ha: il finto era piu' generoso del vero, quindi il turno Telegram
    passava i test e moriva in chat con "'Session' object has no attribute
    'stream'". Un finto che offre un metodo che il vero non ha non prova
    niente.
    """

    def __init__(self, sessione):
        self.sessione = sessione

    def stream(self, timeout=0.4):
        sess = self.sessione

        def genera():
            while True:
                if sess.eventi:
                    ev = sess.eventi.pop(0)
                    if ev.get("kind") == "idle":
                        sess.busy = False
                    yield ev
                    if ev.get("kind") == "idle":
                        return
                    continue
                # Come il bridge vero: uno stream non finisce da solo,
                # manda keepalive finche' qualcuno non chiude.
                yield {"kind": "keepalive", "data": {}, "seq": -1, "ts": 0}

        return genera()


class SessioneFinta:
    """Quello che le funzioni Telegram usano di una Session, e niente altro."""

    def __init__(self):
        self.busy = False
        self.bridge = BridgeEventiFinto(self)
        self.modello = "gpt-4o-mini"
        self.agent = Agente()
        self.steer_chiamate = []
        self.cancellata = False
        self.resettata = False
        self.coda_piena = False
        self.testo = ""
        self.allegati = None
        self.eventi = []
        self.mandato = False
        self.canale = ""
        self._riepilogo = {}

    def modello_in_uso(self):
        return self.modello

    def riepilogo(self):
        return dict(self._riepilogo)

    def steer(self, testo):
        if self.coda_piena:
            return False
        self.steer_chiamate.append(testo)
        return True

    def cancel(self):
        self.cancellata = True
        return True

    def reset(self):
        if self.busy:
            raise RuntimeError("sessione occupata")
        self.resettata = True

    def send(self, testo, allegati=None, canale=""):
        if self.busy:
            return False
        self.busy = True
        self.mandato = True
        self.testo = testo
        self.allegati = allegati
        self.canale = canale
        return True


class Messaggio:
    def __init__(self, role, content):
        self.role = role
        self.content = content


class CatalogoFinto:
    def __init__(self, modelli):
        self.models = {m: object() for m in modelli}


def app_finta(sessione=None):
    app = webapp.OrchestraApp.__new__(webapp.OrchestraApp)
    app.env = {"ORCHESTRA_PROVIDER": "openrouter",
               "ORCHESTRA_MODEL": "gpt-4o-mini"}
    app._bots_runtime = {}
    app._catalog_per_provider = {
        "openrouter": CatalogoFinto(["gpt-4o-mini", "gpt-4o",
                                     "claude-3-5-sonnet"])}
    sess = sessione or SessioneFinta()
    app._sessione_bot = lambda _b: sess
    app.sessione = sess
    return app, sess


bot = bots_mod.crea(nome="Prova")
app, sess = app_finta()

print("\n[1] scegliere un modello da un nome scritto a mano")
check("un nome esatto si trova",
      webapp._scegli_modello("gpt-4o-mini",
                             ["gpt-4o-mini", "gpt-4o"]) == ("gpt-4o-mini", ""))
check("le maiuscole non contano",
      webapp._scegli_modello("GPT-4o",
                             ["gpt-4o-mini", "gpt-4o"]) == ("gpt-4o", ""))
check("un pezzo di nome basta se ne resta uno",
      webapp._scegli_modello("sonnet",
                             ["gpt-4o", "claude-3-5-sonnet"])[0]
      == "claude-3-5-sonnet")
ambiguo, errore = webapp._scegli_modello("gpt-4", ["gpt-4o-mini", "gpt-4o"])
check("un nome ambiguo non si indovina", ambiguo == "" and "gpt-4o" in errore,
      errore)
vuoto, errore2 = webapp._scegli_modello("pippo", ["gpt-4o-mini"])
check("un nome che non esiste viene rifiutato", vuoto == "" and "pippo" in errore2,
      errore2)
check("senza catalogo si accetta, lo dira' chi chiama",
      webapp._scegli_modello("qualsiasi-cosa", []) == ("qualsiasi-cosa", ""))

print("\n[2] la coda del testo per il messaggio di stato")
check("un testo corto resta com'e'", webapp._coda("ciao", 100) == "ciao")
lungo = "prima parte che non serve piu' " + "parola " * 60
coda = webapp._coda(lungo, 40)
check("un testo lungo si taglia dalla testa", coda.startswith("..."), coda[:20])
check("e non supera il limite chiesto", len(coda) <= 43, str(len(coda)))
check("senza tagliare una parola a meta'",
      coda.endswith("parola"), coda[-12:])

print("\n[3] /stop ferma un turno, e non lo inventa se non c'e'")
sess.busy = False
risposta = app.telegram_comando(bot["id"], "stop")
check("senza turno in corso lo dice",
      "Nessun turno" in risposta and "/scollega" in risposta, risposta)
check("e non chiama cancel", sess.cancellata is False)
sess.busy = True
risposta = app.telegram_comando(bot["id"], "stop")
check("con un turno in corso lo ferma", sess.cancellata is True, risposta)
sess.busy = False

print("\n[4] /steer: solo dentro un turno, e mai oltre la coda")
risposta = app.telegram_comando(bot["id"], "steer", "")
check("senza testo spiega l'uso", "Uso: /steer" in risposta, risposta)
risposta = app.telegram_comando(bot["id"], "steer", "vai piano")
check("fuori da un turno non accoda", "Nessun turno" in risposta, risposta)
check("e non chiama steer", sess.steer_chiamate == [],
      str(sess.steer_chiamate))
check("fuori da un turno non prende nemmeno il testo",
      "vai piano" not in str(sess.steer_chiamate), str(sess.steer_chiamate))
sess.busy = True
risposta = app.telegram_comando(bot["id"], "steer", "vai piano")
check("dentro un turno la guida arriva",
      sess.steer_chiamate == ["vai piano"], str(sess.steer_chiamate))
check("e la risposta lo dice", "Guida inviata" in risposta, risposta)
sess.coda_piena = True
risposta = app.telegram_comando(bot["id"], "steer", "ancora")
check("a coda piena lo dice invece di perdere il messaggio",
      "piena" in risposta, risposta)
sess.coda_piena = False
sess.busy = False

print("\n[5] /nuova non butta via un turno in corso")
sess.busy = True
risposta = app.telegram_comando(bot["id"], "nuova")
check("con un turno in corso rifiuta", "/stop" in risposta, risposta)
check("e non resetta", sess.resettata is False)
sess.busy = False
risposta = app.telegram_comando(bot["id"], "nuova")
check("a sessione ferma resetta", sess.resettata is True, risposta)
check("e lo dice", "Nuova conversazione" in risposta, risposta)

print("\n[6] /modello: il menu a bottoni, e nessun nome inventato")
modulo = app.telegram_comando(bot["id"], "modello")
check("senza argomento si apre il menu", isinstance(modulo, dict), cp(modulo))
righe_menu = (modulo.get("tastiera") if isinstance(modulo, dict) else None) or []
check("i modelli sono pulsanti, non una riga di nomi",
      len(righe_menu) == 3, str(len(righe_menu)))
check("il modello in uso e' segnato e viene per primo",
      bool(righe_menu) and "gpt-4o-mini" in righe_menu[0][0]["testo"],
      cp(righe_menu))
pulsanti = [v for riga in righe_menu for v in riga]
check("i pulsanti portano un indice, non il nome del modello",
      bool(pulsanti) and all(v["dati"].startswith("m:openrouter:")
                             for v in pulsanti), cp(pulsanti))
check("e il testo dice che si tocca",
      "Tocca un modello" in str((modulo or {}).get("testo", "")), cp(modulo))
risposta = app.telegram_comando(bot["id"], "modello", "modello-inventato")
check("un modello inventato viene rifiutato",
      "inventato" in risposta and "Nessun modello" in risposta, risposta)
check("e il bot resta com'era",
      (bots_mod.per_id(bot["id"]) or {}).get("modello", "") == "",
      str((bots_mod.per_id(bot["id"]) or {}).get("modello")))
risposta = app.telegram_comando(bot["id"], "modello", "sonnet")
salvato = (bots_mod.per_id(bot["id"]) or {}).get("modello", "")
check("un pezzo di nome non ambiguo cambia il modello",
      salvato == "claude-3-5-sonnet", salvato)
check("e lo dice", "Modello cambiato" in risposta, risposta)
sess.busy = True
risposta = app.telegram_comando(bot["id"], "modello", "gpt-4o")
check("a turno in corso non cambia niente", "turno in corso" in risposta,
      risposta)
sess.busy = False
# L'indice e' quello alfabetico del catalogo: "claude-3-5-sonnet" e' il
# primo. Un pulsante vecchio deve continuare a puntare allo stesso
# modello anche dopo che quello in uso e' cambiato.
risposta = app.telegram_comando(bot["id"], "modello", "cb:m:openrouter:0")
check("toccare un modello lo salva senza scriverne il nome",
      (bots_mod.per_id(bot["id"]) or {}).get("modello") == "claude-3-5-sonnet",
      str((bots_mod.per_id(bot["id"]) or {}).get("modello")))
check("e la conferma lo dice", "Modello cambiato" in risposta, cp(risposta))

print("\n[7] /stato dice le tre cose utili, non il log")
risposta = app.telegram_comando(bot["id"], "stato")
check("c'e' il modello in uso", "gpt-4o-mini" in risposta, risposta)
check("c'e' il provider", "openrouter" in risposta, risposta)
check("e se sta lavorando", "libero" in risposta, risposta)
sess.busy = True
check("quando lavora lo dice", "al lavoro" in app.telegram_comando(
    bot["id"], "stato"))
sess.busy = False

print("\n[8] il turno su Telegram: eventi -> una riga di stato")
app, sess = app_finta()
# Il contratto che il primo giro in chat ha violato: gli eventi si leggono
# dal bridge, e la Session non offre un `stream()` suo. Se il finto se lo
# inventasse, questo blocco tornerebbe verde su un metodo che il vero non ha.
check("la sessione finta non inventa un metodo che Session non ha",
      hasattr(sess.bridge, "stream") and not hasattr(sess, "stream"),
      "gli eventi stanno su bridge.stream")
sess.eventi = []
testi = []


def send_con_eventi(testo, allegati=None, canale=""):
    sess.busy = True
    sess.mandato = True
    sess.testo = testo
    sess.allegati = allegati
    sess.canale = canale
    sess.agent.state.messages = [Messaggio("user", testo),
                                 Messaggio("assistant", "Ho letto i test.")]
    sess.eventi = [
        {"kind": "thinking", "data": {"iteration": 2}},
        {"kind": "ragionamento", "data": {"testo": "devo guardare i test"}},
        {"kind": "tool_start", "data": {"name": "run_shell"}},
        {"kind": "contenuto", "data": {"testo": "Ho letto i test"}},
        {"kind": "idle", "data": {"busy": False}},
    ]
    return True


sess.send = send_con_eventi
visti_stato = []


def avanz(testo, azione=None):
    visti_stato.append((testo, azione))


risposta = app.telegram_turno(bot["id"], "leggi i test", None, avanz)
# Il turno deve dire alla sessione da dove arriva: senza, l'agente non ha
# nessun modo di sapere che sta scrivendo su Telegram, e nega di esserci
# mentre la risposta viaggia proprio su quel ponte.
check("il turno dice alla sessione che arriva da Telegram",
      str(getattr(sess, "canale", "")).startswith("Telegram"),
      str(getattr(sess, "canale", "")))
testi = [t for t, a in visti_stato if a is None]
azioni_viste = [a for _t, a in visti_stato if a]
# Il turno adesso torna anche i file prodotti (`{testo, file}`): il testo
# resta l'ultima frase dell'assistente, e i file si controllano a parte.
check("la risposta finale e' l'ultima dell'assistente",
      (risposta or {}).get("testo") == "Ho letto i test.", risposta)
check("e dice quali file ha prodotto", "file" in (risposta or {}), risposta)
check("il turno ha visto il testo giusto", sess.testo == "leggi i test",
      sess.testo)
check("lo stato e' stato aggiornato mentre girava", bool(testi), str(len(testi)))
primo = testi[0] if testi else ""
insieme = "\n".join(testi)
check("lo stato nomina il bot", "Prova" in primo, primo)
check("e il giro", "giro 2" in primo, primo)
check("il tool che parte e' un'azione a se'",
      any("run_shell" in a for a in azioni_viste), cp(str(azioni_viste)))
check("senza incollare tutto il ragionamento",
      "pensa:" in insieme and all(len(t) < 600 for t in testi),
      str([len(t) for t in testi]))

print("\n[21] il servizio scelto nel menu /modello non si perde per strada")
# Il menu fa scegliere PRIMA il servizio e POI il modello, e il difetto
# era proprio qui: si salvava il modello e non il servizio, quindi il
# "modello cambiato" era vero e /stato mostrava quello di prima, perche'
# la sessione successiva lo chiedeva al servizio vecchio (dove quell'id
# non esiste) e ripiegava su un altro. Due cose vere, e nessuna delle due
# era quello che l'utente aveva chiesto.
app.telegram_modelli = lambda _p: ["flint-v1.0:free", "gpt-4o"]
esito_servizio = app.telegram_comando(bot["id"], "modello",
                                      "cb:m:groq:0")
salvato = bots_mod.per_id(bot["id"]) or {}
check("il servizio toccato prima del modello resta",
      salvato.get("provider") == "groq", str(salvato.get("provider")))
check("e il modello salvato e' quello di quel servizio",
      salvato.get("modello") == "flint-v1.0:free",
      str(salvato.get("modello")))
check("la conferma dice anche su quale servizio",
      "groq" in esito_servizio.lower(), cp(esito_servizio))
bots_mod.aggiorna(bot["id"], modello=sess.modello)

print("\n[22] una foto a un modello che non la legge non parte")
# Flint e' text-only: dichiarato dal servizio, scritto nel catalogo. Da
# Telegram il controllo non c'era, quindi la foto partiva lo stesso e il
# modello rispondeva con sicurezza a una domanda su un'immagine che non
# aveva ricevuto.
from types import SimpleNamespace  # noqa: E402


class CatalogoVisione:
    def __init__(self):
        self.models = {
            "cieco": SimpleNamespace(
                info=SimpleNamespace(supports_vision=False)),
            "vede": SimpleNamespace(
                info=SimpleNamespace(supports_vision=True)),
            # I due che possono essere proposti: uno con la vista e
            # gratis, uno gratis ma con poco contesto, uno a pagamento.
            "gratis-vl": SimpleNamespace(
                info=SimpleNamespace(supports_vision=True, is_free=True,
                                     context_length=1_000_000)),
            "gratis-piccolo": SimpleNamespace(
                info=SimpleNamespace(supports_vision=True, is_free=True,
                                     context_length=8_000)),
            "caro-vl": SimpleNamespace(
                info=SimpleNamespace(supports_vision=True, is_free=False,
                                     context_length=2_000_000)),
            # Anonimo e in prova: dichiara tutto e non e' un rimedio su cui
            # contare (crouton-alpha dichiara le immagini e non le vede).
            # Contesto enorme, cosi' senza il filtro arriverebbe primo.
            "stealth/nuovo-alpha": SimpleNamespace(
                info=SimpleNamespace(supports_vision=True, is_free=True,
                                     context_length=4_000_000)),
            # Gratis, con la visione ma senza tool-calling: risponderebbe
            # a una foto e non saprebbe lavorare.
            "senza-tool": SimpleNamespace(
                info=SimpleNamespace(supports_vision=True, is_free=True,
                                     supports_tools=False,
                                     context_length=3_000_000)),
            "boh": object(),  # il catalogo non dichiara niente
        }


app._carica_catalogo = lambda forza=False: CatalogoVisione()
# Il blocco [21] ha lasciato il bot su groq: qui lo si riporta al
# servizio dell'applicazione. Il consiglio propone modelli del SERVIZIO
# in uso — un id di un altro servizio e' un comando che non trova
# niente — e nella cache c'e' solo quello che serve a questo blocco.
bots_mod.aggiorna(bot["id"], provider="openrouter")
app._catalog_per_provider = {"openrouter": CatalogoVisione()}
sess.modello = "cieco"
mandati = []
sess.send = lambda *_a, **_k: mandati.append(1) or True
allegato_foto = SimpleNamespace(immagini=["data:image/jpeg;base64,AAAA"])
rifiuto = app.telegram_turno(bot["id"], "cosa vedi?", [allegato_foto])
check("un modello senza vista lo dice invece di indovinare",
      isinstance(rifiuto, str) and "non legge le immagini" in rifiuto,
      cp(str(rifiuto)))
check("e non manda il turno", mandati == [], str(len(mandati)))
# Un rifiuto che non dice cosa fare lascia l'utente a cercare fra
# centinaia di modelli. La proposta e' la strada per uscirne.
check("e propone un modello gratis che la legge, gia' come comando",
      "gratis-vl" in str(rifiuto) and "/modello" in str(rifiuto),
      cp(str(rifiuto)))
check("proponendo solo modelli del servizio in uso",
      app.modelli_vision_gratis("openrouter", 3) == ["gratis-vl",
                                                    "gratis-piccolo"]
      and app.modelli_vision_gratis("un-altro-servizio", 3) == [],
      str(app.modelli_vision_gratis("un-altro-servizio", 3)))
check("senza proporre quello a pagamento (ne' un altro cieco)",
      "caro-vl" not in str(rifiuto) and "cieco" not in str(rifiuto).replace(
          "cieco non legge", ""), cp(str(rifiuto)))
check("ne' un modello stealth in prova, ne' uno senza tool-calling",
      "stealth/" not in str(rifiuto) and "senza-tool" not in str(rifiuto),
      cp(str(rifiuto)))
check("i candidati sono solo gratis con la vista, i piu' capienti prima",
      app.modelli_vision_gratis("", 3) == ["gratis-vl", "gratis-piccolo"],
      str(app.modelli_vision_gratis("", 3)))
check("dalla finestra il consiglio nomina il menu, non un comando",
      "menu in alto" in app.consiglio_visione()
      and "/modello" not in app.consiglio_visione(),
      cp(app.consiglio_visione()))
check("e su Telegram propone il comando pronto da toccare",
      "/modello gratis-vl" in app.consiglio_visione(da_telegram=True),
      cp(app.consiglio_visione(da_telegram=True)))
# Senza nessun candidato il consiglio resta una frase, non una riga
# vuota: meglio dire "scegline un altro" che non dire niente.
_app_vuota, _ = app_finta()
_app_vuota._catalog_per_provider = {}
_app_vuota._carica_catalogo = lambda forza=False: SimpleNamespace(models={})
check("senza candidati il consiglio non resta muto",
      "menu in alto" in _app_vuota.consiglio_visione(),
      cp(_app_vuota.consiglio_visione()))
check("e su Telegram manda comunque a /modello",
      "/modello" in _app_vuota.consiglio_visione(da_telegram=True),
      cp(_app_vuota.consiglio_visione(da_telegram=True)))
check("il catalogo sa che un altro modello le legge",
      app.modello_legge_immagini(SimpleNamespace(
          modello_in_uso=lambda: "vede")) is True)
check("un modello che il catalogo non conosce non si blocca",
      app.modello_legge_immagini(SimpleNamespace(
          modello_in_uso=lambda: "boh")) is None)
check("senza immagini il controllo non c'entra",
      app.modello_legge_immagini(sess) is False)

# La scheda puo' mentire. `stealth/crouton-alpha` dichiara di leggere le
# immagini e, provato, ha risposto come se la foto non ci fosse: una
# smentita registrata vale piu' della scheda, che e' l'unica cosa che il
# servizio dichiara. Senza questo, il rifiuto non scattava e la foto
# arrivava a un modello che non la vedeva.
_mentito = SimpleNamespace(modello_in_uso=lambda: "stealth/crouton-alpha")
check("una scheda smentita da una prova non viene creduta",
      app.modello_legge_immagini(_mentito) is False)
check("e il motivo e' una frase pronta, non un booleano",
      "non le ha viste" in app.vista_smentita(_mentito),
      cp(app.vista_smentita(_mentito)))
check("per un modello normale non c'e' nessuna smentita",
      app.vista_smentita(SimpleNamespace(
          modello_in_uso=lambda: "vede")) == "")

# Lo stesso id puo' stare su due servizi con capacita' diverse. Prima si
# guardava dove capitava — l'ordine del dizionario delle cache — e si
# poteva rispondere con la scheda di un servizio che la sessione non
# stava nemmeno chiamando.
def _info_vista(vista):
    return SimpleNamespace(info=SimpleNamespace(
        supports_vision=vista, is_free=True, context_length=1000,
        supports_tools=True))


_cat_app = SimpleNamespace(models={"doppio": _info_vista(False)})
_cat_prov = SimpleNamespace(models={"doppio": _info_vista(True)})
app._carica_catalogo = lambda forza=False: _cat_app
app._catalog_per_provider = {"openrouter": _cat_prov}
check("lo stesso id su due servizi: dice la scheda del servizio in uso",
      app.modello_legge_immagini(SimpleNamespace(
          modello_in_uso=lambda: "doppio")) is True)
# Un servizio diverso in cache non deve decidere per quello in uso, e
# nemmeno l'ordine in cui le cache sono state lette.
app._catalog_per_provider = {"un-altro": _cat_prov}
check("un altro servizio in cache non risponde al posto suo",
      app.modello_legge_immagini(SimpleNamespace(
          modello_in_uso=lambda: "doppio")) is False)
app._carica_catalogo = lambda forza=False: CatalogoVisione()
app._catalog_per_provider = {"openrouter": CatalogoVisione()}

print("\n[9] un turno fermato non produce una risposta finta")
app, sess = app_finta()


def send_fermato(testo, allegati=None, canale=""):
    sess.busy = True
    sess.mandato = True
    sess.eventi = [
        {"kind": "contenuto", "data": {"testo": "sto scrivendo"}},
        {"kind": "cancel_requested", "data": {}},
        {"kind": "idle", "data": {"busy": False}},
    ]
    return True


sess.send = send_fermato
risposta = app.telegram_turno(bot["id"], "lavora", None, None)
check("un turno fermato dice di essere stato fermato",
      risposta == "Turno interrotto.", risposta)

print("\n[10] un turno gia' occupato non ne fa partire un secondo")
app, sess = app_finta()
sess.busy = True
risposta = app.telegram_turno(bot["id"], "seconda richiesta", None, None)
check("lo dice invece di accodare", "ancora lavorando" in risposta, risposta)
check("e non manda niente", sess.mandato is False)

print("\n[11] un turno che muore senza dire di aver finito")
app, sess = app_finta()


def send_muto(testo, allegati=None, canale=""):
    # Nessun `idle`: la sessione si ferma e basta. Il ponte non deve
    # restare ad aspettare la scadenza da quindici minuti.
    sess.busy = True
    sess.mandato = True
    sess.agent.state.messages = [Messaggio("assistant", "fatto comunque")]
    sess.eventi = [{"kind": "contenuto", "data": {"testo": "fatto"}}]
    threading.Timer(0.2, _sblocca).start()
    return True


def _sblocca():
    sess.busy = False


sess.send = send_muto
inizio = time.monotonic()
risposta = app.telegram_turno(bot["id"], "lavora", None, None)
passati = time.monotonic() - inizio
check("il turno si chiude da solo",
      (risposta or {}).get("testo") == "fatto comunque", risposta)
check("e non aspetta la scadenza", passati < 10, f"{passati:.1f}s")

print("\n[12] gli allegati arrivano al turno")
app, sess = app_finta()
ricevuti = []


def send_allegati(testo, allegati=None, canale=""):
    ricevuti.append((testo, allegati))
    sess.busy = True
    sess.mandato = True
    sess.agent.state.messages = [Messaggio("assistant", "ok")]
    sess.eventi = [{"kind": "idle", "data": {"busy": False}}]
    return True


sess.send = send_allegati
app.telegram_turno(bot["id"], "guarda", ["un-allegato"], None)
check("gli allegati passano alla sessione",
      ricevuti == [("guarda", ["un-allegato"])], str(ricevuti))

print("\n[13] il modulo: servizi, pagine, e pulsanti vecchi")


def app_con_servizi(modelli):
    """Un'app con due servizi collegati e un catalogo lungo."""
    app2 = webapp.OrchestraApp.__new__(webapp.OrchestraApp)
    app2.env = {"ORCHESTRA_PROVIDER": "openrouter",
                "ORCHESTRA_MODEL": "gpt-4o-mini",
                "OPENROUTER_API_KEY": "x", "GROQ_API_KEY": "y"}
    app2._bots_runtime = {}
    app2._catalog_per_provider = {
        "openrouter": CatalogoFinto(modelli),
        "groq": CatalogoFinto(["llama-3.3-70b", "llama-3.1-8b"]),
    }
    s = SessioneFinta()
    app2._sessione_bot = lambda _b: s
    app2.sessione = s
    return app2


venti = [f"modello-{i:02d}" for i in range(1, 21)]
app2 = app_con_servizi(venti)
b2 = bots_mod.crea(nome="Prova due")

servizi = app2.telegram_comando(b2["id"], "modello")
righe_srv = (servizi.get("tastiera") if isinstance(servizi, dict) else None) or []
dati_srv = [v["dati"] for riga in righe_srv for v in riga]
check("con piu' servizi si sceglie prima il servizio",
      dati_srv == ["s:openrouter", "s:groq"], str(dati_srv))

# Anthropic non e' fra le chiavi che scrive Opzioni: se il menu leggesse
# solo quelle, chi ha la sua chiave nel .env non vedrebbe mai il servizio.
app4 = app_con_servizi(["gpt-4o-mini"])
app4.env["ANTHROPIC_API_KEY"] = "sk-ant-x"
b4 = bots_mod.crea(nome="Prova quattro")
menu4 = app4.telegram_comando(b4["id"], "modello")
dati4 = [v["dati"] for riga in (menu4.get("tastiera") or [])
         for v in riga] if isinstance(menu4, dict) else []
check("un servizio collegato compare anche se Opzioni non sa scriverne la chiave",
      "s:anthropic" in dati4, str(dati4))
check("e il servizio in uso e' il primo",
      bool(righe_srv) and righe_srv[0][0]["testo"].endswith("OpenRouter"),
      cp(righe_srv))

pagina1 = app2.telegram_comando(b2["id"], "modello", "cb:s:openrouter")
righe_p1 = (pagina1.get("tastiera") if isinstance(pagina1, dict) else None) or []
modelli_p1 = [v for riga in righe_p1 for v in riga
              if v["dati"].startswith("m:")]
check("una pagina mostra otto modelli", len(modelli_p1) == 8,
      str(len(modelli_p1)))
check("e dice su quante pagine siamo",
      "pagina 1/3" in str((pagina1 or {}).get("testo", "")), cp(pagina1))
nav1 = [v["dati"] for riga in righe_p1 for v in riga
        if not v["dati"].startswith("m:")]
check("c'e' il modo di andare avanti", "p:openrouter:1" in nav1, str(nav1))
check("e quello di cambiare servizio", "S" in nav1, str(nav1))

fine = app2.telegram_comando(b2["id"], "modello", "cb:p:openrouter:2")
righe_f = (fine.get("tastiera") if isinstance(fine, dict) else None) or []
modelli_f = [v for riga in righe_f for v in riga if v["dati"].startswith("m:")]
nav_f = [v["dati"] for riga in righe_f for v in riga
         if not v["dati"].startswith("m:")]
check("l'ultima pagina ha il resto", len(modelli_f) == 4, str(len(modelli_f)))
check("non c'e' un avanti oltre la fine", "p:openrouter:3" not in nav_f,
      str(nav_f))
check("ma si torna indietro", "p:openrouter:1" in nav_f, str(nav_f))

scelta = modelli_f[0]["dati"] if modelli_f else ""
risposta = app2.telegram_comando(b2["id"], "modello", "cb:" + scelta)
check("un pulsante applica esattamente quel modello",
      "Modello cambiato" in risposta
      and (bots_mod.per_id(b2["id"]) or {}).get("modello") in venti,
      cp(risposta))

risposta = app2.telegram_comando(b2["id"], "modello", "cb:m:openrouter:99")
check("un indice che non esiste non applica niente",
      "non e' piu'" in risposta, cp(risposta))
risposta = app2.telegram_comando(b2["id"], "modello", "cb:S")
check("\"Cambia servizio\" riporta ai servizi",
      isinstance(risposta, dict) and len(risposta.get("tastiera") or []) == 2,
      cp(risposta))
risposta = app2.telegram_comando(b2["id"], "modello", "cb:x")
check("chiudere il modulo non cambia niente",
      "non ho cambiato niente" in str((risposta or {}).get("testo", ""))
      if isinstance(risposta, dict) else "non ho cambiato niente" in risposta,
      cp(risposta))

# Un catalogo vero puo' avere centinaia di modelli (Nous ne dichiara
# 354): un menu di quarantacinque pagine non lo scorre nessuno.
sessanta = [f"m-{i:03d}" for i in range(60)]
app3 = app_con_servizi(sessanta)
b3 = bots_mod.crea(nome="Prova tre")
menu3 = app3.telegram_comando(b3["id"], "modello", "cb:s:openrouter")
check("il menu non si allunga a dismisura",
      isinstance(menu3, dict) and "pagina 1/5" in menu3.get("testo", ""),
      cp(menu3))
check("e dice quanti restano fuori, senza nasconderlo",
      isinstance(menu3, dict) and "altri 20" in menu3.get("testo", ""),
      cp(menu3))

app2.telegram_modelli = lambda _p: []
risposta = app2.telegram_comando(b2["id"], "modello", "cb:s:openrouter")
check("se il catalogo non risponde lo dice, e non finge zero modelli",
      "Non riesco a leggere" in risposta, cp(risposta))


print("\n[15] il canale: la domanda va a chi sta lavorando, al telefono solo se ha scritto da li'")


class BridgeFinto:
    def __init__(self):
        self.eventi = []

    def emit(self, kind, data):
        self.eventi.append((kind, data))


class SessCanale:
    def __init__(self, bot_id, da_telegram=False):
        self.bot_id = bot_id
        self.da_telegram = da_telegram
        self.bridge = BridgeFinto()


class PonteCanale:
    attivo = True

    def __init__(self, visti):
        self.visti = visti

    def chiedi_in_chat(self, tipo, dati):
        self.visti.append((tipo, dati))
        return True


app1 = webapp.OrchestraApp.__new__(webapp.OrchestraApp)
app1.session = SessCanale(0)
visti = []
app1._telegram_ponti = {3: PonteCanale(visti)}
sess3 = SessCanale(3, True)
session_mod._CORRENTE.sess = sess3
app1._canale_agente("permission_request", {"id": "p9"})
session_mod._CORRENTE.sess = None
check("la domanda va nel bridge della sessione al lavoro, non in quello principale",
      [e[0] for e in sess3.bridge.eventi] == ["permission_request"]
      and app1.session.bridge.eventi == [],
      str((sess3.bridge.eventi, app1.session.bridge.eventi)))
check("e alla chat Telegram di quella sessione, non di un'altra",
      visti == [("permission_request", {"id": "p9"})], str(visti))

# Un turno nato nella finestra non deve suonare sul telefono, anche se
# quel bot ha una chat collegata pronta a ricevere.
visti.clear()
sess_web = SessCanale(3, False)
session_mod._CORRENTE.sess = sess_web
app1._canale_agente("permission_request", {"id": "p10"})
session_mod._CORRENTE.sess = None
check("una richiesta nata nella finestra resta nella finestra",
      [e[0] for e in sess_web.bridge.eventi] == ["permission_request"]
      and visti == [], str((sess_web.bridge.eventi, visti)))

# Fuori da un turno (la prova del canale, un lavoro in un thread suo) la
# domanda va alla finestra principale: e' li' che si e' premuto il pulsante.
app1._canale_agente("domanda_utente", {"id": "d9"})
check("fuori da un turno la domanda va alla finestra, non al telefono",
      [e[0] for e in app1.session.bridge.eventi] == ["domanda_utente"]
      and visti == [], str((app1.session.bridge.eventi, visti)))

# L'origine si eredita: un bot che chiede a un bot dentro un turno nato su
# Telegram non deve far sparire la domanda dalla chat.
class PadreOrigine:
    def __init__(self, da_telegram):
        self.da_telegram = da_telegram


check("il canale del ponte basta da solo",
      session_mod.origine_turno("Telegram (chat «io»)") is True)
check("senza canale e senza padre si resta nella finestra",
      session_mod.origine_turno("") is False)
session_mod._CORRENTE.sess = PadreOrigine(True)
check("un turno figlio eredita l'origine dal padre",
      session_mod.origine_turno("") is True)
session_mod._CORRENTE.sess = PadreOrigine(False)
check("da un padre nato nella finestra non si diventa Telegram",
      session_mod.origine_turno("") is False)
session_mod._CORRENTE.sess = None

print("\n[16] toccare un permesso in chat: decide quello giusto, una volta sola")


class GateFinto:
    def __init__(self):
        self.risposte = []
        self.in_attesa = True

    def rispondi(self, rid, scelta):
        if not self.in_attesa:
            return False
        self.risposte.append((rid, scelta))
        self.in_attesa = False
        return True


app2b, _sess2 = app_finta()
gate = GateFinto()
app2b.gate = gate
voce = tg.sospendi(bot["id"], {"tipo": "permesso", "id": "p1"})
esito = app2b.telegram_tocco(bot["id"], "d:s:" + voce["token"])
check("toccare 'sessione' risponde 'sessione'",
      gate.risposte == [("p1", "sessione")], str(gate.risposte))
check("e lo dice in chat", "sessione" in esito, cp(esito))

# Il pulsante di una richiesta vecchia: stesso disegno, token diverso.
voce = tg.sospendi(bot["id"], {"tipo": "permesso", "id": "p2"})
prima = len(gate.risposte)
esito = app2b.telegram_tocco(bot["id"], "d:w:aaaa")
check("un pulsante vecchio non decide la richiesta nuova",
      len(gate.risposte) == prima, str(gate.risposte))
check("e lo dice invece di applicarlo", "non e' piu' aperta" in esito, cp(esito))

# Chi ha risposto dal computer: qui non c'e' piu' nessuno che aspetta.
tg.chiudi(bot["id"])
gate.in_attesa = False
voce = tg.sospendi(bot["id"], {"tipo": "permesso", "id": "p3"})
esito = app2b.telegram_tocco(bot["id"], "d:u:" + voce["token"])
check("se il turno ha gia' rinunciato lo dice, invece di fingere",
      "Troppo tardi" in esito, cp(esito))
tg.pulisci_sospesi(bot["id"])

print("\n[17] toccare un'opzione, o scrivere la risposta")
domanda = domande.crea("nome o name?", ["nome", "name"])
voce = tg.sospendi(bot["id"], {"tipo": "domanda", "id": domanda["id"],
                               "opzioni": domanda["opzioni"]})
esito = app2b.telegram_tocco(bot["id"], "r:1:" + voce["token"])
check("toccare un'opzione consegna il testo di quell'opzione",
      domande.attendi(domanda["id"], timeout=0.5) == "name", cp(esito))
check("e la domanda non e' piu' aperta", tg.sospeso(bot["id"]) is None)

# Il piano: si approva toccando, ma spesso si corregge a parole.
piano = domande.crea("Piano: 1) leggo 2) scrivo", ["Approva il piano", "No"],
                     tipo="piano")
voce = tg.sospendi(bot["id"], {"tipo": "domanda", "id": piano["id"],
                               "opzioni": piano["opzioni"]})
esito = app2b.telegram_risposta_testo(bot["id"], "cambia il passo 2 in ordine")
check("scrivere la risposta la consegna",
      domande.attendi(piano["id"], timeout=0.5) == "cambia il passo 2 in ordine",
      cp(esito))

# Un permesso aperto: il testo non dice per quanto vale.
voce = tg.sospendi(bot["id"], {"tipo": "permesso", "id": "p4"})
esito = app2b.telegram_risposta_testo(bot["id"], "si'")
check("una riga di testo non decide un permesso",
      "pulsanti" in esito, cp(esito))
check("e la richiesta resta aperta", tg.sospeso(bot["id"]) is not None)
tg.pulisci_sospesi(bot["id"])
scaduta = app2b.telegram_risposta_testo(bot["id"], "si'")
check("senza nessuna domanda aperta lo dice",
      "nessuna domanda" in scaduta, cp(scaduta))

print("\n[18] l'agente principale si collega anche lui (id 0)")
base = bots_mod.agente_base()
check("l'agente principale ha un id che nessun bot usera'",
      base["id"] == bots_mod.BASE_ID == 0 and bots_mod.per_id(0) is None,
      str(base))
check("e per_id_agente lo trova",
      (bots_mod.per_id_agente(0) or {}).get("id") == 0, str(base))
check("senza confondere i bot veri",
      (bots_mod.per_id_agente(bot["id"]) or {}).get("nome") == bot["nome"],
      str(bots_mod.per_id_agente(bot["id"])))

app0 = webapp.OrchestraApp.__new__(webapp.OrchestraApp)
app0.env = {"ORCHESTRA_PROVIDER": "openrouter",
            "ORCHESTRA_MODEL": "gpt-4o-mini"}
app0._bots_runtime = {}
app0._catalog_per_provider = {
    "openrouter": CatalogoFinto(["gpt-4o-mini", "gpt-4o"])}
sess0 = SessioneFinta()
app0.session = sess0
stato0 = app0.telegram_comando(0, "stato")
check("i comandi funzionano sull'agente principale",
      isinstance(stato0, str) and "Modello" in stato0, cp(stato0))
check("e la sessione sa di essere la 0", sess0.bot_id == 0,
      str(getattr(sess0, "bot_id", None)))

scelti = []
app0.switch_model = lambda m, **kw: scelti.append((m, kw))
esito = app0.telegram_comando(0, "modello", "gpt-4o")
check("cambiare modello all'agente principale passa dal cambio vero",
      [m for m, _kw in scelti] == ["gpt-4o"], str(scelti))
check("e dice di essere l'agente principale, non il bot del pannello",
      scelti and scelti[0][1].get("agente_principale") is True, str(scelti))
check("e lo dice senza parlare di bot", "bot" not in esito.lower()
      or "agente principale" in esito.lower(), cp(esito))
check("ed e' una scelta dell'utente, non un ripiego",
      scelti and scelti[0][1].get("scelta_utente") is True, str(scelti))

print("\n[23] una scelta a mano spegne l'instradamento automatico")
# Il difetto vero visto dall'utente: /modello cambia, /stato conferma, poi
# un messaggio e /stato torna al modello di prima. L'instradamento
# automatico risceglie a ogni invio e scrive la sua scelta nel .env:
# il modello scelto a mano durava UNA richiesta. La finestra lo spegneva
# gia' (rotta /api/model), Telegram no — e da li' non c'era nessun modo
# di accorgersene se non guardando /stato dopo.


class SessioneRouting:
    """Solo l'interruttore: qui serve sapere se qualcuno lo tocca."""

    def __init__(self):
        self._routing_attivo = True
        self.chiamate = []

    def instradamento_attivo(self, attivo=True):
        self.chiamate.append(bool(attivo))
        self._routing_attivo = bool(attivo)


app_r = webapp.OrchestraApp.__new__(webapp.OrchestraApp)
app_r.env = {"ORCHESTRA_MODEL": "gpt-4o-mini"}
app_r.session = SessioneRouting()
# Il .env vero non si tocca: si punta a uno temporaneo e si rimette a
# posto. Un test che scrive nella configurazione di chi lo lancia non e'
# un test, e' un guasto che si scopre al riavvio.
_env_vero = webapp.ENV_PATH
webapp.ENV_PATH = os.path.join(tempfile.mkdtemp(prefix="orch_env_"), ".env")
check("all'inizio l'instradamento e' acceso",
      app_r.session._routing_attivo is True)
check("una scelta a mano lo spegne", app_r.zittisci_instradamento() is True)
check("e l'interruttore e' davvero spento",
      app_r.session._routing_attivo is False,
      str(app_r.session.chiamate))
check("la scelta resta scritta per il prossimo avvio",
      app_r.env.get("ORCHESTRA_ROUTING") == "off",
      str(app_r.env.get("ORCHESTRA_ROUTING")))
check("spegnerlo due volte non e' un errore",
      app_r.zittisci_instradamento() is False)
_righe_env = open(webapp.ENV_PATH, encoding="utf-8").read()
check("e la scelta e' scritta anche nel file, non solo in memoria",
      "ORCHESTRA_ROUTING=off" in _righe_env, cp(_righe_env[-120:]))
webapp.ENV_PATH = _env_vero

sess0._routing_attivo = False
scelti.clear()
esito_spento = app0.telegram_comando(0, "modello", "gpt-4o")
check("e la conferma lo dice, invece di lasciarlo scoprire da /stato",
      "Instradamento automatico spento" in esito_spento, cp(esito_spento))
check("e non promette piu' che vale 'dalla prossima richiesta'",
      "prossima richiesta" not in esito_spento, cp(esito_spento))

print("\n[19] un turno vero, con la Session vera, non muore piu' sullo stream")
# Il giro in chat ha rotto qui: `telegram_turno` leggeva gli eventi con
# `sess.stream`, che la Session vera non ha. I blocchi sopra usavano una
# sessione finta con un `stream` inventato, quindi erano verdi lo stesso.
# Qui la sessione e' quella di produzione e l'unica cosa finta e' il
# provider: se il turno chiama un metodo che non esiste, si vede.
from orchestra import LoopConfig  # noqa: E402
from orchestra.session import Session  # noqa: E402
from orchestra.tools import default_registry  # noqa: E402
from orchestra.types import LLMResponse  # noqa: E402


class ProviderFinto:
    name = "finto"
    model = "finto-1"

    def chat(self, messages, tools=None, **kw):
        return LLMResponse(content="Ciao, sono qui.", model=self.model)


sess_vera = Session(provider=ProviderFinto(),
                    registry=default_registry(),
                    system_prompt="sei un agente",
                    config=LoopConfig(max_iterations=2))
app, _ = app_finta(sess_vera)
errore = ""
try:
    esito = app.telegram_turno(bot["id"], "ciao", None, None)
except Exception as e:  # noqa: BLE001 - se muore, deve dirlo, non sparire
    esito, errore = None, f"{type(e).__name__}: {e}"
check("il turno finisce invece di sollevare", not errore, errore)
risposta = ((esito or {}).get("testo") if isinstance(esito, dict)
            else str(esito or ""))
check("e la risposta e' quella del modello, non una scusa",
      "Ciao, sono qui." in risposta, cp(risposta))
check("la sessione vera non e' rimasta occupata",
      sess_vera.busy is False, str(sess_vera.busy))

print("\n[20] ogni tool che parte diventa un'azione da mandare in chat")
# La cronaca su Telegram non e' il messaggio riscritto: ogni tool che
# parte deve arrivare come azione a se', con nome e argomento. Qui si
# guarda l'accoppiata vera fra gli eventi della Session e quello che il
# ponte riceve, che e' il punto in cui i due lati si possono perdere.
from orchestra.types import Tool, ToolCall, ToolRegistry  # noqa: E402


class ProviderConTool:
    name = "finto"
    model = "finto-1"

    def __init__(self):
        self.chiamate = 0

    def chat(self, messages, tools=None, **kw):
        self.chiamate += 1
        if self.chiamate == 1:
            return LLMResponse(
                content="", model=self.model,
                tool_calls=[ToolCall(id="c1", name="eco",
                                     arguments='{"comando": "pytest -q"}')])
        return LLMResponse(content="Fatto.", model=self.model)


registro = ToolRegistry()
registro.register(Tool(name="eco", description="ripete", schema={},
                       handler=lambda **_: "ok"))
sess_tool = Session(provider=ProviderConTool(), registry=registro,
                    system_prompt="sei un agente",
                    config=LoopConfig(max_iterations=3))
app2, _ = app_finta(sess_tool)
visti = []
app2.telegram_turno(bot["id"], "prova un tool", None,
                    lambda testo, azione=None: visti.append((testo, azione)))
azioni = [a for _t, a in visti if a]
check("il tool che parte arriva come azione",
      len(azioni) == 1 and "eco" in azioni[0], cp(str(azioni)))
check("con l'argomento che dice cosa sta facendo",
      any("pytest" in a for a in azioni), cp(str(azioni)))
check("e l'azione non si ripete a ogni evento dopo",
      len(azioni) == 1, cp(str(len(azioni))))

print("\n[24] l'agente principale non e' quello che la finestra sta guardando")
# Il difetto visto dall'utente: dopo un riavvio con un bot attivo
# (ORCHESTRA_BOT e' salvato), un messaggio Telegram all'agente principale
# finiva nella sessione di QUEL bot. La risposta si vedeva nella finestra,
# sul bot, e in chat arrivava poco o niente.
app_base = webapp.OrchestraApp.__new__(webapp.OrchestraApp)
app_base.env = {}
app_base._bots_runtime = {}
sess_principale = SessioneFinta()
sess_principale.bot_id = 0
sess_bot = SessioneFinta()
sess_bot.bot_id = 7
app_base._sessione_principale = sess_principale
app_base.session = sess_bot
scelta = app_base._sessione_bot(bots_mod.agente_base())
check("l'agente principale usa la sua sessione, non quella del bot attivo",
      scelta is sess_principale, type(scelta).__name__)
check("e non tocca il bot_id della sessione del bot",
      sess_bot.bot_id == 7, str(sess_bot.bot_id))
app_base.session = sess_principale
app_base._sessione_principale = None
check("senza bot attivo resta la sessione della finestra",
      app_base._sessione_bot(bots_mod.agente_base()) is sess_principale,
      "sessione sbagliata")

print("\n[25] un turno piu' lungo dell'attesa: la risposta arriva lo stesso")
# Il ponte smette di guardare alla scadenza, ma il turno continua. Prima
# si rispondeva "la risposta la trovi nella finestra" — che dal telefono
# vuol dire non riceverla mai, ed e' il "poi non fa piu' niente".


class PonteRecapito:
    attivo = True

    def __init__(self):
        self.ricevuti = []

    def recapita(self, testo, file=None):
        self.ricevuti.append((testo, file))
        return True


app_lungo, sess_lungo = app_finta()
app_lungo._telegram_attesa = lambda: 0.5
ponte_lungo = PonteRecapito()
app_lungo._telegram_ponti = {bot["id"]: ponte_lungo}


def send_lungo(testo, allegati=None, canale=""):
    sess_lungo.busy = True
    sess_lungo.mandato = True
    sess_lungo.agent.state.messages = [Messaggio("user", testo)]
    return True


sess_lungo.send = send_lungo
esito_lungo = app_lungo.telegram_turno(bot["id"], "lavora a lungo", None, None)
check("la chat dice che sta lavorando, non dove andare a cercarla",
      isinstance(esito_lungo, str) and "ancora lavorando" in esito_lungo
      and "finestra" not in esito_lungo, cp(esito_lungo))
check("e non ha gia' recapitato niente", ponte_lungo.ricevuti == [],
      str(ponte_lungo.ricevuti))
# Il turno finisce DOPO che il ponte ha smesso di guardare.
sess_lungo.agent.state.messages.append(Messaggio("assistant", "Ecco il risultato."))
sess_lungo.busy = False
for _ in range(40):
    if ponte_lungo.ricevuti:
        break
    time.sleep(0.1)
check("la risposta arriva in chat quando il turno finisce",
      [t for t, _f in ponte_lungo.ricevuti] == ["Ecco il risultato."],
      cp(str(ponte_lungo.ricevuti)))

# Una risposta vecchia non deve essere spacciata per quella del turno: il
# recapito guarda solo i messaggi nati dopo l'invio.
app_vecchio, sess_vecchio = app_finta()
app_vecchio._telegram_attesa = lambda: 0.4
ponte_vecchio = PonteRecapito()
app_vecchio._telegram_ponti = {bot["id"]: ponte_vecchio}


def send_senza_risposta(testo, allegati=None, canale=""):
    sess_vecchio.busy = True
    sess_vecchio.mandato = True
    sess_vecchio.agent.state.messages = [
        Messaggio("assistant", "risposta di ieri"),
        Messaggio("user", testo)]
    return True


sess_vecchio.send = send_senza_risposta
app_vecchio.telegram_turno(bot["id"], "nuovo lavoro", None, None)
sess_vecchio.busy = False
# Si ASPETTA il recapito, invece di dormire un tempo fisso: il thread che
# recapita controlla `busy` ogni 0,5s e poi aspetta 0,3s, quindi arriva a
# ~1,2s dal ritorno del turno — esattamente la pausa che c'era qui. Sulle
# macchine veloci il controllo vinceva la corsa, su quelle della CI la
# perdeva, e lo stesso test era verde in locale e rosso su GitHub.
for _ in range(40):
    if ponte_vecchio.ricevuti:
        break
    time.sleep(0.1)
testi_vecchio = [t for t, _f in ponte_vecchio.ricevuti]
check("senza una risposta nuova non si ricicla quella di prima",
      testi_vecchio and all("risposta di ieri" not in t
                            for t in testi_vecchio),
      cp(str(ponte_vecchio.ricevuti)))
# Il turno e' caduto senza scrivere: la chat non resta muta e non riceve
# la frase di prima, riceve il motivo. E' la promessa della correzione,
# e senza questo controllo "non recapitare niente" passerebbe per verde.
check("e la chat dice che il turno non ha scritto una risposta",
      len(testi_vecchio) == 1
      and "senza scrivere una risposta" in testi_vecchio[0],
      cp(str(ponte_vecchio.ricevuti)))

print("\n[26] un invio rifiutato per un motivo temporaneo si ritenta")
# Un 429 o un 5xx non sono "il messaggio non si manda": sono "adesso no".
# Prima la risposta si perdeva con una riga nel log e niente in chat.


class ApiInstabile:
    def __init__(self, codici):
        self.codici = list(codici)
        self.mandati = []
        self.modi = []

    def send_message(self, chat_id, testo, **kw):
        self.mandati.append(testo)
        self.modi.append(kw.get("parse_mode"))
        if self.codici:
            raise tg.ErroreTelegram("rifiutato", self.codici.pop(0))
        return {"ok": True}

    def scrive(self, chat_id):
        return None


attesa_vera = tg.RITENTA_ATTESA
tg.RITENTA_ATTESA = 0.01
api429 = ApiInstabile([429, 500])
ponte429 = tg.Ponte(1, "Prova", api429, lambda *a, **k: "")
ponte429._rispondi("42", "la risposta")
check("dopo due rifiuti temporanei il messaggio parte",
      api429.mandati == ["la risposta", "la risposta", "la risposta"],
      str(len(api429.mandati)))
api400 = ApiInstabile([400])
ponte400 = tg.Ponte(2, "Prova", api400, lambda *a, **k: "")
ponte400._rispondi("42", "la risposta")
# Un 400 non e' temporaneo: si ritenta UNA volta, senza formattazione
# (il caso vero e' "can't parse entities"), e poi si smette.
check("un 400 fa un solo ripiego, senza ritentativi",
      len(api400.mandati) == 2 and api400.modi == ["HTML", None],
      str(api400.modi))
check("e la seconda volta il testo arriva senza segni",
      api400.mandati[-1] == "la risposta", cp(str(api400.mandati)))
tg.RITENTA_ATTESA = attesa_vera

print("\n[27] /reasoning: il ragionamento si accende dalla chat, e resta")
# Il ragionamento non arrivava mai: il ponte teneva solo la coda dei tool e
# del testo. Serve un interruttore, e serve che resti acceso: chi lo accende
# per capire un turno strano non deve riaccenderlo al messaggio dopo.
app_rag, sess_rag = app_finta()
_token_rag = "123456789:" + "a" * 35
tg.salva_token(bot["id"], _token_rag)
# Senza argomento non e' piu' un interruttore cieco: si apre il modulo coi
# pulsanti (livello, e mostra/nascondi), che dice anche com'e' adesso. Un
# tocco solo per cambiare, invece di indovinare lo stato per accoppiata.
esito_rag = app_rag.telegram_comando(bot["id"], "reasoning")
check("senza argomento arriva il modulo coi pulsanti",
      isinstance(esito_rag, dict) and bool(esito_rag.get("tastiera")),
      cp(esito_rag))
check("e il modulo non accende niente da solo",
      tg.ragionamento(bot["id"]) is not True, "spento")
esito_rag = app_rag.telegram_comando(bot["id"], "reasoning", "on")
check("con on lo accende", "acceso" in esito_rag.lower(), cp(esito_rag))
check("e la scelta e' salvata", tg.ragionamento(bot["id"]) is True, "spento")
esito_rag = app_rag.telegram_comando(bot["id"], "reasoning", "off")
check("con off lo spegne", "spento" in esito_rag.lower()
      and tg.ragionamento(bot["id"]) is False, cp(esito_rag))
esito_rag = app_rag.telegram_comando(bot["id"], "ragionamento", "boh")
check("un argomento che non e' on/off lo dice", "Uso:" in esito_rag,
      cp(esito_rag))
# Lo stato mostra il pensiero solo quando e' acceso: da spento e' rumore,
# ma resta il caso del turno lungo che senza testo sembrerebbe fermo.
stato_rag = {"inizio": time.monotonic(), "giro": 0, "tool": [],
             "testo": "la risposta e' pronta",
             "ragiona": "sto controllando i file"}
check("spento: lo stato non mostra il ragionamento",
      "sto controllando" not in app_rag._telegram_stato(bot, stato_rag),
      cp(app_rag._telegram_stato(bot, stato_rag)))
check("acceso: lo mostra accanto al testo",
      "sto controllando" in app_rag._telegram_stato(bot, stato_rag, True),
      cp(app_rag._telegram_stato(bot, stato_rag, True)))
check("e senza testo lo mostra comunque",
      "sto controllando" in app_rag._telegram_stato(
          bot, dict(stato_rag, testo="")),
      cp(app_rag._telegram_stato(bot, dict(stato_rag, testo=""))))
tg.salva_token(bot["id"], "")

print()
print("\n[28] /aggiorna e /riavvia: dal telefono, senza toccare il computer")
# Il difetto da evitare e' aggiornare sotto i piedi di un turno in corso:
# sovrascrivere il codice che l'agente sta eseguendo lascerebbe un turno
# spezzato, e nessuno saprebbe piu' cosa era stato scritto. Poi il riavvio
# non deve partire prima della risposta con l'esito.
import orchestra.riavvio as riavvio_mod  # noqa: E402
import orchestra.update as update_mod  # noqa: E402

vero_aggiorna = update_mod.aggiorna
aggiornamenti = []


def aggiorna_finto(repo, token=None, root=None):
    aggiornamenti.append(repo)
    if getattr(aggiorna_finto, "errore", False):
        raise update_mod.UpdateError("GitHub non raggiungibile")
    return dict(getattr(aggiorna_finto, "esito",
                        {"aggiornato": False, "locale": "0.5.95"}))


update_mod.aggiorna = aggiorna_finto
app_up, sess_up = app_finta()
riavvii = []
app_up._programma_riavvio = lambda secondi=webapp.RITARDO_RIAVVIO: \
    riavvii.append(secondi)

try:
    sess_up.busy = True
    esito = app_up.telegram_comando(bot["id"], "aggiorna")
    check("a turno in corso /aggiorna rifiuta",
          "turno in corso" in esito and "/stop" in esito, cp(esito))
    check("e non scarica niente", aggiornamenti == [], str(aggiornamenti))
    check("e non programma il riavvio", riavvii == [], str(riavvii))
    sess_up.busy = False

    aggiorna_finto.esito = {"aggiornato": False, "locale": "0.5.95"}
    esito = app_up.telegram_comando(bot["id"], "update")
    check("senza una release nuova non si riavvia",
          "Gia' aggiornato" in esito and "0.5.95" in esito, cp(esito))
    check("e il rifiuto non blocca i comandi dopo",
          app_up._manutenzione is False, str(app_up._manutenzione))
    check("l'update guarda l'ultima release",
          aggiornamenti[:1] == [webapp.REPO_AGGIORNAMENTO],
          str(aggiornamenti))

    aggiorna_finto.esito = {"aggiornato": True, "locale": "0.5.95",
                            "remota": "0.5.96", "file": 12}
    esito = app_up.telegram_comando(bot["id"], "aggiorna")
    check("quando c'e' l'aggiornamento lo dice",
          "0.5.96" in esito and "12 file" in esito, cp(esito))
    check("e programma il riavvio, invece di farlo subito",
          riavvii == [webapp.RITARDO_RIAVVIO], str(riavvii))
    check("la conferma parla di riavvio", "Riavvio" in esito, cp(esito))
    check("e nel frattempo i comandi non si accavallano",
          "gia' in corso" in app_up.telegram_comando(bot["id"], "restart"),
          "manutenzione non bloccata")
    app_up._lascia_manutenzione()

    aggiorna_finto.errore = True
    riavvii.clear()
    esito = app_up.telegram_comando(bot["id"], "aggiorna")
    check("un errore di rete non si spaccia per aggiornamento",
          "non riuscito" in esito and "GitHub" in esito, cp(esito))
    check("e non riavvia a meta'", riavvii == [], str(riavvii))
    check("ne' lascia la manutenzione chiusa per sempre",
          app_up._manutenzione is False, str(app_up._manutenzione))
    aggiorna_finto.errore = False

    riavvii.clear()
    sess_up.busy = True
    esito = app_up.telegram_comando(bot["id"], "restart")
    check("a turno in corso /riavvia rifiuta",
          "turno in corso" in esito and riavvii == [], cp(esito))
    sess_up.busy = False
    esito = app_up.telegram_comando(bot["id"], "riavvia")
    check("a sessione ferma /riavvia riavvia",
          "Riavvio" in esito and riavvii == [webapp.RITARDO_RIAVVIO],
          cp(esito))
    app_up._lascia_manutenzione()
    riavvii.clear()
    esito = app_up.telegram_comando(bot["id"], "restart")
    check("e /restart e' lo stesso comando",
          "Riavvio" in esito and riavvii == [webapp.RITARDO_RIAVVIO],
          cp(esito))
    app_up._lascia_manutenzione()

    # Il timer vero: il riavvio arriva dopo, non mentre la risposta e'
    # ancora per strada. Qui `_riavvio_ora` e' finto, perche' il resto del
    # processo (execv) non e' una cosa da fare in un test.
    app_timer, _sess_timer = app_finta()
    eseguiti = []
    app_timer._riavvio_ora = lambda: eseguiti.append("riavvio")
    app_timer._programma_riavvio(0.05)
    check("il riavvio non parte nello stesso istante", eseguiti == [],
          str(eseguiti))
    # Il minimo vero e' mezzo secondo: e' quello che lascia uscire la
    # risposta del comando prima che il processo cambi.
    time.sleep(1.0)
    check("ma parte da solo dopo l'attesa", eseguiti == ["riavvio"],
          str(eseguiti))

    # Prima di execv si chiude quello che tiene in piedi il processo:
    # in particolare i ponti Telegram, che senza questo resterebbero a
    # scrivere su una chat mentre il processo cambia sotto di loro.
    class PonteDaChiudere:
        def __init__(self):
            self.fermato = None

        def ferma(self, secondi=3.0):
            self.fermato = secondi

    app_chiude, _sess_chiude = app_finta()
    ponte_chiude = PonteDaChiudere()
    app_chiude._telegram_ponti = {bot["id"]: ponte_chiude}
    app_chiude._chiudi_per_riavvio()
    check("chiudendo per il riavvio si ferma il ponte",
          ponte_chiude.fermato is not None, str(ponte_chiude.fermato))
    check("e il ponte non resta in elenco", app_chiude._telegram_ponti == {},
          str(app_chiude._telegram_ponti))

    ordine = []
    app_ord, _sess_ord = app_finta()
    app_ord._chiudi_per_riavvio = lambda: ordine.append("chiuso")
    vero_riavvia = riavvio_mod.riavvia
    riavvio_mod.riavvia = lambda argv=None: ordine.append("exec")
    try:
        app_ord._riavvio_ora()
    finally:
        riavvio_mod.riavvia = vero_riavvia
    check("prima si chiude tutto, poi si sostituisce il processo",
          ordine == ["chiuso", "exec"], str(ordine))
finally:
    update_mod.aggiorna = vero_aggiorna

print("\n[29] i consigli di fine turno: pulsanti facoltativi, e un tocco fa il turno")
# Due difetti da prevenire: pulsanti che arrivano anche a chi non li vuole
# (devono essere facoltativi e non rubare il posto alla risposta), e un
# tocco che non fa niente. Il tocco deve far partire lo stesso testo che si
# sarebbe potuto scrivere, e i pulsanti sparire da quel messaggio — o si
# preme due volte e partono due turni.


class ApiConsigli:
    def __init__(self):
        self.messaggi = []      # (testo, markup)
        self.tastiere = []      # (message_id, markup) di edit_reply_markup
        self.callback = []

    def send_message(self, chat_id, testo, **kw):
        self.messaggi.append((testo, kw.get("markup")))
        return {"ok": True, "result": {"message_id": len(self.messaggi)}}

    def edit_reply_markup(self, chat_id, message_id, markup=None, **kw):
        self.tastiere.append((int(message_id), markup))
        return True

    def answer_callback(self, cb_id, testo=""):
        self.callback.append(testo)
        return True

    def scrive(self, chat_id):
        return None


chat_cons = "555000111"
collegata = tg.imposta_chat(bot["id"], chat_cons, "prove")
check("la chat di prova e' collegata", collegata.get("ok", True) is not False,
      str(collegata))
turni_cons = []
api_cons = ApiConsigli()
proposte_finte = [
    {"id": "verifica", "titolo": "Controlla cosa puo' essersi rotto",
     "prompt": "guarda i file del turno"},
    {"id": "seguito", "titolo": "Cosa resta aperto",
     "prompt": "proponi tre follow-up"},
]
ponte_cons = tg.Ponte(
    bot["id"], "Prova", api_cons,
    (lambda testo, allegati=None, avanzamento=None:
     turni_cons.append(testo) or "fatto"),
    proposte=lambda: list(proposte_finte))

check("i consigli si attaccano a una risposta",
      ponte_cons.suggerimenti(chat_cons, 7) is True, str(api_cons.tastiere))
check("e non occupano un messaggio in piu'", api_cons.messaggi == [],
      str(api_cons.messaggi))
messaggio_cons, markup_cons = api_cons.tastiere[-1]
check("la tastiera va sul messaggio della risposta", messaggio_cons == 7,
      str(messaggio_cons))
check("e porta un pulsante per consiglio",
      bool(markup_cons) and str(markup_cons).count("sg:") == len(proposte_finte),
      str(markup_cons))
check("i titoli si vedono", "Controlla cosa" in str(markup_cons),
      str(markup_cons)[:160])
# Il limite di Telegram e' 64 byte per `callback_data`: il prompt non ci
# starebbe. Se qualcuno ce lo mette, o lo tronca, il tocco manda meta'
# richiesta.
check("il pulsante non porta il prompt: sarebbe troncato",
      "guarda i file" not in str(markup_cons), str(markup_cons)[:160])

# Premuto: parte lo stesso testo che si sarebbe potuto scrivere.
prima_tastiere = len(api_cons.tastiere)
ponte_cons._pulsante({"data": "sg:0", "id": "cb-1",
                      "message": {"message_id": 7,
                                  "chat": {"id": chat_cons}}})
check("il tocco avvia il turno con quel prompt",
      ponte_cons.aspetta(5) and turni_cons[:1] == ["guarda i file del turno"],
      str(turni_cons))
scelta = api_cons.tastiere[prima_tastiere]
check("la tastiera si toglie da quel messaggio", scelta[0] == 7,
      str(scelta))
check("senza riscrivere il testo della risposta",
      "inline_keyboard" in str(scelta[1]) and "sg:" not in str(scelta[1]),
      str(scelta[1]))
# Il turno fatto da un consiglio e' un turno come gli altri: la sua risposta
# riceve i suoi consigli, attaccati a lei.
check("un turno fatto da un consiglio riceve i suoi consigli",
      bool(api_cons.tastiere) and "sg:" in str(api_cons.tastiere[-1][1]),
      str(api_cons.tastiere[-1:]))

# Indice che non esiste piu' (messaggio vecchio di un turno precedente):
# si dice, e non parte niente.
prima_scaduto = len(turni_cons)
ponte_cons._pulsante({"data": "sg:9", "id": "cb-2",
                      "message": {"message_id": 4,
                                  "chat": {"id": chat_cons}}})
check("un consiglio scaduto non avvia un turno",
      len(turni_cons) == prima_scaduto, str(turni_cons))
check("e lo dice invece di tacere",
      bool(api_cons.callback) and "scaduto" in api_cons.callback[-1].lower(),
      str(api_cons.callback))

# Con un turno gia' in corso non ne parte un secondo, e il testo non si
# perde: viene scritto in chat cosi' si puo' rimandare.
finto = threading.Thread(target=lambda: time.sleep(0.4), daemon=True)
finto.start()
ponte_cons._turno_thread = finto
api_cons.messaggi.clear()
ponte_cons.suggerimenti(chat_cons, 9)
prima_busy = len(turni_cons)
ponte_cons._pulsante({"data": "sg:0", "id": "cb-3",
                      "message": {"message_id": 9,
                                  "chat": {"id": chat_cons}}})
check("col turno in corso non ne parte un altro",
      len(turni_cons) == prima_busy, str(turni_cons))
check("e il prompt viene detto in chat, non perso",
      any("guarda i file del turno" in t for t, _m in api_cons.messaggi),
      str(api_cons.messaggi))
ponte_cons.aspetta(5)

# Facoltativi davvero: senza proposta non si manda nessun messaggio.
api_senza = ApiConsigli()
ponte_senza = tg.Ponte(bot["id"], "Prova", api_senza, lambda *a, **k: "")
check("senza proposte non si attacca niente",
      ponte_senza.suggerimenti(chat_cons, 5) is False
      and api_senza.tastiere == [] and api_senza.messaggi == [],
      str(api_senza.tastiere))
ponte_vuoto = tg.Ponte(bot["id"], "Prova", api_senza, lambda *a, **k: "",
                       proposte=lambda: [])
check("nemmeno con una lista vuota",
      ponte_vuoto.suggerimenti(chat_cons, 5) is False
      and api_senza.tastiere == [], str(api_senza.tastiere))
# Senza un messaggio a cui attaccarsi non si manda un messaggio nuovo: era
# proprio il difetto da togliere.
prima_senza_id = len(api_cons.messaggi)
check("senza messaggio non si manda un messaggio nuovo",
      ponte_cons.suggerimenti(chat_cons, 0) is False
      and len(api_cons.messaggi) == prima_senza_id,
      str(api_cons.messaggi))

# Il turno lungo, quello che viene recapitato dopo: anche li' i consigli.
api_rec = ApiConsigli()
ponte_rec = tg.Ponte(bot["id"], "Prova", api_rec, lambda *a, **k: "",
                     proposte=lambda: list(proposte_finte))
ponte_rec.recapita("la risposta del turno lungo", [], chat=chat_cons)
check("il recapito attacca i consigli alla risposta",
      len(api_rec.messaggi) == 1 and len(api_rec.tastiere) == 1
      and "sg:" in str(api_rec.tastiere[0][1]),
      str((api_rec.messaggi, api_rec.tastiere)))

# Una risposta spezzata in piu' messaggi: i pulsanti vanno sull'ULTIMO, ed
# e' il suo id che torna a chi chiama.
api_lungo = ApiConsigli()
ponte_lungo = tg.Ponte(bot["id"], "Prova", api_lungo, lambda *a, **k: "")
lungo = "parola " * (tg.MAX_TESTO // 3)
id_lungo = ponte_lungo._rispondi(
    chat_cons, lungo,
    markup=tg.tastiera([[{"testo": "prova", "dati": "sg:0"}]]))
check("una risposta lunga arriva a pezzi",
      len(api_lungo.messaggi) > 1, str(len(api_lungo.messaggi)))
check("e i pulsanti vanno solo sull'ultimo pezzo",
      all(m is None for _t, m in api_lungo.messaggi[:-1])
      and bool(api_lungo.messaggi[-1][1]),
      str([bool(m) for _t, m in api_lungo.messaggi]))
check("il numero del messaggio torna a chi chiama",
      id_lungo == len(api_lungo.messaggi), str(id_lungo))

# L'app e' quella che sa calcolarli (il ponte no): se questa funzione
# sparisse o tornasse cose senza prompt, in chat arriverebbero pulsanti
# che non fanno niente.
app_cons, _sess_cons = app_finta()
lista_app = app_cons._telegram_suggerimenti(bot["id"])
check("l'app sa calcolare i consigli", isinstance(lista_app, list)
      and bool(lista_app), str(lista_app)[:160])
check("e ognuno ha titolo e prompt",
      all(p.get("titolo") and p.get("prompt") for p in lista_app),
      str(lista_app)[:160])

# I consigli del telefono devono leggere la conversazione di QUEL bot: la
# finestra puo' essere su un altro, e il modello commenterebbe il turno
# sbagliato.
visti_bot = []
vero_sessione_bot = app_cons._sessione_bot
app_cons._sessione_bot = lambda b: (visti_bot.append(b.get("id")),
                                    _sess_cons)[1]
lista_bot = app_cons._telegram_suggerimenti(bot["id"])
check("i consigli Telegram leggono la sessione di quel bot",
      bool(visti_bot) and int(visti_bot[0]) == int(bot["id"]),
      str(visti_bot))
check("e li sanno ancora calcolare", isinstance(lista_bot, list)
      and bool(lista_bot), str(lista_bot)[:160])
# Non basta scegliere la sessione giusta: riepilogo e scambio che
# arrivano alla generazione devono essere i suoi, non quelli dell'altro
# bot o della finestra.
from orchestra import suggerimenti as _sug_mod  # noqa: E402

bot_altro = bots_mod.crea(nome="Altro")
sess_a, sess_b = SessioneFinta(), SessioneFinta()
sess_a._riepilogo = {"file": [{"percorso": "a.py"}]}
sess_b._riepilogo = {"file": [{"percorso": "b.py"}]}
sess_a.scambio_recente = lambda: "SCAMBIO-A"
sess_b.scambio_recente = lambda: "SCAMBIO-B"
app_cons._sessione_bot = lambda b: (
    sess_a if int(b["id"]) == int(bot["id"]) else sess_b)
visti = []
vero_proposte = _sug_mod.proposte
_sug_mod.proposte = lambda rie, **kw: (
    visti.append((rie, kw.get("conversazione"))), [])[1]
app_cons._telegram_suggerimenti(bot["id"])
app_cons._telegram_suggerimenti(bot_altro["id"])
check("ogni bot legge il proprio riepilogo",
      [v[0]["file"][0]["percorso"] for v in visti] == ["a.py", "b.py"],
      str([v[0] for v in visti]))
check("e il proprio scambio",
      [v[1] for v in visti] == ["SCAMBIO-A", "SCAMBIO-B"],
      str([v[1] for v in visti]))
_sug_mod.proposte = vero_proposte
app_cons._sessione_bot = vero_sessione_bot

# Un messaggio vecchio resta in chat con i suoi pulsanti: premendolo deve
# partire il prompt CHE STA SOTTO QUEI PULSANTI, non quello dell'ultimo
# turno. Con la mappa per chat il tocco prendeva la lista nuova, e partiva
# una richiesta che con quello che si stava leggendo non c'entrava.
proposte_finte[:] = [
    {"id": "verifica", "titolo": "Consiglio del turno uno",
     "prompt": "PROMPT-VECCHIO"},
]
ponte_cons.suggerimenti(chat_cons, 111)
proposte_finte[:] = [
    {"id": "verifica", "titolo": "Consiglio del turno due",
     "prompt": "PROMPT-NUOVO"},
]
ponte_cons.suggerimenti(chat_cons, 222)
check("i due messaggi ricordano ognuno i suoi prompt",
      (ponte_cons._suggeriti.get((chat_cons, 111)) or [{}])[0].get("prompt")
      == "PROMPT-VECCHIO"
      and (ponte_cons._suggeriti.get((chat_cons, 222)) or [{}])[0].get("prompt")
      == "PROMPT-NUOVO",
      str(sorted(ponte_cons._suggeriti))[:160])
prima_vecchio = len(turni_cons)
ponte_cons._pulsante({"data": "sg:0", "id": "cb-vecchio",
                      "message": {"message_id": 111,
                                  "chat": {"id": chat_cons}}})
check("un pulsante vecchio fa partire il prompt del suo messaggio",
      ponte_cons.aspetta(5) and turni_cons[-1:] == ["PROMPT-VECCHIO"],
      str(turni_cons[-2:]))
check("e non quello del turno nuovo",
      "PROMPT-NUOVO" not in str(turni_cons[prima_vecchio:]),
      str(turni_cons[prima_vecchio:]))
ponte_cons._pulsante({"data": "sg:0", "id": "cb-nuovo",
                      "message": {"message_id": 222,
                                  "chat": {"id": chat_cons}}})
check("e il pulsante del turno nuovo fa partire il suo",
      ponte_cons.aspetta(5) and turni_cons[-1:] == ["PROMPT-NUOVO"],
      str(turni_cons[-2:]))
# I prompt non si tengono per sempre: oltre il tetto, i pulsanti vecchi
# rispondono "scaduto" invece di crescere senza fine.
import orchestra.telegram as _tg_mod  # noqa: E402

for _n in range(_tg_mod.SUGGERITI_RICORDATI + 8):
    ponte_cons.suggerimenti(chat_cons, 5000 + _n)
della_chat_cons = sum(1 for c in ponte_cons._suggeriti if c[0] == chat_cons)
check("la mappa non cresce senza fine per una chat",
      della_chat_cons <= _tg_mod.SUGGERITI_RICORDATI,
      str(della_chat_cons))

# Il tetto e' per chat: su un bot con due chat collegate, i turni di una non
# devono far scadere i pulsanti ancora vivi dell'altra.
chat_due = "555000222"
tg.imposta_chat(bot["id"], chat_due, "seconda")
proposte_finte[:] = [
    {"id": "verifica", "titolo": "Consiglio della seconda chat",
     "prompt": "PROMPT-SECONDA"},
]
ponte_cons.suggerimenti(chat_due, 777)
for _n in range(_tg_mod.SUGGERITI_RICORDATI + 8):
    ponte_cons.suggerimenti(chat_cons, 7000 + _n)
check("i pulsanti dell'altra chat sopravvivono ai turni della prima",
      (chat_due, 777) in ponte_cons._suggeriti,
      str(sorted(ponte_cons._suggeriti))[:200])
prima_due = len(turni_cons)
ponte_cons._pulsante({"data": "sg:0", "id": "cb-due",
                      "message": {"message_id": 777,
                                  "chat": {"id": chat_due}}})
check("e premerli fa partire il loro prompt",
      ponte_cons.aspetta(5) and turni_cons[-1:] == ["PROMPT-SECONDA"],
      str(turni_cons[prima_due:]))

# Scollegare una chat deve portarsi via anche i prompt che il ponte teneva
# per lei: erano roba di quella conversazione, e restare in memoria fino al
# turno di qualcun altro che li sovrascrive vuol dire tenersi il testo di
# chi se n'e' andato.
chat_tre = "555000333"
tg.imposta_chat(bot["id"], chat_tre, "terza")
proposte_finte[:] = [
    {"id": "verifica", "titolo": "Consiglio della terza chat",
     "prompt": "PROMPT-TERZA"},
]
ponte_cons.suggerimenti(chat_tre, 999)
voci_prima = len(ponte_cons._suggeriti)
check("prima dello scollegamento i prompt della chat ci sono",
      (chat_tre, 999) in ponte_cons._suggeriti,
      str(sorted(ponte_cons._suggeriti))[:200])
# `/scollega` e' il comando che stacca la chat, non una chiamata diretta
# all'aiutante: il test guarda il percorso che l'utente usa davvero.
ponte_cons._gestisci({"text": "/scollega", "chat": {"id": chat_tre}})
check("scollegare la chat butta via i suoi prompt",
      not any(c[0] == chat_tre for c in ponte_cons._suggeriti),
      str(sorted(ponte_cons._suggeriti))[:200])
check("e non quelli delle altre chat",
      len(ponte_cons._suggeriti) == voci_prima - 1
      and any(c[0] == chat_cons for c in ponte_cons._suggeriti),
      str(voci_prima) + " -> " + str(len(ponte_cons._suggeriti)))
check("e la chat non riceve piu' turni",
      not tg.chat_collegata(bot["id"], chat_tre), "ancora collegata")
# L'aiutante da solo, senza comando di mezzo: due voci sulla stessa chat,
# e non ne resta nessuna (ne' quelle delle altre).
ponte_cons.suggerimenti(chat_tre, 555)
ponte_cons.suggerimenti(chat_tre, 666)
ponte_cons.dimentica_suggerimenti(chat_tre)
check("l'aiutante butta via tutte le voci di una chat",
      not any(c[0] == chat_tre for c in ponte_cons._suggeriti)
      and any(c[0] == chat_cons for c in ponte_cons._suggeriti),
      str(sorted(ponte_cons._suggeriti))[:200])
# Anche il pannello stacca le chat, e passa da un'altra strada: la rotta
# `/api/telegram/scollega`. Se buttasse via i prompt solo il comando, chi
# scollega dalla finestra lascerebbe in memoria quelli di una persona che
# non riceve piu' niente.
from orchestra.rotte_telegram import RotteTelegram
class AppScollega:
    def __init__(self, ponte):
        self._telegram_ponti = {bot["id"]: ponte}
        self.risposta = None

    def _json(self, corpo, stato=200):
        self.risposta = (corpo, stato)


def scollega_da_pannello(corpo):
    app_sc = AppScollega(ponte_cons)
    RotteTelegram._r_post_telegram_scollega(
        app_sc, "/api/telegram/scollega", corpo, None)
    return app_sc.risposta


chat_quattro = "555000444"
tg.imposta_chat(bot["id"], chat_quattro, "quarta")
ponte_cons.suggerimenti(chat_quattro, 1234)
check("la chat da scollegare dal pannello ha i suoi prompt",
      (chat_quattro, 1234) in ponte_cons._suggeriti,
      str(sorted(ponte_cons._suggeriti))[:200])
risposta_sc = scollega_da_pannello({"id": bot["id"], "chat_id": chat_quattro})
check("scollegare dal pannello butta via i prompt di quella chat",
      not any(c[0] == chat_quattro for c in ponte_cons._suggeriti)
      and (risposta_sc or ({}, 0))[1] == 200, str(risposta_sc)[:140])
check("e lascia stare le altre",
      any(c[0] == chat_cons for c in ponte_cons._suggeriti),
      str(sorted(ponte_cons._suggeriti))[:200])
# Il pannello sa anche staccare TUTTO: li' non resta niente da ricordare.
chat_cinque = "555000555"
tg.imposta_chat(bot["id"], chat_cinque, "quinta")
ponte_cons.suggerimenti(chat_cinque, 4321)
scollega_da_pannello({"id": bot["id"]})
check("\"stacca tutto\" butta via i prompt di ogni chat",
      ponte_cons._suggeriti == {}, str(sorted(ponte_cons._suggeriti))[:200])
# L'aiutante chiamato senza chat e' il caso di "stacca tutto": dopo la
# rotta la mappa e' vuota, quindi se ne rimette una per vederla sparire.
# "Stacca tutto" ha staccato anche questa, quindi si ricollega
# prima: i prompt seguono la chat, non il contrario.
tg.imposta_chat(bot["id"], chat_cons, "di nuovo")
ponte_cons.suggerimenti(chat_cons, 31337)
check("prima c'e' una voce da buttare", (chat_cons, 31337) in ponte_cons._suggeriti,
      str(sorted(ponte_cons._suggeriti))[:200])
ponte_cons.dimentica_suggerimenti()
check("l'aiutante senza chat butta via tutto", ponte_cons._suggeriti == {},
      str(sorted(ponte_cons._suggeriti))[:200])
# Un turno che finisce quando la chat e' gia' stata staccata (chi la
# scollega dal pannello mentre il turno gira) non deve ricordarsi i prompt
# di una conversazione che non c'e' piu'.
chat_mai = "555000999"
check("una chat scollegata non riceve prompt da ricordare",
      ponte_cons.suggerimenti(chat_mai, 4242) is False
      and not any(c[0] == chat_mai for c in ponte_cons._suggeriti),
      str(sorted(ponte_cons._suggeriti))[:200])
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("falliti:", ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
