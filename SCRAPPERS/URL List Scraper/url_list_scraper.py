"""Genera menciones a partir de una lista de URLs pegadas a mano.

A diferencia de los demás scrapers (que buscan contenido dentro de una red
social a partir de un perfil), este módulo recibe URLs ya elegidas por la
persona: posts/reels de Instagram, posts de Facebook, o cualquier otra
página web (notas de prensa, etc.).

Para Instagram y Facebook detecta la red por el dominio y saca datos reales
del post: título/texto (el propio texto del post), usuario y seguidores de
la cuenta. Para cualquier otra URL, usa las etiquetas <meta> genéricas de la
página (og:title, og:description).

La lista puede mezclar cualquier tipo de enlace: cada uno se reconoce por su dominio y se trata con el método que le sirve.
La fecha de publicación sale de:
- Prensa / web: etiquetas de fecha de la página (article:published_time, datePublished de los datos estructurados, <time>...).
- Instagram: el código del enlace, que lleva dentro la hora de publicación.
- Facebook: la hora de creación del post, que solo aparece al abrirlo en un navegador (aparte y SIN sesión).
- YouTube: la API oficial con la clave de Configuración (canal y suscriptores incluidos); sin clave, la página del video.
Todas las fechas quedan en hora de Colombia, como el resto del Excel. Un enlace repetido se consulta una sola vez.

Lo demás se hace con peticiones HTTP normales (sin sesión): Instagram y Facebook publican sus datos en las etiquetas
<meta> para que otras redes generen la vista previa del enlace.

Como cualquier página puede venir en un formato distinto, no todas las URLs
van a traer todos los campos (algunos sitios no publican autor/fecha, o
Instagram/Facebook pueden bloquear una petición puntual) — eso es normal, y
la fila se guarda igual con lo que se haya podido sacar.
"""
import csv
import html
import importlib.util
import json
import random
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import requests


def _cargar_modulo_hermano(nombre_archivo: str):
    """Carga un módulo compartido de _sistema/ por ruta (mismo patrón
    en todos los scrapers) — evita duplicar lógica
    entre scrapers sin necesitar que _sistema/ sea un paquete instalable."""
    ruta = Path(__file__).resolve().parent.parent.parent / "_sistema" / nombre_archivo
    if ruta.exists():
        spec = importlib.util.spec_from_file_location(nombre_archivo[:-3], ruta)
    else:  # app empaquetada: _sistema/ va compilado dentro del ejecutable
        spec = importlib.util.find_spec(nombre_archivo[:-3])
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


parse_social_count = _cargar_modulo_hermano("formato_numeros.py").parse_social_count
texto_notas = _cargar_modulo_hermano("texto_notas.py")      # texto completo, periodista y medio de las notas de prensa

CAMPOS_CSV = ["url", "red", "dominio", "titulo", "texto", "texto_completo", "autor", "medio", "seguidores", "fecha", "extraido_en"]

# execute_selected_scraper() en vantia/jobs.py sobreescribe estas variables
# antes de llamar a main() (mismo patrón que el resto de scrapers).
URLS = []
ARCHIVO_SALIDA = "menciones_urls.csv"
YOUTUBE_API_KEY = ""          # la app la pone desde Configuración; sin clave se lee la página del video
TIMEOUT_SEGUNDOS = 15

# Instagram y Facebook sirven una versión "para vista previa de enlace" de
# sus páginas (con título, texto y seguidores reales) a peticiones con este
# tipo de user-agent — el mismo que usan ellos mismos cuando otra red pide
# generar una vista previa. Sin esto, ambas redes devuelven una página de
# login vacía. accept-language en inglés deja la redacción más predecible
# para las expresiones que se buscan más abajo (Followers/Likes).
_HEADERS_RED_SOCIAL = {
    "User-Agent": "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
    "Accept-Language": "en-US,en;q=0.9",
}

# Para cualquier otra página (prensa/web) un user-agent de navegador normal
# funciona bien y es lo esperado por la mayoría de sitios.
_HEADERS_WEB = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-419,es;q=0.9,en;q=0.8",
}

# Dos formas en que un sitio puede ordenar los atributos de un <meta>:
# property/name primero o content primero. Probamos ambas.
_META_RE_TEMPLATES = (
    r'<meta[^>]+(?:property|name)=["\']{0}["\'][^>]*content=["\']([^"\']*)["\']',
    r'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']{0}["\']',
)


