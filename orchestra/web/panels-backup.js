(function(){window.__diagFiles=window.__diagFiles||[];if(window.__diagFiles.indexOf("panels-backup")<0)window.__diagFiles.push("panels-backup");var e=document.getElementById("diag-files");if(e){e.textContent=((e.textContent?e.textContent+" ":"")+"panels-backup");}})();
// Backup: appartiene all'installazione, non a un'identità. Il ripristino chiede
// conferma e dice dove scrive, perché sovrascrive dati esistenti.

function backupNumero(n) {
  n = Number(n) || 0;
  if (n < 1024) return n + " B";
  if (n < 1024 * 1024) return Math.round(n / 1024) + " KB";
  return (n / (1024 * 1024)).toFixed(1) + " MB";
}

function backupQuando(secondi) {
  if (!secondi) return "";
  try {
    const d = new Date(Number(secondi) * 1000);
    return d.toLocaleString("it-IT", { dateStyle: "short", timeStyle: "short" });
  } catch (e) {
    return "";
  }
}

function backupEsito(testo) {
  const box = $("backup-esito");
  if (box) box.textContent = testo || "";
}

function backupChiavi() {
  const c = $("backup-chiavi");
  return c ? !!c.checked : true;
}

function backupTestoUltimo(u) {
  if (!u) return "";
  if (u.ok === false) {
    return "Ultimo ripristino non riuscito: " + (u.errore || "errore")
      + (u.quando ? " (" + String(u.quando).replace("T", " ") + ")" : "");
  }
  let t = "Ultimo ripristino: " + (u.ripristinati || 0) + " file ripristinati in "
    + (u.profilo || u.dati || "installazione corrente") + ".";
  if (u.chiavi) t += " Ripristinate anche le chiavi.";
  if (u.sicurezza) t += " Stato precedente salvato in " + u.sicurezza + ".";
  if (u.quando) t += " (" + String(u.quando).replace("T", " ") + ")";
  return t;
}

function backupUltimo(u) {
  const box = $("backup-ultimo-ripristino");
  if (box) box.textContent = backupTestoUltimo(u);
}

function backupScarica(percorso) {
  if (!percorso) return;
  window.location.href = "/api/backup/scarica?archivio=" + encodeURIComponent(percorso);
}

function backupMostraDownload(esiti) {
  const box = $("backup-scarica-ultimo");
  if (!box) return;
  box.innerHTML = "";
  for (const e of esiti || []) {
    if (!e || e.esito === "errore" || !e.percorso) continue;
    const b = document.createElement("button");
    b.type = "button";
    b.className = "ghost";
    const nome = e.nome || String(e.percorso).split(/[\\/]/).pop();
    b.textContent = "Scarica " + nome + " (" + backupNumero(e.byte) + ")";
    b.onclick = () => backupScarica(e.percorso);
    box.appendChild(b);
  }
}

function backupPopolaProfili(installazioni) {
  const sel = $("backup-carica-profilo");
  if (!sel) return;
  const scelto = sel.value;
  sel.innerHTML = "";
  for (const v of installazioni) {
    const opt = document.createElement("option");
    opt.value = v.dati;
    opt.textContent = (v.percorso || v.dati)
      + (v.corrente ? " (questa installazione)" : "");
    sel.appendChild(opt);
  }
  if (scelto && installazioni.some((v) => v.dati === scelto)) {
    sel.value = scelto;
  } else {
    const qui = installazioni.find((v) => v.corrente);
    if (qui) sel.value = qui.dati;
  }
}

