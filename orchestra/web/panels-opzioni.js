(function(){window.__diagFiles=window.__diagFiles||[];if(window.__diagFiles.indexOf("panels-opzioni")<0)window.__diagFiles.push("panels-opzioni");var e=document.getElementById("diag-files");if(e){e.textContent=((e.textContent?e.textContent+" ":"")+"panels-opzioni");}})();
// Opzioni: qui si scrivono le credenziali. Il valore di una chiave salvata non
// viene mai riletto né rimesso nel campo; campo vuoto + salva cancella la chiave.
const opzioniPanel = $("opzioni");

function apriOpzioni(opener) {
  chiudiAltriPannelli(opzioniPanel);
  opzioniPanel.classList.remove("hidden");
  apriFocusModale(opzioniPanel, opener);
  caricaOpzioni();
}
function chiudiOpzioni() {
  opzioniPanel.classList.add("hidden");
  chiudiFocusModale(opzioniPanel);
}
registraChiusuraPannello("opzioni", chiudiOpzioni);
on($("btn-opzioni"), "click", (e) => apriOpzioni(e.currentTarget));
on($("opzioni-close"), "click", chiudiOpzioni);
on(opzioniPanel, "click", (e) => { if (e.target === opzioniPanel) chiudiOpzioni(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && opzioniPanel && !opzioniPanel.classList.contains("hidden")) chiudiOpzioni();
});


// Servizio e modello: due menu, non due righe di chiavi.
const optProvider = $("opt-provider");
const optModel = $("opt-model");
const optModelFiglio = $("opt-model-figlio");
const optReasoning = $("opt-reasoning");
const optResidenza = $("opt-residenza");
const optResidenzaMsg = $("opt-residenza-msg");
const optToolProfile = $("opt-tool-profile");
const optMaxIters = $("opt-max-iters");
const optMaxMinuti = $("opt-max-minuti");
const optContextNote = $("opt-context-note");
const optBudgetTaskTokens = $("budget-task-tokens");
const optBudgetTaskCost = $("budget-task-cost");
const optBudgetTaskIters = $("budget-task-iters");
const optBudgetSessTokens = $("budget-sess-tokens");
const optBudgetSessCost = $("budget-sess-cost");
const optBudgetSessReqs = $("budget-sess-reqs");
const optBudgetDayCost = $("budget-day-cost");
const optBudgetMonthCost = $("budget-month-cost");
const optBudgetSalva = $("budget-salva");
const optBudgetReset = $("budget-reset");
const optBudgetMsg = $("budget-msg");
const optBudgetGlobalMsg = $("budget-global-msg");
const optMsg = $("opt-provider-msg");

const NOME_PROVIDER = {
  openrouter: "OpenRouter",
  groq: "Groq",
  nvidia: "NVIDIA NIM",
  together: "Together",
  cerebras: "Cerebras",
  mistral: "Mistral",
  openai: "OpenAI",
  ollama: "Ollama (locale)",
  lmstudio: "LM Studio (locale)",
  colibri: "Colibri (locale)",
};

function providerDaChiave(envVar) {
  // GROQ_API_KEY -> groq ; ORCHESTRA_OLLAMA_URL -> ollama
  if (envVar.startsWith("ORCHESTRA_")) {
    return envVar.slice("ORCHESTRA_".length, -"_URL".length).toLowerCase();
  }
  return envVar.slice(0, -"_API_KEY".length).toLowerCase();
}

