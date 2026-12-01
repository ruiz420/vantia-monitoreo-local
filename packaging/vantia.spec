# -*- mode: python ; coding: utf-8 -*-
"""Receta de PyInstaller para Vantia Monitoreo.exe (modo carpeta).

No se ejecuta directo: usar packaging/construir.py, que además copia el
navegador de Playwright y FFmpeg y arma el instalador.

Los scrapers (SCRAPPERS/<carpeta>/*.py) y _sistema/*.py se incluyen como
módulos compilados (no como archivos .py): vantia.config.load_module los
encuentra por su nombre de archivo cuando la app corre empaquetada.
"""
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

RAIZ = Path(SPECPATH).resolve().parent
NOMBRE_APP = "Vantia Monitoreo"
SCRAPERS = sorted(p for p in (RAIZ / "SCRAPPERS").iterdir() if p.is_dir())
SISTEMA = RAIZ / "_sistema"

modulos_scrapers = [py.stem for carpeta in SCRAPERS for py in carpeta.glob("*.py")]
modulos_sistema = [py.stem for py in SISTEMA.glob("*.py")]

datas = [
    (str(RAIZ / "vantia" / "web" / "static"), "vantia/web/static"),
    (str(RAIZ / "assets"), "assets"),
    (str(RAIZ / "packaging" / "build" / "vantia.ico"), "assets"),
    (str(RAIZ / "knowledge"), "knowledge"),
    (str(RAIZ / "version.json"), "."),
    (str(RAIZ / "Configuracion" / "config_local.template.json"), "Configuracion"),
]
for paquete in ("wordfreq", "rapidocr", "faster_whisper", "googleapiclient", "trafilatura"):
    datas += collect_data_files(paquete)

hiddenimports = (
    modulos_scrapers
    + modulos_sistema
    + collect_submodules("vantia")
    + ["visual_app", "title_cleaner", "webview", "pystray._win32", "truststore", "av"]
)

a = Analysis(
    [str(RAIZ / "vantia_app.py")],
    pathex=[str(RAIZ), str(SISTEMA)] + [str(p) for p in SCRAPERS],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["torch", "tkinter", "pytest", "IPython", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NOMBRE_APP,
    icon=str(RAIZ / "packaging" / "build" / "vantia.ico"),
    version=str(RAIZ / "packaging" / "build" / "version_info.txt"),
    console=False,
    disable_windowed_traceback=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name=NOMBRE_APP, upx=False)
