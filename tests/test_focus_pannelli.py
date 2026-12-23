"""Il ritorno del focus dai pannelli veri, non solo dal gestore isolato.

Ogni pannello passa il proprio pulsante ad apriFocusModale. Se un handler
smette di farlo, il pannello si apre ancora e Tab funziona, ma alla
chiusura il focus torna al controllo sbagliato. Qui si cliccano i
pulsanti del bundle reale e si chiude il pannello vero.

I caricamenti dati sono sostituiti da no-op: il test misura il focus, non
le API o il rendering. Il DOM e' finto, come negli altri test frontend.
"""

import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "orchestra", "web")
with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
    HTML = f.read()
sys.path.insert(0, os.path.join(ROOT, "tests"))

from _ordine import ORDER  # noqa: E402

PASS, FAIL = [], []

# chiave, etichetta, id del pulsante, id del pannello, funzione che chiude
PANNELLI = [
    ("opzioni", "Opzioni", "btn-opzioni", "opzioni", "chiudiOpzioni"),
    ("progetti", "Progetti", "side-progetti-gestisci", "progetti-modal",
     "chiudiProgetti"),
    ("capacita", "Capacità", "side-cap", "capacita", "chiudiCapacita"),
    ("benchmark", "Benchmark", "btn-benchmark", "bench", "closeBench"),
    ("permessi", "Permessi", "btn-permessi", "permessi", "chiudiPermessi"),
    ("diff", "Diff", "btn-diff", "diff-modal", "chiudiDiff"),
    ("mcp-aggiungi", "conferma MCP da Aggiungi", "mcp-add", "mcp-conferma",
     "mcpConfermaChiudi"),
]

SCENARI = "\n".join(
    f'  await provaPannello("{chiave}", "{id_pulsante}", {chiudi});'
    for chiave, _, id_pulsante, _, chiudi in PANNELLI
)



def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'OK  ' if cond else 'FAIL'} {name}"
          + (f" — {detail}" if detail and not cond else ""))


js_parts = []
for sorgente in ORDER:
    with open(os.path.join(WEB, sorgente), encoding="utf-8") as f:
        js_parts.append(f.read())
bundle = "\n;\n".join(js_parts)

HARNESS = r"""
class El {
  constructor(tag){
    this.tagName = String(tag || "div").toUpperCase();
    this.children = [];
    this.className = "";
    this.style = {};
    this.hidden = false;
    this.disabled = false;
    this._text = "";
    this._on = {};
    this._attrs = {};
    this._cls = new Set();
    this.parentElement = null;
  }
  closest(sel){ return sel === "button" && this.tagName === "BUTTON" ? this : null; }
  appendChild(c){ this.children.push(c); return c; }
  replaceChildren(...c){ this.children = c; }
  set textContent(v){ this._text = v == null ? "" : String(v); this.children = []; }
  get textContent(){ return this._text; }
  addEventListener(k, f){ (this._on[k] = this._on[k] || []).push(f); }
  focus(){ globalThis.document.activeElement = this; }
  getClientRects(){ return this.hidden ? [] : [{}]; }
  get classList(){
    return {
      add: (...c) => c.forEach(x => this._cls.add(x)),
      remove: (...c) => c.forEach(x => this._cls.delete(x)),
      contains: (c) => this._cls.has(c),
      toggle: (c, forza) => {
        const on = forza === undefined ? !this._cls.has(c) : !!forza;
        if (on) this._cls.add(c); else this._cls.delete(c);
        return on;
      },
    };
  }
  setAttribute(k, v){ this._attrs[k] = String(v); }
  getAttribute(k){ return this._attrs[k] === undefined ? null : this._attrs[k]; }
  hasAttribute(k){ return Object.prototype.hasOwnProperty.call(this._attrs, k); }
  querySelectorAll(){ return []; }
  querySelector(){ return null; }
}

const _els = {};
function mk(id){
  if (!_els[id]) _els[id] = new El("div");
  return _els[id];
}
globalThis.window = {addEventListener(){}};
globalThis.document = {
  body: new El("body"),
  activeElement: null,
  _on: {},
  getElementById: mk,
  createElement: (tag) => new El(tag),
  addEventListener(k, f){ (this._on[k] = this._on[k] || []).push(f); },
  querySelector(){ return null; },
  querySelectorAll(){ return []; },
};
globalThis.document.activeElement = globalThis.document.body;
globalThis.localStorage = {getItem: () => null, setItem(){}, removeItem(){}};
globalThis.fetch = async () => ({ok: true, json: async () => ({})});
globalThis.EventSource = class { constructor(){ this.readyState = 0; } addEventListener(){} close(){} };
globalThis.Option = function(t, v){ const o = new El("option"); o.textContent = t; o.value = v; return o; };
"""

