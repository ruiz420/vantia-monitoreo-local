# Guía de uso de Vantia Monitoreo

## Qué hace el programa

Vantia es una aplicación local para Windows que captura y exporta contenido de redes sociales y prensa. Se abre desde el menú Inicio, en su propia ventana; también puede verse en el navegador con el ícono junto al reloj → «Abrir en el navegador».

Módulos actuales:

- Configuración: cuentas conectadas (Instagram, Facebook, TikTok y LinkedIn), API Key de YouTube, clientes, plantilla del Excel y ajustes.
- Tandas: varios clientes en una sola corrida, con un Excel por cliente.
- Comentarios: captura comentarios de YouTube, TikTok, Instagram, Facebook y LinkedIn.
- Posts: captura publicaciones y reels por perfil de Instagram o Facebook. Incluye el modo
  "Posts + Comentarios", que además captura automáticamente los comentarios de esos mismos posts.
- Historias: descarga historias de Instagram/Facebook y genera análisis temático.
- Menciones por URL: genera el Excel de menciones a partir de enlaces sueltos (notas de prensa,
  publicaciones, cualquier página web), sin necesidad de buscar por perfil.

Mientras una extracción corre, el panel "Estado de la extracción" muestra el tiempo transcurrido
(`Tiempo: 00:04:32`); al terminar (incluso si falla) muestra la duración total (`Duración:
00:08:41`). Ese tiempo lo calcula el servidor, no el navegador, así que refrescar la página no lo
reinicia ni lo pierde.

## Tandas: varios clientes en una sola corrida

Menú **Tandas**. Sirve para el trabajo diario con muchos clientes sin lanzar cada flujo a mano.

1. Elige la tanda arriba (**Tanda 1**, **Tanda 2**…, «Sin tanda» o «Todas»). La tanda de cada cliente se asigna en Configuración → Clientes → «Tanda del cliente»; cada cliente va en una sola.
2. Cada cliente aparece cerrado, con un resumen de lo que se capturará (por ejemplo «IG · FB»). Haz clic en su nombre para desplegarlo y elegir sus redes; si le desmarcas todas, queda fuera de la tanda («No se captura»):
   - **Historias de Instagram y de Facebook.** Si marcas «Duplicar las historias en la red contraria», se captura solo una red y sus filas se copian a la otra con el mismo formato.
   - **YouTube, TikTok y LinkedIn:** solo aparecen las que el cliente tiene activadas en Configuración. Pega los enlaces de los posts (uno por línea): se captura cada post y sus comentarios. YouTube acepta videos, Shorts y publicaciones de comunidad (`youtube.com/post/...`).
3. **Ver plan** muestra los pasos y avisa cuáles no se pueden ejecutar (por ejemplo, falta una sesión).
4. **Iniciar tanda.** Cada cliente corre en orden: historias de Instagram, historias de Facebook, YouTube, TikTok y LinkedIn. Si un paso falla, la tanda sigue con el siguiente. **Detener** termina el paso en curso y no inicia los demás.

Resultado, por cliente:

```
Extracciones/Tandas/<fecha y hora>/<cliente>/
   ├─ <Cliente> - tanda <fecha>.xlsx   (todas las redes en un solo Excel)
   └─ Adjuntos historias/
```

En el Excel, cada post que tiene comentarios queda resaltado (alternando dos colores) y sus comentarios debajo, sin color. Las historias no se colorean. Si el Excel está abierto en Excel mientras corre la tanda, se guarda un archivo alterno `(2)` sin perder datos.

Notas: la fecha de las publicaciones de comunidad de YouTube es aproximada (YouTube solo muestra «hace 2 meses»); el texto del post de TikTok no es público, por lo que su fila lleva autor, fecha y un título genérico; LinkedIn exige sesión.

## Cómo capturar comentarios

1. Abrir «Vantia Monitoreo» desde el menú Inicio.
2. Entrar a la sección `Comentarios`.
3. Seleccionar plataforma.
4. Pegar una URL por línea.
5. Ejecutar extracción.

El Excel final usa:

