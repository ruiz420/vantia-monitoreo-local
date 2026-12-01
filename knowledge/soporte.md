# Base de respuestas del robot de soporte de Vantia

Cada bloque `### id` es una respuesta. El robot busca en el título, las preguntas de ejemplo y las
palabras clave. Para agregar una respuesta, copia un bloque y cámbialo: no hace falta reiniciar la app.
Acciones: `Texto -> panel:config` abre una pantalla; `Texto -> entrada:otro_id` abre otra guía.

### inicio_rapido
Título: ¿Por dónde empiezo? (primeros pasos)
Preguntas: ¿cómo empiezo? | primera vez que uso la app | qué debo configurar primero | guía de inicio
Palabras: empezar, comenzar, primeros pasos, inicio, configurar
Acciones: Abrir Configuración -> panel:config; Ver cómo hago una tanda -> entrada:tandas_que_son
Relacionadas: sesion_renovar, cliente_nuevo, tandas_que_son
Responde:
1. En Configuración → Cuentas conectadas, pulsa «Conectar» en Instagram y en Facebook e inicia sesión.
2. Si vas a capturar YouTube, pega su clave de API en la tarjeta de YouTube. Para LinkedIn, pulsa «Conectar» en LinkedIn.
3. Crea tus clientes en Configuración → Clientes configurados (usuario de Instagram y de Facebook, Project Id y Query).
4. Para el trabajo diario usa el menú Tandas; para una captura suelta usa Historias, Posts, Comentarios o Menciones por URL.

### iniciar_app
Título: Abrir y cerrar la aplicación
Preguntas: ¿cómo abro la app? | no abre la página | la ventana se cerró | en qué dirección corre
Palabras: abrir, iniciar, cerrar, ventana, bandeja, puerto, localhost, 8765
Acciones: Ver instalación -> entrada:instalar_desde_git
Responde:
- Abre «Vantia Monitoreo» desde el menú Inicio o el escritorio. La app se abre en su propia ventana y deja un ícono junto al reloj (Abrir, Abrir en el navegador, Carpeta de resultados, Salir).
- Si cierras la ventana mientras corre una captura, la captura sigue: vuelve a abrirla desde el ícono junto al reloj.
- Si el puerto 8765 está ocupado, la app usa el siguiente (8766, 8767...). «Abrir en el navegador» lleva a la dirección correcta.
- Para cerrar del todo, usa «Salir» en el ícono junto al reloj.

### instalar_desde_git
Título: Instalar Vantia
Preguntas: ¿cómo instalo la app? | descargar desde github | requisitos para instalar | qué necesito instalar
Palabras: instalar, instalador, github, descargar, requisitos, setup, exe, windows
Acciones: Ver cómo actualizar -> entrada:actualizar_app
Relacionadas: actualizar_app, dependencias, inicio_rapido
Responde:
Requisitos: Windows 10 u 11 y Google Chrome. No hace falta instalar Python ni FFmpeg: vienen dentro del instalador.
1. Descarga `Vantia-Monitoreo-<versión>-Setup.exe` y ábrelo. Si Windows muestra «Windows protegió su PC», pulsa «Más información» → «Ejecutar de todas formas».
2. Abre «Vantia Monitoreo» desde el menú Inicio o el escritorio.
3. Conecta tus cuentas y guarda tus claves en Configuración. Esos datos quedan solo en tu equipo.
4. La primera captura de historias con video descarga el modelo de transcripción (cerca de 1,5 GB).

### actualizar_app
Título: Actualizar Vantia a una versión nueva
Preguntas: ¿cómo actualizo la app? | hay una versión nueva | traer los cambios del repositorio | actualizar aplicacion
Palabras: actualizar, actualizacion, version, update, nueva version, instalador
Acciones: Ver dependencias -> entrada:dependencias
Relacionadas: dependencias, instalar_desde_git
Responde:
- Ejecuta el instalador de la versión nueva encima de la que tienes. Tus sesiones, clientes y resultados se conservan (están en `%APPDATA%\Vantia` y en `Documentos\Vantia`).
- Después de actualizar, cierra y vuelve a abrir la app. En la barra lateral puedes ver la versión instalada.

### dependencias
Título: Faltan módulos o dependencias (ModuleNotFoundError)
Preguntas: no module named | falta pytesseract | error de módulo | instalar dependencias | actualizar dependencias
Palabras: dependencias, modulo, pip, requirements, ModuleNotFoundError, instalar, paquete
Responde:
El instalador trae todo lo que la app necesita, así que este error indica una instalación incompleta o dañada. Cierra la app desde «Salir», vuelve a ejecutar el instalador de tu versión y abre la app de nuevo.

### sesion_renovar
Título: Guardar o renovar la sesión de Instagram, Facebook, TikTok o LinkedIn
Preguntas: ¿cómo renuevo la sesión? | no hay sesión de instagram guardada | falta la sesión de facebook | me pide login
Palabras: sesion, login, cookies, renovar, guardar sesion, iniciar sesion, instagram, facebook
Acciones: Abrir Configuración -> panel:config; Si «Conectar» no funciona -> entrada:cookies_manual_general; Ver señales de sesión vencida -> entrada:sesion_vencida
Relacionadas: sesion_vencida, linkedin_sesion, cookies_manual_general
Responde:
1. Ve a Configuración → Cuentas conectadas y pulsa «Conectar» (o «Reconectar») en la red.
2. Se abre la página de la red: inicia sesión con la cuenta de monitoreo. La app lo detecta, guarda la sesión y cierra la ventana sola.
3. Vuelve a lanzar la captura.
Usa una cuenta de monitoreo, no una personal. Las sesiones quedan en `Configuracion/Sesiones` y nunca se suben al repositorio.
Si «Conectar» (y «Con Firefox») no funcionan, puedes pegar la cookie a mano en Configuración → «Modo manual (emergencia)»: pregunta «cómo pongo las cookies» y te explico el paso a paso.

### sesion_vencida
Título: Señales de que la sesión venció
Preguntas: la captura sale vacía | pide iniciar sesión otra vez | se fue al inicio de facebook | cuándo vence la sesión
Palabras: sesion, vencida, expirada, vacia, login, redirige, caduca
Acciones: Renovar la sesión -> entrada:sesion_renovar
Responde:
Una sesión vencida se nota porque: la captura sale vacía, la red pide iniciar sesión, Facebook cae en el inicio, o las historias no abren. Renueva la sesión (ver «Guardar o renovar la sesión»). Las sesiones duran semanas, pero la red puede cerrarlas antes si detecta actividad rara.

