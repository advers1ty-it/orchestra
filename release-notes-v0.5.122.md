# v0.5.122 — Doctor senza falsi allarmi, tre provider nuovi, timeout lungo per i motori locali

## Cosa cambia per chi usa Orchestra

### Il doctor non accusa più un motore locale

Con un provider senza chiave (Colibri, Ollama, LM Studio) il doctor stampava
«manca » con il nome vuoto e chiudeva con «configurazione incompleta»: la
chiave non esiste, e la sua assenza non è un requisito. Ora il controllo
della chiave salta, e il motore locale risulta a posto.

Un elenco modelli vuoto non si chiama più «connesso a X: 0 modelli»: è un
motore spento o un `/models` che non risponde. E se il modello configurato
non risulta nell'elenco del provider, il doctor lo dice (avviso, non errore).

### Niente codici colore nel pannello Diagnosi

I colori ANSI si accendono solo su un terminale vero (e rispettano
`NO_COLOR`): nel pannello Diagnosi, dove l'output finisce in una textarea,
arrivavano come `[1m`, `[32m`. Ora l'output catturato è testo pulito.

### Tre provider nuovi, e le schede aggiornate a dicembre

Aggiunti **Z.ai (GLM)**, **Cohere** e **Alibaba Model Studio**: chiave,
indirizzo e scheda in Opzioni → Provider.

Le schede sono state ricontrollate a dicembre 2026: Cerebras, Together,
Mistral e Hugging Face non hanno più un piano gratis (passano in «A
pagamento»); Groq resta gratis ma con limiti nuovi e senza i Llama.

### La scheda «Servizi» si chiama «Provider»

Tab, titolo, documentazione e testi: «Provider» dappertutto. Il pannello è
stato misurato a 390px (e a 320, 560, 720, 1024): una colonna, nessuno
sbordamento.

### Timeout lungo per i motori locali

Il prefill di un motore locale dura minuti: 900s per Colibri, Ollama e LM
Studio (`ORCHESTRA_TIMEOUT_LOCALE` lo cambia), 120s per gli altri. Con i
120s il socket si chiudeva a metà prefill, Colibri annullava e la chat
restava in lettura fino al fallback esaurito (misurato: 269s per 6.888
token).

### Un solo messaggio di sistema, anche per Qwen3 su Colibri

Qwen3 su Colibri risponde 400 «System message must be at the beginning» al
secondo system: al primo 400 l'adapter fonde i due system in uno e ritenta,
e se lo ricorda per i turni dopo.

## Dettagli tecnici

- `orchestra/cli.py`: `_colori_attivi()` (colori solo su tty, `NO_COLOR`
  rispettato); `cmd_doctor` salta la chiave per i provider che non ne hanno
  una, distingue l'elenco vuoto e avvisa se il modello non è nell'elenco.
- `orchestra/rotte_sistema.py`: `_senza_ansi()` sull'output dei comandi del
  pannello Diagnosi.
- `orchestra/providers.py`: `zai`, `cohere`, `alibaba` in `KNOWN_PROVIDERS`;
  `orchestra/keys.py`: chiavi in `WRITABLE`, schede in `FREE_SERVICES`
  (con Cerebras, Together, Mistral e Hugging Face in «A pagamento»).
- `orchestra/web/index.html` e `docs.html`: «Servizi» → «Provider».
- `orchestra/providers.py` e `fallback.py`: timeout locale 900s
  (`ORCHESTRA_TIMEOUT_LOCALE`), fusione dei due system al primo 400.
- `.gitignore`: `tests/_probe_edit/`; `tests/_dati_test/memory.md` fuori
  dall'indice (i test lo ricreano con l'intestazione).
- Test nuovi: `tests/test_doctor.py`, `tests/test_timeout_locale.py`,
  `tests/test_system_unico.py`.

## Verifiche

- `python tests/run_all.py` — tutto verde (doctor, timeout-locale,
  system-unico, runner-completo compresi)
