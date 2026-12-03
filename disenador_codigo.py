"""Pasar al código los cambios del modo diseño.

Mientras corre la app, se anota desde qué llamada exacta del código de la app se creó cada control
(`tk.Button(...)`) y desde cuál se ubicó (`.pack(...)`, `.grid(...)`, `.place(...)`), con la posición que
da Python de esa llamada (línea y columnas). Al pasar al código se busca esa misma llamada en el fuente y
se le cambia o agrega la opción. Lo que no se puede ubicar con certeza no se toca: queda para CodeAgent
(el modelo lo escribe a mano), con el motivo.
"""
import ast
import dis
import difflib
import hashlib
import os
import re
import sys
import tkinter as tk

DIR_TK = os.path.normcase(os.path.dirname(os.path.abspath(tk.__file__)))
ESTE = os.path.normcase(os.path.abspath(__file__))
PROPIOS = {os.path.join(os.path.dirname(ESTE), n) for n in ('disenador.py', 'disenador_codigo.py', 'disenador_ordenes.py')}

ORIGEN = {}     # ruta Tk -> {'crear': {pos}, 'pack': {pos}, ..., 'config': {opción: {pos}}}
USOS = {}       # pos -> {rutas Tk}: una misma llamada que crea/ubica varios controles es ambigua
HUELLAS = {}    # archivo -> sha1 del contenido cuando corrió la app
RAIZ = None
_posiciones = {}

ALIAS = {'bg': 'background', 'background': 'bg', 'fg': 'foreground', 'foreground': 'fg'}
ENTEROS = {'width', 'height', 'padx', 'pady', 'ipadx', 'ipady', 'row', 'column', 'rowspan', 'columnspan',
           'x', 'y', 'expand', 'weight', 'bd', 'borderwidth', 'wraplength', 'highlightthickness'}
REALES = {'relx', 'rely', 'relwidth', 'relheight'}
DOS = {'padx', 'pady'}


# --- rastreo en tiempo de ejecución ---
MARCA = 1_000_000
_marcados = {}      # archivo -> ({(función, línea): [código]}, [posición de cada llamada])


def _codigos(c):
    yield c
    for k in c.co_consts:
        if hasattr(k, 'co_code'):
            yield from _codigos(k)


def _llamadas(c):
    """(offset, línea) de cada instrucción de llamada, en orden."""
    linea, out = None, []
    for ins in dis.get_instructions(c):
        linea = ins.starts_line or linea
        if ins.opname.startswith('CALL_'):
            out.append((ins.offset, linea))
    return out