- `Thread Entry Type = share`

Esto indica que cada fila corresponde a una interacción/comentario asociado a una publicación.

### LinkedIn

LinkedIn exige sesión iniciada para ver comentarios. A diferencia de Instagram/Facebook, se
recomienda usar una cuenta **secundaria o desechable**, no la cuenta personal: LinkedIn detecta
navegación automatizada con más facilidad y puede restringir temporalmente la cuenta usada.

Dos formas de dar acceso, desde `Configuración`:

1. `Conectar` en LinkedIn (Cuentas conectadas): abre un navegador para iniciar sesión, igual que
   Instagram/Facebook.
2. Cookie `li_at`: alternativa más rápida, sin abrir navegador. Se obtiene ya logueado en
   linkedin.com → F12 → pestaña Application/Almacenamiento → Cookies → `www.linkedin.com` → `li_at`.
   Si se pega esta cookie, tiene prioridad sobre la sesión guardada — útil para renovar acceso sin
   volver a iniciar sesión manualmente.

Luego, en `Comentarios`, seleccionar `LinkedIn comentarios` y pegar las URLs de los posts.

## Cómo capturar posts/reels por perfil

1. Entrar a la sección `Posts`.
2. Seleccionar:
   - Detectar por URL/usuario
   - Instagram posts/reels
   - Facebook posts/reels
3. Elegir el modo de captura: `Solo Posts` o `Posts + Comentarios`.
4. Escribir usuario, página o URL.
5. Definir rango de fechas y tipo de contenido.
6. Ejecutar.

El Excel final usa:

- `Thread Entry Type = post`

Esto indica que cada fila corresponde a una publicación, reel o post base.

## Modo "Posts + Comentarios"

Disponible solo para Instagram y Facebook (las únicas plataformas con captura de Posts **y** de
Comentarios; TikTok y YouTube solo tienen captura de Comentarios, así que no aparece ahí).

Al elegir `Posts + Comentarios` en la sección `Posts`, la app encadena automáticamente:

1. Captura los posts del rango de fechas seleccionado.
2. Identifica los posts encontrados y toma su URL.
3. Captura los comentarios únicamente de esos posts (no hace falta descargar el Excel de posts,
   copiar URLs a mano, ni volver a ejecutar nada en la sección de Comentarios).
4. Genera el resultado final con los comentarios de esos posts, en el mismo formato de Excel de
   siempre.

Mientras corre, el panel de estado muestra el progreso real: fase actual (capturando posts /
capturando comentarios), posts encontrados, posts procesados y comentarios encontrados hasta el
momento. Si un post en particular falla al capturar sus comentarios (por ejemplo, quedó sin
comentarios visibles o Instagram/Facebook bloqueó esa carga puntual), el error queda registrado en
el log y la captura continúa con los demás posts — una falla individual no cancela toda la
extracción.

## Cómo capturar reels

Para comentarios de reels:

- En Facebook se recomienda Firefox porque evita que Chrome abra/avance reels automáticamente.
- Si Facebook cambia al siguiente reel, el scraper intenta volver al reel original y descartar comentarios ajenos.

Para reels por perfil:

- Usar sección `Posts`.
- Seleccionar `Solo reels` si se quiere filtrar ese tipo de contenido.

## Cómo capturar historias

1. Entrar a `Historias`.
2. Seleccionar Instagram o Facebook.
3. Escribir usuario/página.
4. Configurar `Query Id` y `Query Name` si aplica.
5. Ejecutar.

La captura va en tres pasos: primero se descargan todos los adjuntos, después se transcriben
(OCR para imágenes y fotogramas, Whisper `medium` para el audio de los videos) y al final se
arma el Excel.

Salida:

- Cada adjunto con el título en el nombre: `001 Solución de falla Municipios de Soacha.jpg`.
- `resultados.csv`.
- `resultados.xlsx` en formato Mention Data Export: `Title` lleva el titular y `Snippet` /
  `Full Text` la transcripción completa.

El Excel final usa:

- `Thread Entry Type = stories`

## Cómo capturar menciones desde una lista de URLs

