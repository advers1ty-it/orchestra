"""Runner della suite. `python3 tests/run_all.py`

Ordine: offline -> resilienza -> shell -> e2e. I primi tre non chiamano
l'API e devono passare sempre; l'e2e salta da solo se manca la chiave.
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from _esito import (  # noqa: E402
    OK, FALLITO, NON_PARTITO, CRASH, NON_AVVENUTO, SCADUTO, esegui,
)
from _sanita import controlla as controlla_import  # noqa: E402
from _server import avvia as avvia_server  # noqa: E402

# I test NON devono toccare la cronologia dell'utente. Ogni test che
# chiama `Session.send()` fa girare il worker, che salva il turno nello
# storico — e lo storico vero è quello dell'app. Risultato: la cronologia
# dell'utente si riempie di conversazioni di test ("lungo", "a", "lento",
# "primo", "booma"...) da cancellare a mano.
#
# Puntiamo ORCHESTRA_HOME su una cartella di test: `storico()` la legge
# come base del DB, così ogni subprocess qui sotto eredita un DB separato.
# Deve stare nell'ambiente PRIMA di lanciare i test — cambiarlo dopo non
# sposta il singleton già creato.
os.environ.setdefault("ORCHESTRA_HOME", os.path.join(HERE, "_dati_test"))
os.makedirs(os.environ["ORCHESTRA_HOME"], exist_ok=True)

# Tempo massimo per UNA suite. Senza, una suite che aspetta un evento che
# non arriva (i server MCP e il canale dei permessi) tiene appesa la corsa
# intera, e il giro completo non e' mai stato verificato: si fermava a
# meta' e non diceva nemmeno quale suite lo stava bloccando.
#
# Si alza con ORCHESTRA_SUITE_TIMEOUT per una macchina lenta. Non e' un
# interruttore per far passare una suite bloccata: una suite scaduta resta
# un fallimento, e il riepilogo la nomina.
SCADENZA_SUITE = int(os.environ.get("ORCHESTRA_SUITE_TIMEOUT", "300"))

# Il runner riporta l'output delle suite: un carattere che la console non sa
# rappresentare non deve ucciderlo a meta' corsa. Il `backslashreplace` sta
# sul flusso di uscita, non sulla decodifica, cosi' il testo leggibile resta
# leggibile e solo il byte storto diventa una sequenza.
for _flusso in (sys.stdout, sys.stderr):
    try:
        _flusso.reconfigure(errors="backslashreplace")
    except Exception:  # noqa: BLE001 - un flusso non riconfigurabile va bene
        pass
SUITES = [
    ("offline", "test_offline.py", True),
    # I due tool che leggono la struttura e girano i test: analisi_python
    # e run_tests. Il secondo esegue un processo vero, quindi passa dalle
    # guardie di run_shell (root, policy, gate).
    ("strumenti-codice", "test_strumenti_codice.py", True),
    ("resilienza", "test_resilience.py", True),
    ("orchestrazione", "test_orchestrazione.py", True),
    # I goal controllabili: progetto/root espliciti, stop cooperativo,
    # cancellazione dei pending e riconciliazione dei running al riavvio.
    ("goal-controllo", "test_goal_controllo.py", True),
    # Lease dei goal: scadenza, protezione e riconciliazione.
    ("goal-lease", "test_goal_lease.py", True),
    # Lo storico append-only: gli id non cambiano, una transazione non
    # lascia turni a meta', e la compaction non cancella i messaggi grezzi.
    ("storico-append-only", "test_storico_append_only.py", True),
    # remote_stop non deve uccidere un PID solo perche' compare in un file
    # di stato: prima verifica che sia davvero il server Orchestra.
    ("remote-stop", "test_remote_stop.py", True),
    # Il remoto diretto non deve piu' partire in HTTP chiaro: o TLS,
    # o tunnel, o reverse proxy dichiarato. Qui si prova il confine.
    ("remote-tls", "test_remoto_tls.py", True),
    ("update", "test_update.py", True),
    # Aggiornamenti dal web: note della release GitHub come changelog,
    # cache del controllo, installa con riavvio e notifica nell'interfaccia.
    ("aggiornamento-web", "test_aggiornamento_web.py", True),
    # Aggiornamento dal web end-to-end: copia temporanea dell'installazione,
    # zip scaricato da un server locale finto, applicazione, riavvio vero e
    # ricarica della pagina nel bundle della UI.
    ("aggiornamento-web-e2e", "test_aggiornamento_web_e2e.py", True),
    # L'installer Linux e' uno script autonomo: un CRLF o una parentesi
    # sbagliata si vedono solo su Linux, e solo quando l'utente prova a
    # installare. Meglio qui.
    ("installer-linux", "test_installer_linux.py", True),
    # Il backup non e' "lo zip esiste": e' che il database dentro sia
    # consistente anche con il WAL, e che il ripristino rimetta i file
    # senza uscire dalla cartella dati.
    ("backup", "test_backup.py", True),
    # Backup dal pannello con server vero: caricare uno zip, scaricarlo e
    # ripristinare l'istanza in uso con riavvio automatico.
    ("backup-web", "test_backup_web.py", True),
    # Pulizia dei file temporanei dell'agente: screenshot in una cartella
    # dell'istanza, pulizia automatica all'avvio, tool e registro.
    ("pulizia", "test_pulizia.py", True),
    # Posta con server finti: preset, filtri IMAP e busta SMTP. Nessuna
    # rete, nessuna password vera.
    ("mail", "test_mail.py", True),
    ("shell", "test_shell.py", True),
    # La sandbox dei comandi: spenta di default, fail-closed se accesa
    # senza backend, e prova reale con AppContainer su Windows o bwrap su
    # Linux.
    ("sandbox", "test_sandbox.py", True),
    # I processi che restano vivi: avvio, lettura, stop, e i permessi che
    # non si aggirano passando dal background. La prova vera avvia un
    # http.server e ci parla.
    ("processo", "test_processo.py", True),
    ("sicurezza", "test_security.py", True),
    ("segreti", "test_segreti.py", True),
    ("sessione", "test_session.py", True),
    # Dopo lo stop, l'agente deve poter tornare a lavorare. Il flag di
    # cancel restava acceso e ogni tool veniva annullato prima di partire.
    ("cancel-recupero", "test_cancel_recupero.py", True),
    # Annullare deve uccidere il comando, non solo fermare il turno: qui
    # si avvia un processo lento, si annulla, e si verifica che non arrivi
    # in fondo.
    ("cancel-processi", "test_cancel_processi.py", True),
    # Un messaggio role="tool" rompe il Nous (e altri proxy) in due modi:
    # 400 "Missing required parameter: 'tool_call_id'" se non ha un id, e
    # 400 "is a tool result, but it does not follow an assistant message
    # with 'tool_calls'" se l'id non corrisponde a una chiamata del
    # modello. L'agente costruisce messaggi di sistema (gira_a_vuoto,
    # nudge, steer, verifica) con un id inventato: serve il PAIRING, non
    # solo l'id. Beam 1.0 e altri gateway stretti rifiutano tutta la
    # richiesta e il turno si interrompe senza riprendersi.
    ("nous-tool-call-id", "test_nous_tool_call_id.py", True),
    # Il nudge anti-bocca-vuota: il modello che annuncia il lavoro e chiude
    # senza farlo. Il vocabolario non riconosceva "Faccio le modifiche vere
    # ora" ne' "Prima indago": sette turni di fila a una iterazione, zero
    # tool, esito "risposta_finale". Per l'utente era "risponde a caso".
    ("annuncio-bocca-vuota", "test_annuncio_bocca_vuota.py", True),
    # La memoria che impara da sola. Era il pezzo mancante: l'estrazione
    # dei fatti esisteva ma nessuno la chiamava, e senza un test che
    # copre il "chiama il provider e mette in memoria" il difetto
    # torna silenzioso — come e' tornato una volta.
    # Il fallback manuale: la catena e' primario + i ripieghi scelti, e
    # spenta e' il solo primario. La tabella automatica mandava i turni
    # su servizi senza chiave e finiva in "Nessun provider disponibile"
    # al posto dell'errore vero.
    ("fallback-manuale", "test_fallback_manuale.py", True),
    ("memoria", "test_memoria.py", True),
    # I progetti: la cartella in cui si scrive, e il riconoscimento
    # dell'intento. Il test copre anche che il tool scriva DENTRO il
    # progetto e non nella cartella di installazione: e' il difetto
    # che un test solo sulla memoria non vedrebbe.
    ("progetti", "test_progetti.py", True),
    # Modificare ed eliminare un progetto: i campi si cambiano uno alla
    # volta (un campo assente non si tocca), e senza percorso la cartella
    # nasce da sola in Documenti/Orchestra/<slug>.
    ("progetti-modifica", "test_progetti_modifica.py", True),
    # La proposta di AGENTS.md: le cose imparate sul progetto diventano
    # una bozza meccanica (nessun modello, nessun token). Non scrive
    # niente da sola, non insiste dopo uno scarto, non ripropone gli
    # stessi fatti dopo un'accettazione.
    ("proposta-istruzioni", "test_proposta_istruzioni.py", True),
    # I bot: identita' persistenti, sessioni separate e `bot_chiedi` con
    # profondita' 1. Non toccano la rete: il provider e' finto.
    ("bots", "test_bots.py", True),
    # La policy dei bot: allowlist di tool e di shell, applicata dopo il
    # profilo. Nessun comando eseguito: si verifica il confine, non il
    # contenuto. Copre anche il figlio della delega, che nasce con tutti
    # i tool e senza questa riga sarebbe la via per aggirare la policy.
    ("policy", "test_policy.py", True),
    # La coda durevole: claim atomico, ripresa dopo il riavvio, retry
    # esplicito e annullamento. Sono le proprieta' che una coda in RAM
    # non puo' dare.
    ("lavori", "test_lavori.py", True),
    # I checkout isolati: un lavoro su un progetto git scrive in un
    # worktree, non nella cartella che l'utente ha aperta. Git vero,
    # perche' il confine da verificare e' dove finiscono i file.
    ("worktree", "test_worktree.py", True),
    # L'identita' dell'agente principale: nome e persona, senza dover
    # creare un bot. Il test copre anche il caso che il prompt non venga
    # duplicato a ogni salvataggio.
    ("identita", "test_identita.py", True),
    # La tabella delle rotte e il suo inventario: una rotta persa non si
    # vede finche' un pulsante non smette di funzionare.
    ("rotte", "test_rotte.py", True),
    # La porta del server di test non ha un valore predefinito: senza
    # ORCHESTRA_TEST_PORT una suite esce dicendo cosa manca, invece di
    # parlare con la 8737 — che in locale e' l'istanza dell'utente.
    ("porta-test", "test_porta_test.py", True),
    ("webapp", "test_webapp.py", True),
    # CSRF e forza bruta: una pagina di un altro sito non deve comandare
    # l'agente via 127.0.0.1, e il token remoto non si prova a indovinare.
    ("webapp-csrf", "test_webapp_csrf.py", True),
    ("webapp-remoto", "test_webapp_remoto.py", True),
    ("webapp-modelli", "test_webapp_models.py", True),
    # Il modello dei figli della delega: vuoto = quello del padre, e un
    # menu in Opzioni per sceglierne uno diverso (servibile dal catalogo).
    ("modello-figlio", "test_modello_figlio.py", True),
    # Il contratto dei tool: schema, firma, profili e liste. La sonda
    # dell'audit ha trovato in pochi secondi due scostamenti che
    # nessun test confrontava: un tool nuovo non deve divergere in
    # silenzio, e un ERRORE come testo non e' un successo.
    ("tool-contratto", "test_tool_contratto.py", True),
    # Ogni import deve risolvere su un file tracciato: _guard.py ha
    # dimostrato che un file ignorato rompe solo le installazioni.
    ("file-tracciati", "test_file_tracciati.py", True),
    ("frontend", "test_frontend_split.py", True),
    # Il markdown dei messaggi: le tabelle devono diventare una tabella vera,
    # non righe di pipe crude. Il CSS c'era, mancava chi costruiva l'HTML.
    ("markdown", "test_markdown_tabelle.py", True),
    ("ui", "test_ui.py", True),
    # Il pannello Servizi e quello Gratis erano due sezioni per la
    # stessa cosa: qui si controlla che il DOM ne disegni una sola, con
    # la descrizione e il campo della chiave nella stessa scheda.
    ("servizi-ui", "test_servizi_ui.py", True),
    ("traccia-modale", "test_traccia_modale.py", True),
    # Il focus non deve uscire dal modale ne' tornare al controllo
    # sbagliato quando il browser non ha focalizzato il pulsante al click.
    ("focus-modale", "test_focus_modale.py", True),
    # I pannelli veri devono passare il proprio pulsante al gestore del
    # focus: senza, la chiusura torna al controllo sbagliato.
    ("focus-pannelli", "test_focus_pannelli.py", True),
    # I filtri della traccia stanno nella query SQL: la lista e' gia'
    # tagliata, e filtrare nel client nasconderebbe il turno fallito di
    # ieri dietro cinquanta turni riusciti di oggi.
    ("traccia-filtri", "test_traccia_filtri.py", True),
    ("istruzioni", "test_istruzioni.py", True),
    # Le istruzioni del repository (AGENTS.md, CLAUDE.md): senza, l'agente
    # usa i comandi che conosce invece di quelli del progetto.
    ("progetto", "test_istruzioni_progetto.py", True),
    # La scheda del progetto nel prompt: percorso, nota, alias, data e
    # ora, ramo git con le modifiche, piani gia' scritti. Senza, un
    # progetto riaperto riparte dalla scoperta.
    ("progetto-prompt", "test_progetto_prompt.py", True),
    # Il tool progetti: elenco, scheda dell'attivo, nota. Non cambia il
    # progetto attivo, perche' quello sposta la cartella in cui si
    # scrive: il confine resta alla UI e al riconoscimento.
    ("tool-progetti", "test_tool_progetti.py", True),
    # Le conversazioni legate al progetto: colonna con migrazione,
    # creazione, cambio progetto, riapertura e filtro di elenco/ricerca.
    ("storico-progetto", "test_storico_progetto.py", True),
    # Il progetto attivo nella CLI: senza nome nel thread, `progetti`
    # rispondeva "nessun progetto" mentre si scriveva in un progetto.
    ("progetti-cli", "test_progetti_cli.py", True),
    # L'undo delle scritture: senza, un file sovrascritto per errore e'
    # perso per chi non usa git.
    ("annulla", "test_annulla.py", True),
    # Le domande libere dell'agente: senza canale il tool deve dirlo,
    # non aspettare un utente che non c'e'.
    ("domande", "test_domande.py", True),
    # Modalita' piano: un turno intero in cui il modello prova a scrivere
    # prima del piano, viene fermato, propone, e scrive solo dopo l'ok.
    ("piano", "test_piano.py", True),
    # I tool di sola lettura di un giro partono insieme; una scrittura
    # rimette tutto in fila, e l'ordine dei risultati resta quello.
    ("parallelo", "test_parallelo.py", True),
    # Il diff delle modifiche del turno: il confine e' il turno, e il
    # diff mostra le righe vere.
    ("diff", "test_diff.py", True),
    # .docx/.xlsx/.pptx come testo, senza dipendenze e senza fidarsi
    # dell'estensione.
    ("office", "test_office.py", True),
    # Client MCP: stdio, HTTP streamable, SSE, risorse, prompt e
    # riconnessione quando il server muore (server finti in-process).
    ("mcp", "test_mcp.py", True),
    # Canale CDP: WebSocket provato sempre con un server d'eco locale;
    # click/digitazione/console/rete con un browser vero quando c'e'.
    ("cdp", "test_cdp.py", True),
    # Il riepilogo di fine turno: esito leggibile, file accorpati, costo.
    ("riepilogo", "test_riepilogo.py", True),
    # I pulsanti di fine turno: prompt gia' scritti con i file veri e i
    # test che li coprono, mai un prompt generico.
    ("suggerimenti", "test_suggerimenti.py", True),
    # Marcatura dei contenuti sintetici (AI Act, art. 50): il PNG porta
    # il chunk, ogni formato porta il sidecar, e il file non si rompe.
    ("marcatura", "test_marcatura.py", True),
    # Scritture atomiche (niente file a meta' se il processo muore) e
    # conferma per i comandi che cancellano dentro la root.
    ("scrittura-sicura", "test_scrittura_sicura.py", True),
    # Tetto di orologio al turno e budget controllato PRIMA di spendere.
    ("limiti-turno", "test_limiti_turno.py", True),
    # Segreti che non devono finire nello storico, nella traccia o nella UI.
    ("redazione", "test_redazione.py", True),
    # Il bordo HTTP: Origin, path traversal, rate limit, input storto.
    ("rotte-sicurezza", "test_rotte_sicurezza.py", True),
    ("cron-sicurezza", "test_cron_sicurezza.py", True),
    # Prompt caching: i marcatori Anthropic e nessun campo estraneo
    # nell'adapter OpenAI-compatibile.
    ("cache-prompt", "test_prompt_cache.py", True),
    # Il prefisso non deve cambiare fra un turno e l'altro, o la cache
    # non colpisce mai.
    ("prefisso", "test_prefisso_stabile.py", True),
    # Il testo che arriva dal web e' dato, non istruzioni.
    ("non-fidato", "test_non_fidato.py", True),
    # La ricerca web chiedeva tutti i motori insieme (backend="auto") e
    # si faceva bloccare da ognuno: «Nessun risultato» quasi sempre. Ora
    # un motore alla volta, con ripiego. Motori finti, nessuna rete.
    ("web-motori", "test_web_motori.py", True),
    # Il blocco ragionamento non deve arrivare vuoto (i pezzi di soli a
    # capo lo aprivano e restava una riga bianca) e non deve sparire
    # quando il log viene ricostruito. Eventi veri sul bundle, in Node.
    ("ragionamento-visibile", "test_ragionamento_visibile.py", True),
    # La compattazione deve AVVENIRE in una sessione vera. Con il limite
    # al 75% della finestra (786k su un modello da 1M) non scattava mai:
    # 317 messaggi e 145k token con `compactions: 0`, e il modello
    # rispondeva fuori bersaglio o chiudeva senza tool. Qui si prova la
    # soglia, il comportamento, e che i riepiloghi non si accumulino.
    ("finestra-pratica", "test_finestra_pratica.py", True),
    # Un limite di spesa a 0 vuol dire "illimitato": e' un valore
    # salvato, ma il pannello lo mostrava come campo vuoto (`0 || ""`),
    # indistinguibile da "non configurato". Qui si guida il bundle vero
    # e si leggono i campi dopo il popolamento dal server.
    ("budget-pannello", "test_budget_pannello.py", True),
    ("servizio", "test_servizio_ui.py", True),
    ("servizio-sync", "test_servizio_sync.py", True),
    ("permessi", "test_permessi.py", True),
    # Un consenso di lettura non deve autorizzare scrittura o esecuzione,
    # e il gate non deve saltare i controlli su .env e sugli altri
    # percorsi protetti. I comandi con piu' percorsi chiedono per tutti.
    ("permessi-azione", "test_permessi_azione.py", True),
    ("permessi-persistenza", "test_permessi_persistenza.py", True),
    # La cartella dati non deve poter finire in un repository: se
    # ORCHESTRA_HOME punta dentro un progetto, si ignora da sola; sulla
    # radice del repo Orchestra si ferma invece di ignorare il progetto.
    ("cartella-dati", "test_cartella_dati.py", True),
    ("permesso-shell", "test_permesso_shell.py", True),
    # Il gate provato da solo non basta: qui si prova il percorso intero
    # (tool che chiede, evento che parte, risposta che torna). Era scritto
    # dal 0.5.x ma non era nel runner, quindi non girava — e intanto era
    # morto su un'import vecchio (`tools._safe_path`), senza che nessuno
    # lo dicesse. Un test fuori dal runner non è un test.
    ("permessi-integrazione", "test_permessi_integrazione.py", True),
    # La delega, nelle due forme. `test_delega.py` c'era ma non era nel
    # runner; il secondo e' nuovo e copre le tre cose che il figlio
    # sincrono non aveva: il tetto sotto lock, la scadenza, e l'ordine
    # dei risultati uguale a quello degli obiettivi.
    ("delega", "test_delega.py", True),
    ("delega-multi", "test_delega_multi.py", True),
    ("eventi-bridge", "test_eventi_bridge.py", True),
    ("eventi-client", "test_eventi_client.py", True),
    ("switch-servizio", "test_switch_servizio.py", True),
    ("prezzi", "test_prezzi.py", True),
    ("categorie", "test_categorie.py", True),
    ("allegati", "test_allegati.py", True),
    # Lo screenshot letto come immagine: computer_screenshot da solo dava
    # un percorso, e un percorso non è uno schermo. Copre anche i due
    # formati di provider (OpenAI e Anthropic) e la compaction, che
    # altrimenti lascerebbe un'immagine costosa accanto a un segnaposto.
    ("screenshot", "test_screenshot.py", True),
    # Rotella, scorciatoie e finestre: comandi costruiti con PowerShell e
    # xdotool finti, senza toccare il desktop vero.
    ("computer-tools", "test_computer_tools.py", True),
    ("allegato-e2e", "test_allegato_e2e.py", True),
    ("scrizione", "test_scrizione.py", True),
    ("allegato-giro", "test_allegato_giro.py", True),
    ("benchmark", "test_benchmark.py", True),
    ("task-eseguibili", "test_task_eseguibili.py", True),
    ("salva-punteggi", "test_salva_punteggi.py", True),
    ("punteggio", "test_punteggio.py", True),
    ("runner", "test_runner.py", True),
    ("poll-bench", "test_poll_bench.py", True),
    ("base-campionaria", "test_base_campionaria.py", True),
    ("verifica-codice", "test_verifica_codice.py", True),
    ("curva", "test_curva.py", True),
    ("punteggio-unico", "test_punteggio_unico.py", True),
    ("eval", "test_eval.py", True),
    ("verifica-js", "test_verifica_js.py", True),
    ("confronto", "test_confronto.py", True),
    ("rate-limit", "test_rate_limit.py", True),
    ("curva5", "test_curva5.py", True),
    ("skills", "test_skills.py", True),
    ("apprendimento", "test_apprendimento.py", True),
    ("autostart", "test_autostart.py", True),
    # Il ponte Telegram: chi puo' scrivere all'agente e chi no. Senza
    # rete, con un trasporto finto — quello che si prova e' che un
    # estraneo non faccia partire un turno.
    ("telegram", "test_telegram.py", True),
    # Un turno caduto (429 del servizio, budget, rete) mandava su Telegram
    # la risposta del turno PRECEDENTE: dal telefono sembrava che il bot
    # ripetesse la stessa frase, e l'errore restava solo nella finestra
    # del computer. Ora la risposta si legge dal turno in corso e, se non
    # c'e', si spiega cosa e' successo.
    ("telegram-errori", "test_telegram_errori.py", True),
    # La memoria importante era cucita nel prompt alla creazione della
    # sessione: una regola dettata a chat aperta non entrava piu', e un
    # fatto scritto come regola restava in `## Fatti` (che non entra nel
    # prompt). Qui si prova che si rilegge a ogni turno, che una regola
    # va in `## Importanti`, e che il prompt manda a cercare prima di
    # agire.
    ("memoria-prompt", "test_memoria_prompt.py", True),
    # Cancellare e modificare un fatto per sottostringa portava via anche
    # le righe che nominavano la parola, e per i fatti lunghi l'indice
    # restava indietro (i chunk non si cancellavano). Qui si prova il
    # confronto esatto, il rispetto del progetto, la coda della riga
    # conservata da `modifica` e la ricostruzione dell'indice dal file.
    ("memoria-elimina", "test_memoria_elimina.py", True),
    # La potatura non potava mai niente: la ricostruzione dell'indice
    # riportava `creata` a oggi e `usi` a zero un istante prima della
    # decisione, e il dry_run ricostruiva pure lui. Qui si prova che i
    # contatori sopravvivono alla ricostruzione e che un fatto vecchio e
    # mai usato viene rimosso davvero.
    ("memoria-potatura", "test_memoria_potatura.py", True),
    # Un memory.md senza a capo finale faceva incollare il fatto nuovo
    # all'ultimo: due fatti in una riga, letti come uno. Si prova il
    # percorso diretto e quello di `aggiungi`.
    ("memoria-appendi", "test_memoria_appendi.py", True),
    # Cosa vede la UI: fatti normali E Importanti, il percorso di
    # memory.md (non del database) e nessun chunk presentato come fatto
    # intero nell'elenco, nella ricerca e nelle statistiche.
    ("memoria-stato", "test_memoria_stato.py", True),
    # L'estrazione automatica leggeva anche le risposte dell'assistente:
    # una frase presa da una pagina e ripetuta dal modello diventava una
    # regola permanente. Ora si estrae solo dai messaggi dell'utente e
    # ogni fatto passa da una validazione meccanica.
    ("memoria-estrazione", "test_memoria_estrazione.py", True),
    ("memoria-dedup", "test_memoria_dedup.py", True),
    ("memoria-unisci", "test_memoria_unisci.py", True),
    # La ricerca era solo lessicale: "come si pubblica una modifica?" non
    # trovava "il deploy passa da GitHub Actions". Qui si prova lo strato
    # semantico sopra l'indice FTS5 (vettori derivati, fusi a ranghi
    # reciproci), che il file resti la verita' e che i vettori si rifanno
    # se l'indice si perde o cambia il modello.
    ("memoria-semantica", "test_memoria_semantica.py", True),
    # I comandi del ponte che non sono chat: livello di reasoning (dal
    # telefono non si poteva impostare), obiettivo e consiglio. Senza
    # test, un comando che risponde "non riconosciuto" sembra un typo
    # dell'utente.
    ("telegram-comandi", "test_telegram_comandi.py", True),
    # Piu' persone sullo stesso bot: prima il secondo /start staccava il
    # primo, e la persona di prima smetteva di ricevere risposte.
    ("telegram-multichat", "test_telegram_multichat.py", True),
    # Il comando unico della release: la 0.5.99 e' uscita senza installer
    # perche' "quali asset" era una cosa da ricordare.
    ("rilascia", "test_rilascia.py", True),
    ("telegram_sessione", "test_telegram_sessione.py", True),
    # La riga con cui il server si rilancia: con l'avvio `-m` quella
    # sbagliata esegue il file del modulo come script e il server non
    # torna su — un difetto che si vede solo dal telefono, dopo l'update.
    ("riavvio", "test_riavvio.py", True),
    ("qr", "test_qr.py", True),
    ("skill-tools", "test_skill_tools.py", True),
    # Le cartelle personali delle skill stanno nella cartella dati
    # dell'istanza, non in quella del codice, con ripiego sulle incluse.
    ("skill-istanza", "test_skill_istanza.py", True),
    # Era scritto e non girava: nel runner non c'era, e senza un
    # test che passa sembra che copra quello che copre.
    ("skill-ui", "test_skill_ui.py", True),
    ("bench-fermo", "test_bench_fermo.py", True),
    ("task-leggibili", "test_task_leggibili.py", True),
    ("tool-etichetta", "test_tool_etichetta.py", True),
    # Un modello che non regge i tool: il 400 di colibri si riconosce, il
    # no resta nel catalogo, il menu Opzioni lo mostra.
    ("modello-senza-tool", "test_modello_senza_tool.py", True),
    ("tool-call-testo", "test_tool_call_testo.py", True),
    ("lista-provider", "test_lista_provider.py", True),
    # Le suite delle immagini (generazione, montaggio, inpainting) erano
    # scritte e fuori dal runner: nessuno se n'e' accorto finche' la
    # marcatura AI Act ha cambiato i byte salvati e sei controlli sono
    # rimasti rossi in silenzio. Adesso girano.
    ("image-gen", "test_image_gen.py", True),
    ("image-edit", "test_image_edit.py", True),
    ("inpainting", "test_inpainting.py", True),
    # Calendario, rubrica e scrittura Office: i tre pezzi che mancavano per
    # l'uso quotidiano. Si provano sul giro intero — modulo, tool, e il file
    # riletto dal lettore vero — perche' un .docx che si scrive e non si
    # riapre non e' un documento.
    ("calendario-rubrica-office",
     "test_calendario_rubrica_office.py", True),
    # La sincronizzazione con un calendario remoto: server finto in casa,
    # ETag e 304 veri. Il pezzo che si sbaglia e' il protocollo, non la
    # chiamata — e un errore di rete non deve svuotare l'agenda.
    ("calendario-sync", "test_calendario_sync.py", True),
    # Il consiglio, con un provider finto: la cosa da provare non e' il
    # verdetto ma cosa arriva nel prompt di un seat — il brief e le
    # etichette delle opzioni, che prima non c'erano.
    ("consiglio", "test_consiglio.py", True),
    # Suite scritte e rimaste fuori dal runner: girano offline e il 2
    # dicembre sono risultate verdi eseguite una per una. Da qui in poi
    # il meta-test `runner-completo` impedisce che ne restino altre fuori
    # senza una ragione scritta.
    ("certificati", "test_certificati.py", True),
    ("chiavi", "test_chiavi.py", True),
    # La configurazione appartiene all'istanza: .env e budget_global.json
    # nella cartella dati, cosi' due clienti sullo stesso codice non
    # condividono chiavi, modello, budget e token.
    ("config-istanza", "test_config_istanza.py", True),
    # API esterne (messaggi e budget residuo), con il token dell'istanza.
    ("api-esterna", "test_api_esterna.py", True),
    # Due istanze vere insieme su porte diverse: token, budget, storico,
    # backup e ripristino restano nella rispettiva cartella dati.
    ("due-istanze", "test_due_istanze.py", True),
    # Il gestore multi-istanza: crea, avvia, ferma e mostra lo stato di
    # istanze con porte, cartelle dati e cartelle progetto separate.
    ("istanze-gestore", "test_istanze_gestore.py", True),
    ("compila", "test_compila.py", True),
    # Il debito che ruff misura non cresce: la fotografia sta in
    # `lint-baseline.json`, e questo test è il motivo per cui vale.
    ("lint", "test_lint.py", True),
    ("dipendenze", "test_dipendenze.py", True),
    ("documenti", "test_documenti.py", True),
    ("git", "test_git.py", True),
    ("html-integrita", "test_html_integrita.py", True),
    ("nessun-ora", "test_nessun_ora.py", True),
    ("prior-match", "test_prior_match.py", True),
    ("provider-locale", "test_provider_locale.py", True),
    # Modalita' endpoint UE diretto: criterio stretto, payload OpenRouter,
    # blocco di provider e ripieghi non conformi. Server finto locale.
    ("residenza-eu", "test_residenza_eu.py", True),
    ("ripiego", "test_ripiego.py", True),
    ("routing", "test_routing.py", True),
    ("scarica", "test_scarica.py", True),
    ("selettore-custom", "test_selettore_custom.py", True),
    ("tool-delega", "test_tool_delega.py", True),
    ("tool-call-id-recovery", "test_tool_call_id_recovery.py", True),
    ("popup-modelli", "test_popup_modelli.py", True),
    ("iterazioni-persistenza", "test_iterazioni_persistenza.py", True),
    ("reasoning-params", "test_reasoning_params.py", True),
    ("cestino", "test_cestino.py", True),
    ("menu-punteggi", "test_menu_punteggi.py", True),
    ("attesa", "test_attesa.py", True),
    # Le due differenze volute fra il registro di `tools` e la base:
    # sostituzione dei doppioni e attivazione di nomi non registrati.
    ("registro-adattatore", "test_registro_adattatore.py", True),
    ("tool-edit-file", "test_tool_edit_file.py", True),
    # move_file, delete_file e compare_files: le operazioni sui file che
    # mancavano, con il confine della root e il diff leggibile.
    ("file-ops", "test_file_ops.py", True),
    # Il test di verifica degli errori: "NON ESISTE" e' un errore per il
    # loop, non un successo (circuit breaker, tool_errors, cache).
    ("tool-errori", "test_tool_errori.py", True),
    # Il profilo automatico: famiglia giusta, finestra recente, ultimo
    # tool usato, rete di sicurezza e default 'auto'.
    ("auto-profili", "test_auto_profili.py", True),
    ("ttl-catalogo", "test_ttl_catalogo.py", True),
    # Questi due erano in stile pytest: senza un main il runner leggeva
    # un exit 0 come "verde" mentre nessuna asserzione girava.
    ("beam-harmony", "test_beam_harmony.py", True),
    ("reasoning-roundtrip", "test_reasoning_roundtrip.py", True),
    # Gira contro il server di test del runner, che passa ORCHESTRA_TEST_PORT.
    ("permesso-e2e", "test_permesso_e2e.py", True),
    # Il timeout dei motori locali: il prefill lento di Colibri non deve
    # morire sui 120s pensati per i servizi cloud.
    ("timeout-locale", "test_timeout_locale.py", True),
    # Il 400 "System message must be at the beginning" (Colibri + Qwen3):
    # i due system di Orchestra si fondono in uno e il turno riparte.
    ("system-unico", "test_system_unico.py", True),
    # Il doctor: un provider locale non e' "configurazione incompleta"
    # solo perche' non ha una chiave, e l'output catturato dal pannello
    # Diagnosi non deve portare codici ANSI in una textarea.
    ("doctor", "test_doctor.py", True),
    # L'inventario: ogni test_*.py o e' qui dentro o e' in ESClUSE con un
    # motivo. Senza, il problema che questo blocco chiude ritorna.
    ("runner-completo", "test_runner_completo.py", True),
    ("e2e", "test_e2e.py", False),
]

# --------------------------------------------------------------------------
# Controllo di sanità: ogni modulo di test deve poter essere importato.
#
# Non e' la stessa cosa che eseguire i test: qui non si esegue niente, si
# guarda solo che i nomi che il file chiede esistano. Ma e' esattamente il
# controllo che separa "il test e' rosso" da "il test non e' mai partito",
# e senza, una suite che muore all'import si confonde con una che ha
# trovato un difetto.
#
# Prima di tutto questo, ogni test che importa un modulo spostato o
# riscritto viene fuori con ModuleNotFoundError, e la suite viene
# contata come fallita. Il guaio e' che un fallimento in mezzo a ottanta
# suite verdi si guarda e si dimentica: e' successo quattro volte, tutte
# per lo stesso motivo (un modulo spostato, l'import rimasto indietro).
#
# Qui l'import rotto e' un fallimento SUO, detto per nome, prima ancora
# di eseguire un solo test.
# --------------------------------------------------------------------------
print("=" * 66)
print("CONTROLLO DI SANITA': ogni modulo di test deve importare")
print("=" * 66)
rotte = controlla_import(HERE)
if rotte:
    for nome, riga, modulo in rotte:
        print(f"  ROTTO  {nome}:{riga} — '{modulo}' non esiste")
    print(f"\n{len(rotte)} modulo/i di test non importano.")
    print("Sono suite che non girano: il codice che coprono non e' verificato.")
    print("Un test che non parte non e' un test rosso, e' un test ASSENTE.\n")
else:
    print("  OK  tutti i moduli di test importano\n")

results = []
# --------------------------------------------------------------------------
# IL SERVER DI TEST
# --------------------------------------------------------------------------
# Le suite che parlano col server vero hanno bisogno che qualcosa
# risponda. Prima dipendevano dal server di sviluppo che stava gia'
# acceso sulla 8737, e se non c'era fallivano con "connessione rifiutata",
# che sembrava un difetto del codice. Se invece c'era ma con un turno
# aperto, fallivano con 409 — "occupato" — che e' un'altra cosa, e
# sembrava un difetto ancora piu' strano.
#
# Nessuna delle due versioni era giusta, perche' in entrambi i casi il
# test segnalava un difetto che non c'era. Un test che segnala difetti
# inesistenti e' peggio di un test assente: fa perdere tempo a guardarli.
#
# Qui il server parte da solo, su una porta libera, e la porta la dice
# l'ambiente (ORCHESTRA_TEST_PORT). Ogni suite la legge. Se il server non
# parte, lo si dice e le suite HTTP non girano: ma lo si dice PRIMA,
# non sotto forma di un fallback di connettivita' mascherato da test.
# --------------------------------------------------------------------------
server, motivo = avvia_server()
if server is None:
    print(f"  ATTENZIONE: il server di test non e' partito — {motivo}")
    print("  Le suite HTTP non potranno girare: i loro fallimenti "
          "non saranno verdi.\n")
else:
    print(f"  server di test su {server.porta} "
          f"(home: {server.home})")
print(f"  ogni suite ha {SCADENZA_SUITE}s, poi si dichiara scaduta\n")

ambiente = dict(os.environ)
if server is not None:
    ambiente["ORCHESTRA_TEST_PORT"] = str(server.porta)

try:
    for name, script, required in SUITES:
        print(f"\n{'='*66}\n>>> {name.upper()}\n{'='*66}")
        esito = esegui(os.path.join(HERE, script), cwd=os.path.dirname(HERE),
                       env=ambiente, timeout=SCADENZA_SUITE)
        # L'output del test si rivede: e' la prova, non un riassunto.
        sys.stdout.write(esito.stdout or "")
        if esito.stderr:
            sys.stderr.write(esito.stderr)
        esito.nome = name
        results.append((name, esito, required))
finally:
    # Il server si chiude SEMPRE: anche se una suite e' morta, o se il
    # runner viene fermato. Un server lasciato vivo occupa la porta e
    # fa fallire la corsa successiva per un motivo che non c'entra.
    if server is not None:
        server.chiudi()

print(f"\n{'='*66}\nRIEPILOGO\n{'='*66}")
failed = []
mai_partiti = []
crashati = []
non_avvenuti = []
scadute = []
for name, esito, required in results:
    if esito.stato == OK:
        print(f"  PASS  {name}")
    elif esito.stato == NON_AVVENUTO:
        # La corsa non e' stata possibile: l'API esterna non ha
        # risposto. Non e' un verdetto sul codice, e ne' un difetto:
        # e' la rete. Ma non e' nemmeno un passaggio, e dirlo come
        # PASS sarebbe mentire.
        print(f"  NON AVVENUTO  {name} — {esito.dettaglio}")
        non_avvenuti.append(name)
    elif esito.stato == NON_PARTITO:
        # MAI PARTITO e' un fallimento, ma uno diverso: non c'e' nessun
        # verdetto sul codice, c'e' solo il fatto che il codice non e'
        # stato eseguito. Dillo per nome, cosi' non si confonde con un
        # test che ha trovato un difetto.
        print(f"  MAI PARTITO  {name} — {esito.dettaglio}")
        mai_partiti.append(name)
        failed.append(name)
    elif esito.stato == CRASH:
        print(f"  CRASH  {name} — {esito.dettaglio}")
        crashati.append(name)
        failed.append(name)
    elif esito.stato == SCADUTO:
        # Non ha finito: nessun verdetto sul codice, ma nessuna verifica
        # nemmeno. E' un fallimento del giro, e va detto per nome — altrimenti
        # una suite che si impunta sembra una suite che passa.
        print(f"  SCADUTA  {name} — {esito.dettaglio}")
        scadute.append(name)
        failed.append(name)
    else:
        # Un exit non-zero e' un fallimento, sempre. Prima c'era un
        # ramo che riportava come "SKIP" qualunque errore di una suite
        # marcata come non obbligatoria, e il riepilogo diceva "Tutto
        # verde" con l'e2e partito, fallito, e contato come saltato.
        #
        # Il caso "non posso girare" e' gia' diverso: le suite escono
        # con 0 quando non possono fare il loro lavoro (manca la
        # chiave, per esempio). Quindi l'informazione "opzionale" non
        # serve qui dentro — e tenere un interruttore "i fallimenti non
        # contano" in un runner e' il modo piu' rapido per non accorgersi
        # che qualcosa si e' rotto.
        print(f"  FAIL  {name} (exit {esito.codice})")
        if esito.dettaglio:
            print(f"        {esito.dettaglio}")
        failed.append(name)

if mai_partiti:
    print(f"\n{len(mai_partiti)} suite non sono mai partite: "
          f"{', '.join(mai_partiti)}")
    print("Il codice che coprono NON e' stato eseguito. Non e' un difetto")
    print("del codice testato: e' un test che non esiste.")
if crashati:
    print(f"\n{len(crashati)} suite sono morte con un'eccezione: "
          f"{', '.join(crashati)}")
    print("Non hanno dato nessun verdetto: nessuna asserzione e' arrivata in fondo.")
if scadute:
    print(f"\n{len(scadute)} suite sono scadute dopo {SCADENZA_SUITE}s: "
          f"{', '.join(scadute)}")
    print("Non hanno finito, quindi non hanno dato nessun verdetto: il codice")
    print("che coprono non e' stato verificato. Il tetto si alza se la suite")
    print("e' onesta ma lenta; se e' bloccata, il difetto e' li' da trovare.")
if non_avvenuti:
    # La concordanza: "una suite non e' potuta avvenire", "due suite non
    # sono potute avvenire". Il numero davanti a "suite" non basta da
    # solo, e un messaggio con l'accordo sbagliato fa sospettare un
    # altro bug in un testo che dovrebbe essere l'ultima riga.
    _n = len(non_avvenuti)
    _verb = "non e' potuta avvenire" if _n == 1 else "non sono potute avvenire"
    print(f"\n{_n} suite {_verb}: {', '.join(non_avvenuti)}")
    print("Parlano con un'API esterna che non ha risposto. Non e' un difetto")
    print("del codice, ma non e' nemmeno una verifica: la copertura di")
    print("quelle zone resta da fare.")
if rotte:
    print(f"\nInoltre {len(rotte)} modulo/i di test non importano (vedi sopra).")

if failed:
    print(f"\n{len(failed)} suite fallite: {', '.join(failed)}")
    sys.exit(1)
if non_avvenuti:
    # Non fallisce il runner: la corsa non e' stata possibile per la
    # rete, e far fallire tutto per quello significa che il rumore
    # impedisce di vedere i difetti veri. Ma non si dice "Tutto verde":
    # non lo e'. Si dice quello che e' vero.
    print("\nNessuna suite e' fallita, ma qualcosa non e' stato verificato.")
    sys.exit(0)
print("\nTutto verde.")
