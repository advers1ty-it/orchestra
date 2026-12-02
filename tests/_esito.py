"""Capire COSA e' andato storto in un test.

Il runner storico guardava solo il codice di uscita. Ma un codice di
uscita 1 vuol dire tre cose diverse:

  1. il test e' partito e ha trovato un difetto  -> FALLITO
  2. il test non e' mai partito (ImportError)     -> NON PARTITO
  3. il test e' morto per un errore unexpected  -> CRASH

Il caso 2 e' il peggiore, e perche' il runner non lo distingueva e' passato
inosservato per mesi. Un test che non parte non e' un test rosso: e' un
test ASSENTE. Il codice che copre non viene eseguito, e nessun report
dicono "quella zona non e' coperta" — dice solo "la suite e' fallita",
che si legge come "c'e' un difetto li'", cioe' il contrario.

Quattro suite ne soffrivano, tutte per la stessa ragione: un modulo
spostato e l'import rimasto indietro. Il sintomo era un ModuleNotFoundError
stampato in mezzo a 80 suite verdi, e nessuno ha guardato.

Qui la distinzione e' esplicita, e il codice di uscita del runner dice
anche QUALE. Un test che non parte e' un fallimento, ma un fallimento
diverso: e va detto.
"""

import locale
import os
import signal
import subprocess
import sys
import tempfile

# La codifica con cui le suite scrivono su Windows: quella della console, non
# UTF-8. Decodificare come UTF-8 un "e'" accentato scritto in cp1252 lo
# trasforma in U+FFFD, e stampare quel carattere sulla console cp1252 fa
# morire il runner mentre riporta l'output di una suite — cioe' il posto
# peggiore in cui puo' morire.
CODIFICA = locale.getencoding()

# Esiti possibili di una suite.
OK = "OK"
FALLITO = "FALLITO"          # il test e' partito e ha trovato un difetto
NON_PARTITO = "NON PARTITO"  # mai partito: import rotto, raccolto dei nomi
CRASH = "CRASH"              # partito e morto con un'eccezione
NON_AVVENUTO = "NON AVVENUTO"  # la corsa non e' stata possibile (API esterna)
SCADUTO = "SCADUTO"          # non ha finito entro il tempo: nessun verdetto

# I sintomi di un test che non ha mai iniziato a lavorare.
#
# Si cercano SOLO in stderr. In stdout no: un test puo' benissimo
# stampare la parola "ImportError" parlando di un difetto che ha
# trovato in un altro programma, e allora un test ROSSO sembrerebbe
# un test mai partito — il contrario esatto di quello che si vuole.
# Il traceback di un import rotto va su stderr, sempre.
_SINTOMI_NON_PARTITO = (
    "ModuleNotFoundError",
    "ImportError",
    "cannot import name",
    "No module named",
    "SyntaxError",
    "IndentationError",
)

# I sintomi di una corsa che NON E' POTUTA AVVENIRE: non un difetto del
# codice, ma nemmeno una verifica. Il test li stampa in stdout ed esce con
# un codice non-zero, cosi' il runner lo sa dalla bocca del test stesso
# invece di indovinarlo dal codice di uscita — che e' lo stesso di un
# test che ha trovato un difetto.
_SINTOMI_NON_AVVENUTO = (
    # l'e2e parla con il provider vero
    "IL PROVIDER NON HA RISPOSTO",
    # una sonda su un endpoint di terzi che non risponde piu'
    "LA SONDA NON E' PIU' DISPONIBILE",
    # il controllo del debito non ha lo strumento, o ce l'ha di un'altra
    # versione: i conteggi non sarebbero confrontabili con la fotografia
    "RUFF NON DISPONIBILE",
    "RUFF NON ALLINEATO",
)


class Esito:
    """Il risultato di una suite, con la ragione del fallimento."""

    def __init__(self, stato, codice, stdout="", stderr="", dettaglio="", nome=""):
        self.stato = stato
        self.codice = codice
        self.stdout = stdout
        self.stderr = stderr
        self.dettaglio = dettaglio
        self.nome = nome

    @property
    def ok(self):
        return self.stato == OK


def _prima_riga_significativa(testo):
    """La prima riga che dice qualcosa, saltando i Traceback decorativi."""
    for riga in (testo or "").splitlines():
        r = riga.strip()
        if not r:
            continue
        if r.startswith("File \"") or r.startswith("Traceback ("):
            continue
        return r
    return ""