def _extract_meta(html_text: str, key: str) -> str:
    for template in _META_RE_TEMPLATES:
        match = re.search(template.format(re.escape(key)), html_text, re.I)
        if match:
            return html.unescape(match.group(1)).strip()
    return ""


def _extract_title_tag(html_text: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.I | re.S)
    return html.unescape(match.group(1)).strip() if match else ""


def _limpiar_espacios(texto: str) -> str:
    return " ".join((texto or "").split())


def _descargar(url: str, headers: dict) -> str:
    """Devuelve el HTML de `url`, o "" si no se pudo descargar. Nunca lanza
    excepción: una URL caída no debe tumbar el resto del lote."""
    html_text, _ = _descargar_con_url_final(url, headers)
    return html_text


def _descargar_con_url_final(url: str, headers: dict) -> tuple:
    """Como _descargar, pero además devuelve la URL final tras seguir
    redirecciones (los links "compartir" de Facebook, share/r/ y share/p/,
    redirigen a la URL real del post/reel — la necesitamos para deducir la
    página dueña)."""
    try:
        resp = requests.get(url, headers=headers, timeout=TIMEOUT_SEGUNDOS)
        resp.raise_for_status()
        if "charset" not in (resp.headers.get("content-type") or "").lower():
            m = re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', resp.content[:4096], re.I)
            resp.encoding = m.group(1).decode() if m else (resp.apparent_encoding or "utf-8")
        return resp.text, resp.url
    except requests.RequestException:
        return "", ""


