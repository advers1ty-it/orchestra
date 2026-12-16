"""Server di un'istanza di Orchestra per il test delle due istanze.

Gira in un processo separato, con il proprio ORCHESTRA_HOME, la propria
porta e un provider finto: nessuna chiamata di rete e nessuna scrittura
nella cronologia vera. Carica il `.env` dell'istanza e serve le stesse
rotte del server vero.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestra import LLMResponse, webapp  # noqa: E402
from orchestra.session import Session  # noqa: E402
from orchestra.tools import default_registry  # noqa: E402


class ProviderEco:
    """Provider finto: risponde alla ultima richiesta e consuma token finti."""

    name = "finto"
    model = "m"

    def chat(self, messages, tools=None, **kw):
        ultimo = next((getattr(m, "content", "") for m in reversed(messages)
                       if getattr(m, "role", "") == "user"), "")
        return LLMResponse(content=f"eco: {ultimo}", model=self.model,
                           prompt_tokens=20_000, completion_tokens=10_000)


def main() -> int:
    porta = int(sys.argv[1])
    env = webapp.ambiente(webapp._env_path())
    provider = ProviderEco()
    sessione = Session(
        provider=provider,
        registry=default_registry(),
        system_prompt="SYS",
        config=webapp.LoopConfig(max_iterations=2),
    )
    app = webapp.OrchestraApp(env, session=sessione)
    app.ready = True
    app.error = ""
    app.porta = porta
    webapp.Handler.app = app
    httpd = webapp.OrchestraServer(("127.0.0.1", porta), webapp.Handler)
    print(f"pronto {porta}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
