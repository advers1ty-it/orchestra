"""Pulizia dei file temporanei creati dall'agente.

- La cartella temporanea dell'istanza (`tmp/agente` nella cartella dati)
  contiene screenshot e catture. All'avvio del server i file piu' vecchi di
  `ORCHESTRA_PULIZIA_GIORNI` giorni (default 7; `0` disattiva) si rimuovono
  da soli.
- Il registro (`file_agente.json` nella cartella dati) annota i file creati
  o scaricati dall'agente nel progetto. Non si cancellano da soli.
- La pulizia su richiesta (tool `pulizia` e comando CLI `pulizia`) elenca
  prima e cancella solo con conferma.
"""

from __future__ import annotations

import json
import os
import re
import stat
import threading
import time
from pathlib import Path
from typing import Any, Iterable

NOME_MANIFEST = "file_agente.json"
GIORNI_PREDEFINITI = 7
TIPI = ("creato", "scaricato", "screenshot", "temporaneo")

_LOCK = threading.RLock()
_RADICE_APP = Path(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))).resolve()

# Cartelle che una pulizia non attraversa e file dell'app che non si toccano,
# anche quando la cartella di lavoro e' quella di installazione.
_CARTELLE_ESCLUSE = frozenset({
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__",
    "orchestra", "tests", "tools", "installer", "skills", "council_data",
    ".github", "Python", ".freebuff", ".orchestra", "_bench", "_interno",
    "_probe", "_delega_prova", "_nodewrap", "plans", "sessions",
    ".cloud-attachments", ".mypy_cache", ".pytest_cache", ".ruff_cache",
})

_FILE_APP = frozenset({
    "readme.md", "ai-act.md", "license", "pyproject.toml",
    "lint-baseline.json", ".artificial_analysis.json", ".gitignore",
    ".gitattributes", "orchestra.cmd", "orchestra.sh", "avvia-orchestra.bat",
    "avvia-orchestra.sh", "kill_ports.py", "registra-cli.cmd",
    "_mem_block.js", "agents.md", "claude.md", "requirements.txt",
    "requirements-dev.txt",
})

_PREFISSI_APP = (("release-notes-", ".md"), ("orchestra-", ".zip"))

_NOMI_PROTETTI = frozenset({
    ".env", ".env.local", ".env.production", "id_rsa", "id_dsa",
    "id_ecdsa", "id_ed25519", "credentials", ".netrc", ".npmrc",
    ".git-credentials", "win.ini", "token.txt", "nous_auth.json",
    ".remote_state.json",
})

_ESTENSIONI_IMMAGINE = frozenset({
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp",
})


def _norm(p: Path | str) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def _dentro(p: Path | str, base: Path | str) -> bool:
    try:
        p_n = _norm(p)
        base_n = _norm(base)
        return p_n == base_n or p_n.startswith(base_n + os.sep)
    except (OSError, ValueError):
        return False


def _file_app(nome: str) -> bool:
    return nome in _FILE_APP or any(
        nome.startswith(prefisso) and nome.endswith(suffisso)
        for prefisso, suffisso in _PREFISSI_APP)


def _e_protetto(p: Path) -> bool:
    """Vero se il file e' un segreto, un file dell'app o sta nel suo codice."""
    nome = p.name.lower()
    if nome.startswith(".env") or nome in _NOMI_PROTETTI:
        return True
    if not _dentro(p, _RADICE_APP):
        return False
    try:
        rel = p.resolve().relative_to(_RADICE_APP)
    except (OSError, ValueError):
        return False
    if len(rel.parts) == 1:
        return _file_app(nome)
    return bool(rel.parts) and rel.parts[0] in _CARTELLE_ESCLUSE


def _e_regolare(p: Path) -> bool:
    try:
        return stat.S_ISREG(os.lstat(p).st_mode)
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Cartella temporanea dell'istanza
# ---------------------------------------------------------------------------

def cartella_temporanea() -> Path:
    """La cartella dove l'agente scrive screenshot e file di servizio."""
    from .dati import cartella_dati

    p = Path(cartella_dati()) / "tmp" / "agente"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _nome_pulito(nome: str) -> str:
    """Solo un nome di file, mai un percorso: niente uscite dalla cartella."""
    testo = str(nome or "").replace("\\", "/")
    nome_file = os.path.basename(testo)
    nome_file = re.sub(r'[\x00-\x1f<>:"|?*]', "_", nome_file).strip(" .")
    if not nome_file or nome_file in (".", ".."):
        return "file"
    return nome_file


def e_temporaneo(percorso: Path | str) -> bool:
    """Vero se `percorso` sta nella cartella temporanea dell'istanza."""
    try:
        p = Path(percorso).resolve()
        return _dentro(p, cartella_temporanea().resolve())
    except (OSError, RuntimeError, ValueError):
        return False


