# v0.5.118 — Progetti modificabili, schemi più leggeri, correzioni

## Progetti: si creano senza cartella e si possono modificare

Prima un progetto si poteva solo creare — e solo indicando subito una
cartella — oppure cancellare. Se la cartella era sbagliata o c'era un
alias di troppo, bisognava rifarlo da zero.

Ora:
- si può creare un progetto senza indicare una cartella: Orchestra la
  crea da sola in Documenti/Orchestra/<nome>;
- si può modificare un progetto esistente (nota, alias, cartella)
  toccando solo i campi che si passano: un alias vuoto li cancella, un
  alias non passato resta com'è; la cartella deve esistere;
- il nome del progetto resta la chiave e non cambia;
- anche l'agente può creare e modificare progetti, con le nuove azioni
  del suo strumento.

## Proposta di AGENTS.md

Orchestra impara dal lavoro fatto sul progetto (fatti e comandi che si
ripetono) e, quando ne sa abbastanza, propone una bozza di AGENTS.md.
La bozza è scritta senza chiamare un modello, quindi non costa token, e
non viene salvata da sola: si accetta o si scarta dalla scheda del
progetto. Dopo un rifiuto aspetta sette giorni; dopo un'accettazione non
ripropone gli stessi contenuti.

## Schemi degli strumenti più corti: meno token a ogni chiamata

Ogni chiamata al modello porta con sé la descrizione di tutti gli
strumenti disponibili. Ora:
- c'è un profilo "immagine": lo strumento per le immagini si attiva
  solo quando la richiesta parla di immagini, foto, logo e simili
  ("logo" vale come parola intera: "catalogo" non lo attiva);
- le descrizioni di 20 strumenti sono state riscritte, con un terzo di
  testo in meno;
- lo schema dello strumento immagine è stato semplificato.

Risultato: il profilo base passa da 10.860 a 7.715 token per chiamata
(-29%), il profilo completo da 16.523 a 14.932.

## Interfaccia: via la striscia fantasma sopra la barra di guida

Mentre l'agente lavora, il campo di scrittura viene nascosto, ma il
riquadro che lo contiene restava visibile e vuoto: sopra la barra
"Guida il modello mentre lavora" compariva una striscia che sembrava
un campo di testo. Ora sparisce insieme al campo e torna quando torna
il campo.

## edit_file: una sostituzione che non cambia nulla è un errore

Se "trova" e "sostituisci" sono identici, il file non cambierebbe, ma
lo strumento rispondeva "sostituito". Ora risponde con un errore chiaro
e non scrive nulla, sia per una singola sostituzione sia per una voce
di un gruppo.

## Benchmark: si può fermare mentre gira

Un benchmark avviato non si poteva interrompere: l'unica scelta era
lasciarlo finire. Ora c'è il pulsante Ferma (rosso): il task in corso
si ferma subito e, se si ferma a metà, i punteggi non vengono salvati
(non sarebbero veri). Il registro resta.

## Test e manutenzione

- Il controllo su compare_files accetta ora "read-only" oppure "writes
  nothing": sono la stessa cosa.
- Il test end-to-end sull'aggiornamento, quando fallisce, riporta la
  risposta vera del server (stato HTTP, corpo, errore) invece di un
  valore vuoto.
- Nuovi test per la modifica dei progetti e per la proposta di
  AGENTS.md.
