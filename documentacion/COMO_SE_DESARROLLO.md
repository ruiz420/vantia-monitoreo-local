# Cómo se desarrolló Vantia Monitoreo

## Origen y objetivo

Vantia nació para automatizar un trabajo de monitoreo de medios que se hacía a mano: revisar a diario las historias, posts y comentarios de muchas cuentas en redes sociales y pasarlos a un Excel con un formato fijo («Mention Data Export»), listo para cargar en una plataforma de monitoreo.

Desde el principio hubo cuatro requisitos:

- **Local y gratuita.** Todo corre en el equipo de quien la usa, sin servidores, suscripciones ni APIs de pago. La única llave externa es la API Key gratuita de YouTube.
- **Para personas no técnicas.** Se usa con botones, sin consola ni archivos de configuración, y con un asistente que explica los errores.
- **Fiel al formato de entrega.** Cada fila del Excel debe salir lista para cargar, sin retoques a mano.
- **Respetuosa con las cuentas.** Pausas al azar, lectura de perfiles públicos sin sesión cuando se puede, y detenerse sola si una red empieza a bloquear.

## Etapas

| Etapa | Fecha | Qué se construyó |
|---|---|---|
| 1.0 | agosto 2026 | Scrapers sueltos por red (comentarios de YouTube, TikTok, Instagram y Facebook; historias de Instagram) y una interfaz web local para lanzarlos. Excel en formato Mention Data Export y duplicado de historias entre Instagram y Facebook. |
| 1.x | septiembre 2026 | Posts por perfil y modo «Posts + Comentarios», LinkedIn y menciones desde una lista de URLs. El código del servidor se separó en el paquete `vantia/`. |
| 2.0 | octubre 2026 | **Tandas**: varios clientes en cola con un Excel por cliente, historial para no repetir capturas y publicaciones de comunidad de YouTube. Llegaron también el `Resource Id` estable y el asistente de soporte 100 % local (BM25, sin IA), y la transcripción de historias dejó la IA de visión externa (Ollama) por OCR y Whisper locales. |
| 2.1 | octubre–noviembre 2026 | **App de Windows** (`.exe` e instalador) en lugar de correr desde la carpeta con `.bat`. Cuentas conectadas desde la app, seguidores de quien comenta sin usar la cuenta, plantilla configurable del Excel, programación de tandas, módulo de videos y prensa con texto completo. En seguridad: sesiones y llaves cifradas con DPAPI y un servidor local que solo obedece a la propia app. |
| 2.1.9.5 | noviembre 2026 | Limpieza del código para publicarlo: sin datos de clientes ni cuentas, una sola versión del programa, sin código sin uso y con documentación para desarrolladores. |

## Decisiones técnicas y por qué

| Decisión | Motivo |
|---|---|
| **Python** | Tiene librerías maduras para todo lo que se necesitaba (navegador automatizado, OCR, transcripción, Excel) y permite empaquetar todo en un `.exe`. |
| **Playwright** con un navegador real | Instagram, Facebook, TikTok y LinkedIn no ofrecen API para monitorear cuentas de terceros. Con un navegador real, la propia red genera sus peticiones firmadas y el scraper solo **escucha las respuestas de red**, sin falsificar firmas. |
| **API oficial para YouTube** | YouTube sí tiene una API gratuita (Data API v3): es más estable y no arriesga ninguna cuenta. |
| **Servidor HTTP propio** (`http.server`) y **HTML/JS sin frameworks** | Cero dependencias extra, arranque inmediato y nada que compilar en la interfaz. |
| **Ventana con pywebview** (Edge WebView2) e ícono en la bandeja con pystray | Se siente como un programa de Windows, sin pedirle al usuario que abra el navegador. |
| **OCR local con RapidOCR** (modelos PaddleOCR sobre ONNX Runtime) | En pruebas con historias reales acertó mucho más que Tesseract y no necesita PaddlePaddle ni GPU. Tesseract quedó solo como respaldo. |
| **faster-whisper** (modelo `medium` por defecto) | Transcripción local y gratuita. En pruebas con videos reales, `medium` acertó mucho más que `base` con los nombres propios. |
| **Corrector de textos propio** (`title_cleaner.py`) con wordfreq y RapidFuzz | Un corrector ortográfico común cambiaba palabras correctas y nombres de marca por otras palabras reales. El propio solo corrige lo evidente y nunca toca enlaces, correos ni términos protegidos. |
| **Asistente sin IA** (BM25 en Python puro sobre `knowledge/soporte.md`) | Funciona sin internet ni suscripción, y cualquiera puede corregir las respuestas editando un Markdown. |
| **DPAPI de Windows** para sesiones y llaves | Cifrado del sistema operativo sin contraseñas extra: solo la misma cuenta de Windows, en el mismo equipo, puede leerlas. |
| **PyInstaller + Inno Setup** | Un instalador que trae Python, Chromium y FFmpeg y no pide permisos de administrador. El usuario no instala nada más. |

