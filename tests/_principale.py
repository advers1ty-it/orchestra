"""Il runner minimo per le suite scritte in stile pytest.

Alcune suite definiscono funzioni `test_*` ma non hanno un `main`: sono
pensate per pytest, che qui non c'e'. Eseguite come script importano e
basta — nessuna asserzione gira, l'exit e' 0, e il runner legge quello 0
come "verde". Un verde finto e' peggio di un test assente, perche' nessuno
lo va a controllare.

`principale(globals())` esegue le funzioni `test_*` del modulo chiamante,
stampa lo stesso riepilogo delle altre suite e restituisce l'exit code:
0 se sono passate tutte, 1 se ne e' fallita almeno una.

Stava copiato in quattro file, identico riga per riga. Quattro copie
vogliono dire quattro posti da correggere quando il formato del riepilogo
cambia; qui c'e' una sola implementazione, e i file la chiamano.
"""

import sys


def principale(nomi: dict) -> int:
    """Esegue le funzioni `test_*` di `nomi` (i globals del chiamante).

    `nome` e' il nome della funzione, non quello del file: cosi' il
    riepilogo dice quale caso e' caduto senza doverlo cercare.
    """
    funzioni = sorted(
        (nome, f) for nome, f in nomi.items()
        if nome.startswith("test_") and callable(f)
    )
    falliti = []
    for nome, funzione in funzioni:
        try:
            funzione()
            print(f"  OK   {nome}")
        except Exception as errore:  # noqa: BLE001 - il verdetto e' il punto
            falliti.append(nome)
            print(f"  FAIL {nome} — {type(errore).__name__}: {errore}")
    print(f"\nPASS {len(funzioni) - len(falliti)}  FAIL {len(falliti)}")
    if falliti:
        print("FALLITI:", falliti)
    return 1 if falliti else 0


if __name__ == "__main__":
    # Eseguito da solo non ha un modulo chiamante: lo si dice invece di
    # stampare un "PASS 0 FAIL 0" che sembrerebbe un verde.
    print("Questo e' un helper: si usa da una suite, "
          "con principale(globals()).")
    sys.exit(2)
