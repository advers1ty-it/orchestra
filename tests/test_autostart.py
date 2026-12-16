"""L'avvio automatico: la voce deve nominare un programma che esiste.

Il caso che ha motivato questo file, il 6/11/2026: la voce nella chiave Run
c'era, il pannello diceva "attivo", e al login Windows rispondeva "Unable to
create process using 'D:\\orchestra\\tests\\_probe5\\Python\\pythoncore-3.15-64\\
python.exe'". Il comando registrato invocava `py -3`, e su quella macchina il
launcher `py` puntava a un Python sparito. Uno stato che dice "attivo" mentre
l'avvio non parte e' peggio di nessuno stato: chi legge crede di aver finito.

Qui si verifica la forma del comando, non Windows: il registro e i file
.desktop si provano in modo isolato, con un registro finto e cartelle
temporanee.
"""

import os
import shutil
import sys
import tempfile
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import orchestra.autostart as as_mod

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'OK  ' if cond else 'FAIL'} {name}"
          + (f" — {detail}" if detail and not cond else ""))


print("\n[1] il comando nomina l'interprete che sta eseguendo Orchestra")
cmd = as_mod._comando()
radice = os.path.dirname(os.path.dirname(os.path.abspath(as_mod.__file__)))
if as_mod.LINUX:
    check("c'e' il launcher o il modulo",
          "Avvia-Orchestra.sh" in cmd or "orchestra.cli" in cmd, cmd[:160])
    check("non passa da PowerShell", "-FilePath" not in cmd, cmd[:120])
    check("non apre il browser al login", "--no-browser" in cmd, cmd[:160])
    check("la cartella e' quella dell'installazione", radice in cmd, cmd[:160])
    check("estrae il programma dal comando Linux",
          as_mod._programma_linux(cmd) != "", cmd[:160])
else:
    check("c'e' un -FilePath", "-FilePath" in cmd, cmd[:120])
    check("e' sys.executable", as_mod._interprete_registrato(cmd) == sys.executable,
          as_mod._interprete_registrato(cmd) + " vs " + sys.executable)
    # `-3` va cercato come ARGOMENTO (tra apici), non come sottostringa:
    # un interprete installato in `...\cpython-3.13\python.exe` contiene
    # "-3" nel percorso, e il controllo diventava rosso su una macchina
    # dove il comando era giusto.
    check("non passa dal launcher py",
          "FilePath 'py'" not in cmd and "'-3" not in cmd, cmd[:120])
    check("porta con se' la cartella di Orchestra", "-WorkingDirectory" in cmd,
          cmd[:200])
    check("la cartella e' quella dell'installazione", radice in cmd, radice)
    check("avvia il server senza aprire il browser",
          "'--no-browser'" in cmd and "'web'" in cmd, cmd[:200])
    check("scrive su un log e su un log d'errore",
          "orchestra.log" in cmd and "orchestra.err.log" in cmd, cmd[:200])

print("\n[2] il percorso si estrae da solo, e un percorso sparito si vede")
def _problema_di(comando):
    return as_mod.problema_del_comando(comando)

if as_mod.WINDOWS:
    finto = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "_probe_autostart", "python.exe")
    comando_morto = ("powershell -NoProfile -Command \"Start-Process -FilePath '%s' "
                     "-ArgumentList @('-m','orchestra.cli') -WorkingDirectory '%s'\""
                     % (finto, radice))
    check("estrazione del -FilePath",
          as_mod._interprete_registrato(comando_morto) == finto,
          as_mod._interprete_registrato(comando_morto))
    check("senza -FilePath non si inventa un percorso",
          as_mod._interprete_registrato("powershell -Command \"niente\"") == "")
    check("un interprete sparito e' un problema dichiarato",
          _problema_di(comando_morto).startswith("il programma registrato non esiste piu'"),
          _problema_di(comando_morto))
    comando_senza_cartella = ("powershell -Command \"Start-Process -FilePath '%s' "
                              "-ArgumentList @('-m','orchestra.cli')\"" % sys.executable)
    check("una voce senza cartella di lavoro e' un problema dichiarato",
          "cartella" in _problema_di(comando_senza_cartella),
          _problema_di(comando_senza_cartella))
else:
    check("estrae il programma dal comando Linux",
          bool(as_mod._programma_linux(cmd)), cmd[:160])
    check("un programma sparito e' un problema dichiarato",
          _problema_di('env "%s" -m orchestra.cli web' % os.path.join(radice, "sparito")).startswith("il programma registrato non esiste piu'"),
          _problema_di('env "%s" -m orchestra.cli web' % os.path.join(radice, "sparito")))

