"""Lo strato semantico sopra l'indice: parole diverse, stesso fatto.

Il difetto che questa suite difende: la ricerca era solo lessicale. Chi
chiede "come si pubblica una modifica?" non trovava "il deploy passa da
GitHub Actions", perché le due frasi non condividono una parola. Un
indice che risponde bene solo a chi ha già in mente la parola esatta non
è una memoria: è un `grep`.

Qui si prova che:

1. la ricerca lessicale da sola NON trova il fatto (il difetto c'è);
2. la ricerca ibrida lo trova, e lo mette primo;
3. le parole diverse funzionano anche per la morfologia (falliva/fallisce)
   e per i gruppi di concetti (test/controlli/suite);
4. `memory.md` non viene toccato da una ricerca: la verità resta il file;
5. i vettori sono derivati: si rigenerano da zero se l'indice si perde, e
   si rifanno se cambia il modello (`modello` dentro la tabella);
6. il filtro di progetto vale anche per la parte semantica, altrimenti
   l'indice restituirebbe fatti di un altro progetto per "vicinanza".

Niente rete: l'embedder è quello locale, deterministico.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from array import array

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

# La cartella dati dei test, PRIMA di importare orchestra: `memoria()` e
# `indice_memoria()` sono singleton, e senza questo un test potrebbe
# scrivere nella memoria di chi lo lancia.
os.environ["ORCHESTRA_HOME"] = tempfile.mkdtemp(prefix="orch-test-sem-")
# Un modello HTTP configurato per sbaglio nella shell non deve far
# partire una chiamata di rete da un test.
os.environ.pop("ORCHESTRA_EMBED_MODEL", None)

from orchestra import embeddings as emb_mod                # noqa: E402
from orchestra import memoria as memoria_mod               # noqa: E402
from orchestra import memoria_indice as indice_mod         # noqa: E402

PASS, FAIL = [], []


def check(nome: str, cond: bool, dettaglio: str = "") -> None:
    (PASS if cond else FAIL).append(nome)
    print(f"  {'OK  ' if cond else 'FAIL'} {nome}"
          + (f" — {dettaglio}" if dettaglio and not cond else ""))


FATTI = [
    "Il deploy passa da GitHub Actions: un push su master va in produzione.",
    "La suite si interrompe durante i controlli di integrazione.",
    "Il modello di default per i turni lunghi e' quello con il contesto grande.",
]


def nuova_memoria(righe: list[str]) -> memoria_mod.Memoria:
    cartella = tempfile.mkdtemp(prefix="orch-sem-")
    percorso = os.path.join(cartella, "memory.md")
    with open(percorso, "w", encoding="utf-8") as f:
        f.write("# Memoria\n\n## Fatti\n\n")
        for riga in righe:
            f.write(f"- {riga}\n")
    return memoria_mod.Memoria(percorso=percorso)


def nuovo_indice(m: memoria_mod.Memoria) -> indice_mod.IndiceMemoria:
    return indice_mod.IndiceMemoria(
        sorgente=m,
        percorso=os.path.join(os.path.dirname(m.percorso), "indice.db"))


def testi(righe: list[dict]) -> list[str]:
    return [r["testo"] for r in righe]


def main() -> None:
    print("== embedder locale ==")
    check("ha un nome versionato", emb_mod.EmbedderLocale.nome == "locale-it-v1")
    a = emb_mod.vettore_locale("la build falliva")
    b = emb_mod.vettore_locale("la build fallisce")
    c = emb_mod.vettore_locale("il gatto dorme sul divano")
    check("normalizzato", abs(sum(x * x for x in a) - 1.0) < 1e-5)
    check("deterministico", a.tobytes() == emb_mod.vettore_locale(
        "la build falliva").tobytes())
    check("falliva ~ fallisce", emb_mod.coseno(a, b) > emb_mod.coseno(a, c),
          f"{emb_mod.coseno(a, b):.3f} vs {emb_mod.coseno(a, c):.3f}")
    check("deploy ~ pubblicare",
          emb_mod.coseno(emb_mod.vettore_locale("come si pubblica"),
                         emb_mod.vettore_locale("il deploy")) > 0.1)

    m = nuova_memoria(FATTI)
    ind = nuovo_indice(m)
    with open(m.percorso, "rb") as f:
        prima = f.read()

    print("== i vettori sono derivati ==")
    # `_inserisci` scrive il vettore con la riga, quindi a indice
    # ricostruito ci sono gia' e non serve chiederli all'apertura.
    righe_fatti = ind._conn.execute("SELECT COUNT(*) c FROM fatti").fetchone()["c"]
    righe_vett = ind._conn.execute("SELECT COUNT(*) c FROM vettori").fetchone()["c"]
    check("un vettore per ogni chunk", righe_fatti == righe_vett,
          f"{righe_vett} vettori su {righe_fatti} righe")
    modello = ind._conn.execute(
        "SELECT DISTINCT modello FROM vettori").fetchone()["modello"]
    check("il modello e' scritto accanto al vettore",
          modello == emb_mod.EmbedderLocale.nome, modello)

    # Il punto che li garantisce e' la ricerca, non l'apertura: se i
    # vettori spariscono mentre i fatti restano, li rifa' la prima
    # ricerca semantica.
    ind._conn.execute("DELETE FROM vettori")
    ind._conn.commit()
    rigenerate = ind.cerca("come si pubblica una modifica?")
    righe_vett = ind._conn.execute("SELECT COUNT(*) c FROM vettori").fetchone()["c"]
    check("vettori buttati -> la ricerca li rifa'",
          bool(rigenerate) and righe_vett == righe_fatti,
          f"{righe_vett} vettori su {righe_fatti} righe")

    print("== parole diverse, stesso fatto ==")
    domanda = "come si pubblica una modifica?"
    solo_lessico = ind.cerca(domanda, semantica=False)
    check("il lessico da solo non lo trova", not solo_lessico,
          str(testi(solo_lessico)))
    ibride = ind.cerca(domanda)
    check("la ricerca ibrida lo trova", bool(ibride), str(testi(ibride)))
    check("e lo mette primo", bool(ibride) and "GitHub Actions" in ibride[0]["testo"],
          str(testi(ibride)[:1]))

    domanda2 = "il test falliva durante la verifica"
    check("il lessico non trova 'suite ... controlli'",
          not ind.cerca(domanda2, semantica=False))
    trovate2 = ind.cerca(domanda2)
    check("la semantica trova il fatto sui controlli",
          bool(trovate2) and "controlli" in trovate2[0]["testo"],
          str(testi(trovate2)[:1]))

    print("== la parola esatta resta prima ==")
    esatte = ind.cerca("GitHub Actions")
    check("chi cerca il termine esatto lo trova primo",
          bool(esatte) and "GitHub Actions" in esatte[0]["testo"],
          str(testi(esatte)[:1]))

    print("== il file resta la verita' ==")
    with open(m.percorso, "rb") as f:
        dopo = f.read()
    check("una ricerca non tocca memory.md", prima == dopo)
    check("il file contiene ancora tutto",
          all(fatto in dopo.decode("utf-8") for fatto in FATTI))

    print("== i vettori si rifanno ==")
    ind.chiudi()
    os.remove(os.path.join(os.path.dirname(m.percorso), "indice.db"))
    ind2 = nuovo_indice(m)
    with open(m.percorso, "rb") as f:
        dopo_ricostruzione = f.read()
    check("una ricostruzione non tocca memory.md", prima == dopo_ricostruzione)
    con_vettori = ind2._conn.execute(
        "SELECT COUNT(*) c FROM vettori").fetchone()["c"]
    con_fatti = ind2._conn.execute("SELECT COUNT(*) c FROM fatti").fetchone()["c"]
    check("indice perso -> vettori rigenerati dal file",
          con_vettori == con_fatti and con_vettori > 0,
          f"{con_vettori} su {con_fatti}")

    print("== cambio di modello -> vettori rifatti ==")

    class EmbedderFinto:
        nome = "finto-v1"

        def embed(self, testi_: list[str]):
            return [array("f", [1.0] + [0.0] * 7) for _ in testi_]

    ind2._embedder = EmbedderFinto()
    ind2._assicura_vettori()
    modelli = [r["modello"] for r in ind2._conn.execute(
        "SELECT DISTINCT modello FROM vettori")]
    check("resta un solo spazio vettoriale", modelli == ["finto-v1"], str(modelli))
    check("e copre tutti i fatti",
          ind2._conn.execute("SELECT COUNT(*) c FROM vettori").fetchone()["c"]
          == con_fatti)

    print("== il progetto vale anche per la semantica ==")
    m3 = nuova_memoria([
        "Il deploy del sito del ristorante passa da GitHub Actions.",
        "Il deploy del gestionale interno passa da un server locale "
        "[progetto:gestionale]",
    ])
    ind3 = nuovo_indice(m3)
    trovate3 = ind3.cerca("come si pubblica una modifica?", progetto="sito")
    check("il fatto di un altro progetto non esce per vicinanza",
          bool(trovate3) and all("gestionale" not in r["testo"] for r in trovate3),
          str(testi(trovate3)))
    check("ma il fatto giusto esce",
          any("ristorante" in r["testo"] for r in trovate3), str(testi(trovate3)))
    print("== una riapertura a indice caldo non ricostruisce ==")
    ricostruzioni = {"n": 0}
    orig_ricostruisci = indice_mod.IndiceMemoria.ricostruisci

    def ricostruisci_contatore(self_):
        ricostruzioni["n"] += 1
        return orig_ricostruisci(self_)

    indice_mod.IndiceMemoria.ricostruisci = ricostruisci_contatore
    caldo = nuovo_indice(m)
    check("indice caldo: nessuna ricostruzione", ricostruzioni["n"] == 0,
          f"{ricostruzioni['n']} ricostruzioni")
    caldo.chiudi()

    # L'auto-riparazione resta: indice svuotato a mano -> ricostruzione.
    svuotato = nuovo_indice(m)
    svuotato._conn.execute("DELETE FROM fatti")
    svuotato._conn.commit()
    svuotato.chiudi()
    ricostruzioni["n"] = 0
    riparato = nuovo_indice(m)
    check("indice svuotato: ricostruisce", ricostruzioni["n"] == 1,
          f"{ricostruzioni['n']} ricostruzioni")
    riparato.chiudi()
    indice_mod.IndiceMemoria.ricostruisci = orig_ricostruisci

    print("== indice con lo schema vecchio dei vettori ==")
    # Il difetto: `CREATE TABLE IF NOT EXISTS` non tocca una tabella che
    # c'e' gia'. Un `memoria.db` nato prima che `vettori` avesse
    # `testo` restava cosi', `_salva_vettore` moriva su "no such
    # column: testo" e la memoria ripiegava sul file per sempre — 11 s a
    # ogni messaggio, in silenzio. L'indice e' derivato: si butta e si
    # rifa' invece di lasciare la memoria senza indice.
    cartella_vecchia = tempfile.mkdtemp(prefix="orch-sem-vecchi-")
    percorso_vecchio = os.path.join(cartella_vecchia, "indice.db")
    conn = sqlite3.connect(percorso_vecchio)
    conn.execute("CREATE TABLE vettori (parola TEXT PRIMARY KEY, "
                 "valore BLOB)")
    conn.execute("INSERT INTO vettori VALUES ('vecchio', x'00')")
    conn.commit()
    conn.close()
    vecchio = indice_mod.IndiceMemoria(sorgente=m, percorso=percorso_vecchio)
    colonne_vecchie = {r["name"] for r in vecchio._conn.execute(
        "PRAGMA table_info(vettori)").fetchall()}
    righe_vecchie = vecchio._conn.execute(
        "SELECT COUNT(*) c FROM vettori").fetchone()["c"]
    check("tabella vettori vecchia -> rifatta col testo",
          "testo" in colonne_vecchie and righe_vecchie > 0,
          f"colonne={sorted(colonne_vecchie)}, righe={righe_vecchie}")
    vecchio.chiudi()

    ind3.chiudi()
    ind2.chiudi()

    print(f"\nPASS {len(PASS)} FAIL {len(FAIL)}")
    if FAIL:
        print("FALLITI: " + ", ".join(FAIL))
        sys.exit(1)


if __name__ == "__main__":
    main()