function disegnaProvider(d) {
  const disponibili = new Set();
  for (const k of d.chiavi || []) {
    // Chiavi API e indirizzi dei motori locali: il resto e' configurazione.
    if (k.presente && (k.chiave.endsWith("_API_KEY") ||
                       k.chiave.endsWith("_URL"))) {
      disponibili.add(providerDaChiave(k.chiave));
    }
  }
  for (const motore of d.motori || []) disponibili.add(motore);

  const corrente = d.provider || "";
  // In modalita' UE il server dice quali servizi restano: gli altri non
  // compaiono proprio, cosi' non si sceglie un provider che poi rifiuta.
  const ammessiUe = d.residenza ? new Set(d.provider_ue || []) : null;
  // I selettori del servizio sono due — Opzioni e header della chat — e devono dire la stessa cosa.
  const selettori = [optProvider, $("provider-pick")].filter(Boolean);
  const utili = Array.from(disponibili)
    .filter((p) => !ammessiUe || ammessiUe.has(p))
    .sort();
  for (const s of selettori) {
    s.replaceChildren();
    if (!utili.length) {
      s.appendChild(new Option("nessun servizio configurato", ""));
    } else {
      for (const p of utili) {
        s.appendChild(new Option(NOME_PROVIDER[p] || p, p));
      }
      s.value = utili.includes(corrente) ? corrente : utili[0];
    }
    s.disabled = false;
  }
  const segnalato = [optMsg, $("provider-note")].filter(Boolean);
    const testoProvider = utili.length
      ? (utili.includes(corrente)
          ? ""
          : (ammessiUe && !ammessiUe.has(corrente)
              ? "servizio attuale non ammesso in modalità UE"
              : "servizio attuale non piu' disponibile"))
      : (ammessiUe
          ? "nessun servizio configurato ammesso in modalità UE"
          : "nessuna chiave API configurata");
    for (const m of segnalato) {
      // Solo quando qualcosa non torna.
      m.textContent = testoProvider;
      m.className = "small " + (utili.includes(corrente) ? "verde" : "rosso");
    }
      // Reasoning level from server state
      if (optReasoning) {
        const r = d.reasoning || "";
        optReasoning.value = r;
        optReasoning.disabled = false;
      }
      // Max iterazioni + limite contesto corrente.
      if (optMaxIters) {
        optMaxIters.value = d.max_iterations || "";
        optMaxIters.disabled = false;
      }
      // Il server tiene i secondi, il pannello ragiona in minuti: 900 secondi si calcolano.
      // Zero resta zero e vuol dire "nessun limite".
      if (optMaxMinuti && typeof d.max_secondi_turno === "number") {
        const m = Math.round(d.max_secondi_turno / 60);
        optMaxMinuti.value = d.max_secondi_turno > 0 ? (m || 1) : 0;
        optMaxMinuti.disabled = false;
      }
      if (optContextNote && typeof d.context_limit === "number") {
        const k = Math.round(d.context_limit / 1000);
        optContextNote.textContent =
          `compattazione oltre ~${k}k token (contesto utile, non la finestra intera)`;
      }
      // Header reasoning pick
      const hdrReasoning = $("reasoning-pick");
      if (hdrReasoning) {
        const r = d.reasoning || "";
        hdrReasoning.value = r;
        hdrReasoning.disabled = false;
      }

      // Budget: i campi si riempiono con quello che il server HA salvato. Zero è
      // un limite legittimo (illimitato); vuoto invece significa non configurato.
      if (d.budget) {
        const b = d.budget;
        const numero = (campo, v) => {
          if (campo) campo.value = (v === null || v === undefined) ? "" : v;
        };
        numero(optBudgetTaskTokens, b.task_tokens);
        numero(optBudgetTaskCost, b.task_cost);
        numero(optBudgetTaskIters, b.task_iters);
        numero(optBudgetSessTokens, b.sess_tokens);
        numero(optBudgetSessCost, b.sess_cost);
        numero(optBudgetSessReqs, b.sess_reqs);
        numero(optBudgetDayCost, b.day_cost);
        numero(optBudgetMonthCost, b.month_cost);
      }
    }

