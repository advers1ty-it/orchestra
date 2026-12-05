# v0.5.111 — Finestra: la cronologia vera, il nome che firma, i riquadri che reggono

## Cronologia: la chat si legge dallo storico, non dal contesto compattato

Dopo una compaction `state.messages` e' il contesto del **modello** —
riepilogo, primo obiettivo, ultimi turni — e lo snapshot disegnava quello. Al
primo ricaricamento (o al polling del tunnel, che ricostruisce quando cambia il
numero di messaggi) una chat lunga sembrava cancellarsi da sola a fine turno,
lasciando solo le note della finestra.

Ora la vista legge il registro grezzo: la conversazione come e' stata
scambiata, che sopravvive alla compaction perche' e' anche cio' che lo storico
salva. Ci entrano pure le azioni (chiamate e risultati dei tool), altrimenti
dopo una potatura i tool sparivano dallo schermo, con un tetto di 8.000
caratteri per risultato.

Il riassunto della compaction veniva costruito col provider di nascita della
sessione: dopo un cambio modello continuava a chiamare il servizio vecchio e,
se non rispondeva, ripiegava in silenzio sul troncamento testa/coda — ecco il
modello nuovo che «non ricordava» i turni fusi. Ora il riassuntore si rilega al
provider in uso al cambio modello.

## Compattazione: la finestra dice che sta compattando

Riassumere il contesto e' una chiamata al modello e puo' durare decine di
secondi; l'utente lo scopriva solo a lavoro finito, con la riga «contesto
compattato», e nel frattempo la chat sembrava piantata. `fit_context` chiama ora
la callback `avvisa` prima della potatura e l'agente emette `compaction_start`:
la chat scrive «sto compattando», il ponte Telegram la manda come azione, il CLI
la stampa e la traccia la registra. Il caso opposto — contesto sopra soglia ma
niente da potare — si chiude con `compaction_attempt`, solo sopra soglia: sotto,
l'evento sarebbe rumore.

## Canali: permessi e domande sul canale di origine

`Session.da_telegram`, impostato in `send` tramite `origine_turno` ed ereditato
dai turni figli, tiene permessi e domande sul canale da cui e' partito il turno.
Prima `_canale_agente` mandava sempre anche al ponte Telegram, cosi' scrivendo
dalla finestra la richiesta suonava sul telefono dove non era stata chiesta;
fuori da un turno resta sulla finestra, e chi scrive da Telegram la riceve
ancora nella chat del bot che possiede la sessione.

## Riquadri: il piano e i progetti entrano nella finestra

Il modale del piano e delle domande non supera piu' l'altezza della finestra e
scorre solo il corpo, quindi i pulsanti restano a vista anche con un piano di
quaranta righe; la centratura passa a `margin: auto`, perche' un elemento
centrato piu' alto del viewport esce da sopra e da sotto. La colonna sinistra
della gestione progetti scorre quando i campi e «Registra» non entrano in una
finestra bassa.

## Nome, etichette e logo

Le risposte si firmavano «orchestra» anche a chi aveva scelto un'identita' o
aveva davanti un bot: il nome era una costante nel client. Ora la sessione porta
il nome che la riguarda — quello del bot se ce n'e' uno, altrimenti quello
dell'identita' — lo mette nello snapshot come `agente`, e il client firma con
quello; rinominare l'identita' aggiorna anche le risposte gia' disegnate, e
`POST /api/identita` risponde col nome della conversazione **attiva**.

Un'etichetta di 40 caratteri andava a capo su schermo stretto lasciando il
puntino orfano: ora sta su una riga sola, si tronca con i puntini e tiene il nome
intero nel `title`. Nel logo la parola era spezzata («Orches  tra») perche' il
`gap` del flex separava anche il testo dallo `<span>` che colora «tra».

## Service worker: il nome della cache segue gli asset

`app.css` e' servito cache-first, quindi il digest nel nome della cache si muove
con gli asset: senza, dopo un aggiornamento il browser avrebbe continuato a
mostrare il CSS vecchio. Il nome e' ricalcolato sul digest e `test_frontend_split`
pretende che combaci.

## Prezzi: il test arrotondava al pari, il codice per eccesso

La CI era rossa su tutte e sei le suite per «il costo per 10k segue il prezzo»:
`gpt-5.6-cyber` costa 0,0000125 per token, cioe' 0,125 per 10k, e il codice (JS)
scrive «~$0.13/10k» perche' `toFixed` arrotonda la meta' per eccesso mentre
l'aspettativa la ricalcolava in Python al pari. Il difetto era nell'aspettativa.
Ora arrotonda con `Decimal` dal valore binario e `ROUND_HALF_UP`, che riproduce
`toFixed`, con un controllo che blocca il ritorno all'arrotondamento di Python.

## Lint

`Callable` era importato e mai usato in `context.py`; l'annotazione della
callback `avvisa` lo usa, quindi il debito scende da 87 a 86 e la fotografia di
`test_lint.py` e' rigenerata.
