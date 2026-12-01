"""Construye Vantia Monitoreo: ejecutable (PyInstaller) + instalador (Inno Setup).

Uso (desde la raíz del proyecto):
    .venv\\Scripts\\python.exe packaging\\construir.py            # todo
    .venv\\Scripts\\python.exe packaging\\construir.py --sin-instalador
    El instalador nunca lleva clientes, cuentas ni sesiones: cada persona conecta las suyas.

Requisitos en el equipo que construye (no en el del usuario):
    - .venv con requirements.txt y requirements-build.txt
    - Chromium de Playwright (.venv\\Scripts\\python.exe -m playwright install chromium)
    - FFmpeg en el PATH (winget install Gyan.FFmpeg)
    - Inno Setup 6 para el instalador (winget install JRSoftware.InnoSetup)

Resultado:
    packaging/dist/Vantia Monitoreo/Vantia Monitoreo.exe   (carpeta portable)
    packaging/salida/Vantia-Monitoreo-<versión>-Setup.exe  (instalador)
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PACKAGING = RAIZ / "packaging"
BUILD = PACKAGING / "build"
DIST = PACKAGING / "dist"
SALIDA = PACKAGING / "salida"
# Datos del programa para Windows: nombre, GUID del instalador e instancia única (AppMutex).
APP = {"nombre": "Vantia Monitoreo", "archivo": "Vantia-Monitoreo", "guid": "8C3F5E2A-6B1D-4C7E-9A42-5D7E1F0B9C31",
       "mutex": "VantiaMonitoreoUnicaInstancia"}
APP_DIST = DIST / APP["nombre"]
INTERNO = APP_DIST / "_internal"


def paso(texto):
    print(f"\n=== {texto} ===", flush=True)


def leer_version():
    datos = json.loads((RAIZ / "version.json").read_text(encoding="utf-8"))
    return datos.get("version") or "0.0.0"


def crear_icono():
    from PIL import Image

    BUILD.mkdir(parents=True, exist_ok=True)
    origen = Image.open(RAIZ / "assets" / "vantia_icono_512.png").convert("RGBA")
    lado = max(origen.size)
    cuadrado = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
    cuadrado.paste(origen, ((lado - origen.width) // 2, (lado - origen.height) // 2))
    cuadrado.save(BUILD / "vantia.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])


def crear_info_version(version):
    numeros = [int(p) if p.isdigit() else 0 for p in version.split(".")][:4]
    numeros += [0] * (4 - len(numeros))
    tupla = ", ".join(str(n) for n in numeros)
    (BUILD / "version_info.txt").write_text(
        f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({tupla}), prodvers=({tupla}), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040A04B0', [
      StringStruct('CompanyName', 'Vantia'),
      StringStruct('FileDescription', '{APP["nombre"]}'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('InternalName', '{APP["nombre"]}'),
      StringStruct('OriginalFilename', '{APP["nombre"]}.exe'),
      StringStruct('ProductName', '{APP["nombre"]}'),
      StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [0x040A, 1200])])
  ]
)
""",
        encoding="utf-8",
    )


def correr_pyinstaller():
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", str(PACKAGING / "vantia.spec"),
            "--noconfirm", "--clean",
            "--distpath", str(DIST), "--workpath", str(BUILD / "pyinstaller"),
        ],
        cwd=str(RAIZ),
        check=True,
    )


def recortar_google_api():
    """googleapiclient trae ~600 definiciones de APIs (~110 MB); la app solo usa YouTube v3."""
    documentos = INTERNO / "googleapiclient" / "discovery_cache" / "documents"
    if not documentos.is_dir():
        return
    for doc in documentos.glob("*.json"):
        if doc.name != "youtube.v3.json":
            doc.unlink()


def carpeta_navegadores_playwright() -> Path:
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])
    return Path(os.environ["LOCALAPPDATA"]) / "ms-playwright"


