# v0.5.120 — Allegati nell'API esterna, permessi del computer, backup senza chiave

## Cosa cambia per chi usa Orchestra

### Le API esterne accettano allegati

`POST /api/messaggio` ora porta anche i file: un programma esterno può
passare `allegati` come elenco di percorsi sul disco (`{"percorso": "..."}`)
o di data URL (`{"data_url": "data:..."}`), con la stessa validazione della
chat — firma del file, PDF letto come testo, tetto di 12 MB per file. La
risposta dice quali allegati sono entrati e quanti token stimati costano.
Se il modello attivo non legge le immagini, la richiesta viene rifiutata con
un 400 che dice quale modello è e perché, invece di mandare l'immagine a un
modello che non la guarda.

### I permessi del computer arrivano davvero all'utente

Il gate dei permessi del computer si importava dal modulo sbagliato
(`orchestra.tools._gate` invece di `orchestra.tools._guard`): l'errore
veniva letto come «nessun gate», quindi ogni azione desktop finiva negata
con «abilita ORCHESTRA_COMPUTER_USE=1» e la domanda all'utente non partiva
mai. Ora il gate si consulta, e il messaggio di rifiuto dice il nome giusto
della variabile (`ORCHESTRA_COMPUTER_USE`, tutto maiuscolo: `computer_use=1`
non viene letto) e dove sta il permesso nella web UI (Strumenti → Sistema →
Permessi). Si guarda anche il `.env` dell'istanza, non solo l'ambiente del
processo.

### Il backup si carica anche su un'istanza senza chiave

Su un'installazione nuova, senza la chiave del provider, l'app non è
«pronta» e ogni POST rispondeva 503 — compreso `/api/backup/carica`. Il
pannello Backup si apriva lo stesso (le GET passano), l'elenco degli archivi
c'era, ma caricare uno zip dava «Service Unavailable»: chi installa
Orchestra e vuole ripristinare il proprio archivio restava bloccato. Ora
carica, crea e ripristina sono raggiungibili anche senza sessione: sono
manutenzione, non chiedono un modello.
