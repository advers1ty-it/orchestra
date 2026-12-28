# v0.5.121 — Colibri fra i motori locali, domande e risposte nell'API esterna, token generato da Opzioni

## Cosa cambia per chi usa Orchestra

### L'API esterna sa fare una domanda e ricevere la risposta

Quando l'agente usa `ask_user` in un turno avviato da fuori, `POST /api/messaggio`
non resta appeso fino al timeout: risponde **202** con
`domanda: {id, testo, opzioni}` e il turno resta vivo. Il programma chiamante
risponde con `POST /api/risposta` (stesso Bearer token) e riceve l'esito del
turno; se l'agente fa un'altra domanda, arriva un altro 202. Se la risposta
arriva dopo la scadenza dei cinque minuti, la rotta risponde **410** con il
motivo (`scaduta`, `risposta`, `annullata`) e la risposta che l'agente ha
prodotto nel frattempo, invece di un 404 che farebbe perdere il lavoro.
404 resta solo per un id sconosciuto o di un'altra sessione.

### Il token dell'API esterna si genera dall'interfaccia

Opzioni → **API**: un pulsante genera il token (`secrets.token_urlsafe(32)`),
lo scrive nel `.env` dell'istanza e lo applica subito, senza riavvio. Il valore
compare **una sola volta**, con il pulsante Copia; riaprendo la sezione resta
solo l'indizio `…abcd`. Rigenerare invalida il precedente, Elimina riporta le
API al 503. La chiave non compare più fra i campi di testo di Opzioni → Modello,
e il messaggio del 503 dice dove generarla.

### Colibri fra i motori locali

`colibri` è un provider locale senza chiave come Ollama e LM Studio:
`http://127.0.0.1:8000/v1`, model-id di default `qwen3.6`, indirizzo
sovrascrivibile con `ORCHESTRA_COLIBRI_URL`, etichetta «Colibri (locale)» in
Opzioni → Modello. Se un modello non regge i tool (colibri risponde 400 per
OLMoE e Inkling), il 400 viene riconosciuto anche senza la frase «tool
calling», il modello resta segnato nel catalogo e il menu lo mostra con
`[niente tool]`. Se invece il modello scrive la chiamata come testo
(`<tool_call>…<function=…>`) senza emettere `tool_calls`, il turno chiude con
`stopped_because = "tool_call_testo"` e un evento visibile, invece di far
passare quel blocco per una risposta finale.

### La versione nell'header resta visibile

Una regola CSS nascondeva la versione accanto al logo fra 641 e 1599 pixel di
viewport: con la finestra non massimizzata o la scala di Windows al 125% si
vedeva solo riducendo lo zoom. Ora resta nascosta solo sotto i 640px, dove
l'header diventa il menu mobile compatto.

### I permessi: percorsi veri, e un modale che si capisce

L'estrattore dei percorsi non legge più quelli dentro un heredoc (è testo, non
shell) e non prende `</tag>` per un percorso: la riga gialla non mostra più
«/iframe». Il modale dice «percorso segnalato nel comando», avvisa quando il
file non esiste («forse è solo testo dentro il comando»), e mostra il comando
su più righe invece di una riga troncata a 200 caratteri.
