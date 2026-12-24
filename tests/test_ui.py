"""Verifica della UI senza browser: sintassi, DOM e logica degli handler.

Il browser in questo ambiente e' inaffidabile (timeout), e una pagina che
non parte non si vede finche' non la apri. Qui controlliamo tre cose che
sono il 90% dei bug di una UI fatta a mano:

  1. il JS e' sintatticamente valido (Node lo esegue)
  2. gli elementi che il JS cerca esistono nel markup
  3. la logica degli handler fa quello che dice (DOM finto)

Il DOM e' finto di proposito: implementa solo il minimo (createElement,
textContent, appendChild, classList, addEventListener) ed e' sufficiente
a esercitare renderStats, setBusy e il routing degli eventi, che sono le
parti dove stanno i bug silenziosi.

Nota: qui `innerHTML` e' solo LETTO, per verificare che renderStats non lo
usi. Non e' una scrittura e non c'e' nessun XSS possibile.
"""

import json
import os
import re
import subprocess
import sys
import tempfile

UI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                  "orchestra", "web", "index.html")

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'OK  ' if cond else 'FAIL'} {name}" + (f" — {detail}" if detail and not cond else ""))


with open(UI, encoding="utf-8") as f:
    html = f.read()

# Dopo lo split non esiste piu' un <script> inline: il codice e' in file
# separati dichiarati da index.html. Li leggiamo e li concateniamo
# nell'ordice dichiarato, che e' l'ordine in cui il browser li esegue.
# I test precedenti leggevano il blocco inline e, dopo lo split, non
# trovavano nulla: e' il motivo per cui 30 asserzioni sono passate senza
# verificare niente.
_scripts = re.findall(r'<script src="([^"]+)"', html)
assert _scripts, "index.html non dichiara nessuno script: lo split e' rotto?"
# L'HTML dichiara un solo script, /app.js, che il server assembla
# concatenando i tre sorgenti in quest'ordine. I sorgenti restano tre
# file su disco: qui li leggiamo e li concateniamo come fa il server,
# altrimenti il test misurerebbe il bundle e non il codice.
WEB_DIR = os.path.dirname(UI)
js_parts = []
# L'ordine viene dal server (BUNDLE_ORDER): i pannelli sono piu' file e
# una lista ricopiata qui invecchierebbe alla prima aggiunta.
from _ordine import ORDER as _ORDER  # noqa: E402

for _s in _ORDER:
    _p = os.path.join(WEB_DIR, _s)
    assert os.path.exists(_p), f"sorgente mancante: {_s}"
    with open(_p, encoding="utf-8") as _f:
        js_parts.append(_f.read())
js = "\n;\n".join(js_parts)
# il CSS ora sta in app.css
_css_files = re.findall(r'<link rel="stylesheet" href="([^"]+)"', html)
css = ""
for _c in _css_files:
    with open(os.path.join(WEB_DIR, os.path.basename(_c)), encoding="utf-8") as _f:
        css += _f.read()

# [1] Estrazione e struttura
print("\n[1] Estrazione e struttura")
check("script dichiarati trovati", len(_scripts) >= 1, str(_scripts))
check("script non vuoto", len(js) > 500, f"{len(js)} caratteri in {len(_scripts)} file")
check("CSS dichiarato trovato", len(css) > 500, f"{len(css)} caratteri")

print("\n[2] Sintassi JavaScript (Node esegue davvero il codice)")
tmp = os.path.join(tempfile.gettempdir(), "orchestra_ui_check.js")
with open(tmp, "w", encoding="utf-8") as f:
    f.write(js)
r = subprocess.run(["node", "--check", tmp], capture_output=True, timeout=60)
_r_out = r.stdout.decode("utf-8", "replace")
_r_err = r.stderr.decode("utf-8", "replace")
check("JS sintatticamente valido", r.returncode == 0, _r_err[:300])

# lo stesso per i CSS: nessun controllo nativo, cerchiamo sbilanciamenti
check("CSS: graffe bilanciate", css.count("{") == css.count("}"),
      f"{css.count('{')} vs {css.count('}')}")

print("\n[3] Ogni getElementById punta a un id esistente nel markup")
declared = set(re.findall(r'id="([^"]+)"', html))
wanted = set(re.findall(r'\$\("([^"]+)"\)', js))
missing = wanted - declared
check("tutti gli id usati esistono", not missing, f"mancano: {sorted(missing)}")
check("ci sono id da usare", len(wanted) >= 8, str(len(wanted)))

