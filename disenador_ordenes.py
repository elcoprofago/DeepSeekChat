"""Las órdenes de CodeAgent dentro de la aplicación que se está diseñando.

diseno.py (CodeAgent) abre la app con disenador.py y le pasa un puerto local y una clave por variables de entorno. Por ese
canal, JSON de a una línea, llegan las órdenes que el modelo interpretó del chat y vuelven los resultados; en el otro
sentido van los pedidos que la persona escribe en el panel del diseñador. Todo lo que toca la ventana corre en el hilo de
Tk: un hilo lee el canal y deja las órdenes en una cola que la ventana vacía sola.
"""
import base64
import hashlib
import json
import os
import queue
import socket
import threading
import tkinter as tk
from tkinter import ttk

PUERTO, CLAVE = 'CODEAGENT_DISENO_PUERTO', 'CODEAGENT_DISENO_CLAVE'
CADA_MS = 40
ASIENTO_MS = 700        # desde que la ventana se ve hasta encender el diseño: la app termina de armarse
MAX_RENGLONES = 160
NO_VAN = {'command', 'textvariable', 'variable', 'listvariable', 'xscrollcommand', 'yscrollcommand', 'validatecommand',
          'invalidcommand', 'postcommand', 'menu', 'labelwidget', 'class', 'image'}
ALINEAR = {'left': 'izquierda', 'right': 'derecha', 'top': 'arriba', 'bottom': 'abajo', 'center_x': 'centro_h',
           'center_y': 'centro_v'}
IGUALAR = {'width': 'ancho', 'height': 'alto', 'size': 'tamano'}
ESTIRAR = {'width': 'ancho', 'height': 'alto', 'none': 'no'}
# valores por defecto que solo ocupan lugar en el árbol que lee el modelo
OBVIOS = {('anchor', 'center'), ('side', 'top'), ('rowspan', '1'), ('columnspan', '1'), ('bordermode', 'inside')}


class Orden(Exception):
    """La orden no se puede cumplir; el texto vuelve al modelo."""


def desde_entorno(codigo, version):
    """El canal con CodeAgent, o None si el diseñador se abrió solo. Las variables se quitan: son del diseñador, no de la app."""
    puerto, clave = os.environ.pop(PUERTO, ''), os.environ.pop(CLAVE, '')
    return Canal(int(puerto), clave, codigo, version) if puerto else None


def conectar(info, texto, contenedores, opciones):
    """disenador.py entrega sus funciones al cargarse (corre como __main__: importarlo acá lo cargaría dos veces)."""
    global info_gestor, texto_de, CONTENEDORES, OPCIONES
    info_gestor, texto_de, CONTENEDORES, OPCIONES = info, texto, contenedores, opciones


def texto_tcl(v):
    """Un valor JSON como lo acepta Tk: [0, 8] es "0 8", true es 1."""
    if isinstance(v, bool):
        return '1' if v else '0'
    return tk._join(v) if isinstance(v, (list, tuple)) else str(v)


