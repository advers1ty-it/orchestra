# v0.5.117 — Permessi e Benchmark in Strumenti, profilo auto, errori dei tool contati

Questa release raccoglie tutto quello che è cambiato dopo la 0.5.116.

## Permessi e Benchmark nel menu Strumenti

- **Permessi** e **Benchmark** non stanno più in Opzioni: sono voci del menu **Strumenti → Sistema** (con Opzioni) e aprono subito il proprio pannello. Togliere due sezioni da Opzioni lo rende più corto: le tab restano dieci.
- Il pannello **Permessi** è un overlay come quello del Benchmark: stato, pulsante «Prova il canale» e messaggio, senza perdere il posto in Opzioni.
- I pannelli a tutto schermo si **chiudono a vicenda**: aprirne uno mentre un altro è aperto chiude il primo, con la sua funzione di chiusura (ferma anche i timer, come il polling del benchmark). Vale per Opzioni, Benchmark, Permessi, Capacità, Progetti, Diff, Tracce e Consiglio.
- Restano fuori i dialog che **bloccano il turno** — la domanda di permesso, `ask_user`, la conferma MCP, l'onboard — che non si chiudono da soli.
- Documentazione aggiornata (menu Strumenti e box «Permessi e Benchmark»).

## Profilo auto per capacità

- Nuovi profili **browser**, **automazione** e **computer**; il profilo `auto` sceglie dal testo del messaggio, dai messaggi recenti e dall'ultimo tool usato, ed è il default di LoopConfig, CLI e webapp.
- Descrizioni dei tool **accorciate** (calendario, cron, edit_file, immagine, mcp, memoria, office, processo): meno token negli schemi, stessi parametri.
- **Correzione**: i tool di file eseguiti in parallelo (e i figli di `delega_multi`) vedevano la cartella di lavoro di default invece del progetto: un path relativo rispondeva «NON ESISTE» e uno assoluto chiedeva permesso. Ora root e nome del progetto vengono copiati nel thread del worker (`progetti._contesto_sessione` / `_applica_contesto_sessione`).

## Errori dei tool contati, e altri strumenti

- Un errore detto in italiano dai tool («NON ESISTE», «NESSUNA CORRISPONDENZA», «SCRITTURA FALLITA») non veniva contato come errore: il circuit breaker non lo vedeva, la card diceva ok e i tool puri lo mettevano in cache. Ora i prefissi sono riconosciuti.
- Nuovi tool per **spostare, cancellare e confrontare** file; la ricerca decodifica anche i file **cp1252**; enum sulle azioni dei tool.

## Test e strumenti

- `tests/test_focus_pannelli.py` copre la sovrapposizione tra pannelli, l'esclusione di `#domanda` e il focus fedele al browser (con il menu chiuso il focus va all'input, non al pulsante).
- Nuovo `tests/test_auto_profili.py`; `test_computer_tools` e `test_documenti` aggiornati ai nuovi profili.
- `tools/rilascia.py`: l'ultimo commit con il corpo vuoto non sparisce più dalle note (lo `.strip()` di `git()` mangiava i separatori 0x1f/0x1e, che per Python sono whitespace).