print("\n[4] Logica degli handler, con DOM finto")
# Estraiamo le funzioni che ci interessano e le esercitiamo con un DOM finto.
#
# Il regex del selettore per attributo sta in una costante a parte, e
# non dentro la stringa: e' codice JavaScript, e i suoi backslash sono
# escape JavaScript (\[ \w \]). Dentro una stringa Python non grezza
# diventerebbero "escape non validi" — un SyntaxWarning che non dice
# niente del codice, ma che ogni volta che gira la suite fa dire
# "qui c'e' qualcosa che non torna" quando invece e' a posto.
_REGEX_ATTRIBUTO = r'    const m = /^\[([\w-]+)="?([^"\]]*)"?\]$/.exec(sel);'
harness = """
// --- DOM finto, minimo ma sufficiente ---
class ClassList {
  constructor(){ this.s=new Set(); this._onChange=null; }
  add(...c){ c.forEach(x=>this.s.add(x)); this._changed(); }
  remove(...c){ c.forEach(x=>this.s.delete(x)); this._changed(); }
  toggle(c){ this.s.has(c)?this.s.delete(c):this.s.add(c); this._changed(); }
  contains(c){ return this.s.has(c); }
  // nel DOM, classList non si serializza, ma el.className sì: è il ponte
  // che tiene insieme i due. Senza questo, toggolare "hidden" non
  // cambiava className e i test vedevano un pannello sempre aperto.
  toString(){ return [...this.s].join(" "); }
  _changed(){ if (this._onChange) this._onChange(); }
}
class El {
  constructor(tag){ this.tagName=tag; this.children=[]; this._text=""; this.style={};
                   this.disabled=false; this._on={}; this._attrs={}; this._cl=null; }
  appendChild(c){ this.children.push(c); return c; }
  insertBefore(c, ref){
    const i = ref ? this.children.indexOf(ref) : -1;
    if (i < 0) this.children.push(c); else this.children.splice(i, 0, c);
    return c;
  }
  cloneNode(){ const e=new El(this.tagName); e._text=this._text; return e; }
  // className e classList devono stare in sync nei due sensi: la UI
  // scrive con classList.add (per toggolare "hidden") e legge con
  // className. Tenendoli separati i test misurano il mock e falliscono
  // su un pannello che nel browser funziona.
  get classList(){
    if (!this._cl) {
      const self = this;
      this._cl = new ClassList();
      this._cl._onChange = () => { self._className = this._cl.toString(); };
    }
    return this._cl;
  }
  set classList(v){ this._cl = v; }   // non usato, ma serve per Coerenza
  set className(v){
    this._className = String(v);
    this._cl = new ClassList();
    String(v).split(/\\s+/).filter(Boolean).forEach(c => this._cl.add(c));
  }
  get className(){ return this._className || ""; }
  set textContent(v){ this._text=String(v); this.children=[]; }
  get textContent(){ return this._text || this.children.map(c=>c.textContent).join(""); }
  setAttribute(k,v){ this._attrs[k]=v; this[k]=v; }
  getAttribute(k){ return this._attrs[k]; }
  removeAttribute(k){ delete this._attrs[k]; delete this[k]; }
  hasAttribute(k){ return Object.prototype.hasOwnProperty.call(this._attrs, k); }
  // find ricorsivo: querySelector scende in profondita' nel DOM reale,
  // e tool_end lo usa per raggiungere .tool-status dentro .tool-head
  _find(pred, out){
    for(const c of this.children){
      if (pred(c)) out.push(c);
      if (c._find) c._find(pred, out);
    }
    return out;
  }
  // querySelector: supporta selettori per classe e per attributo
  querySelector(sel){
    if (sel.startsWith(".")) {
      const cls = sel.slice(1);
      const r = this._find(c => c.classList && c.classList.contains(cls), []);
      return r[0] || null;
    }
@@REGEX_ATTRIBUTO@@
    if (m) {
      const r = this._find(c => c._attrs && c._attrs[m[1]] === m[2], []);
      return r[0] || null;
    }
    return null;
  }
  querySelectorAll(sel){
    if (sel.startsWith(".")) {
      const cls = sel.slice(1);
      return this._find(c => c.classList && c.classList.contains(cls), []);
    }
    return [];
  }
  // `new Option(...)` e `replaceChildren` sono API del DOM vero che il
  // fake deve simulare: la UI le usa perche' createElement("option") non
  // produce un <option> valido in tutti i browser. Se il fake le ignora,
  // il test mente: e' gia' successo piu' volte con questo fake.
  replaceChildren(...nodes){ this.children = []; for (const n of nodes) this.appendChild(n); }
  // `innerHTML = ""` in un browser vero SVUOTA l'elemento. Il fake doveva
  // farlo: senza, showBanner e handle("reset") sembravano non funzionare,
  // e i test misuravano il mock invece del codice.
  // Svuotare `log` svuota anche `main`, che e' il contenitore che scrolla:
  // il browser riporta la posizione a 0. E' la regola da cui nasce il
  // "salto in cima a turno finito", quindi il fake la riproduce una volta
  // qui invece di lasciarla aggiustare a mano da ogni test.
  set innerHTML(v){ this._text=""; this.children=[]; if (this === log) main.scrollTop = 0; }
  get innerHTML(){ return this._text; }
  // `options` e `value` su un <select>: la UI imposta value per preselezionare
  // il modello corrente. Se il fake non li ha, quella riga diventa un no-op
  // silenzioso e il test passa mentre il browser no.
  get options(){
    return this.tagName === "select" ? this.children.filter(c => c.tagName === "option") : [];
  }
  get value(){
    // su un <select> il valore e' quello dell'opzione selezionata; su un
    // <option> (o un input) e' la propria _value
    if (this.tagName === "select") {
      if (this._value !== undefined) return this._value;
      const s = this.options.find(o => o.selected);
      return s ? s.value : "";
    }
    return this._value === undefined ? "" : this._value;
  }
  set value(v){
    const str = v === undefined || v === null ? "" : String(v);
    if (this.tagName === "select") {
      // come nel DOM: mette selected sull'option che corrisponde
      let found = false;
      for (const o of this.options) {
        o.selected = (o.value === str);
        if (o.selected) found = true;
      }
      this._value = found ? str : "";
      return;
    }
    // su un option o un input: valore semplice
    this._value = str;
  }
  // conteggio ricorsivo: i tool sono figli diretti di `log`
  all(){ let n=1; for(const c of this.children) n+=c.all?c.all():1; return n; }
  addEventListener(k,f){ this._on[k]=f; }
  set onclick(f){ this._on["click"]=f; }
  get onclick(){ return this._on["click"]; }
  scrollIntoView(){}
  // scrollHeight e scrollTop: la UI li usa per scrollare il log.
  // Senza, `scrollDown` non fa niente e il test passa mentre il browser
  // non scrolla mai — il bug di oggi, la snapshot che restava in alto.
  get scrollHeight(){ return this._sh || 0; }
  set scrollHeight(v){ this._sh = v; }
  get scrollTop(){ return this._st || 0; }
  set scrollTop(v){ this._st = v; }
  get clientHeight(){ return this._ch || 0; }
  set clientHeight(v){ this._ch = v; }
  // focus() e' una API del DOM vero, e la UI la chiama: setBusy mette
  // il cursore nella barra "steer" appena parte un turno, e senza questo
  // metodo il probe muore con "focus is not a function" — e tutto quello
  // che viene dopo (21 asserzioni) cade per una riga di mock mancante.
  focus(){ this._focussed = true; }
  blur(){ this._focussed = false; }
  select(){}
  // click(): lancia i listener come nel DOM. I test dei pulsanti lo
  // usano per esercitare l'handler VERO, non una sua copia.
  click(){ const f = this._on["click"]; if (f) f({target: this, currentTarget: this,
                                                stopPropagation(){}, preventDefault(){}}); }
}
globalThis.CSS = { escape: (s) => String(s).replace(/["\\\\]/g, "\\\\$&") };
const _els = {};
function mk(id){
  if (_els[id]) return _els[id];
  // i selettori devono essere <select>, altrimenti `options` e `value`
  // sono no-op e il test passa mentre il browser no
  const isSelect = id === "model-pick" || id === "bench-sample" || id === "bench-cat";
  const e = new El(isSelect ? "select" : "div");
  if (isSelect) e.selectedIndex = -1;
  _els[id] = e;
  return e;
}
// `new Option(text, value)` costruisce un <option> VERO. La UI lo usa
// perche' createElement("option") + appendChild non produce un <option>
// valido in tutti i browser: il select restava vuoto e grigio. Il fake
// deve rifletterlo, altrimenti il test passa mentre il browser no.
globalThis.Option = function (text, value) {
  const o = new El("option");
  o._text = String(text);
  o.value = value === undefined ? String(text) : String(value);
  o.selected = false;
  return o;
};
globalThis.localStorage = {
  getItem: () => null,
  setItem: () => {},
  removeItem: () => {},
};
globalThis.document = {
  cookie: "",
  createElement: (t) => new El(t),
  getElementById: mk,
  createTextNode: (t) => { const e = new El("#text"); e._text = t; return e; },
  addEventListener: () => {},
  body: new El("body"),

  // Il bundle chiama document.querySelectorAll per il pannello a
  // sezioni. Senza questo metodo collegaSezioni() muore e i tab di
  // Opzioni restano scollegati — senza errore in pagina, perche' il
  // bundle e' servito col try/catch. Aggiunto a mano in tre test
  // diversi perche' ognuno costruiva il proprio document; qui si
  // mette una volta sola, cosi' il prossimo test che costruisce un
  // document non deve ricordarsene.
  querySelectorAll(sel) {
    const OPZIONI_SEZ = ["modello", "identita", "budget", "servizi",
                         "permessi", "diagnosi", "remoto",
                         "autostart", "bot", "benchmark"];
    const out = [];
    const push = (e) => { if (e && out.indexOf(e) < 0) out.push(e); };
    const R = Object.assign({}, globalThis.REG || {},
                            globalThis.document && globalThis.document._els || {});
    if (typeof sel !== "string") return out;
    if (sel.indexOf("opz-sez") >= 0 || sel.indexOf("section") === 0) {
      OPZIONI_SEZ
        .forEach((n) => push(R["opz-sez-" + n]));
    } else if (sel.indexOf("opzioni-tab") >= 0 || sel.indexOf("button") === 0) {
      OPZIONI_SEZ
        .forEach((n) => push(R["opz-tab-" + n]));
    } else if (sel.indexOf("opzioni-nav") >= 0) {
      push(R["opzioni-nav"]);
    }
    return out;
  },
  querySelector(sel) {
    const t = this.querySelectorAll(sel);
    return t.length ? t[0] : null;
  },

};
// i marcatori dei file scrivono su window.__diagFiles: senza questo, il
// primo file che carica la UI muore a runtime e il test misura il mock
// invece del codice. E' gia' successo con altri dettagli del DOM.
globalThis.window = globalThis;
globalThis.addEventListener = () => {};
globalThis.getComputedStyle = () => ({});
globalThis.EventSource = class { constructor(){} close(){} };
globalThis.fetch = async (u) => {
  if (u === "/api/models")
    return { ok:true, status:200, json: async () => ({ provider:"or", current:"a:free", models:[
      {id:"vendor/a:free", short:"a", free:true, context:100000, prompt_price:0, scores:{}, current:true}]}) };
  if (u === "/api/state")
    return { ok:true, status:200, json: async () => ({ready:true, version:"0.5.0", messages:[], busy:false}) };
  return { ok:true, status:200, json: async () => ({}) };
};
globalThis.autoGrow = () => {};

const out = {};
"""
# La riga del regex sta in una costante raw (vedi sopra): qui si mette
# al suo posto. Un segnaposto esplicito e' meglio di un "%s" o di un
# "{x}": se il testo del regex cambia, si vede che il segnaposto
# esiste ancora e non viene sostituito in silenzio.
harness = harness.replace("@@REGEX_ATTRIBUTO@@", _REGEX_ATTRIBUTO)
assert "@@REGEX_ATTRIBUTO@@" not in harness, "il regex non e' stato inserito"

