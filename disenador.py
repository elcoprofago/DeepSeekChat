"""Modo diseño para cualquier ventana Tkinter, sin modificar la aplicación.

Es la parte de CodeAgent que corre dentro de la aplicación que se diseña: la abre diseno.py, y por disenador_ordenes.py
recibe las órdenes que el modelo interpreta del chat. También se puede usar sola.

Uso:
    python disenador.py <app.py> [argumentos de la app]
    python disenador.py --captura salida.png [--espera 4] <app.py> ...

Con F12 se activa/desactiva el modo diseño (Esc también lo apaga; F11, vista previa sin marcas). Con el modo encendido:
clic selecciona un control, arrastrarlo lo cambia de lugar, el cuadradito de la esquina lo
estira, el panel permite editar sus opciones, y Ctrl+Z / Ctrl+Y deshacen y rehacen. Cada
cambio se guarda solo en la carpeta de datos de CodeAgent (diseno\\cambios). "Pasar al código" escribe en el
fuente de la app los cambios que puede ubicar con certeza; los demás los escribe el modelo.

También se puede importar: `import disenador; disenador.instalar(raiz)`.
"""
import glob
import gc
import json
import os
import runpy
import sys
import time
import tkinter as tk
from tkinter import ttk

import disenador_codigo as codigo
import disenador_ordenes as ordenes

AQUI = os.path.dirname(os.path.abspath(__file__))
# se lee ejecutando el archivo, sin importarlo: la app que se diseña puede tener su propio módulo «version»
VERSION = runpy.run_path(os.path.join(AQUI, 'version.py'))['VERSION']

COLORES = {'pack': '#ff3b30', 'grid': '#007aff', 'place': '#34c759', '': '#ff9500'}
COLOR_SEL = '#ff00ff'
COLOR_EXTRA = '#b04cff'   # los demás elegidos con Ctrl+clic (el fucsia es la referencia)
GROSOR = 2
ETIQUETA = 'Disenador'      # bindtag que se pone primero en cada control mientras dura el modo diseño
OPCIONES_CONTROL = ('text', 'width', 'height', 'padx', 'pady', 'font', 'bg', 'fg')
OPCIONES_GESTOR = {
    'pack': ('side', 'fill', 'expand', 'anchor', 'padx', 'pady', 'ipadx', 'ipady'),
    'grid': ('row', 'column', 'rowspan', 'columnspan', 'sticky', 'padx', 'pady', 'ipadx', 'ipady'),
    'place': ('x', 'y', 'width', 'height', 'relx', 'rely', 'relwidth', 'relheight', 'anchor'),
}
ELECCIONES = {
    'side': ('top', 'bottom', 'left', 'right'), 'fill': ('none', 'x', 'y', 'both'), 'expand': ('0', '1'),
    'anchor': ('center', 'n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw'),
    'sticky': ('', 'ew', 'ns', 'nsew', 'n', 's', 'e', 'w', 'nw', 'ne', 'sw', 'se'),
}
UMBRAL_ARRASTRE = 5
IMAN = 6                  # a cuántos puntos de un borde ajeno se pega lo que se mueve o estira
COLOR_GUIA = '#00c8ff'
# Propiedades que no se editan a mano (variables, comandos, internas de Tk)
NO_EDITABLES = {'class', 'container', 'colormap', 'visual', 'screen', 'use', 'command', 'textvariable', 'variable',
                'xscrollcommand', 'yscrollcommand', 'validatecommand', 'invalidcommand', 'postcommand', 'menu',
                'listvariable', 'labelwidget', 'style'}
VALORES = {
    'relief': ('flat', 'raised', 'sunken', 'groove', 'ridge', 'solid'),
    'overrelief': ('', 'flat', 'raised', 'sunken', 'groove', 'ridge', 'solid'),
    'justify': ('left', 'center', 'right'), 'state': ('normal', 'disabled', 'active', 'readonly'),
    'anchor': ('center', 'n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw'),
    'compound': ('none', 'left', 'right', 'top', 'bottom', 'center'), 'wrap': ('none', 'char', 'word'),
    'orient': ('horizontal', 'vertical'), 'selectmode': ('browse', 'single', 'multiple', 'extended'),
    'cursor': ('', 'arrow', 'hand2', 'xterm', 'watch', 'fleur', 'crosshair'), 'takefocus': ('', '0', '1'),
}
# Caja de herramientas: (rótulo del botón, clase de tkinter, opciones iniciales)
CAJA = (
    ('Botón', 'Button', {'text': 'Botón nuevo'}),
    ('Rótulo', 'Label', {'text': 'Rótulo nuevo'}),
    ('Campo', 'Entry', {'width': '20'}),
    ('Casilla', 'Checkbutton', {'text': 'Casilla nueva'}),
    ('Opción', 'Radiobutton', {'text': 'Opción nueva'}),
    ('Lista', 'Listbox', {'width': '20', 'height': '4'}),
    ('Texto', 'Text', {'width': '30', 'height': '4'}),
    ('Panel', 'Frame', {'width': '120', 'height': '40', 'relief': 'groove', 'bd': '2'}),
    ('Marco', 'LabelFrame', {'text': 'Marco nuevo', 'width': '140', 'height': '60'}),
)
CONTENEDORES = {'Frame', 'Labelframe', 'LabelFrame', 'TFrame', 'TLabelframe', 'Toplevel', 'Tk'}
FLECHAS = {'Left': (-1, 0), 'Right': (1, 0), 'Up': (0, -1), 'Down': (0, 1)}
CARPETA = (os.environ.pop('CODEAGENT_DISENO_DIR', '')
           or os.path.join(os.environ.get('APPDATA', '.'), 'DeepSeekChat', 'diseno', 'cambios'))


def info_gestor(w):
    """Gestor y todas sus opciones, como texto."""
    try:
        g = w.winfo_manager()
        op = getattr(w, f'{g}_info')() if g in OPCIONES_GESTOR else {}
    except tk.TclError:
        return '', {}
    op.pop('in', None)
    # un margen de dos valores llega como tupla (0, 8): se escribe como Tk lo acepta, "0 8"
    return g, {k: ' '.join(map(str, v)) if isinstance(v, (tuple, list)) else str(v) for k, v in op.items()}


def olvidar(w):
    g = w.winfo_manager()
    if g in OPCIONES_GESTOR:
        getattr(w, f'{g}_forget')()


def es_fondo(w):
    """Un fondo (imagen o color) puesto con place a todo el tamaño de su panel, sin texto: no es un control
    que se acomode. Elegirlo en vez del panel era la confusión de la 0.4.0 con el fondo de mosaico del Monitor."""
    try:
        if w.winfo_manager() != 'place' or texto_de(w):
            return False
        op = w.place_info()
        return float(op.get('relwidth') or 0) >= 1 and float(op.get('relheight') or 0) >= 1
    except (tk.TclError, ValueError):
        return False


def texto_de(w):
    try:
        t = str(w.cget('text')).strip()
        return '' if not t or t.startswith('PY_VAR') else t[:30]
    except tk.TclError:
        return ''


ordenes.conectar(info_gestor, texto_de, CONTENEDORES, OPCIONES_GESTOR)


