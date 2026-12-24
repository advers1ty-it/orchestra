# v0.5.119 — Proposte in sidebar, skill che tornano, Consiglio e MCP più solidi

## Cosa cambia per chi usa Orchestra

### Le proposte si accettano dalla sidebar

Nella vista Capacità della sidebar c'è il blocco «Da accettare»: le
procedure che Orchestra ha imparato dal lavoro e che aspettano un sì.
Ogni proposta ha tre pulsanti: **Apri** (legge la procedura e le prove),
**Tieni** (la accetta: entra nel prompt quando il compito le somiglia),
**Scarta** (va nel cestino e non viene riproposta). Sotto c'è il conteggio
delle skill attive: base, scaricate, generate. Il catalogo completo resta
nel modale «Apri tutte le capacità».

### Le skill personali tornano visibili

Dal 16 dicembre le skill personali (scaricate, generate, cestino) vivono
nella cartella dati dell'istanza, non più in quella del codice. La copia
automatica prevista non partiva — la funzione c'era, ma nessuno la
chiamava — e chi aveva skill installate le vedeva sparite pur essendo
ancora sul disco. Ora la copia parte da sola all'avvio: una volta sola,
senza cancellare gli originali e mai quando `ORCHESTRA_HOME` è impostata
(quella cartella appartiene a un'altra istanza).

### Avviso in chat quando c'è una proposta

Quando Orchestra ha una proposta da farti vedere — un AGENTS.md da
salvare o una procedura nuova — in chat compare un avviso con il suo
pulsante («Vedi proposta» / «Vedi proposte»). Lo stesso avviso non si
ripete a ogni giro e torna dopo una ricarica della pagina, finché la
proposta resta in attesa.

### La bozza di AGENTS.md è più corta e più utile

- Tetto a 6000 caratteri: oltre, la bozza si ferma e dice quanti fatti
  restano fuori, invece di diventare un muro di testo.
- Filtro della cronaca: dai fatti della memoria non finiscono in AGENTS.md
  le righe che raccontano la conversazione («da fare», «test verdi»,
  «rilasciata la versione…», «l'utente ha chiesto…»), né i doppioni dello
  stesso fatto scritto in due modi.
- Quello che resta è conoscenza stabile del progetto: comandi, regole,
  vincoli.

### Consiglio: margine di banda e uso nel verdetto

- Il verdetto dice se il punteggio è vicino a una soglia di fascia:
  «Vicino a 6.0: margine 0.25 — un seat che si sposta di un punto può
  cambiare fascia (close)». Un verdetto a un soffio dalla soglia non è un
  verdetto fermo, e ora lo dice.
- In coda al verdetto c'è la sezione «Uso»: quante chiamate al modello e
  quanti token è costato il consiglio.
- Tetti di risposta alzati (seat 400 → 800, chair 1200 → 2000, verdetto
  3000 → 5000) per ridurre i troncamenti.

### MCP: nove preset in più e segreti mascherati

- Nuovi preset pronti: Google Gmail, Google Calendar, HubSpot, Shopify,
  Vercel, Tavily, Brave Search, Canva, WordPress (anche self-hosted).
- Quando aggiungi un server con credenziali, l'anteprima mostra header e
  variabili con i segreti mascherati (`***`): si vede che ci sono, non
  cosa c'è. La configurazione salvata resta quella vera.

## Manutenzione

- Lo script di rilascio tiene nel repository solo la nota della versione
  che sta pubblicando e rimuove le note vecchie (ormai vivono su GitHub).
- AGENTS.md e le note di release già pubblicate sono stati tolti dal
  repository: AGENTS.md resta solo in locale, coperto da `.gitignore`.

## Dettagli tecnici

- `orchestra/__init__.py`: all'avvio chiama `migra_skill_da_vecchio()`,
  accanto a `migra_da_vecchio()`.
- `orchestra/web/panels-skill.js`: nuova `disegnaSideSkill()`, chiamata da
  `caricaSkill()` e da `aggiornaDa()`.
- `orchestra/web/index.html`, `app.css`, `sw.js`: blocco, stili e cache
  degli asset alzata.
- `orchestra/proposta_istruzioni.py`: `TETTO_CARATTERI = 6000`,
  `_fatti_utili()` (filtro cronaca + doppioni).
- `orchestra/council.py`: `band_margin` e `uso` in `verdict.json` e nel
  verdetto.
- `orchestra/mcp_preset.py`: i nove preset nuovi e `anteprima()`.

## Verifiche

- `python tests/test_ui.py` — 93 PASS, 0 FAIL
- `python tests/test_frontend_split.py` — 47 PASS, 0 FAIL
- `python tests/test_skill_istanza.py` — 46 PASS, 0 FAIL
- `python tests/test_skills.py` — 83 PASS, 0 FAIL
- `python tests/test_lint.py` — 5 PASS, 0 FAIL