async function caricaBackup() {
  const elenco = $("backup-elenco");
  const archiviBox = $("backup-archivi");
  if (!elenco || !archiviBox) return;
  elenco.textContent = "Carico…";
  let d = {};
  try {
    const r = await fetch("/api/backup");
    d = await r.json();
  } catch (e) {
    elenco.textContent = "Impossibile leggere l'elenco.";
    return;
  }
  if (d.error) {
    elenco.textContent = "Errore: " + d.error;
    return;
  }
  elenco.innerHTML = "";
  const corrente = d.corrente || "";
  const installazioni = d.installazioni || [];
  backupUltimo(d.ultimo_ripristino);
  backupPopolaProfili(installazioni);
  const notaCarica = $("backup-carica-limite");
  if (notaCarica && d.max_caricamento_mb) {
    notaCarica.textContent = "File .zip fino a " + d.max_caricamento_mb
      + " MB. L'archivio viene controllato prima di essere aggiunto.";
  }
  if (!installazioni.length) {
    elenco.textContent = "Nessuna installazione trovata.";
    return;
  }
  for (const v of installazioni) {
    const riga = document.createElement("div");
    riga.className = "backup-riga";

    const testa = document.createElement("div");
    testa.className = "backup-testa";
    const nome = document.createElement("b");
    nome.textContent = v.percorso || "(percorso non registrato)";
    testa.appendChild(nome);
    if (v.corrente) {
      const qui = document.createElement("span");
      qui.className = "backup-qui";
      qui.textContent = "questa installazione";
      testa.appendChild(qui);
    }
    riga.appendChild(testa);

    const dettaglio = document.createElement("div");
    dettaglio.className = "small dim";
    const pezzi = [];
    pezzi.push((v.file || 0) + " file");
    pezzi.push(backupNumero(v.byte));
    if (v.versione) pezzi.push("versione " + v.versione);
    if (v.modificato) pezzi.push("ultimo uso " + backupQuando(v.modificato));
    dettaglio.textContent = pezzi.join(" · ");
    riga.appendChild(dettaglio);

    const dati = document.createElement("div");
    dati.className = "small dim backup-dati";
    dati.textContent = "dati: " + v.dati + (v.id ? " (" + v.id + ")" : "");
    riga.appendChild(dati);

    const barra = document.createElement("div");
    barra.className = "backup-barra";
    const salva = document.createElement("button");
    salva.className = "ghost";
    salva.textContent = "Salva questa";
    salva.onclick = () => backupCrea(v.dati, salva);
    barra.appendChild(salva);
    riga.appendChild(barra);

    elenco.appendChild(riga);
  }

  // Gli archivi: quelli gia' presenti nelle cartelle `backup`, dal piu' recente.
  archiviBox.innerHTML = "";
  const archivi = d.archivi || [];
  if (!archivi.length) {
    const vuoto = document.createElement("p");
    vuoto.className = "small dim";
    vuoto.textContent = "Nessun archivio: salva un'installazione, carica uno zip "
                      + "o copialo in una cartella backup.";
    archiviBox.appendChild(vuoto);
    return;
  }
  for (const a of archivi) {
    const riga = document.createElement("div");
    riga.className = "backup-riga";

    const testa = document.createElement("div");
    testa.className = "backup-testa";
    const nome = document.createElement("b");
    nome.textContent = a.nome;
    testa.appendChild(nome);
    if (a.rotto) {
      const rotto = document.createElement("span");
      rotto.className = "backup-qui";
      rotto.textContent = "illeggibile";
      testa.appendChild(rotto);
    }
    riga.appendChild(testa);

    const dettaglio = document.createElement("div");
    dettaglio.className = "small dim";
    const pezzi = [];
    if (a.versione) pezzi.push("versione " + a.versione);
    if (a.creato) pezzi.push("creato " + a.creato.replace("T", " "));
    pezzi.push(backupNumero(a.byte));
    if (a.con_chiavi) pezzi.push("con chiavi");
    dettaglio.textContent = pezzi.join(" · ");
    riga.appendChild(dettaglio);

    if (a.profilo) {
      const prof = document.createElement("div");
      prof.className = "small dim backup-dati";
      prof.textContent = "per: " + a.profilo;
      riga.appendChild(prof);
    }

    const barra = document.createElement("div");
    barra.className = "backup-barra";
    if (!a.rotto) {
      const scarica = document.createElement("button");
      scarica.className = "ghost";
      scarica.textContent = "Scarica";
      scarica.onclick = () => backupScarica(a.percorso);
      barra.appendChild(scarica);
      const ripristina = document.createElement("button");
      ripristina.className = "ghost";
      ripristina.textContent = "Ripristina";
      const inUso = !!corrente && a.dati === corrente;
      ripristina.onclick = () => backupRipristina(a, ripristina, inUso);
      barra.appendChild(ripristina);
    }
    riga.appendChild(barra);

    archiviBox.appendChild(riga);
  }
}

async function backupCrea(profilo, bottone) {
  if (bottone) bottone.disabled = true;
  backupMostraDownload([]);
  backupEsito("Salvataggio in corso…");
  try {
    const r = await fetch("/api/backup/crea", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profilo: profilo || "", con_chiavi: backupChiavi() }),
    });
    const d = await r.json();
    if (d.error) {
      backupEsito("Errore: " + d.error);
      return;
    }
    const e = (d.esiti || [])[0] || {};
    if (e.esito === "errore") {
      backupEsito("Errore: " + (e.errore || "non riuscito"));
      return;
    }
    backupEsito("Salvato in " + e.percorso + " (" + backupNumero(e.byte) + ").");
    backupMostraDownload([e]);
    await caricaBackup();
  } catch (e) {
    backupEsito("Errore di rete: " + e);
  } finally {
    if (bottone) bottone.disabled = false;
  }
}