def _riga_eccezione(testo):
    """La riga dell'eccezione: quella che dice COSA e' successo.

    Il traceback di un'eccezione finisce con la riga dell'eccezione:
    "ZeroDivisionError: division by zero". Quella e' l'informazione,
    non la riga di codice prima ("x = 1 / 0"), che dice solo DOVE.

    COME SI RICONOSCE, senza euristiche fragili
    -------------------------------------------
    Nel traceback di Python le righe del codice sono indentate ( quattro
    spazi) e l'ultima riga — l'eccezione — non lo e'. Dopo il traceback
    puo' venire un messaggio del programma, che non e' indentato: se
    prendessi "l'ultima riga non indentata", prenderei quella.

    Quindi: prendo le righe INDENTATE del blocco traceback, e la
    prima non indentata DOPO l'ultima di quelle. Nella pratica: la
    prima riga non indentata che segue l'ultima riga di codice.
    """
    righe = (testo or "").splitlines()
    # l'indice dell'ultima riga indentata dentro il traceback
    ultimo_codice = -1
    for i, riga in enumerate(righe):
        if riga.startswith("    ") and riga.strip():
            ultimo_codice = i
    if ultimo_codice < 0:
        return ""
    for riga in righe[ultimo_codice + 1:]:
        s = riga.strip()
        if not s:
            continue
        # la prima riga non indentata dopo il codice e' l'eccezione
        if not riga.startswith(" "):
            return s
        # dentro al traceback: e' la riga dell'eccezione
        return s
    return ""


def classifica(codice, stdout, stderr):
    """Distingue FALLITO da NON PARTITO da CRASH.

    L'ordine dei controlli conta. Un ModuleNotFoundError e' un ImportError
    dentro un traceback: se si guarda prima "c'e' un traceback", ogni
    import rotto sembra un crash, e il crash sembra un test fallito. La
    domanda giusta e' prima: questo test ha mai iniziato a fare il suo
    lavoro?
    """
    err = stderr or ""

    if codice == 0:
        return Esito(OK, codice, stdout, stderr)

    # Non e' partito: il sintomo e' in stderr, e la riga piu' utile e'
    # quella che nomina il modulo mancante.
    #
    # MA solo se il test non ha scritto niente. Un ImportError sollevato
    # DENTRO un test (non all'import) e' un test partito che e' morto:
    # la differenza si vede in stdout — un test che ha stampato
    # qualcosa ha iniziato a lavorare. Senza questo controllo, un
    # "import" dentro una funzione di test veniva dichiarato "mai
    # partito", e il difetto vero (l'eccezione) spariva dietro una
    # parola che parla d'altro.
    for sintomo in _SINTOMI_NON_PARTITO:
        if sintomo in err and not (stdout or "").strip():
            return Esito(NON_PARTITO, codice, stdout, stderr,
                        _dettaglio_import(err))

    # Un traceback con un'eccezione non prevista: il test e' partito e
    # poi e' morto. Diverso da "ha trovato un difetto": qui non c'e'
    # nessun verdetto, c'e' un codice che non arriva in fondo.
    if "Traceback (most recent call last)" in err:
        # La riga dell'eccezione ("ZeroDivisionError: division by
        # zero") dice COSA e' successo; la riga di codice prima dice solo
        # DOVE. Quella che serve e' la prima.
        dettaglio = _riga_eccezione(err) or _prima_riga_significativa(err)
        return Esito(CRASH, codice, stdout, stderr, dettaglio)

    # Niente traceback: il test e' partito e ha deciso che qualcosa
    # non torna. E' il caso normale, e la riga "FALLITI:" dice quali.
    #
    # Ma c'e' un caso in cui la corsa NON e' avvenuta: l'e2e parla con
    # l'API vera, e se il provider non risponde non c'e' nessun verdetto
    # sul codice. Il test lo dice ("IL PROVIDER NON HA RISPOSTO"), e
    # non e' un difetto: e' la rete. Confonderlo con un test rosso
    # fa litigare con il provider invece che col codice.
    #
    # Stessa cosa per le sonde su endpoint di terzi: se il modello
    # gratuito su cui misurano un contratto viene ritirato, la sonda non
    # puo' verificare niente — e un rosso fisso su una funzione che non
    # esiste piu' e' rumore che nasconde i difetti veri.
    for sintomo in _SINTOMI_NON_AVVENUTO:
        if sintomo in (stdout or ""):
            return Esito(NON_AVVENUTO, codice, stdout, stderr,
                        _prima_riga_significativa(stdout))

    return Esito(FALLITO, codice, stdout, stderr, _elenco_falliti(stdout))