def _detectar_red(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if "instagram.com" in host:
        return "instagram"
    if "facebook.com" in host or "fb.watch" in host:
        return "facebook"
    if host.endswith("youtube.com") or host.endswith("youtu.be"):
        return "youtube"
    return "web"


# Seguidores ya consultados en esta corrida: muchas URLs de una lista suelen ser de la misma cuenta.
_SEGUIDORES_INSTAGRAM: dict = {}
_RUTAS_NO_USUARIO = {"p", "reel", "reels", "tv", "explore", "stories", "accounts", "direct"}


def _usuario_de_url_instagram(*urls: str) -> str:
    """Usuario dueño del post a partir de su enlace oficial: og:url siempre trae
    instagram.com/{usuario}/p/{código}/ (o /reel/), aunque el enlace pegado sea /p/{código}/."""
    for url in urls:
        match = re.search(r"instagram\.com/([\w.]+)/(?:p|reels?|tv)/", url or "", re.I)
        if match and match.group(1).lower() not in _RUTAS_NO_USUARIO:
            return match.group(1)
    return ""


_ALFABETO_SHORTCODE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_EPOCA_INSTAGRAM_MS = 1314220021721           # los ids de Instagram guardan la hora de publicación desde esta época
_HORA_COLOMBIA = timezone(timedelta(hours=-5))


def _fecha_de_shortcode(url: str) -> str:
    """Fecha y hora de publicación (hora de Colombia, como el resto del Excel) sacada del código del enlace: el id del
    post lleva dentro su marca de tiempo. Así cada post trae su fecha aunque Instagram no la muestre en la vista previa.
    Devuelve "" si el código no da una fecha creíble."""
    match = re.search(r"instagram\.com/(?:[\w.]+/)?(?:p|reels?|tv)/([A-Za-z0-9_-]+)", url or "", re.I)
    if not match or len(match.group(1)) < 9:          # los códigos reales de posts tienen 10-11 caracteres
        return ""
    numero = 0
    for letra in match.group(1):
        numero = numero * 64 + _ALFABETO_SHORTCODE.index(letra)
    momento_ms = (numero >> 23) + _EPOCA_INSTAGRAM_MS
    fecha = datetime.fromtimestamp(momento_ms / 1000, tz=timezone.utc)
    if not (datetime(2013, 1, 1, tzinfo=timezone.utc) <= fecha <= datetime.now(timezone.utc) + timedelta(days=1)):
        return ""
    return fecha.astimezone(_HORA_COLOMBIA).strftime("%Y-%m-%d %H:%M:%S")


def _seguidores_instagram(usuario: str) -> int:
    if usuario.lower() in _SEGUIDORES_INSTAGRAM:
        return _SEGUIDORES_INSTAGRAM[usuario.lower()]
    seguidores = 0
    perfil_html = _descargar(f"https://www.instagram.com/{usuario}/", _HEADERS_RED_SOCIAL)
    if perfil_html:
        perfil_desc = _extract_meta(perfil_html, "og:description")
        match_seguidores = re.search(r"([\d.,]+\s*[kKmMbB]?)\s*(?:Followers|Seguidores)", perfil_desc, re.I)
        if match_seguidores:
            seguidores = parse_social_count(match_seguidores.group(1))
    if seguidores:                                   # un fallo puntual no se recuerda: se reintenta en la próxima URL
        _SEGUIDORES_INSTAGRAM[usuario.lower()] = seguidores
    return seguidores


def _extraer_instagram(url: str) -> dict:
    html_text, url_final = _descargar_con_url_final(url, _HEADERS_RED_SOCIAL)
    if not html_text:
        return {}

    og_title = _extract_meta(html_text, "og:title")
    og_desc = _extract_meta(html_text, "og:description")

    # og:title real de un post: `{usuario} on Instagram: "{texto del post}"`
    caption = ""
    match = re.match(r'^(.+?)\s+on Instagram:\s*"(.*)"\s*\.?\s*$', og_title, re.S)
    if match:
        caption = match.group(2).strip()

    # og:description real: `{usuario} on {Mes} {día}, {año}: "{texto}".`, a
    # veces con un prefijo `{likes} likes, {comments} comments - ` antes del
    # usuario (algunas cuentas no muestran ese conteo, así que el prefijo no
    # siempre está — el patrón busca directamente "usuario on FechaCompleta:"
    # sin depender de que haya o no un "-" antes).
    # El usuario sale primero del enlace oficial (og:url); la descripción solo trae «likes, comments - usuario on…»
    # en algunos posts: en los demás es solo el texto, y antes eso dejaba la fila sin cuenta ni seguidores.
    usuario = _usuario_de_url_instagram(_extract_meta(html_text, "og:url"), url_final, url)
    if not usuario:
        match_usuario = re.search(r'([\w.]+)\s+on\s+[A-Za-z]+ \d{1,2},\s*\d{4}:\s*"', og_desc)
        if match_usuario:
            usuario = match_usuario.group(1).strip()
    if not caption:
        caption = og_title

    seguidores = _seguidores_instagram(usuario) if usuario else 0

    return {
        "titulo": _limpiar_espacios(caption),
        "texto": _limpiar_espacios(caption),
        "autor": usuario,
        "seguidores": seguidores or "",
        "fecha": _fecha_de_shortcode(url) or _fecha_de_shortcode(url_final),
    }


def _facebook_page_url(resolved_url: str, html_text: str) -> str:
    """Deduce la URL de la página/perfil dueño del post. Los links
    "compartir" de Facebook (share/r/, share/p/) no traen el usuario de la
    página en su propia URL, así que hace falta la URL ya resuelta (después
    de seguir la redirección) y a veces el HTML de la página. Se prueba en
    este orden:
    1. Un reel expone su "pageID" numérico dentro del HTML.
    2. Un post normal trae el usuario de la página como primer segmento de
       la ruta (facebook.com/{pagina}/posts/...).
    3. share/p/ termina resolviendo a story.php?...&id={numérico}.
    """
    match_page_id = re.search(r'"pageID":"(\d+)"', html_text)
    if match_page_id:
        return f"https://www.facebook.com/{match_page_id.group(1)}"

    parsed = urlparse(resolved_url)
    partes = [p for p in parsed.path.split("/") if p]
    if partes and partes[0].lower() == "login":
        # Facebook pidió entrar, pero el destino original (story.php?...&id={página}) viaja en "next".
        siguiente = parse_qs(parsed.query).get("next", [""])[0]
        return _facebook_page_url(siguiente, "") if siguiente and "/login" not in siguiente else ""
    ignorar = {"permalink.php", "story.php", "photo.php", "watch", "reel", "reels", "share", "groups"}
    if partes and partes[0].lower() not in ignorar:
        return f"https://www.facebook.com/{partes[0]}"

    page_id = parse_qs(parsed.query).get("id", [""])[0]
    if page_id:
        return f"https://www.facebook.com/{page_id}"
    return ""


def _facebook_autor(og_title: str, html_text: str) -> str:
    """El og:title normal de un post ES el nombre de la página ("Blu
    Radio"). Pero en reels/videos, og:title es en cambio
    "{vistas} · {reacciones} | {texto del post}" — ahí no sirve, así que se
    usa la etiqueta <title>, que para esos casos termina en "| Nombre de la
    Página". Se detecta por longitud/():  un nombre de página real es corto
    y no trae "|"."""
    if og_title and len(og_title) <= 80 and "|" not in og_title:
        return og_title.strip()
    title_tag = _extract_title_tag(html_text)
    if "|" in title_tag:
        return title_tag.rsplit("|", 1)[-1].strip()
    if " - " in title_tag:
        return title_tag.split(" - ", 1)[0].strip()
    return og_title.strip()


_PERFILES_FACEBOOK: dict = {}
_SEGUIDORES_FB = re.compile(r"([\d.,]+\s*(?:mil\b|millones?\b|[kKmMbB]\b)?)\s*(?:Followers|Seguidores|Me gusta|Likes)", re.I)


def _datos_perfil_facebook(perfil_html: str) -> tuple:
    """(nombre, seguidores) de la página: og:title "PrimerTiempo.CO | Cartagena" y og:description "... 95.631 seguidores · ..."."""
    match = _SEGUIDORES_FB.search(_extract_meta(perfil_html, "og:description"))
    nombre = _extract_meta(perfil_html, "og:title").split(" | ")[0].strip()
    return nombre, (parse_social_count(match.group(1)) if match else 0)


def _perfil_facebook(page_url: str) -> tuple:
    """Nombre y seguidores de la página dueña del post, una sola vez por página. Primero una descarga simple;
    si Facebook pide entrar, con el navegador sin sesión (la página pública sí abre sin cuenta)."""
    if page_url not in _PERFILES_FACEBOOK:
        nombre, seguidores = _datos_perfil_facebook(_descargar(page_url, _HEADERS_RED_SOCIAL) or "")
        if not seguidores:
            nombre2, seguidores = _datos_perfil_facebook(_NAVEGADOR.html(page_url))
            nombre = nombre or nombre2
        _PERFILES_FACEBOOK[page_url] = (nombre, seguidores)
    return _PERFILES_FACEBOOK[page_url]


def _datos_facebook(html_text: str, resolved_url: str) -> dict:
    """Arma la fila de un post de Facebook con su HTML (aunque sea la pantalla de "inicia sesión": el enlace a la página
    viaja en la URL de redirección) y los datos de la página dueña."""
    og_title = _extract_meta(html_text, "og:title")
    autor = _facebook_autor(og_title, html_text) if og_title else ""
    caption = _extract_meta(html_text, "og:description") or og_title
    seguidores = 0
    page_url = _facebook_page_url(resolved_url, html_text)
    if page_url:
        nombre_pagina, seguidores = _perfil_facebook(page_url)
        autor = autor or nombre_pagina
    return {
        "titulo": _limpiar_espacios(caption),
        "texto": _limpiar_espacios(caption),
        "autor": _limpiar_espacios(autor),
        "seguidores": seguidores or "",
    }


def _extraer_facebook(url: str) -> dict:
    html_text, resolved_url = _descargar_con_url_final(url, _HEADERS_RED_SOCIAL)
    if not html_text and not resolved_url:
        return {}
    return _datos_facebook(html_text or "", resolved_url or url)


# ============================================================================== fechas en hora de Colombia
def _normalizar_fecha(valor: str) -> str:
    """«2026-11-17T15:20:00Z», «2026-11-17T10:20:00-05:00», «2026-11-17», un timestamp unix... -> «2026-11-17 10:20:00»
    en hora de Colombia. "" si no se puede leer o la fecha no es creíble."""
    valor = (valor or "").strip()
    if not valor:
        return ""
    try:
        if re.fullmatch(r"\d{10}", valor):
            fecha = datetime.fromtimestamp(int(valor), tz=timezone.utc)
        else:
            texto = valor.replace("Z", "+00:00")
            texto = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", texto)           # +0000 -> +00:00
            fecha = datetime.fromisoformat(texto)
    except (ValueError, OverflowError):
        return ""
    if fecha.tzinfo:
        fecha = fecha.astimezone(_HORA_COLOMBIA)
    if not (2000 <= fecha.year and fecha.replace(tzinfo=None) <= datetime.now() + timedelta(days=2)):
        return ""
    return fecha.strftime("%Y-%m-%d %H:%M:%S")


_META_FECHA = ("article:published_time", "og:article:published_time", "datePublished", "publish-date", "publish_date", "pubdate",
               "date", "DC.date.issued", "dc.date", "sailthru.date", "parsely-pub-date", "article:modified_time", "og:updated_time")


def _fecha_de_la_version_normal(html_text: str, url: str) -> str:
    """Las páginas AMP (…?amp, /amp/) a veces no traen la fecha: se busca en la versión normal (link rel=canonical)."""
    m = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)', html_text or "", re.I) or \
        re.search(r'<link[^>]+href=["\']([^"\']+)["\'][^>]+rel=["\']canonical', html_text or "", re.I)
    canonica = m.group(1) if m else ""
    if not canonica or canonica.rstrip("/") == (url or "").rstrip("/"):
        return ""
    return _fecha_web(_descargar(canonica, _HEADERS_WEB))


