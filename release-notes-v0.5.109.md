# v0.5.109 — Memoria: feedback di utilita' e supervisor durevole dei goal

_Note costruite dai messaggi dei commit dopo `v0.5.108`: rileggile prima di pubblicarle._

## Memoria: feedback di utilita' e supervisor durevole dei goal

Aggiunge il loop di feedback della memoria (colonna `utili`, metodi
`segna_utile`/`feedback`/`mark_useful`, azione `feedback` nel tool) e
il supervisor dei goal con lease/heartbeat, pausa/ripresa/annullamento
reali, root di progetto e riconciliazione lease-aware.

ðŸ¤– Generated with Codebuff

## Eval: harness per confrontare varianti di prompt/sistema sul benchmark

- run_task: parametri opzionali system_prompt, label e context_limit
- orchestra/eval.py: VarianteEval, esegui_eval, render_report
- CLI: comando eval con task filtrati e report punteggio_unico
- test_eval.py registrato in run_all

ðŸ¤– Generated with Codebuff

## Memoria: dedup semantica, retry/logging estrazione, unione LLM con provider attivo

- aggiungi: dedup semantica via embedder con cache globale, soglia 0.92
- estrai_fatti: retry su errori retryable/transitori con logging
- sessione: estrazione dagli ultimi 4 messaggi utente
- tools/memoria: ottimizza risolve il provider attivo con fallback
- test dedicati e registrazione in run_all

ðŸ¤– Generated with Codebuff

## Benchmark: tratta i 429 del provider come non misurabili

Un errore 429 / rate limit non e' un difetto del modello: il modello non ha
potuto rispondere. Il benchmark lo esclude dal punteggio (come i modelli
irraggiungibili) invece di contarlo come 0.00, e non interrompe il giro
sui task successivi. Cosi' repeated runs misurano la capacita', non i limiti
del free tier.

ðŸ¤– Generated with Codebuff

## Embedder: amplia il thesaurus con debug, performance, sicurezza e dati

Aggiunge quattro gruppi di concetto all'embedder locale (debug,
performance, sicurezza, dati) con sinonimi italiani, senza bump della
versione locale-it-v1. Rimuove sovrapposizioni e termini troppo generici
emersi in review (autorizzazione duplicata, log/stack, collo di bottiglia).

ðŸ¤– Generated with Codebuff

## Memoria: persiste mtime e size dell'indice per apertura calda

L'indice non si ricostruisce piÃ¹ a ogni apertura: mtime e size di
memory.md vengono salvati in una tabella `meta` dell'indice. Se non
cambiano e `fatti` non Ã¨ vuoto, `ricostruisci_se_cambiato` salta.
L'auto-riparazione resta: indice svuotato a mano -> ricostruzione
comunque. I percorsi incrementali (`aggiungi`) aggiornano `meta` via
`_salva_meta`. Migrazione automatica dei DB vecchi (meta assente ->
ricostruisce una volta). Apertura calda: 0,004 s invece di 0,25 s su
1000 fatti (~70x). Baseline lint aggiornata per il debito rimosso
(BLE001 188->187, S110 192->191).

ðŸ¤– Generated with Codebuff

## Memoria: ricerca semantica sopra l'indice FTS, con vettori derivati

La ricerca era solo lessicale: "come si pubblica una modifica?" non trovava
"il deploy passa da GitHub Actions", perchÃ© le due frasi non condividono una
parola. Un indice che risponde solo a chi ha giÃ  in mente il termine esatto Ã¨
un `grep`, non una memoria.

Lo strato nuovo sta sopra l'indice e non tocca la fonte di veritÃ : il vettore
si calcola dal testo dei fatti, vive accanto a loro nella tabella `vettori` e
si puÃ² buttare. La chiave Ã¨ il TESTO e non il `rowid`, perchÃ© i rowid cambiano
a ogni ricostruzione: cosÃ¬ i vettori si riusano invece di ripagarli â€” che con
un modello HTTP significa non pagarli due volte.

- `embeddings.py`: due implementazioni dietro un protocollo. Il default Ã¨
  locale e deterministico (radici, trigrammi, thesaurus di dominio), quindi
  funziona offline, senza chiavi, e i test non toccano la rete. `EmbedderHTTP`
  usa un endpoint compatibile OpenAI e si accende con `ORCHESTRA_EMBED_MODEL`,
  quando serve il significato vero e c'Ã¨ una chiave.
