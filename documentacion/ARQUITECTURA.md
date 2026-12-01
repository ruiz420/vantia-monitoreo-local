# Arquitectura de Vantia Monitoreo

Vantia es una aplicación de escritorio para Windows escrita en Python. Por dentro es un **servidor HTTP local** con una **interfaz web**, y los dos corren en el equipo del usuario. Cada captura la hace un **scraper** independiente, y un **exportador** convierte su resultado en un Excel con formato fijo.

```
┌──────────────────────────── Vantia Monitoreo.exe (vantia_app.py) ────────────────────────────┐
│  Ventana pywebview + ícono en la bandeja + instancia única                                   │
│                                                                                              │
│  Interfaz web (vantia/web/static)  ──HTTP + X-Vantia-Token──►  visual_app.py (127.0.0.1:8765)│
│                                                                  │                           │
│                         ┌────────────────────────────────────────┼───────────────┐           │
│                         ▼                                        ▼               ▼           │
│                vantia/jobs.py                         vantia/tandas/      vantia/soporte/    │
│      (cola de trabajos, registro SCRAPERS)          (varios clientes)     (asistente local)  │
│                         │                                        │                           │
│                         ▼                                        │                           │
│        SCRAPPERS/<red>/<scraper>.py  ◄───────────────────────────┘                           │
│        (Playwright, API oficial de YouTube, OCR, Whisper)                                    │
│                         │  CSV crudo + adjuntos                                              │
│                         ▼                                                                    │
│        vantia/exporters.py + title_cleaner.py  ──►  Excel «Mention Data Export»              │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```

## 1. Puntos de entrada

| Archivo | Qué hace |
|---|---|
| `vantia_app.py` | Entrada del `.exe`. Se asegura de que haya una sola instancia abierta (mutex `VantiaMonitoreoUnicaInstancia`) y levanta el servidor. Muestra la interfaz en una ventana propia (pywebview con Edge WebView2) y pone un ícono en la bandeja con Abrir, Abrir en el navegador, Carpeta de resultados y Salir. Si cierras la ventana durante una captura, la app sigue en la bandeja. Con `--navegador` usa el navegador en vez de la ventana. |
| `visual_app.py` | Servidor HTTP (`http.server`, sin frameworks). Atiende el primer puerto libre entre 8765 y 8774, sirve `index.html` y `/static/`, y atiende la API `/api/*`. |

## 2. La API local

Todas las rutas `/api/*` exigen la cabecera `X-Vantia-Token`. El servidor genera ese valor al arrancar y lo inserta en la página como `<meta name="vantia-token">` (`vantia/seguridad_local.py`). También rechaza peticiones con otro `Origin` o `Host`. Así, una página web abierta en el navegador no puede darle órdenes a la app.

| Método | Ruta | Para qué |
|---|---|---|
| GET | `/api/config` | Estado de la configuración (sin mostrar secretos). |
| POST | `/api/config` | Guardar configuración y llaves. |
| GET | `/api/cuentas` | Estado de las cuentas conectadas. |
| POST | `/api/cuentas/conectar`, `/api/cuentas/listo` | Abrir el navegador para iniciar sesión en una red y guardar esa sesión. |
| GET/POST | `/api/profiles`, `/api/profiles/delete` | Clientes configurados. |
| POST | `/api/run` | Lanzar una captura (comentarios, posts, historias, menciones, Posts + Comentarios). Devuelve un `job_id`. |
| GET | `/api/job?id=` | Estado de un trabajo: avance, registro, tiempo y archivo resultante. |
| POST | `/api/tanda/plan`, `/api/tanda/stop`, `/api/tanda/abrir_carpeta` | Ver el plan, detener una tanda y abrir su carpeta. Una tanda se lanza con `/api/run`. |
| GET/POST | `/api/programacion` | Programar todas las tandas a una hora. |
| POST | `/api/duplicate_stories`; GET `/api/story_exports`, `/api/story_duplicates` | Duplicar historias de Instagram en Facebook y al revés. |
| POST | `/api/completar_seguidores` | Completar los seguidores de un Excel ya descargado. |
| GET/POST | `/api/plantilla_excel` | Plantilla configurable del Excel. |
| GET | `/api/results`, `/api/preview`, `/download` | Listar, previsualizar y descargar resultados. |
| POST | `/api/support_chat` | Preguntar al asistente local. |
| GET/POST | `/api/videos`, `/api/videos/abrir_carpeta` | Módulo Videos: descargar con yt-dlp, dividir y comprimir. |