check("il comando appena scritto non ha problemi", _problema_di(cmd) == "",
      _problema_di(cmd))

print("\n[3] percorsi con spazi e apostrofi, e cartelle non scrivibili")
if as_mod.WINDOWS:
    # PowerShell chiude le stringhe con l'apice singolo: dentro un percorso
    # l'apice va raddoppiato, altrimenti il comando finisce li' e il resto
    # diventa spazzatura. Verificato a mano il 6/11/2026 su un percorso vero
    # ("Temp\\prova avvio\\o'brien"): senza raddoppio PowerShell risponde
    # "Carattere di terminazione mancante", con il raddoppio il file di log
    # viene creato e il processo parte.
    check("l'apice singolo si raddoppia",
          as_mod._citato(r"C:\una cartella\o'brien") == r"'C:\una cartella\o''brien'",
          as_mod._citato(r"C:\una cartella\o'brien"))
    check("gli spazi restano dentro gli apici",
          as_mod._citato(r"C:\una cartella") == r"'C:\una cartella'",
          as_mod._citato(r"C:\una cartella"))
prova = tempfile.mkdtemp()
check("una cartella scrivibile si riconosce", as_mod._scrivibile(prova) is True)
check("una cartella che non esiste non si dichiara scrivibile",
      as_mod._scrivibile(os.path.join(prova, "manca")) is False)
check("la prova non lascia file in giro", os.listdir(prova) == [], str(os.listdir(prova)))
shutil.rmtree(prova, ignore_errors=True)
cartella_cmd = as_mod._cartella_lavoro()
check("la cartella di lavoro esiste", os.path.isdir(cartella_cmd), cartella_cmd)
check("e' quella da cui `-m orchestra.cli` trova il pacchetto",
      os.path.isdir(os.path.join(cartella_cmd, "orchestra")), cartella_cmd)
cartella_log = as_mod._cartella_log()
check("la cartella dei log si puo' scrivere", as_mod._scrivibile(cartella_log),
      cartella_log)

print("\n[4] lo stato dice anche perche', e su un altro sistema non mente")
info = as_mod.info()
for campo in ("disponibile", "attivo", "comando", "problema"):
    check("info() ha il campo " + campo, campo in info, str(info))
if as_mod.WINDOWS:
    check("su Windows la chiave Run e' leggibile",
          isinstance(info["attivo"], bool), str(info))
elif as_mod.LINUX:
    check("su Linux l'avvio automatico e' disponibile",
          info["disponibile"] is True, str(info))
    # Si prova la scrittura su una configurazione temporanea: il test non
    # deve lasciare un autostart vero nella home di chi lo esegue.
    vecchio_xdg = os.environ.get("XDG_CONFIG_HOME")
    tmp_xdg = tempfile.mkdtemp(prefix="orch_autostart_")
    os.environ["XDG_CONFIG_HOME"] = tmp_xdg
    try:
        check("abilita scrive il file .desktop", as_mod.abilita() is True)
        check("il file esiste", os.path.isfile(as_mod._linux_file()),
              as_mod._linux_file())
        acceso = as_mod.info()
        check("risulta attivo", acceso["attivo"] is True, str(acceso))
        check("e non ha problemi", acceso["problema"] == "", str(acceso))
        check("disabilita lo rimuove", as_mod.disabilita() is True)
        check("non risulta piu' attivo", as_mod.info()["attivo"] is False)
    finally:
        if vecchio_xdg is None:
            os.environ.pop("XDG_CONFIG_HOME", None)
        else:
            os.environ["XDG_CONFIG_HOME"] = vecchio_xdg
        shutil.rmtree(tmp_xdg, ignore_errors=True)
else:
    check("altrove non e' disponibile", info["disponibile"] is False, str(info))
    check("e non risulta attivo", info["attivo"] is False, str(info))

print("\n[5] Ogni istanza ha voce, porta e log distinti")
vecchi_avvio = {k: os.environ.get(k) for k in
                ("ORCHESTRA_HOME", "ORCHESTRA_PORT", "XDG_CONFIG_HOME")}
base_istanze = tempfile.mkdtemp(prefix="orch_autostart_istanze_")
casa_a = os.path.join(base_istanze, "cliente-a")
casa_b = os.path.join(base_istanze, "cliente-b")
for _casa in (casa_a, casa_b):
    os.makedirs(_casa)