Para notas de prensa, publicaciones u otras páginas web sueltas que no requieren buscar por
perfil ni plataforma específica.

1. Entrar a `Menciones por URL`.
2. Pegar los enlaces, uno por línea (pueden ser de cualquier sitio).
3. Ejecutar. Vantia visita cada URL y extrae título, texto, autor y fecha.
4. Se genera un Excel de menciones con una fila por URL, en el mismo formato Mention Data Export
   de siempre.

## Exportaciones y campos principales

Las exportaciones principales se generan en formato Excel tipo `Mention Data Export`, igual que historias.

Campos relevantes:

- `Query Id`: identificador de la consulta o monitoreo.
- `Query Name`: nombre de la consulta.
- `Date`: fecha del contenido o fecha de extracción si no se pudo detectar.
- `Title`: título o resumen breve.
- `Snippet`: fragmento principal.
- `Full Text`: texto completo capturado.
- `Url`: URL directa del contenido o comentario.
- `Domain`: red social de origen.
- `Author`: autor visible.
- `Resource Id`: ID alfanumérico de 14 caracteres (A-Z y 0-9) que Vantia genera solo para cada nota (post, comentario, mención o historia). Es estable: la misma nota recibe siempre el mismo ID si se vuelve a exportar. Al duplicar una historia a la otra red, la copia recibe su propio ID distinto.
- `Thread Entry Type`: tipo de fila.
- `Thread Id`: identificador técnico del post/comentario/historia.
- `Thread URL`: URL del hilo o publicación base.

## Diferencia entre `post` y `share`

- `post`: publicación base capturada por perfil, incluyendo reels y posts.
- `share`: comentario o interacción capturada dentro de una publicación.
- `stories`: historia capturada desde el visor de historias.

## Limpieza automática de títulos

La app incluye un filtro local de limpieza de títulos antes de generar los archivos finales. Se aplica sobre `Title`, `Snippet`, `Full Text` y, en historias, sobre `tema/resumen`.

Corrige de forma conservadora:

- espacios dobles,
- saltos de línea,
- ruido de OCR o scraping,
- palabras repetidas,
- tildes y errores comunes configurados.

No debe inventar información ni cambiar nombres de marcas, medios, personas, ciudades, siglas, números o especificaciones técnicas. Para proteger términos adicionales, entra a Configuración → Acceso general y escríbelos en `Términos protegidos adicionales`, uno por línea.

Si necesitas comparar el resultado original contra el corregido, desmarca `Limpiar títulos automáticamente` en Configuración y guarda.

## Errores comunes

### Sesión vencida

Síntomas:

- Redirige a login.
- No captura nada.
- Facebook/Instagram muestra verificación.

Solución:

1. Ir a Configuración.
2. En Cuentas conectadas, pulsar `Conectar` en la red correspondiente.
3. Reintentar.

### Facebook muestra modal o post parcial

La app intenta:

- Ajustar tamaño de ventana.
- Activar panel de comentarios.
- Cerrar overlays.
- Hacer visible el botón de comentar.

Si falla:

- Probar Firefox.
- Volver a conectar la cuenta en Configuración → Cuentas conectadas.
- Ejecutar nuevamente.

### Facebook cambia al siguiente reel

La app intenta bloquear autoplay y volver al reel original. Si sigue pasando:

- Usar Firefox.
- Capturar un reel por ejecución.
- Aumentar tiempo máximo por URL.

### Instagram/Facebook cambian interfaz

Estas plataformas cambian frecuentemente. Si un scraper deja de capturar:

- Volver a conectar la cuenta.
- Probar con otra URL.
- Revisar si el contenido es público.
- Guardar captura/evidencia del error.

## Recomendación operativa

1. Conectar las cuentas primero.
2. Probar una sola URL antes de cargar muchas.
3. Para Facebook reels, usar Firefox.
4. Descargar preferiblemente el `.xlsx`, porque ya queda en el formato homogéneo.
5. `Resource Id` ya viene lleno en todas las filas; no hace falta diligenciarlo a mano.