async function caricaModelli(prov, preseleziona, figlio) {
  optModel.replaceChildren();
  if (optModelFiglio) optModelFiglio.replaceChildren();
  if (!prov) {
    optModel.disabled = true;
    if (optModelFiglio) optModelFiglio.disabled = true;
    return;
  }
  optModel.disabled = true;
  optModel.appendChild(new Option("carico…", ""));
  try {
    const r = await fetch("/api/modelli?provider=" + encodeURIComponent(prov));
    const d = await r.json();
    optModel.replaceChildren();
    if (!r.ok) {
      optModel.appendChild(new Option(d.error || "errore", ""));
      optModel.disabled = true;
      if (optModelFiglio) {
        optModelFiglio.replaceChildren(new Option("come il padre", ""));
        optModelFiglio.disabled = true;
      }
      return;
    }
    // i gratuiti per primi: sono quelli che si possono usare subito
    const lista = (d.modelli || []).slice().sort((a, b) =>
      (a.free === b.free) ? a.id.localeCompare(b.id) : (a.free ? -1 : 1));
    for (const m of lista) {
      const s = (m.scores || {})[scopeAttivo];
      const punteggio = typeof s === "number" ? "  " + s.toFixed(2) : "";
      const ctx = m.context ? " " + Math.round(m.context / 1000) + "k" : "";
      const ue = m.ue_provider ? " · UE: " + m.ue_provider : "";
      // Un modello dichiarato senza tool-calling (o visto fallire cosi')
      // non e' Orchestra: lo si dice sulla riga, come nel menu in alto.
      const tool = m.tool_calling === false ? "  [niente tool]" : "";
      optModel.appendChild(new Option(
        m.short + tool + punteggio + ctx + " · " + (m.free ? "free" : "a pagamento") + ue, m.id));
    }
    optModel.disabled = false;
    if (preseleziona && lista.some((m) => m.id === preseleziona)) {
      optModel.value = preseleziona;
    } else if (d.modelli && d.modelli.length) {
      const primo = lista.find((m) => m.free) || lista[0];
      optModel.value = primo.id;
    }
    // Il menu dei figli ha la stessa lista, piu' la voce vuota che vuol
    // dire "come il padre". Una scelta salvata che questo servizio non
    // offre resta vuota: meglio ereditare il padre che nascere con un
    // modello che non esiste qui.
    if (optModelFiglio) {
      optModelFiglio.replaceChildren(new Option("come il padre", ""));
      for (const m of lista) {
        const ue = m.ue_provider ? " · UE: " + m.ue_provider : "";
        optModelFiglio.appendChild(new Option(
          m.short + " · " + (m.free ? "free" : "a pagamento") + ue, m.id));
      }
      optModelFiglio.value = (figlio && lista.some((m) => m.id === figlio))
        ? figlio : "";
      optModelFiglio.disabled = false;
    }
  } catch (e) {
    optModel.replaceChildren();
    optModel.appendChild(new Option("connessione fallita", ""));
    if (optModelFiglio) {
      optModelFiglio.replaceChildren(new Option("come il padre", ""));
      optModelFiglio.disabled = true;
    }
  }
}

// Il cambio di servizio e' una sola azione, richiamata dai due selettori.
async function cambiaServizio(p) {
  if (!p) return;
  // invalida ogni caricaOpzioni() in volo: la sua risposta porta il
  // provider di quando e' partita e rimetterebbe il menu sul vecchio
  generazioneChiavi++;
  const nota = $("provider-note");
  if (nota) { nota.textContent = "cambio servizio…"; nota.className = "small dim"; }
  optMsg.textContent = "cambio servizio…";
  try {
    const r = await fetch("/api/provider", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider: p }),
    });
    const d = await r.json();
    if (!r.ok) {
      const testo = d.error || ("errore " + r.status);
      // Lo stato VERO si rilegge dal server, non si indovina.
      await caricaOpzioni();
      // Dopo caricaOpzioni, che riscrive anche il messaggio: l'errore
      // va detto per ultimo, o non si vede.
      optMsg.textContent = testo;
      optMsg.className = "small rosso";
      if (nota) { nota.textContent = testo; nota.className = "small rosso"; }
      return;
    }
    silenziaResidenza();
    const nome = NOME_PROVIDER[p] || p;
    // Se il server ha dovuto cambiare anche il modello — quello vecchio non esiste su questo servizio — si dice, e si
    // sceglie subito quello nuovo.
    if (d.modello_cambiato && d.modello) {
      const msg = nome + ": modello " + d.modello;
      optMsg.textContent = msg;
      if (nota) { nota.textContent = msg; nota.className = "small giallo"; }
      await caricaModelli(p, d.modello);
      await loadModels();
      // stessa ragione del ramo sotto: Opzioni deve dire il servizio
      // vero, non quello che ricordava di prima
      await caricaOpzioni();
      if (d.ready && (typeof ready !== "undefined" && !ready)) location.reload();
      return;
    }
    // Niente "ora: <nome>": il menu a tendina lo dice gia', e ripeterlo in una riga sotto e' la stessa informazione due
    // volte con un diverso livello di affidabilita'.
    optMsg.textContent = "";
    optMsg.className = "small verde";
    if (nota) { nota.textContent = ""; nota.className = "small verde"; }
    // entrambi i selettori devono dire la stessa cosa dopo il cambio
    for (const s of [optProvider, $("provider-pick")]) {
      if (s) s.value = p;
    }
    // Si ricarica tutto, non solo il menu. /api/chiavi risponde con il provider VERO, e quella e' l'unica lettura che
    // non puo' essere superata da una richiesta partita prima.
    await caricaModelli(p, d.modello || null);
    await loadModels();
    await caricaOpzioni();
    if (d.ready && (typeof ready !== "undefined" && !ready)) location.reload();
  } catch (e) {
    // Il select torna a quello che il server sta usando davvero.
    await caricaOpzioni();
    const testo = "cambio fallito: " + e;
    optMsg.textContent = testo;
    optMsg.className = "small rosso";
    if (nota) { nota.textContent = testo; nota.className = "small rosso"; }
  }
}

