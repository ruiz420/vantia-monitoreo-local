# Guía de desarrollo

## 1. Preparar el entorno

Requisitos: Windows 10/11, Python 3.11 o superior (se desarrolla con 3.14), Git, Google Chrome y FFmpeg en el PATH.

```powershell
winget install Gyan.FFmpeg
git clone https://github.com/ruiz420/vantia-monitoreo-local.git
cd vantia-monitoreo-local
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-build.txt
.venv\Scripts\python.exe -m playwright install chromium
```

- `requirements.txt`: lo que necesita la app.
- `requirements-build.txt`: PyInstaller, pywebview, pystray y pytest.

Tesseract OCR es opcional. Si está instalado en `C:\Program Files\Tesseract-OCR`, el analizador de historias lo usa de respaldo cuando RapidOCR lee poco texto.

## 2. Ejecutar

```powershell
.venv\Scripts\python.exe vantia_app.py               # ventana propia, como el .exe
.venv\Scripts\python.exe vantia_app.py --navegador   # en el navegador
.venv\Scripts\python.exe visual_app.py               # solo el servidor (http://127.0.0.1:8765)
```

Desde el código, la configuración, las sesiones y los resultados quedan en `Configuracion/`, `Extracciones/` y `Registros/` dentro del proyecto, y Git los ignora. Para trabajar con datos en otro lugar:

```powershell
$env:VANTIA_DATA_DIR = "D:\vantia-datos"
$env:VANTIA_EXTRACCIONES_DIR = "D:\vantia-datos\Extracciones"
```

Para probar una captura real hay que conectar las cuentas desde la app, en Configuración → Cuentas conectadas. Para YouTube hace falta una API Key.

## 3. Pruebas

```powershell
.venv\Scripts\python.exe -m pytest -q                     # todo (≈1 minuto)
.venv\Scripts\python.exe -m pytest tests\test_soporte.py  # un archivo
```

- Las pruebas no usan internet ni cuentas: usan páginas y respuestas de ejemplo, carpetas temporales (`tmp_path`) y servidores locales.
- Algunas pruebas de video necesitan FFmpeg en el PATH.
- `test_scrapers_cargan.py` revisa que todos los scrapers carguen y que ningún archivo tenga texto dañado por codificación. Lee la lista de `git ls-files`, así que los archivos nuevos o borrados deben quedar en el índice (`git add`).
- Todo cambio debe venir con su prueba. Los datos de prueba usan nombres ficticios: nada de clientes ni cuentas reales.

## 4. Construir el `.exe` y el instalador

Hace falta además Inno Setup 6 (`winget install JRSoftware.InnoSetup`).

```powershell
.venv\Scripts\python.exe packaging\construir.py                   # .exe + instalador
.venv\Scripts\python.exe packaging\construir.py --sin-instalador  # solo la carpeta con el .exe
```

| Resultado | Ruta |
|---|---|
| App portable | `packaging\dist\Vantia Monitoreo\Vantia Monitoreo.exe` |
| Instalador | `packaging\salida\Vantia-Monitoreo-<versión>-Setup.exe` |

La versión sale de `version.json`. El instalador pesa unos 580 MB porque lleva Python, Chromium, FFmpeg y los modelos de OCR. El modelo de Whisper se descarga en la primera transcripción.

## 5. Publicar una versión

1. Sube la versión en `version.json` (`version`, `fecha`, `descripcion`) y anota los cambios en `CHANGELOG.md`.
2. Corre las pruebas y construye el instalador.
3. Calcula el SHA-256: `Get-FileHash packaging\salida\Vantia-Monitoreo-<versión>-Setup.exe -Algorithm SHA256`.
4. Crea el release `v<versión>` en GitHub con el instalador y los archivos de FFmpeg: licencia, configuración y código fuente. Actualiza en el `README.md` el enlace de descarga y el SHA-256.
5. Si cambia la compilación de FFmpeg, actualiza `licencias/FFmpeg/` y el código fuente que se adjunta al release, que la GPLv3 obliga a ofrecer.

## 6. Tareas comunes

### Agregar un scraper

1. Crea `SCRAPPERS/<Nombre> Scraper/<archivo>.py`. Los parámetros van como variables globales en mayúsculas (`URLS`, `OUTPUT_DIR`, `FECHA_INICIO`, …) y el punto de entrada es `main()`, que puede ser `async`. El resultado es un CSV crudo en `OUTPUT_DIR`.
2. Regístralo en `SCRAPERS` de `vantia/jobs.py` con su etiqueta, su ruta y su carpeta de salida.
3. En `execute_selected_scraper()`, asigna sus variables desde el `payload` y la configuración, y córrelo.
4. Si sus columnas difieren, ajusta el mapeo en `vantia/exporters.py: map_to_mention_export()`.
5. Agrega la opción en la interfaz (`vantia/web/static/index.html` y `app.js`).
6. Escribe la prueba con datos de ejemplo. `PyInstaller` lo incluye solo, porque `vantia.spec` recorre todas las carpetas de `SCRAPPERS/`.

### Agregar una respuesta al asistente

Edita `knowledge/soporte.md` y agrega un bloque nuevo:

```markdown
### id_corto
Título: …
Preguntas: pregunta 1 | pregunta 2
Palabras: palabra1, palabra2
Responde:
Texto de la respuesta.
```

Si un error conocido debe llevar a esa respuesta, agrega su patrón en `vantia/soporte/diagnostico.py`.

### Agregar un ajuste en Configuración

1. Agrega el campo en `vantia/web/static/index.html` y léelo y guárdalo en `app.js` (botón `saveConfigBtn` y función `loadConfigStatus`).
2. En `vantia/config.py`, normalízalo en `save_config()` y muéstralo en `public_config_status()`. Si es secreto, agrégalo a la lista de secretos para que se guarde cifrado.
3. Agrega el valor por defecto en `Configuracion/config_local.template.json`.

## 7. Convenciones

- Código, comentarios y textos de la interfaz en **español**.
- Los mensajes de error se escriben para quien usa la app: qué pasó y qué hacer, sin jerga.
- No se escriben sesiones ni llaves en texto plano: siempre pasan por `_sistema/boveda.py`.
- Hay archivos con fin de línea CRLF y otros con LF. Respeta el que ya tiene cada archivo.
- Nunca subir `Configuracion/`, `Extracciones/`, `Registros/`, `WebView/`, cookies, `state.json`, perfiles de navegador ni instaladores. El `.gitignore` ya los excluye.

## 8. Problemas frecuentes al desarrollar

| Síntoma | Causa y solución |
|---|---|
| `playwright._impl._errors.Error: Executable doesn't exist` | Falta el navegador: `.venv\Scripts\python.exe -m playwright install chromium`. |
| Las historias con video no transcriben | FFmpeg no está en el PATH, o falta descargar el modelo de Whisper (requiere internet la primera vez). |
| «No encontré Inno Setup 6 (ISCC.exe)» al construir | Instala Inno Setup 6. Mientras tanto, la app portable sí queda en `packaging\dist`. |
| Una red deja de capturar | Las redes cambian su página con frecuencia. Reconecta la cuenta y revisa el registro del trabajo en la app. Luego ajusta los selectores o la lectura de red del scraper. |
| «Instagram/Facebook redirigió a login» | La sesión venció: Configuración → Cuentas conectadas → Conectar. |
