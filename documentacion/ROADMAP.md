# Ideas y mejoras pendientes

## Funciones

- **Historias + publicaciones de las últimas 24 horas.** Al capturar las historias de una cuenta, revisar también sus posts, reels y videos de las últimas 24 horas y capturar sus comentarios. La salida iría separada: historias, publicaciones encontradas y comentarios. Puede apoyarse en `vantia/jobs.run_posts_then_comments()`, el modo «Posts + Comentarios», con una ventana de 24 horas en hora de Colombia.

## Código

- **Dividir los scrapers más grandes.** `instagram_stories_analyzer.py` (unas 3.200 líneas), `facebook_comments_scraper.py` (unas 1.770) y `tiktok_comments_scraper_v2.py` (unas 1.500) mezclan captura, OCR, transcripción y exportación. Conviene separarlos en módulos.
- **Unificar el código repetido entre scrapers.** `cookies_para_playwright` y la configuración de sesión están copiados en varios scrapers de Facebook; podrían vivir en `_sistema/browser_session.py`.
- **Instagram Posts sin tokens.** El scraper de posts de Instagram depende de las cookies y tokens de la sesión (`fb_dtsg`, `lsd`, `csrftoken`). «Conectar» los llena solo y, si falla, se pegan a mano en Configuración. Leerlos directamente de la sesión guardada quitaría ese paso.
