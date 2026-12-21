# v0.5.115 — Sandbox, backup dal browser, pulizia file e bot più semplici

Questa release raccoglie tutto quello che è cambiato dopo la 0.5.114.

## Sandbox dei comandi (opt-in)

- Con `ORCHESTRA_SANDBOX=1` nel `.env` (o nell'ambiente) i comandi di `run_shell`, `processo` e dei job cron di tipo shell girano dentro un confine imposto dal sistema operativo: **bubblewrap** (`bwrap`) su Linux, **AppContainer** su Windows.
- La sandbox è **spenta di default**: senza `ORCHESTRA_SANDBOX=1` tutto funziona come prima. Se è accesa e manca il backend, il comando viene rifiutato con un messaggio che spiega come installarlo: non parte mai senza protezione.
- `ORCHESTRA_SANDBOX_RETE=0` toglie la rete ai comandi (accesa di default, serve a npm, pip, curl).
- `ORCHESTRA_SANDBOX_EXTRA` aggiunge cartelle visibili in sola lettura, separate da `;` su Windows e da `:` su Linux (per esempio Node o un virtualenv).
- Su Linux `bwrap` si installa da **Opzioni → Dipendenze** (voce **bwrap**) oppure dall'installer Linux, che mostra il comando e chiede conferma prima di installarlo.
- Limiti documentati nella guida: su Windows dentro la sandbox la shell è `cmd.exe` (non Git Bash) e il loopback non è raggiungibile; gli strumenti desktop e browser restano fuori dalla sandbox. Su Linux i programmi installati nella home si vedono solo con `ORCHESTRA_SANDBOX_EXTRA`.

## Backup e ripristino dal pannello

- **Download immediato**: dopo «Salva questa» o «Salva tutti» compare subito il pulsante «Scarica …» per lo zip appena creato; ogni archivio dell'elenco ha il pulsante «Scarica». Il server serve solo archivi presenti nell'elenco.
- **Caricamento zip**: nuova sezione «Carica un archivio» in **Opzioni → Backup**. Si sceglie l'installazione di destinazione e uno zip dal computer: serve per ripristinare su un server (per esempio una VPS) senza copiare file a mano. Il limite è 512 MB e lo zip viene validato (manifesto, formato, percorsi interni, integrità) prima di entrare nella cartella `backup`.
- **Ripristino dell'istanza in uso**: non viene più rifiutato. Il pannello segna il ripristino, Orchestra si riavvia da sola e lo applica all'avvio, prima di aprire i database. Il backup di sicurezza dello stato attuale viene creato prima di sovrascrivere. Le altre installazioni si ripristinano subito, come prima.
- Un secondo clic ravvicinato su «Ripristina» riceve 409 e non cancella il ripristino già programmato.
- Dopo il riavvio il pannello mostra l'esito dell'ultimo ripristino.

## Pulizia dei file temporanei

- Senza un progetto attivo la cartella di lavoro dell'agente è `<cartella dati>/lavoro`, non più la cartella di installazione: i file non si mescolano tra istanze e il codice resta pulito.
- Screenshot e catture dell'agente (schermo, finestre, regioni, pagine web) vanno in `<cartella dati>/tmp/agente`. All'avvio del server quelli più vecchi di 7 giorni vengono rimossi da soli; `ORCHESTRA_PULIZIA_GIORNI` cambia i giorni e `0` spegne la pulizia automatica.
- I file creati o scaricati dall'agente nella cartella di lavoro sono registrati in `<cartella dati>/file_agente.json` e non si cancellano da soli.
- Per vederli e rimuoverli ci sono il tool `pulizia` (prima `azione="elenca"`, poi `azione="pulisci"` con `conferma=true`) e il comando:

```bash
python3 -m orchestra.cli pulizia                    # anteprima, non cancella
python3 -m orchestra.cli pulizia --giorni 14
python3 -m orchestra.cli pulizia --estensioni png,jpg,pdf --cartella output --ricorsivo
python3 -m orchestra.cli pulizia --file vecchio.txt --applica
```

- Senza `--applica` il comando mostra solo l'anteprima. La pulizia non tocca `.env`, chiavi, file dell'applicazione e collegamenti simbolici.

## Bot e launcher

- In **Opzioni → Bot** il campo «Parla con» non è più testo libero: c'è una casella per ogni bot esistente (escluso se stesso) e i nomi non più validi vengono scartati al salvataggio.
- `Orchestra.cmd istanze` su Windows e `./Orchestra.sh istanze` su Linux passano il comando `istanze` alla CLI: senza altri argomenti apre il menu del gestore, con gli argomenti esegue il comando.
- Il messaggio di riavvio è più breve: «Riavvio in corso...».

## Correzioni e test

- La guardia della cartella dati non valuta più `_root()` durante l'import: con `ORCHESTRA_HOME` sulla radice del repository l'errore arriva al primo uso e non fa fallire `import orchestra`.
- Corretti due test che fallivano solo su Linux: il motivo di rifiuto della sandbox quando `ORCHESTRA_BWRAP` indica un file inesistente e il token di `istanze-gestore` che può iniziare con `-`.
- Aggiunto il test end-to-end del backup con server vero: creazione, download, caricamento, ripristino dell'istanza in uso con riavvio e controllo del doppio clic, usando solo dati temporanei.
