# Orchestra

Un assistente AI che lavora **sul tuo computer**. Gli scrivi in italiano
cosa vuoi ottenere, e lui lo fa: legge e scrive file, esegue comandi,
cerca sul web, apre il browser, controlla il risultato. Se il lavoro è
grande lo spezza in sotto-compiti e li porta avanti anche mentre non
guardi.

Tutto in locale, gratis, **senza account e senza abbonamenti**: l'unica
spesa sono le chiamate al modello che scegli tu (e con un motore locale
non spendi niente).

Un progetto di **advers1ty-it**. Il codice è scritto a quattro mani con
modelli di intelligenza artificiale — Claude, GPT e altri — e ogni
modifica viene letta, provata e committata da una persona prima di finire
in una release: nessuna riga arriva qui senza che qualcuno l'abbia capita.

> Orchestra è un programma che gira solo sulla tua macchina: non esiste un
> server nostro, nessuno riceve i tuoi dati, e puoi cancellare tutto
> chiudendo la cartella.

---

## Installazione (Windows, la via semplice)

1. Vai su **[Releases](https://github.com/advers1ty-it/orchestra/releases/latest)**
   e scarica `Installa-Orchestra.bat`. Non servono Git né un account GitHub.
2. Lancialo con un doppio clic. Se manca Python lo installa lui, controlla i
   certificati di Windows e ti chiede quali funzioni aggiuntive vuoi
   (ricerca web, immagini, PDF, voce, tunnel): Invio = tutte, `0` = nessuna.
3. Sul Desktop compare **Avvia Orchestra**: usalo ogni volta che vuoi
   partire. Si apre il browser su `http://127.0.0.1:8737`.

Se hai già installato Orchestra, rilanciare l'installer **aggiorna** senza
toccare `.env` nella cartella dati dell'istanza, i database, il token di
Telegram o le skill.

## Installazione (Linux, la via semplice)

Serve Python 3.11 o superiore e il modulo `venv`. Se mancano, l'installer
propone di installare i pacchetti di sistema con `sudo`: mostra prima i
comandi e chiede conferma. `--no-sistema` salta questa parte e stampa le
istruzioni. Non serve Git né un account GitHub, e non vengono aggiunti
repository di terze parti.

Su Windows l'installer punta alla 3.14 (con un fallback se non è
installabile); su Linux usa la versione più recente già presente, preferendo
la 3.14 se è utilizzabile e accettando 3.11+. Non viene forzata la 3.14: la maggior
parte delle distribuzioni non la pacchettizza, e aggiungere un repository
esterno sarebbe più rischioso che utile.

1. Scarica `Installa-Orchestra.sh` dalla pagina
   **[Releases](https://github.com/advers1ty-it/orchestra/releases/latest)**,
   oppure da terminale:

   ```bash
   curl -fsSL -o Installa-Orchestra.sh \
     https://github.com/advers1ty-it/orchestra/releases/latest/download/Installa-Orchestra.sh
   bash Installa-Orchestra.sh
   ```

2. L'installer scarica l'ultima versione, crea un ambiente Python isolato in
   `~/.local/share/orchestra`, prepara il comando `orchestra` in
   `~/.local/bin` e aggiunge **Avvia Orchestra** al menu applicazioni (e al
   Desktop, se la cartella esiste). Se Python o `venv` mancano, prima chiede
   il permesso di installarli con `sudo`. Chiede anche se installare ricerca
   web, immagini e PDF: Invio = sì, `n` = no; `--no-deps` salta la domanda.
3. Avvia con **Avvia Orchestra** o con:

   ```bash
   ~/.local/share/orchestra/Avvia-Orchestra.sh
   ```

   Si apre il browser su `http://127.0.0.1:8737`. Per fermarlo:
   `~/.local/share/orchestra/Orchestra.sh ferma`.

Rilanciare l'installer aggiorna il codice senza toccare `.env`, database,
memoria, token o skill. I dati e la configurazione restano nella cartella
dati dell'istanza (`~/.orchestra/<codice>`, oppure `ORCHESTRA_HOME` se
impostata). Le funzioni
aggiuntive si possono installare anche dopo da **Opzioni → Dipendenze**.

