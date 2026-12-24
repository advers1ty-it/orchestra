# v0.5.118 — edit_file: rifiuta una sostituzione con trova e sostituisci identici

## edit_file: rifiuta una sostituzione con trova e sostituisci identici

## test_file_ops: la descrizione di compare_files puo' dire "read-only" o "writes nothing"

L'asserzione pretendeva la frase esatta "writes nothing", che nessun altro
tool del repo usa: compare_files dice "Read-only", che e' lo stesso
contratto. Il controllo ora accetta l'una o l'altra forma, e resta il
divieto di chiamare "destinazione" il secondo parametro.

## UI: via la striscia che sembrava un input sopra la barra guida

Quando l'agente lavora, il form chat viene nascosto ma il <div class="row">
che gli disegna attorno bordo, sfondo e ombra restava acceso e vuoto:
sopra la barra "Guida il modello mentre lavora" compariva una striscia
che sembrava un campo di testo fantasma.

- il .row del composer prende l'id chat-row
- setBusy() spegne anche quello, insieme a #chat-form
- #chat-row[hidden] vince sul display:flex del riquadro
- aggiornato il digest della cache del service worker (app.css e' cambiato)
- test_ui: due controlli nuovi (occupato nasconde il riquadro, libero lo riporta)

## Progetti: creare senza percorso, modificare ed eliminare; la proposta di AGENTS.md

Un progetto registrato con la cartella sbagliata o un alias di troppo si
poteva solo cancellare e rifare. E "crea un progetto" pretendeva un
percorso scelto prima, mentre il progetto e' una cartella e Orchestra
puo' crearla da sola.

- registra() senza percorso crea Documenti/Orchestra/<slug> (cartella_default)
- POST /api/progetti/modifica: cambia nota, alias o percorso toccando solo
  i campi presenti (alias vuoto li cancella, alias assente no); il percorso
  deve esistere; il nome resta la chiave
- il tool progetti guadagna le azioni crea e modifica
- proposta_istruzioni.py: le cose imparate sul progetto e i comandi
  ricorrenti diventano una bozza meccanica di AGENTS.md (nessun modello,
  nessun token). Non scrive niente da sola: si accetta o si scarta dalla
  scheda del progetto; dopo uno scarto aspetta sette giorni, dopo
  un'accettazione non ripropone gli stessi fatti
- test: test_progetti_modifica.py, test_proposta_istruzioni.py, e le due
  rotte nuove nell'inventario di test_rotte.py

## Schemi dei tool: profilo immagine e descrizioni piu' corte

- nuovo profilo immagine (skill + immagine): immagine esce da base,
  ricerca e skill e si accende quando il testo parla di immagini, foto,
  logo (a parola intera: catalogo non e' un logo)
- descrizioni riscritte in 20 tool: -33% di testo
- schema di immagine sfoltito (via il default di zone.tipo)
- base 10.860 -> 7.715 token (-29%), pieno 16.523 -> 14.932
- test aggiornati: auto_profili, documenti, image_edit, image_gen

## e2e aggiornamento: il check fallito dice cosa ha risposto il server

Il check 'dopo il riavvio il controllo dice aggiornato' fallisce a volte
in CI (anche sul tag v0.5.117, prima di questo giro) con un aggDopo
vuoto che puo' essere un 404, un 401 o la risposta del fetch finto.
Nel dettaglio ora finiscono lo status HTTP, il corpo grezzo e l'errore
di parse: la prossima volta si legge la risposta vera invece di
indovinare.

## Benchmark: si puo' fermare mentre gira

Il benchmark partito non si poteva interrompere: modello sbagliato, o un
provider che risponde solo con rate limit, e l'unica scelta era pagarlo
fino in fondo.

- run_task accetta should_stop: se e' gia' vero non parte (nessuna
  chiamata), altrimenti lo passa all'agent come should_continue, cosi'
  il task in corso si cancella subito, non alla fine. Il risultato
  fermato non passa la verify: non e' un ok ne' un fail.
- POST /api/bench/stop alza il flag che il worker guarda prima di ogni
  modello e di ogni task; /api/bench/status lo espone. 409 senza
  benchmark in corso.
- Fermato a meta' i punteggi NON si salvano: un modello valutato su
  meta' dei task prenderebbe un punteggio che non e' il suo. Il log
  resta, il catalogo resta.
- Il bottone Avvia benchmark diventa Ferma (rosso) mentre gira, dice
  sto fermando... finche' il worker non esce, poi torna com'era. Nel
  ramo di chiusura il timer si ferma prima di toccare il bottone: un
  errore li' non deve lasciare un polling che interroga il vuoto.
- sw.js: digest della cache alzato (app.css e' cache-first).
