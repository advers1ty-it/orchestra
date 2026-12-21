"""Aggiornamento da GitHub per chi non ha git né account GitHub.

Flusso: legge la versione locale, chiede a GitHub l'ultima release, se
diversa scarica lo zip e lo applica sopra la cartella di installazione.

Conservati sempre (mai sovrascritti):
  .env, token.txt, goals.json di fallback, DB e contatori runtime.

Funziona anche con repo privato tramite un token di SOLA LETTURA
(contents:read sul solo repo orchestra), letto da:
  1. variabile d'ambiente ORCHESTRA_UPDATE_TOKEN
  2. file token.txt nella cartella di installazione

Col repo pubblico il token non serve piu': resta supportato solo come
ripiego se un giorno il repo tornasse privato.
"""

from __future__ import annotations

import os
import sys

if __name__ == "__main__" and os.path.dirname(os.path.abspath(__file__)) in sys.path:
    # Eseguito come file, la sua cartella e' in sys.path e copre la
    # stdlib (orchestra/types.py oscura types): si toglie di mezzo
    # prima di qualsiasi altro import.
    sys.path.remove(os.path.dirname(os.path.abspath(__file__)))

import hashlib
import io
import json
import re
import shutil
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from typing import Any


API_RELEASES = "https://api.github.com/repos/{repo}/releases/latest"
API_ELENCO = "https://api.github.com/repos/{repo}/releases?per_page={quante}"

# File/cartelle che un aggiornamento non deve mai toccare: chiavi,
# token, stato runtime. Tutto il resto viene dalla release.
CONSERVA = {
    ".env",
    "token.txt",
    "goals.json",
    "budget_global.json",
    "storico.db",
    "memoria_indice.db",
    "goals.json.tmp",
    "__pycache__",
    "_ goals_fallback",
    "_dati_test",
    # Stato personale: mai sovrascritto (e mai nel repo, vedi .gitignore).
    "memory.md",
    "memoria_config.json",
    "nous_auth.json",
}


class UpdateError(RuntimeError):
    pass


@dataclass
class InfoRelease:
    tag: str
    versione: str
    zip_url: str
    # sha256 dell'archivio, quando GitHub lo dichiara (`digest` sugli
    # asset). Vuoto per lo zipball, che GitHub genera al volo e non
    # descrive: in quel caso l'integrita' e' quella del TLS, e va detto.
    sha256: str = ""
    # Note della release cosi' come sono su GitHub: sono anche il
    # changelog mostrato nell'interfaccia, senza un file separato.
    note: str = ""
    url: str = ""
    pubblicata: str = ""
    nome: str = ""


def scegli_asset(release: dict, fallback_zipball: str = "") -> str:
    """Sceglie lo zip da scaricare: prima un asset .zip della release,
    altrimenti lo zipball del sorgente (serve token se privato)."""
    return _asset_scelto(release, fallback_zipball)[0]


def _asset_scelto(release: dict,
                  fallback_zipball: str = "") -> tuple[str, str]:
    """(url, sha256). L'asset vince sullo zipball: e' quello che il
    manutentore ha caricato, e GitHub lo accompagna con un digest."""
    assets = release.get("assets") or []
    for a in assets:
        url = str(a.get("browser_download_url") or "")
        nome = str(a.get("name") or "")
        if url and nome.lower().endswith(".zip"):
            digest = str(a.get("digest") or "")
            if digest.startswith("sha256:"):
                digest = digest[len("sha256:"):]
            else:
                digest = ""
            return url, digest
    return fallback_zipball or str(release.get("zipball_url") or ""), ""


def radice_installazione() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def versione_locale(root: str | None = None) -> str:
    """Versione installata, letta dal file senza importare l'app.

    Non usare import qui: questo modulo deve girare anche quando l'app
    e' rotta (e' proprio allora che l'update serve di piu').
    """
    base = os.path.abspath(root or radice_installazione())
    p = os.path.join(base, "orchestra", "__init__.py")
    try:
        with open(p, encoding="utf-8") as fh:
            testo = fh.read()
    except OSError:
        return "sconosciuta"
    import re
    m = re.search(r"""__version__\s*=\s*["']([^"']+)["']""", testo)
    return m.group(1) if m else "sconosciuta"


