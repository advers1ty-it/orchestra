(function(){window.__diagFiles=window.__diagFiles||[];if(window.__diagFiles.indexOf("panels-aggiornamento")<0)window.__diagFiles.push("panels-aggiornamento");var e=document.getElementById("diag-files");if(e){e.textContent=((e.textContent?e.textContent+" ":"")+"panels-aggiornamento");}})();
// Aggiornamenti: la notifica sotto la testata e il changelog in Opzioni.
// Il contenuto delle release arriva gia' diviso in blocchi dal server:
// qui si creano solo nodi di testo, perche' le note vengono da GitHub
// e vanno trattate come dati.

const AGG_INTERVALLO_MS = 30 * 60 * 1000;
const AGG_CHIAVE_NASCOSTO = "orchestra-aggiornamento-nascosto";
const AGG_STATO = { dati: null, inCorso: false, ultimo: 0 };

function aggTimer(fn, ms, ripeti) {
  const t = ripeti ? setInterval(fn, ms) : setTimeout(fn, ms);
  // In Node (test) un timer lungo terrebbe vivo il processo.
  if (t && typeof t.unref === "function") t.unref();
  return t;
}

function aggEsito(testo, errore) {
  const box = $("opz-agg-esito");
  if (!box) return;
  box.textContent = testo || "";
  box.className = "small " + (errore ? "rosso" : "dim");
}

function aggAvvisoNota(testo) {
  const box = $("avviso-agg-nota");
  if (box) box.textContent = testo || "";
}

function aggBottoni() {
  const inCorso = AGG_STATO.inCorso;
  for (const id of ["avviso-agg-aggiorna", "opz-agg-aggiorna"]) {
    const b = $(id);
    if (!b) continue;
    b.disabled = inCorso;
    if (id === "avviso-agg-aggiorna") {
      b.textContent = inCorso ? "Aggiorno…" : "Aggiorna e riavvia";
    }
  }
  const controlla = $("opz-agg-controlla");
  if (controlla) controlla.disabled = inCorso;
}

function aggAvvisoNascondi() {
  const d = AGG_STATO.dati || {};
  const tag = String(d.tag || d.remota || "");
  if (tag) {
    try { localStorage.setItem(AGG_CHIAVE_NASCOSTO, tag); } catch (e) { /* storage pieno o bloccato */ }
  }
  const box = $("avviso-aggiornamento");
  if (box) box.hidden = true;
}

function aggDataTesto(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  try {
    return d.toLocaleDateString("it-IT", { day: "numeric", month: "long", year: "numeric" });
  } catch (e) {
    return "";
  }
}

