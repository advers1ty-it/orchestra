# v0.5.110 — Agente e tool: esiti, delega, memoria e rifiuto della cartella dati

_Note costruite dai messaggi dei commit dopo `v0.5.109`: rileggile prima di pubblicarle._

## Agente e tool: esiti, delega, memoria e rifiuto della cartella dati

- `ToolResult.ok` e `testo_e_errore`: un errore come testo non e' piu' un
  successo, nell'agente, nella delega e nel contratto dei tool.
- Gli argomenti si legano alla firma prima di eseguire: un `TypeError`
  interno non e' piu' diagnosticato come argomento sbagliato.
- Delega: niente tool di sola lettura in parallelo (una sola sessione
  CDP), messaggio del figlio senza passi e modello usato prima del costo.
- Memoria: feedback di utilita', migrazione di una tabella `vettori` con
  la forma vecchia (11 s a ogni messaggio sul backend a file).
- Cartella dati: il rifiuto di `ORCHESTRA_HOME` dentro la radice di un
  repository arriva al primo uso dei dati, con un messaggio invece di un
  traceback all'import.
- Lint: dodici `except ... pass` in `contextlib.suppress` col tipo piu'
  stretto, piu' due `PY` rimasti in coda alle suite.

ðŸ¤– Generated with Codebuff