const MSG_PIANO_IN_REGION = "modalità UE in-region attiva: serve un piano OpenRouter Business o Enterprise.";

function silenziaResidenza() {
  if (!optResidenzaMsg) return;
  if (optResidenza && optResidenza.value === "eu-region") {
    optResidenzaMsg.textContent = MSG_PIANO_IN_REGION;
    optResidenzaMsg.className = "small giallo";
    return;
  }
  optResidenzaMsg.textContent = "";
  optResidenzaMsg.className = "small dim";
}

// on() accetta gia' un elemento assente senza esplodere (vedi core.js),
// quindi qui basta passargli quello che c'e'.
on($("opt-provider"), "change", (e) => cambiaServizio(e.target.value));

on(optResidenza, "change", async () => {
  const valore = optResidenza.value;
  if (optResidenzaMsg) {
    optResidenzaMsg.textContent = "applico\u2026";
    optResidenzaMsg.className = "small dim";
  }
  try {
    const resp = await fetch("/api/residenza", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ residenza: valore }),
    });
    const d = await resp.json();
    if (!resp.ok) {
      if (optResidenzaMsg) {
        optResidenzaMsg.textContent = d.error || ("errore " + resp.status);
        optResidenzaMsg.className = "small rosso";
      }
      await caricaOpzioni();
      return;
    }
    await caricaOpzioni();
    if (typeof loadModels === "function") await loadModels();
    const parti = [];
    if (d.avviso) parti.push(d.avviso);
    if (d.avviso_provider) parti.push(d.avviso_provider);
    if (valore === "eu-region") {
      parti.push(MSG_PIANO_IN_REGION);
    }
    if (optResidenzaMsg) {
      const predefinito = valore === "eu" ? "modalità UE attiva" : "modalità UE spenta";
      optResidenzaMsg.textContent = parti.join(" ") || predefinito;
      optResidenzaMsg.className = "small " + (parti.length ? "giallo" : "verde");
    }
  } catch (e) {
    if (optResidenzaMsg) {
      optResidenzaMsg.textContent = "salvataggio fallito: " + e;
      optResidenzaMsg.className = "small rosso";
    }
  }
});

on(optReasoning, "change", async () => {
  const r = optReasoning.value;
  optMsg.textContent = "cambio reasoning…";
  try {
    const resp = await fetch("/api/reasoning", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reasoning: r }),
    });
    const d = await resp.json();
    if (!resp.ok) {
      optMsg.textContent = d.error || ("errore " + resp.status);
      optMsg.className = "small rosso";
      // ripristina il valore precedente
      await caricaOpzioni();
      return;
    }
    optMsg.textContent = "";
    optMsg.className = "small verde";
  } catch (e) {
    optMsg.textContent = "cambio fallito: " + e;
    optMsg.className = "small rosso";
    await caricaOpzioni();
  }
});

on(optMaxIters, "change", async () => {
  const n = parseInt(optMaxIters.value, 10);
  if (!n || n < 1) {
    await caricaOpzioni();
    return;
  }
  optMsg.textContent = "cambio iterazioni…";
  try {
    const resp = await fetch("/api/iterazioni", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ max_iterations: n }),
    });
    const d = await resp.json();
    if (!resp.ok) {
      optMsg.textContent = d.error || ("errore " + resp.status);
      optMsg.className = "small rosso";
      await caricaOpzioni();
      return;
    }
    optMsg.textContent = "";
    optMsg.className = "small verde";
  } catch (e) {
    optMsg.textContent = "cambio fallito: " + e;
    optMsg.className = "small rosso";
    await caricaOpzioni();
  }
});

