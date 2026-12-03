"""Prueba del diseñador manejado por CodeAgent, con una app de juguete de verdad (abre ventanas en la pantalla).
CONTROL: los archivos y controles que nadie tocó tienen que quedar idénticos."""
import json
import os
import sys
import tempfile
import threading
import time
import tkinter as tk

import agent
import agent_tools as at
import deepseek_chat as dc
import diseno
import dsapi

APP = """# app de juguete
import tkinter as tk

raiz = tk.Tk()
raiz.title('Juguete')
marco = tk.Frame(raiz)
marco.pack(padx=10, pady=10)
titulo = tk.Label(marco, text='Datos del cliente')
titulo.pack()
nombre = tk.Entry(marco, width=30)
nombre.pack(pady=4)
guardar = tk.Button(marco, text='Guardar')
guardar.pack()
cancelar = tk.Button(marco, text='Cancelar')
cancelar.pack()
raiz.mainloop()
"""

fallas = []


def check(nombre, cond, detalle=""):
    print(("OK    " if cond else "FALLA ") + nombre + (f"\n   [{str(detalle)[:1500]}]" if not cond else ""))
    if not cond:
        fallas.append(nombre)


def leer(p):
    with open(p, encoding="utf-8", newline="") as f:
        return f.read()


def escribir(p, s):
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def hasta(cond, seg=8):
    fin = time.time() + seg
    while time.time() < fin and not cond():
        time.sleep(0.05)
    return cond()


base = tempfile.mkdtemp(prefix="dschat_diseno_")
ws = os.path.join(base, "proyecto ñ")       # con espacio y eñe: pasa en las carpetas de verdad
os.makedirs(ws)
app, control = os.path.join(ws, "app.py"), os.path.join(ws, "CONTROL.py")
escribir(app, APP)
escribir(control, APP)
escribir(os.path.join(ws, "rota.py"), "import tkinter\nraise SystemExit(1/0)\n")
escribir(os.path.join(ws, "muda.py"), "import time\ntime.sleep(60)\n")
eventos, permisos, permitir = [], [], [True]


def confirmar(kind, titulo, detalle):
    permisos.append((kind, titulo, detalle))
    return permitir[0]


if len(sys.argv) > 1:          # python test_diseno.py RUTA_A_PYTHON: la app corre con otro Python (el mínimo es 3.10)
    diseno.elegir_python = lambda ruta, env, v=None: sys.argv[1]
d = diseno.Disenador(os.path.join(base, "cfg"), on_event=eventos.append, kill=at.ToolBox._kill)
tb = at.ToolBox(ws, confirm=confirmar, backup_dir=os.path.join(base, "bk"))
T = lambda n, **a: tb.execute(n, a)

check("sin diseñador disponible se dice", T("design_view").startswith("ERROR"))
tb.diseno = d
check("sin app abierta se dice", "design_open" in T("design_view"))
check("fuera de la carpeta no se abre", "outside" in T("design_open", path=os.path.join(base, "x.py")))
permitir[0] = False
check("permiso negado al abrir", T("design_open", path="app.py").startswith("DENIED") and not d.abierto)
permitir[0] = True
r = T("design_open", path="rota.py")
check("una app que falla devuelve su error", "ZeroDivisionError" in r and not d.abierto, r)
try:
    d.abrir(os.path.join(ws, "muda.py"), espera=3)
    check("app sin ventana vence", False)
except diseno.DisenoError as e:
    check("app sin ventana vence y se cierra", "a tiempo" in str(e) and hasta(lambda: d.proc.poll() is not None), e)
ev = threading.Event()
threading.Timer(1.0, ev.set).start()
r = tb.execute("design_open", {"path": "muda.py"}, cancel=ev)
check("se puede cancelar mientras abre", "cancelado" in r and hasta(lambda: d.proc.poll() is not None), r)

# con qué Python se abre: el primero que tenga lo que el programa importa; si ninguno, se dice qué falta
escribir(os.path.join(ws, "falta.py"), "import ayuda\nimport no_existe_a.b\ntry:\n    import no_existe_c\nexcept ImportError:\n    pass\n")
escribir(os.path.join(ws, "ayuda.py"), "import tkinter, json\nfrom no_existe_d import x\n")
r = T("design_open", path="falta.py")
check("faltan bibliotecas: dice cuáles, sin las opcionales", "no_existe_a, no_existe_d." in r and ".venv" in r
      and "no_existe_c" not in r and not d.abierto, r)
