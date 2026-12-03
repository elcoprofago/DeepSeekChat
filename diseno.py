"""El diseñador de ventanas visto desde CodeAgent: abre la app en modo diseño y le pasa las órdenes del modelo.

La app corre en su propio proceso (disenador.py); acá se escucha en un puerto local y ella se conecta con una clave de un
solo uso. Sin ventana propia: se prueba solo. Las herramientas design_* de agent_tools.py son las que lo usan.
"""
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time

import version

AQUI = os.path.dirname(os.path.abspath(__file__))
ESPERA_ABRIR = 45       # s hasta que se vea la ventana de la app
ESPERA_ORDEN = 30
MAX_SALIDA = 4000


class DisenoError(Exception):
    """Falla esperable: el texto es para el modelo o para la persona."""


def python_propio():
    """El python.exe de CodeAgent (él mismo corre con pythonw.exe, que no tiene salida de errores)."""
    exe = os.path.join(os.path.dirname(sys.executable), "python.exe")
    return exe if os.path.isfile(exe) else sys.executable


class Disenador:
    def __init__(self, carpeta, on_event=None, kill=None):
        self.carpeta = carpeta          # donde quedan los cambios guardados y la salida de la app
        self.on_event = on_event        # se llama desde otro hilo con {"evento": ..., ...}
        self.kill = kill or (lambda p: p.kill())
        self.ruta = None
        self.proc = None
        self.sock = None
        self._llave = threading.Lock()
        self._abriendo = threading.Lock()
        self._esperas = {}              # id -> (Event, caja)
        self._n = 0
        self._lista = threading.Event()

    @property
    def abierto(self):
        return self.sock is not None

    def salida(self):
        """Lo último que escribió la app: ahí está el error si no abrió."""
        try:
            with open(os.path.join(self.carpeta, "salida.log"), encoding="utf-8", errors="replace") as f:
                return f.read()[-MAX_SALIDA:].strip()
        except OSError:
            return ""

    def abrir(self, ruta, python=None, env=None, cancel=None, espera=ESPERA_ABRIR):
        if self.abierto or not self._abriendo.acquire(blocking=False):      # el botón y el modelo pueden coincidir
            raise DisenoError("the designer is already open or opening")
        try:
            self._abrir(ruta, python, env, cancel, time.time() + espera)
        finally:
            self._abriendo.release()

    def _abrir(self, ruta, python, env, cancel, fin):
        os.makedirs(self.carpeta, exist_ok=True)
        self._lista.clear()
        clave = secrets.token_hex(16)
        with socket.socket() as srv:
            srv.bind(("127.0.0.1", 0))
            srv.listen(2)
            srv.settimeout(0.2)
            env = dict(env or os.environ, PYTHONUTF8="1", CODEAGENT_DISENO_CLAVE=clave,
                       CODEAGENT_DISENO_DIR=os.path.join(self.carpeta, "cambios"),
                       CODEAGENT_DISENO_PUERTO=str(srv.getsockname()[1]))
            with open(os.path.join(self.carpeta, "salida.log"), "wb") as log:
                self.proc = subprocess.Popen([python or python_propio(), "-u", os.path.join(AQUI, "disenador.py"), ruta],
                                             cwd=os.path.dirname(ruta), env=env, stdin=subprocess.DEVNULL, stdout=log,
                                             stderr=subprocess.STDOUT,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            con = None
            while con is None:
                self._vigilar(fin, cancel)
                try:
                    con = self._saludo(srv.accept()[0], clave)
                except socket.timeout:
                    continue
        self.sock, self.ruta = con[0], ruta
        threading.Thread(target=self._leer, args=con, daemon=True).start()
        while not self._lista.wait(0.2):
            self._vigilar(fin, cancel)

    def _vigilar(self, fin, cancel):
        """Corta la espera si la app terminó, si se venció el plazo o si la persona detuvo al agente."""
        if self.proc.poll() is not None:
            self._soltar()
            raise DisenoError("the app ended without showing a window (is it a Tkinter program with a visible main "
                              f"window?). Its output:\n{self.salida() or '(nothing)'}")
        cancelado = cancel is not None and cancel.is_set()
        if cancelado or time.time() > fin:
            self._soltar()
            self.kill(self.proc)
            raise DisenoError("cancelled by the user" if cancelado else
                              "the app did not show a Tkinter window in time and was closed. Its output:\n"
                              + (self.salida() or "(nothing)"))

    def _saludo(self, s, clave):
        s.settimeout(5)
        f = s.makefile("r", encoding="utf-8", newline="\n")
        try:
            d = json.loads(f.readline() or "{}")
        except (OSError, ValueError):
            d = {}
        if not secrets.compare_digest(str(d.get("clave", "")).encode(), clave.encode()):
            s.close()
            return None
        if d.get("version") != version.VERSION:     # se actualizó CodeAgent y sigue corriendo el anterior
            s.close()
            self.kill(self.proc)
            raise DisenoError(f"the designer is version {d.get('version')} and CodeAgent is {version.VERSION}: the user has "
                              "to restart CodeAgent")
        s.settimeout(None)
        return s, f

    def _leer(self, sock, f):
        try:
            for linea in f:
                d = json.loads(linea)
                if "id" in d:
                    e = self._esperas.pop(d["id"], None)
                    if e:
                        e[1].update(d)
                        e[0].set()
                elif d.get("evento") == "lista":
                    self._lista.set()
                elif self.on_event:
                    self.on_event(d)
        except (OSError, ValueError):
            pass
        if self.sock is sock:           # la cerró la persona, no CodeAgent
            self._soltar()
            if self.on_event and self._lista.is_set():
                self.on_event({"evento": "cerrado"})

    def _soltar(self):
        s, self.sock = self.sock, None
        if s is not None:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()
        for ev, caja in list(self._esperas.values()):
            caja.setdefault("error", "the app was closed")
            ev.set()
        self._esperas.clear()

    def pedir(self, orden, _espera=ESPERA_ORDEN, **datos):
        ev, caja = threading.Event(), {}
        with self._llave:
            sock = self.sock
            if sock is None:
                raise DisenoError("no app is open in the designer; open one with design_open")
            self._n += 1
            n = self._n
            self._esperas[n] = (ev, caja)
            try:
                sock.sendall(json.dumps({"id": n, "orden": orden, "datos": datos}, ensure_ascii=False).encode("utf-8") + b"\n")
            except OSError:
                self._esperas.pop(n, None)
                raise DisenoError("the app was closed") from None
        if not ev.wait(_espera):
            self._esperas.pop(n, None)
            raise DisenoError(f"the app did not answer in {_espera} s (it may be busy or showing a dialog)")
        if caja.get("error"):
            raise DisenoError(caja["error"])
        return caja

    def cerrar(self):
        """Cierra la app. Los cambios que no pasaron al código quedan guardados y se pueden reaplicar al reabrirla."""
        if not self.abierto:
            return
        proc = self.proc
        self._lista.clear()             # este cierre no se avisa: lo pidió CodeAgent
        try:
            self.pedir("cerrar", _espera=4)
        except DisenoError:
            pass
        self._soltar()
        try:
            proc.wait(3)
        except subprocess.TimeoutExpired:
            self.kill(proc)