def percorso_temporaneo(nome: str) -> Path:
    """Il percorso di un file temporaneo, con il solo nome ripulito."""
    return cartella_temporanea() / _nome_pulito(nome)


# ---------------------------------------------------------------------------
# Registro dei file creati dall'agente
# ---------------------------------------------------------------------------

def _manifest_path() -> Path:
    from .dati import percorso

    return Path(percorso(NOME_MANIFEST))


def _leggi_manifest() -> list[dict[str, Any]]:
    try:
        with open(_manifest_path(), encoding="utf-8") as f:
            dati = json.load(f)
    except (OSError, ValueError):
        return []
    voci = dati.get("file") if isinstance(dati, dict) else dati
    if not isinstance(voci, list):
        return []
    return [v for v in voci if isinstance(v, dict) and v.get("percorso")]


def _salva_manifest(voci: list[dict[str, Any]]) -> None:
    p = _manifest_path()
    tmp = str(p) + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"versione": 1, "file": voci}, f,
                      ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def registra(percorso: Path | str, tipo: str) -> bool:
    """Segna un file come creato dall'agente. Non solleva mai."""
    try:
        if tipo not in TIPI:
            return False
        p = Path(percorso).resolve()
        if _e_protetto(p):
            return False
        voce = {"percorso": str(p), "tipo": tipo}
        with _LOCK:
            voci = _leggi_manifest()
            chiave = _norm(p)
            voci = [v for v in voci
                    if _norm(str(v.get("percorso") or "")) != chiave]
            voci.append(voce)
            # Tetto: si tengono le voci piu' recenti. Un file vecchio senza
            # voce resta nel disco; la scansione per estensioni lo trova.
            _salva_manifest(voci[-5000:])
        return True
    except Exception:  # noqa: BLE001 - il registro non ferma chi scrive
        return False


def _dimentica(percorso: Path | str) -> bool:
    with _LOCK:
        voci = _leggi_manifest()
        chiave = _norm(percorso)
        nuove = [v for v in voci
                 if _norm(str(v.get("percorso") or "")) != chiave]
        if len(nuove) != len(voci):
            _salva_manifest(nuove)
            return True
        return False


# ---------------------------------------------------------------------------
# Candidati e pulizia
# ---------------------------------------------------------------------------

def _tipi_scelti(tipo: str) -> set[str] | None:
    grezzo = (tipo or "").strip().lower()
    if not grezzo or grezzo == "tutti":
        return None
    scelti: set[str] = set()
    for parte in grezzo.split(","):
        nome = parte.strip()
        if not nome:
            continue
        if nome not in TIPI:
            raise ValueError(
                f"tipo sconosciuto: {nome} (ammessi: {', '.join(TIPI)} o tutti)")
        scelti.add(nome)
    return scelti or None


def _estensioni_scelte(estensioni: str | Iterable[str] | None) -> set[str]:
    if not estensioni:
        return set()
    parti = ([estensioni] if isinstance(estensioni, str)
             else list(estensioni))
    out: set[str] = set()
    for parte in parti:
        for voce in str(parte).split(","):
            nome = voce.strip().lower().lstrip("*.")
            if nome:
                out.add("." + nome)
    return out


def _voce(p: Path, tipo: str, adesso: float) -> dict[str, Any]:
    try:
        info = os.stat(p)
        byte = int(info.st_size)
        mtime = float(info.st_mtime)
    except OSError:
        byte, mtime = 0, 0.0
    return {
        "percorso": str(p),
        "tipo": tipo,
        "byte": byte,
        "mtime": mtime,
        "eta_giorni": max(0.0, (adesso - mtime) / 86400.0),
    }


def _percorso_esplicito(radice: Path, grezzo: str) -> Path:
    p = Path(grezzo)
    if not p.is_absolute():
        p = radice / p
    if p.is_symlink():
        raise ValueError(f"collegamento simbolico non ammesso: {grezzo}")
    p = p.resolve()
    if not (_dentro(p, radice) or e_temporaneo(p)):
        raise ValueError(f"fuori dalla cartella di lavoro: {grezzo}")
    if _e_protetto(p):
        raise ValueError(f"file protetto: {grezzo}")
    return p


