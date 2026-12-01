# Cambios

## 2.1.9.5 — 2026-11-30

Primera versión pública del código fuente, junto con su instalador.

**Captura**
- Historias de Instagram y Facebook con transcripción local: RapidOCR para el texto (Tesseract de respaldo si está instalado) y faster-whisper para el audio. Los videos de Facebook se bajan completos y con su audio.
- Posts y reels por perfil (Instagram y Facebook) y modo «Posts + Comentarios», que captura los posts de un rango de fechas y sus comentarios en un solo Excel.
- Comentarios por enlace en Instagram, Facebook (también reels, con respuestas), TikTok, LinkedIn y YouTube (videos y publicaciones de comunidad).
- Seguidores de quien comenta en Instagram, Facebook y TikTok, leídos del perfil público sin usar la cuenta del usuario. En YouTube, suscriptores por la API oficial. Botón para completar los seguidores de un Excel ya descargado.
- Menciones por URL: prensa, web y redes en una lista, con fecha real, texto completo de la nota, periodista y medio.
- Módulo Videos: descargar con yt-dlp, dividir y comprimir.

**Tandas**
- Varios clientes en cola (por tanda, prioridad o uno por uno), con un Excel por cliente y los adjuntos de las historias.
- Sin repetidos: cada cliente guarda un historial y las tandas siguientes omiten lo que ya salió.
- Programación de todas las tandas a una hora del día y resumen en TXT al terminar.
- Duplicado de historias entre Instagram y Facebook.

**Excel**
- Formato «Mention Data Export» (129 columnas). Tipo de fila `post`, `reel`, `share`, `stories` o `mention`, y `Resource Id` estable de 14 caracteres.
- Plantilla configurable: columnas, encabezado y formato de fecha.
- Corrector de títulos y textos que no inventa información, respeta los términos protegidos y no toca enlaces, correos ni @menciones.

**Seguridad y privacidad**
- Sesiones, cookies y llaves cifradas con DPAPI de Windows.
- El servidor local solo obedece a la propia app (token `X-Vantia-Token`, verificación de Host y Origin).
- El instalador no trae cuentas, cookies ni clientes: cada persona conecta las suyas.

**Instalación**
- Instalador para Windows (Inno Setup) que no pide permisos de administrador. Trae Python, Chromium, FFmpeg y los avisos de licencias de terceros (carpeta `licencias\` y menú Inicio → «Licencias de terceros»).
- Asistente de soporte 100 % local: responde dudas y explica el último error, sin IA ni internet.