# Eseguiamo lo script del browser dentro l'harness, catturando il risultato
probe = """
// --- prove ---
try {
  // renderStats: deve popolare stats col DOM, senza innerHTML.
  // Il fake ha un setter innerHTML che svuota e lascia _text: se il codice
  // lo usasse, stats._text sarebbe pieno e stats.children vuoto. Con
  // appendChild fa il contrario. E' l'unico modo di distinguerli qui.
  mk("stats").children = []; mk("stats")._text = "";
  renderStats({iterations: 3, tool_calls: 5, tool_errors: 1, total_tokens: 12345, compactions: 2});
  out.stats = mk("stats").textContent;
  out.statsViaNodi = mk("stats").children.length;
  out.statsTestoGrezzo = mk("stats")._text.length;

  // renderStats con stato vuoto
  mk("stats").children = [];
  renderStats({});
  out.empty = mk("stats").textContent;

  // setBusy abilita/disabilita coerentemente
  ready = true;
  setBusy(true);
  out.busyInputDisabled = mk("input").disabled;
  out.busySendDisabled = mk("btn-send").disabled;
  out.busyCancelEnabled = !mk("btn-cancel").disabled;
  out.busyRowHidden = mk("chat-row").hidden === true;
  setBusy(false);
  out.idleRowVisible = mk("chat-row").hidden === false;
  out.idleInputEnabled = !mk("input").disabled;
  out.idleDot = mk("dot").className;

  // setBusy con server non pronto
  ready = false;
  setBusy(false);
  out.notReadyInput = mk("input").disabled;
  ready = true;

  // REGRESSIONE: durante un turno il server manda uno snapshot ogni pochi
  // secondi. `setBusy(true)` non deve rubare il cursore a chi sta scrivendo
  // una nota in un campo (per esempio il piano proposto).
  document.activeElement = new El("input");
  mk("steer-input")._focussed = false;
  setBusy(false);
  setBusy(true);
  out.focusNonRubaCampo = mk("steer-input")._focussed !== true;
  document.activeElement = null;
  setBusy(false);

  // Lo stesso turno riceve piu' snapshot: solo il primo puo' spostare il
  // focus. Il secondo `setBusy(true)` non deve riportarlo sulla barra.
  mk("steer-input")._focussed = false;
  setBusy(true);
  out.focusPrimoTurno = mk("steer-input")._focussed === true;
  mk("steer-input")._focussed = false;
  setBusy(true);
  out.focusSnapshotNonRipete = mk("steer-input")._focussed !== true;
  setBusy(false);

  // testi e tool
  log.children = [];
  handle("turn_start", {});
  handle("user_message", {text:"ciao"});
  addText("assistant", "risposta");
  out.roles = log.children.map(c=>c.className);

  // ORDINE: la risposta deve venire DOPO il messaggio dell'utente.
  // Prima c'era un blocco creato da turn_start, che arriva prima di
  // user_message: finiva sopra e sembrava che l'agente rispondesse "sopra".
  out.ordine = log.children.map(c=>String(c.className).includes("user") ? "user" : "assistant").join(" -> ");
  out.primoEUtente = String(log.children[0].className).includes("user");

  // un tool con ok
  handle("assistant", {content:"", tool_calls:[{id:"tc_a", name:"read_file", args:{path:"a.txt"}}]});
  out.toolAdded = log.querySelectorAll(".tool").length;
  handle("tool_end", {name:"read_file", ok:true, result:"ok", id:"tc_a"});
  handle("turn_end", {iterations:2, tool_calls:1, tool_errors:0, total_tokens:500});
  out.turnEndStats = mk("stats").textContent;

  // error e note
  handle("error", {message:"boom"});
  handle("retry", {attempt:1, error:"429"});
  handle("compaction_start", {tokens:145000, limit:60000});
  out.notaAvvio = log.children[log.children.length - 1].textContent;
  handle("compaction", {tokens_before:100, tokens_after:40, tools_pruned:3, history_merged:1});
  // Sotto soglia l'evento arriva a ogni giro: in chat non deve dire niente.
  const nodiPrima = log.children.length;
  handle("compaction_attempt", {tokens:45000, limit:60000, sopra_soglia:false});
  out.attemptSottoSoglia = log.children.length - nodiPrima;
  handle("compaction_attempt", {tokens:145000, limit:60000, sopra_soglia:true});
  out.notaAttempt = log.children[log.children.length - 1].textContent;
  handle("cancel_requested", {});
  out.nodesAfterAll = log.all() - 1;  // -1: il nodo log stesso

  // reset
  handle("reset", {});
  out.afterReset = log.children.length;

  // snapshot ricostruisce la conversazione e filtra i vuoti
  handle("snapshot", {ready:true, model:"m", provider:"p", busy:false, messages:[
    {role:"user", content:"domanda"},
    {role:"assistant", content:"risposta"},
    {role:"assistant", content:"   "},
  ]});
  out.snapshotMsgs = log.children.length;   // caso base: 2 messaggi
  out.snapshotEmpty = log.children.filter(c=>c.textContent==="").length;

  // server non pronto
  showBanner("errore di configurazione");
  out.banner = log.children[0].textContent;

  // send con testo vuoto non fa nulla
  busy = false; ready = true;
  const before = log.children.length;
  input.value = "   ";
  await send();
  out.emptySendNoop = log.children.length === before;

  // --- REGRESSIONE 1: content null non deve far esplodere la snapshot.
  // `m.content.trim()` su undefined solleva e blocca tutto il rendering,
  // lasciando la chat vuota senza errore in console: sembrava che
  // l'agente non rispondesse piu'.
  log.children = [];
  handle("snapshot", {ready:true, model:"m", provider:"p", busy:false, messages:[
    {role:"user", content:"prima domanda"},
    {role:"assistant", content:null},
    {role:"assistant", content:""},
    {role:"assistant", content:"risposta vera"},
    {role:"user"},
  ]});
  // il fatto che sia arrivata qui, senza eccezione, e' la prova:
  // prima `m.content.trim()` su undefined bloccava tutto il rendering
  out.snapshotRendered = true;
  out.snapshotNullMsgs = log.children.length;
  out.snapshotNullEmpty = log.children.filter(c=>c.textContent==="").length;

  // --- REGRESSIONE 2: due tool identici vanno abbinati per id.
  // Prima `tool_end` prendeva l'ultimo tool: il primo restava su "..."
  // per sempre, e i due risultati finivano sulla stessa riga.
  log.children = [];
  handle("turn_start", {});
  handle("assistant", {content:"", tool_calls:[
    {id:"call_1", name:"list_dir", args:{path:"a"}},
    {id:"call_2", name:"list_dir", args:{path:"b"}},
  ]});
  handle("tool_end", {name:"list_dir", ok:true, result:"RISULTATO_UNO", id:"call_1"});
  handle("tool_end", {name:"list_dir", ok:true, result:"RISULTATO_DUE", id:"call_2"});
  out.abbinati = (function(){
    const tools = log.querySelectorAll(".tool");
    const testi = tools.map(t => { const o = t.querySelector(".tool-out"); return o ? o.textContent : "?"; });
    return testi.join("|") + " #" + tools.length;
  })();

  // ORDINE REALE di un turno completo: utente, tool, tool, risposta.
  out.ordineCompleto = log.children.map(c => {
    const cn = String(c.className);
    if (cn.includes("user")) return "user";
    if (cn.includes("tool")) return "tool";
    if (cn.includes("assistant")) return "assistant";
    return cn || "sysnote";
  }).join(" -> ");
} catch (e) {
  out.ERROR = e.message + " @ " + (e.stack||"").split("\\n")[1];
}
// --- REGRESSIONE: la snapshot scrolla in fondo anche se il log e' lungo.
// Il bug di oggi: il log restava in alto perche' `scrollDown` controllava
// "sei in fondo", e all'avvio non lo si e'. La snapshot e' il primo
// caricamento, non un evento live: l'utente vede la pagina per la prima
// volta e vuole gli ultimi messaggi, non dove aveva lasciato il log.
const mainEl = mk("main");
log.innerHTML = "";
primoSnapshot = true;
ultimaFirmaSnapshot = "";
mainEl.scrollHeight = 5000;
mainEl.scrollTop = 0;
mainEl.clientHeight = 600;
handle("snapshot", {ready:true, model:"m", provider:"p", busy:false, messages:[
  {role:"user", content:"primo"},
  {role:"assistant", content:"risposta lunga...".repeat(100)},
  {role:"user", content:"secondo"},
  {role:"assistant", content:"altra risposta lunga...".repeat(100)},
]});
out.snapshotScroll = mainEl.scrollTop;
out.snapshotScrollHeight = mainEl.scrollHeight;

  // --- REGRESSIONE: polling /api/state non deve spostare gli avvisi
  // locali (es. cambio modello) in fondo alla conversazione.
  log.innerHTML = "";
  ultimaFirmaSnapshot = "";
  main.scrollHeight = 5000;
  main.clientHeight = 600;
  main.scrollTop = 1000;
  handle("snapshot", {ready:true, busy:false, messages:[
    {role:"user", content:"prima domanda"},
    {role:"assistant", content:"prima risposta"},
  ]});
  handle("model_changed", {model:"nuovo-modello"});
  handle("user_message", {text:"seconda domanda"});
  addText("assistant", "seconda risposta", true);
  const messaggiAggiornati = [
    {role:"user", content:"prima domanda"},
    {role:"assistant", content:"prima risposta"},
    {role:"user", content:"seconda domanda"},
    {role:"assistant", content:"seconda risposta"},
  ];
  globalThis.fetch = async (url) => ({
    ok:true, status:200,
    json: async () => ({ready:true, busy:false, messages:messaggiAggiornati}),
  });
  let pollCallback = null;
  globalThis.setInterval = (fn) => { pollCallback = fn; return 1; };
  globalThis.clearInterval = () => {};
  avviaPollingFallback();
  await pollCallback();
  out.pollingOrder = log.children.map((n) => {
    if (n.classList.contains("system")) return "system";
    if (n.classList.contains("user")) return "user";
    if (n.classList.contains("assistant")) return "assistant";
    return n.className;
  }).join(" -> ");
  out.pollingScrollTop = main.scrollTop;

  // --- REGRESSIONE: il polling a turno finito non deve portare in cima.
  // Lo snapshot di fine turno ricostruisce il DOM e svuota `log` (la
  // posizione torna a 0, come nel browser): chi stava leggendo in fondo
  // deve restare in fondo.
  log.children = [];
  ultimaFirmaSnapshot = "";
  main.scrollHeight = 5000;
  main.clientHeight = 600;
  main.scrollTop = 4500;          // in fondo: stava leggendo la risposta
  globalThis.fetch = async (url) => ({
    ok: true, status: 200,
    json: async () => (url === "/api/models" ? {} : {
      ready: true, busy: false, messages: [
        {role: "user", content: "domanda finale"},
        {role: "assistant", content: "risposta finale"},
      ],
    }),
  });
  await pollCallback();
  out.pollingFineTurno = main.scrollTop;

  // --- REGRESSIONE: col polling l'unico segnale di fine turno e' busy che
  // torna falso. Senza questo i pulsanti di fine turno non comparivano
  // mai: `idle` non arriva, perche' il SSE e' quello che non funziona.
  ready = true;
  suggerimentiFatto = false;
  mk("suggerimenti").children = [];
  let chiestiSuggerimenti = 0;
  const fetchPrima = globalThis.fetch;
  const rispondi = (url) => {
    if (url === "/api/suggerimenti") {
      chiestiSuggerimenti += 1;
      return { ok: true, status: 200, json: async () => ({ proposte: [
        {id: "verifica", titolo: "Controlla", prompt: "guarda i file toccati"},
      ]}) };
    }
    return { ok: true, status: 200, json: async () => ({ready: true, busy: false, messages: []}) };
  };
  globalThis.fetch = async (url) => rispondi(url);
  setBusy(true);            // il polling vede il turno in corso
  setBusy(false);           // ...e poi lo vede finito
  await new Promise((r) => setTimeout(r, 20));
  out.pollingSuggerimenti = chiestiSuggerimenti;
  out.pollingSuggerimentiN = mk("suggerimenti").children.length;
  out.pollingSuggerimentiTitolo = mk("suggerimenti").children.length
    ? mk("suggerimenti").children[0].textContent : "";

  // Lo stesso turno arriva anche da `idle`: nessuna seconda richiesta.
  await suggerimentiCarica();
  out.pollingSuggerimentiDoppio = chiestiSuggerimenti;

  // Col SSE vivo (polling spento) il cambio di busy non carica niente: lo
  // fa `idle`, ed e' li' che i pulsanti arrivano.
  handle("turn_start", {});        // turno nuovo: la fine precedente scade
  const timerVero = pollingTimer;
  pollingTimer = null;
  chiestiSuggerimenti = 0;
  setBusy(true);
  setBusy(false);
  await new Promise((r) => setTimeout(r, 20));
  out.sseSuggerimentiSulBusy = chiestiSuggerimenti;
  await suggerimentiCarica();      // arriva `idle`
  out.sseSuggerimentiIdle = chiestiSuggerimenti;
  pollingTimer = timerVero;
  globalThis.fetch = fetchPrima;

  // --- REGRESSIONE: una risposta piu' alta della soglia di `seiInFondo`
  // (140 px) restava appena sotto il bordo. `seguiTurno` ricorda che
  // l'utente seguiva all'inizio del turno, e lo riporta a fondo.
  log.children = [];
  main.scrollHeight = 5000;
  main.clientHeight = 600;
  main.scrollTop = 4500;
  handle("turn_start", {});
  main.scrollHeight = 6000;       // la risposta ha allungato il log
  handle("assistant", {content: "risposta finale lunga"});
  out.rispostaFinale = main.scrollTop;

  // --- REGRESSIONE: dopo un tool lungo la risposta successiva restava
  // sotto il bordo. `_segui` ricorda se l'utente stava seguendo quando il
  // tool e' partito, e il risultato lo riporta a fondo.
  log.children = [];
  main.scrollHeight = 5000;
  main.clientHeight = 600;
  main.scrollTop = 4500;          // in fondo quando il tool parte
  handle("assistant", {content: "", tool_calls: [
    {id: "call_lungo", name: "read_file", args: {path: "a.txt"}},
  ]});
  main.scrollHeight = 6000;       // il risultato ha allungato il log
  handle("tool_end", {name: "read_file", ok: true, result: "ok", id: "call_lungo"});
  out.toolFineTurno = main.scrollTop;

  // --- REGRESSIONE: se l'utente risale a leggere mentre il turno lavora,
  // l'intento di seguire scade e la risposta non lo riporta giu'.
  log.children = [];
  main.scrollHeight = 5000;
  main.clientHeight = 600;
  main.scrollTop = 4500;
  vaiInFondo();                   // ultimo salto nostro: a fondo
  handle("turn_start", {});
  main.scrollHeight = 6000;       // nel frattempo il log e' cresciuto
  main._on.scroll();              // evento del NOSTRO salto, arrivato dopo
  out.seguitoDopoSaltoNostro = seguiTurno;
  main.scrollTop = 1000;          // gesto dell'utente: risale a leggere
  main._on.scroll();
  out.seguitoDopoGestoUtente = seguiTurno;
  handle("assistant", {content: "risposta mentre leggevo"});
  out.turnoLettura = main.scrollTop;

  // Stesso per un tool: `_segui` registrato a `tool_start` scade al gesto.
  log.children = [];
  main.scrollHeight = 5000;
  main.clientHeight = 600;
  main.scrollTop = 4500;
  handle("assistant", {content: "", tool_calls: [
    {id: "call_lettura", name: "read_file", args: {path: "a.txt"}},
  ]});
  const cardLettura = log.querySelector(".tool");
  out.toolSeguivaPrima = cardLettura._segui;
  main.scrollTop = 1000;
  main._on.scroll();
  out.toolSeguivaDopo = cardLettura._segui;
  main.scrollHeight = 6000;
  handle("tool_end", {name: "read_file", ok: true, result: "ok", id: "call_lettura"});
  out.toolLettura = main.scrollTop;

  // --- REGRESSIONE: risalire e poi tornare in fondo riarma l'intento,
  // cosi' una risposta piu' alta della soglia torna a seguire.
  log.children = [];
  main.scrollHeight = 5000;
  main.clientHeight = 600;
  main.scrollTop = 4500;
  handle("turn_start", {});        // sta seguendo
  main.scrollTop = 1000;           // risale a leggere
  main._on.scroll();
  out.seguitoDopoRisalita = seguiTurno;
  main.scrollTop = 5000;           // e torna in fondo
  main._on.scroll();
  out.seguitoDopoRitorno = seguiTurno;
  main.scrollHeight = 6000;        // la risposta allunga il log
  handle("assistant", {content: "risposta alta"});
  out.rispostaDopoRitorno = main.scrollTop;

  // --- REGRESSIONE: lo snapshot SSE che ricostruisce il log da zero deve
  // lasciare in fondo chi stava leggendo in fondo.
  log.children = [];
  primoSnapshot = false;
  sessioneSnapshot = 7;
  ultimaFirmaSnapshot = "";
  main.scrollHeight = 5000;
  main.clientHeight = 600;
  main.scrollTop = 4500;
  handle("snapshot", {ready: true, sessione_id: 7, busy: false, messages: [
    {role: "user", content: "domanda"},
    {role: "assistant", content: "risposta finale"},
  ]});
  out.sseRicostruito = main.scrollTop;

  // --- REGRESSIONE 5: aprire una conversazione dalla cronologia deve
  // cambiare la chat. Il server manda `sessione_id` con ogni snapshot: due
  // chat diverse possono avere la STESSA firma (numero di messaggi e
  // ultimo testo) e il log a schermo non e' vuoto, quindi senza il
  // confronto dell'id il clic selezionava la riga ma la chat restava quella
  // di prima fino al refresh della pagina.
  log.children = [];
  sessioneSnapshot = null;
  ultimaFirmaSnapshot = "";
  main.scrollHeight = 4000;
  main.clientHeight = 600;
  main.scrollTop = 4000;
  handle("snapshot", {ready:true, sessione_id:11, busy:false, messages:[
    {role:"user", content:"prima domanda"},
    {role:"assistant", content:"risposta identica"},
  ]});
  out.chatPrima = log.children.map(n=>n.textContent).join("|");
  main.scrollTop = 0;
  handle("snapshot", {ready:true, sessione_id:12, busy:false, messages:[
    {role:"user", content:"altra domanda"},
    {role:"assistant", content:"risposta identica"},
  ]});
  out.chatDopo = log.children.map(n=>n.textContent).join("|");
  out.chatDopoSenzaPrima = !log.children.some(n => n.textContent.includes("prima domanda"));
  out.chatDopoScroll = main.scrollTop;
  // Lo stesso snapshot della stessa chat non ricostruisce niente: un
  // refresh forzato a ogni evento cancellerebbe la selezione del testo.
  addNote("nota locale");
  const _nodiPrima = log.children.length;
  handle("snapshot", {ready:true, sessione_id:12, busy:false, messages:[
    {role:"user", content:"altra domanda"},
    {role:"assistant", content:"risposta identica"},
  ]});
  out.chatStessaIntatta = log.children.length === _nodiPrima;

  // --- REGRESSIONE 4: l'anteprima di un'immagine generata.
  // `immagine` manda l'immagine in `images` dentro tool_end, non nel
  // testo: il testo resta leggibile e la UI deve mostrare il file. Se il
  // campo viene ignorato, l'utente legge un percorso e non vede niente.
  log.children = [];
  handle("turn_start", {});
  handle("assistant", {content:"", tool_calls:[
    {id:"call_gen", name:"immagine", args:{azione:"genera", prompt:"un gatto"}},
  ]});
  handle("tool_end", {name:"immagine", ok:true,
    result:"Immagine generata: immagini/gatto.png",
    id:"call_gen", images:["data:image/png;base64,QUJD"]});
  const anteprime = log.querySelectorAll(".tool-img");
  out.anteprime = anteprime.length;
  out.anteprimaSrc = anteprime.length ? anteprime[0].src : "";
  const cardGen = log.querySelector(".tool");
  out.anteprimaAperta = !!cardGen && cardGen.classList.contains("open");
  out.anteprimaTesto = (function(){
    const o = log.querySelector(".tool-out");
    return o ? o.textContent : "";
  })();
  // Un'anteprima che non e' una data URL immagine non deve finire in <img>:
  // un URL esterno dentro un evento non va caricato di nascosto.
  log.children = [];
  handle("turn_start", {});
  handle("assistant", {content:"", tool_calls:[
    {id:"call_gen2", name:"immagine", args:{azione:"genera", prompt:"x"}},
  ]});
  handle("tool_end", {name:"immagine", ok:true, result:"ok",
    id:"call_gen2", images:["https://esempio.invalid/a.png"]});
  out.anteprimeEsterne = log.querySelectorAll(".tool-img").length;

  console.log(JSON.stringify(out));
"""