def _scorri_per_estensioni(base: Path, est: set[str],
                           ricorsivo: bool) -> list[Path]:
    trovate: list[Path] = []
    if ricorsivo:
        for cartella, cartelle, nomi in os.walk(base):
            cartelle[:] = [d for d in cartelle
                           if d not in _CARTELLE_ESCLUSE
                           and not d.startswith(".")]
            for nome in nomi:
                p = Path(cartella) / nome
                if p.suffix.lower() in est:
                    trovate.append(p)
    else:
        try:
            with os.scandir(base) as it:
                for voce in it:
                    p = Path(voce.path)
                    if p.suffix.lower() in est:
                        trovate.append(p)
        except OSError:
            pass
    return trovate


def candidati(radice: Path | str, *, giorni: int = GIORNI_PREDEFINITI,
              tipo: str = "tutti", estensioni: str | Iterable[str] | None = None,
              cartella: str = "", ricorsivo: bool = False,
              file: Iterable[str] | None = None,
              adesso: float | None = None) -> list[dict[str, Any]]:
    """I file che la pulizia toglierebbe, senza toccare il disco."""
    radice = Path(radice).resolve()
    adesso = time.time() if adesso is None else float(adesso)
    try:
        giorni_int = max(0, int(giorni))
    except (TypeError, ValueError) as e:
        raise ValueError("giorni deve essere un numero intero") from e
    limite = adesso - giorni_int * 86400 if giorni_int > 0 else adesso + 1
    tipi = _tipi_scelti(tipo)
    est = _estensioni_scelte(estensioni)

    trovate: dict[str, dict[str, Any]] = {}

    def aggiungi(p: Path, tipo_voce: str, *, controlla_eta: bool = True,
                 controlla_estensione: bool = False) -> None:
        if p.is_symlink():
            return
        p = p.resolve()
        if not _e_regolare(p) or _e_protetto(p):
            return
        if not (_dentro(p, radice) or e_temporaneo(p)):
            return
        if controlla_estensione and p.suffix.lower() not in est:
            return
        if controlla_eta:
            try:
                if os.stat(p).st_mtime > limite:
                    return
            except OSError:
                return
        chiave = _norm(p)
        if chiave not in trovate:
            trovate[chiave] = _voce(p, tipo_voce, adesso)

    voci_esplicite = [str(x) for x in (file or []) if str(x or "").strip()]
    if voci_esplicite:
        for grezzo in voci_esplicite:
            aggiungi(_percorso_esplicito(radice, grezzo), "esplicito",
                     controlla_eta=False)
        return sorted(trovate.values(), key=lambda v: v["percorso"])

    base = radice
    if (cartella or "").strip():
        base = (radice / str(cartella).strip()).resolve()
        if not _dentro(base, radice) or not base.is_dir():
            raise ValueError(f"cartella non valida dentro la radice: {cartella}")

    # 1) Registro: file creati o scaricati dall'agente.
    for v in _leggi_manifest():
        tipo_v = str(v.get("tipo") or "")
        if tipo_v not in TIPI or (tipi is not None and tipo_v not in tipi):
            continue
        p = Path(str(v.get("percorso") or ""))
        if not _dentro(p, base):
            continue
        if est and p.suffix.lower() not in est:
            continue
        aggiungi(p, tipo_v)

    # 2) Scansione per estensioni, anche per file non registrati (per esempio
    #    quelli lasciati da versioni precedenti).
    if est and (tipi is None or "temporaneo" in tipi):
        for p in _scorri_per_estensioni(base, est, ricorsivo):
            aggiungi(p, "temporaneo", controlla_eta=True,
                     controlla_estensione=True)

    # 3) La cartella temporanea dell'istanza: screenshot e file di servizio.
    if not cartella and (tipi is None or tipi & {"screenshot", "temporaneo"}):
        tmp = cartella_temporanea()
        for cart, _cartelle, nomi in os.walk(tmp):
            for nome in nomi:
                p = Path(cart) / nome
                tipo_v = ("screenshot" if p.suffix.lower() in _ESTENSIONI_IMMAGINE
                          else "temporaneo")
                if tipi is not None and tipo_v not in tipi:
                    continue
                if est and p.suffix.lower() not in est:
                    continue
                aggiungi(p, tipo_v)

    return sorted(trovate.values(), key=lambda v: v["percorso"])