def _dettaglio_import(testo):
    """La riga che dice cosa non si trova.

    "No module named 'orchestra.skill_tools'" e' l'informazione che
    basta a capire il difetto. Il traceback intero non serve: e' la
    stessa riga detta quattro volte, e nasconde quella che conta.
    """
    for riga in (testo or "").splitlines():
        r = riga.strip()
        if ("No module named" in r or "cannot import name" in r
                or "ModuleNotFoundError" in r or "ImportError" in r):
            return r
    return _prima_riga_significativa(testo)


def _elenco_falliti(stdout):
    """I nomi delle asserzioni fallite, se il test li stampa."""
    for riga in (stdout or "").splitlines():
        if riga.startswith("FALLITI:"):
            return riga[:200]
    return ""


# Quanto tempo ha una suite prima di essere dichiarata scaduta.
#
# Non e' un obiettivo: e' il punto in cui "sta lavorando" smette di essere
# una spiegazione plausibile. Le suite normali finiscono in pochi secondi;
# quelle che avviano un server, un browser o un processo possono metterci
# minuti. Oltre, il silenzio e' quasi sempre un'attesa che non finira' mai:
# un server che non risponde, un canale che aspetta un evento che nessuno
# manda. Le suite MCP e permessi si impuntavano proprio cosi'.
SCADENZA = 300


def _chiudi_albero(proc) -> None:
    """Uccide la suite E i processi che ha avviato.

    Fermare il solo figlio diretto lascerebbe vivi i server e i processi
    che il test ha avviato: restano in ascolto su una porta, e la corsa
    dopo fallisce per "indirizzo gia' in uso" — un difetto che sembra del
    codice e invece e' un residuo della corsa prima.
    """
    if os.name == "nt":
        # taskkill /T scende l'albero: su Windows non c'e' un gruppo di
        # processi da segnalare come su POSIX.
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=20)
            return
        except Exception:  # noqa: BLE001 - resta il kill diretto
            pass
    else:
        # start_new_session mette la suite in un gruppo suo: killpg prende
        # anche i nipoti.
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            return
        except Exception:  # noqa: BLE001
            pass
    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass


def esegui(script, cwd=None, env=None, timeout=SCADENZA):
    """Esegue una suite e classifica l'esito.

    Il timeout e' per suite, non per la corsa: una suite che si blocca non
    e' un test che passa, e' un test che non dice niente — e senza un
    limite il runner resta appeso con lei, e non dice niente nemmeno lui.
    Con il limite la corsa finisce sempre, e il riepilogo dice QUALI suite
    sono scadute.

    Scaduta non e' ne' FALLITO ne' CRASH: non c'e' nessun verdetto sul
    codice, c'e' solo un'attesa. Ma non e' nemmeno un verde: il codice che
    copre non e' stato verificato.
    """
    extra = {}
    if os.name != "nt":
        extra["start_new_session"] = True
    # Su file e non su tubi: quello che la suite ha stampato prima di
    # bloccarsi e' l'unica traccia di DOVE si e' fermata, e un tubo letto a
    # meta' da `communicate` non si rilegge quando la lettura e' scaduta.
    with tempfile.TemporaryFile() as _out, tempfile.TemporaryFile() as _err:
        proc = subprocess.Popen([sys.executable, script], cwd=cwd, env=env,
                                stdout=_out, stderr=_err, **extra)
        scaduta = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _chiudi_albero(proc)
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                pass
            scaduta = True
        _out.seek(0)
        out = _out.read().decode(CODIFICA, "backslashreplace")
        _err.seek(0)
        err = _err.read().decode(CODIFICA, "backslashreplace")
    if scaduta:
        return Esito(SCADUTO, -1, out, err,
                     f"scaduta dopo {timeout}s: non ha finito",
                     os.path.basename(script))
    esito = classifica(proc.returncode, out, err)
    esito.nome = os.path.basename(script)
    return esito