PROBE = r"""
const out = {};
function verifica(nome, cond){
  out[nome] = cond ? true : ("attivo: " + (document.activeElement && document.activeElement.id));
}
function click(el){
  const ev = {
    target: el, currentTarget: el,
    preventDefault(){}, stopPropagation(){},
  };
  return Promise.all((el._on.click || []).map(fn => fn(ev)));
}
try {
  // I caricamenti non servono al focus e trascinerebbero dentro il test
  // tutto il rendering dei pannelli.
  caricaDiff = () => {};
  caricaOpzioni = () => {};
  ricaricaMemoria = () => {};
  caricaProgetti = () => {};
  mostraCapTab = () => {};
  caricaSkill = () => {};
  pollBench = () => {};
  caricaRouting = () => {};

  const esca = new El("button");
  esca.id = "fuori";
  document.activeElement = esca;

  // I pulsanti del menu Strumenti: nel browser il menu si chiude al click
  // sulla voce (main.js), quindi il pulsante non e' piu' visibile e
  // chiudiFocusModale non puo' ridargli il focus: va al fallback, che e'
  // l'input della chat. Il DOM finto riproduce quel comportamento: il
  // parentElement del pulsante e' il menu, e il click sulla voce chiude
  // il menu con lo stesso listener del bundle.
  const PULSANTI_MENU = ["btn-opzioni", "btn-benchmark", "btn-permessi", "btn-council"];
  function clickMenu(el){
    const menu = mk("menu-strumenti");
    const ev = { target: el, currentTarget: menu, preventDefault(){}, stopPropagation(){} };
    return (menu._on.click || []).map(fn => fn(ev));
  }
  function preparaPulsante(id){
    const p = mk(id);
    p.id = id;
    p.tagName = "BUTTON";
    if (PULSANTI_MENU.includes(id)) {
      p.parentElement = mk("menu-strumenti");
      mk("menu-strumenti").hidden = false;   // il menu e' aperto quando lo si sceglie
    }
    return p;
  }
  function focusAtteso(pulsante, idPulsante){
    // Con il menu chiuso il pulsante non e' visibile: resta il fallback.
    return idPulsante && PULSANTI_MENU.includes(idPulsante) ? mk("input") : pulsante;
  }
  async function provaPulsante(nome, pulsante, chiudi, idPulsante){
    pulsante.tagName = "BUTTON";
    document.activeElement = esca;
    await click(pulsante);
    const cima = modaliFocus[modaliFocus.length - 1];
    verifica("opener:" + nome, !!cima && cima.opener === pulsante);
    if (idPulsante && PULSANTI_MENU.includes(idPulsante)) clickMenu(pulsante);
    chiudi();
    verifica(nome, document.activeElement === focusAtteso(pulsante, idPulsante));
  }
  async function provaPannello(nome, idPulsante, chiudi){
    await provaPulsante(nome, preparaPulsante(idPulsante), chiudi, idPulsante);
  }

  // MCP: il preset richiede la conferma e il pulsante Aggiungi deve
  // diventare l'apertore del modale.
  mcpPresets = [{id: "potente", nome: "Server potente", richiede_conferma: true, campi: []}];
  mk("mcp-preset").value = "potente";
__SCENARI__

  // Due pannelli dello stesso menu, aperti uno dopo l'altro senza
  // chiudere il primo: il secondo deve chiudere il primo (niente due
  // overlay sovrapposti) e alla chiusura il focus torna al pulsante del
  // secondo, non dentro il primo.
  async function provaSovrapposizione(nome, idPulsante1, idPannello1,
                                      idPulsante2, idPannello2, chiudiSecondo) {
    const p1 = preparaPulsante(idPulsante1);
    const p2 = preparaPulsante(idPulsante2);
    document.activeElement = esca;
    await click(p1);
    if (PULSANTI_MENU.includes(idPulsante1)) clickMenu(p1);
    if (PULSANTI_MENU.includes(idPulsante2)) mk("menu-strumenti").hidden = false;
    await click(p2);
    if (PULSANTI_MENU.includes(idPulsante2)) clickMenu(p2);
    verifica("sovrapposti:" + nome,
             mk(idPannello1).classList.contains("hidden")
             && !mk(idPannello2).classList.contains("hidden"));
    chiudiSecondo();
    verifica("focus:" + nome, document.activeElement === focusAtteso(p2, idPulsante2));
  }
  await provaSovrapposizione("bench>permessi", "btn-benchmark", "bench",
                             "btn-permessi", "permessi", chiudiPermessi);
  await provaSovrapposizione("permessi>bench", "btn-permessi", "permessi",
                             "btn-benchmark", "bench", closeBench);
  // Un pannello aperto da un altro menu (Capacita', dalla barra laterale)
  // si chiude allo stesso modo: la chiusura vale per tutti gli overlay,
  // non solo per quelli del menu Strumenti.
  await provaSovrapposizione("capacita>permessi", "side-cap", "capacita",
                             "btn-permessi", "permessi", chiudiPermessi);
  await provaSovrapposizione("permessi>capacita", "btn-permessi", "permessi",
                             "side-cap", "capacita", chiudiCapacita);

  // I dialog che BLOCCANO il turno non sono pannelli: chiudiAltriPannelli
  // non li tocca. Si apre #domanda (ask_user) e poi Benchmark: la
  // domanda resta aperta e intatta, Benchmark si vede, e chiudendo
  // Benchmark il focus torna dentro la domanda (e' ancora il modale in
  // cima), non al pulsante.
  mostraDomanda({id: "d1", testo: "Che faccio?", opzioni: []});
  const domandaEl = mk("domanda");
  verifica("domanda: aperta prima di benchmark",
           !domandaEl.classList.contains("hidden"));
  const pb = preparaPulsante("btn-benchmark");
  document.activeElement = esca;
  await click(pb);
  clickMenu(pb);
  verifica("domanda: resta aperta dopo benchmark",
           !domandaEl.classList.contains("hidden"));
  verifica("domanda: benchmark visibile",
           !mk("bench").classList.contains("hidden"));
  closeBench();
  verifica("domanda: ancora aperta dopo la chiusura di benchmark",
           !domandaEl.classList.contains("hidden"));
  verifica("domanda: il focus torna dentro il dialog",
           document.activeElement === domandaEl);
  verifica("domanda: il dialog non e' stato toccato",
           domandaAttiva === "d1");
  nascondiDomanda();

  // Lo stesso modale si apre dalla riga Connetti, costruita a runtime.
  const riga = mcpRiga({id: "s1", name: "Server uno", preset: "potente", connected: false});
  const azioni = riga.children.find(c => c.className === "goal-meta");
  const connetti = azioni.children[0];
  connetti.id = "mcp-connetti";
  await provaPulsante("mcp-connetti", connetti, mcpConfermaChiudi);
} catch (e) {
  out.ERROR = String(e && e.stack ? e.stack : e);
}
console.log("@@OUT@@" + JSON.stringify(out));
"""