def leggi_token() -> str:
    token = (os.environ.get("ORCHESTRA_UPDATE_TOKEN") or "").strip()
    if token:
        return token
    for base in (radice_installazione(), os.getcwd()):
        p = os.path.join(base, "token.txt")
        try:
            with open(p, encoding="utf-8") as fh:
                token = fh.read().strip().split()[0]
            if token:
                return token
        except (OSError, IndexError):
            continue
    raise UpdateError(
        "token di aggiornamento mancante: imposta ORCHESTRA_UPDATE_TOKEN "
        "o metti token.txt nella cartella di installazione")


def token_se_disponibile() -> str | None:
    """Token se configurato, altrimenti None (repo pubblico: non serve)."""
    try:
        return leggi_token()
    except UpdateError:
        return None


def _richiesta(url: str, token: str | None) -> urllib.request.Request:
    r = urllib.request.Request(url, headers={
        "User-Agent": "orchestra-updater",
        "Accept": "application/vnd.github+json",
    })
    if token:
        r.add_header("Authorization", "Bearer " + token)
    return r


def versione_da_tag(tag: str) -> str:
    return (tag or "").strip().lstrip("v")


def _info_release(d: dict[str, Any]) -> InfoRelease:
    tag = str(d.get("tag_name") or "").strip()
    # GitHub da' anche gli asset caricati a mano: se c'e' uno zip della
    # release e' quello giusto, e porta un digest verificabile. Prima si
    # usava SEMPRE lo zipball, ignorando l'asset: il codice che sceglieva
    # l'asset esisteva, ma nessuno lo chiamava.
    zip_url, sha256 = _asset_scelto(d)
    nome = str(d.get("name") or "").strip()
    if tag and nome.lower().startswith(tag.lower()):
        resto = nome[len(tag):].lstrip(" —–-:·")
        if resto:
            nome = resto
    return InfoRelease(
        tag=tag, versione=versione_da_tag(tag),
        zip_url=zip_url, sha256=sha256,
        note=str(d.get("body") or ""),
        url=str(d.get("html_url") or ""),
        pubblicata=str(d.get("published_at") or d.get("created_at") or ""),
        nome=nome,
    )


def ultima_release(repo: str, token: str | None) -> InfoRelease:
    try:
        with urllib.request.urlopen(
                _richiesta(API_RELEASES.format(repo=repo), token),
                timeout=30) as f:
            d = json.load(f)
    except Exception as e:  # noqa: BLE001 - rete varia, messaggio unico
        raise UpdateError(f"GitHub non raggiungibile: {e}")
    if not isinstance(d, dict):
        raise UpdateError("risposta di GitHub inattesa per la release")
    info = _info_release(d)
    if not info.tag or not info.zip_url:
        raise UpdateError("nessuna release pubblicata su GitHub")
    return info


def elenco_release(repo: str, token: str | None = None,
                   quante: int = 6) -> list[InfoRelease]:
    """Le ultime release pubblicate, dalla piu' recente.

    Serve al changelog dell'interfaccia: si leggono le note gia'
    pubblicate su GitHub, senza duplicarle in un file dell'app.
    """
    if token is None:
        token = token_se_disponibile()
    n = max(1, min(int(quante), 20))
    try:
        with urllib.request.urlopen(
                _richiesta(API_ELENCO.format(repo=repo, quante=n), token),
                timeout=30) as f:
            dati = json.load(f)
    except Exception as e:  # noqa: BLE001 - rete varia, messaggio unico
        raise UpdateError(f"GitHub non raggiungibile: {e}") from e
    if not isinstance(dati, list):
        raise UpdateError("risposta di GitHub inattesa per le release")
    fuori: list[InfoRelease] = []
    for d in dati:
        if not isinstance(d, dict):
            continue
        if d.get("draft") or d.get("prerelease"):
            continue
        info = _info_release(d)
        if info.tag:
            fuori.append(info)
    return fuori


def _componenti_versione(valore: str) -> tuple[int, ...]:
    parti = re.findall(r"\d+", versione_da_tag(str(valore or "")))
    return tuple(int(x) for x in parti[:4]) if parti else ()


def _remota_piu_nuova(remota: str, locale: str) -> bool:
    """Vero solo se la versione pubblicata e' davvero piu' recente."""
    remota = str(remota or "").strip()
    locale = str(locale or "").strip()
    if not remota or remota == "sconosciuta":
        return False
    if not locale or locale == "sconosciuta":
        return True
    rn, ln = _componenti_versione(remota), _componenti_versione(locale)
    if rn and ln:
        lung = max(len(rn), len(ln))
        return (rn + (0,) * (lung - len(rn))) > (ln + (0,) * (lung - len(ln)))
    return remota != locale