_f, _p = diseno.faltantes, diseno.pythons
diseno.pythons = lambda env: ["viejo", "pelado", "completo", "otro"]
diseno.faltantes = lambda p, m, env: {"viejo": None, "pelado": ["PIL"]}.get(p, [])
check("elige el primer Python completo", diseno.elegir_python(app, {}) == "completo")
diseno.pythons = lambda env: ["pelado"]
_i, diseno.instalador_portable = diseno.instalador_portable, lambda: "INSTALADOR"
diseno.faltantes = lambda p, m, env: ["PIL"]
try:
    diseno.elegir_python(app, {})
    e = None
except diseno.FaltanBibliotecas as x:
    e = x
check("portable: se instala en el Python propio, sin .venv", e and e.python == diseno.python_propio() and "INSTALADOR" in str(e)
      and ".venv" not in str(e), e)
diseno.instalador_portable = _i
diseno.faltantes, diseno.pythons = _f, _p

r = T("design_open", path="app.py")
print(r)
check("abre y devuelve el árbol con origen", "'Guardar'" in r and "app.py:" in r and r.startswith("OK"), r)
check("abrir no cambia el código", leer(app) == APP)

r = T("design_edit", actions=[{"do": "set", "target": "Guardar", "props": {"text": "Grabar ñandú", "width": 20}}])
check("cambia texto por su texto", r.startswith("OK") and "Grabar ñandú" in r, r)
r = T("design_edit", actions='[{"do":"layout","target":"Grabar ñandú","props":{"pady":[3,9]}}]')
check("acepta acciones como texto JSON", r.startswith("OK"), r)
r = T("design_edit", actions=[{"do": "set", "target": "Cancelar", "props": {"colorin": 1}}])
check("propiedad inexistente: error claro", r.startswith("ERROR") and "colorin" in r, r)
r = T("design_edit", actions=[{"do": "volar"}])
check("acción desconocida: lista las válidas", "stretch" in r, r)
r = T("design_edit", actions=[{"do": "set", "target": "Cancelar", "props": {"bg": "red"}}, {"do": "delete", "target": "nada"},
                              {"do": "undo"}])
check("se detiene en el primer fallo", r.startswith("PARTIAL") and "not tried" in r, r)
r = T("design_edit", actions=[{"do": "undo"}])
check("deshacer", "red" not in T("design_view", control="Cancelar").split("selected by")[0], r)
r = T("design_edit", actions=[{"do": "select", "target": "Cancelar"}])
r = T("design_edit", actions=[{"do": "set", "target": "selected", "props": {"fg": "blue"}}])
check("«este» es lo elegido", r.startswith("OK"), r)
check("lo elegido sigue elegido", "Cancelar" in T("design_view").split("selected by the user")[1].split("\n")[0])
r = T("design_open", path="app.py")
check("no reabre con cambios sin pasar", "design_apply" in r, r)

permitir[0] = False
r = T("design_apply")
check("permiso negado: el código no se toca", r.startswith("DENIED") and leer(app) == APP, r)
permitir[0] = True
r = T("design_apply")
nuevo = leer(app)
check("pasa al código y reabre", r.startswith("OK") and "reopened" in r and d.abierto, r)
check("el código quedó cambiado", "Grabar ñandú" in nuevo and "blue" in nuevo and "red" not in nuevo, nuevo)
check("CONTROL: las líneas no tocadas siguen iguales", all(x in nuevo.split("\n") for x in APP.split("\n")
                                                            if x.strip() and "guardar" not in x and "Cancelar" not in x), nuevo)
check("el diff se mostró", any(k == "edit" and "Grabar" in x for k, _, x in permisos))
check("quedó en el diario para deshacer", tb.journal and tb.journal[-1]["path"] == os.path.realpath(app)
      and leer(tb.journal[-1]["backup"]) == APP)
check("ya no hay cambios pendientes", "not yet in the code" not in T("design_view"))
check("este cierre no se avisó", not [e for e in eventos if e["evento"] == "cerrado"], eventos)

# agregar, mover, alinear, duplicar, borrar
r = T("design_edit", actions=[{"do": "add", "kind": "Button", "props": {"text": "Imprimir"}, "after": "Cancelar", "name": "imprimir"},
                              {"do": "add", "kind": "ttk.Combobox", "into": ".", "name": "ciudad"},
                              {"do": "same", "targets": ["Cancelar", "Imprimir"], "how": "width"},
                              {"do": "move", "target": "Imprimir", "before": "Cancelar"}])
