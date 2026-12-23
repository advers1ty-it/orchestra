# v0.5.112 — Residenza UE, endpoint UE/SEE e tool desktop

## Residenza dei dati in Unione europea

- **Modalità solo endpoint UE/SEE**: limita provider, catalogo dei modelli, ripieghi e richieste agli endpoint ammessi. L'interfaccia mostra avvisi e filtri quando la modalità è attiva.
- **Residenza UE livello 2**: le richieste passano dal dominio europeo `eu.openrouter.ai`.
- **Filtro ZDR**: esclude anche gli endpoint con Safety Retention. L'interfaccia spiega i requisiti Business/Enterprise e i limiti legati all'AI Act.

## Più azioni sul desktop

Orchestra può gestire il desktop con nuovi strumenti, sempre con il permesso dell'utente:

- rotella del mouse, anche in una posizione precisa;
- scorciatoie da tastiera, per esempio `ctrl+c` o `alt+tab`;
- finestre: elenco, informazioni, attivazione, riduzione, ingrandimento, ripristino e chiusura;
- trascinamento del mouse;
- copia e incolla tramite gli appunti;
- screenshot di una sola finestra, senza catturare il resto dello schermo.

## Sicurezza

Ogni azione desktop chiede il permesso prima di partire. Se più finestre corrispondono al titolo o al processo indicato, Orchestra non ne chiude una a caso: si ferma e chiede un titolo più preciso.