tmp = os.path.join(tempfile.gettempdir(), "orchestra_focus_pannelli_probe.js")
with open(tmp, "w", encoding="utf-8") as f:
    f.write(HARNESS + "\n" + bundle + "\n" + PROBE.replace("__SCENARI__", SCENARI))

try:
    r = subprocess.run(["node", tmp], capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
except FileNotFoundError:
    print("  node non e' installato: la prova col DOM finto salta")
    r = None

if r is not None:
    m = re.search(r"@@OUT@@(\{.*\})", r.stdout or "")
    if not m:
        check("il probe ha girato", False,
              "FILE=" + tmp + " :: " + ((r.stderr or "") + (r.stdout or ""))[:600])
    else:
        out = json.loads(m.group(1))
        check("node esce senza errori", r.returncode == 0,
              ((r.stderr or "") + (r.stdout or ""))[:300])
        check("il probe non e' crashato", "ERROR" not in out,
              out.get("ERROR", "")[:300])
        # I pulsanti dentro il menu Strumenti: nel browser il menu si
        # chiude al click sulla voce, quindi il pulsante non e' piu'
        # visibile e il focus va al fallback (l'input della chat).
        NEL_MENU = ("opzioni", "benchmark", "permessi")
        for chiave, etichetta, _, _, _ in PANNELLI:
            check(f"{etichetta}: il pannello registra il proprio pulsante come opener",
                  out.get("opener:" + chiave) is True,
                  str(out.get("opener:" + chiave)))
            if chiave in NEL_MENU:
                check(f"{etichetta}: chiuso con il menu chiuso, il focus va all'input",
                      out.get(chiave) is True, out.get(chiave, ""))
            else:
                check(f"{etichetta} torna al proprio pulsante",
                      out.get(chiave) is True, out.get(chiave, ""))
        for nome in ("bench>permessi", "permessi>bench",
                     "capacita>permessi", "permessi>capacita"):
            check(f"{nome}: il secondo pannello chiude il primo",
                  out.get("sovrapposti:" + nome) is True,
                  str(out.get("sovrapposti:" + nome)))
            check(f"{nome}: alla chiusura il focus va all'atteso "
                  "(pulsante se visibile, altrimenti l'input)",
                  out.get("focus:" + nome) is True,
                  str(out.get("focus:" + nome)))
        # L'esclusione di #domanda (ask_user) da chiudiAltriPannelli.
        check("#domanda resta aperto quando si apre Benchmark",
              out.get("domanda: resta aperta dopo benchmark") is True,
              str(out.get("domanda: resta aperta dopo benchmark")))
        check("Benchmark si vede con #domanda aperto",
              out.get("domanda: benchmark visibile") is True,
              str(out.get("domanda: benchmark visibile")))
        check("chiudendo Benchmark #domanda e' ancora aperto",
              out.get("domanda: ancora aperta dopo la chiusura di benchmark")
              is True,
              str(out.get("domanda: ancora aperta dopo la chiusura di benchmark")))
        check("chiudendo Benchmark il focus torna dentro #domanda",
              out.get("domanda: il focus torna dentro il dialog") is True,
              str(out.get("domanda: il focus torna dentro il dialog")))
        check("#domanda non e' stato toccato",
              out.get("domanda: il dialog non e' stato toccato") is True,
              str(out.get("domanda: il dialog non e' stato toccato")))
        check("conferma MCP da Connetti torna al proprio pulsante",
              out.get("mcp-connetti") is True, out.get("mcp-connetti", ""))

mancanti = []
for _, etichetta, id_pulsante, id_pannello, _ in PANNELLI:
    if not re.search(r'<button\b[^>]*\bid="' + re.escape(id_pulsante) + r'"', HTML):
        mancanti.append(f"{etichetta}: pulsante {id_pulsante}")
    if not re.search(r'\bid="' + re.escape(id_pannello) + r'"', HTML):
        mancanti.append(f"{etichetta}: pannello {id_pannello}")
check("pulsanti e pannelli esistono nel markup", not mancanti,
      "; ".join(mancanti[:5]))

if r is None or r.returncode == 0:
    try:
        os.remove(tmp)
    except OSError:
        pass
else:
    print("  (il probe e' rimasto in", tmp, ")")

print()
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
    sys.exit(1)
print("Tutto verde.")