def esito_release(rel: InfoRelease, locale: str) -> dict:
    """Dati del controllo a partire da una release e dalla versione locale."""
    return {"locale": locale, "remota": rel.versione, "tag": rel.tag,
            "aggiornamento": _remota_piu_nuova(rel.versione, locale),
            "zip_url": rel.zip_url, "sha256": rel.sha256,
            "note": rel.note, "url": rel.url,
            "pubblicata": rel.pubblicata, "nome": rel.nome}


def controlla(repo: str, token: str | None = None,
              root: str | None = None) -> dict:
    """Dice se c'e' un aggiornamento, senza scaricare niente."""
    if token is None:
        token = token_se_disponibile()
    rel = ultima_release(repo, token)
    return esito_release(rel, versione_locale(root))


def scarica(zip_url: str, token: str | None, dest: str,
            sha256: str = "") -> str:
    """Scarica e verifica. Torna l'impronta calcolata.

    Tre controlli che prima non c'erano: un corpo che non e' uno zip
    (GitHub che risponde con una pagina d'errore), un digest dichiarato
    dalla release che non corrisponde, e un file troncato. Ognuno di
    questi arrivava ad `applica` come zip valido solo per caso, e il
    risultato peggiore non era l'errore: era applicare meta' aggiornamento
    sopra un'installazione che funzionava.
    """
    try:
        impronta = hashlib.sha256()
        primo = b""
        with urllib.request.urlopen(_richiesta(zip_url, token),
                                    timeout=120) as f:
            with open(dest, "wb") as fh:
                while True:
                    pezzo = f.read(65536)
                    if not pezzo:
                        break
                    if not primo:
                        primo = pezzo[:4]
                    impronta.update(pezzo)
                    fh.write(pezzo)
    except Exception as e:  # noqa: BLE001
        raise UpdateError(f"download fallito: {e}")
    if not primo.startswith(b"PK"):
        raise UpdateError(
            "il download non e' uno zip: GitHub ha risposto con un'altra "
            "cosa (errore, pagina HTML, limite di richieste). "
            "Aggiornamento annullato, installazione intatta.")
    calcolato = impronta.hexdigest()
    if sha256 and calcolato != sha256.strip().lower():
        raise UpdateError(
            "sha256 non corrispondente: l'archivio scaricato non e' quello "
            "della release. Aggiornamento annullato, installazione intatta.")
    return calcolato


def _conservare(rel_path: str) -> bool:
    parti = rel_path.split(os.sep)
    return rel_path in CONSERVA or parti[0] in CONSERVA or parti[-1] in CONSERVA


def _valida_nomi(nomi: list[str]) -> None:
    """Rifiuta percorsi che uscirebbero dalla cartella di estrazione.

    `zipfile.extractall` moderno sanifica gia' `..` e i percorsi
    assoluti, ma questo non e' un motivo per fidarsi: la sanificazione
    e' cambiata tra versioni di Python, e un archivio che contiene
    `../../qualcosa` e' un archivio che non dovrebbe essere applicato,
    non uno da riparare in silenzio. Meglio dirlo.
    """
    for n in nomi:
        pulito = n.replace("\\", "/")
        if pulito.startswith("/") or (len(pulito) > 1 and pulito[1] == ":"):
            raise UpdateError(
                f"zip non valido: percorso assoluto ({n}). "
                f"Aggiornamento annullato.")
        if ".." in pulito.split("/"):
            raise UpdateError(
                f"zip non valido: percorso che esce dalla cartella ({n}). "
                f"Aggiornamento annullato.")


def _radice_zip(nomi: list[str]) -> str:
    primi = [n.split("/")[0] for n in nomi if "/" in n]
    if not primi:
        raise UpdateError("zip della release vuoto o malformato")
    radice = primi[0]
    if any(p != radice for p in primi):
        raise UpdateError("zip della release con piu' radici")
    return radice + "/"


# Estensioni di codice: solo queste partecipano alla pulizia dei file
# obsoleti. Dati, log, chiavi e stato (.md/.db/.json/.log/.env/...)
# non si toccano mai, nemmeno se non sono piu' nella release.
_EXT_CODICE = {".py", ".pyw", ".js", ".jsx", ".ts", ".html", ".htm",
               ".css", ".bat", ".cmd", ".ps1", ".sh"}


