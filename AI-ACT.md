# Trasparenza

Orchestra è un assistente di intelligenza artificiale. Questo file dice,
in italiano semplice, cosa significa per chi lo usa: cosa fa, cosa esce
dalla tua macchina, cosa non devi aspettarti.

## Stai parlando con un'IA

- Le risposte, il codice e i testi che leggi sono **generati da un
  modello**, non scritti da una persona. Possono essere sbagliati, e a
  volte lo sono con sicurezza.
- L'avviso «assistente IA» è nella barra in alto, sempre visibile.
- Puoi sempre vedere e disfare: `Δ` mostra cosa è cambiato nei file in
  questo turno, `↶` annulla l'ultima modifica. Il pulsante di stop
  interrompe il lavoro in corso.

## Cosa esce dalla tua macchina

Orchestra non ha un server suo, non ha account, non manda telemetria: non
esiste un «noi» che riceve i tuoi dati.

Quello che **viene inviato** è solo ciò che serve al modello per
rispondere, e va al provider che hai scelto in Opzioni:

- il testo che scrivi e il prompt di sistema;
- il contenuto dei file che l'agente legge per lavorare;
- gli screenshot, quando usa il browser;
- le immagini di riferimento, quando ne modifica una.

Vale l'informativa di quel provider: è lui che tratta quei dati. Le
chiavi API restano nel `.env` della cartella dati dell'istanza, lo storico dei turni nel
tuo `storico.db` — sono file tuoi, sulla tua macchina, e puoi cancellarli
quando vuoi. Se preferisci non far uscire niente, puoi usare un motore
locale (Ollama o simile) e quei dati non lasciano il computer.

## Modalità endpoint UE (opzionale)

In Opzioni → Modello puoi scegliere fra due livelli (nel `.env`:
`ORCHESTRA_RESIDENZA=eu` oppure `ORCHESTRA_RESIDENZA=eu-region`).

Valgono per entrambi:

- sono ammessi solo OpenRouter, Mistral e i motori locali (Ollama,
  LM Studio, Colibri); gli altri provider vengono bloccati;
- con OpenRouter, Orchestra legge `/api/v1/providers`, gli endpoint del
  modello e `/api/v1/endpoints/zdr`. Ammette solo endpoint il cui provider
  dichiara tutti i datacenter in UE/SEE (UE-27 più Islanda, Liechtenstein e
  Norvegia) e che risultano ZDR senza Safety Retention. Se un dato manca, è
  vuoto, misto, fuori area o non leggibile, l'endpoint è escluso;
- la richiesta chiede `allow_fallbacks: false`, `data_collection: "deny"` e
  `zdr: true`. Se il modello non ha nessun endpoint ammesso, non parte;
- catalogo e ripieghi mostrano solo ciò che è conforme; generazione di
  immagini ed embedding HTTP non sono coperti e restano bloccati.

I due livelli:

- **solo endpoint UE/SEE** (`eu`): OpenRouter globale; il vincolo riguarda
  gli endpoint di inferenza scelti, ma la richiesta passa da OpenRouter
  (società statunitense).
- **UE/SEE in-region** (`eu-region`): le richieste OpenRouter usano
  `https://eu.openrouter.ai/api/v1`, vengono decifrate in Europa e sono
  instradate solo verso endpoint in Europa; se non ce n'è uno disponibile,
  la richiesta fallisce invece di uscire dalla regione. Richiede un piano
  OpenRouter **Business** o **Enterprise**:
  - Business (upgrade self-serve): https://openrouter.ai/business e
    https://openrouter.ai/settings/manage-plan
  - Enterprise (contatto commerciale): https://openrouter.ai/enterprise/form
  - Dettagli: https://openrouter.ai/docs/guides/features/in-region-routing

  Anche con l'in-region routing, account, fatturazione, log di sicurezza e
  altri dati operativi OpenRouter possono restare negli USA. Per i dati
  personali servono anche un DPA e le garanzie contrattuali del caso.

**Conservazione e addestramento.** `data_collection: "deny"` esclude i
provider che raccolgono dati o addestrano su di essi; `zdr: true` restringe
il routing agli endpoint ZDR. Orchestra esclude anche gli endpoint con
Safety Retention, che possono conservare i prompt per il controllo abusi.
Restano fuori gli strumenti e i plugin lato OpenRouter (Orchestra non li
usa) e le eccezioni legali di OpenRouter (per esempio il controllo CSAM). Per
Mistral la conservazione e l'addestramento dipendono dal tuo account e dal
contratto con Mistral; con i motori locali i dati restano sul computer.

**AI Act.** L'AI Act non impone un divieto generale di conservazione o
addestramento a chi usa modelli di terzi. Per i sistemi ad alto rischio
richiede governance dei dati di input (art. 26, par. 4) e conservazione dei
log automatici per un periodo adeguato, almeno sei mesi (art. 26, par. 6);
per i dati personali valgono invece il GDPR e gli accordi con il fornitore.
Le impostazioni qui sopra sono una misura prudenziale di privacy e
residenza, non una certificazione di conformità all'AI Act.

## Le immagini generate sono dichiarate

Ogni immagine prodotta da Orchestra è marcata come contenuto sintetico:
un metadato dentro i PNG e un file `<nome>.ai.json` accanto
all'immagine, con generatore, provider, modello e data.

La marcatura è un metadato, non una filigrana: una ricodifica può
toglierla dal file. Il `.ai.json` resta finché resta il file.

## A cosa non serve

Orchestra scrive codice, non decide sulle persone. Non usarlo per:

- selezione, valutazione o licenziamento del personale;
- ammissioni scolastiche o universitarie, valutazioni d'esame;
- credito, assicurazioni, mutui;
- diagnosi, terapia, decisioni sanitarie;
- qualunque decisione che produca effetti giuridici su una persona.

Non è un prodotto certificato e non garantisce un risultato: è software
gratuito, sviluppato da **advers1ty-it** con l'aiuto di strumenti di IA
e rivisto prima di ogni rilascio. Il codice che genera va letto e provato
prima di finire in produzione — come tutto il codice generato.

## Se qualcosa non va

Le segnalazioni si aprono come issue sul repository GitHub del progetto.
Se il problema riguarda la sicurezza o un dato che non doveva uscire,
scrivilo nel titolo della issue: è la prima cosa che verrà letta.