def pulisci(radice: Path | str, *, giorni: int = GIORNI_PREDEFINITI,
            tipo: str = "tutti", estensioni: str | Iterable[str] | None = None,
            cartella: str = "", ricorsivo: bool = False,
            file: Iterable[str] | None = None, applica: bool = False,
            adesso: float | None = None) -> dict[str, Any]:
    """Elenca (e con `applica=True` cancella) i file temporanei."""
    radice_p = Path(radice).resolve()
    voci = candidati(
        radice_p, giorni=giorni, tipo=tipo, estensioni=estensioni,
        cartella=cartella, ricorsivo=ricorsivo, file=file, adesso=adesso)
    esito: dict[str, Any] = {
        "candidati": voci,
        "rimossi": [],
        "errori": [],
        "byte": 0,
        "applica": bool(applica),
    }
    if not applica:
        esito["byte"] = sum(int(v.get("byte") or 0) for v in voci)
        return esito
    for v in voci:
        p = Path(str(v["percorso"]))
        try:
            # Ricontrollo al momento della cancellazione: il file potrebbe
            # essere cambiato dopo l'anteprima.
            if p.is_symlink() or not _e_regolare(p) or _e_protetto(p):
                continue
            if not (_dentro(p, radice_p) or e_temporaneo(p)):
                continue
            byte = int(os.stat(p).st_size)
            os.unlink(p)
            _dimentica(p)
            esito["rimossi"].append(str(p))
            esito["byte"] += byte
        except OSError as e:
            esito["errori"].append(f"{p}: {e}")
    return esito


def _rimuovi_cartelle_vuote(cartella: Path) -> None:
    try:
        for cart, _sotto, _nomi in os.walk(cartella, topdown=False):
            p = Path(cart)
            if p != cartella:
                try:
                    p.rmdir()
                except OSError:
                    pass
    except OSError:
        pass


def automatica(adesso: float | None = None) -> dict[str, Any]:
    """Rimuove i file vecchi dalla cartella temporanea dell'istanza.

    Si chiama all'avvio del server. Non solleva mai.
    `ORCHESTRA_PULIZIA_GIORNI=0` la spegne.
    """
    try:
        grezzo = (os.environ.get("ORCHESTRA_PULIZIA_GIORNI") or "").strip()
        giorni = GIORNI_PREDEFINITI
        if grezzo:
            try:
                giorni = max(0, int(grezzo))
            except ValueError:
                pass
        if giorni == 0:
            return {"attiva": False, "giorni": 0, "rimossi": [],
                    "errori": [], "byte": 0}
        tmp = cartella_temporanea()
        adesso = time.time() if adesso is None else float(adesso)
        limite = adesso - giorni * 86400
        rimossi: list[str] = []
        errori: list[str] = []
        byte = 0
        for cart, _cartelle, nomi in os.walk(tmp):
            for nome in nomi:
                p = Path(cart) / nome
                if not _e_regolare(p) or _e_protetto(p):
                    continue
                try:
                    info = os.stat(p)
                    if info.st_mtime > limite:
                        continue
                    os.unlink(p)
                    byte += int(info.st_size)
                    rimossi.append(str(p))
                except OSError as e:
                    errori.append(f"{p}: {e}")
        _rimuovi_cartelle_vuote(tmp)
        return {"attiva": True, "giorni": giorni, "rimossi": rimossi,
                "errori": errori, "byte": byte}
    except Exception as e:  # noqa: BLE001 - all'avvio non si cade per questo
        return {"attiva": False, "giorni": 0, "rimossi": [],
                "errori": [f"{type(e).__name__}: {e}"], "byte": 0}


def formatta_elenco(voci: list[dict[str, Any]],
                    radice: Path | str | None = None) -> str:
    if not voci:
        return "Nessun file temporaneo da pulire."
    base = Path(radice).resolve() if radice else None
    righe = []
    for v in voci[:80]:
        p = Path(str(v["percorso"]))
        try:
            nome = str(p.relative_to(base)) if base and _dentro(p, base) else str(p)
        except ValueError:
            nome = str(p)
        kb = int(v.get("byte") or 0) / 1024
        righe.append(
            f"  {nome}  [{v.get('tipo', 'file')}, "
            f"{v.get('eta_giorni', 0):.1f} giorni, {kb:.1f} KB]")
    if len(voci) > 80:
        righe.append(f"  ... e altri {len(voci) - 80} file")
    totale_kb = sum(int(v.get("byte") or 0) for v in voci) / 1024
    righe.append(f"Totale: {len(voci)} file, {totale_kb:.1f} KB.")
    return "\n".join(righe)


def formatta_esito(esito: dict[str, Any],
                   radice: Path | str | None = None) -> str:
    voci = esito.get("candidati") or []
    if not esito.get("applica"):
        if not voci:
            return "Nessun file temporaneo da pulire."
        return (formatta_elenco(voci, radice)
                + "\nAnteprima: nessun file cancellato. "
                  "Serve conferma per pulire.")
    rimossi = esito.get("rimossi") or []
    errori = esito.get("errori") or []
    kb = max(0, int(esito.get("byte") or 0)) / 1024
    testo = f"Rimossi {len(rimossi)} file ({kb:.1f} KB)."
    if errori:
        testo += "\nNon rimossi:\n" + "\n".join(
            f"  {e}" for e in errori[:20])
    return testo