def _posiciones_310(code):
    """Lo que da co_positions(), que no existe en Python 3.10: se compila el mismo archivo con un número de línea propio
    para cada llamada, y la llamada n-ésima de una función es la n-ésima de la otra."""
    fn = code.co_filename
    if fn not in _marcados:
        funciones, lugares = {}, []
        try:
            with open(fn, 'rb') as f:
                arbol = ast.parse(f.read())
            for n in ast.walk(arbol):
                if isinstance(n, ast.Call):
                    lugares.append((n.lineno, n.end_lineno, n.col_offset, n.end_col_offset))
                    for x in (n, n.func) if isinstance(n.func, ast.Attribute) else (n,):
                        x.lineno = x.end_lineno = MARCA + len(lugares) - 1
            for c in _codigos(compile(arbol, fn, 'exec', dont_inherit=True)):
                funciones.setdefault((c.co_name, c.co_firstlineno), []).append(c)
        except (OSError, SyntaxError, ValueError):
            pass
        _marcados[fn] = funciones, lugares
    funciones, lugares = _marcados[fn]
    iguales = funciones.get((code.co_name, code.co_firstlineno), [])
    pos = [(None,) * 4] * (len(code.co_code) // 2)
    if len(iguales) == 1:
        mias, marcadas = _llamadas(code), _llamadas(iguales[0])
        if len(mias) == len(marcadas):
            for (off, _), (_, m) in zip(mias, marcadas):
                if m is not None and m >= MARCA:
                    pos[off // 2] = lugares[m - MARCA]
    return pos


def _posicion(f):
    pos = _posiciones.get(f.f_code)
    if pos is None:
        pos = _posiciones[f.f_code] = (list(f.f_code.co_positions()) if hasattr(f.f_code, 'co_positions')
                                          else _posiciones_310(f.f_code))
    i = f.f_lasti // 2
    return pos[i] if 0 <= i < len(pos) else (None,) * 4


def _de_la_app(fn):
    return RAIZ is not None and fn.startswith(RAIZ) and fn not in PROPIOS


def lugar():
    """Cadena de llamadas de la app, de la más interna (la que llama a Tk) hacia afuera: cada una
    (archivo, línea, línea final, columna, columna final). Vacía si no la hizo el código de la app.
    Las de afuera sirven cuando la de adentro está en una función auxiliar que crea muchos controles."""
    f = sys._getframe(2)
    while f is not None:
        fn = os.path.normcase(os.path.abspath(f.f_code.co_filename))
        if fn.startswith(DIR_TK) or fn == ESTE:
            f = f.f_back
            continue
        break
    cadena = []
    while f is not None:
        fn = os.path.normcase(os.path.abspath(f.f_code.co_filename))
        if not _de_la_app(fn):
            break
        p = _posicion(f)
        if None in p:
            break
        if fn not in HUELLAS:
            try:
                with open(fn, 'rb') as a:
                    HUELLAS[fn] = hashlib.sha1(a.read()).hexdigest()
            except OSError:
                break
        cadena.append((fn,) + tuple(p))
        f = f.f_back
    return tuple(cadena)


def anotar(w, clave, cadena, opcion=None):
    pos = cadena[0]
    d = ORIGEN.setdefault(str(w), {})
    if opcion is None:
        d.setdefault(clave, set()).add(pos)
        d.setdefault('cadenas', {}).setdefault(clave, set()).add(cadena)
    else:
        d.setdefault('config', {}).setdefault(opcion, set()).add(pos)
    for p in (cadena if opcion is None else cadena[:1]):
        USOS.setdefault(p, set()).add(str(w))


def instalar_rastreo(carpeta):
    global RAIZ
    if RAIZ is not None:
        return
    RAIZ = os.path.normcase(os.path.abspath(carpeta))

    crear = tk.BaseWidget.__init__

    def init(self, *a, **k):
        crear(self, *a, **k)
        p = lugar()
        if p:
            anotar(self, 'crear', p)
    tk.BaseWidget.__init__ = init

    for g, cls in (('pack', tk.Pack), ('grid', tk.Grid), ('place', tk.Place)):
        def hacer(orig, g):
            def ubicar(self, cnf={}, **kw):
                p = lugar()
                r = orig(self, cnf, **kw)
                if p:
                    anotar(self, g, p)
                return r
            return ubicar
        f = hacer(getattr(cls, f'{g}_configure'), g)
        setattr(cls, g, f)
        setattr(cls, f'{g}_configure', f)

    configurar = tk.Misc.configure

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict) or kw:
            p = lugar()
            if p:
                for k in list(cnf or {}) + list(kw):
                    anotar(self, 'config', p, opcion=k)
        return configurar(self, cnf, **kw)
    tk.Misc.configure = tk.Misc.config = configure

    for nombre in ('columnconfigure', 'rowconfigure'):
        def hacer_peso(orig, nombre):
            def peso(self, index, cnf={}, **kw):
                p = lugar() if 'weight' in kw or (isinstance(cnf, dict) and 'weight' in cnf) else None
                r = orig(self, index, cnf, **kw)
                if p:
                    indices = index if isinstance(index, (list, tuple)) else (index,)
                    for i in indices:
                        clave = f'{nombre}:{i}'
                        ORIGEN.setdefault(str(self), {}).setdefault(clave, set()).add(p[0])
                        USOS.setdefault(p[0], set()).add(f'{self}#{clave}')
                return r
            return peso
        f = hacer_peso(getattr(tk.Misc, f'grid_{nombre}'), nombre)
        for cls in (tk.Misc, tk.Grid):
            setattr(cls, f'grid_{nombre}', f)
            setattr(cls, nombre, f)

    poner = tk.Misc.__setitem__

    def setitem(self, k, v):
        p = lugar()
        if p:
            anotar(self, 'config', p, opcion=k)
        return poner(self, k, v)
    tk.Misc.__setitem__ = setitem


# --- plan ---
def aplanar(historia):
    for r in historia:
        if r['tipo'] == 'grupo':
            yield from aplanar(r['despues']['registros'])
        else:
            yield r


def literal(k, v, viejo=None):
    s = str(v).strip()
    if isinstance(viejo, bool) and s in ('0', '1'):
        return 'True' if s == '1' else 'False'
    if k in ENTEROS and re.fullmatch(r'-?\d+', s):
        return s
    if k in REALES and re.fullmatch(r'-?\d+(\.\d+)?', s):
        return s
    m = re.fullmatch(r'(\d+) (\d+)', s)
    if k in DOS and m:
        return f'({m[1]}, {m[2]})'
    return repr(str(v))


class Fuente:
    def __init__(self, fn):
        self.fn = fn
        with open(fn, 'rb') as a:
            self.datos = a.read()
        self.bom = self.datos.startswith(b'\xef\xbb\xbf')
        cuerpo = self.datos[3:] if self.bom else self.datos
        self.cuerpo = cuerpo
        self.cambio = hashlib.sha1(self.datos).hexdigest() != HUELLAS.get(fn)
        self.inicios = [0]
        for linea in cuerpo.splitlines(keepends=True):
            self.inicios.append(self.inicios[-1] + len(linea))
        self.llamadas = {}
        for n in ast.walk(ast.parse(cuerpo)):
            if isinstance(n, ast.Call):
                # por el final (su ")" es único): en una llamada encadenada de varias líneas, Python da
                # como comienzo el del nombre del método (".grid"), no el de la expresión
                self.llamadas[(n.end_lineno, n.end_col_offset)] = n
        self.funciones = [n for n in ast.walk(ast.parse(cuerpo))
                          if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        self.sentencias = {}    # (línea, col) final de una llamada que es una sentencia sola -> (bloque, índice)
        for n in ast.walk(ast.parse(cuerpo)):
            for campo in ('body', 'orelse', 'finalbody'):
                bloque = getattr(n, campo, None)
                if isinstance(bloque, list):
                    for i, st in enumerate(bloque):
                        if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call):
                            self.sentencias[(st.value.end_lineno, st.value.end_col_offset)] = (bloque, i)
        self.movidas = []       # [(lugar, de dónde sale el texto)], en bytes: se arman al final
        self.ediciones = []     # (desde, hasta, texto nuevo) en bytes
        self.registros = []     # los cambios que entran en este archivo

    def funcion_de(self, nodo):
        """La función más interna que contiene al nodo, o None."""
        dentro = [f for f in self.funciones
                  if (f.lineno, f.col_offset) <= (nodo.lineno, nodo.col_offset)
                  and (nodo.end_lineno, nodo.end_col_offset) <= (f.end_lineno, f.end_col_offset)]
        return max(dentro, key=lambda f: (f.lineno, f.col_offset), default=None)

    def off(self, linea, col):
        return self.inicios[linea - 1] + col

    def seg(self, n):
        return self.cuerpo[self.off(n.lineno, n.col_offset):self.off(n.end_lineno, n.end_col_offset)]

    def rango(self, n):
        return self.off(n.lineno, n.col_offset), self.off(n.end_lineno, n.end_col_offset)

    def armar_movidas(self):
        """Las sentencias que cambian de lugar llevan consigo las ediciones que caen adentro de ellas."""
        nuevas, usadas = [], []
        for lugar, (a, b) in self.movidas:
            dentro = [e for e in self.ediciones if a <= e[0] and e[1] <= b]
            texto = self.cuerpo[a:b]
            for x, y, t in sorted(dentro, key=lambda e: (e[0], e[1]), reverse=True):
                texto = texto[:x - a] + t + texto[y - a:]
            usadas += dentro
            nuevas.append((lugar[0], lugar[1], texto))
        self.ediciones = [e for e in self.ediciones if e not in usadas] + nuevas
        self.movidas = []

    def nuevo(self):
        datos = self.cuerpo
        for a, b, t in sorted(self.ediciones, key=lambda e: (e[0], e[1]), reverse=True):
            datos = datos[:a] + t + datos[b:]
        return (b'\xef\xbb\xbf' if self.bom else b'') + datos


def destino(origen, tipo, k, fuente):
    """Dónde poner la opción: (pos de la llamada, nombre del argumento, función llamada o None, None)
    o (None, None, None, motivo).
    Si la llamada que crea o ubica el control está en una función auxiliar que sirve a varios, se sube por la
    cadena hasta la línea que llama a esa función solo para este control, siguiendo cómo le llega la opción:
    por un parámetro (`text=texto`) o por `**kw`. `fuente(fn)` da el Fuente del archivo (o una excepción)."""
    if origen is None:
        return None, None, None, 'no se sabe desde qué línea se creó (no lo creó el código de la app)'
    clave = 'crear' if tipo == 'control' else tipo
    if tipo == 'control':
        conf = origen.get('config', {})
        if k in conf or ALIAS.get(k) in conf:
            return None, None, None, f'el código también le cambia «{k}» después de crearlo (con config)'
    lugares = origen.get(clave, set())
    if not lugares:
        return None, None, None, 'no se sabe desde qué línea se ubica'
    if len(lugares) > 1:
        return None, None, None, 'se ubica desde más de un lugar del código'
    pos = next(iter(lugares))
    if len(USOS.get(pos, ())) <= 1:
        return pos, k, None, None
    compartida = (f'esa misma línea ({os.path.basename(pos[0])}:{pos[1]}) crea o ubica '
                  f'{len(USOS[pos])} controles (un bucle o una función compartida)')
    cadenas = origen.get('cadenas', {}).get(clave, set())
    if len(cadenas) != 1:
        return None, None, None, compartida
    cadena = next(iter(cadenas))
    nombre, llamada = k, None     # llamada: la función a la que entra la llamada de este nivel
    for nivel, (adentro, afuera) in enumerate(zip(cadena, cadena[1:])):
        fu = fuente(adentro[0])
        if isinstance(fu, Exception) or fu.cambio:
            return None, None, None, compartida
        nodo = fu.llamadas.get((adentro[2], adentro[4]))
        func = fu.funcion_de(nodo) if nodo is not None else None
        if func is None:
            return None, None, None, compartida
        params = [a.arg for a in func.args.posonlyargs + func.args.args + func.args.kwonlyargs]
        kws = {kw.arg: kw for kw in nodo.keywords if kw.arg}
        kw = kws.get(nombre) or kws.get(ALIAS.get(nombre))
        valor = kw.value if kw is not None else None
        if valor is None and nivel:
            i = posicional(llamada, nodo, nombre)
            valor = nodo.args[i] if i is not None else None
        donde = f'la función {func.name} ({os.path.basename(adentro[0])}:{func.lineno})'
        if valor is not None:
            if not (isinstance(valor, ast.Name) and valor.id in params):
                return None, None, None, (compartida if nivel else f'{compartida}; «{k}» está fijo dentro de '
                                          f'{donde}: cambiarlo ahí cambia todos')
            nombre = valor.id
        else:
            resto = func.args.kwarg.arg if func.args.kwarg else None
            if not any(kw.arg is None and isinstance(kw.value, ast.Name) and kw.value.id == resto
                       for kw in nodo.keywords):
                return None, None, None, (compartida if nivel else
                                          f'{compartida}; {donde} no recibe «{k}»: hay que agregarlo a mano')
        llamada = func
        if len(USOS.get(afuera, ())) <= 1 and not pasa_de_largo(fuente(afuera[0]), afuera, func, nombre):
            return afuera, nombre, func, None
        compartida = (f'{donde} se llama desde {os.path.basename(afuera[0])}:{afuera[1]}, '
                      f'que sirve a {len(USOS[afuera])} controles')
    return None, None, None, compartida


def pasa_de_largo(fu, pos, func, nombre):
    """La llamada en pos le pasa a func, para `nombre`, un parámetro de la función que la contiene
    (otra función auxiliar en el medio): entonces el valor escrito está más afuera."""
    if isinstance(fu, Exception):
        return False
    nodo = fu.llamadas.get((pos[2], pos[4]))
    externa = fu.funcion_de(nodo) if nodo is not None else None
    if externa is None:
        return False
    kw = {kw.arg: kw for kw in nodo.keywords if kw.arg}.get(nombre)
    valor = kw.value if kw is not None else None
    if valor is None:
        i = posicional(func, nodo, nombre)
        valor = nodo.args[i] if i is not None else None
    params = [a.arg for a in externa.args.posonlyargs + externa.args.args + externa.args.kwonlyargs]
    return isinstance(valor, ast.Name) and valor.id in params


def posicional(func, nodo, nombre):
    """Índice del argumento posicional de la llamada `nodo` que llena el parámetro `nombre` de `func`, o None."""
    if func is None or any(isinstance(a, ast.Starred) for a in nodo.args):
        return None
    params = [a.arg for a in func.args.posonlyargs + func.args.args]
    if isinstance(nodo.func, ast.Attribute) and params[:1] in (['self'], ['cls']):
        params = params[1:]
    if nombre in params and params.index(nombre) < len(nodo.args):
        return params.index(nombre)
    return None


def planear(historia):
    """Devuelve (fuentes con ediciones, pendientes). Cada pendiente: (registro, motivo)."""
    netos, pendientes, otros, pesos, ordenes, ultimo_grid = {}, [], {}, {}, {}, {}
    for r in aplanar(historia):
        if r['tipo'] == 'grid':
            ultimo_grid[padre_de(r['ruta'])] = r['ruta']
        if r['tipo'] in ('columnconfigure', 'rowconfigure'):
            clave = (r['ruta'], r['tipo'], str(r['despues'].get('indice', '')))
            if clave in pesos:
                pesos[clave][0]['despues'] = dict(r['despues'])
            else:
                pesos[clave] = (dict(r, antes=dict(r['antes']), despues=dict(r['despues'])),
                                ultimo_grid.get(r['ruta']))
            continue
        if r['tipo'] == 'orden':
            maestro = padre_de(r['ruta'])
            if maestro in ordenes:
                ordenes[maestro]['despues'] = dict(r['despues'])
            else:
                ordenes[maestro] = dict(r, nombre=f'orden de pack en {maestro.rsplit(".", 1)[-1] or "la ventana"}',
                                        antes=dict(r['antes']), despues=dict(r['despues']))
            continue
        if r['tipo'] in ('control', 'pack', 'grid', 'place'):
            for k, v in r['despues'].items():
                clave = (r['ruta'], r['tipo'], k)
                if clave in netos:
                    netos[clave]['despues'] = v
                else:
                    netos[clave] = dict(r, antes=str(r['antes'].get(k, '')), despues=v)
        else:
            motivo = {'orden': 'el orden de pack se cambia moviendo líneas: lo pasa CodeAgent a mano',
                      'crear': 'es un control nuevo: CodeAgent escribe su creación (y su acción, si la tiene)',
                      'mudar': 'pasarlo a otro panel cambia su padre o su «in» en el código: lo hace CodeAgent',
                      'borrar': 'borrarlo es quitar su creación y lo que lo usa en el código: lo hace CodeAgent',
                      }.get(r['tipo'], 'el peso de filas y columnas lo agrega CodeAgent')
            otros[(r['ruta'], r['tipo'], str(r['despues'].get('indice', '')))] = (r, motivo)
    fuentes = {}
    por_llamada = {}

    def fuente(fn):
        if fn not in fuentes:
            try:
                fuentes[fn] = Fuente(fn)
            except (OSError, SyntaxError) as ex:
                fuentes[fn] = ex
        return fuentes[fn]
    for (ruta, tipo, k), r in netos.items():
        if str(r['antes']) == str(r['despues']):
            continue
        reg = {'nombre': r['nombre'], 'ruta': ruta, 'clase': r['clase'], 'tipo': tipo,
               'antes': {k: r['antes']}, 'despues': {k: r['despues']}}
        pos, nombre, func, motivo = destino(ORIGEN.get(ruta), tipo, k, fuente)
        if pos is None:
            pendientes.append((reg, motivo))
            continue
        fu = fuente(pos[0])
        if isinstance(fu, Exception):
            pendientes.append((reg, f'no se pudo leer {pos[0]}: {fu}'))
            continue
        if fu.cambio:
            pendientes.append((reg, f'{os.path.basename(pos[0])} cambió desde que se abrió la app '
                                    '(reabrila para pasar este cambio)'))
            continue
        nodo = fu.llamadas.get((pos[2], pos[4]))
        if nodo is None or (pos[1], pos[3]) < (nodo.lineno, nodo.col_offset):
            pendientes.append((reg, f'no se encontró la llamada en {os.path.basename(pos[0])}:{pos[1]}'))
            continue
        por_llamada.setdefault((fu, pos), []).append((k, nombre, func, reg))
    for (fu, pos), claves in por_llamada.items():
        nodo = fu.llamadas[(pos[2], pos[4])]
        pal = {kw.arg: kw for kw in nodo.keywords if kw.arg}
        doble = any(kw.arg is None for kw in nodo.keywords)
        agregar = []
        for k, nombre, func, reg in claves:
            kw = pal.get(nombre) or pal.get(ALIAS.get(nombre))
            valor = kw.value if kw is not None else None
            if kw is None and nombre != k:      # el parámetro de la función auxiliar puede ir sin nombre
                i = posicional(func, nodo, nombre)
                valor = nodo.args[i] if i is not None else None
            if valor is None:
                if doble:
                    pendientes.append((reg, 'la llamada recibe opciones con ** y no se sabe si ya trae esta'))
                    continue
                agregar.append(f'{nombre}={literal(k, reg["despues"][k])}')
                fu.registros.append(reg)
                continue
            try:
                viejo = ast.literal_eval(valor)
            except ValueError:
                pendientes.append((reg, f'el valor está calculado en el código ({fu.seg(valor).decode()})'))
                continue
            a = fu.off(valor.lineno, valor.col_offset)
            b = fu.off(valor.end_lineno, valor.end_col_offset)
            fu.ediciones.append((a, b, literal(k, reg['despues'][k], viejo).encode()))
            fu.registros.append(reg)
        if agregar:
            args = list(nodo.args) + list(nodo.keywords)
            if args:    # justo después del último argumento, antes de una coma final si la hay
                u = max(args, key=lambda n: (n.end_lineno, n.end_col_offset))
                fin, sep = fu.off(u.end_lineno, u.end_col_offset), b', '
            else:
                fin, sep = fu.off(nodo.end_lineno, nodo.end_col_offset) - 1, b''     # el ")"
            fu.ediciones.append((fin, fin, sep + ', '.join(agregar).encode()))
    for (ruta, tipo, idx), (r, hijo) in pesos.items():
        motivo = plan_peso(ruta, tipo, idx, r, hijo, fuente)
        if motivo:
            pendientes.append((r, motivo))
    for r in ordenes.values():
        motivo = plan_orden(r, fuente)
        if motivo:
            pendientes.append((r, motivo))
    for fu in fuentes.values():
        if not isinstance(fu, Exception):
            fu.armar_movidas()
    fuentes = {fn: fu for fn, fu in fuentes.items() if not isinstance(fu, Exception) and fu.ediciones}
    for fu in fuentes.values():     # dos ediciones encimadas no se aplican
        ed = sorted(fu.ediciones)
        if any(x[1] > y[0] for x, y in zip(ed, ed[1:])):
            fu.ediciones = []
            pendientes += [(r, 'dos cambios caen en el mismo lugar del archivo') for r in fu.registros]
    fuentes = {fn: fu for fn, fu in fuentes.items() if fu.ediciones}
    return fuentes, pendientes + list(otros.values())


def padre_de(ruta):
    return ruta.rsplit('.', 1)[0] or '.'


def corto(ruta):
    return ruta.rsplit('.', 1)[-1] or 'la ventana'


def simple(n):
    """Un nombre o una cadena de atributos (self.marco.boton): se puede volver a escribir tal cual."""
    while isinstance(n, ast.Attribute):
        n = n.value
    return isinstance(n, ast.Name)


def unica(ruta, clave):
    """La única llamada de la app (pos) que hace `clave` con este control y solo para él; None si el código
    no la hace; o un motivo (str)."""
    lugares = ORIGEN.get(ruta, {}).get(clave, set())
    if not lugares:
        return None
    if len(lugares) > 1:
        return 'se hace desde más de un lugar del código'
    pos = next(iter(lugares))
    if len(USOS.get(pos, ())) > 1:
        return (f'se hace en una línea ({os.path.basename(pos[0])}:{pos[1]}) que sirve a varios a la vez '
                '(un bucle, una función compartida o varias filas/columnas juntas)')
    return pos


def plan_peso(ruta, tipo, idx, r, hijo, fuente):
    """Escribe el peso de una fila o columna. Devuelve None si entró, o el motivo."""
    peso = str(r['despues'].get('weight', ''))
    if str(r['antes'].get('weight', '')) == peso:
        return None
    if not re.fullmatch(r'\d+', peso) or not re.fullmatch(r'\d+', idx):
        return 'el peso o el número de fila/columna no es un número'
    pos = unica(ruta, f'{tipo}:{idx}')
    if isinstance(pos, str):
        return f'el peso de esa fila/columna {pos}'
    if pos is not None:     # el código ya le da un peso: se cambia ahí
        fu = fuente(pos[0])
        if isinstance(fu, Exception) or fu.cambio:
            return f'{os.path.basename(pos[0])} no se pudo leer o cambió desde que se abrió la app'
        nodo = fu.llamadas.get((pos[2], pos[4]))
        kw = {k.arg: k for k in nodo.keywords if k.arg}.get('weight') if nodo is not None else None
        if kw is None or not isinstance(kw.value, ast.Constant):
            return 'el código le da el peso de una forma que no es un número escrito (con cnf o calculado)'
        fu.ediciones.append(fu.rango(kw.value) + (peso.encode(),))
        fu.registros.append(r)
        return None
    # el código no le da peso: se agrega una línea justo después de ubicar con grid un control de ese panel
    for h in [hijo] + sorted(x for x in ORIGEN if padre_de(x) == ruta and x != hijo):
        pos = unica(h, 'grid') if h else None
        if not isinstance(pos, tuple):
            continue
        fu = fuente(pos[0])
        if isinstance(fu, Exception) or fu.cambio:
            continue
        nodo = fu.llamadas.get((pos[2], pos[4]))
        st = fu.sentencias.get((pos[2], pos[4]))
        if (nodo is None or st is None or not isinstance(nodo.func, ast.Attribute) or not simple(nodo.func.value)
                or any(k.arg in (None, 'in_', 'in') for k in nodo.keywords)):
            continue
        sent = st[0][st[1]]
        if fu.cuerpo[fu.off(sent.lineno, 0):fu.off(sent.lineno, sent.col_offset)].strip():
            continue        # comparte la línea con otra cosa (if x: a.grid())
        fin = fu.inicios[sent.end_lineno]       # comienzo de la línea siguiente
        resto = fu.cuerpo[fu.off(sent.end_lineno, sent.end_col_offset):fin].strip()
        if resto and not resto.startswith(b'#'):
            continue
        eol = b'\r\n' if b'\r\n' in fu.cuerpo else b'\n'
        salto = b'' if fu.cuerpo[:fin].endswith(b'\n') else eol
        texto = (f'{" " * sent.col_offset}{fu.seg(nodo.func.value).decode()}.master.'
                 f'{tipo}({idx}, weight={peso})').encode()
        fu.ediciones.append((fin, fin, salto + texto + eol))
        fu.registros.append(r)
        return None
    return 'el panel no tiene ningún control ubicado con grid en una línea propia, para agregarle el peso al lado'


def nombres(nodo, guardados):
    """Lo que la sentencia define (guardados) o usa: nombres y cadenas de atributos, como texto."""
    return {ast.unparse(n) for n in ast.walk(nodo) if isinstance(n, (ast.Name, ast.Attribute))
            and isinstance(n.ctx, (ast.Store, ast.Del)) == guardados}


def plan_orden(r, fuente):
    """Reordena las sentencias .pack() de los controles del panel. Devuelve None si entró, o el motivo."""
    nuevo, viejo = r['despues'].get('orden', []), r['antes'].get('orden', [])
    if nuevo == viejo:
        return None
    if sorted(nuevo) != sorted(viejo):
        return 'el panel ganó o perdió controles además de cambiar el orden: lo pasa CodeAgent a mano'
    fu, bloque, lugares = None, None, {}
    for ruta in viejo:
        pos = unica(ruta, 'pack')
        if not isinstance(pos, tuple):
            return f'el pack de {corto(ruta)} ' + (pos or 'no lo hace el código de la app')
        f = fuente(pos[0])
        if isinstance(f, Exception) or f.cambio:
            return f'{os.path.basename(pos[0])} no se pudo leer o cambió desde que se abrió la app'
        st = f.sentencias.get((pos[2], pos[4]))
        nodo = f.llamadas.get((pos[2], pos[4]))
        if st is None or nodo is None:
            return f'el pack de {corto(ruta)} no es una línea suelta (está dentro de otra expresión)'
        if any(k.arg in (None, 'before', 'after') for k in nodo.keywords):
            return 'el código ubica con before/after o con **: el orden no sale del orden de las líneas'
        if fu is None:
            fu, bloque = f, st[0]
        elif f is not fu or st[0] is not bloque:
            return 'los pack de ese panel están en lugares distintos del código (no en un mismo bloque)'
        lugares[ruta] = (st[1], st[1], nodo)
    if sorted(i for i, _, _ in lugares.values()) != [lugares[x][0] for x in viejo]:
        return 'el orden de las líneas del código no es el que tenía la ventana'
    # cada control se mueve junto con las líneas que lo crean y configuran (self.b = ...; ...; self.b.pack()),
    # si quedan en tramos que no se pisan; si no, solo su línea de pack
    tramos = {}
    for ruta, (i, _, nodo) in lugares.items():
        c = i
        if isinstance(nodo.func, ast.Attribute) and simple(nodo.func.value):
            x = ast.unparse(nodo.func.value)
            c = next((j for j in range(i - 1, -1, -1) if isinstance(bloque[j], ast.Assign)
                      and x in {ast.unparse(t) for t in bloque[j].targets}), i)
        tramos[ruta] = (c, i)
    orden_t = sorted(tramos.values())
    if any(a[1] >= b[0] for a, b in zip(orden_t, orden_t[1:])):
        tramos = {ruta: (i, i) for ruta, (i, _, _) in lugares.items()}
    huecos = sorted(tramos.values())
    for hueco, ruta in zip(huecos, nuevo):
        t = tramos[ruta]
        if t == hueco:
            continue
        propio = bloque[t[0]:t[1] + 1]
        usa = set().union(*(nombres(s, False) for s in propio)) - set().union(*(nombres(s, True) for s in propio))
        define = set().union(*(nombres(s, True) for s in propio))
        medio = bloque[min(t[1], hueco[1]) + 1:max(t[0], hueco[0])]
        if t[0] > hueco[0]:     # sube: no puede quedar antes de donde se define lo que usa
            choca = usa & set().union(set(), *(nombres(m, True) for m in medio))
        else:                   # baja: lo que define no puede quedar después de quien lo usa
            choca = define & set().union(set(), *(nombres(m, False) for m in medio))
        if choca:
            return (f'mover {corto(ruta)} lo pasa por encima de líneas que usan o definen '
                    f'{", ".join(sorted(choca))}: lo pasa CodeAgent a mano')
    def rango(t):
        return fu.off(bloque[t[0]].lineno, bloque[t[0]].col_offset), fu.rango(bloque[t[1]])[1]
    for hueco, ruta in zip(huecos, nuevo):
        if tramos[ruta] != hueco:
            fu.movidas.append((rango(hueco), rango(tramos[ruta])))
    fu.registros.append(r)
    return None


def diferencias(fuentes):
    partes = []
    for fn, fu in fuentes.items():
        viejo = fu.datos.decode('utf-8-sig').splitlines()
        nuevo = fu.nuevo().decode('utf-8-sig').splitlines()
        partes += difflib.unified_diff(viejo, nuevo, fn, fn, n=1, lineterm='')
    return '\n'.join(partes)


def escribir(fuentes):
    """Escribe todo o nada: si un archivo nuevo no compila, no se escribe ninguno."""
    nuevos = {}
    for fn, fu in fuentes.items():
        datos = fu.nuevo()
        compile(datos, fn, 'exec')
        nuevos[fn] = datos
    for fn, datos in nuevos.items():
        with open(fn, 'wb') as a:
            a.write(datos)
        HUELLAS[fn] = None  # las posiciones anotadas ya no valen: para pasar más, se reabre la app
    return list(nuevos)
