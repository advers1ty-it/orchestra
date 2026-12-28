(function(){window.__diagFiles=window.__diagFiles||[];if(window.__diagFiles.indexOf("panels-api")<0)window.__diagFiles.push("panels-api");var e=document.getElementById("diag-files");if(e){e.textContent=((e.textContent?e.textContent+" ":"")+"panels-api");}})();
// Sezione Opzioni → API esterna.
//
// Il token delle API di integrazione si genera qui e si vede una volta
// sola: la risposta di /api/api-token/genera e' l'unico posto in cui il
// valore esce dal server. Dopo si legge solo "configurato" e l'indizio.

function caricaApiToken() {
  const stato = document.getElementById("api-token-stato");
  const genera = document.getElementById("api-token-genera");
  const elimina = document.getElementById("api-token-elimina");
  if (!stato) return;
  fetch("/api/api-token").then((r) => r.json()).then((d) => {
    if (d.configurato) {
      stato.textContent = "Token configurato (" + (d.indizio || "") + "): le API rispondono.";
      if (genera) genera.textContent = "Rigenera token";
      if (elimina) elimina.classList.remove("hidden");
    } else {
      stato.textContent = "Nessun token: le API rispondono 503.";
      if (genera) genera.textContent = "Genera token";
      if (elimina) elimina.classList.add("hidden");
    }
  }).catch(() => { stato.textContent = "Impossibile leggere lo stato."; });
}

(function wireApiToken() {
  const genera = document.getElementById("api-token-genera");
  const elimina = document.getElementById("api-token-elimina");
  const copia = document.getElementById("api-token-copia");
  const riquadro = document.getElementById("api-token-riquadro");
  const valore = document.getElementById("api-token-valore");
  const stato = document.getElementById("api-token-stato");
  if (genera) genera.addEventListener("click", async () => {
    if (genera.textContent.indexOf("Rigenera") >= 0
        && !confirm("Rigenerare il token? Il precedente smette di funzionare subito.")) return;
    try {
      const r = await fetch("/api/api-token/genera", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"});
      const j = await r.json();
      if (!j.ok) { if (stato) stato.textContent = "Errore: " + (j.error || ""); return; }
      if (valore) valore.textContent = j.token;
      if (riquadro) riquadro.classList.remove("hidden");
      caricaApiToken();
    } catch (e) { if (stato) stato.textContent = "Errore di rete."; }
  });
  if (elimina) elimina.addEventListener("click", async () => {
    if (!confirm("Eliminare il token? Le API smettono di rispondere finche' non ne generi un altro.")) return;
    try {
      await fetch("/api/api-token/elimina", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"});
    } catch (e) {}
    if (riquadro) riquadro.classList.add("hidden");
    if (valore) valore.textContent = "";
    caricaApiToken();
  });
  if (copia) copia.addEventListener("click", () => {
    const t = (valore && valore.textContent) || "";
    if (!t) return;
    navigator.clipboard.writeText(t);
    copia.textContent = "copiato";
    setTimeout(() => { copia.textContent = "Copia"; }, 1200);
  });
})();