def _fecha_web(html_text: str) -> str:
    """Fecha de publicación de una nota de prensa o página web: etiquetas <meta>, datos estructurados (JSON-LD) y <time>."""
    for clave in _META_FECHA:
        fecha = _normalizar_fecha(_extract_meta(html_text, clave))
        if fecha:
            return fecha
    for patron in (r'itemprop=["\']datePublished["\'][^>]*content=["\']([^"\']+)', r'content=["\']([^"\']+)["\'][^>]*itemprop=["\']datePublished',
                   r'"datePublished"\s*:\s*"([^"]+)"', r'"dateCreated"\s*:\s*"([^"]+)"', r'<time[^>]+datetime=["\']([^"\']+)'):
        for valor in re.findall(patron, html_text, re.I):
            fecha = _normalizar_fecha(html.unescape(valor))
            if fecha:
                return fecha
    return ""


# ============================================================================== Facebook: hora de creación del post
def _fecha_de_html_facebook(html_text: str) -> str:
    """La hora de creación del post aparece en los datos de la página abierta en un navegador (no en la vista previa)."""
    match = re.search(r'"creation_time"\s*:\s*(\d{10})', html_text or "")
    return _normalizar_fecha(match.group(1)) if match else ""


class _NavegadorSinSesion:
    """Navegador aparte y SIN sesión para abrir los posts de Facebook: la cuenta de Facebook de la app no se usa.
    Se abre solo si la lista trae enlaces de Facebook y se cierra al terminar."""

    def __init__(self):
        self._pw = self._navegador = self._contexto = self._pagina = None
        self.disponible = True
        self.url_final = ""                            # adonde terminó la última visita (aunque sea la pantalla de login)

    def _nuevo_contexto(self):
        if self._contexto is not None:
            self._contexto.close()
        self._contexto = self._navegador.new_context(locale="es-CO", timezone_id="America/Bogota", viewport={"width": 1280, "height": 900},
                                                     user_agent=_HEADERS_WEB["User-Agent"])
        self._pagina = self._contexto.new_page()

    def html(self, url: str) -> str:
        self.url_final = ""
        if not self.disponible:
            return ""
        try:
            if self._navegador is None:
                from playwright.sync_api import sync_playwright

                self._pw = sync_playwright().start()
                self._navegador = self._pw.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
                self._nuevo_contexto()
            for _ in range(2):
                self._pagina.goto(url, wait_until="domcontentloaded", timeout=30000)
                self._pagina.wait_for_timeout(4000)
                self.url_final = self._pagina.url
                if "/login" not in self._pagina.url:
                    return self._pagina.content()
                time.sleep(5)                          # Facebook pidió entrar: se reintenta una vez con un navegador limpio
                self._nuevo_contexto()
        except Exception as exc:
            print(f"(no se pudo abrir el post para leer su fecha: {str(exc)[:80]})", end=" ")
            if self._navegador is None:
                self.disponible = False
        return ""

    def cerrar(self):
        for cosa in (self._contexto, self._navegador):
            try:
                if cosa is not None:
                    cosa.close()
            except Exception:
                pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass
        self._pw = self._navegador = self._contexto = self._pagina = None


