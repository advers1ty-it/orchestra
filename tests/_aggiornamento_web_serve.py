"""Server vero per il test end-to-end dell'aggiornamento dal web.

Gira su una copia temporanea dell'installazione: dopo il riavvio il
processo riparte dalla stessa riga di comando e importa il codice nuovo.
GitHub e' finto; lo zip arriva da un server locale del test.
"""

from __future__ import annotations

import os
import sys


def main() -> int:
    cartella = os.environ.get("ORCHESTRA_TEST_INSTALL", "")
    if cartella:
        sys.path.insert(0, cartella)
    pidfile = os.environ.get("ORCHESTRA_TEST_PIDFILE", "")
    if pidfile:
        try:
            with open(pidfile, "w", encoding="utf-8") as f:
                f.write(str(os.getpid()))
                f.flush()
        except OSError:
            pass
    porta = (int(sys.argv[1]) if len(sys.argv) > 1
             else int(os.environ.get("ORCHESTRA_TEST_PORT", "8737")))
    from orchestra import update as upd

    versione = os.environ.get("ORCHESTRA_TEST_VERSION", "9.9.9")
    info = upd.InfoRelease(
        tag="v" + versione,
        versione=versione,
        zip_url=os.environ.get("ORCHESTRA_TEST_ZIP_URL", ""),
        sha256=os.environ.get("ORCHESTRA_TEST_ZIP_SHA", ""),
        note=os.environ.get(
            "ORCHESTRA_TEST_NOTE",
            "## Novità\n- Prova aggiornamento dal web"),
        url="https://example.test/orchestra/releases/v" + versione,
        pubblicata="2026-12-22T10:00:00Z",
        nome="Aggiornamento di prova",
    )
    upd.ultima_release = lambda repo, token: info  # type: ignore[assignment]
    upd.elenco_release = lambda repo, token=None, quante=6: [info]  # type: ignore[assignment]

    from orchestra import webapp

    webapp.serve("127.0.0.1", porta, open_browser=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
