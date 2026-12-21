# v0.5.116 — Aggiornamenti dall'interfaccia e tool MCP a sessione avviata

Questa release raccoglie tutto quello che è cambiato dopo la 0.5.115.

## Aggiornamenti dall'interfaccia

- Quando esce una nuova versione, sotto la testata compare una **striscia discreta** («Aggiornamento disponibile») con il pulsante **Aggiorna e riavvia**, il pulsante **Novità** e la × per nasconderla fino alla prossima versione. Resta nel layout e non copre la chat.
- Nuova sezione **Opzioni → Aggiornamenti**: versione installata, stato del controllo, pulsante «Controlla aggiornamenti» e il **changelog letto dalle note delle release su GitHub** (le ultime 8, in cache per 30 minuti). Non c'è un file di changelog da tenere allineato: le note sono quelle pubblicate sulla release.
- **Aggiorna e riavvia** scarica lo zip della release, lo applica e riavvia Orchestra; la pagina si ricarica da sola. Se c'è un turno in corso, va fermato prima.
- Due rotte nuove: `GET /api/aggiornamento` (versione locale, remota, changelog) e `POST /api/aggiornamento/installa`.
- Il controllo aggiornamenti ora usa lo **zip allegato alla release** quando c'è (con sha256 verificabile) invece dello zipball generato da GitHub: la funzione che sceglieva l'asset esisteva ma non veniva chiamata.

## Tool MCP anche a sessione già avviata

- I tool dei server MCP vengono **ri-registrati nel registro a ogni turno**: un server connesso a metà conversazione è disponibile dal turno successivo, senza riaprire la chat. Prima il registro era una fotografia di quando nasceva la sessione.
- I tool MCP **sopravvivono al profilo scelto**: `applica_profilo` spegne tutto quello che non è nella lista del profilo, e i nomi dei tool MCP (`mcp_<server>__<tool>`) non possono starci perché dipendono dai server connessi. Senza la riattivazione, il primo turno con un profilo li spegneva.
- Nuova funzione `mcp.riattiva_tool_nel_registro(registry)`: registra i tool nuovi e riaccende quelli già presenti, restituendo quanti ne sono attivi.

## Correzioni e test

- Nuovo test in `tests/test_mcp.py` per il caso della sessione viva: registro costruito prima del connect, server connesso a metà chat, turno con profilo scelto → i tool del server sono attivi e il profilo resta quello.
- Nuovo test end-to-end dell'aggiornamento web (`tests/test_aggiornamento_web_e2e.py`): server temporaneo e download finto, applicazione dello zip, riavvio di Orchestra e ricarica della pagina.
- Il controllo del debito ruff resta al livello della fotografia: nessun rilievo nuovo e nessun `# noqa` senza motivo.