async function backupTutte(bottone) {
  if (bottone) bottone.disabled = true;
  backupMostraDownload([]);
  backupEsito("Salvataggio di tutte le installazioni…");
  try {
    const r = await fetch("/api/backup/crea", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tutte: true, con_chiavi: backupChiavi() }),
    });
    const d = await r.json();
    if (d.error) {
      backupEsito("Errore: " + d.error);
      return;
    }
    const esiti = d.esiti || [];
    const ok = esiti.filter((e) => e.esito === "ok").length;
    const male = esiti.filter((e) => e.esito !== "ok");
    let testo = ok + " installazioni salvate.";
    if (male.length) {
      testo += " Non riuscite: " +
        male.map((e) => (e.profilo || e.dati) + " (" + (e.errore || "") + ")").join(", ");
    }
    backupEsito(testo);
    backupMostraDownload(esiti);
    await caricaBackup();
  } catch (e) {
    backupEsito("Errore di rete: " + e);
  } finally {
    if (bottone) bottone.disabled = false;
  }
}

async function backupCarica(bottone) {
  const input = $("backup-carica-file");
  const sel = $("backup-carica-profilo");
  const file = input && input.files && input.files[0];
  if (!file) {
    backupEsito("Scegli prima un file .zip da caricare.");
    return;
  }
  if (!/\.zip$/i.test(file.name || "")) {
    backupEsito("Il file deve essere un archivio .zip.");
    return;
  }
  if (bottone) bottone.disabled = true;
  backupEsito("Caricamento di " + file.name + " in corso…");
  try {
    const q = new URLSearchParams();
    q.set("profilo", sel ? sel.value : "");
    q.set("nome", file.name || "backup.zip");
    const r = await fetch("/api/backup/carica?" + q.toString(), {
      method: "POST",
      headers: { "Content-Type": "application/zip" },
      body: file,
    });
    const d = await r.json();
    if (d.error) {
      backupEsito("Errore: " + d.error);
      return;
    }
    const a = d.archivio || {};
    backupEsito("Caricato " + (a.nome || file.name) + " (" + backupNumero(a.byte)
      + "). Ora premi «Ripristina».");
    if (input) input.value = "";
    await caricaBackup();
  } catch (e) {
    backupEsito("Errore di rete: " + e);
  } finally {
    if (bottone) bottone.disabled = false;
  }
}

async function backupAttendiRiavvio() {
  // Il ripristino dell'istanza in uso si applica mentre il server riparte:
  // si aspetta che risponda di nuovo, poi si rilegge l'esito.
  for (let i = 0; i < 60; i++) {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    try {
      const r = await fetch("/api/backup", { cache: "no-store" });
      if (!r.ok) continue;
      const d = await r.json();
      if (!d || !d.ok) continue;
      await caricaBackup();
      backupEsito(d.ultimo_ripristino
        ? backupTestoUltimo(d.ultimo_ripristino)
        : "Orchestra è ripartita.");
      return;
    } catch (e) {
      // il server e' ancora chiuso per il riavvio: si riprova
    }
  }
  backupEsito("Orchestra non ha risposto entro un minuto: ricarica la pagina fra poco.");
}

async function backupRipristina(archivio, bottone, inUso) {
  const dove = archivio.profilo || archivio.dati || "l'installazione corrente";
  const conferma = window.confirm(
    "Ripristinare " + archivio.nome + "?\n\n" +
    "I dati di " + dove + " vengono sostituiti da quelli dell'archivio.\n" +
    "Prima di toccare, Orchestra salva lo stato attuale nella cartella backup." +
    (inUso ? "\n\nE' l'installazione in uso: dopo il ripristino Orchestra si riavvierà da sola." : ""));
  if (!conferma) return;
  if (bottone) bottone.disabled = true;
  backupEsito("Ripristino in corso…");
  try {
    const r = await fetch("/api/backup/ripristina", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        archivio: archivio.percorso,
        profilo: archivio.dati || "",
        con_chiavi: backupChiavi(),
      }),
    });
    const d = await r.json();
    if (d.error) {
      backupEsito("Errore: " + d.error);
      return;
    }
    if (d.riavvio) {
      backupEsito("Ripristino programmato: Orchestra si sta riavviando…");
      await backupAttendiRiavvio();
      return;
    }
    let testo = d.ripristinati + " file ripristinati in " + (d.profilo || d.dati) + ".";
    if (d.chiavi) testo += " Ripristinate anche le chiavi.";
    if (d.sicurezza) testo += " Stato precedente salvato in " + d.sicurezza + ".";
    testo += " Riavvia Orchestra per leggere i dati nuovi.";
    backupEsito(testo);
    await caricaBackup();
  } catch (e) {
    backupEsito("Errore di rete: " + e);
  } finally {
    if (bottone) bottone.disabled = false;
  }
}

(function collegaBackup() {
  const aggiorna = $("backup-aggiorna");
  if (aggiorna) on(aggiorna, "click", caricaBackup);
  const tutte = $("backup-tutte");
  if (tutte) on(tutte, "click", () => backupTutte(tutte));
  const carica = $("backup-carica");
  if (carica) on(carica, "click", () => backupCarica(carica));
})();
