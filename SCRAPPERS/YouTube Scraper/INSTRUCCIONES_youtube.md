# YouTube Comments Scraper — Instrucciones

## Por qué este es distinto al de Facebook/TikTok

YouTube tiene una **API oficial gratuita** (YouTube Data API v3) que permite
extraer comentarios de cualquier video público sin necesidad de sesión,
cookies, ni scraping. Es la vía recomendada y sin riesgo de bloqueo.

\---

## Paso 1 — Obtener tu API Key (gratis, 5 minutos)

1. Ve a https://console.cloud.google.com/
2. Inicia sesión con cualquier cuenta de Google autorizada para el equipo.
3. Crea un proyecto nuevo (botón arriba "Select a project" → "New Project")

   * Nombre: "Vantia YouTube Scraper" (o el que prefieras)
4. En el buscador superior, escribe "YouTube Data API v3" y selecciónala
5. Clic en **"Habilitar" / "Enable"**
6. Ve a "Credenciales" (menú izquierdo) → "Crear credenciales" → "Clave de API"
7. Copia la clave generada (algo como `AIzaSyD...`)

**Cuota gratuita:** 10,000 unidades/día. Cada consulta de comentarios consume
\~1 unidad por cada 100 comentarios — suficiente para varios videos diarios sin costo.

\---

## Paso 2 — Configurar el script

Abre `youtube\_comments\_scraper.py` y edita:

```python
API\_KEY = "AIzaSyD..."  # tu clave real

VIDEOS\_A\_EXTRAER = \[
    "https://www.youtube.com/watch?v=huu21U6gYrM",
    # agrega más URLs aquí
]
```

## Paso 3 — Instalar dependencia y correr

```
pip install google-api-python-client
python youtube\_comments\_scraper.py
```

\---

## Campos del CSV

|Campo|Descripción|
|-|-|
|video\_id|ID del video de YouTube|
|tipo|"comentario" o "respuesta"|
|comment\_id|ID único del comentario|
|comment\_url|Link directo al comentario|
|autor|Nombre del canal/usuario|
|perfil\_url|URL del canal del autor|
|texto|Contenido del comentario|
|fecha|Fecha de publicación (ISO 8601)|
|likes|Número de likes|
|respuestas\_count|Cantidad de respuestas a ese comentario|

\---

## Notas

* Si el video tiene comentarios deshabilitados, el script lo indica y continúa con el siguiente.
* Videos privados o eliminados no se pueden procesar (API oficial respeta privacidad).
* `ORDEN = "relevance"` trae los comentarios más relevantes primero; cambia a `"time"` para los más recientes.