try:
    os.environ["ORCHESTRA_HOME"] = casa_a
    os.environ["ORCHESTRA_PORT"] = "8737"
    voce_a = as_mod.nome_voce()
    cmd_a = as_mod._comando()

    os.environ["ORCHESTRA_HOME"] = casa_b
    os.environ["ORCHESTRA_PORT"] = "8738"
    voce_b = as_mod.nome_voce()
    cmd_b = as_mod._comando()

    check("due istanze hanno nomi di voce diversi", voce_a != voce_b,
          f"{voce_a} / {voce_b}")
    check("la porta finisce nel comando di ogni istanza",
          "8737" in cmd_a and "8738" in cmd_b, cmd_b[:200])
    check("i log stanno nella cartella dati dell'istanza",
          os.path.normcase(as_mod._cartella_log()) == os.path.normcase(casa_b),
          as_mod._cartella_log())
    check("il comando porta con se' la cartella dati",
          os.path.normcase(casa_b) in os.path.normcase(cmd_b), cmd_b[:240])
    check("il comando dell'istanza B non ha problemi",
          _problema_di(cmd_b) == "", _problema_di(cmd_b))

    if as_mod.LINUX:
        tmp_xdg = os.path.join(base_istanze, "xdg")
        os.environ["XDG_CONFIG_HOME"] = tmp_xdg
        os.environ["ORCHESTRA_HOME"] = casa_a
        os.environ["ORCHESTRA_PORT"] = "8737"
        check("abilita la prima istanza", as_mod.abilita() is True)
        file_a = as_mod._linux_file()
        os.environ["ORCHESTRA_HOME"] = casa_b
        os.environ["ORCHESTRA_PORT"] = "8738"
        check("abilita la seconda istanza", as_mod.abilita() is True)
        file_b = as_mod._linux_file()
        check("i file .desktop sono distinti e coesistono",
              file_a != file_b and os.path.isfile(file_a)
              and os.path.isfile(file_b), f"{file_a} / {file_b}")
        with open(file_a, encoding="utf-8") as f:
            testo_a = f.read()
        with open(file_b, encoding="utf-8") as f:
            testo_b = f.read()
        check("ogni .desktop ha il proprio nome",
              f"Name={voce_a}" in testo_a and f"Name={voce_b}" in testo_b)
        check("ogni .desktop ha la propria porta e cartella dati",
              "ORCHESTRA_PORT=8737" in testo_a
              and os.path.normcase(casa_a) in os.path.normcase(testo_a)
              and "ORCHESTRA_PORT=8738" in testo_b
              and os.path.normcase(casa_b) in os.path.normcase(testo_b),
              testo_b[:240])
        check("disattivare B non tocca A",
              as_mod.disabilita() is True and not os.path.exists(file_b)
              and os.path.isfile(file_a))
        os.environ["ORCHESTRA_HOME"] = casa_a
        os.environ["ORCHESTRA_PORT"] = "8737"
        check("disattivare A rimuove il suo file",
              as_mod.disabilita() is True and not os.path.exists(file_a))

    casa_hex_a = os.path.join(base_istanze, "a", "abcdef012345")
    casa_hex_b = os.path.join(base_istanze, "b", "abcdef012345")
    os.makedirs(casa_hex_a)
    os.makedirs(casa_hex_b)
    os.environ["ORCHESTRA_HOME"] = casa_hex_a
    voce_hex_a = as_mod.nome_voce()
    os.environ["ORCHESTRA_HOME"] = casa_hex_b
    voce_hex_b = as_mod.nome_voce()
    check("due ORCHESTRA_HOME con lo stesso nome finale hanno voci diverse",
          voce_hex_a != voce_hex_b, f"{voce_hex_a} / {voce_hex_b}")
finally:
    for chiave, valore in vecchi_avvio.items():
        if valore is None:
            os.environ.pop(chiave, None)
        else:
            os.environ[chiave] = valore
    shutil.rmtree(base_istanze, ignore_errors=True)

print("\n[6] La vecchia voce globale non resta con quella per istanza")


class _ChiaveFinta:
    def __init__(self, archivio):
        self.archivio = archivio

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _winreg_finto(archivio):
    modulo = types.ModuleType("winreg")
    modulo.HKEY_CURRENT_USER = "HKCU"
    modulo.RUN_KEY = as_mod.RUN_KEY
    modulo.REG_SZ = 1
    modulo.KEY_SET_VALUE = 2
    modulo.KEY_READ = 1

    def apri(_hive, _percorso, _riservato, _accesso):
        return _ChiaveFinta(archivio)

    def leggi(chiave, nome):
        if nome not in chiave.archivio:
            raise FileNotFoundError(nome)
        return chiave.archivio[nome], 1

    def cancella(chiave, nome):
        if nome not in chiave.archivio:
            raise FileNotFoundError(nome)
        del chiave.archivio[nome]

    modulo.OpenKey = apri
    modulo.QueryValueEx = leggi
    modulo.DeleteValue = cancella
    modulo.SetValueEx = lambda chiave, nome, _riservato, _tipo, valore: (
        chiave.archivio.__setitem__(nome, valore)
    )
    return modulo


