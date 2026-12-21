"""Aggiornamenti nell'interfaccia: note GitHub, cache, installa e riavvio.

Niente rete: GitHub e' finto, e le rotte si provano direttamente sul
gestore con un'app finta. Il controllo dell'interfaccia legge i file veri
e esegue il bundle in Node con il DOM finto degli altri test.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB = os.path.join(ROOT, "orchestra", "web")
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from _ordine import ORDER  # noqa: E402
from orchestra import rotte_aggiornamento as RA  # noqa: E402
from orchestra import update as U  # noqa: E402
from orchestra import webapp  # noqa: E402

PASS: list[str] = []
FAIL: list[str] = []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


NOTE = """# v9.9.9 — Prova

Testo introduttivo con **grassetto** e `codice`.

## Novità

- **Prima**: [link](https://example.test)
  - sotto voce
- Seconda con <script>alert(1)</script>ok

### Dettagli

1. Primo passo
2. Secondo passo

```bash
echo ciao
```
"""


def _finta_risposta(dati: object) -> object:
    class _R:
        def __enter__(self) -> "_R":
            return self

        def __exit__(self, *a: object) -> bool:
            return False

        def read(self) -> bytes:
            return json.dumps(dati).encode("utf-8")

    return _R()


print("[1] Le note della release diventano blocchi leggibili")
blocchi = U.note_in_blocchi(NOTE)
titoli = [b["testo"] for b in blocchi if b["tipo"] == "titolo"]
punti = [b for b in blocchi if b["tipo"] == "punto"]
check("titolo di primo livello saltato", "v9.9.9 — Prova" not in titoli, str(titoli))
check("i sottotitoli restano", titoli == ["Novità", "Dettagli"], str(titoli))
check("i punti sono elencati", len(punti) == 5, str(punti))
check("grassetto, codice e link sono puliti",
      punti and punti[0]["testo"] == "Prima: link", str(punti[:1]))
check("il punto annidato e' marcato",
      len(punti) > 1 and punti[1]["testo"] == "sotto voce"
      and punti[1]["livello"] == 1, str(punti[:2]))
check("l'HTML non resta nel testo",
      any(p["testo"] == "Seconda con alert(1)ok" for p in punti), str(punti))
check("le liste numerate diventano punti",
      any(p["testo"] == "Primo passo" for p in punti)
      and any(p["testo"] == "Secondo passo" for p in punti), str(punti))
codici = [b["testo"] for b in blocchi if b["tipo"] == "codice"]
check("il blocco di codice resta intero", codici == ["echo ciao"], str(codici))
check("il paragrafo iniziale resta",
      any(b["tipo"] == "paragrafo"
          and b["testo"] == "Testo introduttivo con grassetto e codice."
          for b in blocchi), str(blocchi[:3]))
check("testo vuoto: nessun blocco", U.note_in_blocchi("") == [])
segnaposto = U.note_in_blocchi("- in `<cartella dati>/lavoro` e `<percorso>`")
check("i segnaposto tra parentesi angolari restano",
      bool(segnaposto)
      and segnaposto[0]["testo"] == "in <cartella dati>/lavoro e <percorso>",
      str(segnaposto))

print("\n[2] Release da GitHub: note, url, data e filtro")
latest = {
    "tag_name": "v0.5.116",
    "name": "v0.5.116 — Sandbox e aggiornamenti",
    "body": NOTE,
    "html_url": "https://github.com/advers1ty-it/orchestra/releases/tag/v0.5.116",
    "published_at": "2026-12-22T10:00:00Z",
    "assets": [{
        "name": "orchestra-0.5.116.zip",
        "browser_download_url": "https://example.test/orchestra.zip",
        "digest": "sha256:abc123",
    }],
}
elenco = [
    {"tag_name": "v0.5.118", "draft": False, "prerelease": True,
     "body": "beta"},
    {"tag_name": "v0.5.117", "draft": True, "prerelease": False,
     "body": "bozza"},
    latest,
    {"tag_name": "v0.5.115", "name": "Precedente", "body": "## Vecchia\n- una cosa",
     "html_url": "https://example.test/v0.5.115",
     "published_at": "2026-12-21T09:00:00Z", "assets": []},
]
chiamate: list[str] = []
urlopen_vero = U.urllib.request.urlopen


def urlopen_finto(req, timeout=0):
    url = getattr(req, "full_url", str(req))
    chiamate.append(url)
    if "releases/latest" in url:
        return _finta_risposta(latest)
    if "releases?per_page" in url:
        return _finta_risposta(elenco)
    raise AssertionError("URL inatteso: " + url)


U.urllib.request.urlopen = urlopen_finto
try:
    info = U.ultima_release("advers1ty-it/orchestra", None)
    check("ultima_release legge le note", info.note == NOTE)
    check("ultima_release legge la data",
          info.pubblicata == "2026-12-22T10:00:00Z", info.pubblicata)
    check("ultima_release legge url e nome",
          info.url.endswith("/v0.5.116") and info.nome == "Sandbox e aggiornamenti",
          str(info))
    release = U.elenco_release("advers1ty-it/orchestra", None, quante=6)
    check("bozze e prerelease sono escluse",
          [r.tag for r in release] == ["v0.5.116", "v0.5.115"],
          str([r.tag for r in release]))
    check("le note della seconda release ci sono",
          release[1].note == "## Vecchia\n- una cosa", release[1].note)
    check("la richiesta chiede per_page",
          any("per_page=6" in u for u in chiamate), str(chiamate))
finally:
    U.urllib.request.urlopen = urlopen_vero

print("\n[3] Confronto versioni")
check("0.5.116 e' nuova rispetto a 0.5.115",
      U._remota_piu_nuova("0.5.116", "0.5.115"))
check("0.5.610 e' nuova rispetto a 0.5.115",
      U._remota_piu_nuova("v0.5.610", "0.5.115"))
check("la stessa versione non e' un aggiornamento",
      not U._remota_piu_nuova("0.5.115", "0.5.115"))
check("una locale piu' recente non fa comparire l'avviso",
      not U._remota_piu_nuova("0.5.115", "0.5.116"))
check("una locale sconosciuta accetta la remota",
      U._remota_piu_nuova("0.5.115", "sconosciuta"))

print("\n[4] Il payload del pannello legge le note senza duplicati")
veri = (U.elenco_release, U.versione_locale)
U.versione_locale = lambda root=None: "0.5.115"  # type: ignore[assignment]
U.elenco_release = lambda repo, token=None, quante=6: [  # type: ignore[assignment]
    U.InfoRelease(tag="v0.5.116", versione="0.5.116", zip_url="",
                  note=NOTE, url="https://example.test/v0.5.116",
                  pubblicata="2026-12-22T10:00:00Z", nome="Sandbox e aggiornamenti"),
    U.InfoRelease(tag="v0.5.115", versione="0.5.115", zip_url="",
                  note="## Vecchia\n- cosa", url="https://example.test/v0.5.115",
                  pubblicata="2026-12-21T09:00:00Z", nome="Precedente"),
]
try:
    dati = RA._scopri_aggiornamento()
finally:
    U.elenco_release, U.versione_locale = veri
check("payload ok con aggiornamento", dati.get("ok") is True
      and dati.get("aggiornamento") is True, str(dati)[:200])
check("la versione locale e' quella vera", dati.get("locale") == "0.5.115")
prima = (dati.get("release") or [{}])[0]
check("ci sono i blocchi per la UI",
      isinstance(prima.get("blocchi"), list)
      and any(b.get("testo") == "Novità" for b in prima["blocchi"]),
      str(prima.get("blocchi"))[:200])
check("il payload non ripete note e blocchi in cima",
      "note" not in dati and "blocchi" not in dati, str(list(dati)))
tags = [r.get("tag") for r in dati.get("release", [])]
check("la release piu' recente non e' duplicata",
      tags == ["v0.5.116", "v0.5.115"], str(tags))
check("la release installata e' segnata",
      dati["release"][1].get("installata") is True
      and dati["release"][0].get("installata") is False,
      str(dati["release"]))
check("ogni release ha i suoi blocchi",
      all(isinstance(r.get("blocchi"), list) for r in dati["release"])
      and dati["release"][1]["blocchi"][0]["testo"] == "Vecchia",
      str(dati["release"][1]))

print("\n[5] Rotta GET: cache e forza=1")


class _Finto(RA.RotteAggiornamento):
    def __init__(self, app: object, path: str = "/api/aggiornamento") -> None:
        self.app = app
        self.path = path
        self.out: dict | None = None
        self.code: int | None = None

    def _json(self, obj: dict, code: int = 200) -> None:
        self.out, self.code = obj, code


scopri_vero = RA._scopri_aggiornamento
conteggio = [0]


def scopri_finto() -> dict:
    conteggio[0] += 1
    return {"ok": True, "locale": "0.5.115", "remota": "0.5.116",
            "tag": "v0.5.116", "aggiornamento": True, "release": []}


RA._scopri_aggiornamento = scopri_finto
try:
    app = types.SimpleNamespace(_aggiornamento_cache=None)
    h = _Finto(app)
    webapp.Handler._r_get_aggiornamento(h, "/api/aggiornamento", {}, None)
    primo = h.out or {}
    check("prima chiamata: rete finta usata",
          conteggio[0] == 1 and primo.get("ok") is True, str(primo))
    webapp.Handler._r_get_aggiornamento(h, "/api/aggiornamento", {}, None)
    secondo = h.out or {}
    check("seconda chiamata: cache, nessuna nuova richiesta",
          conteggio[0] == 1 and secondo.get("remota") == "0.5.116", str(secondo))
    h.path = "/api/aggiornamento?forza=1"
    webapp.Handler._r_get_aggiornamento(h, h.path, {}, None)
    terzo = h.out or {}
    check("forza=1 ignora la cache",
          conteggio[0] == 2 and terzo.get("ok") is True, str(terzo))
finally:
    RA._scopri_aggiornamento = scopri_vero

print("\n[6] Rotta POST: aggiorna, riavvia, rifiuta i doppioni")


class _App:
    def __init__(self, occupata: bool = False, manutenzione: bool = False) -> None:
        self.session = types.SimpleNamespace(busy=occupata)
        self._manutenzione = manutenzione
        self.lasciate = 0
        self.riavvii = 0
        self._aggiornamento_cache: object = "vecchia"

    def _prende_manutenzione(self) -> bool:
        if self._manutenzione:
            return False
        self._manutenzione = True
        return True

    def _lascia_manutenzione(self) -> None:
        self._manutenzione = False
        self.lasciate += 1

    def _programma_riavvio(self) -> None:
        self.riavvii += 1


aggiorna_vero = U.aggiorna
chiamate_update = [0]
esito_finto: dict = {}


def aggiorna_finto(repo, token=None, root=None):
    chiamate_update[0] += 1
    if esito_finto.get("errore"):
        raise U.UpdateError(str(esito_finto["errore"]))
    return dict(esito_finto["esito"])


U.aggiorna = aggiorna_finto
try:
    print("\n[6a] Successo: file applicati, lock tenuto, riavvio programmato")
    esito_finto.clear()
    esito_finto["esito"] = {"aggiornato": True, "locale": "0.5.115",
                            "remota": "0.5.116", "file": 7}
    app = _App()
    h = _Finto(app)
    chiamate_update[0] = 0
    webapp.Handler._r_post_aggiornamento_installa(
        h, "/api/aggiornamento/installa", {}, None)
    check("risposta 200 e aggiornato",
          h.code == 200 and (h.out or {}).get("ok") is True
          and (h.out or {}).get("aggiornato") is True, str(h.out))
    check("riavvio segnalato e programmato",
          (h.out or {}).get("riavvio") is True and app.riavvii == 1,
          str(h.out))
    check("il lock resta preso fino al riavvio", app._manutenzione is True)
    check("la cache viene svuotata", app._aggiornamento_cache is None)

    print("\n[6b] Gia' aggiornato: nessun riavvio e lock rilasciato")
    esito_finto["esito"] = {"aggiornato": False, "locale": "0.5.116",
                            "remota": "0.5.116"}
    app = _App()
    h = _Finto(app)
    webapp.Handler._r_post_aggiornamento_installa(
        h, "/api/aggiornamento/installa", {}, None)
    check("risposta 200 senza riavvio",
          h.code == 200 and (h.out or {}).get("aggiornato") is False
          and (h.out or {}).get("riavvio") is False, str(h.out))
    check("nessun riavvio e lock libero",
          app.riavvii == 0 and app._manutenzione is False and app.lasciate == 1)

    print("\n[6c] Turno in corso: 409 e nessun download")
    esito_finto["esito"] = {"aggiornato": True, "locale": "0.5.115",
                            "remota": "0.5.116", "file": 7}
    app = _App(occupata=True)
    h = _Finto(app)
    chiamate_update[0] = 0
    webapp.Handler._r_post_aggiornamento_installa(
        h, "/api/aggiornamento/installa", {}, None)
    check("409 con turno in corso",
          h.code == 409 and "turno in corso" in str((h.out or {}).get("error")),
          str(h.out))
    check("update non parte", chiamate_update[0] == 0 and app._manutenzione is False)

    print("\n[6d] Manutenzione gia' in corso: 409 e nessun download")
    app = _App(manutenzione=True)
    h = _Finto(app)
    chiamate_update[0] = 0
    webapp.Handler._r_post_aggiornamento_installa(
        h, "/api/aggiornamento/installa", {}, None)
    check("409 con manutenzione in corso",
          h.code == 409 and "in corso" in str((h.out or {}).get("error")),
          str(h.out))
    check("update non parte e lock non viene toccato",
          chiamate_update[0] == 0 and app._manutenzione is True)

    print("\n[6e] Errore di rete: 502 e lock rilasciato")
    esito_finto.clear()
    esito_finto["errore"] = "GitHub non raggiungibile"
    app = _App()
    h = _Finto(app)
    webapp.Handler._r_post_aggiornamento_installa(
        h, "/api/aggiornamento/installa", {}, None)
    check("502 con il motivo",
          h.code == 502 and "GitHub non raggiungibile" in str((h.out or {}).get("error")),
          str(h.out))
    check("lock rilasciato dopo l'errore",
          app._manutenzione is False and app.lasciate == 1 and app.riavvii == 0)
finally:
    U.aggiorna = aggiorna_vero

print("\n[7] Interfaccia: notifica, sezione e bundle")
with open(os.path.join(WEB, "index.html"), encoding="utf-8") as fh:
    html = fh.read()
with open(os.path.join(WEB, "app.css"), encoding="utf-8") as fh:
    css = fh.read()
with open(os.path.join(WEB, "docs.html"), encoding="utf-8") as fh:
    docs = fh.read()
with open(os.path.join(WEB, "panels-aggiornamento.js"), encoding="utf-8") as fh:
    js = fh.read()
check("la notifica esiste ed e' nascosta all'inizio",
      'id="avviso-aggiornamento"' in html
      and 'class="avviso-aggiornamento"' in html
      and 'role="status"' in html
      and "hidden>" in html[html.index('id="avviso-aggiornamento"'):
          html.index("<!-- Permessi:")],
      "manca la striscia o l'attributo hidden")
check("la notifica ha Novita', Aggiorna e chiudi",
      all(f'id="{i}"' in html for i in
          ("avviso-agg-novita", "avviso-agg-aggiorna", "avviso-agg-chiudi")))
check("c'e' la sezione Opzioni -> Aggiornamenti",
      'id="opz-tab-aggiornamenti"' in html
      and 'id="opz-sez-aggiornamenti"' in html
      and 'data-sez="aggiornamenti"' in html)
check("nel pannello ci sono controllo, aggiorna e changelog",
      all(f'id="{i}"' in html for i in
          ("opz-agg-controlla", "opz-agg-aggiorna", "agg-changelog",
           "agg-locale", "agg-stato")))
check("il file nuovo e' nel bundle", "panels-aggiornamento.js" in ORDER)
check("il JS chiama le due rotte",
      "/api/aggiornamento" in js and "/api/aggiornamento/installa" in js)
check("il JS non usa innerHTML per le note", "innerHTML" not in js)
check("il JS usa textContent e gestisce i blocchi",
      "textContent" in js and "agg-punti" in js and "agg-sezione" in js)
check("il CSS della notifica e del changelog c'e'",
      ".avviso-aggiornamento" in css and ".agg-punti" in css
      and ".avviso-aggiornamento[hidden]" in css)
check("la guida cita Aggiornamenti e il riavvio",
      "Opzioni → Aggiornamenti" in docs and "Aggiorna e riavvia" in docs)

# --- il bundle gira davvero e disegna notifica e changelog ---
PROBE = r"""
(async function () {
  const OUT = { errori: [] };
  const testo = (el) => el ? String(el.textContent || "") : "";
  const trova = (el, cls) => {
    const out = [];
    const scendi = (n) => {
      if (!n || !n.children) return;
      for (const c of n.children) {
        if (String(c.className || "").split(/\s+/).includes(cls)) out.push(c);
        scendi(c);
      }
    };
    scendi(el);
    return out;
  };
  try {
    const dati = {
      ok: true, locale: "0.5.115", remota: "0.5.116", tag: "v0.5.116",
      aggiornamento: true,
      release: [
        {tag: "v0.5.116", versione: "0.5.116", nome: "Sandbox e aggiornamenti",
         pubblicata: "2026-12-22T10:00:00Z", url: "https://example.test/v0.5.116",
         blocchi: [
           {tipo: "titolo", testo: "Novità"},
           {tipo: "punto", testo: "prima cosa", livello: 0},
           {tipo: "punto", testo: "sotto voce", livello: 1},
           {tipo: "codice", testo: "echo ciao"}
         ]},
        {tag: "v0.5.115", versione: "0.5.115", nome: "Precedente",
         pubblicata: "2026-12-21T09:00:00Z", url: "https://example.test/v0.5.115",
         blocchi: [{tipo: "punto", testo: "cosa vecchia", livello: 0}]}
      ],
    };
    disegnaAggiornamenti(dati);
    const box = document.getElementById("avviso-aggiornamento");
    const changelog = document.getElementById("agg-changelog");
    OUT.notifica = {
      visibile: !box.hidden,
      titolo: testo(document.getElementById("avviso-agg-titolo")),
      nota: testo(document.getElementById("avviso-agg-nota")),
      stato: testo(document.getElementById("agg-stato")),
    };
    const dettagli = trova(changelog, "agg-release");
    const punti = trova(changelog, "agg-punti");
    OUT.changelog = {
      release: dettagli.length,
      primoAperto: dettagli.length ? dettagli[0].open === true : false,
      punti: punti.length ? punti[0].children.length : 0,
      testi: punti.length ? punti[0].children.map(testo) : [],
      codice: trovatoCodice(changelog),
      link: trovatoLink(changelog),
    };
    function trovatoCodice(root) {
      return trova(root, "agg-codice").map(testo);
    }
    function trovatoLink(root) {
      const l = trova(root, "agg-link");
      return l.length ? [l[0].href, l[0].rel] : [];
    }
    // Nascondere l'avviso lo ricorda per questa versione.
    aggAvvisoNascondi();
    OUT.nascosto = {
      hidden: box.hidden,
      memoria: localStorage.getItem("orchestra-aggiornamento-nascosto"),
    };
    disegnaAggiornamenti(dati);
    OUT.dopoNascondi = box.hidden;
    // Senza aggiornamento la notifica sparisce.
    const dati2 = Object.assign({}, dati, {aggiornamento: false, remota: "0.5.115", tag: "v0.5.115"});
    disegnaAggiornamenti(dati2);
    OUT.senzaUpdate = box.hidden;
    // L'aggiornamento via API: POST, stato e avvio del riavvio.
    const fetchVero = globalThis.fetch;
    let visto = null;
    globalThis.fetch = async function (u, o) {
      if (String(u) === "/api/aggiornamento/installa") {
        visto = JSON.parse(String((o && o.body) || "{}"));
        return { ok: true, status: 200, json: async () => ({
          ok: true, aggiornato: true, locale: "0.5.115", remota: "0.5.116",
          file: 3, riavvio: true }) };
      }
      return fetchVero(u, o);
    };
    await installaAggiornamento();
    globalThis.fetch = fetchVero;
    OUT.installa = {
      corpo: visto,
      inCorso: AGG_STATO.inCorso,
      bottone: testo(document.getElementById("avviso-agg-aggiorna")),
      bottoneDisabilitato: document.getElementById("avviso-agg-aggiorna").disabled === true,
      esito: testo(document.getElementById("opz-agg-esito")),
      nota: testo(document.getElementById("avviso-agg-nota")),
    };
    // Errore al primo caricamento: stato, locale e messaggio nel changelog.
    AGG_STATO.dati = null;
    aggErrore("rete giu", "0.5.115");
    OUT.errore = {
      esito: testo(document.getElementById("opz-agg-esito")),
      stato: testo(document.getElementById("agg-stato")),
      locale: testo(document.getElementById("agg-locale")),
      vuoto: trova(changelog, "agg-vuoto").map(testo),
    };
  } catch (e) {
    OUT.errori.push(String((e && e.stack) || e));
  }
  console.log("AGGUI" + JSON.stringify(OUT));
})();
"""

sorgenti = {nome: open(os.path.join(WEB, nome), encoding="utf-8").read()
            for nome in ORDER}
dom = open(os.path.join(HERE, "_dom_provider.js"), encoding="utf-8").read()
script = os.path.join(tempfile.gettempdir(), "_run_aggiornamento_ui.js")
with open(script, "w", encoding="utf-8") as fh:
    fh.write(dom + "\n;\n".join(sorgenti[n] for n in ORDER)
             + "\n" + PROBE)
env = dict(os.environ)
env["ORCHESTRA_WEB_INDEX"] = os.path.join(WEB, "index.html")
try:
    proc = subprocess.run(["node", script], capture_output=True, text=True,
                          timeout=90, cwd=ROOT, env=env)
    uscita = proc.stdout
    errore_node = proc.stderr
finally:
    try:
        os.unlink(script)
    except OSError:
        pass
if "AGGUI" not in uscita:
    print(uscita[:500])
    print(errore_node[:400])
    check("il probe della UI ha girato", False, "nessun output AGGUI")
else:
    dati_ui = json.loads(uscita[uscita.index("AGGUI") + 5:].splitlines()[0])
    check("nessun errore nel disegno della UI",
          dati_ui.get("errori") == [], str(dati_ui.get("errori")))
    notifica = dati_ui.get("notifica", {})
    check("la notifica compare con la nuova versione",
          notifica.get("visibile") is True
          and "0.5.116" in str(notifica.get("titolo"))
          and "0.5.115" in str(notifica.get("nota")),
          str(notifica))
    check("lo stato in Opzioni dice nuova versione",
          "nuova versione 0.5.116" in str(notifica.get("stato")),
          str(notifica))
    changelog = dati_ui.get("changelog", {})
    check("il changelog mostra due release, la prima aperta",
          changelog.get("release") == 2 and changelog.get("primoAperto") is True,
          str(changelog))
    check("i punti diventano un elenco con le voci giuste",
          changelog.get("punti") == 2
          and changelog.get("testi") == ["prima cosa", "sotto voce"],
          str(changelog))
    check("il codice e' un blocco <pre>",
          changelog.get("codice") == ["echo ciao"], str(changelog))
    link = changelog.get("link") or []
    check("il link alla release e' sicuro",
          len(link) == 2 and link[0].endswith("/v0.5.116")
          and "noopener" in str(link[1]), str(link))
    nascosto = dati_ui.get("nascosto", {})
    check("la X nasconde e ricorda la versione",
          nascosto.get("hidden") is True
          and nascosto.get("memoria") == "v0.5.116", str(nascosto))
    check("ricaricando con la stessa versione resta nascosta",
          dati_ui.get("dopoNascondi") is True, str(dati_ui.get("dopoNascondi")))
    check("senza aggiornamento la notifica sparisce",
          dati_ui.get("senzaUpdate") is True, str(dati_ui.get("senzaUpdate")))
    installa = dati_ui.get("installa", {})
    check("Aggiorna chiama la rotta POST",
          isinstance(installa.get("corpo"), dict)
          and installa.get("inCorso") is True
          and installa.get("bottoneDisabilitato") is True,
          str(installa))
    check("dopo l'update lo stato dice riavvio in corso",
          "Riavvio in corso" in str(installa.get("esito"))
          and "Riavvio in corso" in str(installa.get("nota")),
          str(installa))
    errore = dati_ui.get("errore", {})
    check("errore di caricamento: stato, locale e messaggio",
          "rete giu" in str(errore.get("esito"))
          and errore.get("stato") == "controllo non riuscito"
          and errore.get("locale") == "0.5.115"
          and any("rete giu" in x for x in (errore.get("vuoto") or [])),
          str(errore))

print(f"\n{'=' * 60}\nPASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI:", FAIL)
sys.exit(1 if FAIL else 0)