class Canal:
    def __init__(self, puerto, clave, codigo, version):
        self.codigo, self.version = codigo, version
        self.cola = queue.Queue()
        self.llave = threading.Lock()
        self.md = None
        self.elegidos = []      # lo que la persona tenía elegido al llegar la orden: eso es «selected»
        self.sock = socket.create_connection(('127.0.0.1', puerto), timeout=10)
        self.sock.settimeout(None)
        self.vivo = True
        self.mandar({'clave': clave, 'version': version})
        threading.Thread(target=self.leer, daemon=True).start()

    # --- transporte ---
    def mandar(self, dato):
        try:
            with self.llave:
                self.sock.sendall(json.dumps(dato, ensure_ascii=False).encode('utf-8') + b'\n')
        except OSError:
            self.vivo = False

    def evento(self, cual, **datos):
        self.mandar(dict(datos, evento=cual, elegidos=[self.ref(w) for w in self.md.elegidos()]))

    def leer(self):
        try:
            with self.sock.makefile('r', encoding='utf-8', newline='\n') as f:
                for linea in f:
                    self.cola.put(json.loads(linea))
        except (OSError, ValueError):
            pass
        self.vivo = False

    # --- ventana ---
    def agregar(self, raiz, md):
        md.canal = self
        raiz.after(CADA_MS, lambda: self.esperar_ventana(raiz, md))

    def esperar_ventana(self, raiz, md):
        """La ventana que se diseña es la primera que se ve (una app puede crear otra antes, escondida)."""
        if self.md is not None and self.existe(self.md.top):
            return
        if not raiz.winfo_viewable():
            raiz.after(CADA_MS, lambda: self.esperar_ventana(raiz, md))
            return
        self.md = md
        raiz.after(ASIENTO_MS, lambda: self.empezar(md))

    @staticmethod
    def existe(w):
        try:
            return bool(w.winfo_exists())
        except tk.TclError:
            return False

    def empezar(self, md):
        md.encender()
        self.evento('lista')
        self.atender(md)

    def atender(self, md):
        while True:
            try:
                o = self.cola.get_nowait()
            except queue.Empty:
                break
            try:
                r = getattr(self, 'orden_' + o['orden'])(md, **o.get('datos', {}))
            except Orden as ex:
                r = {'error': str(ex)}
            except Exception as ex:     # la app de la persona no se cae por una orden mal armada
                r = {'error': f'{type(ex).__name__}: {ex}'}
            self.mandar(dict(r, id=o['id']))
            if o['orden'] == 'cerrar':
                md.top.destroy()
                return
        if self.vivo:
            md.top.after(CADA_MS, lambda: self.atender(md))

    # --- mirar ---
    def origen(self, w):
        """archivo.py:línea donde el código crea el control, o ''."""
        crear = self.codigo.ORIGEN.get(str(w), {}).get('crear')
        if not crear:
            return ''
        fn, linea = min(crear)[:2]
        return f'{os.path.basename(fn)}:{linea}'

    def ref(self, w):
        return f'{w} ({self.md.nombre(w)})'

    def renglon(self, w, sangria=0):
        md = self.md
        x, y = w.winfo_rootx() - md.top.winfo_rootx(), w.winfo_rooty() - md.top.winfo_rooty()
        g, op = info_gestor(w)
        # en grid, la fila y la columna 0 también son datos
        utiles = ' '.join(f'{k}={v}' for k, v in op.items()
                          if k in ('row', 'column') or (v not in ('', 'none', '0') and (k, v) not in OBVIOS))
        texto = texto_de(w)
        partes = [f'{"  " * sangria}{w}', w.winfo_class(), repr(texto) if texto else '',
                  f'var={md.nombres[w]}' if md.nombres.get(w) else '',
                  f'{w.winfo_width()}x{w.winfo_height()}+{x}+{y}', f'{g}[{utiles}]' if g else '', self.origen(w)]
        return ' '.join(p for p in partes if p)

    def orden_mirar(self, md, control=None):
        md.top.update_idletasks()
        self.elegidos = md.elegidos()
        base = self.resolver(md, control) if control else md.top
        if base is md.top:
            renglones = [f'. window {str(md.top.title())!r} {md.top.winfo_width()}x{md.top.winfo_height()}']
            nivel = 0
        else:
            renglones = [self.renglon(base)]
            nivel = str(base).count('.')
        hijos = list(md.controles(base))
        renglones += [self.renglon(w, str(w).count('.') - nivel) for w in hijos[:MAX_RENGLONES]]
        if len(hijos) > MAX_RENGLONES:
            renglones.append(f'... {len(hijos) - MAX_RENGLONES} more: pass "control" with a container to see its content')
        if control:
            props = [f'{k}={base.cget(k)}' for k in base.keys() if str(base.cget(k))]
            renglones.append('properties: ' + ', '.join(props))
        renglones.append('selected by the user: ' + (', '.join(self.ref(w) for w in self.elegidos) or 'nothing'))
        if md.historia:
            renglones.append(f'changes not yet in the code ({len(md.historia)}):')
            renglones += [f'  {i}. {md.describir_cambio(r)}' for i, r in enumerate(md.historia, 1)][-30:]
        else:
            previos = md.anteriores()[1]
            if previos:
                renglones.append(f'{len(previos)} change(s) from a previous design session never reached the code; '
                                 'the action {"do":"reapply"} brings them back (only if the user wants them)')
        return {'texto': '\n'.join(renglones), 'cambios': len(md.historia)}

    # --- hacer ---
    def resolver(self, md, que):
        """El control por su ruta Tk, el nombre de su variable o su texto."""
        que = str(que).strip()
        if que == 'selected':
            if not self.elegidos:
                raise Orden('nothing is selected in the window; ask the user to click the control, or use its path')
            return self.elegidos[0]
        if que in ('.', ''):
            return md.top
        w = md.buscar(que) if que.startswith('.') else None
        if w is not None and not getattr(w, '_disenador', False):
            return w
        vivos = list(md.controles())
        for prueba in (lambda c: md.nombres.get(c) == que, lambda c: texto_de(c) == que,
                       lambda c: texto_de(c).lower() == que.lower()):
            hay = [c for c in vivos if prueba(c)]
            if len(hay) == 1:
                return hay[0]
            if hay:
                raise Orden(f'"{que}" matches several controls, use the path: ' + ', '.join(map(str, hay[:8])))
        raise Orden(f'control "{que}" not found; look at the window with design_view and copy its path')

    def orden_hacer(self, md, acciones):
        if not md.activo:
            md.encender()
        self.elegidos = previa = md.elegidos()
        hechas, tocados, cambia_sel, error = [], [], False, None
        for i, a in enumerate(acciones, 1):
            a = dict(a) if isinstance(a, dict) else {}
            do = str(a.pop('do', ''))
            fn = getattr(self, 'hacer_' + do, None)
            md.ultimo_aviso = ''
            try:
                if fn is None:
                    raise Orden('unknown action. Valid values of "do": '
                                + ', '.join(n[6:] for n in dir(self) if n.startswith('hacer_')))
                antes = (len(md.historia), len(md.rehacer))
                w = fn(md, **a)
                md.top.update_idletasks()
                if do not in ('select', 'preview') and antes == (len(md.historia), len(md.rehacer)):
                    if md.ultimo_aviso and not md.ultimo_aviso.startswith('Ya estaba'):
                        raise Orden(md.ultimo_aviso)
                    if do in ('undo', 'redo'):
                        raise Orden('nothing to ' + do)
                    md.ultimo_aviso = 'it was already like that'     # pedir lo que ya está no es una falla
            except (Orden, tk.TclError, KeyError, ValueError, AttributeError) as ex:
                error = f'action {i} ({do}) was not applied: {ex}'
                break
            except TypeError as ex:
                error = f'action {i} ({do}) has wrong parameters: {str(ex).replace("Canal.hacer_", "")}'
                break
            cambia_sel |= do in ('select', 'add')
            hechas.append(f'{i}. {do}: ' + (' '.join(md.ultimo_aviso.split()) or 'ok'))
            tocados += [x for x in (w if isinstance(w, list) else [w]) if x is not None and x not in tocados]
        if not cambia_sel:      # «este» sigue siendo lo que la persona había elegido
            vivos = [w for w in previa if self.existe(w) and w.winfo_ismapped()]
            md.extras = vivos[1:]
            md.seleccionar(vivos[0] if vivos else None, conservar=True)
        renglones = hechas + ['now: ' + self.renglon(w) for w in tocados if w is not md.top and self.existe(w)
                              and w.winfo_manager()]
        if error:
            renglones.append(error + ('. The actions after it were not tried' if len(acciones) > len(hechas) + 1 else ''))
        return {'texto': '\n'.join(renglones), 'hechas': len(hechas), 'fallo': bool(error), 'cambios': len(md.historia)}

    def hacer_set(self, md, target, props):
        w = self.resolver(md, target)
        validas = set(w.keys())
        for k in props:
            if k in NO_VAN:
                raise Orden(f'"{k}" belongs to the code: write it with edit_file')
            if k not in validas:
                raise Orden(f'{w.winfo_class()} has no option "{k}"'
                            + (' (that is a layout option: use the action "layout")' if k in OPCIONES.get(w.winfo_manager(), ())
                               else ' (ttk widget: colors and fonts come from its style, in the code)'
                               if isinstance(w, ttk.Widget) else ''))
        if 'text' in props and 'textvariable' in validas and str(w.cget('textvariable')):
            raise Orden('its text comes from a variable (textvariable): change it in the code with edit_file')
        md.hacer(w, 'control', {k: texto_tcl(v) for k, v in props.items()})
        return w

    def hacer_layout(self, md, target, props):
        w = self.resolver(md, target)
        g = w.winfo_manager()
        validas = OPCIONES.get(g, ())
        malas = [k for k in props if k not in validas]
        if malas:
            raise Orden(f'it is placed with {g or "nothing"}, which has no option {", ".join(malas)}. '
                        f'Valid: {", ".join(validas)}. To change its order or container use "move"')
        md.hacer(w, g, {k: texto_tcl(v) for k, v in props.items()})
        return w

    def hacer_stretch(self, md, target, how):
        como = self.opcion(ESTIRAR, how)
        md.seleccionar(self.resolver(md, target))
        md.estirar(como)
        return md.sel

    def hacer_weight(self, md, target, index, weight, row=False):
        md.hacer(self.resolver(md, target), 'rowconfigure' if row else 'columnconfigure',
                 {'indice': str(int(index)), 'weight': str(int(weight))})

    def hacer_add(self, md, kind, props=None, into=None, after=None, layout=None, name=None):
        if into and after:
            raise Orden('use "into" (a container) or "after" (a control), not both')
        junto = self.resolver(md, after or into or '.')
        if not after and junto is not md.top and junto.winfo_class() not in CONTENEDORES:
            raise Orden(f'{junto} is not a container; use "after" to put the new control next to it')
        kind = str(kind)
        usar_ttk = kind.startswith('ttk.') or not hasattr(tk, kind)     # Combobox, Treeview... solo existen en ttk
        kind = kind.removeprefix('ttk.').removeprefix('tk.')
        clase = getattr(ttk if usar_ttk else tk, kind, None)
        if not (isinstance(clase, type) and issubclass(clase, tk.Widget)) or kind in ('Menu', 'Widget'):
            raise Orden(f'"{kind}" is not a widget that can be added (Button, Label, Entry, Frame, LabelFrame, Text, '
                        'Listbox, Checkbutton, Radiobutton, ttk.Button, Combobox, Treeview...)')
        props = {k: texto_tcl(v) for k, v in (props or {}).items()}
        for k in props:
            if k in NO_VAN:
                raise Orden(f'"{k}" belongs to the code: write it after design_apply')
        base = ''.join(c if c.isalnum() else '_' for c in str(name or 'nuevo_' + kind).lower())
        if kind in ('Frame', 'LabelFrame', 'Labelframe'):    # un panel vacío no se vería
            props = {'width': '120', 'height': '40', **props}
        md.seleccionar(None if junto is md.top else junto)
        return md.agregar(kind, props, base, usar_ttk, ubicacion={k: texto_tcl(v) for k, v in (layout or {}).items()})

    def hacer_duplicate(self, md, target):
        md.seleccionar(self.resolver(md, target))
        md.duplicar()
        return md.sel

    def hacer_delete(self, md, target):
        w = self.resolver(md, target)
        if w is md.top:
            raise Orden('the window itself cannot be deleted')
        md.seleccionar(w)
        md.borrar()

    def hacer_move(self, md, target, into=None, before=None, after=None):
        w = self.resolver(md, target)
        if sum(bool(x) for x in (into, before, after)) != 1:
            raise Orden('use exactly one of "into", "before", "after"')
        if into:
            panel = self.resolver(md, into)
            if panel is not md.top and panel.winfo_class() not in CONTENEDORES:
                raise Orden(f'{panel} is not a container')
            if panel is w.master or md.es_de(panel, w):
                raise Orden('it is already there' if panel is w.master else 'a container cannot go inside itself')
            md.mudar(w, panel, None)
            return md.sel
        vecino = self.resolver(md, before or after)
        if md.es_de(vecino, w):
            raise Orden('the neighbour must be another control')
        if vecino.master is not w.master:
            if before:
                raise Orden('they are in different containers: use "after" or "into"')
            md.mudar(w, vecino.master, vecino)
            return md.sel
        if w.winfo_manager() != 'pack' or vecino.winfo_manager() != 'pack':
            raise Orden('order only exists with pack; here use "layout" with row/column or x/y')
        orden = [str(s) for s in w.master.pack_slaves()]
        nuevo = [s for s in orden if s != str(w)]
        nuevo.insert(nuevo.index(str(vecino)) + (0 if before else 1), str(w))
        if nuevo == orden:
            raise Orden('it is already there')
        md.hacer(w, 'orden', {'orden': nuevo}, antes={'orden': orden})
        return w

    def elegir(self, md, targets):
        """Los elige como si fuera con Ctrl+clic; el primero es la referencia."""
        ws = (list(self.elegidos) if targets in ('selected', ['selected'])
              else [self.resolver(md, t) for t in targets] if isinstance(targets, list) else [])
        if len(ws) < 2:
            raise Orden('"targets" must be a list of two or more controls; the first one is the reference')
        md.extras = ws[1:]
        md.seleccionar(ws[0], conservar=True)
        return ws

    def hacer_align(self, md, targets, how):
        como = self.opcion(ALINEAR, how)
        ws = self.elegir(md, targets)
        md.alinear(como)
        return ws

    def hacer_same(self, md, targets, how):
        que = self.opcion(IGUALAR, how)
        ws = self.elegir(md, targets)
        md.igualar(que)
        return ws

    def hacer_select(self, md, target):
        md.seleccionar(self.resolver(md, target))

    def hacer_undo(self, md, times=1):
        for _ in range(min(int(times), len(md.historia)) or 1):
            md.deshacer()

    def hacer_redo(self, md):
        md.re_hacer()

    def hacer_reapply(self, md):
        if md.historia:
            raise Orden('there are already changes in this session; undo them or apply them first')
        md.reaplicar()

    def hacer_preview(self, md, on=True):
        if md.vista != bool(on):
            md.vista_previa()

    @staticmethod
    def opcion(tabla, v):
        if v not in tabla:
            raise Orden(f'"how" must be one of: {", ".join(tabla)}')
        return tabla[v]

    # --- pasar al código: acá se calcula; escribe CodeAgent, con permiso y copia ---
    def orden_plan(self, md):
        fuentes, pendientes = self.codigo.planear(md.historia)
        archivos = []
        for fn, fu in fuentes.items():
            nuevo = fu.nuevo()
            compile(nuevo, fn, 'exec')
            archivos.append({'ruta': fn, 'antes': hashlib.sha1(fu.datos).hexdigest(),
                             'nuevo': base64.b64encode(nuevo).decode('ascii'),
                             'cambios': [md.describir_cambio(r) for r in fu.registros]})
        return {'archivos': archivos, 'pendientes': [self.explicar(md, r, m) for r, m in pendientes],
                'cambios': len(md.historia)}

    def explicar(self, md, r, motivo):
        """Un cambio que el modelo tiene que escribir a mano, con todo lo que necesita saber."""
        w = md.buscar(r['ruta'])
        donde = self.origen(w) if w is not None else ''
        texto = r['ruta'] + (f' (created at {donde})' if donde else '') + f': {md.describir_cambio(r)}'
        if r['tipo'] in ('crear', 'mudar', 'orden'):
            d = r['despues']
            texto += ' | ' + json.dumps(d, ensure_ascii=False)
            padre = md.buscar(d.get('padre') or d.get('ubicacion', {}).get('in') or '')
            if padre is not None and self.origen(padre):
                texto += f' | container created at {self.origen(padre)}'
        return f'{texto} | why: {motivo}'

    def orden_pasado(self, md, archivos):
        """Los cambios ya están en el código o en manos del modelo: no se ofrecen más para reaplicar. El archivo queda."""
        for fn in archivos:
            self.codigo.HUELLAS[fn] = None
        md.marcar_pasado(archivos)
        md.historia = []
        md.rehacer.clear()
        md.archivo = None
        md.despues_de_cambiar()
        return {}

    # --- otras ---
    def orden_avisar(self, md, texto, pedido=None):
        md.avisar(texto)
        if pedido and md.panel and not md.v_pedido.get():
            md.v_pedido.set(pedido)
        return {}

    def orden_mostrar(self, md):
        if not md.activo:
            md.encender()
        for v in (md.top, md.panel):
            v.deiconify()
            v.lift()
        md.panel.focus_force()
        return {}

    def orden_cerrar(self, md):
        return {}