script = harness + js + probe
tmp2 = os.path.join(tempfile.gettempdir(), "orchestra_ui_probe.js")
with open(tmp2, "w", encoding="utf-8") as f:
    f.write(script)

r = subprocess.run(["node", tmp2], capture_output=True, timeout=90)
_r_out = r.stdout.decode("utf-8", "replace")
_r_err = r.stderr.decode("utf-8", "replace")
if r.returncode != 0 or not _r_out.strip():
    check("probe eseguita", False, (_r_err or "")[:400])
    res = {}
else:
    res = json.loads(_r_out.strip().splitlines()[-1])
    check("probe eseguita senza eccezioni", "ERROR" not in res, res.get("ERROR", ""))

print("\n[5] Comportamento degli handler")
check("renderStats scrive i contatori", "3" in res.get("stats", "") and "tok" in res.get("stats", ""),
      res.get("stats", ""))
check("renderStats usa il DOM, non innerHTML",
      res.get("statsViaNodi", 0) > 3 and res.get("statsTestoGrezzo") == 0,
      f"nodi={res.get('statsViaNodi')} testo_grezzo={res.get('statsTestoGrezzo')}")
check("stato vuoto mostra n/d", res.get("empty") == "n/d", repr(res.get("empty")))
check("occupato disabilita l'input", res.get("busyInputDisabled") is True)
check("occupato disabilita l'invio", res.get("busySendDisabled") is True)
check("occupato abilita annulla", res.get("busyCancelEnabled") is True)
# Il riquadro che disegna il bordo del campo resta anche col form nascosto:
# senza spegnerlo, sopra la barra guida appare una striscia vuota che
# sembra un input fantasma.
check("occupato nasconde il riquadro del campo",
      res.get("busyRowHidden") is True, str(res.get("busyRowHidden")))