check("agregar, igualar y mover", r.startswith("OK"), r)
r = T("design_edit", actions=[{"do": "add", "kind": "Toplevel"}])
check("no agrega lo que no es control", r.startswith("ERROR"), r)
r = T("design_apply")
print(r)
hecho = leer(app)
check("lo agregado está en el código o se pide escribirlo", "Imprimir" in hecho or ("PENDING" in r and "Imprimir" in r), r)
compile(hecho, app, "exec")

# el panel del diseñador manda pedidos; la persona cierra la ventana
d.cerrar()
check("cerrar termina el proceso", d.proc.poll() is not None and not d.abierto)
escribir(app, APP)
T("design_open", path="app.py")
T("design_edit", actions=[{"do": "set", "target": "Guardar", "props": {"text": "Otro"}}])
at.ToolBox._kill(d.proc)
check("si la app se cierra sola, avisa", hasta(lambda: any(e["evento"] == "cerrado" for e in eventos)) and not d.abierto, eventos)
r = T("design_open", path="app.py")
check("ofrece reaplicar lo que no llegó al código", "reapply" in r, r)
r = T("design_edit", actions=[{"do": "reapply"}])
check("reaplica", "'Otro'" in T("design_view"), r)
d.cerrar()

# el agente entero, con un modelo de guion
escribir(app, APP)
pasos = [("design_open", {"path": "app.py"}), ("design_edit", {"actions": [{"do": "set", "target": "Guardar", "props": {"text": "Listo"}}]}),
         ("design_apply", {})]
turnos = [[("tool_calls", [{"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}]),
           ("finish", "tool_calls")] for i, (n, a) in enumerate(pasos)] + [[("content", "Hecho."), ("finish", "stop")]]
dicho = [{"role": "user", "content": "poné Listo en vez de Guardar y pasalo al código"}]


class Guion(list):
    def cancel(self):
        pass


agent.Agent(lambda m, t: Guion(turnos.pop(0)), tb).run(dicho, lambda *a: None, threading.Event())
check("el agente lo hace de punta a punta", "'Listo'" in leer(app) or '"Listo"' in leer(app), dicho)
d.cerrar()
check("CONTROL: el otro archivo quedó intacto", leer(control) == APP)
# la ventana de CodeAgent: el botón abre la app, y lo que se escribe en el panel del diseñador llega al chat
dsapi.list_models = lambda key: dsapi.FALLBACK_MODELS
dsapi.get_balance = lambda key: {"available": True, "text": ""}
cfg = dsapi.Config(os.path.join(base, "cfg2"))
root = tk.Tk()
vistos, sigue = [], threading.Event()


def modelo(entry, msgs, tools):
    vistos.append(str(msgs[-1]["content"]))
    sigue.wait(10)
    return Guion([("content", "Hecho."), ("finish", "stop")])


ca = dc.App(root, cfg, stream_factory=modelo, interactive=False)
cfg.set_session_key("sk-prueba")
ca.key_changed()


def bombear(cond, seg=20):
    fin = time.time() + seg
    while time.time() < fin and not cond():
        root.update()
        time.sleep(0.02)
    return cond()


bombear(lambda: False, 1)
ca.open_designer()
check("el botón sin carpeta abierta avisa", ca.warnings and "carpeta" in ca.warnings[-1], ca.warnings)
ca.use_folder(ws)
ca.launch_designer(app)
check("el botón abre la app", bombear(lambda: ca.diseno.abierto and "abierto en el diseñador" in ca.chat.get_text()), ca.warnings)
ca._on_design_event({"evento": "pedido", "texto": "hacelo más ancho", "elegidos": [".!frame.!button (Guardar)"]})
check("el pedido del panel llega al modelo con lo elegido", bombear(lambda: vistos) and "hacelo más ancho" in vistos[0]
      and ".!frame.!button" in vistos[0], (vistos, ca.warnings))
ca._on_design_event({"evento": "pedido", "texto": "otro", "elegidos": []})
bombear(lambda: False, 1)
check("ocupado: no se manda dos veces", len(vistos) == 1 and ca.diseno.abierto)
sigue.set()
bombear(lambda: not ca.busy)
proc = ca.diseno.proc
ca.on_close()
check("al cerrar CodeAgent se cierra la app", hasta(lambda: proc.poll() is not None))
print("\nFALLAS:", fallas or "ninguna")
sys.exit(1 if fallas else 0)