def applica(zip_path: str, root: str | None = None) -> dict:
    """Applica uno zip release sopra root, con backup e conserve.

    Oltre a copiare i file nuovi, rimuove il codice obsoleto: file con
    estensione di codice che non sono piu' nella release e non sono
    conservati (es. orchestra/tools.py dopo il passaggio a tools/).
    Senza questa pulizia, un file vecchio resta accanto alla cartella
    nuova e Python importa quello sbagliato — app morta all'avvio.
    """
    root = os.path.abspath(root or radice_installazione())
    with zipfile.ZipFile(zip_path) as z:
        nomi = z.namelist()
        _valida_nomi(nomi)
        base = _radice_zip(nomi)
        tmp = tempfile.mkdtemp(prefix="orchestra-update-")
        try:
            z.extractall(tmp)
        except Exception as e:  # noqa: BLE001
            shutil.rmtree(tmp, ignore_errors=True)
            raise UpdateError(f"zip non valido: {e}")
        src = os.path.join(tmp, base.rstrip("/"))
        try:
            backup = root + ".backup"
            if os.path.isdir(backup):
                shutil.rmtree(backup)
            # Backup leggero: solo i file che verranno sovrascritti.
            copiati = []
            for dp, _dirs, files in os.walk(src):
                rel = os.path.relpath(dp, src)
                for fn in files:
                    rel_path = os.path.normpath(os.path.join(rel, fn))
                    if _conservare(rel_path):
                        continue
                    dst = os.path.join(root, rel_path)
                    if os.path.isfile(dst):
                        bdst = os.path.join(backup, rel_path)
                        os.makedirs(os.path.dirname(bdst), exist_ok=True)
                        shutil.copy2(dst, bdst)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(os.path.join(dp, fn), dst)
                    copiati.append(rel_path)
            # --- pulizia del codice obsoleto ---
            nuovi = set()
            for n in nomi:
                if n.startswith(base) and not n.endswith("/"):
                    nuovi.add(os.path.normpath(n[len(base):]))
            top_zip = {p.split(os.sep)[0] for p in nuovi}
            nome_backup = os.path.basename(backup)
            rimossi = []
            for dp, _dirs, files in os.walk(root):
                rel_dp = os.path.relpath(dp, root)
                if rel_dp == ".":
                    top = None  # file in radice: si valutano uno a uno
                else:
                    top = rel_dp.split(os.sep)[0]
                    if top == nome_backup or top not in top_zip:
                        continue
                for fn in files:
                    rel_path = os.path.normpath(os.path.join(rel_dp, fn))
                    if rel_path in nuovi or _conservare(rel_path):
                        continue
                    if os.path.splitext(fn)[1].lower() not in _EXT_CODICE:
                        continue
                    try:
                        os.remove(os.path.join(dp, fn))
                        rimossi.append(rel_path)
                    except OSError:
                        pass
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    esito = {"file": len(copiati), "backup": backup if os.path.isdir(backup) else ""}
    if rimossi:
        esito["rimossi"] = rimossi
    return esito


def _testo_semplice(riga: str) -> str:
    """Toglie la marcatura markdown mantenendo il testo leggibile."""
    s = riga.strip()
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"__(.+?)__", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    # Solo i tag HTML veri: `<cartella dati>` in una nota e' un segnaposto
    # leggibile, non un tag da cancellare.
    s = re.sub(
        r"</?(?:a|b|br|code|details|div|em|hr|i|img|li|ol|p|pre|script|"
        r"span|strong|style|summary|ul)\b[^>]*>",
        "", s, flags=re.IGNORECASE)
    s = s.replace("\\*", "*").replace("\\_", "_")
    return s.strip()