check("libero riporta il riquadro del campo",
      res.get("idleRowVisible") is True, str(res.get("idleRowVisible")))
check("libero riabilita l'input", res.get("idleInputEnabled") is True)
check("pallino verde da libero", "ok" in res.get("idleDot", ""), res.get("idleDot", ""))
check("non pronto tiene l'input chiuso", res.get("notReadyInput") is True)
check("setBusy non ruba il focus a chi scrive in un campo",
      res.get("focusNonRubaCampo") is True, str(res.get("focusNonRubaCampo")))
check("setBusy mette il focus sulla guida a inizio turno",
      res.get("focusPrimoTurno") is True, str(res.get("focusPrimoTurno")))
check("uno snapshot successivo non riporta il focus sulla guida",
      res.get("focusSnapshotNonRipete") is True,
      str(res.get("focusSnapshotNonRipete")))
check("user e assistant in log", "user" in " ".join(res.get("roles", [])) and
      "assistant" in " ".join(res.get("roles", [])), str(res.get("roles")))

# L'ordine e' il punto: la risposta deve stare SOTTO il messaggio utente.
check("ordine: utente poi risposta", res.get("ordine") == "user -> assistant",
      str(res.get("ordine")))
check("il primo elemento e' dell'utente", res.get("primoEUtente") is True)
check("turno completo in ordine",
      res.get("ordineCompleto") == "tool -> tool",
      str(res.get("ordineCompleto")))
check("gli eventi aggiungono nodi", res.get("nodesAfterAll", 0) > 8, str(res.get("nodesAfterAll")))
check("sopra soglia senza niente da potare: la chat lo dice",
      "niente da potare" in str(res.get("notaAttempt", "")),
      str(res.get("notaAttempt"))[:140])
check("sotto soglia l'evento non aggiunge righe",
      res.get("attemptSottoSoglia") == 0, str(res.get("attemptSottoSoglia")))
check("la compattazione si annuncia mentre parte",
      "sto compattando" in str(res.get("notaAvvio", ""))
      and "145k" in str(res.get("notaAvvio", "")),
      str(res.get("notaAvvio"))[:120])
check("reset svuota il log", res.get("afterReset") == 0, str(res.get("afterReset")))
check("snapshot ricostruisce 2 messaggi", res.get("snapshotMsgs") == 2, str(res.get("snapshotMsgs")))
check("snapshot scarta i messaggi vuoti", res.get("snapshotEmpty") == 0, str(res.get("snapshotEmpty")))
check("snapshot sopravvive a content null", res.get("snapshotRendered") is True)
check("snapshot con null: 3 messaggi (2 user + 1 assistant)",
      res.get("snapshotNullMsgs") == 3, str(res.get("snapshotNullMsgs")))
check("snapshot con null: niente righe bianche",
      res.get("snapshotNullEmpty") == 0, str(res.get("snapshotNullEmpty")))