vecchi_legacy = {k: os.environ.get(k) for k in
                 ("ORCHESTRA_HOME", "ORCHESTRA_PORT", "XDG_CONFIG_HOME")}
vecchi_flag = (as_mod.WINDOWS, as_mod.LINUX)
vecchio_winreg = sys.modules.get("winreg")
base_legacy = tempfile.mkdtemp(prefix="orch_autostart_legacy_")
try:
    # Windows: nella chiave Run la vecchia voce si chiama Orchestra.
    altra_voce = "Orchestra-111111111111"
    archivio = {altra_voce: "comando altra istanza"}
    sys.modules["winreg"] = _winreg_finto(archivio)
    as_mod.WINDOWS = True
    as_mod.LINUX = False
    casa_win = os.path.join(base_legacy, "win-cliente")
    os.makedirs(casa_win)
    os.environ["ORCHESTRA_HOME"] = casa_win
    os.environ["ORCHESTRA_PORT"] = "8737"
    archivio[as_mod.VALUE_NAME] = "vecchia Orchestra"
    check("abilita crea la voce, toglie Orchestra e lascia l'altra istanza",
          as_mod.abilita() is True
          and as_mod.nome_voce() in archivio
          and as_mod.VALUE_NAME not in archivio
          and archivio.get(altra_voce) == "comando altra istanza",
          str(archivio))

    archivio[as_mod.VALUE_NAME] = "vecchia Orchestra"
    check("disabilita toglie voce istanza e Orchestra, non l'altra istanza",
          as_mod.disabilita() is True
          and as_mod.nome_voce() not in archivio
          and as_mod.VALUE_NAME not in archivio
          and archivio.get(altra_voce) == "comando altra istanza",
          str(archivio))
    archivio[as_mod.VALUE_NAME] = "vecchia Orchestra"
    check("disabilita toglie Orchestra anche senza voce istanza",
          as_mod.disabilita() is True
          and as_mod.VALUE_NAME not in archivio
          and archivio.get(altra_voce) == "comando altra istanza",
          str(archivio))

    # Linux: la vecchia voce globale e' orchestra.desktop in autostart.
    as_mod.WINDOWS = False
    as_mod.LINUX = True
    base_xdg = os.path.join(base_legacy, "xdg")
    os.makedirs(os.path.join(base_xdg, "autostart"))
    os.environ["XDG_CONFIG_HOME"] = base_xdg
    casa_lin = os.path.join(base_legacy, "lin-cliente")
    os.makedirs(casa_lin)
    os.environ["ORCHESTRA_HOME"] = casa_lin
    os.environ["ORCHESTRA_PORT"] = "8738"
    globale = as_mod._linux_file_globale()
    contenuto_altra = ("[Desktop Entry]\nName=Orchestra-111111111111\n"
                      "Exec=comando altra istanza\n")
    altro_desktop = os.path.join(os.path.dirname(globale),
                                 "orchestra-111111111111.desktop")
    with open(globale, "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nName=Orchestra\n")
    with open(altro_desktop, "w", encoding="utf-8") as f:
        f.write(contenuto_altra)

    def altra_intatta() -> bool:
        try:
            with open(altro_desktop, encoding="utf-8") as f:
                return f.read() == contenuto_altra
        except OSError:
            return False

    check("abilita toglie orchestra.desktop e lascia l'altra istanza",
          as_mod.abilita() is True and os.path.isfile(as_mod._linux_file())
          and not os.path.exists(globale) and altra_intatta(), globale)
    with open(globale, "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nName=Orchestra\n")
    check("disabilita toglie la voce e orchestra.desktop, non l'altra istanza",
          as_mod.disabilita() is True
          and not os.path.exists(as_mod._linux_file())
          and not os.path.exists(globale) and altra_intatta(), globale)
finally:
    as_mod.WINDOWS, as_mod.LINUX = vecchi_flag
    for chiave, valore in vecchi_legacy.items():
        if valore is None:
            os.environ.pop(chiave, None)
        else:
            os.environ[chiave] = valore
    if vecchio_winreg is not None:
        sys.modules["winreg"] = vecchio_winreg
    else:
        sys.modules.pop("winreg", None)
    shutil.rmtree(base_legacy, ignore_errors=True)

print("\n" + "=" * 60)
print(f"PASS {len(PASS)}  FAIL {len(FAIL)}")
if FAIL:
    print("FALLITI: " + ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