def note_in_blocchi(testo: str) -> list[dict[str, Any]]:
    """Trasforma le note markdown di una release in blocchi per la UI.

    Titoli, punti (anche annidati), paragrafi e blocchi di codice: basta
    per leggere le note scritte su GitHub con un elenco pulito, senza
    interpretare HTML e senza un file changelog separato.
    """
    if not testo:
        return []
    righe = str(testo).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocchi: list[dict[str, Any]] = []
    paragrafo: list[str] = []

    def chiudi_paragrafo() -> None:
        if not paragrafo:
            return
        unito = _testo_semplice(" ".join(paragrafo))
        paragrafo.clear()
        if unito:
            blocchi.append({"tipo": "paragrafo", "testo": unito})

    i = 0
    while i < len(righe):
        riga = righe[i]
        if riga.strip().startswith("```"):
            chiudi_paragrafo()
            i += 1
            codice: list[str] = []
            while i < len(righe) and not righe[i].strip().startswith("```"):
                codice.append(righe[i])
                i += 1
            if i < len(righe):
                i += 1
            if codice:
                blocchi.append({"tipo": "codice",
                                "testo": "\n".join(codice).rstrip()})
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", riga)
        if m:
            chiudi_paragrafo()
            titolo = _testo_semplice(m.group(2))
            # Il titolo di primo livello e' il nome della release, che
            # la scheda mostra gia': ripeterlo sarebbe rumore.
            if titolo and len(m.group(1)) >= 2:
                blocchi.append({"tipo": "titolo", "testo": titolo})
            i += 1
            continue
        mb = re.match(r"^(\s*)[-*+]\s+(.*)$", riga)
        mn = re.match(r"^(\s*)\d+[.)]\s+(.*)$", riga)
        if mb or mn:
            chiudi_paragrafo()
            scelto = mb or mn
            spazi = len(scelto.group(1).replace("\t", "  "))
            voce = _testo_semplice(scelto.group(2))
            if voce:
                blocchi.append({
                    "tipo": "punto", "testo": voce,
                    "livello": 1 if spazi >= 2 else 0,
                })
            i += 1
            continue
        if not riga.strip():
            chiudi_paragrafo()
            i += 1
            continue
        if (re.match(r"^\s*([-*_])\1{2,}\s*$", riga)
                or riga.strip().startswith("<!--")):
            chiudi_paragrafo()
            i += 1
            continue
        testo_riga = riga.lstrip()
        if testo_riga.startswith(">"):
            testo_riga = testo_riga[1:].lstrip()
        paragrafo.append(testo_riga)
        i += 1
    chiudi_paragrafo()
    return blocchi[:250]


def aggiorna(repo: str, token: str | None = None,
             root: str | None = None) -> dict:
    """Controlla, scarica e applica. Torna il resoconto."""
    if token is None:
        token = token_se_disponibile()
    info = controlla(repo, token, root=root)
    if not info["aggiornamento"]:
        return {"aggiornato": False, **info}
    fd, tmpzip = tempfile.mkstemp(suffix=".zip", prefix="orchestra-rel-")
    os.close(fd)
    try:
        info["sha256_calcolato"] = scarica(info["zip_url"], token, tmpzip,
                                          info.get("sha256") or "")
        esito = applica(tmpzip, root)
    finally:
        try:
            os.unlink(tmpzip)
        except OSError:
            pass
    return {"aggiornato": True, **info, **esito}


if __name__ == "__main__":
    # Uso standalone: `python orchestra/update.py --auto --root <dir>`.
    # Non importa l'app di proposito: deve girare anche quando l'app
    # e' rotta (e' proprio allora che serve aggiornare).
    import argparse
    _p = argparse.ArgumentParser(prog="update.py",
                                 description="Aggiorna Orchestra da GitHub.")
    _p.add_argument("--auto", action="store_true",
                    help="aggiorna solo se c'e' una versione nuova")
    _p.add_argument("--check", action="store_true",
                    help="mostra locale/remota senza scaricare")
    _p.add_argument("--repo", default="advers1ty-it/orchestra")
    _p.add_argument("--root", default=None,
                    help="cartella installazione (default: directory corrente)")
    _p.add_argument("--token", default=None)
    _a = _p.parse_args()
    _root = os.path.abspath(_a.root or os.getcwd())
    try:
        if _a.check:
            _info = controlla(_a.repo, _a.token, root=_root)
            print(f"locale {_info['locale']} · remota {_info['remota']}"
                  + (" · AGGIORNAMENTO DISPONIBILE" if _info["aggiornamento"]
                     else " · aggiornato"))
        elif _a.auto:
            _info = controlla(_a.repo, _a.token, root=_root)
            if not _info["aggiornamento"]:
                print(f"già aggiornato ({_info['locale']})")
            else:
                print(f"aggiornamento {_info['locale']} -> {_info['remota']}...")
                _esito = aggiorna(_a.repo, _a.token, root=_root)
                print(f"aggiornato alla {_esito['remota']} ({_esito['file']} file)")
                for _r in _esito.get("rimossi") or []:
                    print(f"  rimosso obsoleto: {_r}")
        else:
            _esito = aggiorna(_a.repo, _a.token, root=_root)
            if not _esito["aggiornato"]:
                print(f"già aggiornato ({_esito['locale']})")
            else:
                print(f"aggiornato {_esito['locale']} -> {_esito['remota']} "
                      f"({_esito['file']} file)")
    except UpdateError as _e:
        print(f"update: {_e}", file=sys.stderr)
        sys.exit(1)