## Herramientas y librerías

### Lenguaje y entorno

| Herramienta | Versión usada | Uso |
|---|---|---|
| Python | 3.14 | Lenguaje de toda la app. Compatible desde 3.11. |
| Windows 10/11 | — | Plataforma objetivo, de desarrollo y de pruebas. |
| Git y GitHub | — | Control de versiones, publicación del código y releases con el instalador. |
| Visual Studio Code | — | Editor. |

### Librerías de la app (`requirements.txt`)

| Librería | Versión probada | Para qué |
|---|---|---|
| playwright | 1.63 | Navegador automatizado (Chromium y Firefox) para Instagram, Facebook, TikTok y LinkedIn. |
| requests | 2.34 | Peticiones HTTP. |
| truststore | 0.10 | Usa los certificados de Windows (redes con proxy o antivirus que inspecciona HTTPS). |
| pillow | 12.3 | Imágenes de historias y preparación para OCR. |
| rapidocr + onnxruntime | 3.10 / 1.31 | OCR principal del texto en imágenes y fotogramas. |
| pytesseract | 0.3 | OCR de respaldo; necesita Tesseract instalado (probado con 5.4). |
| faster-whisper (ctranslate2, PyAV) | 1.2 | Transcripción del audio de los videos. |
| openpyxl | 3.1 | Lectura y escritura de Excel. |
| google-api-python-client | 2.201 | YouTube Data API v3. |
| trafilatura | 2.4 | Texto, autor y fecha de notas de prensa y páginas web. |
| wordfreq | 3.1 | Frecuencia de palabras en español para el corrector de textos. |
| rapidfuzz | 3.14 | Comparación aproximada de palabras: recupera términos protegidos mal escritos por el OCR. |

### Herramientas externas

| Herramienta | Uso |
|---|---|
| FFmpeg 9.0 (compilación de gyan.dev, GPLv3) | Extraer el audio de los videos, cortar, convertir y comprimir. Va dentro del instalador. |
| yt-dlp | Descarga de videos en el módulo Videos. Se baja la primera vez que se usa y se puede actualizar desde la app. |
| Tesseract OCR 5 | Opcional, de respaldo del OCR. |

### Construcción y pruebas (`requirements-build.txt`)

| Herramienta | Versión | Uso |
|---|---|---|
| pytest | 9.1 | Pruebas automáticas: más de 500, sin internet ni cuentas. |
| PyInstaller | 6.22 | Empaqueta la app en `Vantia Monitoreo.exe`. |
| pywebview | 6.2 | Ventana propia de la app. |
| pystray | 0.19 | Ícono en la bandeja del sistema. |
| Inno Setup 6 | — | Crea el instalador `Setup.exe`. |
| ruff y vulture | — | Revisión de imports, variables y funciones sin uso durante la limpieza del código. |

## Cómo se trabajó

- **Pruebas con casos reales.** Cada error encontrado en una captura se reprodujo con datos de ejemplo en una prueba de `tests/` antes de corregirlo, y así no vuelve a aparecer. Las pruebas usan páginas y respuestas guardadas, nunca cuentas reales.
- **Medir antes de decidir.** El modelo de Whisper, el motor de OCR y los tiempos de pausa se eligieron comparando resultados sobre historias y videos reales.
- **Cambios pequeños y documentados.** Cada versión anota sus cambios en `CHANGELOG.md`, y cada decisión no obvia queda explicada en un comentario junto al código que la aplica.
- **El usuario primero.** Los mensajes de error dicen qué pasó y qué hacer, y el asistente reconoce los errores conocidos y lleva a su solución.