### cliente_nuevo
Título: Crear o editar un cliente
Preguntas: ¿cómo agrego un cliente? | project id y query id | editar un cliente | qué es el id interno
Palabras: cliente, crear, editar, project id, query id, query name, perfil, configurado
Acciones: Abrir Configuración -> panel:config; Ver tanda y redes -> entrada:prioridad_redes
Relacionadas: prioridad_redes, facebook_usuario
Responde:
En Configuración → Clientes configurados:
- ID interno corto y estable (ej. `banco_ejemplo`) y nombre visible.
- Project Id del cliente (único) y, por cada red, Query Id y Query Name que van al Excel.
- Usuario de Instagram y de Facebook: es el identificador de la URL (lo que va después de instagram.com/ o facebook.com/), sin espacios ni tildes.
- Idioma, país y seguidores de respaldo (solo se usan si la captura real no los trae).
Guarda con «Guardar cliente». Se guarda en `Configuracion/perfiles_configurados.json`, solo en este equipo.

### prioridad_redes
Título: Tanda y redes monitoreadas de un cliente
Preguntas: cómo asigno la tanda de un cliente | qué es la prioridad | para qué sirven las casillas de youtube tiktok linkedin | activar una red para un cliente
Palabras: tanda, grupo, prioridad, redes, monitoreadas, youtube, tiktok, linkedin, activar
Responde:
- En Configuración → Clientes elige en «Tanda del cliente» el número de tanda (Tanda 1, Tanda 2…). Cada cliente va en una sola tanda. Ya no hay prioridad entre clientes.
- Instagram y Facebook siempre van. En Configuración marca de forma permanente qué otras redes (YouTube, TikTok, LinkedIn) monitorea ese cliente. Solo esas redes ofrecen el cuadro para pegar enlaces en una tanda.

### tandas_que_son
Título: ¿Qué es una tanda y cómo la hago?
Preguntas: cómo hago una tanda | capturar varios clientes a la vez | rutina diaria | captura masiva de clientes | cómo quito un cliente de la tanda | cómo abro un cliente en tandas
Palabras: tandas, tanda, clientes, varios, lote, rutina, iniciar tanda, ver plan, acordeon, desplegar, quitar, excluir, resumen
Acciones: Abrir Tandas -> panel:tandas; Dónde quedan los archivos -> entrada:tandas_resultado
Relacionadas: tandas_resultado, tandas_enlaces, tandas_duplicar, tandas_detener
Responde:
Una tanda captura varios clientes seguidos sin lanzar cada flujo a mano.
1. Entra a Tandas y elige arriba la tanda (Tanda 1, Tanda 2…; también «Sin tanda» o «Todas»). Aparecen sus clientes, cada uno cerrado, con un resumen a la derecha de lo que se capturará (por ejemplo «IG · FB»).
2. Haz clic en el nombre de un cliente para desplegarlo y elegir sus redes: historias de Instagram y de Facebook, y las redes con enlaces (YouTube, TikTok, LinkedIn) pegando los enlaces de los posts. Por defecto van Instagram y Facebook.
   - Para dejar un cliente fuera de la tanda, desmarca todas sus redes: el resumen dirá «No se captura».
   - «Todos» y «Ninguno» marcan o desmarcan Instagram y Facebook en todos los clientes visibles.
3. «Ver plan» muestra los pasos y avisa cuáles no se pueden ejecutar (por ejemplo, falta una sesión).
4. «Iniciar tanda». Cada cliente corre en orden: historias de Instagram, historias de Facebook y luego las redes con enlaces. Si un paso falla, la tanda sigue con el siguiente.

### tandas_resultado
Título: ¿Dónde quedan los archivos de una tanda?
Preguntas: dónde están los resultados de la tanda | carpeta de la tanda | un excel por cliente | cómo se ven los posts con comentarios
Palabras: tandas, carpeta, ruta, extracciones, excel, adjuntos, resultado, archivos
Relacionadas: excel_estructura, tandas_que_son
Acciones: Abrir Tandas -> panel:tandas
Responde:
`Extracciones/Tandas/<fecha y hora>/<cliente>/` contiene solo:
- `<Cliente> - tanda <fecha>.xlsx`: un Excel por cliente con todas las redes (historias y posts con sus comentarios).
- `Adjuntos historias/`: las imágenes y videos de las historias.
En el Excel, cada post que tiene comentarios va resaltado (alternando dos colores) y sus comentarios debajo, sin color. Las historias no se colorean.

### tandas_duplicar
Título: Duplicar las historias en la red contraria (Instagram ↔ Facebook)
Preguntas: las historias son las mismas en facebook e instagram | duplicar historias | capturar solo una red de historias
Palabras: duplicar, historias, red contraria, instagram, facebook, espejo, copiar
Acciones: Abrir Tandas -> panel:tandas
Responde:
En la tanda, despliega el cliente (clic en su nombre) y marca «Duplicar las historias en la red contraria». Se captura solo una red (Instagram si está marcada; si solo marcas Facebook, esa) y las filas se copian a la otra con el mismo formato del Excel. Ahorra el tiempo de capturar dos veces. La app recuerda tu elección.
Fuera de las tandas, la pantalla Historias tiene la misma opción.

### tandas_repetidos
Título: Omitir lo que ya se capturó en tandas anteriores
Preguntas: por qué no salen las historias de ayer | se repiten los comentarios | cómo evito repetidos | por qué el excel viene vacío o con menos filas | quiero capturar todo otra vez
Palabras: repetidos, repetido, duplicados, omitir, ya capturado, tandas anteriores, historial, vacio, nuevo, nuevos
Relacionadas: tandas_resultado, tandas_enlaces
Acciones: Abrir Tandas -> panel:tandas
Responde:
Por defecto cada tanda omite lo que ya salió antes para ese cliente, así el Excel solo trae lo nuevo:
- Historias: las que ya estaban en otra tanda no vuelven a aparecer (ni sus adjuntos).
- Comentarios: solo los nuevos. Si un post ya salió pero tiene comentarios nuevos, aparece una vez como encabezado de esos comentarios.
- Posts sin nada nuevo: no se incluyen.
Cada paso indica en su detalle cuántos se omitieron. Si necesitas capturar todo de nuevo (por ejemplo perdiste el Excel), desmarca «Omitir lo que ya salió en tandas anteriores» en la pantalla Tandas.
La app lo recuerda en `Configuracion/Tandas/historial/` (una huella corta por elemento, sin contenido). Los likes o reacciones que cambien en un post ya capturado no se actualizan.

