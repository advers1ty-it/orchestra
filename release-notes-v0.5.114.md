# v0.5.114 — Più istanze, configurazione separata e API esterne

## Più istanze sullo stesso computer

- Ogni istanza ha una cartella dati sua (`ORCHESTRA_HOME`), una porta sua (`ORCHESTRA_PORT`) e log propri. Più istanze possono restare accese insieme su porte diverse usando lo stesso codice.
- La porta si sceglie in quest'ordine: `--port N`, poi `ORCHESTRA_PORT` nell'ambiente, poi `ORCHESTRA_PORT` nel `.env` della cartella dati, altrimenti `8737`. Il valore deve stare fra 1 e 65535; un valore non valido torna al default.
- Storico, memoria, budget, configurazione, skill personali e backup restano separati nella cartella dati di ciascuna istanza.
- `ORCHESTRA_ROOT` indica la cartella di lavoro dell'agente. Per due istanze conviene usare cartelle di progetto diverse.

## Configurazione per istanza

- `.env` (chiavi, provider, modello, budget e token), `budget_global.json`, lo stato e i log del remoto e le skill personali (`skills/scaricate`, `skills/generate`, `skills/.cestino`) stanno nella cartella dati dell'istanza, non più in quella del codice.
- Le skill incluse restano nella cartella del codice e si vedono comunque se le cartelle personali mancano.
- Le copie automatiche dal vecchio `orchestra/.env` e dalle vecchie cartelle di skill personali valgono solo per l'installazione normale, senza `ORCHESTRA_HOME`. Con `ORCHESTRA_HOME` un'istanza nuova non eredita chiavi né skill condivise.
- Backup e ripristino usano la cartella dati dell'istanza e salvano gli archivi in `<ORCHESTRA_HOME>/backup`. Con `ORCHESTRA_HOME` impostata, `backup --elenco` e `backup --tutte` considerano solo l'istanza corrente.
- L'avvio automatico registra una voce per ogni istanza: `Orchestra-<codice>` nella chiave Run di Windows oppure `orchestra-<codice>.desktop` in `~/.config/autostart` su Linux. La voce fissa la porta del momento e i log restano nella cartella dati.
- Attivare o disattivare un'istanza rimuove l'eventuale vecchia voce globale unica (`Orchestra` o `~/.config/autostart/orchestra.desktop`), senza toccare le voci delle altre istanze.

## API esterne

- `POST /api/messaggio` manda un messaggio all'agente, aspetta la fine del turno e restituisce testo, modello, provider e sessione. Accetta `messaggio`, `testo` o `text` e `timeout_secondi` (predefinito 120, massimo 300).
- `GET /api/budget/residuo` restituisce speso, limite, residuo, percentuale e stato di superamento per giorno e mese.
- Le due rotte richiedono `ORCHESTRA_API_TOKEN`, inviato come `Authorization: Bearer <token>` oppure `X-API-Key: <token>`. Senza token configurato rispondono 503; con token sbagliato 401; dopo 10 tentativi falliti in 60 secondi rispondono 429.
- Il token API è distinto dal token remoto e vale solo per l'istanza e il suo budget. Con l'accesso remoto attivo, da fuori queste rotte accettano solo il token dell'istanza.

## Gestore delle istanze

- Nuovo comando `python -m orchestra.cli istanze` con `crea`, `avvia`, `ferma`, `rimuovi`, `stato`, `elenco` e `menu`.
- `crea` assegna una cartella dati, una cartella progetto, una porta libera (la prima da 8737) e un token API distinto. Accetta `--porta`, `--cartella`, `--progetto` e `--token`; rifiuta doppioni, porte o token già usati e cartelle dati non vuote.
- `avvia` lancia il server in background e scrive PID e log nella cartella dati. `ferma` chiude solo il processo riconosciuto come quello dell'istanza. `stato` mostra stato, PID, porta, indirizzo, cartelle e log.
- `rimuovi` toglie dal gestore solo un'istanza ferma e chiede conferma. Senza `--cancella-dati` lascia intatti i dati; con `--cancella-dati` cancella la sola cartella dati dopo conferma esplicita, senza toccare la cartella progetto né i dati delle altre istanze.
- Il menu interattivo ha le voci stato, crea, avvia, ferma, rimuovi ed esci.