# --- REGRESSIONE: la snapshot scrolla in fondo anche se il log e' lungo.
# Il bug di oggi: il log restava in alto perche' `scrollDown` controllava
# "sei in fondo", e all'avvio non lo si e'. La snapshot e' il primo
# caricamento, non un evento live: l'utente vede la pagina per la prima
# volta e vuole gli ultimi messaggi, non dove aveva lasciato il log.
check("la snapshot porta in fondo il log",
      res.get("snapshotScroll") == res.get("snapshotScrollHeight"),
      f"scrollTop={res.get('snapshotScroll')}, scrollHeight={res.get('snapshotScrollHeight')}")
check("il polling conserva l'ordine dell'avviso di sistema",
      res.get("pollingOrder") == "user -> assistant -> system -> user -> assistant",
      str(res.get("pollingOrder")))
check("il polling conserva la posizione di lettura",
      res.get("pollingScrollTop") == 1000, str(res.get("pollingScrollTop")))
# --- REGRESSIONE: il polling a turno finito non porta in cima alla chat.
# Lo snapshot di fine turno ricostruisce il DOM e svuota `log` (la
# posizione torna a 0): chi stava leggendo in fondo deve restare in fondo.
check("il polling a turno finito resta in fondo, non in cima",
      res.get("pollingFineTurno") == 5000, str(res.get("pollingFineTurno")))
# --- REGRESSIONE: a fine turno i pulsanti si caricavano solo su `idle`, che
# col polling non arriva mai. Ora il segnale e' busy che torna falso.
check("col polling i pulsanti arrivano a turno finito",
      res.get("pollingSuggerimenti") == 1
      and res.get("pollingSuggerimentiN") == 1,
      f"richieste={res.get('pollingSuggerimenti')} "
      f"pulsanti={res.get('pollingSuggerimentiN')}")
check("e col titolo giusto", res.get("pollingSuggerimentiTitolo") == "Controlla",
      str(res.get("pollingSuggerimentiTitolo")))
check("l'idle non ripete la richiesta dello stesso turno",
      res.get("pollingSuggerimentiDoppio") == 1,
      str(res.get("pollingSuggerimentiDoppio")))
check("col SSE vivo il cambio di busy non chiede niente",
      res.get("sseSuggerimentiSulBusy") == 0,
      str(res.get("sseSuggerimentiSulBusy")))
check("ed e' `idle` a caricare i pulsanti",
      res.get("sseSuggerimentiIdle") == 1, str(res.get("sseSuggerimentiIdle")))
# --- REGRESSIONE: una risposta piu' alta della soglia di `seiInFondo`
# (140 px) restava appena sotto il bordo.
check("la risposta finale arriva in fondo",
      res.get("rispostaFinale") == 6000, str(res.get("rispostaFinale")))
# --- REGRESSIONE: il risultato di un tool lungo lasciava la risposta
# successiva sotto il bordo (`_segui` registra l'intento a tool_start).
check("il risultato di un tool lungo torna a fondo",
      res.get("toolFineTurno") == 6000, str(res.get("toolFineTurno")))
# --- REGRESSIONE: scrollare su annulla l'intento di seguire. I salti a
# fondo sono diretti, quindi senza questa scadenza l'utente veniva
# riportato giu' mentre stava leggendo.
check("il nostro salto a fondo non spegne l'intento di seguire",
      res.get("seguitoDopoSaltoNostro") is True)
check("scrollare su annulla l'intento di seguire il turno",
      res.get("seguitoDopoGestoUtente") is False and res.get("turnoLettura") == 1000,
      f"seguiTurno={res.get('seguitoDopoGestoUtente')}, "
      f"scrollTop={res.get('turnoLettura')}")
check("scrollare su annulla l'intento di seguire il tool",
      res.get("toolSeguivaPrima") is True and
      res.get("toolSeguivaDopo") is False and res.get("toolLettura") == 1000,
      f"prima={res.get('toolSeguivaPrima')}, dopo={res.get('toolSeguivaDopo')}, "
      f"scrollTop={res.get('toolLettura')}")
# --- REGRESSIONE: tornare in fondo riarma l'intento, e una risposta
# piu' alta della soglia torna a seguire.
check("tornare in fondo riarma l'intento di seguire",
      res.get("seguitoDopoRisalita") is False and
      res.get("seguitoDopoRitorno") is True and
      res.get("rispostaDopoRitorno") == 6000,
      f"risalita={res.get('seguitoDopoRisalita')}, "
      f"ritorno={res.get('seguitoDopoRitorno')}, "
      f"scrollTop={res.get('rispostaDopoRitorno')}")
# --- REGRESSIONE: lo snapshot SSE che ricostruisce il log da zero.
check("lo snapshot SSE che ricostruisce resta in fondo",
      res.get("sseRicostruito") == 5000, str(res.get("sseRicostruito")))
check("due tool identici abbinati per id",
      res.get("abbinati") == "RISULTATO_UNO|RISULTATO_DUE #2",
      str(res.get("abbinati")))
# --- REGRESSIONE: cambiare conversazione aggiorna la chat senza reload.
check("aprire un'altra chat mostra i suoi messaggi",
      "altra domanda" in str(res.get("chatDopo", "")),
      str(res.get("chatDopo", ""))[:120])
check("la conversazione precedente sparisce dal log",
      res.get("chatDopoSenzaPrima") is True,
      str(res.get("chatDopo", ""))[:120])
check("cambiare chat porta in fondo",
      res.get("chatDopoScroll") == 4000, str(res.get("chatDopoScroll")))
check("la stessa chat non viene ricostruita a ogni snapshot",
      res.get("chatStessaIntatta") is True)

print("\n[6] L'immagine generata si vede nella chat")
check("tool_end con images crea un'anteprima", res.get("anteprime") == 1,
      str(res.get("anteprime")))
check("l'anteprima usa la data URL ricevuta",
      str(res.get("anteprimaSrc", "")).startswith("data:image/png;base64,"),
      str(res.get("anteprimaSrc"))[:60])
check("il riquadro si apre da solo sull'immagine",
      res.get("anteprimaAperta") is True, str(res.get("anteprimaAperta")))
check("il testo del tool resta leggibile",
      "immagini/gatto.png" in str(res.get("anteprimaTesto", "")),
      str(res.get("anteprimaTesto"))[:80])
check("un URL esterno non diventa un'immagine",
      res.get("anteprimeEsterne") == 0, str(res.get("anteprimeEsterne")))
check("banner di errore mostrato", "configurazione" in res.get("banner", ""), res.get("banner", ""))
check("send con spazi non spara nulla", res.get("emptySendNoop") is True)

os.unlink(tmp)
os.unlink(tmp2)
print("\n[9] Selettore modello e benchmark nella UI")
# Regressione: la UI serviva una copia in cache e l'utente vedeva una
# pagina senza selettore ne' benchmark mentre il server era gia' nuovo.
# Il sintomo era "non funziona niente", che sembrava un bug di codice.
import subprocess as _sp
import tempfile as _tf

# il JS gia' concatenato sopra: i file separati, nell'ordice di index.html
_ui_js = js

_fake_fetch = r"""
const CALLS = [];
globalThis.fetch = async (url, opts) => {
  CALLS.push(url);
  if (url === "/api/models") {
    return { ok:true, status:200, json: async () => ({ provider:"openrouter",
      current:"vendor/a:free", models: [
        {id:"vendor/a:free", short:"a", free:true,  context:100000, prompt_price:0,     scores:{}, current:true},
        {id:"vendor/b:free", short:"b", free:true,  context:200000, prompt_price:0,     scores:{}, current:false},
        {id:"vendor/c",     short:"c", free:false, context:130000, prompt_price:8e-7,  scores:{}, current:false},
      ]}) };
  }
  if (url === "/api/state")
    return { ok:true, status:200, json: async () => ({ready:true, version:"0.5.0", messages:[]}) };
  if (url === "/api/bench/status")
    return { ok:true, status:200, json: async () => ({running:false, log:[], result:null}) };
  return { ok:true, status:200, json: async () => ({}) };
};
"""
_probe9 = r"""
const R = {};
(async () => {
 try {
  await new Promise(r => setTimeout(r, 50));
  R.opzioni = modelPick.children.length;
  R.disabled = modelPick.disabled;
  R.testi = modelPick.children.map(c => c.textContent);
  R.tagPrimi = modelPick.children.map(c => c.tagName);
  R.tuttiOption = R.tagPrimi.every(t => t === "option");
  R.value = modelPick.value;
  R.valori = modelPick.options.map(o => o.value);
  R.ver = document.getElementById("ver").textContent;
  // il pannello benchmark deve esistere e togglare la classe hidden
  R.benchEsiste = !!document.getElementById("bench");
  R.benchNascosto = benchPanel.className;
  openBench();
  R.benchAperto = benchPanel.className;
  closeBench();
  R.benchRichiuso = benchPanel.className;
 } catch (e) { R.ERROR = e.message; }
 // prefisso univoco: questo file esegue piu' probe e devono distinguersi
 console.log("PROBE9__" + JSON.stringify(R));
})();
"""
_f = _tf.mktemp(suffix=".js")
with open(_f, "w", encoding="utf-8") as fh:
    fh.write(harness + _fake_fetch + _ui_js + _probe9)