_NAVEGADOR = _NavegadorSinSesion()


def _completar_facebook(url: str, datos: dict) -> dict:
    """Abre el post en el navegador sin sesión para su fecha real; si la descarga simple no trajo la cuenta
    (Facebook la mandó a "inicia sesión"), la saca de lo que vio el navegador."""
    html_text = _NAVEGADOR.html(url)
    datos = dict(datos or {})
    datos["fecha"] = _fecha_de_html_facebook(html_text)
    if not datos.get("autor") or not datos.get("seguidores"):
        vistos = _datos_facebook(html_text, _NAVEGADOR.url_final or url) if (html_text or _NAVEGADOR.url_final) else {}
        for campo in ("titulo", "texto", "autor", "seguidores"):
            datos[campo] = datos.get(campo) or vistos.get(campo, "")
    time.sleep(random.uniform(2.0, 4.0))
    return datos


# ============================================================================== YouTube
_CANALES_YOUTUBE: dict = {}


def _id_youtube(url: str) -> str:
    match = re.search(r"(?:[?&]v=|youtu\.be/|/shorts/|/live/|/embed/)([\w-]{11})", url or "")
    return match.group(1) if match else ""


def _extraer_youtube_api(video_id: str) -> dict:
    respuesta = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=TIMEOUT_SEGUNDOS,
                             params={"part": "snippet,liveStreamingDetails", "id": video_id, "key": YOUTUBE_API_KEY})
    respuesta.raise_for_status()
    items = respuesta.json().get("items") or []
    if not items:
        return {}
    video = items[0]
    snippet = video.get("snippet") or {}
    # En una transmisión en vivo, la fecha que muestra YouTube es cuando empezó la emisión, no cuando se publicó la grabación.
    inicio = (video.get("liveStreamingDetails") or {}).get("actualStartTime") or snippet.get("publishedAt") or ""
    canal = snippet.get("channelId") or ""
    if canal and canal not in _CANALES_YOUTUBE:
        r = requests.get("https://www.googleapis.com/youtube/v3/channels", timeout=TIMEOUT_SEGUNDOS,
                         params={"part": "statistics", "id": canal, "key": YOUTUBE_API_KEY})
        estadisticas = ((r.json().get("items") or [{}])[0].get("statistics") or {}) if r.ok else {}
        _CANALES_YOUTUBE[canal] = 0 if estadisticas.get("hiddenSubscriberCount") else int(estadisticas.get("subscriberCount") or 0)
    descripcion = _limpiar_espacios(snippet.get("description") or "")
    return {"titulo": _limpiar_espacios(snippet.get("title") or ""), "texto": descripcion or _limpiar_espacios(snippet.get("title") or ""),
            "autor": snippet.get("channelTitle") or "", "seguidores": _CANALES_YOUTUBE.get(canal) or "", "fecha": _normalizar_fecha(inicio)}