- `memoria_indice.py`: ricerca ibrida. FTS5 e coseno si fondono a ranghi
  reciproci invece di sommare i punteggi, perchÃ© BM25 e coseno non sono sulla
  stessa scala e normalizzarli li rende instabili. La soglia Ã¨ relativa al
  risultato migliore, perchÃ© quanto vale un coseno dipende dal modello. I
  concetti occupano dimensioni separate dai trigrammi: mescolati, il rumore
  lessicale copriva il segnale (misurato: coseno -0,09 al fatto giusto).
- I vettori non si calcolano all'apertura: li scrive l'insert insieme alla
  riga e, se mancano, li garantisce la prima ricerca semantica. `memory.md`
  non viene mai scritto, nÃ© da una ricerca nÃ© da una ricostruzione.

La suite `memoria-semantica` (22 check) difende il difetto e il contratto: il
lessico da solo non trova il fatto e l'ibrido sÃ¬, il termine esatto resta
primo, `memory.md` Ã¨ identico byte per byte anche dopo una ricostruzione, i
vettori tornano se l'indice si perde o se cambia il modello, e il filtro di
progetto vale anche per la vicinanza.

ðŸ¤– Generated with Codebuff

## Tipi: mypy non bloccante su types, context e rotte

Il type-checking non era configurato da nessuna parte, e `types.py`,
`context.py` e `rotte.py` sono i tre moduli in cui le annotazioni sono giÃ 
complete. Ora un job separato li controlla e puÃ² fallire senza fermare la
corsia principale: `continue-on-error` sul passo, il run resta verde e il
conteggio sta nel log del passo.

`follow_imports = "silent"` Ã¨ quello che rende il numero utile: senza,
mypy segue tutto il grafo e riporta 118 errori in 38 file, quasi tutti in
`tools/`, che non sono il perimetro di questa corsia. Sui tre moduli il
conteggio Ã¨ zero, quindi un errore nuovo si vede subito.

Zero non era: il primo giro trovava un disallineamento vero tra il
protocollo `Summarizer` e `summarizer_llm` â€” il primo parametro si chiama
`testo`, non `text`, e mypy lo rifiuta perchÃ© chi riceve un `Summarizer`
puÃ² chiamarlo per nome. Corretto il protocollo, non l'implementazione.

ðŸ¤– Generated with Codebuff

## CI: ruff con fotografia del debito, matrice 3.11-3.14 e prompt fuori dal registro

ruff entra in CI con le regole che trovano difetti (F, E9, B, S110,
BLE001) e con lint-baseline.json: il debito non deve crescere, e nemmeno
scendere senza rigenerare la fotografia, perche' un margine libero e'
spazio per un rilievo nuovo che nessuno vedrebbe. Chiudendo i primi
rilievi sono saltati fuori difetti veri: un nome non importato in
routing, due chiavi di dizionario duplicate, una chiusura che catturava
la variabile del ciclo.

La CI passa a una matrice 3.11/3.13 bloccante su Ubuntu e Windows e a
3.14 non bloccante: l'installer punta gia' alla 3.14 ed era l'unica
versione non verificata.

SYSTEM_PROMPT e i profili escono da tools/__init__.py (549 -> 285
righe): erano contenuto in un modulo importato da tutto. Il pacchetto
resta con le riesportazioni, l'adattatore del registro e
default_registry; i test che leggevano il prompt dal sorgente ora
guardano SYSTEM_PROMPT e gli insiemi dei profili.

Tre suite erano rosse in CI per motivi d'ambiente: il percorso con la
barra rovesciata vale solo su Windows (su Linux e' un nome di file
valido), e tempfile su Windows restituisce la forma corta 8.3 dei
percorsi. Ora si confrontano le cartelle con realpath, non le stringhe.

ðŸ¤– Generated with Codebuff

## Unifica Tool e ToolRegistry e riporta il runner a tutte suite verdi

Tool e ToolRegistry ora hanno una sola definizione in types.py, con gli
adattatori italiani in tools; spariscono quelli senza chiamanti (attivo,
tool, skill.registra) e attiva_delega torna idempotente sul registro
severo, che alla seconda chiamata sollevava.

Le sette suite escluse sono sistemate e registrate, con i difetti veri
che nascondevano: riparo dei tool orfani per un tool_call_id mancante,
id univoci in /api/permesso/prova, cartelle di prova senza pid e data
relativa nel fixture del calendario.

ðŸ¤– Generated with Codebuff
