<div align="center">

<img src="assets/vantia_icono_512.png" alt="Vantia" width="130" />

# Vantia Monitoreo

**Captura y exporta datos de redes sociales y prensa (historias, posts, reels, comentarios y menciones, con los seguidores de quien comenta) desde una sola app local para Windows.**

![Versión](https://img.shields.io/badge/versión-2.1.9.5-1f6feb)
![Windows](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4?logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![Local](https://img.shields.io/badge/100%25-local-success)

### [⬇️ Descargar Vantia Monitoreo 2.1.9.5 para Windows (.exe, 580 MB)](https://github.com/ruiz420/vantia-monitoreo-local/releases/download/v2.1.9.5/Vantia-Monitoreo-2.1.9.5-Setup.exe)

<sub>La descarga empieza sola; es un archivo grande y puede tardar unos minutos. Si no arranca, entra a la [página de la versión](https://github.com/ruiz420/vantia-monitoreo-local/releases/tag/v2.1.9.5) y pulsa `Vantia-Monitoreo-2.1.9.5-Setup.exe` en **Assets**.</sub>

</div>

---

## Para usar la app

1. Descarga el instalador con el botón de arriba y ábrelo. Se instala para tu usuario, sin permisos de administrador. El instalador no está firmado, así que Windows puede mostrar «Windows protegió su PC»: pulsa **Más información → Ejecutar de todas formas**.
2. Abre **Vantia Monitoreo** desde el menú Inicio.
3. Ve a **Configuración → Cuentas conectadas** y pulsa **Conectar** en cada red. Inicias sesión como siempre y la app guarda la sesión sola. Para YouTube, pega tu API Key, que es gratis.
4. Crea tus clientes en **Configuración → Clientes configurados**. Luego usa **Tandas** para el trabajo diario, o **Historias**, **Posts**, **Comentarios** y **Menciones por URL** para capturas sueltas.

El instalador **no trae cuentas, cookies ni clientes de nadie**: cada persona conecta las suyas. Tus datos quedan en `%APPDATA%\Vantia` y tus capturas en `Documentos\Vantia\Extracciones`. Actualizar o desinstalar nunca los borra.

Si algo falla, abre el **Asistente** dentro de la app: responde dudas y explica el último error. Funciona sin internet y no necesita suscripción.

**Requisitos:** Windows 10 u 11 de 64 bits, unos 2 GB libres y Google Chrome. Python y FFmpeg ya vienen dentro del instalador. La primera captura de historias con video descarga el modelo de transcripción, que pesa cerca de 1,5 GB.

### Qué captura

| Red | Historias | Posts por perfil | Comentarios por enlace | Seguidores de quien comenta | Menciones por URL |
|---|:---:|:---:|:---:|:---:|:---:|
| Instagram | ✅ | ✅ | ✅ | ✅ | ✅ |
| Facebook | ✅ | ✅ | ✅ | ⚠️ solo perfiles que la muestran sin sesión | ✅ |
| YouTube | — | — | ✅ (videos y comunidad) | ✅ suscriptores (API oficial) | ✅ |
| TikTok | — | — | ✅ | ✅ | — |
| LinkedIn | — | — | ✅ | — | — |
| Notas de prensa y web | — | — | — | — | ✅ texto completo |

Todo se entrega en un Excel «Mention Data Export» con 129 columnas: cabeceras en la fila 9 y datos desde la fila 10. Una tanda deja un Excel por cliente con todas sus redes, más los adjuntos de las historias. Las historias se transcriben dentro de tu equipo: el texto de imagen y video con RapidOCR y el audio con faster-whisper.

### Verificar la descarga

SHA-256 de `Vantia-Monitoreo-2.1.9.5-Setup.exe`:

```
58a19599189d6c9acf823a02f13c3e6c07ac784f8d941a1d60cce8a1f9eb4502
```

En PowerShell: `Get-FileHash .\Vantia-Monitoreo-2.1.9.5-Setup.exe -Algorithm SHA256`

---

## Para desarrolladores

### Estructura

| Carpeta / archivo | Qué contiene |
|---|---|
| `vantia_app.py` | Punto de entrada del `.exe`: ventana propia (pywebview), ícono en la bandeja e instancia única. |
| `visual_app.py` | Servidor HTTP local: rutas `/api/*` y archivos estáticos. |
| `vantia/` | Lógica de la app: `config.py` (rutas, configuración, clientes), `jobs.py` (cola de capturas y registro `SCRAPERS`), `exporters.py` (CSV crudo → Excel estándar), `tandas/`, `stories/`, `soporte/` (asistente), `cuentas.py` (conectar y verificar cuentas), `seguridad_local.py` (token `X-Vantia-Token` de la API local), `web/static/` (interfaz). |
| `SCRAPPERS/` | Un scraper por red y tipo de captura. `vantia/jobs.py` los carga como módulos. |
| `_sistema/` | Utilidades que comparten los scrapers: `browser_session.py`, `boveda.py` (cifrado DPAPI), `formato_numeros.py`, `resource_id.py` y `texto_notas.py`. |
| `title_cleaner.py` | Corrector de títulos y textos: espacios, ruido de OCR, tildes y términos protegidos del cliente. |
| `knowledge/soporte.md` | Respuestas del asistente. Se edita a mano. |
| `packaging/` | Construcción del `.exe` (PyInstaller, `vantia.spec`) y del instalador (Inno Setup, `vantia.iss`). `licencias.py` arma los avisos de terceros. |
| `licencias/FFmpeg/` | Licencia GPLv3 de FFmpeg y cómo obtener su código fuente. |
| `tests/` | Pruebas con pytest. No necesitan internet ni cuentas. |
| `documentacion/` | Guía de uso, arquitectura, guía de desarrollo, cómo se desarrolló e ideas pendientes. |

### Documentación

| Documento | Para quién |
|---|---|
| [Guía de uso](documentacion/GUIA_DE_USO.md) | Quien usa la app: tandas, cada tipo de captura, campos del Excel y errores comunes. |
| [Arquitectura](documentacion/ARQUITECTURA.md) | Desarrolladores: cómo está armada la app, la API local, los scrapers, la exportación, los datos y la seguridad. |
| [Guía de desarrollo](documentacion/DESARROLLO.md) | Desarrolladores: entorno, pruebas, construir el instalador, publicar una versión y tareas comunes. |
| [Cómo se desarrolló](documentacion/COMO_SE_DESARROLLO.md) | Historia del proyecto, decisiones técnicas y herramientas y librerías usadas. |
| [Ideas y mejoras pendientes](documentacion/ROADMAP.md) | Lo que falta o conviene mejorar. |
| [Cambios](CHANGELOG.md) | Qué trae cada versión. |

### Preparar el entorno (Windows 10/11)

Requisitos: Python 3.11 o superior (se desarrolla con 3.14), Google Chrome y FFmpeg en el PATH (`winget install Gyan.FFmpeg`).

```powershell
git clone https://github.com/ruiz420/vantia-monitoreo-local.git
cd vantia-monitoreo-local
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-build.txt
.venv\Scripts\python.exe -m playwright install chromium
```

### Ejecutar desde el código

```powershell
.venv\Scripts\python.exe vantia_app.py
```

Ese comando abre la app en su ventana. `visual_app.py` solo levanta el servidor en `http://127.0.0.1:8765`, o en el primer puerto libre hasta el 8774. Desde el código, los datos quedan en `Configuracion/` y `Extracciones/` dentro del proyecto; ambas carpetas están en `.gitignore`. Para cambiar esas rutas se usan las variables `VANTIA_DATA_DIR` y `VANTIA_EXTRACCIONES_DIR`.

### Pruebas

```powershell
.venv\Scripts\python.exe -m pytest -q
```

### Construir el `.exe` y el instalador

Hace falta además Inno Setup 6 (`winget install JRSoftware.InnoSetup`).

```powershell
.venv\Scripts\python.exe packaging\construir.py
```

Resultado: `packaging\salida\Vantia-Monitoreo-<versión>-Setup.exe`. La versión se toma de `version.json`. El instalador nunca lleva clientes, cuentas ni sesiones.

### Reglas del proyecto

- **Nunca** subir `Configuracion/`, `Extracciones/`, cookies, `state.json`, perfiles de navegador ni instaladores. El `.gitignore` ya los excluye: no forzar `git add -f`.
- Las sesiones y llaves se guardan cifradas con DPAPI (`_sistema/boveda.py`): solo las abre la misma cuenta de Windows.
- Los datos de prueba usan nombres de ejemplo. No poner datos reales de clientes ni cuentas en el código ni en las pruebas.

---

## Uso responsable

Úsala solo con información pública, respetando los términos de cada plataforma y la normativa de protección de datos que te aplique. Usa cuentas de monitoreo, no personales: las redes pueden restringir las cuentas que navegan de forma automática.

## Licencias de terceros

El instalador incluye componentes de terceros con sus propias licencias: Python, Playwright y Chromium, FFmpeg, faster-whisper, RapidOCR, OpenCV, trafilatura y openpyxl, entre otros. Sus avisos quedan en la carpeta `licencias\` de la instalación y en el menú Inicio → «Licencias de terceros». Nada en Vantia limita los derechos que esas licencias te conceden.

**FFmpeg** (`ffmpeg.exe` y `ffprobe.exe`, compilación `9.0-full_build` de [gyan.dev](https://www.gyan.dev/ffmpeg/builds/), sin modificaciones) se distribuye bajo la **GNU GPL v3**. En [`licencias/FFmpeg/`](licencias/FFmpeg/) están el texto de la licencia, la configuración exacta de la compilación y cómo obtener el código fuente, que también está en los *Assets* del release.
