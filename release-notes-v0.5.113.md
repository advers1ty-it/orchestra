# v0.5.113 — Tool desktop e fallback ricerca web

## Desktop

- **Appunti**: `computer_clipboard_read` e `computer_clipboard_write` leggono e scrivono testo negli appunti senza simulare `ctrl+c` o `ctrl+v`.
- **Attesa**: `computer_wait` aspetta che una finestra compaia o si chiuda, oppure che lo schermo cambi. Il tempo massimo è di 60 secondi.
- **Screenshot di una regione**: `computer_screenshot_region` cattura solo l'area richiesta. La regione viene rifiutata se esce dallo schermo.
- **Posizione delle finestre**: `computer_window_posizione` sposta e ridimensiona una finestra; prima ripristina le finestre ridotte o ingrandite.
- **Profilo automatico**: le richieste di attesa dello schermo scelgono il profilo "pieno" senza doverlo selezionare a mano.

## Ricerca web

- Se i motori gratuiti sono bloccati o non danno risultati, `web_cerca` può usare un fallback configurato in `orchestra/.env`: `ORCHESTRA_WEB_FALLBACK` (`searxng`, `brave`, `tavily` o `serper`), `ORCHESTRA_WEB_FALLBACK_URL` e `ORCHESTRA_WEB_FALLBACK_KEY`.
- Il fallback è spento di default e funziona anche se la libreria `ddgs` non è installata.
- Le variabili sono documentate in `orchestra/.env.example`.

## Sicurezza

Tutte le azioni desktop continuano a chiedere il permesso prima di eseguire qualsiasi operazione.