def _extraer_youtube_pagina(url: str) -> dict:
    """Sin clave de API: lo que trae la página del video (fecha, canal y, si aparece, el número de suscriptores)."""
    html_text = _descargar(url, {**_HEADERS_WEB, "Accept-Language": "es-419,es;q=0.9"})
    if not html_text:
        return {}
    inicio = (re.search(r'"startTimestamp"\s*:\s*"([^"]+)"', html_text) or re.search(r'"publishDate"\s*:\s*"([^"]+)"', html_text)
              or re.search(r'"uploadDate"\s*:\s*"([^"]+)"', html_text))
    canal = re.search(r'"ownerChannelName"\s*:\s*"([^"]+)"', html_text)
    # YouTube suele poner {"accessibility":{...}} antes de simpleText: se busca en un tramo corto tras la etiqueta.
    subs = re.search(r'"subscriberCountText"\s*:\s*\{.{0,400}?"simpleText"\s*:\s*"([^"]+)"', html_text, re.S)
    titulo = _extract_meta(html_text, "og:title") or _extract_title_tag(html_text)
    return {"titulo": _limpiar_espacios(titulo), "texto": _limpiar_espacios(_extract_meta(html_text, "og:description")) or _limpiar_espacios(titulo),
            "autor": json.loads(f'"{canal.group(1)}"') if canal else "", "seguidores": parse_social_count(subs.group(1)) if subs else "",
            "fecha": _normalizar_fecha(inicio.group(1)) if inicio else ""}


def _extraer_youtube(url: str) -> dict:
    video_id = _id_youtube(url)
    if YOUTUBE_API_KEY and video_id:
        try:
            datos = _extraer_youtube_api(video_id)
            if datos:
                return datos
        except requests.RequestException as exc:
            print(f"(API de YouTube no respondió: {str(exc)[:60]}; se lee la página)", end=" ")
    return _extraer_youtube_pagina(url)