class ModoDiseno:
    def __init__(self, top):
        self.top = top
        self.activo = False
        self.vista = False      # vista previa: sin marcas y la app responde a los clics
        self.marcas = {}        # control -> [4 bordes, etiqueta o None]
        self.nombres = {}
        self.panel = None
        self.sel = None
        self.extras = []        # otros elegidos con Ctrl+clic; self.sel es la referencia para alinear e igualar
        self.extra_marcas = []
        self.hover = None
        self.arrastre = None
        self.historia = []      # cambios aplicados (lo que se guarda)
        self.rehacer = []
        self.archivo = None
        self.ultimo_aviso = ''
        self.canal = None       # la conexión con CodeAgent (disenador_ordenes.Canal), si lo abrió él
        self.app = os.path.splitext(os.path.basename(sys.argv[0] or 'app'))[0] or 'app'
        top.bind_all('<F12>', lambda e: self.alternar(), add='+')
        top.bind_all('<F11>', lambda e: self.vista_previa() if self.activo else None, add='+')
        top.bind_all('<Escape>', lambda e: self.apagar() if self.activo else None, add='+')
        top.bind_all('<Control-z>', lambda e: self.deshacer() if self.editando(e) else None, add='+')
        top.bind_all('<Control-y>', lambda e: self.re_hacer() if self.editando(e) else None, add='+')
        top.bind_all('<Delete>', lambda e: self.borrar() if self.editando(e) else None, add='+')
        top.bind_all('<Control-d>', lambda e: self.duplicar() if self.editando(e) else None,
                     add='+')
        for tecla in FLECHAS:
            top.bind_all(f'<{tecla}>', lambda e, t=tecla: self.al_flecha(e, t, 1), add='+')
            top.bind_all(f'<Shift-{tecla}>', lambda e, t=tecla: self.al_flecha(e, t, 10), add='+')
        # si la ventana o un control cambian de tamaño, las marcas se reacomodan solas (antes había que usar F12)
        top.bind('<Configure>', self.al_cambiar_tamano, add='+')
        self.redibujo = None
        # Con el modo diseño encendido, los clics van al diseñador y no a la app ("break").
        top.bind_class(ETIQUETA, '<Motion>', self.al_mover)
        top.bind_class(ETIQUETA, '<Button-1>', self.al_apretar)
        top.bind_class(ETIQUETA, '<Double-Button-1>', self.al_apretar)  # clic y arrastre seguidos
        top.bind_class(ETIQUETA, '<B1-Motion>', self.al_arrastrar)
        top.bind_class(ETIQUETA, '<ButtonRelease-1>', self.al_soltar)
        for ev in ('<Button-3>', '<ButtonRelease-3>', '<MouseWheel>'):
            top.bind_class(ETIQUETA, ev, lambda e: 'break')

    def editando(self, e):
        return self.activo and not self.vista and not self.en_texto(e)

    # --- vista previa: la ventana como la ve el usuario, y la app responde (F11 o el botón) ---
    def vista_previa(self):
        if not self.vista:
            self.vista = True
            self.arrastre = None
            for ms in self.marcas.values():
                for m in ms:
                    if m:
                        m.place_forget()
            for m in self.sel_marcas + self.extra_marcas + self.guias + self.fantasma:
                m.place_forget()
            for w in self.controles():
                try:
                    w.bindtags(tuple(t for t in w.bindtags() if t != ETIQUETA))
                except tk.TclError:
                    pass
            self.b_vista.config(text='✎ Volver al diseño (F11)', bg='#ffe08a')
            self.avisar('Vista previa: así se ve la ventana, y los clics van a la aplicación. '
                        'F11 o «Volver al diseño» para seguir editando.')
        else:
            self.vista = False
            self.b_vista.config(text='👁 Vista previa (F11)', bg=self.b_vista_bg)
            self.avisar('De vuelta en el diseño.')
            self.dibujar()

    @staticmethod
    def en_texto(e):
        return isinstance(e.widget, (tk.Entry, ttk.Entry, tk.Text, tk.Listbox, ttk.Treeview, tk.Spinbox))

    def al_cambiar_tamano(self, e):
        if not self.activo or self.vista or getattr(e.widget, '_disenador', False) or self.arrastre:
            return
        if self.redibujo:
            self.top.after_cancel(self.redibujo)
        self.redibujo = self.top.after(250, self.redibujar)

    def redibujar(self):
        self.redibujo = None
        self.dibujar()

    # --- flechas: mover de a 1 punto (Mayús: de a 10) ---
    def al_flecha(self, e, tecla, paso):
        if not self.activo or self.vista or self.sel is None or self.en_texto(e):
            return
        dx, dy = (v * paso for v in FLECHAS[tecla])
        w = self.sel
        r = self.desplazado(w, dx, dy)
        if r is None:
            return 'break'
        g, antes, d = r
        try:
            self.poner(w, g, d)
        except tk.TclError as ex:
            self.avisar(f'No se pudo mover: {ex}')
            return 'break'
        ult = self.historia[-1] if self.historia else None
        if ult and ult.get('flecha') and ult['ruta'] == str(w) and set(ult['despues']) == set(d):
            ult['despues'] = {k: str(v) for k, v in d.items()}   # varias flechas seguidas: un solo cambio
            self.rehacer.clear()
            self.despues_de_cambiar()
        else:
            rec = self.registro(w, g, antes, d)
            rec['flecha'] = True
            self.registrar(rec)
        return 'break'

    @staticmethod
    def desplazado(w, dx, dy):
        """(gestor, antes, después) para correr w dx, dy puntos; None si no tiene gestor.
        place: x/y. pack/grid: pasa margen de un lado al otro (padx izquierda/derecha, pady arriba/abajo)."""
        g, op = info_gestor(w)
        d = {}
        if g == 'place':
            for clave, delta in (('x', dx), ('y', dy)):
                if delta:
                    d[clave] = str(int(float(op.get(clave) or 0)) + delta)
        elif g in ('pack', 'grid'):
            for clave, delta in (('padx', dx), ('pady', dy)):
                if delta:
                    partes = [int(float(x)) for x in str(op.get(clave) or '0').split()] or [0]
                    a, b = (partes + partes)[:2]
                    a, b = max(0, a + delta), max(0, b - delta)
                    d[clave] = f'{a} {b}' if a != b else str(a)
        else:
            return None
        return g, {k: op.get(k, '') for k in d}, d

    # --- nombres y recorrido ---
    def nombre(self, w):
        """Nombre del código si lo tiene; si no, qué es y qué dice («botón "Pausa"»)."""
        if self.nombres.get(w):
            return self.nombres[w]
        clase = {'Button': 'botón', 'Label': 'rótulo', 'Frame': 'panel', 'Checkbutton': 'casilla',
                 'Entry': 'campo', 'Canvas': 'dibujo', 'Text': 'texto', 'Listbox': 'lista',
                 'Scrollbar': 'barra', 'Combobox': 'desplegable', 'Spinbox': 'número'}
        c = w.winfo_class()
        clase = clase.get(c[1:] if c.startswith('T') and c[1:] in clase else c, c)
        t = texto_de(w) or self.primer_texto(w)
        return f'{clase} «{t}»' if t else clase

    @staticmethod
    def primer_texto(w):
        """Para un panel sin nombre: el primer texto que tiene adentro (su título, casi siempre)."""
        cola = list(w.winfo_children())
        while cola[:200]:
            h = cola.pop(0)
            t = texto_de(h)
            if t:
                return t[:20] + ('…' if len(t) > 20 else '')
            cola += h.winfo_children()
        return ''

    def armar_nombres(self):
        """Nombre legible: el atributo de la app que guarda el control (self.tabla -> "tabla")."""
        self.nombres = {}
        for k, v in vars(self.top).items():
            if isinstance(v, tk.Misc):
                self.nombres.setdefault(v, k)
        for k, v in vars(self.top).items():   # un nivel más: objetos de la app que guardan controles
            for obj in (v if isinstance(v, (list, tuple)) else [v]):
                if hasattr(obj, '__dict__') and not isinstance(obj, tk.Misc):
                    for k2, v2 in vars(obj).items():
                        if isinstance(v2, tk.Misc):
                            self.nombres.setdefault(v2, f'{k}.{k2}')

    def controles(self, w=None):
        w = w or self.top
        for h in w.winfo_children():
            if isinstance(h, tk.Toplevel) or getattr(h, '_disenador', False):
                continue
            if h.winfo_ismapped() and not es_fondo(h):
                yield h
                yield from self.controles(h)

    def mas_profundo(self, w, x, y):
        for h in reversed(w.winfo_children()):  # los últimos quedan encima
            if (isinstance(h, tk.Toplevel) or getattr(h, '_disenador', False) or not h.winfo_ismapped()
                    or es_fondo(h)):
                continue
            if (h.winfo_rootx() <= x < h.winfo_rootx() + h.winfo_width()
                    and h.winfo_rooty() <= y < h.winfo_rooty() + h.winfo_height()):
                return self.mas_profundo(h, x, y) or h
        return None

    def control_en(self, x, y):
        w = self.top.winfo_containing(x, y)
        if w is None:
            return None
        if hasattr(w, '_duenio'):  # cayó sobre un borde o etiqueta: el control real que hay debajo
            w = self.mas_profundo(self.top, x, y) or w._duenio
        while w is not None and w is not self.top and es_fondo(w):   # clic en un fondo: es el panel
            w = w.master
        if w is None or getattr(w, '_disenador', False) or w.winfo_toplevel() is not self.top or w is self.top:
            return None
        return w

    # --- encender / apagar ---
    def alternar(self):
        self.apagar() if self.activo else self.encender()

    def encender(self):
        self.activo = True
        self.armar_nombres()
        self.abrir_panel()
        self.crear_seleccion()
        self.dibujar()

    def apagar(self):
        self.activo = False
        self.vista = False
        for w in list(self.marcas):
            for m in self.marcas[w]:
                if m:
                    m.destroy()
            try:
                w.bindtags(tuple(t for t in w.bindtags() if t != ETIQUETA))
            except tk.TclError:
                pass
        self.marcas.clear()
        for m in getattr(self, 'sel_marcas', []):
            m.destroy()
        self.sel_marcas = []
        for m in self.extra_marcas + getattr(self, 'guias', []) + getattr(self, 'fantasma', []):
            m.destroy()
        self.extra_marcas, self.guias, self.fantasma = [], [], []
        self.sel = None
        self.extras = []
        if self.panel:
            self.panel.destroy()
            self.panel = None

    # --- marcas: se crean una vez y después solo se reubican ---
    def marca(self, w, clase, **kw):
        m = clase(self.top, bd=0, highlightthickness=0, **kw)
        m._disenador = True
        m._duenio = w
        m.bindtags((ETIQUETA,) + m.bindtags())
        return m

    def dibujar(self):
        if not self.activo or self.vista:
            return
        self.top.update_idletasks()
        x0, y0 = self.top.winfo_rootx(), self.top.winfo_rooty()
        vivos = set()
        for w in self.controles():
            vivos.add(w)
            if ETIQUETA not in w.bindtags():
                w.bindtags((ETIQUETA,) + w.bindtags())
            x, y = w.winfo_rootx() - x0, w.winfo_rooty() - y0
            an, al = w.winfo_width(), w.winfo_height()
            ms = self.marcas.get(w)
            if ms is None:
                c = COLORES.get(w.winfo_manager(), COLORES[''])
                nombre = self.nombre(w)
                et = (self.marca(w, tk.Label, text=nombre, bg=c, fg='white', font=('Segoe UI', 7), padx=2, pady=0)
                      if w in self.nombres else None)
                ms = self.marcas[w] = [self.marca(w, tk.Frame, bg=c) for _ in range(4)] + [et]
            if an < 2 or al < 2:
                for m in ms:
                    if m:
                        m.place_forget()
                continue
            for m, (bx, by, bw, bh) in zip(ms, ((x, y, an, GROSOR), (x, y + al - GROSOR, an, GROSOR),
                                                (x, y, GROSOR, al), (x + an - GROSOR, y, GROSOR, al))):
                m.place(x=bx, y=by, width=bw, height=bh)
            if ms[4]:
                if an >= 40 and al >= 14:
                    ms[4].place(x=x + GROSOR, y=y + GROSOR)
                else:
                    ms[4].place_forget()
        for w in [w for w in self.marcas if w not in vivos]:
            for m in self.marcas.pop(w):
                if m:
                    m.destroy()
        self.armar_arbol(vivos)
        self.marcar_sel()

    def crear_seleccion(self):
        self.sel_marcas = [self.marca(None, tk.Frame, bg=COLOR_SEL) for _ in range(4)]
        self.sel_marcas.append(self.marca(None, tk.Label, bg=COLOR_SEL, fg='white', font=('Segoe UI', 7, 'bold'),
                                          padx=2, pady=0))
        self.asa = self.marca(None, tk.Frame, bg=COLOR_SEL, cursor='size_nw_se')
        self.sel_marcas.append(self.asa)
        # guías de alineación (una vertical y una horizontal) y contorno de dónde va a quedar lo que se mueve
        self.guias = [self.marca(None, tk.Frame, bg=COLOR_GUIA) for _ in range(2)]
        self.fantasma = [self.marca(None, tk.Frame, bg=COLOR_GUIA) for _ in range(4)]

    # --- guías de alineación: al acercar un borde a otro, se pega y se ve la línea ---
    def bordes_ajenos(self, w):
        """Bordes (x, y en pantalla) de los controles visibles que no son w ni están adentro de w."""
        xs, ys = set(), set()
        for c in [self.top] + list(self.controles()):
            if c is not self.top and self.es_de(c, w):
                continue
            x, y, an, al = self.caja_de(c)
            if an < 2 or al < 2:
                continue
            xs.update((x, x + an, x + an // 2))
            ys.update((y, y + al, y + al // 2))
        return xs, ys

    @staticmethod
    def pegar(propios, ajenos):
        """(corrección, línea) que acerca alguno de los bordes propios al ajeno más cercano, si está a IMAN o menos."""
        mejor = None
        for p in propios:
            for a in ajenos:
                if abs(a - p) <= IMAN and (mejor is None or abs(a - p) < abs(mejor[0])):
                    mejor = (a - p, a)
        return mejor or (0, None)

    def guiado(self, a, dx, dy, sin_iman):
        """dx, dy corregidos para pegar bordes, y dibuja las guías. a['caja'] es el control al empezar."""
        x, y, an, al = a['caja']
        if sin_iman:
            lx = ly = None
        elif a['modo'] == 'estirar':
            cx, lx = self.pegar((x + an + dx,), a['bordes'][0])
            cy, ly = self.pegar((y + al + dy,), a['bordes'][1])
            dx, dy = dx + cx, dy + cy
        else:
            cx, lx = self.pegar((x + dx, x + dx + an, x + dx + an // 2), a['bordes'][0])
            cy, ly = self.pegar((y + dy, y + dy + al, y + dy + al // 2), a['bordes'][1])
            dx, dy = dx + cx, dy + cy
        x0, y0 = self.top.winfo_rootx(), self.top.winfo_rooty()
        for m, linea, vertical in ((self.guias[0], lx, True), (self.guias[1], ly, False)):
            if linea is None:
                m.place_forget()
            elif vertical:
                m.place(x=linea - x0, y=0, width=1, relheight=1)
                m.lift()
            else:
                m.place(x=0, y=linea - y0, relwidth=1, height=1)
                m.lift()
        return dx, dy

    def mostrar_fantasma(self, x, y, an, al):
        x -= self.top.winfo_rootx()
        y -= self.top.winfo_rooty()
        for m, (bx, by, bw, bh) in zip(self.fantasma, ((x, y, an, 1), (x, y + al - 1, an, 1),
                                                       (x, y, 1, al), (x + an - 1, y, 1, al))):
            m.place(x=bx, y=by, width=bw, height=bh)
            m.lift()

    def quitar_guias(self):
        for m in getattr(self, 'guias', []) + getattr(self, 'fantasma', []):
            m.place_forget()

    def marcar_sel(self):
        self.marcar_extras()
        w = self.sel
        if w is None or not w.winfo_exists() or not w.winfo_ismapped():
            for m in self.sel_marcas:
                m.place_forget()
            return
        self.top.update_idletasks()
        x = w.winfo_rootx() - self.top.winfo_rootx()
        y = w.winfo_rooty() - self.top.winfo_rooty()
        an, al, g = max(w.winfo_width(), 8), max(w.winfo_height(), 8), 3
        for m, (bx, by, bw, bh) in zip(self.sel_marcas, ((x, y, an, g), (x, y + al - g, an, g),
                                                         (x, y, g, al), (x + an - g, y, g, al))):
            m._duenio = w
            m.place(x=bx, y=by, width=bw, height=bh)
        self.sel_marcas[4]._duenio = w
        self.sel_marcas[4].config(text=self.nombre(w))
        self.sel_marcas[4].place(x=x + g, y=y + g)
        self.asa._duenio = w
        self.asa.place(x=x + an - 6, y=y + al - 6, width=12, height=12)
        for m in self.sel_marcas:
            m.lift()

    def elegidos(self):
        """La referencia (self.sel) primero y después los demás elegidos que siguen existiendo."""
        self.extras = [w for w in self.extras if w.winfo_exists() and w is not self.sel]
        return ([self.sel] if self.sel is not None and self.sel.winfo_exists() else []) + self.extras

    def marcar_extras(self):
        vistos = [w for w in self.extras if w.winfo_exists() and w.winfo_ismapped()]
        while len(self.extra_marcas) < 4 * len(vistos):
            self.extra_marcas.append(self.marca(None, tk.Frame, bg=COLOR_EXTRA))
        for m in self.extra_marcas[4 * len(vistos):]:
            m.place_forget()
        if not vistos:
            return
        self.top.update_idletasks()
        x0, y0, g = self.top.winfo_rootx(), self.top.winfo_rooty(), 2
        for i, w in enumerate(vistos):
            x, y = w.winfo_rootx() - x0, w.winfo_rooty() - y0
            an, al = max(w.winfo_width(), 6), max(w.winfo_height(), 6)
            for m, (bx, by, bw, bh) in zip(self.extra_marcas[4 * i:4 * i + 4],
                                           ((x, y, an, g), (x, y + al - g, an, g), (x, y, g, al),
                                            (x + an - g, y, g, al))):
                m._duenio = w
                m.place(x=bx, y=by, width=bw, height=bh)
                m.lift()

    def alternar_extra(self, w):
        """Ctrl+clic: suma o saca w de los elegidos. El primero elegido queda como referencia."""
        if self.sel is None:
            return self.seleccionar(w, conservar=True)
        if w is self.sel:
            resto = self.elegidos()[1:]
            self.extras = resto[1:]
            return self.seleccionar(resto[0] if resto else None, conservar=True)
        if w in self.extras:
            self.extras.remove(w)
        else:
            self.extras.append(w)
        self.seleccionar(self.sel, conservar=True)

    # --- mouse ---
    def al_mover(self, e):
        if self.arrastre is None and self.panel:
            w = self.control_en(e.x_root, e.y_root)
            if w is not None and w is not self.hover:
                self.hover = w
                self.info['text'] = self.describir(w)
        return 'break'

    def al_apretar(self, e):
        if self.top.winfo_containing(e.x_root, e.y_root) is self.asa and self.sel is not None:
            w = self.sel
            g, op = info_gestor(w)
            antes = ({k: op.get(k, '') for k in ('width', 'height')} if g == 'place'
                     else {k: op.get(k, '0') for k in ('ipadx', 'ipady')})
            self.arrastre = dict(modo='estirar', w=w, x=e.x_root, y=e.y_root, g=g, antes=antes,
                                 an=w.winfo_width(), al=w.winfo_height(), movido=False, caja=self.caja_de(w))
            return 'break'
        w = self.control_en(e.x_root, e.y_root)
        if w is not None:
            self.arrastre = dict(modo='mover', w=w, x=e.x_root, y=e.y_root, movido=False, ctrl=bool(e.state & 4),
                                 caja=self.caja_de(w), place=w.winfo_manager() == 'place')
        return 'break'

    def al_arrastrar(self, e):
        a = self.arrastre
        if not a:
            return 'break'
        dx, dy = e.x_root - a['x'], e.y_root - a['y']
        if not a['movido'] and abs(dx) + abs(dy) >= UMBRAL_ARRASTRE:
            a['movido'] = True
            if a['modo'] == 'estirar' or a['place']:
                a['bordes'] = self.bordes_ajenos(a['w'])
            if a['modo'] == 'mover':
                self.top.config(cursor='fleur')
                self.info['text'] = (f'Moviendo {self.nombre(a["w"])}…\nSoltalo sobre otro control del mismo '
                                     f'panel para cambiarlo de lugar, o adentro de otro panel para pasarlo ahí '
                                     f'(con Mayús, sobre un panel vecino: solo cambia de lugar). Los bordes se pegan a los de otros controles (línea celeste); con Alt, no.')
        if not a['movido']:
            return 'break'
        sin_iman = bool(e.state & 0x20000)   # Alt: sin imán
        if a['modo'] == 'estirar':
            dx, dy = self.guiado(a, dx, dy, sin_iman)
            a['ajuste'] = (dx, dy)
            self.poner(a['w'], a['g'], self.estirado(a, dx, dy))   # vista en vivo; se registra al soltar
            self.marcar_sel()
        elif a['place']:
            # contorno de dónde va a quedar; el control no se mueve hasta soltar (así se ve qué panel hay debajo)
            dx, dy = self.guiado(a, dx, dy, sin_iman)
            a['ajuste'] = (dx, dy)
            x, y, an, al = a['caja']
            self.mostrar_fantasma(x + dx, y + dy, an, al)
        return 'break'

    def estirado(self, a, dx, dy):
        if a['g'] == 'place':
            return {'width': max(5, a['an'] + dx), 'height': max(5, a['al'] + dy)}
        # pack y grid: el relleno interno agranda el control en píxeles (se reparte a los dos lados)
        return {'ipadx': max(0, int(float(a['antes']['ipadx'] or 0)) + dx // 2),
                'ipady': max(0, int(float(a['antes']['ipady'] or 0)) + dy // 2)}

    def al_soltar(self, e):
        a = self.arrastre
        if not a:
            return 'break'
        self.arrastre = None
        self.top.config(cursor='')
        self.quitar_guias()
        w = a['w']
        dx, dy = a.get('ajuste') or (e.x_root - a['x'], e.y_root - a['y'])
        if a['modo'] == 'estirar':
            if a['movido']:
                despues = self.estirado(a, dx, dy)
                self.registrar(self.registro(w, a['g'], a['antes'], despues))
            return 'break'
        if a['movido']:
            self.mover(w, e.x_root, e.y_root, dx, dy, bool(e.state & 1))
        elif a.get('ctrl'):
            self.alternar_extra(w)
            return 'break'
        self.seleccionar(w)
        return 'break'

    def es_de(self, x, w):
        """x es w o está adentro de w."""
        while x is not None:
            if x is w:
                return True
            x = x.master
        return False

    def panel_destino(self, w, xr, yr, solo_orden):
        """(panel, vecino) si se soltó w dentro de un panel distinto del suyo; si no, (None, None).
        Un panel vecino del mismo padre cuenta como destino, salvo con Mayús (entonces se reordena)."""
        x = self.control_en(xr, yr)
        if x is None or self.es_de(x, w):
            return None, None
        vecino = None
        if x.winfo_class() not in CONTENEDORES:
            x, vecino = x.master, x
        while x is not None and x is not self.top and (es_fondo(x) or x.winfo_class() not in CONTENEDORES):
            x = x.master
        if x is None or x is w.master:
            return None, None
        if vecino is None and solo_orden and x.master is w.master:
            return None, None
        return x, vecino

    def mover(self, w, xr, yr, dx, dy, solo_orden=False):
        g, op = info_gestor(w)
        panel, vecino = self.panel_destino(w, xr, yr, solo_orden)
        if panel is not None:
            return self.mudar(w, panel, vecino)
        if g == 'place':
            return self.hacer(w, 'place', {'x': int(float(op.get('x') or 0)) + dx,
                                           'y': int(float(op.get('y') or 0)) + dy})
        destino = self.control_en(xr, yr)
        while destino is not None and destino.master is not w.master:
            destino = destino.master
        if destino is None or destino is w:
            return self.avisar('Para mover, soltalo sobre otro control del mismo panel.')
        gd, opd = info_gestor(destino)
        if gd != g:
            return self.avisar(f'No se puede: {self.nombre(destino)} usa {gd} y {self.nombre(w)} usa {g}.')
        if g == 'pack':
            lado = opd.get('side', 'top')
            if lado in ('left', 'right'):
                antes_de = (xr < destino.winfo_rootx() + destino.winfo_width() / 2) == (lado == 'left')
            else:
                antes_de = (yr < destino.winfo_rooty() + destino.winfo_height() / 2) == (lado == 'top')
            orden = [str(s) for s in w.master.pack_slaves()]
            nuevo = [s for s in orden if s != str(w)]
            nuevo.insert(nuevo.index(str(destino)) + (0 if antes_de else 1), str(w))
            self.hacer(w, 'orden', {'orden': nuevo}, antes={'orden': orden})
        elif g == 'grid':
            self.grupo([self.registro(w, 'grid', {k: op[k] for k in ('row', 'column')},
                                      {k: opd[k] for k in ('row', 'column')}),
                        self.registro(destino, 'grid', {k: opd[k] for k in ('row', 'column')},
                                      {k: op[k] for k in ('row', 'column')})])

    # --- cambios: aplicar, registrar, deshacer ---
    def poner(self, w, tipo, opciones):
        """Aplica sin registrar."""
        if tipo == 'control':
            w.configure(**opciones)
        elif tipo in OPCIONES_GESTOR:
            getattr(w, f'{tipo}_configure')(**opciones)
        elif tipo == 'orden':
            lista = [self.top.nametowidget(r) for r in opciones['orden']]
            for previo, s in zip(lista, lista[1:]):
                s.pack_configure(after=previo)
        elif tipo in ('columnconfigure', 'rowconfigure'):
            getattr(w, f'grid_{tipo}')(int(opciones['indice']), weight=int(opciones['weight']))
        elif tipo == 'grupo':
            for r in opciones['registros']:
                self.poner(self.buscar(r['ruta']), r['tipo'], r['despues'])
        elif tipo == 'crear':
            if w is None:
                w = self.fabricar(opciones)
            self.ubicar(w, opciones)
        elif tipo == 'borrar':
            olvidar(w)
        elif tipo == 'mudar':
            olvidar(w)
            self.ubicar(w, opciones)

    def antes_de(self, w, tipo, opciones):
        if tipo == 'control':
            return {k: str(w.cget(k)) for k in opciones}
        if tipo in OPCIONES_GESTOR:
            _, op = info_gestor(w)
            return {k: op.get(k, '') for k in opciones}
        if tipo in ('columnconfigure', 'rowconfigure'):
            i = opciones['indice']
            return {'indice': i, 'weight': str(getattr(w, f'grid_{tipo}')(int(i))['weight'])}
        return {}

    def registro(self, w, tipo, antes, despues):
        return {'nombre': self.nombre(w), 'ruta': str(w), 'clase': w.winfo_class(), 'tipo': tipo,
                'antes': {k: v for k, v in antes.items()},
                'despues': {k: (v if isinstance(v, (list, dict)) else str(v)) for k, v in despues.items()}}

    def hacer(self, w, tipo, despues, antes=None):
        rec = self.registro(w, tipo, antes if antes is not None else self.antes_de(w, tipo, despues), despues)
        try:
            self.poner(w, tipo, despues)
        except tk.TclError as ex:
            return self.avisar(f'No se pudo aplicar: {ex}')
        self.registrar(rec)

    def grupo(self, registros, descripcion=None):
        hechos = []
        try:
            for r in registros:
                self.poner(self.buscar(r['ruta']), r['tipo'], r['despues'])
                hechos.append(r)
        except tk.TclError as ex:
            for r in reversed(hechos):      # todo o nada: un grupo a medias no quedaría en la historia
                self.volver(r)
            return self.avisar(f'No se pudo aplicar: {ex}')
        self.registrar({'nombre': descripcion or registros[0]['nombre'], 'ruta': registros[0]['ruta'],
                        'clase': registros[0]['clase'], 'tipo': 'grupo', 'antes': {},
                        'despues': {'registros': registros}})

    def registrar(self, rec):
        self.historia.append(rec)
        self.rehacer.clear()
        self.despues_de_cambiar()

    def volver(self, rec):
        w = self.buscar(rec['ruta'])
        if rec['tipo'] == 'grupo':
            for r in reversed(rec['despues']['registros']):
                self.volver(r)
        elif rec['tipo'] == 'crear':
            olvidar(w)      # no se destruye: rehacer lo vuelve a mostrar tal cual
            if self.sel is w:
                self.seleccionar(None)
        elif rec['tipo'] == 'borrar':
            self.ubicar(w, rec['despues'])
        elif rec['tipo'] == 'mudar':
            olvidar(w)
            self.ubicar(w, rec['antes'])
        else:
            self.poner(w, rec['tipo'], rec['antes'])

    def deshacer(self):
        if not self.historia:
            return self.avisar('No hay nada para deshacer.')
        rec = self.historia.pop()
        try:
            self.volver(rec)
        except (tk.TclError, KeyError) as ex:
            self.avisar(f'No se pudo deshacer: {ex}')
        self.rehacer.append(rec)
        self.despues_de_cambiar()

    def re_hacer(self):
        if not self.rehacer:
            return self.avisar('No hay nada para rehacer.')
        rec = self.rehacer.pop()
        try:
            self.poner(self.buscar(rec['ruta']), rec['tipo'], rec['despues'])
        except (tk.TclError, KeyError, AttributeError) as ex:
            return self.avisar(f'No se pudo rehacer: {ex}')
        self.historia.append(rec)
        self.despues_de_cambiar()

    def despues_de_cambiar(self):
        if self.vista:          # un cambio desde el panel durante la vista previa: se vuelve al diseño para verlo
            self.vista_previa()
        self.guardar()
        if self.panel:
            self.l_hist.delete(0, 'end')
            for i, r in enumerate(self.historia, 1):
                self.l_hist.insert('end', f'{i}. {self.describir_cambio(r)}')
            self.l_hist.see('end')
            self.b_deshacer.config(state='normal' if self.historia else 'disabled')
            self.b_rehacer.config(state='normal' if self.rehacer else 'disabled')
            self.armar_editor()
            self.armar_propiedades()
        self.top.after_idle(self.dibujar)

    @staticmethod
    def describir_cambio(r):
        if r['tipo'] == 'grupo':
            return f'{r["nombre"]}: ' + '; '.join(ModoDiseno.describir_cambio(s) for s in r['despues']['registros'])
        if r['tipo'] == 'orden':
            return f'{r["nombre"]}: cambió de lugar'
        if r['tipo'] == 'crear':
            return f'{r["nombre"]}: nuevo ({r["despues"]["clase"]}, en {r["despues"]["padre"]})'
        if r['tipo'] == 'borrar':
            return f'{r["nombre"]}: borrado'
        if r['tipo'] == 'mudar':
            return f'{r["nombre"]}: pasado a {r["despues"].get("panel", "otro panel")}'
        return f'{r["nombre"]}: ' + ', '.join(f'{k} {r["antes"].get(k, "")!s}→{v}' for k, v in r['despues'].items())

    # --- memoria de cambios en disco ---
    def guardar(self):
        if not self.historia and not self.archivo:
            return
        if not self.archivo:
            os.makedirs(CARPETA, exist_ok=True)
            self.archivo = os.path.join(CARPETA, f'{self.app}-{time.strftime("%Y%m%d-%H%M%S")}.json')
        with open(self.archivo, 'w', encoding='utf-8') as f:
            json.dump({'app': os.path.abspath(sys.argv[0]), 'disenador': VERSION, 'cambios': self.historia},
                      f, ensure_ascii=False, indent=1)
        if self.panel:
            self.l_archivo['text'] = f'Guardado solo en: {self.archivo}'

    def anteriores(self):
        """Cambios de la última sesión anterior de esta app (los archivos no se borran nunca)."""
        for ruta in sorted(glob.glob(os.path.join(CARPETA, f'{self.app}-*.json')), reverse=True):
            if ruta == self.archivo:
                continue
            try:
                with open(ruta, encoding='utf-8') as f:
                    datos = json.load(f)
                if os.path.normcase(datos.get('app', '')) != os.path.normcase(os.path.abspath(sys.argv[0])):
                    continue        # otra app con el mismo nombre de archivo (main.py, app.py...)
                cambios = [] if datos.get('pasado_al_codigo') else datos.get('cambios', [])
            except (OSError, ValueError):
                continue
            if cambios:
                return ruta, cambios
        return None, []

    def reaplicar(self):
        ruta, cambios = self.anteriores()
        fallidos = 0
        for rec in cambios:
            try:
                w = self.buscar(rec['ruta'])
                if w is None and rec['tipo'] not in ('crear', 'grupo'):
                    raise KeyError(rec['ruta'])
                if w is not None and es_fondo(w):
                    raise KeyError('fondo')
                self.poner(w, rec['tipo'], rec['despues'])
                self.historia.append(rec)
            except (tk.TclError, KeyError):
                fallidos += 1
        self.rehacer.clear()
        self.b_reaplicar.pack_forget()
        self.despues_de_cambiar()
        self.avisar(f'Reaplicados {len(cambios) - fallidos} cambio(s) de\n{ruta}'
                    + (f'\n{fallidos} no se pudieron aplicar (la ventana cambió).' if fallidos else ''))

    # --- selección y edición ---
    def seleccionar(self, w, conservar=False):
        if not conservar:
            self.extras = []
        self.sel = w
        self.marcar_sel()
        self.armar_editor()
        self.armar_propiedades()
        if self.panel:
            todos = [str(x) for x in self.elegidos() if self.arbol.exists(str(x))]
            if set(self.arbol.selection()) != set(todos):
                self.arbol.selection_set(todos)
            if w is not None and self.arbol.exists(str(w)):
                self.arbol.see(str(w))
            n = len(self.elegidos())
            self.l_varios['text'] = (f'{n} elegidos: el fucsia es la referencia, los violetas se acomodan a él.'
                                     if n > 1 else 'Ctrl+clic suma controles (en la ventana o en la lista).')

    def armar_arbol(self, vivos):
        if not self.panel:
            return
        claves = tuple(sorted(str(w) for w in vivos))
        if claves == getattr(self, 'arbol_claves', None):
            return
        self.arbol_claves = claves
        self.arbol.delete(*self.arbol.get_children())
        for w in self.controles():      # padres antes que hijos
            padre = str(w.master) if w.master is not self.top else ''
            if padre and not self.arbol.exists(padre):
                continue
            g = w.winfo_manager()
            self.arbol.insert(padre, 'end', iid=str(w), text=self.nombre(w), values=(g,), tags=(g,),
                              open=padre == '')
        todos = [str(x) for x in self.elegidos() if self.arbol.exists(str(x))]
        if todos:
            self.arbol.selection_set(todos)

    def al_elegir_en_arbol(self, e):
        sel = self.arbol.selection()
        if not sel or set(sel) == {str(x) for x in self.elegidos()}:
            return
        ws = [w for w in map(self.buscar, sel) if w is not None]
        if not ws:
            return
        ref = self.sel if self.sel in ws else ws[0]
        self.extras = [w for w in ws if w is not ref]
        self.seleccionar(ref, conservar=True)

    # --- todas las propiedades ---
    def armar_propiedades(self):
        if not self.panel:
            return
        t = self.props
        t.delete(*t.get_children())
        w = self.sel
        self.prop_elegida = None
        self.l_prop['text'] = 'Elegí una propiedad de la lista.'
        self.v_prop.set('')
        if w is None or not w.winfo_exists():
            return
        try:
            claves = sorted(k for k in w.keys() if k not in NO_EDITABLES)
        except tk.TclError:
            claves = []
        for k in claves:
            try:
                v = str(w.cget(k))
            except tk.TclError:
                continue
            t.insert('', 'end', iid=k, values=(k, v))

    def al_elegir_propiedad(self, e):
        sel = self.props.selection()
        if not sel or self.sel is None:
            return
        k = sel[0]
        self.prop_elegida = k
        self.l_prop['text'] = f'{k} ='
        self.e_prop['values'] = VALORES.get(k, ())
        self.v_prop.set(str(self.sel.cget(k)))
        self.e_prop.focus_set()
        self.e_prop.select_range(0, 'end')

    def aplicar_propiedad(self):
        k, w = self.prop_elegida, self.sel
        if not k or w is None:
            return
        v = self.v_prop.get()
        if v == str(w.cget(k)):
            return
        self.hacer(w, 'control', {k: v})
        if self.props.exists(k):
            self.props.item(k, values=(k, str(w.cget(k))))

    def describir(self, w):
        g, op = info_gestor(w)
        lineas = [f'nombre : {self.nombre(w)}', f'clase  : {w.winfo_class()}', f'ruta   : {w}',
                  f'tamaño : {w.winfo_width()}x{w.winfo_height()}', f'gestor : {g or "—"}',
                  '  ' + '  '.join(f'{k}={v}' for k, v in op.items() if v not in ('', 'none', '0'))]
        if texto_de(w):
            lineas.append(f'texto  : {texto_de(w)}')
        return '\n'.join(lineas)

    def armar_editor(self):
        """Los campos se arman una vez por combinación de opciones y después solo se les cambian los valores:
        crearlos en cada clic hacía lenta la selección."""
        if not self.panel:
            return
        w = self.sel
        self.campos = {}
        if w is None or not w.winfo_exists():
            return self.mostrar_editor(('vacio',), self.editor_vacio)
        g, op = info_gestor(w)
        claves = tuple([('control', k) for k in OPCIONES_CONTROL if self.tiene(w, k)]
                       + [(g, k) for k in OPCIONES_GESTOR.get(g, ())])
        ed = self.mostrar_editor(claves, lambda fr: self.editor_campos(fr, claves))
        ed.titulo['text'] = f'Editando: {self.nombre(w)}  ({w.winfo_class()}, {g})'
        for (tipo, k), var in ed.vars.items():
            valor = str(w.cget(k)) if tipo == 'control' else op.get(k, '')
            var.set(valor)
            self.campos[(tipo, k)] = (var, valor)

    def mostrar_editor(self, clave, armar):
        ed = self.editores.get(clave)
        if ed is None:
            ed = self.editores[clave] = tk.Frame(self.editor)
            armar(ed)
        if self.editor_visible is not ed:
            if self.editor_visible is not None:
                self.editor_visible.pack_forget()
            ed.pack(fill='x')
            self.editor_visible = ed
        return ed

    def editor_vacio(self, fr):
        tk.Label(fr, text='Clic en un control para elegirlo. Arrastralo para moverlo\n'
                 '(soltalo adentro de otro panel para pasarlo ahí);\nel cuadradito fucsia de la esquina lo estira.\n'
                 'Ctrl+clic suma más controles, para alinearlos o igualarles el tamaño.', fg='gray', justify='left').grid(sticky='w')

    def editor_campos(self, fr, claves):
        fr.titulo = tk.Label(fr, font=('Segoe UI', 9, 'bold'))
        fr.titulo.grid(row=0, column=0, columnspan=4, sticky='w', pady=(0, 4))
        botones = tk.Frame(fr)
        botones.grid(row=1, column=0, columnspan=4, sticky='w', pady=(0, 4))
        tk.Button(botones, text='↔ Estirar a lo ancho', command=lambda: self.estirar('ancho')).pack(side='left')
        tk.Button(botones, text='↕ Estirar a lo alto', command=lambda: self.estirar('alto')).pack(side='left', padx=4)
        tk.Button(botones, text='No estirar', command=lambda: self.estirar('no')).pack(side='left')
        fr.vars = {}
        for i, (tipo, k) in enumerate(claves):
            fila, col = 2 + i // 2, (i % 2) * 2
            tk.Label(fr, text=k if tipo == 'control' else f'{tipo}: {k}', anchor='e').grid(
                row=fila, column=col, sticky='e', padx=(6, 2))
            var = fr.vars[(tipo, k)] = tk.StringVar()
            if k in ELECCIONES and tipo != 'control':
                en = ttk.Combobox(fr, textvariable=var, values=ELECCIONES[k], width=12)
                en.bind('<<ComboboxSelected>>', lambda e: self.aplicar_campos())
            else:
                en = tk.Entry(fr, textvariable=var, width=15)
            en.grid(row=fila, column=col + 1, sticky='w')
            en.bind('<Return>', lambda e: self.aplicar_campos())
        tk.Button(fr, text='Aplicar (Enter)', command=self.aplicar_campos).grid(
            row=3 + len(claves) // 2, column=0, columnspan=4, sticky='we', pady=4)

    @staticmethod
    def tiene(w, k):
        try:
            w.cget(k)
            return True
        except tk.TclError:
            return False

    def aplicar_campos(self):
        w = self.sel
        cambios = []
        for (tipo, k), (var, antes) in self.campos.items():
            if var.get() != antes:
                cambios.append(self.registro(w, tipo, {k: antes}, {k: var.get()}))
        if len(cambios) == 1:
            r = cambios[0]
            self.hacer(w, r['tipo'], r['despues'], antes=r['antes'])
        elif cambios:
            self.grupo(cambios)

    def estirar(self, como):
        w = self.sel
        g, op = info_gestor(w)
        regs = []
        if g == 'pack':
            fill, side = op.get('fill', 'none'), op.get('side', 'top')
            if como == 'no':
                d = {'fill': 'none', 'expand': '0'}
            else:
                eje, otro = ('x', 'y') if como == 'ancho' else ('y', 'x')
                d = {'fill': 'both' if fill in (otro, 'both') else eje}
                if (side in ('left', 'right')) == (como == 'ancho'):
                    d['expand'] = '1'   # en su propio eje, sin expand no hay lugar para crecer
            regs.append(self.registro(w, 'pack', {k: op.get(k, '') for k in d}, d))
        elif g == 'grid':
            st = op.get('sticky', '')
            if como == 'no':
                d = {'sticky': ''}
            else:
                letras = 'ew' if como == 'ancho' else 'ns'
                d = {'sticky': ''.join(c for c in 'nsew' if c in st + letras)}
                tipo, idx = ('columnconfigure', op['column']) if como == 'ancho' else ('rowconfigure', op['row'])
                actual = self.antes_de(w.master, tipo, {'indice': idx})
                if actual['weight'] == '0':   # sin peso, la celda no crece con la ventana
                    regs.append(self.registro(w.master, tipo, actual, {'indice': idx, 'weight': '1'}))
            regs.insert(0, self.registro(w, 'grid', {'sticky': st}, d))
        elif g == 'place':
            d = ({'relwidth': '0', 'relheight': '0'} if como == 'no' else
                 {'x': '0', 'relwidth': '1'} if como == 'ancho' else {'y': '0', 'relheight': '1'})
            regs.append(self.registro(w, 'place', {k: op.get(k, '') for k in d}, d))
        else:
            return self.avisar('Este control no tiene gestor de ubicación.')
        if len(regs) == 1:
            self.hacer(w, regs[0]['tipo'], regs[0]['despues'], antes=regs[0]['antes'])
        else:
            self.grupo(regs)

    # --- agregar, borrar y duplicar ---
    def buscar(self, ruta):
        try:
            return self.top.nametowidget(ruta)
        except KeyError:
            return None

    def fabricar(self, d):
        padre = self.top.nametowidget(d['padre'])
        modulo = ttk if d.get('ttk') else tk
        return getattr(modulo, d['clase'])(padre, name=d['nombre_tk'], **d['opciones'])

    def ubicar(self, w, d):
        """Lo pone con su gestor y, en pack, en el lugar del orden donde estaba o debe ir."""
        g, op = d['gestor'], dict(d['ubicacion'])
        if g == 'pack':
            orden = d.get('orden', [])
            i = orden.index(str(w)) if str(w) in orden else -1
            maestro = self.top.nametowidget(op['in']) if op.get('in') else w.master
            activos = {str(s) for s in maestro.pack_slaves()}
            if i >= 0:
                sig = next((r for r in orden[i + 1:] if r in activos), None)
                ant = next((r for r in reversed(orden[:i]) if r in activos), None)
                if sig:
                    op['before'] = self.top.nametowidget(sig)
                elif ant:
                    op['after'] = self.top.nametowidget(ant)
            w.pack(**op)
        else:
            getattr(w, g)(**op)

    @staticmethod
    def al_lado_en_grid(padre, op):
        fila, col = int(op['row']), int(op['column']) + 1
        while padre.grid_slaves(row=fila, column=col):
            col += 1
        return {'row': str(fila), 'column': str(col)}

    def donde_agregar(self, s=None, excluir=None):
        """(padre, gestor, ubicación, orden de pack, vecino): adentro del elegido si es un panel, al lado si es
        un control común, en la ventana si no hay nada elegido. Usa el gestor que ya usa ese panel."""
        if s is None:
            s = self.sel if self.sel is not None and self.sel.winfo_exists() else None
        if s is None or s.winfo_class() in CONTENEDORES:
            padre, junto = (s or self.top), None
        else:
            padre, junto = s.master, s
        if [x for x in padre.grid_slaves() if x is not excluir]:
            g = 'grid'
        elif not [x for x in padre.pack_slaves() if x is not excluir] and any(
                h.winfo_manager() == 'place' and not es_fondo(h) and h is not excluir
                and not getattr(h, '_disenador', False) for h in padre.winfo_children()):
            g = 'place'
        else:
            g = 'pack'
        gj, op = info_gestor(junto) if junto is not None else ('', {})
        if g == 'pack':
            ub = {'side': op.get('side', 'top') if gj == 'pack' else 'top', 'padx': '2', 'pady': '2'}
            if gj == 'pack' and op.get('anchor', 'center') != 'center':
                ub['anchor'] = op['anchor']
        elif g == 'grid':
            if gj == 'grid':
                ub = self.al_lado_en_grid(padre, op)
            else:
                ub = {'row': str(max((int(x.grid_info()['row']) for x in padre.grid_slaves() if x is not excluir),
                                     default=-1) + 1),
                      'column': '0'}
            ub.update(padx='2', pady='2')
        elif gj == 'place':
            ub = {'x': str(int(float(op.get('x') or 0)) + 10),
                  'y': str(int(float(op.get('y') or 0)) + junto.winfo_height() + 5)}
        else:
            ub = {'x': '10', 'y': '10'}
        return padre, g, ub, [str(x) for x in padre.pack_slaves() if x is not excluir], junto

    def junto_a(self, w):
        """Lugar para el duplicado: al lado del original, con su mismo gestor y opciones."""
        g, op = info_gestor(w)
        if g == 'grid':
            op = dict(op, **self.al_lado_en_grid(w.master, op))
        elif g == 'place':
            op = dict(op, x=str(int(float(op.get('x') or 0)) + 10), y=str(int(float(op.get('y') or 0)) + 10))
        return w.master, g, op, [str(x) for x in w.master.pack_slaves()], w

    def datos_nuevo(self, clase, opciones, base, usar_ttk, padre, g, ub, orden, junto):
        """Nombre Tk libre y los datos de un cambio 'crear'."""
        i = 1
        while f'{base}{i}' in padre.children:
            i += 1
        nombre = f'{base}{i}'
        ruta = (str(padre) if padre is not self.top else '') + '.' + nombre
        if g == 'pack':     # justo después del vecino, o al final
            orden.insert(orden.index(str(junto)) + 1 if junto is not None and str(junto) in orden
                         else len(orden), ruta)
        d = {'clase': clase, 'ttk': usar_ttk, 'padre': str(padre), 'nombre_tk': nombre,
             'opciones': {k: str(v) for k, v in opciones.items()}, 'gestor': g, 'ubicacion': ub, 'orden': orden}
        return nombre, d

    def agregar(self, clase, opciones, base, usar_ttk=False, modelo=None, ubicacion=None):
        padre, g, ub, orden, junto = self.donde_agregar() if modelo is None else self.junto_a(modelo)
        ub = dict(ub, **(ubicacion or {}))
        if g not in OPCIONES_GESTOR:
            return self.avisar('El control elegido no está ubicado: no sé dónde poner el nuevo.')
        nombre, d = self.datos_nuevo(clase, opciones, base, usar_ttk, padre, g, ub, orden, junto)
        try:
            w = self.fabricar(d)
            self.ubicar(w, d)
        except tk.TclError as ex:
            return self.avisar(f'No se pudo agregar: {ex}')
        self.nombres[w] = nombre
        self.registrar({'nombre': nombre, 'ruta': str(w), 'clase': w.winfo_class(), 'tipo': 'crear',
                        'antes': {}, 'despues': d})
        self.seleccionar(w)
        donde = 'la ventana' if padre is self.top else self.nombre(padre)
        self.avisar(f'Agregado {nombre} en {donde}, con {g}.\nArrastralo o cambiale el texto a gusto.')
        return w

    def duplicar(self):
        w = self.sel
        if w is None or not w.winfo_exists():
            return self.avisar('Elegí primero el control a duplicar.')
        if any(not getattr(h, '_disenador', False) for h in w.winfo_children()):
            return self.avisar('Por ahora se duplican solo controles que no tienen otros adentro.')
        clase, usar_ttk, opciones = self.molde(w)
        if clase is None:
            return self.avisar(f'No sé crear un {w.winfo_class()}.')
        nuevo = self.agregar(clase, opciones, 'copia', usar_ttk, modelo=w)
        if nuevo is not None:
            self.avisar(f'Duplicado {self.nombre(w)} → {self.nombre(nuevo)} (sin su acción: eso va en el código).')

    @staticmethod
    def molde(w):
        """(clase de tkinter, es ttk, opciones) para fabricar otro igual; clase None si no se sabe."""
        usar_ttk = isinstance(w, ttk.Widget)
        modulo = ttk if usar_ttk else tk
        clase = next((c.__name__ for c in type(w).__mro__ if getattr(modulo, c.__name__, None) is c), None)
        if clase is None or clase in ('Widget', 'BaseWidget'):
            return None, usar_ttk, {}
        opciones = {}
        for k in w.keys():
            if k in NO_EDITABLES:
                continue
            try:
                v = str(w.cget(k))
            except tk.TclError:
                continue
            if v != '':
                opciones[k] = v
        return clase, usar_ttk, opciones

    def mudar(self, w, panel, vecino):
        """Pasa w adentro de otro panel. Si el panel está dentro del padre de w, Tk lo permite con la opción
        «in» y el control sigue siendo el mismo (con su acción). Si no, Tk no deja cambiarle el padre: se crea
        uno igual en el panel y el original se olvida (como Borrar), todo como un solo cambio."""
        g, op = info_gestor(w)
        if g not in OPCIONES_GESTOR:
            return self.avisar('Este control no está ubicado: no se puede mover.')
        padre, gn, ub, orden, junto = self.donde_agregar(vecino or panel, excluir=w)
        donde = 'la ventana' if panel is self.top else self.nombre(panel)
        if self.es_de(panel, w.master):
            maestro = str(getattr(w, f'{g}_info')()['in'])
            antes = {'gestor': g, 'ubicacion': dict(op, **{'in': maestro}),
                     'orden': [str(x) for x in self.top.nametowidget(maestro).pack_slaves()], 'panel': maestro}
            if gn == 'pack':
                orden.insert(orden.index(str(junto)) + 1 if junto is not None and str(junto) in orden
                             else len(orden), str(w))
            despues = {'gestor': gn, 'ubicacion': dict(ub, **{'in': str(panel)}), 'orden': orden, 'panel': donde}
            self.hacer(w, 'mudar', despues, antes=antes)
            self.seleccionar(w)
            return self.avisar(f'{self.nombre(w)} pasó a {donde}, con {gn}.')
        if any(not getattr(h, '_disenador', False) for h in w.winfo_children()):
            return self.avisar(f'{donde} no está dentro del panel de {self.nombre(w)}: Tk no deja cambiarle el '
                               f'padre, y un panel con controles adentro todavía no se puede rehacer en otro lado.')
        clase, usar_ttk, opciones = self.molde(w)
        if clase is None:
            return self.avisar(f'No sé crear un {w.winfo_class()}.')
        base = (self.nombres.get(w) or w.winfo_name()).lstrip('!').replace('.', '_').rstrip('0123456789') or 'control'
        nombre, d = self.datos_nuevo(clase, opciones, base, usar_ttk, padre, gn, ub, orden, junto)
        ruta = (str(padre) if padre is not self.top else '') + '.' + nombre
        d['de'] = str(w)
        viejo = {'gestor': g, 'ubicacion': op, 'orden': [str(x) for x in w.master.pack_slaves()]}
        regs = [{'nombre': nombre, 'ruta': ruta, 'clase': w.winfo_class(), 'tipo': 'crear', 'antes': {},
                 'despues': d},
                {'nombre': self.nombre(w), 'ruta': str(w), 'clase': w.winfo_class(), 'tipo': 'borrar',
                 'antes': {}, 'despues': viejo}]
        anterior = self.nombre(w)
        self.seleccionar(None)
        self.grupo(regs, f'{anterior} → {donde}')
        nuevo = self.buscar(ruta)
        if nuevo is not None:
            self.nombres[nuevo] = nombre
            self.seleccionar(nuevo)
        self.avisar(f'{anterior} pasó a {donde} como {nombre}, con {gn}.\nTk no deja cambiar el padre de un '
                    f'control: es uno nuevo igual (sin su acción) y el original quedó oculto. Pasarlo al código '
                    f'lo hace CodeAgent.')

    def borrar(self):
        w = self.sel
        if w is None or not w.winfo_exists():
            return self.avisar('Elegí primero el control a borrar.')
        g, op = info_gestor(w)
        if g not in OPCIONES_GESTOR:
            return self.avisar('Este control no está ubicado: no hay nada que borrar.')
        nombre = self.nombre(w)
        d = {'gestor': g, 'ubicacion': op, 'orden': [str(x) for x in w.master.pack_slaves()]}
        self.seleccionar(None)
        self.hacer(w, 'borrar', d, antes={})
        self.avisar(f'Borrado {nombre}. Ctrl+Z lo trae de vuelta.')

    # --- varios elegidos: alinear e igualar tamaños (respecto de la referencia) ---
    @staticmethod
    def caja_de(w):
        return w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()

    def alinear(self, como):
        grupo = self.elegidos()
        if len(grupo) < 2:
            return self.avisar('Elegí dos o más controles: clic en el primero (referencia) y Ctrl+clic en los demás.')
        self.top.update_idletasks()
        rx, ry, rw, rh = self.caja_de(grupo[0])
        objetivo = {'izquierda': lambda x, y, an, al: (rx - x, 0),
                    'derecha': lambda x, y, an, al: (rx + rw - x - an, 0),
                    'arriba': lambda x, y, an, al: (0, ry - y),
                    'abajo': lambda x, y, an, al: (0, ry + rh - y - al),
                    'centro_h': lambda x, y, an, al: (round(rx + rw / 2 - x - an / 2), 0),
                    'centro_v': lambda x, y, an, al: (0, round(ry + rh / 2 - y - al / 2))}[como]
        regs = []
        for w in grupo[1:]:
            dx, dy = objetivo(*self.caja_de(w))
            r = self.desplazado(w, dx, dy) if dx or dy else None
            if r and r[2]:
                regs.append(self.registro(w, r[0], r[1], r[2]))

        def listo(w):
            return all(abs(v) <= 1 for v in objetivo(*self.caja_de(w)))
        self.aplicar_varios(regs, f'Alinear ({como.replace("_", " ")}) con {self.nombre(grupo[0])}', listo)

    def igualar(self, que):
        grupo = self.elegidos()
        if len(grupo) < 2:
            return self.avisar('Elegí dos o más controles: clic en el primero (referencia) y Ctrl+clic en los demás.')
        self.top.update_idletasks()
        _, _, rw, rh = self.caja_de(grupo[0])
        ancho, alto = que in ('ancho', 'tamano'), que in ('alto', 'tamano')
        regs = []
        for w in grupo[1:]:
            g, op = info_gestor(w)
            an, al = w.winfo_width(), w.winfo_height()
            d = {}
            if g == 'place':
                if ancho and an != rw:
                    d['width'] = str(rw)
                if alto and al != rh:
                    d['height'] = str(rh)
            elif g in ('pack', 'grid'):
                # el relleno interno va a los dos lados: la mitad de la diferencia
                for quiere, clave, actual, ref in ((ancho, 'ipadx', an, rw), (alto, 'ipady', al, rh)):
                    if quiere and actual != ref:
                        d[clave] = str(max(0, int(float(op.get(clave) or 0)) + (ref - actual) // 2))
            d = {k: v for k, v in d.items() if v != op.get(k, '')}
            if d:
                regs.append(self.registro(w, g, {k: op.get(k, '') for k in d}, d))

        def listo(w):
            return (not ancho or abs(w.winfo_width() - rw) <= 1) and (not alto or abs(w.winfo_height() - rh) <= 1)
        nombre = {'ancho': 'ancho', 'alto': 'alto', 'tamano': 'tamaño'}[que]
        self.aplicar_varios(regs, f'Igualar {nombre} a {self.nombre(grupo[0])}', listo)

    def aplicar_varios(self, regs, descripcion, listo):
        grupo = self.elegidos()
        if regs:
            self.grupo(regs, descripcion)
            self.top.update_idletasks()
        faltan = [self.nombre(w) for w in grupo[1:] if not listo(w)]
        if not regs and not faltan:
            return self.avisar('Ya estaban así: no hubo nada que cambiar.')
        texto = f'{descripcion}: {len(regs)} control(es) cambiado(s), en un solo paso (Ctrl+Z lo deshace).'
        if faltan:
            texto += ('\nNo quedaron exactos (su panel los acomoda y no deja): ' + ', '.join(faltan[:6])
                      + ('…' if len(faltan) > 6 else ''))
        self.avisar(texto)

    # --- pasar al código ---
    def pasar_al_codigo(self):
        if self.canal and self.canal.vivo:      # CodeAgent respalda, pide permiso y resuelve lo que no entra solo
            if not self.historia:
                return self.avisar('No hay cambios para pasar al código.')
            self.canal.evento('pasar')
            return self.avisar('Pedido a CodeAgent: seguilo en el chat.')
        fuentes, pendientes = codigo.planear(self.historia)
        v = tk.Toplevel(self.panel)
        v._disenador = True
        v.title(f'PASAR AL CÓDIGO — DISEÑADOR VERSIÓN {VERSION}')
        v.attributes('-topmost', True)
        v.geometry('950x600')
        abajo = tk.Frame(v)
        abajo.pack(side='bottom', fill='x', padx=6, pady=6)
        t = tk.Text(v, font=('Consolas', 9), wrap='none')
        sb = tk.Scrollbar(v, command=t.yview)
        t.config(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        t.pack(fill='both', expand=True, padx=(6, 0), pady=(6, 0))
        t.tag_config('mas', foreground='#0a7d00')
        t.tag_config('menos', foreground='#c00000')
        t.tag_config('titulo', font=('Segoe UI', 10, 'bold'))
        if fuentes:
            n = sum(len(f.registros) for f in fuentes.values())
            t.insert('end', f'Cambios que se escriben en el código ({n}):\n', 'titulo')
            for linea in codigo.diferencias(fuentes).splitlines():
                t.insert('end', linea + '\n', 'mas' if linea.startswith('+') and not linea.startswith('+++') else
                         'menos' if linea.startswith('-') and not linea.startswith('---') else '')
        else:
            t.insert('end', 'No hay cambios que se puedan escribir solos en el código.\n', 'titulo')
        if pendientes:
            t.insert('end', f'\nQuedan para CodeAgent ({len(pendientes)}):\n', 'titulo')
            for r, motivo in pendientes:
                t.insert('end', f'- {self.describir_cambio(r)}\n    porque {motivo}\n')
        t.config(state='disabled')
        tk.Button(abajo, text='Aplicar al código', state='normal' if fuentes else 'disabled',
                  command=lambda: self.aplicar_codigo(v, fuentes, pendientes)).pack(side='left')
        tk.Button(abajo, text='Cerrar', command=v.destroy).pack(side='left', padx=6)
        self.ventana_codigo = v

    def aplicar_codigo(self, v, fuentes, pendientes):
        try:
            escritos = codigo.escribir(fuentes)
        except (SyntaxError, OSError) as ex:
            v.destroy()
            return self.avisar(f'No se escribió nada: {ex}')
        v.destroy()
        self.marcar_pasado(escritos)
        self.historia = [dict(r, motivo=m) for r, m in pendientes]   # lo que falta pasar sigue en memoria
        self.rehacer.clear()
        self.archivo = None
        self.despues_de_cambiar()
        n = sum(len(f.registros) for f in fuentes.values())
        texto = f'Pasados al código {n} cambio(s), en:\n' + '\n'.join(escritos)
        if pendientes:
            texto += (f'\nQuedan {len(pendientes)} para pasar a mano, en\n{self.archivo}')
        self.avisar(texto)

    def marcar_pasado(self, escritos):
        """El archivo de esta sesión ya está en el código: no se ofrece reaplicarlo."""
        if not self.archivo:
            return
        with open(self.archivo, encoding='utf-8') as f:
            datos = json.load(f)
        datos['pasado_al_codigo'] = {'fecha': time.strftime('%Y-%m-%d %H:%M:%S'), 'archivos': escritos}
        with open(self.archivo, 'w', encoding='utf-8') as f:
            json.dump(datos, f, ensure_ascii=False, indent=1)

    def avisar(self, texto):
        self.ultimo_aviso = texto
        if self.panel:
            self.info['text'] = texto

    def pedir(self):
        """Lo escrito en el panel va al chat de CodeAgent; «este» es lo que está elegido en la ventana."""
        texto = self.v_pedido.get().strip()
        if not texto:
            return
        if not self.canal.vivo:
            return self.avisar('CodeAgent se cerró: el pedido no se envió.')
        self.canal.evento('pedido', texto=texto)
        self.avisar('Enviado a CodeAgent…')

    # --- panel ---
    def abrir_panel(self):
        p = self.panel = tk.Toplevel(self.top)
        p._disenador = True
        p.title(f'DISEÑADOR DE CODEAGENT — VERSIÓN {VERSION}')
        p.attributes('-topmost', True)
        p.protocol('WM_DELETE_WINDOW', self.apagar)
        # tamaño fijo: si la ventana cambia de tamaño con cada selección, Windows la reacomoda y el clic se demora
        # al lado de la ventana; si ahí no entra en la pantalla, corrido hasta que entre (la app puede estar maximizada)
        x = self.top.winfo_rootx() + self.top.winfo_width() + 8
        derecha = self.top.winfo_vrootx() + max(self.top.winfo_vrootwidth(), self.top.winfo_screenwidth())
        p.geometry(f'860x{max(760, self.top.winfo_height())}+{min(x, derecha - 870)}+{self.top.winfo_rooty()}')
        tk.Label(p, text=f'MODO DISEÑO — VERSIÓN {VERSION}', font=('Segoe UI', 9, 'bold')).pack(anchor='w', padx=6)
        if self.canal:
            pedido = tk.Frame(p)
            pedido.pack(fill='x', padx=6, pady=(2, 4))
            tk.Label(pedido, text='Pedile a CodeAgent:', font=('Segoe UI', 9, 'bold')).pack(side='left')
            self.v_pedido = tk.StringVar()
            en = tk.Entry(pedido, textvariable=self.v_pedido, font=('Segoe UI', 10))
            en.bind('<Return>', lambda e: self.pedir())
            tk.Button(pedido, text='Enviar (Enter)', command=self.pedir).pack(side='right', padx=(4, 0))
            en.pack(side='left', fill='x', expand=True, padx=4)
        barra = tk.Frame(p)
        barra.pack(fill='x', padx=6, pady=2)
        self.b_deshacer = tk.Button(barra, text='↶ Deshacer', command=self.deshacer, state='disabled')
        self.b_deshacer.pack(side='left')
        self.b_rehacer = tk.Button(barra, text='↷ Rehacer', command=self.re_hacer, state='disabled')
        self.b_rehacer.pack(side='left', padx=4)
        tk.Button(barra, text='Pasar al código…', command=self.pasar_al_codigo).pack(side='left', padx=4)
        self.b_vista = tk.Button(barra, text='👁 Vista previa (F11)', command=self.vista_previa)
        self.b_vista.pack(side='left', padx=4)
        self.b_vista_bg = self.b_vista.cget('bg')
        tk.Button(barra, text='⧉ Duplicar (Ctrl+D)', command=self.duplicar).pack(side='left', padx=(12, 4))
        tk.Button(barra, text='✕ Borrar (Supr)', command=self.borrar).pack(side='left')
        caja = tk.Frame(p)
        caja.pack(fill='x', padx=6, pady=2)
        tk.Label(caja, text='Agregar:', fg='gray').pack(side='left')
        for rotulo, clase, ops in CAJA:
            tk.Button(caja, text=rotulo, padx=4, pady=0,
                      command=lambda c=clase, o=ops, r=rotulo: self.agregar(
                          c, o, 'nuevo_' + r.lower().replace('ó', 'o'))).pack(side='left', padx=1)
        tk.Label(p, text='Lo nuevo va adentro del panel elegido, o al lado del control elegido.', fg='gray').pack(
            anchor='w', padx=6)
        varios = tk.Frame(p)
        varios.pack(fill='x', padx=6, pady=2)
        tk.Label(varios, text='Alinear:', fg='gray').pack(side='left')
        for rotulo, como in (('⇤ Izq.', 'izquierda'), ('Der. ⇥', 'derecha'), ('⤒ Arriba', 'arriba'),
                             ('⤓ Abajo', 'abajo'), ('Centro ↔', 'centro_h'), ('Centro ↕', 'centro_v')):
            tk.Button(varios, text=rotulo, padx=3, pady=0, command=lambda c=como: self.alinear(c)).pack(
                side='left', padx=1)
        tk.Label(varios, text='  Igualar:', fg='gray').pack(side='left')
        for rotulo, que in (('Ancho', 'ancho'), ('Alto', 'alto'), ('Tamaño', 'tamano')):
            tk.Button(varios, text=rotulo, padx=3, pady=0, command=lambda q=que: self.igualar(q)).pack(
                side='left', padx=1)
        self.l_varios = tk.Label(p, text='Ctrl+clic suma controles (en la ventana o en la lista).', fg='gray')
        self.l_varios.pack(anchor='w', padx=6)
        leyenda = tk.Frame(p)
        leyenda.pack(fill='x', padx=6)
        tk.Label(leyenda, text='Colores:', fg='gray').pack(side='left')
        tk.Label(leyenda, text=' elegido ', bg=COLOR_SEL, fg='white').pack(side='left', padx=1)
        for g in ('pack', 'grid', 'place'):
            tk.Label(leyenda, text=f' {g} ', bg=COLORES[g], fg='white').pack(side='left', padx=1)
        tk.Label(p, text='F12 / Esc: salir del modo diseño (los clics vuelven a la app)', fg='gray').pack(
            side='bottom', anchor='w', padx=6, pady=(2, 6))
        cuerpo = tk.PanedWindow(p, orient='horizontal', sashwidth=5)
        cuerpo.pack(fill='both', expand=True, padx=6)
        izq = tk.Frame(cuerpo)
        cuerpo.add(izq, width=300)
        tk.Label(izq, text='Controles de la ventana (clic para elegir):').pack(anchor='w')
        self.arbol = ttk.Treeview(izq, columns=('gestor',), selectmode='extended')
        self.arbol.heading('#0', text='Control')
        self.arbol.heading('gestor', text='Ubicación')
        self.arbol.column('gestor', width=75, stretch=False)
        for g in ('pack', 'grid', 'place'):
            self.arbol.tag_configure(g, foreground=COLORES[g])
        sb = ttk.Scrollbar(izq, command=self.arbol.yview)
        self.arbol.config(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.arbol.pack(fill='both', expand=True)
        self.arbol.bind('<<TreeviewSelect>>', self.al_elegir_en_arbol)
        self.arbol_claves = None
        der = tk.Frame(cuerpo)
        cuerpo.add(der)
        p = der
        self.info = tk.Label(p, text='Pasá el mouse sobre un control.', justify='left', anchor='nw',
                             font=('Consolas', 9), width=60, height=7, wraplength=520)
        self.info.pack(fill='x', pady=4)
        tk.Label(p, text='Flechas: mover el elegido de a 1 punto (Mayús + flecha: de a 10).', fg='gray').pack(
            anchor='w')
        pestanas = ttk.Notebook(p)
        pestanas.pack(fill='x')
        self.editor = tk.Frame(pestanas)
        pestanas.add(self.editor, text='Principales')
        self.editores, self.editor_visible = {}, None
        todas = tk.Frame(pestanas)
        pestanas.add(todas, text='Todas las propiedades')
        self.props = ttk.Treeview(todas, columns=('k', 'v'), show='headings', height=9, selectmode='browse')
        self.props.heading('k', text='Propiedad')
        self.props.heading('v', text='Valor')
        self.props.column('k', width=140, stretch=False)
        sb2 = ttk.Scrollbar(todas, command=self.props.yview)
        self.props.config(yscrollcommand=sb2.set)
        fila = tk.Frame(todas)
        fila.pack(side='bottom', fill='x', pady=4)
        sb2.pack(side='right', fill='y')
        self.props.pack(fill='both', expand=True)
        self.props.bind('<<TreeviewSelect>>', self.al_elegir_propiedad)
        self.l_prop = tk.Label(fila, width=24, anchor='e')
        self.l_prop.pack(side='left')
        self.v_prop = tk.StringVar()
        self.e_prop = ttk.Combobox(fila, textvariable=self.v_prop, width=28)
        self.e_prop.pack(side='left', padx=4)
        self.e_prop.bind('<Return>', lambda e: self.aplicar_propiedad())
        self.e_prop.bind('<<ComboboxSelected>>', lambda e: self.aplicar_propiedad())
        tk.Button(fila, text='Aplicar (Enter)', command=self.aplicar_propiedad).pack(side='left')
        self.prop_elegida = None
        tk.Label(p, text='Cambios hechos (Ctrl+Z deshace, Ctrl+Y rehace):').pack(anchor='w', pady=(8, 0))
        self.l_hist = tk.Listbox(p, height=6)
        self.l_hist.pack(fill='x')
        self.l_archivo = tk.Label(p, text='Cada cambio se guarda solo.', fg='gray', wraplength=520, justify='left')
        self.l_archivo.pack(anchor='w')
        self.b_reaplicar = tk.Button(p, command=self.reaplicar)
        ruta, previos = self.anteriores() if not self.historia else (None, [])
        if previos:
            self.b_reaplicar.config(text=f'Reaplicar los {len(previos)} cambio(s) de la vez anterior')
            self.b_reaplicar.pack(fill='x', pady=2)
        self.armar_editor()
        self.armar_propiedades()
        if self.historia:
            self.despues_de_cambiar()


def instalar(top):
    if not hasattr(top, '_modo_diseno'):
        top._modo_diseno = ModoDiseno(top)
    return top._modo_diseno


def enganchar(captura=None, espera=4.0, canal=None):
    """Hace que todo tk.Tk que cree la app reciba el modo diseño."""
    original = tk.Tk.__init__

    def init(self, *a, **k):
        original(self, *a, **k)
        md = instalar(self)
        if canal:
            canal.agregar(self, md)
        if captura:
            def sacar():
                md.encender()
                self.update()
                self.after(500, lambda: guardar(self))

            def guardar(raiz):
                from PIL import ImageGrab
                raiz.update()
                x0 = raiz.winfo_rootx()
                y0 = raiz.winfo_rooty()
                x1 = md.panel.winfo_rootx() + md.panel.winfo_width()
                y1 = max(y0 + raiz.winfo_height(), md.panel.winfo_rooty() + md.panel.winfo_height())
                ImageGrab.grab((x0, y0, x1, y1), all_screens=True).save(captura)
                raiz.destroy()
            self.after(int(espera * 1000), sacar)

    tk.Tk.__init__ = init


def cerrar_navegadores():
    """Los navegadores ocultos que la app abrió con Selenium: sobreviven a la ventana, y al diseñar se la abre muchas veces."""
    remoto = sys.modules.get('selenium.webdriver.remote.webdriver')
    if remoto:
        for d in [o for o in gc.get_objects() if isinstance(o, remoto.WebDriver)]:
            try:
                d.quit()
            except Exception:       # ya estaba cerrado
                pass


def main(args):
    if sys.version_info < (3, 10):
        sys.exit('El diseñador necesita Python 3.10 o posterior, y este programa usa Python %d.%d.' % sys.version_info[:2])
    captura, espera = None, 4.0
    canal = ordenes.desde_entorno(codigo, VERSION)
    while args and args[0].startswith('--'):
        if args[0] == '--captura':
            captura = os.path.abspath(args[1]); args = args[2:]
        elif args[0] == '--espera':
            espera = float(args[1]); args = args[2:]
        else:
            break
    if not args:
        print(__doc__)
        return 2
    if sys.stdout:  # con pythonw no hay consola
        print(f'DISEÑADOR DE VENTANAS — VERSIÓN {VERSION}')
    app = os.path.abspath(args[0])
    sys.argv = [app] + args[1:]
    # la app no tiene que ver los módulos de CodeAgent (theme, version, agent...) como si fueran suyos
    sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.abspath(p or '.')) != os.path.normcase(AQUI)]
    sys.path.insert(0, os.path.dirname(app))
    os.chdir(os.path.dirname(app))
    codigo.instalar_rastreo(os.path.dirname(app))
    enganchar(captura, espera, canal)
    try:
        runpy.run_path(app, run_name='__main__')
    finally:
        cerrar_navegadores()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
