"""Sandbox Windows: processo in AppContainer (Win32, solo ctypes).

Cosa fa. Ogni comando della shell gira in un AppContainer: un processo
con un token ristretto e un'identita' separata (SID del contenitore).
Per il sistema operativo quel processo:

- non vede i file dell'utente fuori dalla cartella di lavoro (l'accesso
  e' negato dal kernel, non da una regola nel codice);
- scrive solo dentro la cartella di lavoro, a cui si concede il permesso
  per il SID del contenitore;
- parte con un ambiente minimo (niente chiavi API del padre);
- prova a stare in un Job Object; se il sistema non lo permette,
  timeout e stop chiudono l'albero con taskkill /T e TerminateProcess.

Cosa NON fa, ed e' importante dirlo.

- Git Bash (MSYS2) non parte dentro un AppContainer: la sua DLL non
  riesce a inizializzare gli oggetti condivisi. I comandi girano quindi
  con cmd.exe, non con bash. Su Windows un comando scritto per bash puo'
  non funzionare.
- Gli strumenti installati nel profilo utente (Python, Node, ...) sono
  visibili solo dopo un permesso di sola lettura per il contenitore
  (fatto per Python e per i percorsi in ORCHESTRA_SANDBOX_EXTRA).
- La rete in uscita richiede la capability internetClient; senza,
  niente rete. Il loopback (server di sviluppo visitati dal browser
  dell'host) resta fuori portata.
- Il permesso concesso alla cartella di lavoro resta nelle sue ACL anche
  dopo: e' un ACE per il SID del contenitore, aggiunto una volta e
  riutilizzato.

Tutto e' isolato qui dentro: su Linux non si importa questo modulo.
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes as wt
import msvcrt
import os
import shutil
import subprocess
import sys
import tempfile
import threading

# Nome del profilo AppContainer: uno solo per utente, riutilizzato.
NOME_PROFILO = "OrchestraSandbox"

# HRESULT_FROM_WIN32(ERROR_ALREADY_EXISTS)
_HR_GIA_ESISTE = 0x800700B7

# PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES
_ATTR_SECURITY_CAPABILITIES = 0x00020009

# Valori delle API Win32 usate qui.
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_CREATE_SUSPENDED = 0x00000004
_CREATE_NO_WINDOW = 0x08000000
_STARTF_USESTDHANDLES = 0x00000100
_STILL_ACTIVE = 259
_WAIT_OBJECT_0 = 0x00000000
_WAIT_TIMEOUT = 0x00000102
_INFINITE = 0xFFFFFFFF
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JobObjectBasicLimitInformation = 2
_HANDLE_FLAG_INHERIT = 0x00000001

# SID delle capability di rete.
_SID_INTERNET_CLIENT = "S-1-15-3-1"
_SID_PRIVATE_NETWORK = "S-1-15-3-3"

_userenv = ctypes.WinDLL("userenv", use_last_error=True)
_advapi = ctypes.WinDLL("advapi32", use_last_error=True)
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)


class _SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wt.DWORD)]


class _SECURITY_CAPABILITIES(ctypes.Structure):
    _fields_ = [("AppContainerSid", ctypes.c_void_p),
                ("Capabilities", ctypes.POINTER(_SID_AND_ATTRIBUTES)),
                ("CapabilityCount", wt.DWORD),
                ("Reserved", wt.DWORD)]


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD), ("lpReserved", wt.LPWSTR),
        ("lpDesktop", wt.LPWSTR), ("lpTitle", wt.LPWSTR),
        ("dwX", wt.DWORD), ("dwY", wt.DWORD),
        ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
        ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD),
        ("dwFillAttribute", wt.DWORD), ("dwFlags", wt.DWORD),
        ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD),
        ("lpReserved2", ctypes.c_void_p), ("hStdInput", wt.HANDLE),
        ("hStdOutput", wt.HANDLE), ("hStdError", wt.HANDLE),
    ]


class _STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("StartupInfo", _STARTUPINFOW),
                ("lpAttributeList", ctypes.c_void_p)]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE),
                ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wt.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wt.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wt.DWORD),
        ("SchedulingClass", wt.DWORD),
    ]


_userenv.CreateAppContainerProfile.argtypes = [
    wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR,
    ctypes.POINTER(_SID_AND_ATTRIBUTES), wt.DWORD,
    ctypes.POINTER(ctypes.c_void_p)]
_userenv.CreateAppContainerProfile.restype = ctypes.c_long
_userenv.DeriveAppContainerSidFromAppContainerName.argtypes = [
    wt.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
_userenv.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_long
_advapi.ConvertSidToStringSidW.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(wt.LPWSTR)]
_advapi.ConvertSidToStringSidW.restype = wt.BOOL
_advapi.ConvertStringSidToSidW.argtypes = [
    wt.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
_advapi.ConvertStringSidToSidW.restype = wt.BOOL
_kernel.LocalFree.argtypes = [ctypes.c_void_p]
_kernel.InitializeProcThreadAttributeList.argtypes = [
    ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.c_size_t)]
_kernel.UpdateProcThreadAttribute.argtypes = [
    ctypes.c_void_p, wt.DWORD, ctypes.c_size_t, ctypes.c_void_p,
    ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
_kernel.CreateProcessW.argtypes = [
    wt.LPCWSTR, wt.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wt.BOOL,
    wt.DWORD, ctypes.c_void_p, wt.LPCWSTR, ctypes.c_void_p,
    ctypes.POINTER(_PROCESS_INFORMATION)]
_kernel.CloseHandle.argtypes = [wt.HANDLE]
_kernel.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
_kernel.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
_kernel.ResumeThread.argtypes = [wt.HANDLE]
_kernel.TerminateProcess.argtypes = [wt.HANDLE, wt.UINT]
_kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wt.LPCWSTR]
_kernel.CreateJobObjectW.restype = wt.HANDLE
_kernel.SetInformationJobObject.argtypes = [
    wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
_kernel.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
_kernel.TerminateJobObject.argtypes = [wt.HANDLE, wt.UINT]

_LOCK = threading.Lock()
_SID: ctypes.c_void_p | None = None
_SID_STR: str = ""
_PERMESSI_EXTRA: set[str] = set()
_PROCESSI: dict[int, "PopenAC"] = {}


def _sid() -> tuple[ctypes.c_void_p, str]:
    """Il SID del contenitore, creando il profilo alla prima chiamata."""
    global _SID, _SID_STR
    if _SID is not None:
        return _SID, _SID_STR
    sid = ctypes.c_void_p()
    hr = _userenv.CreateAppContainerProfile(
        NOME_PROFILO, NOME_PROFILO, "Sandbox dei comandi di Orchestra",
        None, 0, ctypes.byref(sid))
    if hr != 0:
        hr = _userenv.DeriveAppContainerSidFromAppContainerName(
            NOME_PROFILO, ctypes.byref(sid))
        if hr != 0:
            raise OSError(
                f"non riesco a creare il profilo AppContainer "
                f"{NOME_PROFILO!r} (0x{hr & 0xFFFFFFFF:08X})")
    testo = wt.LPWSTR()
    if not _advapi.ConvertSidToStringSidW(sid, ctypes.byref(testo)):
        raise OSError(ctypes.get_last_error(), "SID del sandbox non leggibile")
    valore = testo.value or ""
    _kernel.LocalFree(testo)
    _SID, _SID_STR = sid, valore
    return _SID, _SID_STR


def sid_stringa() -> str:
    return _sid()[1]


def revoca_permessi_extra() -> int:
    """Toglie gli ACE concessi agli strumenti (usato dai test).

    La cartella di lavoro non si tocca: i suoi ACE servono finche' la
    sandbox e' accesa, e i test usano cartelle temporanee che spariscono.
    """
    _, sidstr = _sid()
    tolti = 0
    for percorso in list(_PERMESSI_EXTRA):
        r = _icacls(percorso, "/remove", f"*{sidstr}", "/Q")
        if r.returncode == 0:
            _PERMESSI_EXTRA.discard(percorso)
            tolti += 1
    return tolti


def _icacls(*argomenti: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["icacls", *argomenti], capture_output=True,
        creationflags=_CREATE_NO_WINDOW)


def _concedi(percorso: str, permesso: str) -> None:
    """Aggiunge un ACE per il SID del contenitore (idempotente)."""
    _, sidstr = _sid()
    r = _icacls(percorso, "/grant", f"*{sidstr}:(OI)(CI){permesso}", "/Q")
    if r.returncode != 0:
        dettaglio = (r.stderr or r.stdout or b"").decode(
            "cp1252", errors="replace").strip()[:200]
        raise OSError(
            f"non posso dare il permesso {permesso} al sandbox su "
            f"{percorso}: {dettaglio}")


def _prepara_permessi(radice: str) -> None:
    """Cartella di lavoro in scrittura, strumenti in sola lettura.

    La radice si concede a ogni avvio (costa poco ed e' idempotente):
    se l'utente rimuove l'ACE, il comando successivo lo rimette invece
    di fallire in modo misterioso. Gli strumenti (Python e i percorsi
    extra) si concedono una volta per processo.
    """
    _concedi(radice, "M")
    from . import sandbox as _sandbox
    extra = [sys.prefix] + [
        os.path.abspath(os.path.expanduser(voce))
        for voce in _sandbox.extra_utente()]
    for percorso in extra:
        if not percorso or not os.path.isdir(percorso):
            continue
        chiave = os.path.normcase(os.path.abspath(percorso))
        if chiave in _PERMESSI_EXTRA:
            continue
        _concedi(percorso, "RX")
        _PERMESSI_EXTRA.add(chiave)


def _blocco_ambiente(env: dict[str, str], tmp: str) -> ctypes.Array:
    """Il blocco d'ambiente UTF-16, con le variabili che Windows pretende.

    Un AppContainer senza SYSTEMROOT o LOCALAPPDATA non parte proprio
    (CreateProcess risponde 203, ERROR_ENVVAR_NOT_FOUND): non e' una
    preferenza, e' un requisito del kernel. HOME, TEMP e LOCALAPPDATA
    puntano a una cartella dentro la sandbox: i programmi non scrivono
    nel profilo vero dell'utente.
    """
    sistema = os.environ.get("SystemRoot") or r"C:\Windows"
    valori: dict[str, str] = {}
    for k, v in (env or {}).items():
        if not k or not v:
            continue
        valori[k.upper()] = str(v)
    # Percorso minimo: System32 e Windows ci sono sempre; il resto del
    # PATH del padre resta, ma cio' che non e' visibile semplicemente
    # non si trova.
    path = valori.get("PATH", "")
    minimo = os.pathsep.join(
        [os.path.join(sistema, "System32"), sistema])
    if minimo.lower() not in path.lower():
        path = minimo + (os.pathsep + path if path else "")
    path = path.replace("%SystemRoot%", sistema)
    valori["PATH"] = path
    valori["SYSTEMROOT"] = sistema
    valori["WINDIR"] = sistema
    valori["COMSPEC"] = os.path.join(sistema, "System32", "cmd.exe")
    valori["PATHEXT"] = valori.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD"
    valori["LOCALAPPDATA"] = tmp
    valori["APPDATA"] = tmp
    valori["USERPROFILE"] = tmp
    valori["HOME"] = tmp
    valori["TEMP"] = tmp
    valori["TMP"] = tmp
    # Ordine alfabetico senza distinzione di maiuscole: e' quello che
    # Windows si aspetta in un blocco d'ambiente.
    voci = [f"{k}={valori[k]}" for k in sorted(valori)]
    testo = "\0".join(voci) + "\0\0"
    return ctypes.create_unicode_buffer(testo)


def _handle_da_file(fh) -> int:
    handle = msvcrt.get_osfhandle(fh.fileno())
    os.set_handle_inheritable(handle, True)
    return handle


class PopenAC:
    """Un processo in AppContainer con l'interfaccia minima di Popen.

    Serve a `run_shell`, `processo` e ai job cron: ognuno usa di Popen
    solo poche cose (pid, communicate o wait, poll, kill, stdin). Qui
    ci sono quelle, e nient'altro.
    """

    def __init__(self, argv: list[str], *, radice: str, cwd: str = "",
                 env: dict[str, str] | None = None, stdin=None,
                 stdout=None, stderr=None, encoding: str | None = None,
                 errors: str | None = None, rete: bool = True,
                 **_: object) -> None:
        self.args = list(argv)
        self.pid = 0
        self.returncode: int | None = None
        self.stdin = None
        self._stdout_file = None
        self._stderr_file = None
        self._stderr_uguale = False
        self._stderr_pipe = stderr is subprocess.PIPE
        self._text = bool(encoding or errors)
        self._encoding = encoding or "utf-8"
        self._errors = errors or "replace"
        self._hprocess = None
        self._hjob = None
        self._chiuso = False

        radice = os.path.abspath(radice)
        cwd = os.path.abspath(cwd or radice)
        _prepara_permessi(radice)
        tmp = os.path.join(radice, "tmp", "sandbox")
        try:
            os.makedirs(tmp, exist_ok=True)
        except OSError as exc:
            raise OSError(f"non posso creare la cartella temporanea del "
                          f"sandbox {tmp}: {exc}") from exc

        env_eff = dict(os.environ if env is None else env)
        # La cartella temporanea del contenitore deve essere scrivibile:
        # sta dentro la radice, quindi eredita l'ACE concesso sopra.
        blocco_env = _blocco_ambiente(env_eff, tmp)

        avvio = argv[0]
        if os.path.isabs(avvio):
            exe = avvio
        else:
            path_cerca = ""
            for k, v in env_eff.items():
                if k.upper() == "PATH":
                    path_cerca = v
                    break
            if not path_cerca:
                path_cerca = os.environ.get("PATH", "")
            sistema = os.environ.get("SystemRoot") or r"C:\Windows"
            path_cerca = path_cerca.replace(
                "%SystemRoot%", sistema) + os.pathsep + os.path.join(
                    sistema, "System32")
            exe = shutil.which(avvio, path=path_cerca) or ""
        if not exe or not os.path.isfile(exe):
            raise FileNotFoundError(
                2, f"programma non trovato: {avvio!r}")

        # --- handle standard ---
        da_chiudere: list[int] = []
        if stdin is subprocess.PIPE:
            r_fd, w_fd = os.pipe()
            os.set_inheritable(r_fd, True)
            h_in = msvcrt.get_osfhandle(r_fd)
            self.stdin = os.fdopen(w_fd, "wb", buffering=0)
            da_chiudere.append(r_fd)
        else:
            nul = os.open("NUL", os.O_RDONLY)
            h_in = msvcrt.get_osfhandle(nul)
            os.set_handle_inheritable(h_in, True)
            da_chiudere.append(nul)

        def _uscita():
            if stdout is subprocess.PIPE:
                f = tempfile.TemporaryFile(mode="w+b")
                self._stdout_file = f
                return _handle_da_file(f)
            if hasattr(stdout, "fileno"):
                return _handle_da_file(stdout)
            if stdout is None or stdout is subprocess.DEVNULL:
                fd = os.open("NUL", os.O_WRONLY)
                da_chiudere.append(fd)
                h = msvcrt.get_osfhandle(fd)
                os.set_handle_inheritable(h, True)
                return h
            raise ValueError(f"stdout non supportato: {stdout!r}")

        h_out = _uscita()
        if stderr is subprocess.STDOUT:
            h_err = h_out
            self._stderr_uguale = True
        elif stderr is subprocess.PIPE:
            f = tempfile.TemporaryFile(mode="w+b")
            self._stderr_file = f
            h_err = _handle_da_file(f)
        elif hasattr(stderr, "fileno"):
            h_err = _handle_da_file(stderr)
        elif stderr is None or stderr is subprocess.DEVNULL:
            fd = os.open("NUL", os.O_WRONLY)
            da_chiudere.append(fd)
            h_err = msvcrt.get_osfhandle(fd)
            os.set_handle_inheritable(h_err, True)
        else:
            raise ValueError(f"stderr non supportato: {stderr!r}")

        # --- attributi del processo (AppContainer + capability) ---
        sid, _ = _sid()
        sid_caps = []
        if rete:
            for testo_sid in (_SID_INTERNET_CLIENT, _SID_PRIVATE_NETWORK):
                csid = ctypes.c_void_p()
                if _advapi.ConvertStringSidToSidW(
                        testo_sid, ctypes.byref(csid)):
                    sid_caps.append(csid)
        n_cap = len(sid_caps)
        if n_cap:
            array_cap = (_SID_AND_ATTRIBUTES * n_cap)()
            for i, csid in enumerate(sid_caps):
                array_cap[i].Sid = csid
                array_cap[i].Attributes = 0x00000004  # SE_GROUP_ENABLED
            caps_ptr = ctypes.cast(array_cap,
                                   ctypes.POINTER(_SID_AND_ATTRIBUTES))
        else:
            array_cap = None
            caps_ptr = None
        sc = _SECURITY_CAPABILITIES()
        sc.AppContainerSid = sid
        sc.Capabilities = caps_ptr
        sc.CapabilityCount = n_cap
        sc.Reserved = 0

        dim = ctypes.c_size_t(0)
        _kernel.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(dim))
        buf_attr = ctypes.create_string_buffer(dim.value)
        if not _kernel.InitializeProcThreadAttributeList(
                buf_attr, 1, 0, ctypes.byref(dim)):
            raise OSError(ctypes.get_last_error(),
                          "attributi del processo sandbox non inizializzati")
        if not _kernel.UpdateProcThreadAttribute(
                buf_attr, 0, _ATTR_SECURITY_CAPABILITIES,
                ctypes.byref(sc), ctypes.sizeof(sc), None, None):
            err = ctypes.get_last_error()
            _kernel.DeleteProcThreadAttributeList(buf_attr)
            raise OSError(err, "capability del sandbox non impostate")

        si = _STARTUPINFOEXW()
        si.StartupInfo.cb = ctypes.sizeof(_STARTUPINFOEXW)
        si.StartupInfo.dwFlags = _STARTF_USESTDHANDLES
        si.StartupInfo.hStdInput = h_in
        si.StartupInfo.hStdOutput = h_out
        si.StartupInfo.hStdError = h_err
        si.lpAttributeList = ctypes.cast(buf_attr, ctypes.c_void_p)

        # La riga di comando: per cmd.exe si imita quello che fa
        # subprocess con shell=True (cmd /c "comando"), perche' le
        # virgolette di list2cmdline cmd.exe non le capisce.
        if (os.path.basename(exe).lower() == "cmd.exe"
                and len(argv) >= 3 and argv[1].lower() == "/c"):
            riga = f'"{exe}" /c "{argv[2]}"'
        else:
            riga = subprocess.list2cmdline([exe] + list(argv[1:]))
        cmd_buf = ctypes.create_unicode_buffer(riga)
        pi = _PROCESS_INFORMATION()
        ok = _kernel.CreateProcessW(
            exe, cmd_buf, None, None, True,
            _EXTENDED_STARTUPINFO_PRESENT | _CREATE_UNICODE_ENVIRONMENT
            | _CREATE_SUSPENDED | _CREATE_NO_WINDOW,
            ctypes.cast(blocco_env, ctypes.c_void_p), cwd,
            ctypes.byref(si), ctypes.byref(pi))
        errore = ctypes.get_last_error()
        _kernel.DeleteProcThreadAttributeList(buf_attr)
        for csid in sid_caps:
            _kernel.LocalFree(csid)
        for fd in da_chiudere:
            try:
                os.close(fd)
            except OSError:
                pass
        if not ok:
            if self.stdin is not None:
                try:
                    self.stdin.close()
                except OSError:
                    pass
            for fh in (self._stdout_file, self._stderr_file):
                if fh is not None:
                    try:
                        fh.close()
                    except OSError:
                        pass
            raise OSError(errore, f"avvio sandbox fallito per {avvio!r}")

        self.pid = int(pi.dwProcessId)
        self.job_ok = False
        job = _kernel.CreateJobObjectW(None, None)
        if job:
            info = _JOBOBJECT_BASIC_LIMIT_INFORMATION()
            info.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if _kernel.SetInformationJobObject(
                    job, _JobObjectBasicLimitInformation,
                    ctypes.byref(info), ctypes.sizeof(info)):
                self.job_ok = bool(_kernel.AssignProcessToJobObject(
                    job, pi.hProcess))
            self._hjob = job
        self._hprocess = pi.hProcess
        _kernel.ResumeThread(pi.hThread)
        _kernel.CloseHandle(pi.hThread)
        with _LOCK:
            _PROCESSI[self.pid] = self

    # --- interfaccia Popen ---
    def poll(self) -> int | None:
        if self.returncode is not None:
            return self.returncode
        if not self._hprocess:
            return self.returncode
        codice = wt.DWORD()
        if not _kernel.GetExitCodeProcess(self._hprocess,
                                          ctypes.byref(codice)):
            return None
        if codice.value == _STILL_ACTIVE:
            return None
        self.returncode = int(codice.value)
        self._dopo_uscita()
        return self.returncode

    def _dopo_uscita(self) -> None:
        if self._chiuso:
            return
        self._chiuso = True
        with _LOCK:
            _PROCESSI.pop(self.pid, None)
        if self._hprocess:
            _kernel.CloseHandle(self._hprocess)
            self._hprocess = None
        if self._hjob:
            _kernel.CloseHandle(self._hjob)
            self._hjob = None

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is not None:
            return self.returncode
        if not self._hprocess:
            return self.returncode if self.returncode is not None else -1
        ms = _INFINITE if timeout is None else int(max(0.0, timeout) * 1000)
        esito = _kernel.WaitForSingleObject(self._hprocess, ms)
        if esito == _WAIT_TIMEOUT:
            raise subprocess.TimeoutExpired(self.args, timeout)
        if esito != _WAIT_OBJECT_0:
            raise OSError(ctypes.get_last_error(),
                          "attesa del processo sandbox fallita")
        self.poll()
        return self.returncode if self.returncode is not None else -1

    def _leggi_e_chiudi(self, fh) -> str | bytes:
        try:
            fh.seek(0)
            dati = fh.read()
        finally:
            try:
                fh.close()
            except OSError:
                pass
        if self._text:
            return dati.decode(self._encoding, self._errors)
        return dati

    def communicate(self, input: bytes | str | None = None,
                    timeout: float | None = None):
        if self.stdin is not None:
            if input:
                dati = input.encode(self._encoding) if isinstance(
                    input, str) else input
                try:
                    self.stdin.write(dati)
                    self.stdin.flush()
                except (OSError, ValueError):
                    pass
            try:
                self.stdin.close()
            except (OSError, ValueError):
                pass
        self.wait(timeout=timeout)
        out = self._leggi_e_chiudi(self._stdout_file) if self._stdout_file \
            else (b"" if not self._text else "")
        err = None
        if self._stderr_file is not None:
            err = self._leggi_e_chiudi(self._stderr_file)
        elif self._stderr_uguale:
            err = None if not self._text else ""
        elif self._stderr_pipe:
            err = b"" if not self._text else ""
        return out, err

    def kill(self) -> None:
        if self.returncode is not None:
            return
        if self._hjob and self.job_ok:
            _kernel.TerminateJobObject(self._hjob, 1)
        elif self.pid:
            # Senza Job Object (succede quando il padre e' gia' in un job
            # che non ammette job annidati) TerminateProcess chiuderebbe
            # solo il capofila: taskkill /T va lanciato prima, mentre il
            # padre e' ancora vivo e puo' indicare i figli.
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(self.pid)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=_CREATE_NO_WINDOW, timeout=5)
        if self._hprocess:
            # Sempre: chiude il capofila anche se taskkill non lo vede.
            _kernel.TerminateProcess(self._hprocess, 1)


def uccidi_pid(pid: int) -> bool:
    """Uccide il processo sandbox con questo pid (e tutto il suo job)."""
    with _LOCK:
        proc = _PROCESSI.get(int(pid or 0))
    if proc is None:
        return False
    try:
        proc.kill()
        return True
    except Exception:  # noqa: BLE001 - il processo puo' essere gia' uscito
        return False


def crea(argv: list[str], **kwargs) -> PopenAC:
    return PopenAC(argv, **kwargs)