Su Linux l'automazione del mouse, della tastiera e delle finestre richiede
`xdotool` (X11) e gli appunti richiedono `xclip` o `xsel`; senza, i tool del
computer dicono cosa manca invece di fallire in silenzio. Il rendering e gli screenshot delle pagine web richiedono Google
Chrome o Chromium (il fetch testuale funziona lo stesso). La trascrizione
audio (`faster-whisper`) e `cloudflared` per il tunnel sono opzionali e si
installano a parte. Su Linux la sandbox dei comandi (`ORCHESTRA_SANDBOX=1`
nel `.env`) richiede `bubblewrap`: l'installer Linux lo propone e si
installa anche da **Opzioni → Dipendenze**. L'avvio automatico usa `~/.config/autostart`, quindi
funziona sui desktop che rispettano lo standard XDG (GNOME, KDE, XFCE);
ogni istanza ha una sua voce, distinta da quella delle altre.

## Pulizia dei file temporanei

Gli screenshot e le catture dell'agente (schermo, finestre, regioni, pagine
web) finiscono in `<cartella dati>/tmp/agente`, non nella cartella del
codice. All'avvio del server i file di quella cartella più vecchi di 7
giorni vengono rimossi da soli: `ORCHESTRA_PULIZIA_GIORNI` cambia i giorni
(e `0` spegne la pulizia automatica).

I file creati o scaricati dall'agente nel progetto vengono registrati in
`<cartella dati>/file_agente.json` e **non** si cancellano da soli. Senza
un progetto attivo la cartella di lavoro è `<cartella dati>/lavoro`, non
quella di installazione di Orchestra. Per vederli e rimuoverli usa il tool
`pulizia` oppure il terminale:

```bash
python3 -m orchestra.cli pulizia                    # anteprima, non cancella
python3 -m orchestra.cli pulizia --giorni 14
python3 -m orchestra.cli pulizia --estensioni png,jpg,pdf --cartella output --ricorsivo
python3 -m orchestra.cli pulizia --file vecchio.txt --applica
```

Senza `--applica` (e senza `conferma=true` nel tool) mostra solo l'anteprima.
La scansione per estensioni cerca i file vecchi anche se non sono nel
registro; la cancellazione non tocca `.env`, chiavi, file dell'applicazione
e collegamenti simbolici.

## Più istanze sullo stesso computer

Guida pratica per tenere accese insieme due o più istanze di Orchestra
usando lo stesso codice. Ogni istanza è un processo separato, con la sua
cartella dati, la sua porta, la sua configurazione e i suoi log.

### 1. Cartella dati e porta

Scegli per ogni istanza una cartella dati e una porta diverse. Per esempio:

- **Istanza A**: `ORCHESTRA_HOME=$HOME/.orchestra/cliente-a`,
  `ORCHESTRA_PORT=8737`, indirizzo `http://127.0.0.1:8737`.
- **Istanza B**: `ORCHESTRA_HOME=$HOME/.orchestra/cliente-b`,
  `ORCHESTRA_PORT=8738`, indirizzo `http://127.0.0.1:8738`.

Su Windows usa per esempio `ORCHESTRA_HOME=%LOCALAPPDATA%\orchestra\cliente-a`
e `%LOCALAPPDATA%\orchestra\cliente-b`. Le cartelle devono essere diverse e
fuori dalla cartella del codice: contengono `.env`, storico, memoria, skill
personali, log e backup. Non fare usare la stessa cartella dati a due
processi accesi.

`ORCHESTRA_HOME` va impostata nell'ambiente prima di avviare il processo.
Se manca, vale la cartella dati normale dell'installazione: una sola istanza
può usare quella cartella.

La porta si sceglie in quest'ordine: `--port N` sulla riga di comando, poi
`ORCHESTRA_PORT` nell'ambiente, poi `ORCHESTRA_PORT` nel `.env` della
cartella dati, altrimenti `8737`. Il numero deve essere fra 1 e 65535 e non
deve essere già occupato. Scrivi per esempio `ORCHESTRA_PORT=8738` nel
`.env` dell'istanza B, così la porta resta la stessa con il launcher e
l'avvio automatico.

Su Linux o macOS, in due terminali:

```bash
# Istanza A
ORCHESTRA_HOME="$HOME/.orchestra/cliente-a" \
ORCHESTRA_PORT=8737 \
ORCHESTRA_ROOT="$HOME/progetti/cliente-a" \
  python3 -m orchestra.cli web --no-browser

# Istanza B
ORCHESTRA_HOME="$HOME/.orchestra/cliente-b" \
ORCHESTRA_PORT=8738 \
ORCHESTRA_ROOT="$HOME/progetti/cliente-b" \
  python3 -m orchestra.cli web --no-browser
```

Su Windows, in due finestre PowerShell:

```powershell
# Istanza A
$env:ORCHESTRA_HOME="$env:LOCALAPPDATA\orchestra\cliente-a"
$env:ORCHESTRA_PORT="8737"
$env:ORCHESTRA_ROOT="$env:USERPROFILE\progetti\cliente-a"
python -m orchestra.cli web --no-browser

# Istanza B
$env:ORCHESTRA_HOME="$env:LOCALAPPDATA\orchestra\cliente-b"
$env:ORCHESTRA_PORT="8738"
$env:ORCHESTRA_ROOT="$env:USERPROFILE\progetti\cliente-b"
python -m orchestra.cli web --no-browser
```

Apri `http://127.0.0.1:8737` e `http://127.0.0.1:8738`. Chiavi, budget,
storico, memoria, skill personali, log e backup restano separati nelle due
cartelle dati. Con `ORCHESTRA_HOME` impostata non partono le copie
automatiche del vecchio `.env` né delle vecchie skill personali dalla
cartella del codice: un'istanza nuova non eredita chiavi né skill condivise.

### 2. ORCHESTRA_ROOT: la cartella di lavoro

`ORCHESTRA_ROOT` dice in quale cartella l'agente legge e scrive quando non
c'è un progetto attivo. Non è la cartella dati: non impostarla su
`ORCHESTRA_HOME`. Se manca, la cartella di lavoro stabile è
`<cartella dati>/lavoro`, separata da `<cartella dati>/tmp/agente` dove
stanno i file temporanei; la cartella di installazione non viene usata.
Se vuoi una cartella di progetto esplicita per ogni istanza, impostala
come negli esempi qui sopra.

`ORCHESTRA_ROOT` va esportata nell'ambiente (non nel `.env`, che viene letto
per le altre impostazioni). Nell'interfaccia **Progetti** puoi anche
scegliere un progetto attivo: quella scelta vince su `ORCHESTRA_ROOT` e
resta legata alla conversazione.

### 3. Token API separati

Metti un `ORCHESTRA_API_TOKEN` diverso nel `.env` di ogni istanza: scegli
due token lunghi e distinti e non riusare quello dell'istanza A in B. Le
API esterne usano il token dell'istanza su cui arrivano la richiesta e la
porta giusta:

```bash
# il token di A vale sulla 8737; quello di B vale sulla 8738
curl -s http://127.0.0.1:8737/api/budget/residuo \
  -H "Authorization: Bearer TOKEN_A"
curl -s http://127.0.0.1:8738/api/budget/residuo \
  -H "X-API-Key: TOKEN_B"
```

Sostituisci `TOKEN_A` e `TOKEN_B` con i valori scritti nei due `.env`.
Valgono anche per `POST /api/messaggio`. Senza token configurato l'istanza
risponde 503; con un token sbagliato 401; dopo 10 tentativi falliti in 60
secondi risponde 429. Il token remoto (`ORCHESTRA_REMOTE_TOKEN`) è un'altra
cosa e resta separato.

### 4. Avvio automatico

Attiva l'avvio automatico da **Opzioni → Avvio automatico** dentro ciascuna
istanza. Orchestra registra una voce distinta per ogni cartella dati
(`Orchestra-<codice>` nella chiave Run di Windows, un file
`orchestra-<codice>.desktop` in `~/.config/autostart` su Linux), con
`ORCHESTRA_HOME` e `ORCHESTRA_PORT` dell'istanza. I log `orchestra.log` e
`orchestra.err.log` finiscono nella cartella dati. Se esiste ancora la
vecchia voce globale unica (`Orchestra` nella chiave Run o
`~/.config/autostart/orchestra.desktop`), attivare o disattivare la voce di
un'istanza la rimuove: così al login non partono due server. Disattivare
un'istanza toglie la sua voce e l'eventuale vecchia voce globale, senza
toccare le voci delle altre istanze.

Scrivi la porta nel `.env` dell'istanza prima di attivare l'avvio
automatico: la voce registrata fissa la porta di quel momento. Se cambi
porta dopo, disattiva e riattiva l'avvio automatico di quell'istanza. I
launcher `Orchestra.sh` e `Orchestra.cmd` usano la cartella dati e la porta
dell'istanza: per avviare una seconda istanza dal launcher, esporta prima
`ORCHESTRA_HOME` e `ORCHESTRA_PORT` e poi lancialo.

### 5. Backup e ripristino

Ogni istanza salva i suoi dati e i suoi archivi nella propria cartella
dati: il backup predefinito va in `<ORCHESTRA_HOME>/backup`. L'archivio
contiene storico, memoria e configurazione e, se non usi `--senza-chiavi`,
anche il `.env` con chiavi e token: tienilo al sicuro e non condividerlo.

Per salvare un'istanza, esegui il comando con il suo `ORCHESTRA_HOME`:

```bash
ORCHESTRA_HOME="$HOME/.orchestra/cliente-a" python3 -m orchestra.cli backup
ORCHESTRA_HOME="$HOME/.orchestra/cliente-b" python3 -m orchestra.cli backup
```

Su Windows in PowerShell:

```powershell
$env:ORCHESTRA_HOME="$env:LOCALAPPDATA\orchestra\cliente-a"; python -m orchestra.cli backup
$env:ORCHESTRA_HOME="$env:LOCALAPPDATA\orchestra\cliente-b"; python -m orchestra.cli backup
```

Puoi anche usare **Opzioni → Backup** dall'interfaccia di ciascuna
istanza. `--out percorso.zip` sceglie un altro file; `--senza-chiavi`
esclude il `.env`. Con `ORCHESTRA_HOME` impostata, `backup --elenco` e
`backup --tutte` considerano solo l'istanza corrente; senza
`ORCHESTRA_HOME` si riferiscono alle installazioni normali. Per due
istanze con cartelle dati scelte a mano, fai un backup per ciascuna come
sopra.

Per ripristinare, ferma prima l'istanza (il server tiene aperti i
database), poi esegui `restore` con lo stesso `ORCHESTRA_HOME` e l'archivio
giusto:

```bash
ORCHESTRA_HOME="$HOME/.orchestra/cliente-a" \
  python3 -m orchestra.cli restore "$HOME/.orchestra/cliente-a/backup/orchestra-cliente-a-20260101-120000.zip"
```

Il ripristino salva prima lo stato attuale in `<ORCHESTRA_HOME>/backup` e
poi sovrascrive; riavvia l'istanza dopo. Non ripristinare l'archivio
dell'istanza A dentro l'istanza B: porterebbe le chiavi e i token di A in
B. Nell'interfaccia puoi ripristinare un'altra installazione dell'elenco;
l'istanza in uso no: fermala e usa il terminale.

### 6. Gestore delle istanze (CLI e menu)

Il gestore crea e governa più istanze senza scrivere a mano variabili e
percorsi. Ogni istanza riceve una cartella dati, una cartella progetto,
una porta libera (la prima da 8737) e un token API distinto, salvato nel
suo `.env`. Il registro e le cartelle predefinite stanno in
`~/.orchestra/istanze` (su Windows in `%LOCALAPPDATA%\orchestra\istanze`).

Da terminale:

```bash
python3 -m orchestra.cli istanze crea cliente-a
python3 -m orchestra.cli istanze crea cliente-b
python3 -m orchestra.cli istanze avvia cliente-a
python3 -m orchestra.cli istanze avvia cliente-b
python3 -m orchestra.cli istanze stato
python3 -m orchestra.cli istanze ferma cliente-a
python3 -m orchestra.cli istanze rimuovi cliente-a
```

`crea` accetta anche `--porta N`, `--cartella PATH`, `--progetto PATH` e
`--token VALORE`; senza `--porta` sceglie la prima porta libera, senza
`--cartella` e `--progetto` crea cartelle separate sotto quella del
gestore, senza `--token` ne genera uno nuovo e distinto. Non sovrascrive
una cartella dati non vuota e rifiuta porte o token già usati da un'altra
istanza. `avvia` lancia il server in background, aspetta che la porta
risponda e scrive PID e log (`orchestra.log`, `orchestra.err.log`) nella
cartella dati dell'istanza. `stato` mostra per ogni istanza se è accesa,
PID, porta, indirizzo, cartella dati, cartella progetto e log; `ferma`
chiude solo il processo riconosciuto come quello dell'istanza. `rimuovi`
toglie dal gestore un'istanza ferma e chiede conferma; senza
`--cancella-dati` lascia intatte le cartelle. Con `--cancella-dati`
cancella la sola cartella dati dopo conferma esplicita; la cartella
progetto non viene toccata.

Aggiungi la chiave del provider nel `.env` dell'istanza (per esempio
`<cartella dati>/.env`) e riavviala. Per aprire il menu interattivo con le
voci stato, crea, avvia, ferma, rimuovi ed esci, lancia `python3 -m orchestra.cli
istanze` senza altri argomenti oppure `python3 -m orchestra.cli istanze
menu`. Anche i launcher conoscono il comando: `Orchestra.cmd istanze`
su Windows e `./Orchestra.sh istanze` su Linux aprono lo stesso menu;
gli argomenti dopo `istanze` passano alla CLI. La variabile
`ORCHESTRA_ISTANZE_DIR` sposta registro e cartelle predefinite del
gestore; serve soprattutto per prove isolate.

## Il primo avvio in tre minuti

