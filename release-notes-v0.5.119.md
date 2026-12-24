# v0.5.119 — Le proposte si accettano dalla sidebar, le skill personali tornano

## Cosa cambia per chi usa Orchestra

**Le proposte ora si vedono e si decidono dalla sidebar.** Nella vista
Capacità della sidebar c'è il blocco «Da accettare»: le procedure che
Orchestra ha imparato dal lavoro e che aspettano un sì. Ogni proposta ha
tre pulsanti: **Apri** (legge la procedura e le prove), **Tieni** (la
accetta: entra nel prompt quando il compito le somiglia), **Scarta** (va
nel cestino e non viene riproposta). Sotto c'è il conteggio delle skill
attive: base, scaricate, generate. Il catalogo completo resta nel modale
«Apri tutte le capacità».

**Le skill personali tornano visibili dopo l'aggiornamento.** Dal 16
dicembre le skill personali (scaricate, generate, cestino) vivono nella
cartella dati dell'istanza, non più in quella del codice. La copia
automatica prevista non partiva — la funzione c'era, ma nessuno la
chiamava — e chi aveva skill installate le vedeva sparite pur essendo
ancora sul disco. Ora la copia parte da sola all'avvio: una volta sola,
senza cancellare gli originali e mai quando `ORCHESTRA_HOME` è impostata
(quella cartella appartiene a un'altra istanza).

## Dettagli tecnici

- `orchestra/__init__.py`: all'avvio chiama `migra_skill_da_vecchio()`,
  accanto a `migra_da_vecchio()`.
- `orchestra/web/panels-skill.js`: nuova `disegnaSideSkill()`, chiamata da
  `caricaSkill()` e da `aggiornaDa()` (così la sidebar si aggiorna anche
  dopo Tieni/Scarta).
- `orchestra/web/index.html` e `app.css`: il blocco nella sezione Capacità
  e i suoi stili.
- `orchestra/web/sw.js`: alzata la cache degli asset statici.
- Test: `tests/test_ui.py` (+4 controlli sulla sidebar), 
  `tests/test_skill_istanza.py` (+3 controlli sull'avvio che copia).

## Verifiche

- `python tests/test_ui.py` — 93 PASS, 0 FAIL
- `python tests/test_frontend_split.py` — 47 PASS, 0 FAIL
- `python tests/test_skill_istanza.py` — 46 PASS, 0 FAIL
- `python tests/test_skills.py` — 83 PASS, 0 FAIL
- `python tests/test_lint.py` — 5 PASS, 0 FAIL
