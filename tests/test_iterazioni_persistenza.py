"""Persistenza delle impostazioni tra riavvii.

Il difetto: il server legge ORCHESTRA_MAX_ITERS da os.environ (che non viene
aggiornato quando si salva via /api/iterazioni). Riavviando il server si
perde il valore salvato.
"""
import os
import shutil
import sys
import tempfile

# La radice del repository, come fanno le altre suite: eseguita dal runner
# (`python tests/test_x.py`) la suite ha in sys.path la propria cartella,
# non la radice, e `import orchestra` non risolve.
RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RADICE)

from orchestra import keys, webapp  # noqa: E402
from orchestra.providers import load_env  # noqa: E402


class _ProviderFinto:
    """Un provider che non si chiama: qui si prova la configurazione."""

    name = "finto"
    model = "finto-1"

    def chat(self, *a, **kw):  # pragma: no cover - non deve essere chiamato
        raise AssertionError("il provider non serve a questo test")


def _setup():
    """Crea una root di test isolata con un .env vuoto."""
    root = tempfile.mkdtemp(prefix="orchestra-persist-")
    env_path = os.path.join(root, ".env")
    with open(env_path, "w", encoding="utf-8") as f:
        f.write("ORCHESTRA_ROOT=" + root + "\n")
    # L'ambiente vince sul `.env`: qui non deve vincere niente, o il test
    # misurerebbe la macchina invece del file.
    for chiave in ("ORCHESTRA_MAX_ITERS", "ORCHESTRA_MODEL"):
        os.environ.pop(chiave, None)
    os.environ["ORCHESTRA_HOME"] = root
    return root, env_path


def _sessione_all_avvio(env_path):
    """La sessione che il server costruisce leggendo il `.env`.

    `_make_session` prende il file da `ENV_PATH` e il provider da
    `build_provider`: si sostituiscono per la durata della chiamata, cosi'
    il test prova il codice vero (lettura del `.env`) senza chiavi e senza
    rete. Prima il test costruiva un `Handler(root, reg)`: una classe di
    `BaseHTTPRequestHandler` non si istanzia da sola, ha bisogno di un
    socket e di un server, e il costruttore sollevava sempre.
    """
    env_prima, provider_prima = webapp.ENV_PATH, webapp.build_provider
    webapp.ENV_PATH = env_path
    webapp.build_provider = lambda *a, **kw: _ProviderFinto()
    try:
        return webapp.OrchestraApp._make_session("openrouter", "finto-1")
    finally:
        webapp.ENV_PATH, webapp.build_provider = env_prima, provider_prima


def test_iterazioni_persistono_dopo_riavvio():
    """Salvare 40, riavviare, deve leggere 40 (non 20)."""
    root, env_path = _setup()
    try:
        # Primo "avvio": `.env` vuoto -> default 20
        prima = _sessione_all_avvio(env_path)
        assert prima.agent.config.max_iterations == 20, (
            f"default atteso 20, trovato {prima.agent.config.max_iterations}"
        )

        # Salvataggio via API: scrive nel `.env`
        keys.scrivi(env_path, "ORCHESTRA_MAX_ITERS", "40")

        with open(env_path, encoding="utf-8") as f:
            contenuto = f.read()
        assert "ORCHESTRA_MAX_ITERS=40" in contenuto, (
            f"non ho trovato ORCHESTRA_MAX_ITERS=40 in {contenuto!r}"
        )

        # Secondo "avvio": deve leggere 40, non 20
        dopo = _sessione_all_avvio(env_path)
        assert dopo.agent.config.max_iterations == 40, (
            f"dopo riavvio atteso 40, trovato {dopo.agent.config.max_iterations}"
        )
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_modello_persistente_tra_avvii():
    """Il modello scelto deve sopravvivere al riavvio."""
    root, env_path = _setup()
    try:
        # La chiave vera che l'app legge all'avvio (`env.get(
        # "ORCHESTRA_MODEL")` in OrchestraApp.__init__).
        keys.scrivi(env_path, "ORCHESTRA_MODEL", "claude-opus-4-20250514")

        with open(env_path, encoding="utf-8") as f:
            contenuto = f.read()
        assert "ORCHESTRA_MODEL=claude-opus-4-20250514" in contenuto, (
            f"non ho trovato ORCHESTRA_MODEL=... in {contenuto!r}"
        )

        # Riavvio: l'env da cui nasce l'app e' riletto dal `.env`.
        assert load_env(env_path).get("ORCHESTRA_MODEL") == (
            "claude-opus-4-20250514")
    finally:
        shutil.rmtree(root, ignore_errors=True)


from _principale import principale


if __name__ == "__main__":
    sys.exit(principale(globals()))