def copiar_navegador():
    """Chromium de la misma revisión que espera la versión de Playwright empaquetada."""
    import playwright

    browsers_json = Path(playwright.__file__).parent / "driver" / "package" / "browsers.json"
    revisiones = {b["name"]: b["revision"] for b in json.loads(browsers_json.read_text(encoding="utf-8"))["browsers"]}
    origen = carpeta_navegadores_playwright()
    destino = INTERNO / "ms-playwright"
    carpetas = [
        f"chromium-{revisiones['chromium']}",
        f"chromium_headless_shell-{revisiones['chromium-headless-shell']}",
        f"ffmpeg-{revisiones['ffmpeg']}",
    ]
    if "winldd" in revisiones:
        carpetas.append(f"winldd-{revisiones['winldd']}")
    for nombre in carpetas:
        fuente = origen / nombre
        if not fuente.is_dir():
            raise SystemExit(
                f"Falta {fuente}. Ejecuta: .venv\\Scripts\\python.exe -m playwright install chromium"
            )
        print(f"  {nombre}")
        shutil.copytree(fuente, destino / nombre, dirs_exist_ok=True)


def copiar_ffmpeg():
    destino = INTERNO / "bin"
    destino.mkdir(parents=True, exist_ok=True)
    for nombre in ("ffmpeg", "ffprobe"):
        encontrado = shutil.which(nombre)
        if not encontrado:
            raise SystemExit(f"No encontré {nombre} en el PATH. Instálalo con: winget install Gyan.FFmpeg")
        real = Path(os.path.realpath(encontrado))
        print(f"  {real}")
        shutil.copy2(real, destino / f"{nombre}.exe")


def buscar_iscc():
    candidatos = [
        shutil.which("iscc"),
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Inno Setup 6", "ISCC.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Inno Setup 6", "ISCC.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Inno Setup 6", "ISCC.exe"),
    ]
    for candidato in candidatos:
        if candidato and Path(candidato).exists():
            return candidato
    return None


def crear_instalador(version):
    iscc = buscar_iscc()
    if not iscc:
        print("No encontré Inno Setup 6 (ISCC.exe). Instálalo con: winget install JRSoftware.InnoSetup")
        print(f"La app portable quedó en: {APP_DIST}")
        return None
    SALIDA.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [iscc, f"/DAppVersion={version}", f"/DDistDir={APP_DIST}", f"/DOutputDir={SALIDA}",
         f"/DIconFile={BUILD / 'vantia.ico'}", f"/DAppName={APP['nombre']}", f"/DAppGuid={APP['guid']}",
         f"/DAppMutexName={APP['mutex']}", f"/DArchivoBase={APP['archivo']}", str(PACKAGING / "vantia.iss")],
        check=True,
    )
    return SALIDA / f"{APP['archivo']}-{version}-Setup.exe"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sin-instalador", action="store_true", help="Solo arma la carpeta con el .exe.")
    args = parser.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)

    version = leer_version()
    paso(f"{APP['nombre']} {version}")
    crear_icono()
    crear_info_version(version)

    paso("Empaquetando con PyInstaller")
    correr_pyinstaller()
    recortar_google_api()

    paso("Copiando navegador de automatización")
    copiar_navegador()

    paso("Copiando FFmpeg")
    copiar_ffmpeg()

    paso("Licencias de terceros")
    import licencias            # packaging/licencias.py: carpeta licencias\ junto al .exe (GPLv3 de FFmpeg y demás)

    licencias.armar(APP_DIST, APP_DIST / f"{APP['nombre']}.exe",
                    Path(os.path.realpath(shutil.which("ffmpeg"))), APP["nombre"], version)

    instalador = None
    if not args.sin_instalador:
        paso("Creando instalador")
        instalador = crear_instalador(version)

    paso("Listo")
    print(f"App portable: {APP_DIST / (APP['nombre'] + '.exe')}")
    if instalador:
        print(f"Instalador:   {instalador}")


if __name__ == "__main__":
    main()