on(optMaxMinuti, "change", async () => {
  const m = parseInt(optMaxMinuti.value, 10);
  if (!Number.isFinite(m) || m < 0) {
    await caricaOpzioni();
    return;
  }
  optMsg.textContent = "cambio tempo massimo…";
  try {
    const resp = await fetch("/api/tempo-turno", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ max_secondi_turno: m * 60 }),
    });
    const d = await resp.json();
    if (!resp.ok) {
      optMsg.textContent = d.error || ("errore " + resp.status);
      optMsg.className = "small rosso";
      await caricaOpzioni();
      return;
    }
    optMsg.textContent = m > 0
      ? `turno fermato dopo ${m} min`
      : "nessun limite di tempo";
    optMsg.className = "small verde";
  } catch (e) {
    optMsg.textContent = "cambio fallito: " + e;
    optMsg.className = "small rosso";
    await caricaOpzioni();
  }
});

// Header reasoning pick
const hdrReasoning = $("reasoning-pick");
on(hdrReasoning, "change", async () => {
  const r = hdrReasoning.value;
  try {
    const resp = await fetch("/api/reasoning", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reasoning: r }),
    });
    const d = await resp.json();
    if (!resp.ok) {
      // ripristina
      await caricaOpzioni();
      return;
    }
  } catch (e) {
    await caricaOpzioni();
  }
});

// Salvataggio budget
on(optBudgetSalva, "click", async () => {
  const body = {
    task_tokens: optBudgetTaskTokens.value ? parseInt(optBudgetTaskTokens.value) : 0,
    task_cost: optBudgetTaskCost.value ? parseFloat(optBudgetTaskCost.value) : 0,
    task_iters: optBudgetTaskIters.value ? parseInt(optBudgetTaskIters.value) : 0,
    sess_tokens: optBudgetSessTokens.value ? parseInt(optBudgetSessTokens.value) : 0,
    sess_cost: optBudgetSessCost.value ? parseFloat(optBudgetSessCost.value) : 0,
    sess_reqs: optBudgetSessReqs.value ? parseInt(optBudgetSessReqs.value) : 0,
    day_cost: optBudgetDayCost.value ? parseFloat(optBudgetDayCost.value) : 0,
    month_cost: optBudgetMonthCost.value ? parseFloat(optBudgetMonthCost.value) : 0,
  };
  optBudgetMsg.textContent = "salvataggio...";
  try {
    const resp = await fetch("/api/budget", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const d = await resp.json();
    if (!resp.ok) {
      optBudgetMsg.textContent = d.error || ("errore " + resp.status);
      optBudgetMsg.className = "small rosso";
      return;
    }
    optBudgetMsg.textContent = "salvato";
    optBudgetMsg.className = "small verde";
  } catch (e) {
    optBudgetMsg.textContent = "salvataggio fallito: " + e;
    optBudgetMsg.className = "small rosso";
  }
});

// Ripristino budget
on(optBudgetReset, "click", async () => {
  optBudgetMsg.textContent = "reset...";
  try {
    const resp = await fetch("/api/budget/reset", { method: "POST" });
    const d = await resp.json();
    if (!resp.ok) {
      optBudgetMsg.textContent = d.error || ("errore " + resp.status);
      optBudgetMsg.className = "small rosso";
      return;
    }
    optBudgetMsg.textContent = "reset completato";
    optBudgetMsg.className = "small verde";
    await caricaOpzioni();
  } catch (e) {
    optBudgetMsg.textContent = "reset fallito: " + e;
    optBudgetMsg.className = "small rosso";
  }
});

// Lo stesso gesto, nella chat.
on($("provider-pick"), "change", (e) => cambiaServizio(e.target.value));

on(optModelFiglio, "change", async () => {
  // Vuoto e' una scelta valida: "come il padre".
  const m = optModelFiglio.value;
  optMsg.textContent = "cambio modello dei figli…";
  try {
    const r = await fetch("/api/modello-figlio", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: m }),
    });
    const d = await r.json();
    if (!r.ok) {
      await caricaOpzioni();
      optMsg.textContent = d.error || ("errore " + r.status);
      optMsg.className = "small rosso";
      return;
    }
    optMsg.textContent = d.avviso || (m
      ? "i figli useranno " + m
      : "i figli useranno il modello del padre");
    optMsg.className = d.avviso ? "small giallo" : "small verde";
    await caricaOpzioni();
  } catch (e) {
    optMsg.textContent = "cambio fallito: " + e;
    optMsg.className = "small rosso";
  }
});