function aggLinkSicuro(url, testo) {
  const u = String(url || "").trim();
  if (!/^https?:\/\//i.test(u)) return null;
  const a = document.createElement("a");
  a.className = "agg-link";
  a.href = u;
  a.target = "_blank";
  a.rel = "noopener";
  a.textContent = testo;
  return a;
}

function aggErrore(testo, locale) {
  aggEsito("Controllo non riuscito: " + testo, true);
  if (locale) {
    const localeBox = $("agg-locale");
    if (localeBox) localeBox.textContent = locale;
  }
  if (AGG_STATO.dati) return;
  const badge = $("agg-stato");
  if (badge) {
    badge.textContent = "controllo non riuscito";
    badge.className = "agg-stato-badge";
  }
  const box = $("agg-changelog");
  if (box) {
    box.replaceChildren();
    const p = document.createElement("p");
    p.className = "agg-vuoto";
    p.textContent = "Non riesco a leggere le release da GitHub: " + testo;
    box.appendChild(p);
  }
}

function disegnaChangelogAggiornamenti(d) {
  const box = $("agg-changelog");
  if (!box) return;
  box.replaceChildren();
  const lista = Array.isArray(d.release) ? d.release : [];
  if (!lista.length) {
    const p = document.createElement("p");
    p.className = "agg-vuoto";
    p.textContent = "Nessuna release pubblicata trovata su GitHub.";
    box.appendChild(p);
    return;
  }
  lista.forEach((rel, indice) => {
    if (!rel || typeof rel !== "object") return;
    const det = document.createElement("details");
    det.className = "agg-release";
    det.open = indice === 0;
    const sum = document.createElement("summary");
    const b = document.createElement("b");
    b.textContent = rel.tag || (rel.versione ? "v" + rel.versione : "release");
    sum.appendChild(b);
    if (rel.nome) {
      const nome = document.createElement("span");
      nome.className = "dim";
      nome.textContent = rel.nome;
      sum.appendChild(nome);
    }
    const data = aggDataTesto(rel.pubblicata);
    if (data) {
      const ds = document.createElement("span");
      ds.className = "agg-data";
      ds.textContent = data;
      sum.appendChild(ds);
    }
    if (rel.installata) {
      const badge = document.createElement("span");
      badge.className = "agg-release-badge installata";
      badge.textContent = "installata";
      sum.appendChild(badge);
    } else if (d.aggiornamento && rel.versione === d.remota) {
      const badge = document.createElement("span");
      badge.className = "agg-release-badge";
      badge.textContent = "nuova";
      sum.appendChild(badge);
    }
    det.appendChild(sum);

    const corpo = document.createElement("div");
    corpo.className = "agg-release-corpo";
    let ul = null;
    const blocchi = Array.isArray(rel.blocchi) ? rel.blocchi : [];
    for (const blocco of blocchi) {
      if (!blocco || typeof blocco !== "object") continue;
      if (blocco.tipo === "punto") {
        if (!ul) {
          ul = document.createElement("ul");
          ul.className = "agg-punti";
          corpo.appendChild(ul);
        }
        const li = document.createElement("li");
        if (Number(blocco.livello) > 0) li.className = "agg-sotto";
        li.textContent = String(blocco.testo || "");
        ul.appendChild(li);
        continue;
      }
      ul = null;
      if (blocco.tipo === "titolo") {
        const h = document.createElement("h4");
        h.className = "agg-sezione";
        h.textContent = String(blocco.testo || "");
        corpo.appendChild(h);
      } else if (blocco.tipo === "codice") {
        const pre = document.createElement("pre");
        pre.className = "agg-codice";
        const code = document.createElement("code");
        code.textContent = String(blocco.testo || "");
        pre.appendChild(code);
        corpo.appendChild(pre);
      } else {
        const p = document.createElement("p");
        p.className = "agg-paragrafo";
        p.textContent = String(blocco.testo || "");
        corpo.appendChild(p);
      }
    }
    const link = aggLinkSicuro(rel.url, "Apri la release su GitHub");
    if (link) corpo.appendChild(link);
    det.appendChild(corpo);
    box.appendChild(det);
  });
}

function disegnaAggiornamenti(d) {
  d = d || {};
  AGG_STATO.dati = d;
  const box = $("avviso-aggiornamento");
  const locale = String(d.locale || "");
  const remota = String(d.remota || "");
  const disponibile = !!d.aggiornamento && !!remota;
  const localeBox = $("agg-locale");
  if (localeBox) localeBox.textContent = locale || "?";
  const badge = $("agg-stato");
  if (badge) {
    badge.textContent = disponibile ? "nuova versione " + remota : "aggiornato";
    badge.className = "agg-stato-badge" + (disponibile ? " nuova" : "");
  }
  const btnOpz = $("opz-agg-aggiorna");
  if (btnOpz) btnOpz.hidden = !disponibile;
  if (box) {
    if (!disponibile) {
      box.hidden = true;
    } else {
      let nascosto = "";
      try { nascosto = localStorage.getItem(AGG_CHIAVE_NASCOSTO) || ""; } catch (e) { /* storage bloccato */ }
      const tag = String(d.tag || remota);
      if (nascosto === tag && !AGG_STATO.inCorso) {
        box.hidden = true;
      } else {
        const titolo = $("avviso-agg-titolo");
        if (titolo) titolo.textContent = "Versione " + remota + " disponibile";
        if (!AGG_STATO.inCorso) {
          aggAvvisoNota("Stai usando la " + (locale || "?") + ". Aggiorna per scaricarla e riavviare Orchestra.");
        }
        box.hidden = false;
      }
    }
  }
  aggBottoni();
  disegnaChangelogAggiornamenti(d);
}

async function caricaAggiornamenti(forza) {
  const url = "/api/aggiornamento" + (forza ? "?forza=1" : "");
  let r;
  let d;
  try {
    r = await fetch(url, { cache: "no-store" });
    d = await r.json().catch(() => null);
  } catch (e) {
    aggErrore("server non raggiungibile.");
    return null;
  }
  if (!r.ok || !d || d.ok !== true) {
    aggErrore((d && (d.errore || d.error)) || ("errore " + r.status),
              d && d.locale);
    return null;
  }
  AGG_STATO.dati = d;
  AGG_STATO.ultimo = Date.now();
  disegnaAggiornamenti(d);
  if (forza) {
    aggEsito(d.aggiornamento
      ? "Nuova versione " + d.remota + " disponibile."
      : "Sei già aggiornato alla versione più recente.", false);
  }
  return d;
}

function caricaSezioneAggiornamenti() {
  if (AGG_STATO.dati) {
    disegnaAggiornamenti(AGG_STATO.dati);
    return;
  }
  aggEsito("Controllo le release su GitHub…", false);
  caricaAggiornamenti(false).catch(() => {});
}

async function controllaAggiornamentiOra() {
  if (AGG_STATO.inCorso) return;
  const btn = $("opz-agg-controlla");
  if (btn) btn.disabled = true;
  aggEsito("Controllo le release su GitHub…", false);
  try {
    await caricaAggiornamenti(true);
  } finally {
    if (btn) btn.disabled = false;
  }
}

function apriSezioneAggiornamenti(opener) {
  if (typeof apriOpzioni === "function") apriOpzioni(opener || $("btn-opzioni"));
  if (typeof mostraSezione === "function") mostraSezione("aggiornamenti");
}

function aggAttendiRiavvio(vecchia) {
  let tentativi = 0;
  const max = 60;
  const controlla = async () => {
    if (!AGG_STATO.inCorso) return;
    tentativi += 1;
    try {
      const r = await fetch("/api/state", { cache: "no-store" });
      if (r && r.ok) {
        const s = await r.json().catch(() => null);
        const v = s && s.version ? String(s.version) : "";
        if (v && v !== vecchia) {
          if (typeof location !== "undefined" && location && typeof location.reload === "function") {
            location.reload();
          }
          return;
        }
      }
    } catch (e) {
      // Il server e' giu' mentre si riavvia: si riprova.
    }
    if (tentativi >= max) {
      AGG_STATO.inCorso = false;
      aggBottoni();
      const msg = "Il server non risponde ancora. Ricarica la pagina tra qualche secondo.";
      aggEsito(msg, true);
      aggAvvisoNota(msg);
      return;
    }
    aggTimer(controlla, 1500, false);
  };
  aggTimer(controlla, 1200, false);
}

async function installaAggiornamento() {
  if (AGG_STATO.inCorso) return;
  AGG_STATO.inCorso = true;
  aggBottoni();
  const box = $("avviso-aggiornamento");
  if (box) box.hidden = false;
  aggEsito("Scarico e applico l'aggiornamento…", false);
  aggAvvisoNota("Scarico l'aggiornamento da GitHub…");
  let d = null;
  try {
    const r = await fetch("/api/aggiornamento/installa", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    d = await r.json().catch(() => null);
    if (!r.ok || !d || d.ok === false) {
      throw new Error((d && d.error) || ("errore " + r.status));
    }
  } catch (e) {
    AGG_STATO.inCorso = false;
    aggBottoni();
    const msg = "Aggiornamento non riuscito: " + ((e && e.message) || e);
    aggEsito(msg, true);
    aggAvvisoNota(msg);
    return;
  }
  if (!d.aggiornato) {
    AGG_STATO.inCorso = false;
    aggBottoni();
    aggEsito("Sei già aggiornato: nessun riavvio.", false);
    aggAvvisoNota("Sei già aggiornato.");
    await caricaAggiornamenti(true).catch(() => {});
    return;
  }
  const vecchia = d.locale || (AGG_STATO.dati && AGG_STATO.dati.locale) || "";
  const nuova = d.remota || "";
  const testo = "Aggiornato" + (vecchia ? " dalla " + vecchia : "")
    + (nuova ? " alla " + nuova : "") + ". Riavvio in corso…";
  aggEsito(testo, false);
  aggAvvisoNota("Riavvio in corso…");
  const titolo = $("avviso-agg-titolo");
  if (titolo) titolo.textContent = nuova ? "Versione " + nuova + " pronta" : "Aggiornamento pronto";
  aggAttendiRiavvio(vecchia);
}

function avviaControlloAggiornamenti() {
  if (!$("avviso-aggiornamento") && !$("opz-sez-aggiornamenti")) return;
  caricaAggiornamenti(false).catch(() => {});
  aggTimer(() => {
    if (document.hidden) return;
    caricaAggiornamenti(false).catch(() => {});
  }, AGG_INTERVALLO_MS, true);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && Date.now() - AGG_STATO.ultimo > 10 * 60 * 1000) {
      caricaAggiornamenti(false).catch(() => {});
    }
  });
}

on("avviso-agg-novita", "click", (e) => apriSezioneAggiornamenti(e && e.currentTarget));
on("avviso-agg-aggiorna", "click", installaAggiornamento);
on("avviso-agg-chiudi", "click", aggAvvisoNascondi);
on("opz-agg-controlla", "click", controllaAggiornamentiOra);
on("opz-agg-aggiorna", "click", installaAggiornamento);
avviaControlloAggiornamenti();
