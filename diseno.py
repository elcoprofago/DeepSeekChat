"""El diseñador de ventanas visto desde CodeAgent: abre la app en modo diseño y le pasa las órdenes del modelo.

La app corre en su propio proceso (disenador.py); acá se escucha en un puerto local y ella se conecta con una clave de un
solo uso. Sin ventana propia: se prueba solo. Las herramientas design_* de agent_tools.py son las que lo usan.
"""
import ast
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


def instalador_portable():
    """El comando que instala bibliotecas en el Python de la carpeta portable, o None si CodeAgent no corre desde una."""
    raiz = os.path.dirname(AQUI)
    py = os.path.join(raiz, "runtime", "python.exe")
    if not (os.path.isfile(os.path.join(raiz, "portable.flag")) and os.path.isfile(py)):
        return None
    return f'"{py}" "{os.path.join(AQUI, "instalar_bibliotecas.py")}"'


class FaltanBibliotecas(DisenoError):
    """Ningún Python de la PC tiene todo lo que el programa importa."""

    def __init__(self, faltan, python, entorno):
        self.faltan, self.python = faltan, python
        self.portable = None if entorno else instalador_portable()
        super().__init__(f"al programa le faltan bibliotecas que no están instaladas: {', '.join(faltan)}. "
                         + (f"Van en el entorno de su carpeta ({python})." if entorno else
                            f"Se instalan todas juntas, sin crear un entorno, con: {self.portable} PAQUETE PAQUETE... (con timeout 600: en un "
                            "pendrive tarda)."
                            if self.portable else
                            f'Hay que crear un entorno .venv en la raíz de la carpeta con "{python}" -m venv .venv e instalar '
                            "ahí con pip todo lo que importa el programa."))


def importados(ruta):
    """Los módulos sin los que el programa no arranca: los import sueltos (no los de un try ni los de una función) del
    archivo y de los que tenga al lado."""
    carpeta, out, vistos, cola = os.path.dirname(ruta), set(), set(), [ruta]
    while cola:
        p = cola.pop()
        if p in vistos:
            continue
        vistos.add(p)
        try:
            with open(p, "rb") as f:
                cuerpo = ast.parse(f.read()).body
        except (OSError, SyntaxError, ValueError):
            continue
        for n in cuerpo:
            nombres = ([a.name for a in n.names] if isinstance(n, ast.Import) else
                       [n.module] if isinstance(n, ast.ImportFrom) and n.module and not n.level else [])
            for nombre in nombres:
                tope = nombre.split(".")[0]
                local = os.path.join(carpeta, tope)
                if os.path.isfile(local + ".py"):
                    cola.append(local + ".py")
                elif not os.path.isdir(local):
                    out.add(tope)
    return sorted(out)


def pythons(env):
    """Los Python de la PC en el orden del PATH, después los del lanzador py y al final el de CodeAgent."""
    out = [os.path.join(d.strip('"'), "python.exe") for d in env.get("PATH", "").split(os.pathsep) if d]
    try:
        r = subprocess.run(["py", "-0p"], capture_output=True, text=True, errors="replace", timeout=10, env=env,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out += [x[x.index(":\\") - 1:].strip() for x in r.stdout.splitlines() if ":\\" in x]
    except (OSError, subprocess.SubprocessError):
        pass
    unicos = {}
    for p in out + [python_propio()]:
        if os.path.isfile(p):
            unicos.setdefault(os.path.normcase(os.path.realpath(p)), p)
    return list(unicos.values())


def faltantes(python, modulos, env):
    """Los módulos que ese Python no tiene, o None si no sirve para diseñar (viejo, sin tkinter, o no corre)."""
    code = ("import sys, importlib.util as u, tkinter\nif sys.version_info < (3, 10): sys.exit(3)\n"
            "print('FALTAN', *[m for m in sys.argv[1:] if m not in sys.modules and not u.find_spec(m)])")
    try:
        r = subprocess.run([python, "-c", code, *modulos], capture_output=True, text=True, errors="replace", timeout=30, env=env,
                           cwd=AQUI, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    ultima = (r.stdout.strip().splitlines() or [""])[-1].split()
    return ultima[1:] if r.returncode == 0 and ultima[:1] == ["FALTAN"] else None


def elegir_python(ruta, env, del_entorno=None):
    """El Python con el que se abre el programa: el del entorno de su carpeta o, si no tiene, el primero de la PC con todas
    sus bibliotecas. El de CodeAgent solo no alcanza: en la carpeta portable no trae ninguna."""
    modulos = importados(ruta)
    if del_entorno:
        faltan = faltantes(del_entorno, modulos, env)
        if faltan:
            raise FaltanBibliotecas(faltan, del_entorno, True)
        return del_entorno              # si no sirve (None), disenador.py dice por qué
    mejor = None
    for p in pythons(env):
        faltan = faltantes(p, modulos, env)
        if faltan == []:
            return p
        if faltan and (mejor is None or len(faltan) < len(mejor[0])):
            mejor = faltan, p
    if mejor is None:
        return python_propio()
    if instalador_portable():           # se instalan en el de la carpeta portable: cuenta lo que le falta a ese
        mejor = faltantes(python_propio(), modulos, env) or mejor[0], python_propio()
    raise FaltanBibliotecas(*mejor, False)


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
            raise DisenoError("el diseñador ya está abierto o abriéndose")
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
            raise DisenoError("el programa terminó sin mostrar una ventana de Tkinter. Lo que escribió:\n"
                              + (self.salida() or "(nada)"))
        cancelado = cancel is not None and cancel.is_set()
        if cancelado or time.time() > fin:
            self._soltar()
            self.kill(self.proc)
            raise DisenoError("cancelado por la persona" if cancelado else
                              "el programa no mostró a tiempo una ventana de Tkinter y se cerró. Lo que escribió:\n"
                              + (self.salida() or "(nada)"))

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
            raise DisenoError(f"el diseñador es la versión {d.get('version')} y CodeAgent la {version.VERSION}: hay que "
                              "cerrar y volver a abrir CodeAgent")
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