### tandas_enlaces
Título: Pegar enlaces de YouTube, TikTok o LinkedIn en una tanda
Preguntas: cómo capturo youtube en una tanda | dónde pego los enlaces | por qué no puedo marcar youtube | cuántos comentarios trae
Palabras: enlaces, urls, youtube, tiktok, linkedin, posts, comentarios, tanda, maximo
Acciones: Activar redes del cliente -> entrada:prioridad_redes
Responde:
- Despliega el cliente (clic en su nombre), marca la red y pega los enlaces de los posts, uno por línea. Se captura el post y sus comentarios, y luego pasa al siguiente enlace.
- Si la casilla está deshabilitada, esa red no está activada para el cliente (Configuración → Clientes).
- «Máximo de comentarios por post» (1000 por defecto) evita que un video viral detenga la tanda.

### tandas_detener
Título: Detener una tanda o reintentar un paso con error
Preguntas: cómo detengo la tanda | un paso salió con error | puedo reintentar | cancelar la captura
Palabras: detener, cancelar, parar, error, reintentar, paso, tanda
Acciones: Abrir Tandas -> panel:tandas
Responde:
- «Detener» termina el paso en curso y no inicia los siguientes.
- Un paso con error no frena la tanda. Revisa el motivo en el avance (o pulsa «¿Qué pasó?» en el robot), corrígelo y vuelve a lanzar una tanda solo con ese cliente y esa red.

### historias_como
Título: Capturar historias de Instagram o Facebook
Preguntas: cómo capturo historias | descargar historias | historias de un cliente
Palabras: historias, stories, instagram, facebook, capturar, descargar, adjuntos
Acciones: Abrir Historias -> panel:stories
Relacionadas: historias_sin_activas, historias_lentas, historias_transcripcion
Responde:
1. Entra a Historias, elige la red y el cliente (o escribe el usuario).
2. Verifica Query Id y Query Name y pulsa «Capturar historias».
3. Descarga los adjuntos en orden, transcribe (OCR de imágenes y texto en pantalla; audio de los videos) y genera el Excel.
Las historias duran 24 horas: solo se capturan las que estén publicadas en ese momento. Necesita la sesión de la red guardada.

### historias_sin_activas
Título: «No encontré el anillo de historias activas» / la cuenta no tiene historias
Preguntas: no encuentra historias activas | sin historias activas | la cuenta no tiene historias | historias vacías
Palabras: historias, activas, anillo, vacio, sin historias, no encontro
Relacionadas: sesion_vencida, facebook_usuario
Responde:
Casi siempre significa que la cuenta no tiene historias publicadas ahora (duran 24 h); en una tanda se marca como «listo, sin historias activas». Si sabes que sí tiene historias, revisa: 1) que el usuario sea el identificador real de la URL, 2) que la sesión esté vigente (ver «Renovar la sesión»), 3) que la cuenta de monitoreo pueda ver ese perfil.

### historias_lentas
Título: ¿Por qué tardan tanto las historias?
Preguntas: tarda mucho capturando historias | cuánto demora una historia | cómo hacerlo más rápido
Palabras: lento, tarda, demora, historias, whisper, video, tiempo, rapido
Responde:
Cada historia se descarga a su velocidad real (el visor avanza solo cada ~5 s) y los videos se transcriben con Whisper en tu equipo. Un video de 30 s puede tardar cerca de un minuto en procesarse. Ayuda: cerrar otros programas pesados, no usar el equipo mientras corre, y duplicar las historias en vez de capturar las dos redes.

### historias_transcripcion
Título: Transcripción, títulos y texto de las historias
Preguntas: de dónde sale el texto de la historia | por qué el título dice PENDIENTE_Revisión | el texto salió mal | cómo se transcribe
Palabras: transcripcion, ocr, whisper, titulo, pendiente, revision, snippet, texto, audio
Responde:
- Imágenes: se lee el texto con OCR en orden de lectura. Videos: texto en pantalla más audio transcrito (Whisper).
- Título del adjunto y de la fila: la primera frase del audio, o el titular en pantalla si no hay voz. La transcripción completa va en las columnas Snippet y Full Text del Excel.
- «PENDIENTE_Revisión» aparece cuando no se pudo resumir con seguridad (video sin voz ni texto claro): revisa esa fila a mano antes de cargarla.

### whisper_descarga
Título: Descarga del modelo de transcripción y errores de certificado (SSL)
Preguntas: se queda descargando el modelo | self-signed certificate | error ssl al descargar | primera vez tarda mucho
Palabras: whisper, modelo, descarga, ssl, certificado, internet, proxy, huggingface
Responde:
La primera captura con video descarga el modelo Whisper (cerca de 1,5 GB): necesita internet y paciencia, y solo ocurre una vez. En redes corporativas puede salir «certificate verify failed / self-signed»: la app ya intenta usar los certificados de Windows; si persiste, conéctate a una red sin proxy una vez para bajar el modelo.

### posts_perfil
Título: Capturar posts y reels de un perfil
Preguntas: cómo capturo los posts de un perfil | posts por rango de fechas | solo reels | posts y comentarios juntos
Palabras: posts, reels, perfil, publicaciones, fechas, rango, instagram, facebook
Acciones: Abrir Posts -> panel:posts
Relacionadas: posts_sin_resultados, facebook_usuario
Responde:
En Posts elige la red, el perfil y el rango de fechas, y si quieres posts, reels o ambos. Facebook trae el texto completo, la fecha y hora reales y el enlace de cada publicación; los comentarios de otras personas ya no se cuentan como posts. «Posts + Comentarios» deja posts y comentarios en un solo Excel. Para pruebas usa rangos cortos (pocos días).

### posts_sin_resultados
Título: «No hay posts en el rango» o el archivo no se generó
Preguntas: no encontró posts | el rango salió vacío | no generó el archivo de posts
Palabras: posts, vacio, rango, sin posts, no genero el archivo, fechas
Responde:
El perfil no publicó en esas fechas, o la sesión no ve el perfil. Amplía el rango, confirma el usuario (identificador de la URL) y renueva la sesión si hace falta. Instagram toma las fechas en hora UTC: una publicación de la noche puede caer al día siguiente.