on(optModel, "change", async () => {
  const m = optModel.value;
  if (!m) return;
  optMsg.textContent = "cambio modello…";
  try {
    const r = await fetch("/api/model", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: m, provider: optProvider ? optProvider.value : "" }),
    });
    const d = await r.json();
    if (!r.ok) {
      // Dopo un rifiuto torna al modello vero, quello che il server usa davvero.
      await caricaOpzioni();
      optMsg.textContent = d.error || ("errore " + r.status);
      optMsg.className = "small rosso";
      return;
    }
    // Come sopra: il menu dice gia' quale modello e' attivo.
    optMsg.textContent = "";
    optMsg.className = "small verde";
    silenziaResidenza();
    loadModels();
    // Stesso motivo di core.js: il limite segue il modello, e la nota
    // va riletta o mostra il valore di prima.
    await caricaOpzioni();
  } catch (e) {
    optMsg.textContent = "cambio fallito: " + e;
    optMsg.className = "small rosso";
  }
});


// Memoria: vive nella tab della sidebar. Aggiunta rapida, ricerca e
// lista modificabile stanno qui, con lo scorrimento della vista.
const memLista = $("side-mem-elenco"), memStat = $("side-mem-stat"),
  memMsg = $("side-mem-msg"),
  memCerca = $("side-mem-cerca"), memAnnullaCerca = $("side-mem-annulla-cerca");

function rigaMemoria(testo, importante) {
  const r = el("div", "mem-item");
  if (importante) {
    // Stessi marcatori che il CSS `.mem-item.imp`/`.stella` gia' prevede:
    // una regola che vale sempre non deve sembrare un fatto qualunque.
    r.classList.add("imp");
    const stella = el("span", "stella", "★");
    stella.title = "Importante: sta nel prompt di ogni conversazione";
    r.appendChild(stella);
  }
  const t = el("span", "txt");
  t.textContent = testo;
  const btns = el("span", "btns");
  const mod = el("button", "ghost piccolo", "✎");
  mod.title = "Correggi";
  const del = el("button", "ghost piccolo", "×");
  del.title = "Dimentica";
  on(mod, "click", () => {
    const inp = document.createElement("input");
    inp.value = testo;
    inp.style.flex = "1";
    inp.style.minWidth = "0";
    const ok = el("button", "ghost piccolo", "Salva");
    const ann = el("button", "ghost piccolo", "Annulla");
    r.replaceChildren(inp, ok, ann);
    inp.focus();
    inp.select();
    on(ok, "click", async () => {
      const nt = inp.value.trim();
      if (!nt || nt === testo) { aggiornaMemoria(); return; }
      await fetch("/api/memoria/modifica", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ vecchio: testo, nuovo: nt }),
      });
      aggiornaMemoria();
    });
    on(ann, "click", aggiornaMemoria);
    on(inp, "keydown", (e) => {
      if (e.key === "Enter") ok.click();
      if (e.key === "Escape") ann.click();
    });
  });
  on(del, "click", async () => {
    const breve = testo.length > 160 ? testo.slice(0, 157) + "..." : testo;
    if (!confirm(`Dimenticare questo fatto? Non si recupera.\n\n${breve}`)) return;
    await fetch("/api/memoria/elimina", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fatto: testo }),
    });
    aggiornaMemoria();
  });
  btns.appendChild(mod);
  btns.appendChild(del);
  r.appendChild(t);
  r.appendChild(btns);
  return r;
}

