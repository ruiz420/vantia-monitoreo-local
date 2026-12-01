"""Arma la carpeta `licencias\\` que va junto al ejecutable (y queda en {app}\\licencias al instalar).

Cumple las obligaciones de aviso de las licencias de los componentes que se distribuyen:
  - FFmpeg (GPLv3): texto de la licencia, configuración exacta de la compilación y dónde está el código fuente.
  - Paquetes Python incluidos: nombre, versión, licencia y sus archivos LICENSE/NOTICE/COPYING, tomados del
    propio paquete instalado (así la lista siempre corresponde a lo que de verdad lleva el build).
  - Python, Playwright/Chromium/Node y modelos de IA incluidos.

Se ejecuta desde construir.py después de copiar navegador y FFmpeg. Solo lee del entorno que construye.
"""
import re
import shutil
import subprocess
import sys
from datetime import date
from importlib import metadata
from pathlib import Path

REPO_PUBLICO = "https://github.com/ruiz420/vantia-monitoreo-local"
FUENTE_FFMPEG = f"{REPO_PUBLICO}/tree/main/licencias/FFmpeg"

# Herramientas de build: PyInstaller no se distribuye (su bootloader tiene excepción que permite cualquier licencia).
SOLO_BUILD = {"pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "pefile", "pip"}

# Correcciones verificadas a mano (metadatos incompletos o componentes incluidos dentro del paquete).
NOTAS = {
    "locate": "MIT (según su archivo LICENSE; los metadatos dicen Other/Proprietary).",
    "clr-loader": "MIT (según su archivo LICENSE).",
    "wordfreq": "Código: Apache-2.0. Datos incluidos: Creative Commons Atribución-CompartirIgual 4.0 "
                "(https://creativecommons.org/licenses/by-sa/4.0/), con las fuentes que cita su README.",
    "av": "PyAV: BSD-3-Clause. Incluye en av.libs bibliotecas de FFmpeg 8.1.2 y codificadores como libx264 y libx265, "
          "distribuidos bajo GPL; su código fuente está en https://github.com/PyAV-Org/pyav-ffmpeg y en los proyectos de cada biblioteca.",
    "opencv-python-headless": "Apache-2.0. Incluye opencv_videoio_ffmpeg (FFmpeg bajo LGPL-2.1); ver LICENSE-3RD-PARTY.txt.",
    "shapely": "BSD-3-Clause. Incluye la biblioteca GEOS bajo LGPL-2.1 (https://libgeos.org).",
    "numpy": "BSD-3-Clause y otras; incluye bibliotecas de ejecución de GCC bajo GPL-3.0 con la GCC Runtime Library Exception.",
    "pystray": "LGPL-3.0. Puede obtener su código fuente en https://github.com/moses-palmer/pystray.",
}

ENCABEZADO = """AVISOS Y LICENCIAS DE TERCEROS — {app} {version}
Generado el {fecha} a partir de los componentes incluidos en esta compilación.

{app} incluye los componentes de terceros listados abajo. Cada uno se rige por su propia licencia, que
prevalece sobre las condiciones de {app} respecto de ese componente. NADA en las condiciones de {app}
limita los derechos que esas licencias le conceden, incluido el de obtener el código fuente de los
componentes bajo GPL o LGPL y el de reemplazarlos por versiones modificadas.

Contenido de esta carpeta:
  AVISOS_DE_TERCEROS.txt   este archivo
  FFmpeg\\                  licencia GPLv3, configuración de la compilación y dónde está su código fuente
  python\\                  textos de licencia de cada paquete Python incluido (carpeta por paquete)
  otros\\                   Python, Playwright, Chromium y FFmpeg de Playwright
"""


def _norm(nombre: str) -> str:
    return re.sub(r"[-_.]+", "-", nombre).lower()


def _modulos_incluidos(app_dist: Path, exe: Path) -> set:
    """Nombres de nivel superior que de verdad van en el build: los del PYZ del .exe y lo que hay en _internal."""
    nombres = set()
    try:
        from PyInstaller.archive.readers import CArchiveReader

        pyz = CArchiveReader(str(exe)).open_embedded_archive("PYZ.pyz")
        nombres |= {n.split(".")[0] for n in pyz.toc}
    except Exception as exc:  # sin PyInstaller o formato distinto: se queda con lo que hay en disco
        print(f"  (no pude leer el PYZ: {exc})")
    interno = app_dist / "_internal"
    if interno.is_dir():
        nombres |= {p.name.split(".")[0] for p in interno.iterdir()}
    return {n.lower() for n in nombres if n}


def _tops(dist) -> set:
    tops = set()
    try:
        texto = dist.read_text("top_level.txt")
        if texto:
            tops |= {t.strip() for t in texto.split() if t.strip()}
    except Exception:
        pass
    for f in dist.files or []:
        partes = f.parts
        if not partes or partes[0] == ".." or partes[0].endswith((".dist-info", ".egg-info", ".data")):
            continue
        tops.add(partes[0].split(".")[0])
    return {t.lower() for t in tops if t and not t.startswith("__")}


def _licencia(dist) -> str:
    md = dist.metadata
    nombre = _norm(md["Name"] or "")
    if nombre in NOTAS:
        return NOTAS[nombre]
    expr = (md.get("License-Expression") or "").strip()
    if expr:
        return expr
    lic = (md.get("License") or "").strip()
    if lic and len(lic) < 80 and "\n" not in lic:
        return lic
    clas = [c.split("::")[-1].strip() for c in (md.get_all("Classifier") or []) if c.startswith("License ::")]
    clas = [c for c in clas if c != "OSI Approved"]
    return "; ".join(clas) or "Ver archivos de licencia del paquete"


PREFIJOS_LICENCIA = ("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS", "THIRDPARTYNOTICES")

MIT = """MIT License

Copyright (c) {autor}

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to
permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of
the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""


def _archivos_licencia(dist) -> list:
    """LICENSE/NOTICE/COPYING del paquete: en su .dist-info o en su propia carpeta (hasta 2 niveles)."""
    out = []
    for f in dist.files or []:
        s = str(f).replace("\\", "/")
        base = f.name.upper()
        en_info = ".dist-info/" in s
        en_paquete = not en_info and len(f.parts) <= 3 and not s.startswith("..")
        if (en_info and "/licenses/" in s.lower()) or ((en_info or en_paquete) and base.startswith(PREFIJOS_LICENCIA)):
            ruta = Path(dist.locate_file(f))
            if ruta.is_file() and ruta.suffix.lower() not in (".py", ".pyc", ".pyd", ".dll"):
                out.append((f, ruta))
    return out


def _texto_apache() -> str:
    """Texto completo de Apache-2.0 tomado de un paquete instalado que lo trae (p. ej. requests)."""
    for dist in metadata.distributions():
        for _, ruta in _archivos_licencia(dist):
            t = ruta.read_text(encoding="utf-8", errors="replace")
            if "Apache License" in t and "TERMS AND CONDITIONS" in t and "Version 2.0" in t:
                return t
    return "Apache License, Version 2.0 — https://www.apache.org/licenses/LICENSE-2.0\n"


def _licencia_estandar(dist, carpeta: Path) -> bool:
    """Paquetes que no traen archivo de licencia: se escribe el texto estándar de la licencia que declaran."""
    lic = _licencia(dist).lower()
    autor = dist.metadata.get("Author") or re.sub(r"\s*<[^>]*>", "", dist.metadata.get("Author-email") or "").strip(" ,") \
        or "los autores de " + dist.metadata["Name"]
    nota = (f"Texto estándar de la licencia declarada por {dist.metadata['Name']} {dist.version} en sus metadatos "
            "(el paquete no incluye un archivo de licencia propio).\n\n")
    if "mit" in lic:
        texto = nota + MIT.format(autor=autor)
    elif "apache" in lic:
        texto = nota + f"Copyright {autor}\n\n" + _texto_apache()
    else:
        return False
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "LICENSE.txt").write_text(texto, encoding="utf-8")
    return True


def _paquetes_python(destino: Path, incluidos: set) -> list:
    filas, vistos = [], set()
    for dist in metadata.distributions():
        nombre = dist.metadata["Name"]
        if not nombre or _norm(nombre) in vistos or _norm(nombre) in SOLO_BUILD:
            continue
        if not (_tops(dist) & incluidos):
            continue
        vistos.add(_norm(nombre))
        carpeta = destino / f"{nombre}-{dist.version}"
        archivos = _archivos_licencia(dist)
        for rel, ruta in archivos:
            partes = [p for p in rel.parts if not p.endswith(".dist-info") and p != "licenses"]
            final = carpeta.joinpath(*partes) if partes else carpeta / rel.name
            final.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ruta, final)
        con_texto = bool(archivos) or _licencia_estandar(dist, carpeta)
        web = dist.metadata.get("Home-page") or next(
            (u.split(",", 1)[-1].strip() for u in (dist.metadata.get_all("Project-URL") or [])), "")
        filas.append((nombre, dist.version, _licencia(dist), web or f"https://pypi.org/project/{nombre}/", con_texto))
    return sorted(filas, key=lambda f: f[0].lower())


def _ffmpeg(destino: Path, ffmpeg_exe: Path) -> list:
    """Licencia y datos de la compilación de FFmpeg. La compilación de gyan.dev trae LICENSE y README.txt
    en la carpeta superior a bin\\."""
    destino.mkdir(parents=True, exist_ok=True)
    real = Path(ffmpeg_exe).resolve()
    paquete = real.parent.parent
    lineas = []
    for origen, nombre in ((paquete / "LICENSE", "COPYING.GPLv3.txt"), (paquete / "README.txt", "README-compilacion.txt")):
        if not origen.is_file():
            raise SystemExit(f"Falta {origen}: la compilación de FFmpeg debe traer su licencia (winget install Gyan.FFmpeg).")
        shutil.copy2(origen, destino / nombre)
    version = subprocess.run([str(real), "-hide_banner", "-version"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace").stdout
    (destino / "configuracion.txt").write_text(version, encoding="utf-8")
    readme = (paquete / "README.txt").read_text(encoding="utf-8", errors="replace")
    commit = re.search(r"Source Code:\s*(\S+)", readme)
    primera = version.splitlines()[0] if version else "ffmpeg"
    texto = f"""FFmpeg incluido en esta instalación
=====================================

Archivos: bin\\ffmpeg.exe y bin\\ffprobe.exe (dentro de la carpeta _internal).
Versión:  {primera}
Licencia: GNU General Public License, versión 3 (ver COPYING.GPLv3.txt).
          La compilación está configurada con --enable-gpl --enable-version3 (ver configuracion.txt).

Se distribuye SIN MODIFICACIONES, tal como la publica https://www.gyan.dev/ffmpeg/builds/. FFmpeg es un
programa independiente que esta aplicación ejecuta como proceso separado. Las condiciones de la aplicación
no se aplican a FFmpeg ni limitan los derechos que le da la GPLv3. Puede reemplazar ffmpeg.exe y
ffprobe.exe por otra compilación compatible.

Código fuente correspondiente (GPLv3, sección 6):
  - FFmpeg: {commit.group(1) if commit else "ver README-compilacion.txt"}
    Copia alojada junto a los instaladores: {FUENTE_FFMPEG}
    (y en los Assets de los releases de {REPO_PUBLICO}/releases).
  - Bibliotecas externas de la compilación: lista con versiones exactas en README-compilacion.txt.
  - Si algún enlace deja de estar disponible, solicítelo en {REPO_PUBLICO}/issues. Se entrega sin costo
    durante al menos tres años desde la última distribución de un instalador con esta compilación.
"""
    (destino / "LEEME.txt").write_text(texto, encoding="utf-8")
    lineas.append(("FFmpeg / ffprobe (compilación gyan.dev)", primera.replace("ffmpeg version ", "").split(" Copyright")[0],
                   "GPL-3.0 — ver FFmpeg\\", "https://ffmpeg.org"))
    return lineas


def _otros(destino: Path, interno: Path) -> list:
    destino.mkdir(parents=True, exist_ok=True)
    filas = []
    licencia_python = Path(sys.base_prefix) / "LICENSE.txt"
    if licencia_python.is_file():
        shutil.copy2(licencia_python, destino / "Python-LICENSE.txt")
    filas.append(("Python", sys.version.split()[0], "PSF-2.0 — ver otros\\Python-LICENSE.txt", "https://www.python.org"))
    driver = interno / "playwright" / "driver" / "package"
    for nombre in ("LICENSE", "NOTICE", "ThirdPartyNotices.txt"):
        if (driver / nombre).is_file():
            shutil.copy2(driver / nombre, destino / f"Playwright-{nombre}{'' if '.' in nombre else '.txt'}")
    filas.append(("Playwright (driver JavaScript) y Node.js", "", "Apache-2.0 (Playwright), MIT (Node.js) — ver otros\\Playwright-*",
                  "https://github.com/microsoft/playwright · https://nodejs.org"))
    navegadores = interno / "ms-playwright"
    for lic in navegadores.glob("chromium_headless_shell-*/*/LICENSE*"):
        shutil.copy2(lic, destino / "Chromium-headless-shell-LICENSE.txt")
    for lic in navegadores.glob("ffmpeg-*/COPYING*"):
        shutil.copy2(lic, destino / f"FFmpeg-de-Playwright-{lic.name}.txt")
    for carpeta in sorted(navegadores.glob("*")):
        if carpeta.name.startswith("chromium"):
            filas.append((f"Chromium ({carpeta.name})", "", "BSD-3-Clause y licencias de sus componentes; créditos en chrome://credits",
                          "https://www.chromium.org"))
        elif carpeta.name.startswith("ffmpeg"):
            filas.append((f"FFmpeg de Playwright ({carpeta.name})", "", "LGPL-2.1 — ver otros\\FFmpeg-de-Playwright-*",
                          "https://github.com/microsoft/playwright"))
    filas += [
        ("Modelo Silero VAD (silero_vad_v6.onnx)", "v6", "MIT, según el proyecto", "https://github.com/snakers4/silero-vad"),
        ("Modelos PP-OCR (detección, reconocimiento, clasificación)", "", "Apache-2.0, según el proyecto PaddleOCR",
         "https://github.com/PaddlePaddle/PaddleOCR"),
        ("Modelo Whisper (se descarga de Hugging Face al primer uso; no viene en el instalador)", "", "MIT",
         "https://github.com/openai/whisper"),
        ("Inno Setup (motor del instalador)", "", "Licencia de Inno Setup", "https://jrsoftware.org/files/is/license.txt"),
    ]
    return filas


def armar(app_dist: Path, exe: Path, ffmpeg_exe: Path, app: str, version: str) -> Path:
    destino = app_dist / "licencias"
    shutil.rmtree(destino, ignore_errors=True)
    destino.mkdir(parents=True)
    interno = app_dist / "_internal"
    binarios = _ffmpeg(destino / "FFmpeg", ffmpeg_exe) + _otros(destino / "otros", interno)
    paquetes = _paquetes_python(destino / "python", _modulos_incluidos(app_dist, exe))

    partes = [ENCABEZADO.format(app=app, version=version, fecha=date.today().isoformat()),
              "", "PROGRAMAS, NAVEGADOR Y MODELOS", "=" * 30, ""]
    for nombre, ver, lic, web in binarios:
        partes += [f"* {nombre}{' ' + ver if ver else ''}", f"    Licencia: {lic}", f"    {web}", ""]
    partes += ["", f"PAQUETES PYTHON INCLUIDOS ({len(paquetes)})", "=" * 30, ""]
    for nombre, ver, lic, web, con_archivos in paquetes:
        partes += [f"* {nombre} {ver}", f"    Licencia: {lic}",
                   f"    Texto: python\\{nombre}-{ver}\\" if con_archivos else "    Texto: ver el proyecto", f"    {web}", ""]
    partes += ["", "MARCAS", "=" * 30, "",
               "Instagram y Facebook son marcas de Meta Platforms, Inc.; TikTok, de ByteDance Ltd.; YouTube, Chrome y",
               "Google, de Google LLC; LinkedIn, de LinkedIn Corporation. Se mencionan solo para identificar los",
               "servicios con los que interactúa la aplicación, sin afiliación ni respaldo.", ""]
    (destino / "AVISOS_DE_TERCEROS.txt").write_text("\n".join(partes), encoding="utf-8-sig")
    print(f"  {len(paquetes)} paquetes Python, {len(binarios)} programas/modelos -> {destino}")
    return destino