### comentarios_url
Título: Capturar comentarios de una o varias URLs
Preguntas: cómo capturo comentarios | comentarios de un post | comentarios de tiktok o youtube | incluir respuestas
Palabras: comentarios, urls, enlace, respuestas, instagram, facebook, tiktok, youtube, linkedin
Acciones: Abrir Comentarios -> panel:comments
Responde:
En Comentarios elige la red, pega las URLs (una por línea) y lanza. Puedes incluir o no las respuestas. Instagram, Facebook, TikTok y LinkedIn usan sesión; YouTube usa la API oficial (necesita API Key).

### comentarios_no_captura
Título: No captura comentarios / el scraper no generó el archivo
Preguntas: no trae comentarios | captura vacía | no generó el archivo de salida | sin comentarios
Palabras: comentarios, vacio, no captura, no genero el archivo, sin comentarios
Relacionadas: sesion_vencida, tiktok_captcha, youtube_comunidad
Responde:
Revisa en orden: 1) la URL es correcta y pública, 2) la sesión sigue vigente, 3) no hay captcha o verificación pendiente, 4) el post realmente tiene comentarios (en YouTube pueden estar desactivados), 5) sube los intentos de scroll. El mensaje «Motivo:» del log suele decir la causa exacta.

### facebook_usuario
Título: Facebook dice que la página no está disponible (usuario mal escrito)
Preguntas: este contenido no está disponible | el usuario de facebook no abre | nombre visible o identificador
Palabras: facebook, usuario, pagina, slug, identificador, no disponible, nombre visible
Responde:
Lo más común es que «usuario/página» tenga el NOMBRE VISIBLE de la cuenta y no su identificador. Abre la página en un navegador, copia lo que aparece después de `facebook.com/` (sin espacios ni tildes) y úsalo como usuario. Lo mismo aplica a Instagram.

### facebook_inicio
Título: Facebook se va al inicio o abre la pestaña de Reels
Preguntas: se abre el inicio de facebook | abre la pestaña de reels | no abre el perfil
Palabras: facebook, inicio, feed, reels, perfil, redirige, home
Relacionadas: facebook_usuario, sesion_vencida
Responde:
Puede ser sesión vencida, un usuario que no es el identificador real de la URL, o una redirección de Facebook. Corrige el usuario, renueva la sesión y prueba con Google Chrome (es el navegador por defecto de la app).

### youtube_api
Título: Configurar la API Key de YouTube
Preguntas: cómo configuro la api de youtube | falta la api key | dónde consigo la clave | youtube no funciona
Palabras: youtube, api, key, clave, google, cloud, configurar, consola
Acciones: Abrir Configuración -> panel:config
Relacionadas: youtube_cuota, youtube_comunidad
Responde:
1. Entra a console.cloud.google.com, crea un proyecto y habilita «YouTube Data API v3».
2. Credenciales → Crear credenciales → Clave de API (opcional: restríngela a esa API).
3. Pega la clave en Configuración → tarjeta «YouTube» de Cuentas conectadas (o en «Modo manual (emergencia)» → «YouTube») y guarda.
Es gratuita para el uso normal: 10.000 unidades al día.

### youtube_cuota
Título: Cuota de la API de YouTube agotada
Preguntas: quota exceeded | se acabó la cuota de youtube | cuántos comentarios puedo traer
Palabras: youtube, cuota, quota, limite, unidades, dia
Responde:
La cuota gratuita es de 10.000 unidades al día y se renueva sola; cada 100 comentarios cuestan cerca de 1 unidad. Si se agota, espera al día siguiente o usa «máximo de comentarios por post» para consumir menos.

### youtube_comunidad
Título: Enlaces de YouTube que son «publicaciones de comunidad» (youtube.com/post/...)
Preguntas: el enlace de youtube es una publicación no un video | comentarios de una publicación de comunidad | youtube.com/post
Palabras: youtube, comunidad, publicacion, post, community, enlace
Responde:
La API oficial no conoce las publicaciones de comunidad, así que la app las lee de la página pública: trae autor, texto, me gusta y sus comentarios principales (no las respuestas). YouTube solo muestra «hace 2 meses», por eso la fecha de la publicación y de sus comentarios es aproximada. Un enlace que no sea ni video ni publicación de comunidad se avisa como no reconocido.

### tiktok_captcha
Título: TikTok pide verificación o captcha
Preguntas: tiktok me bloquea | aparece un captcha | verificación en tiktok | la captura de tiktok se detiene
Palabras: tiktok, captcha, verificacion, bloqueo, humano, intervencion, manual
Acciones: Conectar TikTok -> panel:config
Responde:
Si TikTok muestra un captcha, resuélvelo en la ventana que abre la app (espera hasta unos 5 minutos). Conectar TikTok en Configuración → Cuentas conectadas reduce los bloqueos. Si «Conectar» no te deja, puedes pegar la cookie de TikTok en el Modo manual (pregunta «cookie de TikTok»). En tandas, el texto del post de TikTok no está disponible públicamente: la fila del post lleva autor, fecha y un título genérico («Video de TikTok de @usuario»).

### linkedin_sesion
Título: LinkedIn: sesión o cookie li_at
Preguntas: cómo configuro linkedin | falta la sesión de linkedin | qué es li_at | linkedin me restringe la cuenta
Palabras: linkedin, sesion, li_at, cookie, cuenta, restriccion
Acciones: Abrir Configuración -> panel:config
Responde:
LinkedIn exige sesión para ver comentarios. Pulsa «Conectar» en LinkedIn (Configuración → Cuentas conectadas) e inicia sesión. Solo si eso falla, pega la cookie `li_at` en «Modo manual» al final de Configuración (pregunta «cookie li_at» para el paso a paso). Usa una cuenta secundaria, no la personal: LinkedIn detecta la navegación automática y puede restringir la cuenta. En las tandas LinkedIn corre al final.