function disegnaMemoria(fatti, importanti) {
  if (!memLista) return;
  memLista.replaceChildren();
  if (!fatti.length) {
    const p = el("div", "small dim");
    p.textContent = "Nessun fatto.";
    memLista.appendChild(p);
    return;
  }
  const marcati = new Set(importanti || []);
  for (const f of fatti) {
    // Due forme: le stringhe dell'elenco (con `importanti` a parte) e gli
    // oggetti dei risultati di ricerca, che dicono gia' `importante`.
    const testo = typeof f === "string" ? f : f.testo;
    const imp = typeof f === "string" ? marcati.has(testo) : !!f.importante;
    memLista.appendChild(rigaMemoria(testo, imp));
  }
}

async function ricaricaMemoria() {
  if (memMsg) memMsg.textContent = "";
  try {
    const d = await (await fetch("/api/memoria")).json();
    if (d.errore) throw new Error(d.errore);
    disegnaMemoria(d.fatti || [], d.importanti || []);
    if (memStat) {
      memStat.textContent = (d.n_fatti || 0) + " fatti"
        + (d.n_importanti ? " · " + d.n_importanti + " importanti" : "");
    }
  } catch (e) {
    if (memMsg) memMsg.textContent = "non raggiungibile: " + e;
  }
}

async function cercaMemoria() {
  if (!memCerca) return;
  if (memMsg) memMsg.textContent = "";
  const q = memCerca.value.trim();
  if (memAnnullaCerca) memAnnullaCerca.hidden = !q;
  if (!q) { ricaricaMemoria(); return; }
  try {
    const r = await fetch("/api/memoria/cerca", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: q, limite: 50 }),
    });
    const d = await r.json();
    disegnaMemoria(d.risultati || []);
    const n = (d.risultati || []).length;
    if (memStat) memStat.textContent = n + (n === 1 ? " risultato" : " risultati");
  } catch (e) {
    if (memMsg) memMsg.textContent = "ricerca fallita: " + e;
  }
}

// Dopo una modifica la lista riparte da sola: se stavi cercando, la ricerca
// resta applicata invece di mostrare all'improvviso tutti i fatti.
function aggiornaMemoria() {
  if (memCerca && memCerca.value.trim()) cercaMemoria();
  else ricaricaMemoria();
}

let memTimer = null;
on(memCerca, "input", () => {
  clearTimeout(memTimer);
  memTimer = setTimeout(cercaMemoria, 250);
});
on(memAnnullaCerca, "click", () => {
  if (memCerca) memCerca.value = "";
  if (memAnnullaCerca) memAnnullaCerca.hidden = true;
  ricaricaMemoria();
  if (memCerca) memCerca.focus();
});
on($("side-mem-aggiungi"), "click", async () => {
  const inp = $("side-mem-input");
  const v = inp ? inp.value.trim() : "";
  if (!v) return;
  await fetch("/api/memoria/aggiungi", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ fatto: v }),
  });
  inp.value = "";
  aggiornaMemoria();
});
on($("side-mem-input"), "keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); $("side-mem-aggiungi").click(); }
});

// La lista si rilegge quando si apre la tab: l'agente puo' aver scritto
// in memoria nel frattempo. Il primo caricamento lo fa panels-shell, dopo
// aver scelto la vista salvata.
for (const b of document.querySelectorAll('.side-tab[data-vista="memoria"]')) {
  on(b, "click", aggiornaMemoria);
}

// fallback manuale: Prima la catena era automatica e costruita da una tabella di servizi che chi usa Orchestra puo' non
// avere.
const fbAttivo = $("opt-fallback");
const fbLista = $("opt-fallback-lista");
const fbMsg = $("opt-fallback-msg");
const FB_POSTI = 3;

function fbPosto(i, quale) {
  return $("fb-" + quale + "-" + i);
}

function fbRiempiServizi(sel, servizi, scelto) {
  if (!sel) return;
  sel.replaceChildren();
  sel.appendChild(new Option("\u2014", ""));
  for (const p of servizi) {
    sel.appendChild(new Option(NOME_PROVIDER[p] || p, p));
  }
  sel.value = servizi.includes(scelto) ? scelto : "";
}