# ============================================================================== enlaces repetidos
def _clave_url(url: str) -> str:
    """Misma clave para el mismo contenido aunque el enlace cambie de parámetros (?igsh=, ?mibextid=...)."""
    red = _detectar_red(url)
    if red == "instagram":
        match = re.search(r"/(?:p|reels?|tv)/([A-Za-z0-9_-]+)", url)
        return f"ig:{match.group(1)}" if match else url
    if red == "youtube":
        return f"yt:{_id_youtube(url)}" if _id_youtube(url) else url
    if red == "facebook":
        return url.split("?")[0].rstrip("/")
    return url.strip()


def extraer_mencion(url: str) -> dict:
    """Descarga `url` y arma una fila con lo que se pueda sacar. Nunca lanza
    excepción por una URL individual: si falla, devuelve la fila con lo que
    se tenga (al menos la URL) para no perder el resto del lote."""
    red = _detectar_red(url)
    dominio = urlparse(url).netloc.replace("www.", "")
    fila = {
        "url": url,
        "red": red,
        "dominio": dominio,
        "titulo": "",
        "texto": "",
        "autor": "",
        "seguidores": "",
        "fecha": "",
        "extraido_en": datetime.now(_HORA_COLOMBIA).strftime("%Y-%m-%d %H:%M:%S"),   # hora de Colombia, como el resto del Excel
    }

    datos = {}
    if red == "instagram":
        datos = _extraer_instagram(url)
    elif red == "facebook":
        datos = _completar_facebook(url, _extraer_facebook(url))
    elif red == "youtube":
        datos = _extraer_youtube(url)
    else:
        html_text = _descargar(url, _HEADERS_WEB)
        if html_text:
            titulo = _extract_meta(html_text, "og:title") or _extract_title_tag(html_text)
            texto = _extract_meta(html_text, "og:description") or _extract_meta(html_text, "description")
            titulo, texto = _limpiar_espacios(titulo), _limpiar_espacios(texto)
            datos = {
                "titulo": titulo,
                "texto": texto,                                          # resumen -> Snippet
                "texto_completo": texto_notas.texto_completo(html_text, url, titulo, texto),   # toda la nota -> Full Text
                "autor": texto_notas.periodista(html_text),              # el periodista (vacío si el medio no lo dice)
                "medio": texto_notas.nombre_del_medio(html_text, url) or dominio,
                "fecha": _fecha_web(html_text) or _fecha_de_la_version_normal(html_text, url),
            }

    fila.update({k: v for k, v in datos.items() if v not in (None, "")})
    return fila


def guardar_csv(filas, archivo):
    Path(archivo).parent.mkdir(parents=True, exist_ok=True)
    with open(archivo, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CAMPOS_CSV)
        writer.writeheader()
        for fila in filas:
            writer.writerow(fila)
    print(f"\n✓ Guardado: {archivo} ({len(filas)} URLs)")


def main():
    print("=" * 60)
    print("Menciones desde lista de URLs — Vantia")
    print("=" * 60)
    if not URLS:
        print("\n⚠ No se pegó ninguna URL.")
        return

    print(f"\nURLs a procesar: {len(URLS)}")
    filas = []
    ya_leidas: dict = {}
    try:
        for i, url in enumerate(URLS, start=1):
            print(f"  [{i}/{len(URLS)}] {url}...", end=" ")
            clave = _clave_url(url)
            if clave in ya_leidas:
                fila = {**ya_leidas[clave], "url": url}
                filas.append(fila)
                print("repetido: se usan los datos de la primera vez")
                continue
            fila = extraer_mencion(url)
            ya_leidas[clave] = fila
            filas.append(fila)
            estado = []
            if fila.get("titulo"):
                estado.append("título")
            if fila.get("autor"):
                estado.append("usuario")
            if fila.get("seguidores"):
                estado.append("seguidores")
            if fila.get("fecha"):
                estado.append(f"fecha {fila['fecha']}")
            print("ok (" + ", ".join(estado) + ")" if estado else "sin metadatos (se guarda igual, solo con la URL)")
    finally:
        _NAVEGADOR.cerrar()

    sin_fecha = sum(1 for f in filas if not f.get("fecha"))
    if sin_fecha:
        print(f"\n⚠ {sin_fecha} enlace(s) sin fecha de publicación: en el Excel llevan la hora de captura. Revísalos.")
    guardar_csv(filas, ARCHIVO_SALIDA)


if __name__ == "__main__":
    main()