### cookies_manual_general
Título: Pegar cookies a mano (Modo manual): qué son y cómo copiarlas del navegador
Preguntas: ¿cómo pongo las cookies? | cómo pego una cookie a mano | dónde está el modo manual | cómo copio una cookie del navegador | conectar no funciona
Palabras: cookie, cookies, manual, modo manual, pegar, copiar, f12, inspeccionar, herramientas de desarrollador, devtools, encabezado, header, emergencia, conectar, sesion
Acciones: Abrir Configuración -> panel:config; Instagram -> entrada:cookies_instagram; Facebook -> entrada:cookies_facebook; TikTok -> entrada:cookies_tiktok; LinkedIn -> entrada:cookies_linkedin; YouTube -> entrada:youtube_api
Relacionadas: sesion_renovar, cookies_instagram, cookies_facebook, cookies_tiktok, cookies_linkedin
Responde:
Úsalo solo si «Conectar» (y «Con Firefox») no funcionó. Una cookie es la «llave» de una sesión iniciada: equivale a tu contraseña. No la compartas, no la pegues en chats y nunca la subas a Git.
PASO 1 · Inicia sesión en Chrome o Edge. Abre la red con la cuenta de monitoreo; debe verse tu inicio, no la pantalla de login.
PASO 2 · Abre las herramientas del navegador: pulsa F12 (o clic derecho en la página → Inspeccionar). Se abre un panel a la derecha o abajo.
PASO 3A · Copiar la «cookie completa» (una línea larga con muchas cookies):
1. Pestaña «Red» (Network). Si no la ves, pulsa » al final de las pestañas.
2. Con el panel abierto, pulsa F5: la página se recarga y la lista se llena.
3. Haz clic en la PRIMERA fila de la lista (se llama como el sitio, por ejemplo www.instagram.com).
4. A la derecha, pestaña «Encabezados» (Headers). Baja hasta «Encabezados de solicitud» (Request Headers) y busca la línea que empieza con «cookie:».
5. Selecciona todo su valor (triple clic) o haz clic derecho → «Copiar valor». Luego Ctrl+C.
PASO 3B · Copiar una cookie suelta (li_at, sessionid, csrftoken, c_user, xs):
1. Pestaña «Aplicación» (Application).
2. A la izquierda: «Almacenamiento» (Storage) → «Cookies» → clic en la dirección del sitio (por ejemplo https://www.linkedin.com).
3. Escribe el nombre de la cookie en el cuadro «Filtrar» (Filter).
4. Haz doble clic en su celda «Valor» (Value) y pulsa Ctrl+C.
PASO 4 · Pégala en Vantia: Configuración → baja hasta «Modo manual (emergencia)» y ábrelo → pega en el campo de esa red → pulsa «Guardar configuración» (botón al final de la página). Al guardar, los campos se vacían: es normal, ya quedó guardado.
PASO 5 · Comprueba: en Cuentas conectadas la red debe verse «Conectada». Lanza una captura de prueba con un solo enlace.
Si vuelve a fallar, la cookie pudo caducar o cerrarse: repite desde el paso 1 y NO cierres sesión en ese navegador después de copiarla (al cerrar sesión la cookie deja de servir).
Pregunta por tu red para ver los campos exactos: «cookie de Instagram», «cookie de Facebook», «cookie de TikTok» o «cookie li_at de LinkedIn». YouTube no usa cookies: usa una clave de API.

### cookies_linkedin
Título: Cookie li_at de LinkedIn: paso a paso
Preguntas: cómo saco la cookie li_at | dónde está li_at | cómo pego la cookie de linkedin | linkedin no conecta | cookie de linkedin
Palabras: linkedin, li_at, cookie, sesion, manual, cuenta secundaria, token, pegar
Acciones: Abrir Configuración -> panel:config; Cómo copiar cookies en general -> entrada:cookies_manual_general
Relacionadas: linkedin_sesion, cookies_manual_general
Responde:
«li_at» es la cookie que indica que tu sesión de LinkedIn está iniciada. Si la pegas, tiene prioridad sobre la sesión guardada con «Conectar».
1. En Chrome o Edge entra a https://www.linkedin.com con la cuenta SECUNDARIA (no la personal). Debe verse tu inicio con tu foto.
2. Pulsa F12 y abre la pestaña «Aplicación» (Application).
3. A la izquierda: «Almacenamiento» → «Cookies» → clic en https://www.linkedin.com.
4. En el cuadro «Filtrar» escribe li_at. Aparece una sola fila.
5. Haz doble clic en la celda «Valor» de esa fila. El texto es muy largo (más de 100 caracteres) y suele empezar con «AQ». Pulsa Ctrl+C.
6. En Vantia: Configuración → «Modo manual (emergencia)» → tarjeta «LinkedIn» → campo «Cookie li_at» → Ctrl+V.
7. Pulsa «Guardar configuración» (al final de la página). El campo se vacía: es normal.
8. Comprueba: en Cuentas conectadas, LinkedIn debe decir «Conectada» (desde «cookie li_at manual»). Prueba con un solo post.
Cuidado: si cierras sesión en LinkedIn en ese navegador, la cookie deja de servir: copia una nueva y no cierres sesión después. Si la captura dice que LinkedIn rechazó la sesión o que hay redirecciones sin fin, la cookie venció o LinkedIn frenó la cuenta: espera un rato y copia una nueva.
Opcional, en la misma tarjeta: «Token de Apify», para pedir los contactos de los comentaristas a Apify (servicio de pago) en vez de abrir sus perfiles con tu cuenta.

### cookies_tiktok
Título: Cookie de TikTok (sessionid): paso a paso
Preguntas: cómo pego la cookie de tiktok | dónde está sessionid | cómo pongo la cookie de tiktok | tiktok no me deja iniciar sesión | cookie de tiktok
Palabras: tiktok, sessionid, cookie, sesion, manual, captcha, pegar, iniciar sesion
Acciones: Abrir Configuración -> panel:config; Cómo copiar cookies en general -> entrada:cookies_manual_general; TikTok pide captcha -> entrada:tiktok_captcha
Relacionadas: tiktok_captcha, cookies_manual_general, sesion_renovar
Responde:
La sesión de TikTok es opcional: las tandas funcionan sin ella, pero con sesión hay menos captchas y bloqueos. Pega la cookie solo si «Conectar» y «Con Firefox» no funcionaron.
1. En Chrome o Edge entra a https://www.tiktok.com con la cuenta de monitoreo. Debe verse tu foto arriba a la derecha (sesión iniciada).
2. Pulsa F12 → pestaña «Aplicación» (Application) → «Almacenamiento» → «Cookies» → clic en https://www.tiktok.com.
3. En el cuadro «Filtrar» escribe sessionid. Haz doble clic en la celda «Valor» de esa fila (unos 32 caracteres) y pulsa Ctrl+C.
   Alternativa más completa: pestaña «Red» → F5 → primera fila → «Encabezados de solicitud» → copia el valor de «cookie:».
4. En Vantia: Configuración → «Modo manual (emergencia)» → tarjeta «TikTok» → pega. Sirve el valor de sessionid solo o la línea «cookie:» completa.
5. Pulsa «Guardar configuración». La app escribe esa sesión en su navegador interno.
6. Comprueba: en Cuentas conectadas, TikTok debe decir «Conectada». Si la app avisa que la cookie no trae «sessionid», copiaste otra cookie o la sesión no estaba iniciada: repite el paso 1.
Si TikTok sigue mostrando captcha, resuélvelo en la ventana que abre la app (ver «TikTok pide verificación o captcha»).

### cookies_instagram
Título: Cookie y tokens de Instagram (posts por perfil): paso a paso
Preguntas: cómo pego la cookie de instagram | dónde saco fb_dtsg y lsd | dónde está el csrftoken | cookie de instagram | instagram no conecta
Palabras: instagram, cookie, fb_dtsg, lsd, csrftoken, token, manual, sesion, pegar, posts
Acciones: Abrir Configuración -> panel:config; Cómo copiar cookies en general -> entrada:cookies_manual_general
Relacionadas: cookies_manual_general, sesion_renovar, sesion_vencida
Responde:
Estos datos son para «Posts por perfil» de Instagram. «Conectar» los llena solo; pégalos a mano únicamente si eso falló. Son 4 campos: Cookie completa, FB_DTSG, LSD y CSRFTOKEN.
1. En Chrome o Edge abre https://www.instagram.com con la cuenta de monitoreo (con la sesión iniciada).
2. COOKIE COMPLETA: F12 → pestaña «Red» → F5 → clic en la primera fila (www.instagram.com) → «Encabezados» → «Encabezados de solicitud» → línea «cookie:» → copia todo su valor. (Detalle en «Pegar cookies a mano».)
3. CSRFTOKEN: F12 → pestaña «Aplicación» → «Almacenamiento» → «Cookies» → https://www.instagram.com → filtra «csrftoken» → doble clic en «Valor» → Ctrl+C.
4. FB_DTSG y LSD no son cookies: están dentro del código de la página. Clic derecho en la página → «Ver código fuente de la página» (o Ctrl+U) → Ctrl+F y busca DTSGInitialData. Verás algo como "DTSGInitialData",[],{"token":"NAAa..."}: el texto entre comillas después de "token": es FB_DTSG. Luego busca "LSD",[],{"token":"..."}: ese texto es LSD.
   Si no los encuentras: F12 → «Red» → escribe graphql en el filtro → clic en una petición → pestaña «Carga útil» (Payload) → copia los valores de fb_dtsg y lsd.
5. En Vantia: Configuración → «Modo manual (emergencia)» → tarjeta «Instagram · posts por perfil» → pega cada dato en su campo.
6. Pulsa «Guardar configuración». Los campos se vacían: es normal.
Estos tokens pueden caducar en pocos días. Si «Posts por perfil» vuelve a fallar, repite los pasos o usa «Conectar» de nuevo.

### cookies_facebook
Título: Cookie y tokens de Facebook: paso a paso
Preguntas: cómo pego la cookie de facebook | dónde están c_user y xs | dónde saco fb_dtsg de facebook | cookie de facebook | facebook no conecta
Palabras: facebook, cookie, c_user, xs, fb_dtsg, lsd, token, manual, sesion, pegar
Acciones: Abrir Configuración -> panel:config; Cómo copiar cookies en general -> entrada:cookies_manual_general
Relacionadas: cookies_manual_general, sesion_renovar, facebook_inicio
Responde:
«Conectar» llena estos datos solo; pégalos a mano únicamente si eso falló. Son: Cookie completa, FB_DTSG, LSD, c_user, xs y el navegador.
1. En Chrome o Edge abre https://www.facebook.com con la cuenta de monitoreo (sesión iniciada).
2. COOKIE COMPLETA: F12 → pestaña «Red» → F5 → clic en la primera fila (www.facebook.com) → «Encabezados» → «Encabezados de solicitud» → línea «cookie:» → copia todo su valor.
3. c_user y xs: F12 → pestaña «Aplicación» → «Almacenamiento» → «Cookies» → https://www.facebook.com. Filtra «c_user» (es un número largo: tu identificador) y copia su «Valor»; luego filtra «xs» y copia su «Valor».
4. FB_DTSG y LSD están en el código de la página: Ctrl+U → Ctrl+F y busca DTSGInitialData → el texto entre comillas después de "token": es FB_DTSG. Luego busca "LSD",[],{"token":"..."}: ese texto es LSD. (Alternativa: F12 → «Red» → filtro graphql → una petición → «Carga útil» → fb_dtsg y lsd.)
5. En Vantia: Configuración → «Modo manual (emergencia)» → tarjeta «Facebook» → pega cada dato en su campo. En «Navegador para capturar comentarios» deja «Chrome recomendado».
6. Pulsa «Guardar configuración». Los campos se vacían: es normal.
Si Facebook se va al inicio o a Reels al capturar, mira «Facebook se va al inicio o abre la pestaña de Reels».

### seguidores_comentaristas
Título: Seguidores de quien comenta (Instagram y Facebook)
Preguntas: ¿trae los seguidores de los comentarios? | seguidores de quien comenta en instagram | por qué la audiencia sale en 0 | la captura de comentarios tarda más | cómo apago los seguidores de comentaristas
Palabras: seguidores, comentaristas, comentario, audiencia, potential audience, estimated reach, no disponible, instagram, facebook, sin sesion, perfil
Acciones: Abrir Configuración -> panel:config
Relacionadas: comentarios_url, excel_estructura
Responde:
Al terminar de capturar los comentarios de Instagram o Facebook, la app lee los seguidores de cada persona que comentó y los pone en «Potential Audience» y «Estimated Reach» de su fila.
- Lo hace en un navegador aparte y SIN iniciar sesión: tu cuenta de monitoreo no se usa, así que no se arriesga.
- Lee 3 perfiles a la vez (unos 3 segundos por perfil). Por captura visita hasta 150 perfiles nuevos; pon 0 en el máximo para leer todas las cuentas. Los ya leídos se recuerdan 7 días.
- Si un Excel quedó con cuentas en 0 porque no se alcanzaron a visitar: en Resultados pulsa «completar seguidores» en ese archivo. Lee todas las que faltan (sin usar tu cuenta) y deja una copia «… - seguidores completos.xlsx»; si hay una captura en curso, espera su turno.
- Los posts llevan como audiencia los seguidores de la cuenta del cliente. Si no están anotados en el cliente, en Instagram se leen solos de su perfil público.
- Si no hay cifra, la audiencia queda en 0 (nunca vacía): el perfil no la muestra sin sesión, es privado o no se alcanzó a visitar. En Facebook pasa con casi todos los perfiles personales; las páginas y los perfiles de creador sí la muestran.
- Si la red deja de mostrar perfiles sin login, la lectura se detiene y lo avisa en el registro. Los comentarios quedan completos y lo que faltó se completa en próximas capturas.
- Para apagarlo o cambiar el tope: Configuración → Ajustes generales → «Seguidores de quien comenta (Instagram y Facebook)» → Guardar configuración.
YouTube y TikTok ya traían este dato por su cuenta. LinkedIn no: sus perfiles no se pueden abrir sin sesión.

### seguridad_peticion_rechazada
Título: «Petición rechazada por seguridad» / «recarga la página (F5)»
Preguntas: petición rechazada por seguridad | vantia se reinició recarga la página | error 403 | acceso denegado | la app no carga los datos después de reiniciar | qué es seguridad.log
Palabras: seguridad, rechazada, 403, acceso denegado, token, recargar, f5, reinicio, seguridad.log, errores_servidor.log, referencia
Relacionadas: iniciar_app
Responde:
Vantia solo obedece a su propia ventana: cada vez que arranca crea una llave nueva que va dentro de la página, y cualquier orden sin esa llave (por ejemplo, desde otra página web abierta en el navegador) se rechaza.
- Si ves «Vantia se reinició o esta página quedó desactualizada», es una pestaña vieja de antes del reinicio: recárgala con F5 y sigue normal.
- Cada rechazo queda anotado en %APPDATA%\Vantia\Registros\seguridad.log (sin datos privados). Varias líneas que no hiciste tú indican que una página intentó usar Vantia: ciérrala.
- Si un error dice «error inesperado (referencia xxxx)», el detalle técnico está en %APPDATA%\Vantia\Registros\errores_servidor.log; envía esa referencia a soporte.

### seguridad_secretos_cifrados
Título: Sesiones, cookies y llaves cifradas (otro equipo / reinstalar)
Preguntas: dónde se guardan mis cookies | las sesiones están seguras | copié la carpeta de vantia a otro equipo y no entra | la sesión viene de otro equipo | instalé una versión vieja y se desconectaron las cuentas | qué es _secretos en config_local
Palabras: cifrado, cifradas, dpapi, secretos, sesiones, cookies, api key, otro equipo, copiar carpeta, reinstalar, version anterior, desconectada, _secretos
Acciones: Abrir Configuración -> panel:config
Relacionadas: seguridad_peticion_rechazada, sesion_vencida
Responde:
Desde esta versión, las sesiones de Instagram, Facebook y LinkedIn, las cookies y las llaves (API Key de YouTube, li_at, etc.) se guardan cifradas con la protección de Windows (DPAPI). Solo tu cuenta de Windows, en este equipo, puede abrirlas.
- La primera vez que abres esta versión, Vantia cifra sola lo que ya tenías. No tienes que volver a conectar nada.
- Si copias la carpeta %APPDATA%\Vantia a otro equipo u otra cuenta de Windows, las cuentas aparecen como «viene de otro equipo»: pulsa Conectar y vuelve a poner las llaves en Configuración.
- Si instalas una versión anterior a esta, no podrá leer las sesiones cifradas: vuelve a instalar la versión actual (o reconecta las cuentas).
- En config_local.json verás los campos de llaves vacíos y un bloque «_secretos»: es normal, ahí van cifradas.
Las cuentas no se pasan de un equipo a otro: en cada equipo se conectan con «Conectar» en Configuración.

### tipo_reel
Título: Reels en el Excel (Thread Entry Type = reel)
Preguntas: cómo quedan los reels en el excel | el reel sale como post | thread entry type reel | por qué dice reel | los comentarios del reel
Palabras: reel, reels, thread entry type, tipo, post, share, mention, clasificación, cargar, sistema
Relacionadas: excel_estructura
Responde:
Todo reel de Instagram o Facebook sale en el Excel con «Thread Entry Type» = reel, como lo exige el sistema de carga (nunca post, share ni mention).
- Se reconoce por la captura (los reels de Instagram a veces se abren con /p/) o por el enlace: /reel/, /reels/ o facebook.com/share/r/.
- Los comentarios de un reel siguen como «share», debajo del reel.
- TikTok y los Shorts de YouTube no cambian.
- Un reel que ya se había subido como «post» no se vuelve a subir en las tandas (se reconoce como el mismo contenido).

### programar_tandas
Título: Programar todas las tandas (captura automática a una hora)
Preguntas: cómo programo las tandas | capturar todas las tandas solas | programar hora de captura | captura automática en la madrugada | espera entre tandas | dónde quedan las tandas programadas
Palabras: programar, programación, hora, automática, todas las tandas, intervalo, espera, reconexión, onedrive, carpeta
Acciones: Abrir Tandas -> panel:tandas
Relacionadas: tandas_que_son
Responde:
En Tandas → «Programar todas las tandas»: elige la hora (hora de este PC), la espera entre tandas (15 min por defecto), si se repite todos los días y la carpeta donde se guardan, y pulsa Programar.
- Corre Tanda 1, Tanda 2, … una tras otra, cada una con todos sus clientes y redes (LinkedIn no, porque necesita pegar enlaces).
- Al terminar cada tanda espera los minutos elegidos y, en esa espera, reconecta Instagram y Facebook (renueva la sesión). Si una red cerró la sesión del todo, lo avisa en el registro: reconéctala en Configuración → Cuentas conectadas.
- La app debe quedar abierta y el PC encendido. Mientras corre, Windows no suspende el equipo. Si la app estaba cerrada a esa hora, no arranca horas después: queda para la próxima.
- «Iniciar ahora» corre todas las tandas de inmediato; «Detener» termina el paso en curso y no inicia lo demás.

### excel_estructura
Título: Estructura del Excel «Mention Data Export»
Preguntas: cómo es el excel | qué significan title snippet y full text | por qué se resaltan los posts | fila de encabezados
Palabras: excel, estructura, columnas, title, snippet, full text, thread, encabezados, mention
Relacionadas: excel_resource_id, excel_fechas
Responde:
Son 129 columnas con los encabezados en la fila 9 y los datos desde la fila 10. En un post, Title, Snippet y Full Text llevan el mismo texto. En un comentario, Title es el título del post al que pertenece y Snippet/Full Text su propio texto; los comentarios quedan debajo de su post. En historias, Title es el titular y Snippet/Full Text la transcripción. Thread URL agrupa comentarios con su post.

### excel_resource_id
Título: Resource Id: qué es y cómo se genera
Preguntas: qué es el resource id | por qué se repite un resource id | de dónde sale el id
Palabras: resource id, id, identificador, unico, repetido, codigo
Responde:
Es un código alfanumérico de 14 caracteres (A–Z y 0–9) que se genera solo para cada fila a partir de la red, el tipo y la URL. Es determinista: la misma publicación siempre da el mismo Resource Id, y dos filas distintas no deben compartirlo.

### excel_abierto
Título: Error «Acceso denegado» al guardar el Excel (archivo abierto)
Preguntas: winerror 5 acceso denegado | el excel está abierto | no puede guardar el archivo | se creó un archivo con (2)
Palabras: excel, abierto, bloqueado, acceso denegado, permisos, guardar, tmp, winerror
Responde:
Windows bloquea un .xlsx mientras está abierto en Excel. La tanda reintenta unos segundos y, si sigue bloqueado, guarda en un archivo alterno «(2)» sin perder nada. Para evitarlo, cierra el Excel mientras corre la tanda; los resultados nuevos se agregan al archivo cuando se cierre o quedan en el alterno.

### excel_fechas
Título: Fechas y horas del Excel
Preguntas: en qué zona horaria están las fechas | por qué la fecha de youtube es aproximada | fecha de la historia
Palabras: fecha, hora, zona horaria, utc, colombia, aproximada, date
Responde:
El Excel usa hora de Colombia (UTC-5). Instagram entrega sus fechas en UTC y se convierten. Los comentarios de videos de YouTube se normalizan al mismo formato. Las publicaciones de comunidad de YouTube solo traen una antigüedad relativa, por lo que su fecha es aproximada.

### excel_titulos
Título: Correcciones automáticas en los títulos del Excel
Preguntas: la app cambió una palabra del título | corrector ortográfico | revisión ortográfica en el log
Palabras: titulo, ortografia, corrector, correccion, revision, palabra, cambio
Responde:
La app corrige ortografía de los títulos y avisa en el log, con «[REVISIÓN]», las celdas que aún podrían tener errores. Los nombres propios del cliente están protegidos. Está pensada para español: en textos en otro idioma puede cambiar palabras, así que revisa esas filas antes de cargar.

### ruta_extracciones
Título: ¿Dónde se guardan los resultados?
Preguntas: dónde quedan las extracciones | no veo mis archivos | carpeta de resultados
Palabras: extracciones, carpeta, resultados, ruta, archivos, guardar, donde
Responde:
En la carpeta `Extracciones` junto a la app: `Historias`, `Posts`, `Comentarios`, `Posts + Comentarios`, `Menciones URL` y `Tandas`. En la carpeta compartida (con subcarpeta `Aplicacion`) quedan al lado de `Aplicacion`. La lista «Archivos generados» de la app muestra los últimos.

### rendimiento_ram
Título: ¿Por qué usa tanta memoria y espacio?
Preguntas: la app consume mucha ram | pesa mucho | el equipo se pone lento
Palabras: ram, memoria, lento, peso, espacio, disco, rendimiento, cpu
Responde:
Las capturas abren Chrome automatizado y las historias con video usan transcripción local (Whisper) y OCR, que son pesados mientras corren. Cierra otros programas durante una captura. El modelo de Whisper ocupa cerca de 1,5 GB en disco y no se vuelve a descargar.

### error_generico
Título: Algo falló y no sé por qué
Preguntas: dio un error | no funciona | qué reviso primero | cómo reporto un problema
Palabras: error, falla, no funciona, reportar, soporte, diagnostico, log
Responde:
1. Pulsa «¿Qué pasó?» en el robot: revisa el último error y lo que falta configurar.
2. Mira el log de la ejecución: las líneas con ⚠ y «Motivo:» explican la causa.
3. Si sigue sin resolverse, pulsa «Copiar diagnóstico» y envíalo (no incluye claves ni cookies).

### menciones_url
Título: Menciones por URL (notas de prensa y enlaces sueltos)
Preguntas: cómo saco menciones de una lista de enlaces | notas de prensa en excel | enlaces de cualquier página web | menciones por url
Palabras: menciones, url, prensa, web, notas, enlaces, lista, dominio
Acciones: Abrir Menciones por URL -> panel:urls
Responde:
En Menciones por URL pegas enlaces sueltos, mezclados como quieras (notas de prensa, cualquier página web, posts de Instagram o Facebook, videos de YouTube), y la app genera el Excel de menciones sin buscar por perfil. Reconoce cada enlace y trae su fecha real de publicación (en hora de Colombia), el autor o la cuenta y sus seguidores:
- Prensa / web: la fecha que publica la propia página.
- Instagram: la fecha sale del código del enlace.
- Facebook: abre el post en un navegador sin sesión para leer su hora de creación (tarda unos segundos más por enlace).
- YouTube: usa la clave de API de Configuración (canal y suscriptores); en transmisiones en vivo, la hora en que empezó la emisión.
Si un enlace se pega dos veces, se consulta una sola vez. Si alguno queda sin fecha, el registro lo avisa y esa fila lleva la hora de captura. Los resultados quedan en `Extracciones/Menciones URL`.

### videos_modulo
Título: Videos: descargar de YouTube, dividir y comprimir
Preguntas: cómo descargo un video de youtube | cómo divido un video en partes | cómo comprimo un video | yt-dlp no descarga | el video descargado sale cortado o sin imagen
Palabras: videos, video, youtube, descargar, yt-dlp, dividir, partes, comprimir, tamaño, mb, ffmpeg, audio, mp3
Acciones: Abrir Videos -> panel:videos
Responde:
1. Entra a Próximos módulos → «Abrir Videos». Descargar: pega el enlace, elige el formato (720p recomendado, 1080p, 480p o solo audio MP3) y pulsa «Descargar». La primera vez se instala yt-dlp desde su página oficial. Descarga solo contenido propio, con licencia libre o con permiso del autor.
2. Dividir y comprimir: elige el video de la lista (o pega su ruta), indica cuántas partes y el máximo de MB por parte (vacío = sin límite) y pulsa «Dividir / comprimir». Las partes quedan del mismo largo.
3. Todo queda en `Extracciones/Videos` («Abrir carpeta Videos»).
- Si yt-dlp falla o el video sale cortado, pulsa «Actualizar yt-dlp»: YouTube cambia seguido. La app usa Node.js (o descarga Deno) porque YouTube lo exige para entregar los formatos completos.
- Si un video trae menos imagen que audio (grabaciones de transmisiones en vivo), al dividirlo se completa con negro para no perder audio.