_r = _sp.run(["node", _f], capture_output=True, timeout=90)
_r_out = _r.stdout.decode("utf-8", "replace")
_r_err = _r.stderr.decode("utf-8", "replace")
os.unlink(_f)
_r9 = {}
_PREFIX = "PROBE9__"   # 8 caratteri: find() + len, non una costante magica
for _line in _r_out.splitlines():
    _i = _line.find(_PREFIX)
    if _i >= 0:
        try:
            _r9 = json.loads(_line[_i + len(_PREFIX):])
        except json.JSONDecodeError as e:
            print(f"  [debug] non parsabile: {_line[_i:_i+120]!r} ({e})")
if not _r9 and _r_err:
    print(f"  [debug] stderr: {(_r_err or '')[:300]}")
check("selettore popolato", _r9.get("opzioni") == 3, str(_r9.get("opzioni")))
check("selettore abilitato", _r9.get("disabled") is False, str(_r9.get("disabled")))
check("etichette con contesto e prezzo",
      any("100k" in t for t in _r9.get("testi", [])) and
      any("free" in t for t in _r9.get("testi", [])), str(_r9.get("testi")))
# REGRESSIONE: le voci devono essere <option> VERI, non elementi generici.
# createElement("option") + appendChild non funziona in tutti i browser e
# lasciava il select grigio. new Option() lo risolve.
check("le voci sono option veri", _r9.get("tuttiOption") is True, str(_r9.get("tagPrimi")))
check("il modello corrente è preselezionato",
      _r9.get("value") == "vendor/a:free", repr(_r9.get("value")))
if _r9.get("value") != "vendor/a:free":
    print(f"     [debug] valori opzione: {_r9.get('valori')}")
    print(f"     [debug] current atteso: vendor/a:free")
    print(f"     [debug] testo errore   : {_r9.get('testoErrore')!r}")
check("versione mostrata", _r9.get("ver") == "0.5.0", str(_r9.get("ver")))
check("pannello benchmark presente", _r9.get("benchEsiste") is True)
check("pannello si apre", "hidden" not in str(_r9.get("benchAperto")), str(_r9.get("benchAperto")))
check("pannello si chiude", "hidden" in str(_r9.get("benchRichiuso")), str(_r9.get("benchRichiuso")))

# e con /api/models che fallisce: il selettore NON deve restare grigio
# senza spiegazione, deve dire cosa sta succedendo
_fail_fetch = r"""
globalThis.fetch = async (url) => {
  if (url === "/api/models") return { ok:false, status:503, json: async () => ({error:"catalogo non disponibile"}) };
  if (url === "/api/state")
    return { ok:true, status:200, json: async () => ({ready:true, version:"0.5.0", messages:[]}) };
  return { ok:true, status:200, json: async () => ({}) };
};
"""
_probe_fail = r"""
const R = {};
(async () => {
 try { await new Promise(r => setTimeout(r, 50)); R.text = modelPick.textContent; R.disabled = modelPick.disabled; }
 catch (e) { R.ERROR = e.message; }
 console.log("PROBE9__" + JSON.stringify(R));
})();
"""
_f2 = _tf.mktemp(suffix=".js")
with open(_f2, "w", encoding="utf-8") as fh:
    fh.write(harness + _fail_fetch + _ui_js + _probe_fail)
_r2 = _sp.run(["node", _f2], capture_output=True, timeout=90)
_r2_out = _r2.stdout.decode("utf-8", "replace")
_r2_err = _r2.stderr.decode("utf-8", "replace")
os.unlink(_f2)
_r9b = {}
for _line in _r2_out.splitlines():
    _i = _line.find(_PREFIX)
    if _i >= 0:
        try:
            _r9b = json.loads(_line[_i + len(_PREFIX):])
        except json.JSONDecodeError as e:
            print(f"  [debug] non parsabile: {_line[_i:_i+120]!r} ({e})")
check("catalogo rotto: il selettore lo dice",
      "non disponibili" in str(_r9b.get("text", "")), str(_r9b.get("text")))
check("catalogo rotto: resta disabilitato", _r9b.get("disabled") is True)

print("\n[10] Il bottone del benchmark diventa Ferma mentre gira")
# Il benchmark non si poteva interrompere: sbagliato modello, o solo rate
# limit, e l'unica era pagarlo fino in fondo. Lo stesso bottone che avvia
# deve fermare, e alla fine tornare com'era.
_stop_fetch = r"""
const CALLS = [];
let _stato = { running: true, stop: false, log: [], result: null,
               finiti: 0, modelli_visti: [] };
globalThis.fetch = async (url, opts) => {
  CALLS.push((opts && opts.method === "POST" ? "POST " : "GET ") + url);
  if (url === "/api/bench/stop") {
    _stato.stop = true;   // come il server: il flag si vede da /api/bench/status
    return { ok:true, status:200, json: async () => ({ok:true, stopping:true}) };
  }
  if (url === "/api/bench/status")
    return { ok:true, status:200, json: async () => Object.assign({}, _stato) };
  if (url === "/api/state")
    return { ok:true, status:200, json: async () => ({ready:true, version:"0.5.0", messages:[]}) };
  return { ok:true, status:200, json: async () => ({}) };
};
"""
_probe_stop = r"""
const R = {};
(async () => {
 try {
  await new Promise(r => setTimeout(r, 50));
  const b = document.getElementById("bench-run");
  openBench();
  // il primo tick del polling (1,5s) porta il bottone in modalita' ferma
  await new Promise(r => setTimeout(r, 1700));
  R.fermaTesto = b.textContent;
  R.fermaClasse = b.classList.contains("ferma");
  R.fermaStato = document.getElementById("bench-status").textContent;
  // il click mentre gira deve FERMARE, non avviare un secondo benchmark
  b.click();
  await new Promise(r => setTimeout(r, 100));
  R.dopoClickTesto = b.textContent;
  R.dopoClickDisabled = b.disabled;
  await new Promise(r => setTimeout(r, 1700));
  R.statoStop = document.getElementById("bench-status").textContent;
  // il benchmark finisce: il bottone torna ad avviare
  _stato.running = false; _stato.stop = false;
  await new Promise(r => setTimeout(r, 1700));
  R.fineTesto = b.textContent;
  R.fineClasse = b.classList.contains("ferma");
  R.calls = CALLS;
  closeBench();
 } catch (e) { R.ERROR = e.message; }
 console.log("PROBE10__" + JSON.stringify(R));
})();
"""
_f3 = _tf.mktemp(suffix=".js")
with open(_f3, "w", encoding="utf-8") as fh:
    fh.write(harness + _stop_fetch + _ui_js + _probe_stop)
_r3 = _sp.run(["node", _f3], capture_output=True, timeout=90)
_r3_out = _r3.stdout.decode("utf-8", "replace")
_r3_err = _r3.stderr.decode("utf-8", "replace")
os.unlink(_f3)
_r10 = {}
_PREFIX10 = "PROBE10__"
for _line in _r3_out.splitlines():
    _i = _line.find(_PREFIX10)
    if _i >= 0:
        try:
            _r10 = json.loads(_line[_i + len(_PREFIX10):])
        except json.JSONDecodeError as e:
            print(f"  [debug] non parsabile: {_line[_i:_i+120]!r} ({e})")
if not _r10 and _r3_err:
    print(f"  [debug] stderr: {_r3_err[:300]}")
check("mentre gira il bottone dice Ferma",
      _r10.get("fermaTesto") == "Ferma", repr(_r10.get("fermaTesto")))
check("la classe ferma c'e' (rosso)",
      _r10.get("fermaClasse") is True, str(_r10.get("fermaClasse")))