## 3. Trabajos y scrapers (`vantia/jobs.py`)

- Cada captura es un **job** en memoria (`crear_job`, `jobs`, `jobs_lock`) que corre en un hilo aparte. `job_snapshot()` calcula el tiempo transcurrido desde el servidor, así que refrescar la página no lo reinicia.
- `SCRAPERS` es el registro de scrapers: por plataforma guarda la etiqueta, la ruta del `.py` en `SCRAPPERS/` y la carpeta de salida.
- `execute_selected_scraper()` carga el scraper como módulo con `vantia.config.load_module()` y le asigna sus parámetros como variables globales (URLs, fechas, usuario, rutas de sesión, modelo de Whisper, etc.). Después corre su `main()`, directo o con `asyncio.run()`, y pasa el CSV crudo al exportador.
- `run_posts_then_comments()` encadena dos capturas: primero los posts de un perfil en un rango de fechas y luego los comentarios de esos posts. Todo sale en un solo Excel.
- En la app empaquetada, los scrapers no existen como `.py` sueltos: van compilados dentro del `.exe`, y `load_module()` los encuentra por su nombre de módulo (ver `packaging/vantia.spec`).

### Scrapers (`SCRAPPERS/`)

| Carpeta | Captura | Cómo |
|---|---|---|
| `Instagram Stories Scraper/instagram_stories_analyzer.py` | Historias de Instagram + transcripción | Playwright con sesión. OCR con RapidOCR (Tesseract de respaldo si está instalado) y audio con faster-whisper. |
| `Facebook Stories Scraper/facebook_stories_scraper.py` | Historias de Facebook | Playwright con sesión. Reutiliza el analizador de Instagram para transcribir. |
| `Instagram Posts Scraper/instagram_posts_scraper.py` | Posts y reels por perfil | API interna de Instagram con las cookies de la sesión. |
| `Instagram Comments Scraper/instagram_comments_scraper_2.py` | Comentarios por enlace | Playwright: escucha las respuestas de red del propio Instagram. |
| `Facebook Comments Scraper/facebook_posts_scraper.py` | Posts y reels por página | Playwright con sesión. |
| `Facebook Comments Scraper/facebook_comments_scraper.py` | Comentarios por enlace | Playwright: lee la red y, si falla, lo que se ve en pantalla. |
| `TikTok Comments Scraper/tiktok_comments_scraper_v2.py` | Comentarios por enlace | Playwright: escucha las respuestas que TikTok firma en el navegador. |
| `LinkedIn Comments Scraper/linkedin_comments_scraper.py` | Comentarios por enlace | Playwright con sesión. Contactos opcionales con Apify. |
| `YouTube Scraper/youtube_comments_scraper.py` | Comentarios de videos | YouTube Data API v3 (oficial, con API Key). |
| `URL List Scraper/url_list_scraper.py` | Menciones desde una lista de enlaces | trafilatura para notas de prensa y web. |

Los scrapers comparten utilidades de `_sistema/`:

- `browser_session.py`: sesión del navegador.
- `boveda.py`: cifrado DPAPI.
- `formato_numeros.py`: convierte «807 mil» y «1,2 M» en números.
- `resource_id.py`: identificador estable de cada nota.
- `texto_notas.py`: texto completo, periodista y medio de una nota de prensa.

### Seguidores de quien comenta

`vantia/seguidores_publicos.py` abre el perfil público de cada comentarista en un navegador aparte, **sin la sesión del usuario**, y lee sus seguidores. Guarda lo leído durante 7 días en `Configuracion/Sesiones/seguidores_comentaristas.json`. Si la red pide iniciar sesión varias veces seguidas, se detiene. En YouTube los suscriptores se leen con la API oficial.

## 4. Exportación (`vantia/exporters.py`)

