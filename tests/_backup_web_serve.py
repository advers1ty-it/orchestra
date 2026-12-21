"""Server vero per il test end-to-end del backup dal pannello.

Chiama `webapp.serve`, cioe' la stessa funzione usata da
`orchestra.cli web`, e scrive il proprio pid in un file indicato da
`ORCHESTRA_TEST_PIDFILE`. Dopo il riavvio (os.execv) il file viene
riscritto, cosi' il test sa sempre quale processo fermare — anche su
Windows, dove execv cambia pid.
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def main() -> int:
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
    from orchestra import webapp

    webapp.serve("127.0.0.1", porta, open_browser=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