1. **Una chiave.** Nel pannello **Opzioni → Modello** incolla la chiave di
   un provider (OpenRouter ha un piano gratuito con limiti, ed è il modo
   più rapido per provare). In alternativa usa un motore locale come
   Ollama e non serve nessuna chiave.
2. **Un obiettivo.** Scrivi nel pannello **Obiettivo** qualcosa di
   concreto — «leggi i file in questa cartella e scrivimi un indice» — e
   premi **Avvia**. Lo vedi lavorare in tempo reale, e puoi fermarlo.
3. **Guarda cosa ha fatto.** Il pulsante `Δ` mostra i file che ha
   cambiato in quel turno, `↶` annulla l'ultima modifica.

Da qui in poi è una chat: puoi parlargli, correggerlo mentre lavora
(scrivendo durante un turno) o interromperlo con il pulsante di stop.

## Cosa sa fare

**Chat agentica.** Conversa, usa gli strumenti, ti mostra cosa sta facendo
mentre lo fa. Gli eventi, i tool e i loro argomenti sono visibili, non
nascosti dietro una risposta.

**Desktop.** Può scorrere la rotella, premere scorciatoie da tastiera,
fare click e doppio click, trascinare il mouse, copiare e incollare
tramite clipboard, leggere e scrivere gli appunti direttamente, catturare
una regione o una sola finestra, aspettare una finestra, la sua chiusura o un
cambiamento dello schermo e gestire la finestra attiva: leggerla,
elencare le finestre, attivarla, ridurla, ingrandirla, ripristinarla,
spostarla o ridimensionarla, o chiederne la chiusura. Ogni azione chiede
il permesso, come click e digitazione.

**Obiettivi autonomi.** Un lavoro lungo parte in background, viene salvato
su disco e sopravvive al riavvio del programma. Puoi chiuderlo, riaprirlo e
ritrovarlo dov'era; fermarlo dall'esterno se sta sbagliando strada.

**I limiti veri dei goal.** Un goal non è un processo che continua da solo
per sempre:

- il goal ricorda il progetto e la cartella in cui è nato; un progetto
  sconosciuto o una root che non coincide con il progetto vengono rifiutati;
- dopo un riavvio un goal interrotto torna `pending` e riparte solo se lo
  scheduler è acceso (di default è spento). Il turno che era in corso non
  riprende dal punto esatto: riparte dall'obiettivo;
- lo stop è cooperativo. Il turno si ferma ai punti di controllo
  dell'agente, quindi una chiamata al modello o un tool già partiti possono
  finire prima che il processo si accorga dell'annullamento;
- ogni esecuzione consuma token e ha un tetto di iterazioni. Esaurirlo è un
  fallimento, non un successo, salvo `consenti_parziale`; i tentativi
  automatici sono limitati e hanno un backoff;
- i criteri di accettazione possono controllare output e file, non eseguire
  comandi arbitrari. Il risultato resta da leggere e provare.

**Piani e dipendenze.** Un obiettivo può aspettare che un altro sia finito
prima di partire, e i giri viziosi vengono rifiutati invece di bloccare
tutto. Lo scheduler esegue un goal alla volta: due lavori sullo stesso
registro non si rubano la prenotazione.

**Niente finti successi.** Se un lavoro si interrompe (troppe iterazioni,
errori, tempo scaduto) non viene archiviato come «completato»: diventa un
fallimento con il motivo, oppure viene ritentato. Puoi anche dichiarare
dei criteri — «il file report.md deve esistere e contenere questa riga» —
e il risultato viene verificato davvero.

**Delega.** Per i lavori grandi Orchestra crea sotto-agenti con il minimo
contesto necessario, e può lanciarne più di uno insieme. I risultati
restano separati: unirli è una decisione del padre, non una magia.

**Cartelle di lavoro isolate.** Quando un lavoro tocca un progetto git,
Orchestra scrive in una copia separata (`orchestra/lavoro-<id>`), non nella
cartella che hai aperta: due bot non si pestano i piedi e le tue modifiche
non committate restano intatte. Se il lavoro passa i test, ti propone di
unire — e unire resta una scelta tua.

**Bot.** Identità separate, ognuna con il suo modello, le sue istruzioni, il
suo progetto e la sua conversazione. Bot diversi lavorano insieme, ognuno
nella propria cartella.