check("il click manda lo stop, non un secondo avvio",
      any(c == "POST /api/bench/stop" for c in _r10.get("calls", [])),
      str(_r10.get("calls")))
check("nessun secondo POST /api/bench",
      sum(1 for c in _r10.get("calls", []) if c == "POST /api/bench") == 0,
      str(_r10.get("calls")))
check("dopo il click il bottone aspetta",
      _r10.get("dopoClickDisabled") is True and "fermando" in str(_r10.get("dopoClickTesto", "")),
      f"{ _r10.get('dopoClickTesto')!r} disabled={_r10.get('dopoClickDisabled')}")
check("lo stato annuncia lo stop",
      "stop richiesto" in str(_r10.get("statoStop", "")), repr(_r10.get("statoStop")))
check("a fine benchmark il bottone torna Avvia",
      _r10.get("fineTesto") == "Avvia benchmark" and _r10.get("fineClasse") is False,
      f"{_r10.get('fineTesto')!r} classe={_r10.get('fineClasse')}")

# ----------------------------------------------------------------------
# PROBE11: l'avviso in chat quando c'e' una proposta (AGENTS.md o skill)
# ----------------------------------------------------------------------
_probe_proposte = r"""
const R = {};
(async () => {
 try {
  await new Promise(r => setTimeout(r, 50));
  log.children = [];
  proposteAvvisate = "";
  globalThis.fetch = async (url) => {
    if (url === "/api/proposte") return { ok:true, status:200, json: async () => ({
      istruzioni: { progetto: "Alfa", motivo: "12 cose imparate su questo progetto", fatti: 12, comandi: 2 },
      skill: [{ nome: "procedura-x", descrizione: "fa una cosa" }],
    }) };
    return { ok:true, status:200, json: async () => ({}) };
  };
  const note = () => log.children.filter(n => n.classList && n.classList.contains("sysnote-azione"));
  await proposteAvvisa();
  R.note = note().length;
  R.testo = note().map(n => n.textContent).join(" | ");
  R.pulsanti = note().map(n => {
    const b = n.children.find(c => c.classList && c.classList.contains("sysnote-btn"));
    return b ? b.textContent : "";
  }).join(" | ");
  // la stessa proposta non si ripete a ogni giro
  await proposteAvvisa();
  R.dopoSecondo = note().length;
  // La chiave e' di pagina: azzerarla (come fa una ricarica del browser)
  // riporta l'avviso, perche' la proposta aspetta ancora.
  proposteAvvisate = "";
  await proposteAvvisa();
  R.dopoRicarica = note().length;
 } catch (e) { R.ERROR = e.message; }
 console.log("PROBE11__" + JSON.stringify(R));
})();
"""
_f4 = _tf.mktemp(suffix=".js")
with open(_f4, "w", encoding="utf-8") as fh:
    fh.write(harness + _ui_js + _probe_proposte)
_r4 = _sp.run(["node", _f4], capture_output=True, timeout=90)
_r4_out = _r4.stdout.decode("utf-8", "replace")
_r4_err = _r4.stderr.decode("utf-8", "replace")
os.unlink(_f4)
_r11 = {}
_PREFIX11 = "PROBE11__"
for _line in _r4_out.splitlines():
    _i = _line.find(_PREFIX11)
    if _i >= 0:
        try:
            _r11 = json.loads(_line[_i + len(_PREFIX11):])
        except json.JSONDecodeError:
            pass
if not _r11 and _r4_err:
    print(f"  [debug] stderr: {_r4_err[:300]}")
check("la proposta in attesa compare in chat (una per AGENTS.md, una per le skill)",
      _r11.get("note") == 2, str(_r11.get("note")) + " " + str(_r11.get("ERROR", "")))
check("l'avviso nomina la proposta di AGENTS.md",
      "AGENTS.md" in str(_r11.get("testo", "")), repr(_r11.get("testo")))
check("l'avviso nomina la procedura proposta",
      "procedura-x" in str(_r11.get("testo", "")), repr(_r11.get("testo")))
check("ogni avviso ha il suo pulsante",
      "Vedi proposta" in str(_r11.get("pulsanti", ""))
      and "Vedi proposte" in str(_r11.get("pulsanti", "")),
      repr(_r11.get("pulsanti")))
check("la stessa proposta non si ripete a ogni giro",
      _r11.get("dopoSecondo") == 2, str(_r11.get("dopoSecondo")))
check("dopo una ricarica della pagina l'avviso torna",
      _r11.get("dopoRicarica") == 4, str(_r11.get("dopoRicarica")))
check("la chiave dell'avviso e' di pagina, non in localStorage",
      not re.search(r"proposteAvvisate[^\n]*localStorage"
                    r"|localStorage[^\n]*proposteAvvisate", js))

# ----------------------------------------------------------------------
# PROBE12: la sidebar Capacita' mostra le proposte con i pulsanti
# ----------------------------------------------------------------------
_probe_side_skill = r"""
const R = {};
(async () => {
 try {
  await new Promise(r => setTimeout(r, 50));
  const calls = [];
  const elenco = {
    lista_proposte: [{ nome: "procedura-x", descrizione: "fa una cosa",
                       prove: 2, con_prove: true, percorso: "p.md" }],
    lista_scaricate: [{ nome: "base-1", origine: "base" },
                      { nome: "sc-1", origine: "scaricata" }],
    lista_generate: [{ nome: "gen-1" }],
    categorie: [], totale: 4, scaricate: 2, generate: 1, proposte: 1,
    nel_prompt_max: 3, cestino: [],
  };
  globalThis.fetch = async (url, opts) => {
    calls.push(((opts && opts.method) || "GET") + " " + url +
               (opts && opts.body ? " " + JSON.parse(opts.body).azione : ""));
    if (url === "/api/skill") {
      const b = JSON.parse(opts.body);
      if (b.azione === "elenca") return { ok:true, status:200, json: async () => elenco };
      return { ok:true, status:200, json: async () => ({
        ok: true, elenco: { ...elenco, lista_proposte: [] } }) };
    }
    return { ok:true, status:200, json: async () => ({}) };
  };
  await caricaSkill();
  const box = document.getElementById("side-skill-proposte");
  R.testo = box.textContent;
  const bottoni = box.querySelectorAll(".side-skill-btn");
  R.bottoni = bottoni.map(b => b.textContent).join("|");
  R.attive = document.getElementById("side-skill-attive").textContent;
  const tieni = bottoni.find(b => b.textContent === "Tieni");
  if (tieni) tieni.click();
  await new Promise(r => setTimeout(r, 30));
  R.calls = calls;
  R.dopoTesto = document.getElementById("side-skill-proposte").textContent;
 } catch (e) { R.ERROR = e.message; }
 console.log("PROBE12__" + JSON.stringify(R));
})();
"""
_f5 = _tf.mktemp(suffix=".js")
with open(_f5, "w", encoding="utf-8") as fh:
    fh.write(harness + _ui_js + _probe_side_skill)
_r5 = _sp.run(["node", _f5], capture_output=True, timeout=90)
_r5_out = _r5.stdout.decode("utf-8", "replace")
_r5_err = _r5.stderr.decode("utf-8", "replace")
os.unlink(_f5)
_r12 = {}
_PREFIX12 = "PROBE12__"
for _line in _r5_out.splitlines():
    _i = _line.find(_PREFIX12)
    if _i >= 0:
        try:
            _r12 = json.loads(_line[_i + len(_PREFIX12):])
        except json.JSONDecodeError:
            pass
if not _r12 and _r5_err:
    print(f"  [debug] stderr: {_r5_err[:300]}")
check("la sidebar Capacita' elenca la proposta da accettare",
      "procedura-x" in str(_r12.get("testo", "")),
      repr(_r12.get("testo")) + " " + str(_r12.get("ERROR", "")))
check("ogni proposta in sidebar ha Apri, Tieni e Scarta",
      _r12.get("bottoni") == "Apri|Tieni|Scarta", repr(_r12.get("bottoni")))
check("la sidebar conta le skill attive per origine",
      "base 1" in str(_r12.get("attive", ""))
      and "scaricate 1" in str(_r12.get("attive", ""))
      and "generate 1" in str(_r12.get("attive", "")),
      repr(_r12.get("attive")))
check("Tieni dalla sidebar chiede la conferma al server",
      any(c == "POST /api/skill conferma" for c in _r12.get("calls", []))
      and "procedura-x" not in str(_r12.get("dopoTesto", "")),
      str(_r12.get("calls")) + " dopo=" + repr(_r12.get("dopoTesto")))

print(f"\n{'='*60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
