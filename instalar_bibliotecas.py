r"""Instala bibliotecas en el Python de la carpeta portable, que se arma sin pip: así CodeAgent también puede hacerlo en una
PC que no tiene Python, y lo instalado viaja en el pendrive.

Uso (lo corre el agente):  runtime\python.exe app\instalar_bibliotecas.py PAQUETE [PAQUETE...]

La primera vez baja pip de PyPI (versión fija, SHA-256 comprobado) y lo deja en runtime\Lib\site-packages. Actualizar no
toca runtime\, y build_portable.py conserva esa carpeta al rearmar.
"""
import hashlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

PIP = "pip-26.3-py3-none-any.whl"
URL = f"https://files.pythonhosted.org/packages/07/25/ee8c38ae72d66b844ce8eb9711ba905dba21ca1a8a0c960057c41cd23337/{PIP}"
SHA256 = "f3b60b20ffaadd4415ed7957212a38ac63fa4c5fa375bd0f4a797777940fad13"
SITIO = os.path.join(sys.prefix, "Lib", "site-packages")


def poner_pip():
    """El paquete de pip es puro Python: se descomprime y anda. Aparte primero, para que un corte no lo deje por la mitad."""
    print("Bajando pip (una sola vez)...", flush=True)
    with urllib.request.urlopen(URL, timeout=60) as r:
        datos = r.read()
    if hashlib.sha256(datos).hexdigest() != SHA256:
        raise OSError(f"{PIP} no coincide con su SHA-256 publicado; no se instala")
    with tempfile.TemporaryDirectory(prefix="pip_", dir=SITIO) as tmp:
        with zipfile.ZipFile(io.BytesIO(datos)) as z:
            z.extractall(tmp)
        for x in sorted(os.listdir(tmp), key=len, reverse=True):      # "pip" al final: es lo que main() busca
            os.rename(os.path.join(tmp, x), os.path.join(SITIO, x))


def main(paquetes):
    if not paquetes:
        print("Uso: instalar_bibliotecas.py PAQUETE [PAQUETE...]")
        return 2
    if not os.path.isfile(os.path.join(os.path.dirname(sys.prefix), "portable.flag")):
        print("Esto es solo para el Python de la carpeta portable de CodeAgent.")
        return 2
    os.makedirs(SITIO, exist_ok=True)
    if importlib.util.find_spec("pip") is None:
        try:
            poner_pip()
        except OSError as e:
            print(f"No se pudo bajar pip: {e}. Hace falta internet.")
            return 1
    # -s y sin caché: ni se cuentan como instaladas las bibliotecas del usuario de esta PC, ni se le deja nada en el perfil
    return subprocess.run([sys.executable, "-s", "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check",
                           "--no-warn-script-location", "--prefer-binary", *paquetes]).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