**Telegram.** Puoi collegare un bot Telegram e scrivere a Orchestra dal
telefono, con i permessi e gli strumenti di sempre. Più persone possono
scrivere allo stesso bot, e chi comanda lo sa (vedi [sotto](#telegram-dal-telefono)).

**Consiglio (Roast Room).** Una decisione importante può essere messa sul
tavolo: più advisor la guardano da angolazioni diverse, in round, e alla
fine c'è un verdetto con il parere del chair. L'idea e una parte
dell'interfaccia vengono dal progetto open source *Roast Room*: merito agli
autori originali.

**Benchmark onesto.** Misura i modelli per tipo di compito con verifiche
oggettive — niente modello che giudica un altro modello.

**Permessi.** Leggere fuori dalla cartella di lavoro, eseguire comandi o
avviare automazioni richiede una conferma esplicita. Se non c'è un canale
per chiedertela, la risposta predefinita è **no**.

**Diagnostica.** `orchestra doctor`, il pannello Diagnosi e la guida
integrata su `/docs`. Lo storico dei turni resta in `storico.db`: puoi
filtrare per esito, vedere gli errori e gli argomenti dei tool.

## Telegram dal telefono

In **Opzioni → Telegram** scegli il bot, incolla il token di
[@BotFather](https://t.me/BotFather) e fai leggere il QR con il telefono:
la chat resta collegata e da lì puoi lavorare senza il computer davanti.

| Comando | Cosa fa |
|---|---|
| `/aiuto` | la lista dei comandi |
| `/stato` | modello, turno in corso, chat collegate |
| `/modello` | cambiare modello con i pulsanti |
| `/ragionamento` | livello di ragionamento, e se vedere il suo pensiero in chat |
| `/obiettivo <testo>` | avviare un obiettivo (senza testo: elenco degli aperti) |
| `/consiglio <decisione>` | chi mettere al tavolo, e perché |
| `/steer <testo>` | guidare il turno mentre lavora |
| `/stop` | fermare il turno |
| `/nuova` | ricominciare da una conversazione vuota |
| `/aggiorna`, `/riavvia` | aggiornare o riavviare il server dal telefono |
| `/scollega` | staccare questa chat |

Più persone possono scrivere allo stesso bot (fino a cinque): ognuna si
collega con il codice del pannello, riceve le risposte nella propria chat,
e può essere revocata singolarmente dal pannello senza buttare fuori le
altre. La conversazione però è una sola per bot: `/nuova` la azzera per
tutti e `/stop` ferma il turno di chiunque stia lavorando — il bot te lo
dice quando le chat sono più di una.

## Modelli, provider, quanto spende

- **Provider.** Funziona con qualunque servizio compatibile OpenAI:
  OpenRouter, OpenAI, Google, Groq, NVIDIA, Nous e altri. Basta una chiave.
- **In locale.** Con Ollama o un endpoint compatibile non esce niente dalla
  tua macchina e non paghi niente.
- **Ripieghi a mano.** Se un modello cade, puoi dire a Orchestra quali
  altri provare (fino a tre, anche di servizi diversi). Spento, usa solo il
  modello scelto: nessun ripiego a sorpresa, e nel benchmark nessun
  risultato attribuito al modello sbagliato.
- **Livello di ragionamento.** Da `auto` a `max`. Più alto = più pensa e
  più costa.
- **Tetto di risposta.** `ORCHESTRA_MAX_TOKENS` nel `.env` della cartella
  dati dell'istanza, o dal pannello: alzalo se le risposte arrivano
  troncate.

## API esterne (messaggi e budget residuo)

Due rotte per programmi esterni (script, automazioni, altri programmi).

- `POST /api/messaggio` con `{"messaggio": "..."}` manda un messaggio
  all'agente, aspetta la fine del turno e restituisce `{"ok": true,
  "risposta": "...", "modello": "...", "provider": "...",
  "sessione_id": ...}`. Accetta anche `testo` o `text`; `timeout_secondi`
  (predefinito 120, massimo 300) limita l'attesa. Risponde 400 se il
  messaggio è vuoto o il timeout non è un numero positivo, 409 se la
  sessione è occupata, 502 se l'agente non produce testo, 504 se il tempo
  scade (il turno viene annullato).
- `GET /api/budget/residuo` restituisce `giorno` e `mese` con speso, limite,
  residuo, percentuale e `superato`. Un limite 0 vuol dire illimitato e il
  residuo è `null`.
- `POST /api/risposta` con `{"id": "...", "testo": "..."}` risponde a una
  domanda dell'agente (`ask_user`) e restituisce l'esito del turno con la
  stessa forma di `/api/messaggio`.

Se durante il turno l'agente usa `ask_user`, `POST /api/messaggio` non
resta appeso fino al timeout: risponde **202** con
`{"ok": false, "in_attesa": true, "domanda": {"id": "...", "testo": "...",
"opzioni": [...], "tipo": "domanda"}, "sessione_id": ..., "rispondi":
"/api/risposta"}` e il turno resta vivo. Il client mostra la domanda, manda
la risposta a `POST /api/risposta` con lo stesso token e riceve lì la
risposta finale dell'agente (`{"ok": true, "risposta": "..."}`). Se nessuno
risponde, la domanda scade dopo cinque minuti e il modello tira avanti con
un'ipotesi, come prima. Se il client arriva tardi (domanda scaduta, già
risolta o annullata) `/api/risposta` risponde **410** con `motivo`
(`scaduta`, `risposta`, `annullata`) e l'esito del turno in `risposta`:
il lavoro fatto non si perde; **404** resta per un id mai esistito o di
un'altra sessione.

Tutte e due richiedono il token dell'istanza: metti
`ORCHESTRA_API_TOKEN=...` nel `.env` della sua cartella dati e mandalo con
`Authorization: Bearer <token>` oppure `X-API-Key: <token>`. Senza token
configurato rispondono 503; con un token sbagliato 401. Dopo 10 tentativi
falliti in 60 secondi dallo stesso indirizzo, le API rispondono 429 con
`riprova` (secondi di attesa) senza controllare altri token. Se l'accesso
remoto è attivo, da fuori queste due rotte accettano il solo token
dell'istanza; il token remoto resta per l'interfaccia e le altre rotte.
Due istanze con `ORCHESTRA_HOME` diversi hanno token e budget separati.

```bash
curl -s http://127.0.0.1:8737/api/messaggio \
  -H "Authorization: Bearer $ORCHESTRA_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"messaggio": "Riassumi il ticket 123"}'

curl -s http://127.0.0.1:8737/api/budget/residuo \
  -H "X-API-Key: $ORCHESTRA_API_TOKEN"
```

## Dati, privacy, sicurezza

- Il server ascolta **solo su `127.0.0.1`** e l'interfaccia non ha
  autenticazione: è pensata per un computer tuo, a casa. Le API esterne
  chiedono invece il token dell'istanza. Non esporlo su internet senza
  proteggerlo.
- Le chiavi API stanno nel `.env` della cartella dati dell'istanza, sulla
  tua macchina, e non vengono mai mandate da nessuna parte tranne al
  provider che hai scelto.
- La configurazione dell'istanza (`.env` con chiavi, modello, budget e
  token; `budget_global.json` con i contatori di spesa), lo stato del
  remoto (`.remote_state.json` e `.remote.log`) e le skill personali
  (`skills/scaricate`, `skills/generate` e `skills/.cestino`) stanno nella
  cartella dati dell'istanza, non nella cartella del codice:
  `ORCHESTRA_HOME` se impostata, altrimenti `%LOCALAPPDATA%\orchestra\<codice>`
  su Windows o `~/.orchestra/<codice>` altrove. Le skill incluse restano
  nella cartella del codice e si vedono comunque se le cartelle personali
  mancano. Per un secondo cliente imposta un `ORCHESTRA_HOME` diverso:
  chiavi, modello, budget, token, stato e log del remoto, e skill personali
  restano separati. Le copie automatiche dal codice valgono solo per
  l'installazione normale, senza `ORCHESTRA_HOME`: al primo avvio il vecchio
  `orchestra/.env` viene copiato nella cartella dati e le vecchie cartelle
  `skills/scaricate`, `skills/generate` e `skills/.cestino` della cartella
  del codice vengono copiate in `skills/` della cartella dati. Gli
  originali restano dove sono, i file gia' presenti nella destinazione non
  vengono sovrascritti e la copia avviene una volta sola. Con
  `ORCHESTRA_HOME` impostata nessuna delle due copie automatiche parte:
  un'istanza nuova non eredita chiavi, memoria o skill personali condivise
dalla cartella del codice.
- Lo storico dei turni è in `storico.db`, sempre sul tuo disco.
- Quello che esce dal computer è solo ciò che serve al modello per
  rispondere: il testo, i file che legge, gli screenshot del browser.
- La sandbox dei file è una guardia sui percorsi, **non** un container. In
  più c'è una sandbox del sistema operativo **opzionale** per i comandi
  (`ORCHESTRA_SANDBOX=1` nel `.env` dell'istanza o nell'ambiente):
  bubblewrap su Linux, AppContainer su Windows. Spenta di default; se
  accesa e il backend manca, il comando viene rifiutato. Dettagli e limiti
  in `/docs` («La sandbox dei comandi»). Le policy dei bot restringono cosa
  può fare, ma girano nello stesso processo.

## Trasparenza (Reg. UE 2024/1689, AI Act)

**Stai parlando con un'IA.** Le risposte e i file che Orchestra scrive sono
generati da un modello di terzi e possono essere sbagliati, anche quando
sembrano sicuri. L'avviso è nella barra in alto e al primo avvio; le
modifiche di ogni turno si vedono con `Δ` e si annullano con `↶`.

**I contenuti sintetici sono dichiarati.** Le immagini generate portano un
metadato dentro il file e un `<nome>.ai.json` accanto, con generatore,
provider, modello e data.

**A cosa non serve.** Non è uno strumento per decidere sulle persone:
niente selezione del personale, ammissioni, credito, assicurazioni,
diagnosi o giustizia. Non è certificato e non garantisce un risultato: il
codice che produce va letto e provato prima di usarlo davvero.

Il dettaglio — cosa esce dalla macchina, come si annulla, cosa non devi
aspettarti — è in [`AI-ACT.md`](AI-ACT.md).

## Da sorgente (macOS, Linux, o se vuoi smanettare)

Serve Python 3.11 o superiore.

```bash
git clone https://github.com/advers1ty-it/orchestra.git
cd orchestra
```

Per configurare chiavi e modello, copia il modello nel `.env` della cartella
dati dell'istanza:

```bash
ENV_FILE=$(python3 -c "from orchestra.percorsi import percorso_env; print(percorso_env())")
cp orchestra/.env.example "$ENV_FILE"
# modifica $ENV_FILE: OPENROUTER_API_KEY, ORCHESTRA_MODEL, ...
```

In alternativa incolla la chiave da **Opzioni → Servizi**: il pannello scrive
nello stesso file. Poi avvia:

```bash
python3 -m orchestra.cli web           # interfaccia web su 127.0.0.1:8737
```

Dalla riga di comando, senza aprire il browser:

```bash
python3 -m orchestra.cli doctor                 # controlla configurazione e connessione
python3 -m orchestra.cli chat                   # sessione interattiva
python3 -m orchestra.cli run "il tuo compito"    # esegui e esci
python3 -m orchestra.cli goal "obiettivo"        # obiettivo autonomo
python3 -m orchestra.cli goals --pronti          # cosa partirebbe adesso
python3 -m orchestra.cli scheduler --una-volta   # svuota la coda e esci
python3 -m orchestra.cli update --check          # c'è una versione nuova?
```

Le dipendenze facoltative (`ddgs` per la ricerca web, `Pillow` per le
immagini, `pypdf` per i PDF) stanno in `requirements.txt`: senza, Orchestra
funziona lo stesso e ti dice cosa manca quando serve.

Se i motori gratuiti della ricerca web bloccano le richieste, `web_cerca`
può usare un fallback configurato nel `.env` della cartella dati
dell'istanza:
`ORCHESTRA_WEB_FALLBACK=searxng|brave|tavily|serper`,
`ORCHESTRA_WEB_FALLBACK_URL` (per SearXNG o un endpoint alternativo) e
`ORCHESTRA_WEB_FALLBACK_KEY` (per Brave, Tavily e Serper). Senza queste
variabili il fallback resta spento.

Per contribuire o capire com'è fatto: `python tests/run_all.py` esegue la
suite completa. La stessa suite gira su GitHub Actions a ogni push, su
Ubuntu e Windows, senza chiavi vere.

## Licenza

**GNU Affero General Public License v3.0 o successive** (AGPL-3.0-or-later).
Il testo completo è in [`LICENSE`](LICENSE).

In due righe: puoi usarlo, studiarlo, modificarlo e ridistribuirlo
gratis — anche in azienda — a patto che le versioni modificate restino
libere allo stesso modo. Se un giorno qualcuno offre Orchestra modificato
come servizio in rete, deve rendere disponibile il codice sorgente a chi
lo usa. Non ci sono garanzie: è software gratuito, e chi lo usa se ne
prende la responsabilità.

Il nome **Orchestra** e il marchio **advers1ty-it** non sono coperti dalla
licenza: le versioni modificate non possono presentarsi come se fossero
questo progetto.

## Crediti e segnalazioni

- Ideato e mantenuto da **advers1ty-it**, con l'aiuto di codice generato da
  modelli di IA e rivisto prima di ogni rilascio.
- L'idea del *Consiglio* e una parte della sua interfaccia vengono dal
  progetto open source **Roast Room**.
- Un ringraziamento a chi tiene in piedi Python, SQLite e le librerie
  facoltative che Orchestra usa.

Problemi, idee, richieste: apri una
[issue](https://github.com/advers1ty-it/orchestra/issues). Se riguarda la
sicurezza o un dato che non doveva uscire, scrivilo nel titolo: è la prima
cosa che verrà letta. Non c'è un supporto garantito — questo è un progetto
gratuito portato avanti nel tempo libero.