async function fbCaricaModelli(i, prov, scelto) {
  const sel = fbPosto(i, "model");
  if (!sel) return;
  sel.replaceChildren();
  if (!prov) {
    sel.appendChild(new Option("\u2014", ""));
    sel.disabled = true;
    return;
  }
  sel.disabled = true;
  sel.appendChild(new Option("carico\u2026", ""));
  try {
    const r = await fetch("/api/modelli?provider=" + encodeURIComponent(prov));
    const d = await r.json();
    sel.replaceChildren();
    if (!r.ok) {
      sel.appendChild(new Option(d.error || "errore", ""));
      return;
    }
    sel.appendChild(new Option("\u2014", ""));
    // i gratuiti per primi, come nel resto dei menu modello
    const lista = (d.modelli || []).slice().sort((a, b) =>
      (a.free === b.free) ? a.id.localeCompare(b.id) : (a.free ? -1 : 1));
    for (const m of lista) {
      const ue = m.ue_provider ? " \u00b7 UE: " + m.ue_provider : "";
      sel.appendChild(new Option(
        m.short + (m.free ? " \u00b7 free" : "") + ue, m.id));
    }
    if (scelto && lista.some((m) => m.id === scelto)) sel.value = scelto;
    sel.disabled = false;
  } catch (e) {
    sel.replaceChildren();
    sel.appendChild(new Option("connessione fallita", ""));
  }
}

function fbStato() {
  const ripieghi = [];
  for (let i = 1; i <= FB_POSTI; i++) {
    const sp = fbPosto(i, "prov"), sm = fbPosto(i, "model");
    const prov = sp ? sp.value : "";
    const mod = sm ? sm.value : "";
    if (prov && mod) ripieghi.push({ provider: prov, model: mod });
  }
  return { attivo: !!(fbAttivo && fbAttivo.checked), ripieghi };
}

async function fbSalva() {
  const corpo = fbStato();
  if (fbMsg) { fbMsg.textContent = "salvo\u2026"; fbMsg.className = "small dim"; }
  try {
    const r = await fetch("/api/fallback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corpo),
    });
    const d = await r.json();
    if (!r.ok) {
      if (fbMsg) {
        fbMsg.textContent = d.error || ("errore " + r.status);
        fbMsg.className = "small rosso";
      }
      // Il pannello torna a dire quello che il server ha davvero: un rifiuto lasciato a schermo come se fosse accettato
      // e' il modo in cui si crede di avere un fallback che non c'e'.
      await caricaFallback();
      return;
    }
    if (fbMsg) {
      fbMsg.textContent = d.avviso || "";
      fbMsg.className = "small " + (d.avviso ? "giallo" : "verde");
    }
  } catch (e) {
    if (fbMsg) {
      fbMsg.textContent = "salvataggio fallito: " + e;
      fbMsg.className = "small rosso";
    }
  }
}

async function caricaFallback() {
  if (!fbAttivo) return;
  let d = null;
  try {
    const r = await fetch("/api/fallback");
    if (r.ok) d = await r.json();
  } catch (e) { /* resta com'e' */ }
  if (!d) return;
  fbAttivo.checked = !!d.attivo;
  if (fbLista) fbLista.hidden = !d.attivo;
  const servizi = d.servizi || [];
  const ripieghi = d.ripieghi || [];
  for (let i = 1; i <= FB_POSTI; i++) {
    const voce = ripieghi[i - 1] || { provider: "", model: "" };
    const sp = fbPosto(i, "prov");
    fbRiempiServizi(sp, servizi, voce.provider);
    const prov = sp ? sp.value : "";
    if (sp) sp.disabled = !d.attivo;
    fbCaricaModelli(i, prov, prov === voce.provider ? voce.model : "");
    const sm = fbPosto(i, "model");
    if (sm) sm.disabled = !d.attivo || !prov;
  }
  if (fbMsg) { fbMsg.textContent = ""; fbMsg.className = "small dim"; }
}

on(fbAttivo, "change", async () => {
  if (fbLista) fbLista.hidden = !fbAttivo.checked;
  for (let i = 1; i <= FB_POSTI; i++) {
    const sp = fbPosto(i, "prov"), sm = fbPosto(i, "model");
    if (sp) sp.disabled = !fbAttivo.checked;
    if (sm) sm.disabled = !fbAttivo.checked || !sp.value;
  }
  await fbSalva();
});

for (let i = 1; i <= FB_POSTI; i++) {
  const sp = fbPosto(i, "prov");
  on(sp, "change", async () => {
    await fbCaricaModelli(i, sp.value, "");
    await fbSalva();
  });
  on(fbPosto(i, "model"), "change", () => fbSalva());
}
