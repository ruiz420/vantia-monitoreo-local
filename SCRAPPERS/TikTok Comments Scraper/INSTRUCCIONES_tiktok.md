# TikTok Comments Scraper — Instrucciones

## Por qué este script es diferente al de Facebook

TikTok firma cada request a su API con tokens dinámicos (`X-Bogus`, `X-Gnarly`)
generados por JavaScript obfuscado en el navegador. Esos tokens cambian con
cada request y no se pueden replicar de forma confiable fuera del navegador.

**La solución:** este script abre un navegador real (Playwright), deja que el
propio TikTok genere las requests correctamente firmadas mientras navega
normalmente, y "escucha" las respuestas JSON que pasan por la red — sin
necesidad de falsificar ninguna firma.

**Ventaja extra:** no necesitas iniciar sesión. Los comentarios de videos
públicos son visibles sin login (`user_is_login: false` en las requests).

---

## Instalación (si no la tienes de la configuración de Facebook)

```
pip install playwright
python -m playwright install chromium
```

## Configurar y correr

1. Abre `tiktok_comments_scraper.py`
2. Edita `VIDEOS_A_EXTRAER` con las URLs de los videos:

```python
VIDEOS_A_EXTRAER = [
    "https://www.tiktok.com/@bancoaliado.oficial/video/7653129600041553168",
    "https://www.tiktok.com/@otra_pagina/video/OTRO_ID",
]
```

3. Corre:
```
python tiktok_comments_scraper.py
```

Se abrirá un navegador Chromium visible y empezará a cargar comentarios automáticamente.

---

## Si la carga automática se traba

El script intenta hacer scroll automático en el panel de comentarios, pero
TikTok cambia frecuentemente la estructura de su página. **Si ves que se
detiene sin avanzar:**

👉 Simplemente haz scroll manual con el mouse dentro del panel de comentarios
en el navegador que se abrió. El script sigue capturando todo en segundo plano
sin importar quién haga el scroll — tú o el código.

Esto es intencional: en vez de depender de selectores frágiles que TikTok
puede cambiar, el script "escucha" la red, así que cualquier scroll (manual
o automático) que dispare la carga de más comentarios será capturado igual.

---

## Campos del CSV

| Campo | Descripción |
|---|---|
| video_id | ID numérico del video |
| tipo | "comentario" o "respuesta" |
| comment_id | ID único del comentario (cid) |
| comment_url | Link directo al comentario (generado por TikTok mismo) |
| autor | Nombre visible del usuario |
| usuario | @usuario (handle) |
| perfil_url | URL del perfil del autor |
| texto | Contenido del comentario |
| fecha | Fecha de publicación (UTC) |
| likes | Número de likes (digg_count) |
| respuestas_count | Cantidad de respuestas a ese comentario |

---

## Notas importantes

- El script intenta cargar también las respuestas haciendo clic automático en
  "Ver X respuestas", pero esto depende de que encuentre el botón correcto —
  si no carga respuestas, puedes hacerlo manualmente mientras el script corre.
- Si TikTok muestra un modal pidiendo iniciar sesión, el script intenta
  cerrarlo automáticamente (tecla Escape + botones de cierre). Si persiste,
  cierralo manualmente con clic — no afecta la captura de comentarios públicos.
- Tiempo máximo por video: 90 segundos (ajustable en `TIEMPO_MAX_POR_VIDEO`).