- `map_to_mention_export()` convierte cada fila del CSV crudo al esquema «Mention Data Export» de 129 columnas: el encabezado del informe en las filas 1 a 8, las cabeceras en la fila 9 y los datos desde la fila 10.
- `vantia/tipos_entrada.py` decide el `Thread Entry Type` de cada fila: `post`, `reel`, `share` (comentario), `stories` o `mention`.
- `apply_profile_meta_to_export_row()` completa los datos del cliente: Query Id, Query Name, Project Id y seguidores de respaldo.
- `title_cleaner.py` corrige Title, Snippet y Full Text sin inventar nada: espacios, ruido de OCR, letras repetidas, palabras pegadas y tildes evidentes. Respeta los «términos protegidos» del cliente y nunca toca enlaces, correos ni @menciones.
- `vantia/plantilla_excel.py` permite cambiar columnas, encabezado y formato de fecha desde Configuración. Sin plantilla se usa el estándar.
- Cada nota recibe un `Resource Id` estable de 14 caracteres (`_sistema/resource_id.py`).

## 5. Tandas (`vantia/tandas/`)

Una tanda captura varios clientes seguidos y deja **un Excel por cliente**.

| Módulo | Responsabilidad |
|---|---|
| `ejecutor.py` | Arma los pasos de cada cliente (`construir_pasos`): historias de IG y FB, luego YouTube, TikTok y LinkedIn. Los ejecuta en orden (`run_tanda`); si un paso falla, la tanda sigue con el siguiente. |
| `excel_cliente.py` | Excel único del cliente: historias y posts con sus comentarios. Los posts con comentarios van resaltados. |
| `historial.py` | Huella de lo ya capturado por cliente, para no repetirlo en la tanda siguiente. |
| `referencias.py`, `tiktok_nuevos.py`, `youtube_nuevos.py`, `youtube_comunidad.py` | Buscan publicaciones nuevas desde la última capturada. |
| `publicaciones.py` | Fila de «publicación» para los posts que el usuario pega a mano. |
| `resumen.py` | TXT al final de la tanda con lo que hay que subir, cliente por cliente. |

`vantia/programacion.py` corre todas las tandas, una tras otra, a una hora del día. `vantia/stories/duplication.py` copia las historias de una red a la otra, con las columnas propias de la red destino.

## 6. Asistente de soporte (`vantia/soporte/`)

Funciona sin IA ni internet.

- `base.py` lee `knowledge/soporte.md`, donde cada bloque `### id` es una respuesta.
- `buscador.py` es un buscador BM25 en español, en Python puro.
- `chat.py` arma la respuesta con acciones y temas relacionados.
- `diagnostico.py` reconoce los errores conocidos del último trabajo y apunta a su guía.

Para agregar o corregir respuestas basta con editar `knowledge/soporte.md`.

## 7. Datos, configuración y seguridad

| Qué | Desde el código | App instalada |
|---|---|---|
| Configuración, llaves, clientes y sesiones | `Configuracion/` en la raíz del proyecto | `%APPDATA%\Vantia\Configuracion` |
| Resultados | `Extracciones/` en la raíz | `Documentos\Vantia\Extracciones` |
| Registros | `Registros/` | `%APPDATA%\Vantia\Registros` |

- `VANTIA_DATA_DIR` y `VANTIA_EXTRACCIONES_DIR` cambian esas rutas.
- `vantia/config.py: ensure_config_files()` crea `config_local.json` desde `Configuracion/config_local.template.json` la primera vez.
- Sesiones (`state.json`), cookies y llaves se guardan **cifradas con DPAPI** (`_sistema/boveda.py`): solo las abre la misma cuenta de Windows en el mismo equipo. En `config_local.json` las llaves quedan vacías y el valor real va cifrado en el bloque `_secretos`.
- `vantia/cuentas.py` conecta las cuentas: abre un navegador para que el usuario inicie sesión y guarda la sesión cifrada.
- El instalador **nunca** lleva cuentas, cookies ni clientes.

## 8. Empaquetado (`packaging/`)

`packaging/construir.py` hace todo el proceso:

1. Icono y datos de versión, tomados de `version.json`.
2. PyInstaller (`vantia.spec`): el `.exe` en modo carpeta. Los scrapers y `_sistema/` van como módulos compilados, junto con los datos de `wordfreq`, `rapidocr`, `faster_whisper`, `googleapiclient` y `trafilatura`.
3. Copia el Chromium de Playwright y FFmpeg (`ffmpeg.exe` y `ffprobe.exe`).
4. `licencias.py` arma la carpeta `licencias\` con los avisos de todas las dependencias, FFmpeg incluido (GPLv3).
5. Inno Setup (`vantia.iss`) crea `packaging\salida\Vantia-Monitoreo-<versión>-Setup.exe`. Instala por usuario, sin permisos de administrador.
