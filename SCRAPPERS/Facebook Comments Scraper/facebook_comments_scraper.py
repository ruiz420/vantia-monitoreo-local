"""
Facebook Comments Scraper — Playwright + captura de red + fallback visual.

Objetivo:
    Extraer comentarios de URLs públicas de posts/videos/reels de Facebook
    usando la sesión/cookies locales guardadas en config_local.json.

Notas importantes:
    - Facebook cambia mucho su estructura interna. Por eso este scraper usa
      dos capas:
        1) Captura respuestas JSON/GraphQL reales que pasan por el navegador.
        2) Si la red no entrega suficiente, hace scroll y lee comentarios
           visibles como fallback.
    - No pretende ser tan estable como YouTube Data API; es un primer módulo
      operativo para integrarlo a la interfaz y luego afinarlo con casos reales.
"""

import asyncio
import base64
import csv
import hashlib
import unicodedata
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlencode, urlparse, urlsplit, urlunsplit

from playwright.async_api import async_playwright


def _cargar_boveda():
    """_sistema/boveda.py: las sesiones guardadas van cifradas con DPAPI (solo esta cuenta de Windows las abre)."""
    import importlib.util
    ruta = Path(__file__).resolve().parent.parent.parent / "_sistema" / "boveda.py"
    spec = importlib.util.spec_from_file_location("boveda", ruta) if ruta.exists() else importlib.util.find_spec("boveda")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


_boveda = _cargar_boveda()


PUBLICACIONES_A_EXTRAER = [
    "https://www.facebook.com/facebook/posts/10154009990506729",
]

ARCHIVO_SALIDA = f"comentarios_fb_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

COOKIES_RAW = ""
FB_DTSG = ""
LSD = ""
C_USER = ""
XS = ""
SESSION_PATH = Path("sesion_facebook") / "state.json"
BROWSER_ENGINE = "chrome"  # Principal para Facebook. Alternativas: "chromium", "firefox".
VIEWPORT_FACEBOOK = None
VIEWPORT_MINIMO_FACEBOOK = {"width": 1366, "height": 820}
ZOOM_OUT_PASOS = 1

HEADLESS = False
TIEMPO_MAX_POR_POST = 90
MAX_INTENTOS_SCROLL = 60
MAX_INTENTOS_SIN_NUEVOS = 12
INCLUIR_RESPUESTAS = True
ESPERA_RED_SEGUNDOS = 1.4

# Hook opcional para orquestación externa (p.ej. el modo "Posts + Comentarios"
# de visual_app.py). Si se asigna, se invoca así después de cada URL procesada:
#   PROGRESS_CALLBACK(indice_1_based, total, url, cantidad_comentarios, error_o_None)
# Por defecto es None y no cambia en nada el comportamiento normal del script.
PROGRESS_CALLBACK = None

CAMPOS_CSV = [
    "item_id", "item_nombre", "item_tipo", "comment_id", "comment_url",
    "autor", "perfil_url", "texto", "fecha", "likes", "extraido_en",
]


def limpiar_texto(value) -> str:
    return " ".join(str(value or "").replace("\u200b", " ").split())


def normalizar_url_facebook(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return url
    parsed = urlparse(url)
    if not parsed.scheme:
        url = "https://" + url
        parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host in {"fb.watch", "m.facebook.com", "mbasic.facebook.com"}:
        return url
    if "facebook.com" in host:
        return url
    return url


def url_de_comentario(post_url: str, comment_id: str) -> str:
    """URL propia de cada comentario. Todos los comentarios de un post salían con
    la URL del post y el sistema que carga el Excel los tomaba como uno solo.
    Facebook abre el comentario con ?comment_id=<id numérico>; los comentarios
    sin id numérico llevan comment_ref=<id interno>, que Facebook ignora."""
    partes = urlsplit(post_url or "")
    if re.search(r"/(posts|videos|reel|reels|watch)/", partes.path + "/"):
        consulta = ""  # el id del post va en la ruta; el resto es seguimiento
    else:
        quitar = {"comment_id", "reply_comment_id", "comment_ref", "__cft__[0]", "__tn__"}
        consulta = urlencode([(k, v) for k, v in parse_qsl(partes.query, keep_blank_values=True) if k not in quitar])
    base = urlunsplit((partes.scheme, partes.netloc, partes.path, consulta, ""))
    numerico = ""
    texto = str(comment_id or "")
    try:
        decodificado = base64.b64decode(texto + "=" * (-len(texto) % 4)).decode("utf-8", "ignore")
        encontrado = re.search(r"comment:\d+_(\d+)", decodificado)
        numerico = encontrado.group(1) if encontrado else ""
    except Exception:
        numerico = ""
    if not numerico and re.fullmatch(r"\d{8,}", texto):
        numerico = texto
    parametro = f"comment_id={numerico}" if numerico else f"comment_ref={quote(texto)}"
    return f"{base}{'&' if '?' in base else '?'}{parametro}"


def extraer_item_id(url: str) -> str:
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    for key in ("story_fbid", "fbid", "v", "comment_id"):
        if query.get(key):
            return query[key][0]

    patterns = [
        r"/posts/(pfbid[0-9A-Za-z]+)",
        r"/posts/(\d+)",
        r"/videos/(\d+)",
        r"/reel/(\d+)",
        r"/photo\.php.*?fbid=(\d+)",
        r"/permalink\.php.*?story_fbid=(\d+)",
        r"/(\d{8,})(?:[/?#]|$)",
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return hashlib.md5(url.encode("utf-8")).hexdigest()[:16]


def token_objetivo(url: str) -> str:
    """Token estable de la publicación que sobrevive a redirects de Facebook.

    Los permalinks modernos usan /posts/pfbid...; ese token se conserva aunque
    Facebook agregue ?comment_id= o tracking (__cft__, __tn__). Si la URL no
    aporta un token confiable devolvemos vacío (comportamiento permisivo).
    """
    parsed = urlparse(url or "")
    query = parse_qs(parsed.query)
    for key in ("story_fbid", "fbid", "v"):
        if query.get(key):
            return query[key][0]
    for pattern in (
        r"/posts/(pfbid[0-9A-Za-z]+)",
        r"/posts/(\d+)",
        r"/videos/(\d+)",
        r"/reel/(\d+)",
        r"fbid=(\d+)",
    ):
        match = re.search(pattern, url or "", re.I)
        if match:
            return match.group(1)
    return ""


def es_reel_url(url: str) -> bool:
    parsed = urlparse(url or "")
    return bool(re.search(r"/reel(?:/|$)|/watch", parsed.path, re.I) or parse_qs(parsed.query).get("v"))


def es_url_inicio_facebook(url: str) -> bool:
    """Detecta cuando Facebook nos mandó al inicio/feed, no a la publicación pedida."""
    parsed = urlparse(url or "")
    query = parse_qs(parsed.query)
    if query.get("story_fbid") or query.get("fbid") or query.get("v"):
        return False
    path = (parsed.path or "/").strip("/")
    if path in {"", "home", "watch", "reel"}:
        return True
    return bool(re.search(r"^(stories|notifications|groups|friends|marketplace)(?:/|$)", path, re.I))


def es_url_publicacion_facebook(url: str) -> bool:
    """Reconoce URLs que normalmente representan una publicación/video/foto concreto."""
    parsed = urlparse(url or "")
    path = parsed.path or ""
    query = parse_qs(parsed.query)
    if query.get("story_fbid") or query.get("fbid") or query.get("v"):
        return True
    return bool(re.search(
        r"/(posts|videos|reel|photos|photo|share|permalink\\.php|story\\.php|watch)(?:/|$)",
        path,
        re.I,
    ))


def url_sigue_siendo_objetivo(url_actual: str, post_url: str, post_id: str) -> bool:
    """Evita que el scraper capture comentarios del home u otra publicación.

    Instagram nos entrega endpoints más claros por shortcode. En Facebook, en
    cambio, el feed y los modales cargan GraphQL parecido; por eso validamos la
    página actual antes de aceptar red/DOM.
    """
    actual = url_actual or ""
    if es_url_inicio_facebook(actual):
        return False
    token = token_objetivo(post_url)
    if token and token in actual:
        return True
    if post_id and len(post_id) >= 8 and post_id in actual:
        return True
    if es_reel_url(post_url) and re.search(r"/reel(?:/|$)|/watch", urlparse(actual).path or "", re.I):
        # El visor de reels mantiene una ruta genérica sin el id; el script
        # bloquear_navegacion_a_otro_reel se encarga de evitar el derivo.
        return True

    # Si Facebook mantiene una vista modal sobre la URL de la publicación, suele
    # bastar con que siga siendo una URL de publicación y no el inicio.
    if es_url_publicacion_facebook(actual):
        return True
    return False


def objeto_balanceado(texto: str, inicio: int) -> "str | None":
    """Extrae el objeto JSON balanceado que abre en texto[inicio] == '{'."""
    profundidad = 0
    en_cadena = False
    escape = False
    limite = min(len(texto), inicio + 300000)
    for i in range(inicio, limite):
        c = texto[i]
        if escape:
            escape = False
            continue
        if c == "\\":
            escape = True
            continue
        if c == '"':
            en_cadena = not en_cadena
            continue
        if en_cadena:
            continue
        if c == "{":
            profundidad += 1
        elif c == "}":
            profundidad -= 1
            if profundidad == 0:
                return texto[inicio:i + 1]
    return None


AUTORES_BASURA = {
    "facebook", "buscar amigos", "no hay más publicaciones",
}


def extraer_comentarios_embebidos(texto: str, post_url: str, post_id: str, ts: str) -> List[Dict]:
    """Fuente 2026: comentarios incrustados como JSON dentro del HTML/XHR.

    Facebook ya no envía los comentarios iniciales por /api/graphql; llegan
    embebidos en blobs JSON con la firma {author:{name,id}, body:{text},
    created_time, id}. Este extractor los encuentra tanto en page.content()
    como en cuerpos de respuesta graphql (paginación 'Ver más comentarios').
    """
    rows: List[Dict] = []
    vistos: set = set()
    for match in re.finditer(r'"body"\s*:\s*\{"text"', texto or ""):
        retroceso = texto.rfind("{", max(0, match.start() - 400), match.start())
        if retroceso == -1:
            continue
        crudo = objeto_balanceado(texto, retroceso)
        if not crudo:
            continue
        try:
            obj = json.loads(crudo)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        autor_obj = obj.get("author")
        body_obj = obj.get("body")
        created = obj.get("created_time") or obj.get("creation_time")
        if not isinstance(autor_obj, dict) or not isinstance(body_obj, dict) or created is None:
            continue
        autor = limpiar_texto(autor_obj.get("name"))
        texto_comentario = limpiar_texto(body_obj.get("text"))
        if not autor or len(texto_comentario) < 2:
            continue
        if autor.lower() in AUTORES_BASURA:
            continue
        raw_id = limpiar_texto(obj.get("id") or obj.get("legacy_fbid"))
        comment_id = raw_id or ("emb_" + hashlib.md5(f"{autor}|{texto_comentario}".encode("utf-8")).hexdigest()[:18])
        if comment_id in vistos:
            continue
        vistos.add(comment_id)
        perfil = (
            limpiar_texto(autor_obj.get("url") or autor_obj.get("profile_url") or autor_obj.get("uri"))
        )
        actor_id = limpiar_texto(autor_obj.get("id"))
        if not perfil and actor_id and actor_id.isdigit():
            perfil = f"https://www.facebook.com/profile.php?id={actor_id}"
        feedback = obj.get("feedback") if isinstance(obj.get("feedback"), dict) else {}
        likes = 0
        for ruta in (
            ("reaction_count", "count"),
            ("reactions", "count"),
            ("reaction_count_reduced",),
        ):
            nodo = feedback
            ok = True
            for clave in ruta:
                nodo = nodo.get(clave) if isinstance(nodo, dict) else None
                if nodo is None:
                    ok = False
                    break
            if ok and isinstance(nodo, (int, float)):
                likes = int(nodo)
                break
        rows.append({
            "item_id": post_id,
            "item_nombre": post_url,
            "item_tipo": "post",
            "comment_id": comment_id,
            "comment_url": url_de_comentario(post_url, comment_id),
            "autor": autor,
            "perfil_url": limpiar_profile_url(perfil),
            "texto": texto_comentario,
            "fecha": fecha_desde_timestamp(created),
            "likes": likes,
            "extraido_en": ts,
        })
    return rows


def fecha_desde_timestamp(value) -> str:
    if value in (None, ""):
        return ""
    try:
        ts = int(float(value))
        while ts > 9_999_999_999:
            ts //= 1000
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return limpiar_texto(value)


def cookies_para_playwright(cookies_raw: str, c_user: str = "", xs: str = "") -> List[Dict]:
    """Convierte cookies pegadas desde DevTools al formato de Playwright."""
    cookies = []
    values: Dict[str, str] = {}

    for part in (cookies_raw or "").split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        value = value.strip()
        if name and value:
            values[name] = value

    if c_user:
        values["c_user"] = c_user.strip()
    if xs:
        values["xs"] = xs.strip()

    for name, value in values.items():
        cookies.append({
            "name": name,
            "value": value,
            "domain": ".facebook.com",
            "path": "/",
            "httpOnly": name in {"xs", "c_user", "datr", "fr"},
            "secure": True,
            "sameSite": "None",
        })
    return cookies


def text_from_any(value) -> str:
    """Busca un texto útil dentro de estructuras JSON variables de Facebook."""
    if isinstance(value, str):
        return limpiar_texto(value)
    if isinstance(value, dict):
        for key in ("text", "message", "body", "__html"):
            if key in value:
                text = text_from_any(value.get(key))
                if text:
                    return text
        ranges = value.get("ranges")
        if isinstance(ranges, list):
            texts = [text_from_any(r) for r in ranges]
            text = limpiar_texto(" ".join(t for t in texts if t))
            if text:
                return text
        for child in value.values():
            text = text_from_any(child)
            if text:
                return text
    if isinstance(value, list):
        for child in value:
            text = text_from_any(child)
            if text:
                return text
    return ""


def find_first_key(value, keys: Iterable[str]):
    keys = set(keys)
    if isinstance(value, dict):
        for key, child in value.items():
            if key in keys and child not in (None, ""):
                return child
        for child in value.values():
            found = find_first_key(child, keys)
            if found not in (None, ""):
                return found
    elif isinstance(value, list):
        for child in value:
            found = find_first_key(child, keys)
            if found not in (None, ""):
                return found
    return None


def extract_author(node: Dict) -> Dict[str, str]:
    for key in ("author", "comment_author", "owning_profile", "profile", "actor"):
        author = node.get(key)
        if isinstance(author, dict):
            name = limpiar_texto(author.get("name") or author.get("short_name") or author.get("title"))
            url = limpiar_texto(author.get("url") or author.get("profile_url") or author.get("uri"))
            if name:
                return {"name": name, "url": limpiar_profile_url(url)}
    return {"name": "", "url": ""}


def limpiar_profile_url(url: str) -> str:
    if not url:
        return ""
    if url.startswith("/"):
        return "https://www.facebook.com" + url
    return url


def extract_likes(node: Dict) -> int:
    for key in ("reaction_count", "like_count", "reactors", "likers"):
        value = node.get(key)
        try:
            if isinstance(value, dict):
                return int(value.get("count") or value.get("total_count") or 0)
            if value not in (None, ""):
                return int(value)
        except Exception:
            pass
    found = find_first_key(node, {"reaction_count", "like_count"})
    try:
        if isinstance(found, dict):
            return int(found.get("count") or 0)
        return int(found or 0)
    except Exception:
        return 0


def parse_graphql_payload(text: str) -> List[Dict]:
    """Facebook a veces devuelve JSON, NDJSON o prefijo anti-CSRF."""
    text = (text or "").strip()
    if not text:
        return []
    if text.startswith("for (;;);"):
        text = text[len("for (;;);"):].strip()

    payloads = []
    try:
        payloads.append(json.loads(text))
        return payloads
    except Exception:
        pass

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("for (;;);"):
            line = line[len("for (;;);"):].strip()
        try:
            payloads.append(json.loads(line))
        except Exception:
            continue
    return payloads


def node_looks_like_comment(node: Dict) -> bool:
    typename = limpiar_texto(node.get("__typename") or node.get("__isNode")).lower()
    if "comment" in typename:
        return True
    if node.get("comment_id") or node.get("legacy_comment_id"):
        return True
    if node.get("body") and any(k in node for k in ("author", "feedback", "created_time", "timestamp")):
        return True
    return False


def parse_comment_node(node: Dict, post_url: str, post_id: str, ts: str, tipo: str = "comentario") -> Optional[Dict]:
    texto = ""
    for key in ("body", "message", "comment_body", "text"):
        if key in node:
            texto = text_from_any(node.get(key))
            if texto:
                break
    if not texto:
        return None

    author = extract_author(node)
    autor = author.get("name") or ""
    perfil_url = author.get("url") or ""
    if not autor:
        return None

    raw_id = (
        node.get("id") or node.get("comment_id") or node.get("legacy_comment_id") or
        node.get("feedback_id") or ""
    )
    comment_id = limpiar_texto(raw_id)
    if not comment_id:
        comment_id = "json_" + hashlib.md5(f"{autor}|{texto}".encode("utf-8")).hexdigest()[:18]

    fecha = fecha_desde_timestamp(
        node.get("created_time") or node.get("timestamp") or node.get("creation_time")
    )

    numeric_comment_id = ""
    match = re.search(r"(\d{8,})", comment_id)
    if match:
        numeric_comment_id = match.group(1)
    comment_url = f"{post_url}{'&' if '?' in post_url else '?'}comment_id={quote(numeric_comment_id or comment_id)}"

    return {
        "item_id": post_id,
        "item_nombre": post_url,
        "item_tipo": "post",
        "comment_id": comment_id,
        "comment_url": comment_url,
        "autor": autor,
        "perfil_url": perfil_url,
        "texto": texto,
        "fecha": fecha,
        "likes": extract_likes(node),
        "extraido_en": ts,
        "_tipo": tipo,
    }


def collect_comments_from_json(payload, post_url: str, post_id: str, ts: str) -> List[Dict]:
    results = []

    def walk(value, depth=0):
        if depth > 28:
            return
        if isinstance(value, dict):
            if node_looks_like_comment(value):
                parsed = parse_comment_node(value, post_url, post_id, ts)
                if parsed:
                    results.append(parsed)
            for child in value.values():
                walk(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                walk(child, depth + 1)

    walk(payload)
    return results


async def cerrar_popups(page, modo_seguro_publicacion: bool = True):
    """Cierra avisos menores sin cerrar el post/modal objetivo.

    En Facebook una foto/post puede abrirse como visor modal encima del inicio.
    Presionar Escape o hacer click en cualquier botón "Cerrar" puede cerrar la
    publicación real y dejar la URL en el home. Por eso, para extracción usamos
    modo seguro: no se pulsa Escape ni botones genéricos de cerrar.
    """
    if not modo_seguro_publicacion:
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass

    textos_seguros = [
        "Ahora no",
        "Not now",
        "Más tarde",
        "Maybe later",
        "Aceptar todas",
        "Allow all cookies",
        "Permitir todas las cookies",
    ]
    for texto in textos_seguros:
        try:
            target = page.get_by_text(texto, exact=False).first
            if await target.count():
                await target.click(timeout=1200)
                await asyncio.sleep(0.4)
                return True
        except Exception:
            continue

    if modo_seguro_publicacion:
        return False

    for selector in [
        'div[aria-label="Cerrar"]',
        'div[aria-label="Close"]',
        '[aria-label="Cerrar"]',
        '[aria-label="Close"]',
    ]:
        try:
            element = await page.query_selector(selector)
            if element:
                await element.click(timeout=1200)
                await asyncio.sleep(0.4)
        except Exception:
            continue
    return False


async def ajustar_layout_facebook(page, aplicar_zoom: bool = True):
    """Ajusta la ventana/viewport para que Facebook deje visibles los controles.

    No usamos una medida única rígida: primero intentamos maximizar el navegador
    y luego calculamos un viewport suficiente según la pantalla disponible. En
    monitores pequeños bajamos un poco el zoom para que el panel de comentarios
    y los botones del modal queden clicables.
    """
    try:
        detected = await page.evaluate(
            """
            () => ({
              width: Math.max(window.screen?.availWidth || 0, window.outerWidth || 0, window.innerWidth || 0),
              height: Math.max(window.screen?.availHeight || 0, window.outerHeight || 0, window.innerHeight || 0)
            })
            """
        )
        width = int((detected or {}).get("width") or VIEWPORT_MINIMO_FACEBOOK["width"])
        height = int((detected or {}).get("height") or VIEWPORT_MINIMO_FACEBOOK["height"])
        width = max(VIEWPORT_MINIMO_FACEBOOK["width"], min(width, 1920))
        height = max(VIEWPORT_MINIMO_FACEBOOK["height"], min(height, 1080))
        await page.set_viewport_size({"width": width, "height": height})
        print(f"  Layout Facebook ajustado: {width}x{height}")
    except Exception:
        try:
            await page.set_viewport_size(VIEWPORT_MINIMO_FACEBOOK)
        except Exception:
            pass

    if aplicar_zoom:
        try:
            for _ in range(ZOOM_OUT_PASOS):
                await page.keyboard.press("Control+-")
                await asyncio.sleep(0.15)
        except Exception:
            pass

        # Respaldo para navegadores donde el atajo de zoom no aplique.
        try:
            await page.evaluate(
                """
                () => {
                  document.documentElement.style.zoom = '0.85';
                  if (document.body) document.body.style.zoom = '0.85';
                }
                """
            )
        except Exception:
            pass


async def bloquear_autoplay_reels(page):
    """Reduce el riesgo de que Facebook avance solo al siguiente reel."""
    try:
        await page.add_init_script(
            """
            (() => {
              const block = (event) => {
                const path = event.composedPath ? event.composedPath() : [];
                const isMedia = path.some(el => el && ['VIDEO', 'AUDIO'].includes(el.tagName));
                if (!isMedia) return;
                event.stopImmediatePropagation();
              };
              window.addEventListener('ended', block, true);
            })();
            """
        )
    except Exception:
        pass

    try:
        await page.evaluate(
            """
            () => {
              for (const video of Array.from(document.querySelectorAll('video'))) {
                video.loop = true;
                video.muted = true;
                video.pause();
                video.addEventListener('ended', () => {
                  try { video.currentTime = Math.max(0, video.duration - 0.4); } catch (_) {}
                  try { video.pause(); } catch (_) {}
                }, true);
              }
            }
            """
        )
    except Exception:
        pass


async def bloquear_navegacion_a_otro_reel(page, post_id: str):
    """Bloquea navegación cliente-side hacia reels diferentes al solicitado.

    Facebook Reels funciona como feed: con scroll/clicks accidentales puede hacer
    pushState a otro reel sin una navegación clásica. Para extracción necesitamos
    estabilidad, así que bloqueamos pushState/replaceState y clicks a otros reels.
    """
    if not post_id:
        return

    script = """
    (wantedId) => {
      window.__VANTIA_FB_REEL_ID = String(wantedId || '');
      if (!window.__VANTIA_FB_REEL_ID || window.__VANTIA_REEL_LOCK_INSTALLED) return;
      window.__VANTIA_REEL_LOCK_INSTALLED = true;

      const isOtherReel = (url) => {
        try {
          const absolute = new URL(String(url || ''), location.href).href;
          return /facebook\\.com\\/(reel|watch)/i.test(absolute) && !absolute.includes(window.__VANTIA_FB_REEL_ID);
        } catch (_) {
          return false;
        }
      };

      const originalPushState = history.pushState.bind(history);
      const originalReplaceState = history.replaceState.bind(history);
      history.pushState = function(state, title, url) {
        if (isOtherReel(url)) return;
        return originalPushState(state, title, url);
      };
      history.replaceState = function(state, title, url) {
        if (isOtherReel(url)) return;
        return originalReplaceState(state, title, url);
      };

      document.addEventListener('click', (event) => {
        const link = event.target && event.target.closest ? event.target.closest('a[href]') : null;
        if (link && isOtherReel(link.href)) {
          event.preventDefault();
          event.stopImmediatePropagation();
        }
      }, true);

      document.addEventListener('keydown', (event) => {
        if (['ArrowDown', 'ArrowUp', 'PageDown', 'PageUp', 'Space'].includes(event.code)) {
          const active = document.activeElement;
          const inInput = active && /INPUT|TEXTAREA|SELECT/.test(active.tagName || '');
          if (!inInput) {
            event.preventDefault();
            event.stopImmediatePropagation();
          }
        }
      }, true);

      document.addEventListener('wheel', (event) => {
        const path = event.composedPath ? event.composedPath() : [];
        const insideScrollable = path.some((el) => {
          if (!el || !el.getBoundingClientRect) return false;
          const rect = el.getBoundingClientRect();
          const isRightPanel = rect.left > (window.innerWidth || 1600) * 0.35 || rect.right > (window.innerWidth || 1600) * 0.70;
          return isRightPanel && el.scrollHeight > el.clientHeight + 80;
        });
        if (!insideScrollable) {
          event.preventDefault();
          event.stopImmediatePropagation();
        }
      }, { capture: true, passive: false });
    }
    """
    try:
        await page.add_init_script(script, post_id)
    except Exception:
        pass
    try:
        await page.evaluate(script, post_id)
    except Exception:
        pass


async def instalar_guardia_publicacion_objetivo(page, post_url: str, post_id: str):
    """Evita clicks/navegaciones accidentales hacia el home u otros posts.

    El bug observado en Facebook era: abre el post -> cae al inicio -> abre otra
    publicación del feed -> se cierra. La causa más común es que un click global
    sobre "Comentarios"/"Comentar" termina actuando sobre el feed que queda
    detrás del modal. Esta guardia no impide la navegación inicial, solo bloquea
    interacciones posteriores claramente ajenas al post objetivo.
    """
    wanted = token_objetivo(post_url) or post_id
    script = """
    ({wanted, originalUrl}) => {
      window.__VANTIA_FB_WANTED_POST = String(wanted || '');
      window.__VANTIA_FB_ORIGINAL_URL = String(originalUrl || '');
      if (window.__VANTIA_FB_POST_GUARD_INSTALLED) return;
      window.__VANTIA_FB_POST_GUARD_INSTALLED = true;

      const isFacebook = (url) => {
        try { return new URL(String(url || ''), location.href).hostname.includes('facebook.com'); }
        catch (_) { return false; }
      };
      const isUnsafeNavigation = (url) => {
        if (!url || !isFacebook(url)) return false;
        let u;
        try { u = new URL(String(url || ''), location.href); } catch (_) { return false; }
        const href = u.href;
        const path = (u.pathname || '/').replace(/^\\/+|\\/+$/g, '');
        const wantedId = window.__VANTIA_FB_WANTED_POST;
        if (wantedId && href.includes(wantedId)) return false;
        if (path === '' || ['home', 'home.php', 'watch', 'reel'].includes(path)) return true;
        if (/^(groups|friends|marketplace|notifications|stories|reels)(\\/|$)/i.test(path)) return true;
        if (/(\\/posts\\/|\\/videos\\/|\\/reel\\/|photo\\.php|story\\.php|permalink\\.php)/i.test(href)) {
          return Boolean(wantedId) && !href.includes(wantedId);
        }
        return false;
      };

      const originalPushState = history.pushState.bind(history);
      const originalReplaceState = history.replaceState.bind(history);
      history.pushState = function(state, title, url) {
        if (isUnsafeNavigation(url)) return;
        return originalPushState(state, title, url);
      };
      history.replaceState = function(state, title, url) {
        if (isUnsafeNavigation(url)) return;
        return originalReplaceState(state, title, url);
      };

      document.addEventListener('click', (event) => {
        const link = event.target && event.target.closest ? event.target.closest('a[href]') : null;
        if (link && isUnsafeNavigation(link.href)) {
          event.preventDefault();
          event.stopImmediatePropagation();
        }
      }, true);
    }
    """
    payload = {"wanted": wanted, "originalUrl": post_url}
    try:
        await page.add_init_script(script, payload)
    except Exception:
        pass
    try:
        await page.evaluate(script, payload)
    except Exception:
        pass


async def diagnosticar_superficie_publicacion(page, post_url: str, post_id: str) -> Dict:
    """Describe el contenedor más probable del post/modal activo.

    Se usa para depurar y para asegurar que los clicks sucedan dentro de la
    publicación, no en el menú lateral ni en el feed de inicio.
    """
    wanted = token_objetivo(post_url) or post_id
    try:
        return await page.evaluate(
            """
            (wanted) => {
              const vw = window.innerWidth || 1600;
              const vh = window.innerHeight || 900;
              const clean = (txt) => (txt || '').replace(/\\s+/g, ' ').trim();
              const visible = (el) => {
                const r = el.getBoundingClientRect();
                return r.width > 260 && r.height > 180 && r.bottom > 80 && r.top < vh && r.right > 240;
              };
              const containsWanted = (el) => {
                if (!wanted) return false;
                if ((el.innerText || '').includes(wanted)) return true;
                return Array.from(el.querySelectorAll('a[href]')).some(a => String(a.href || '').includes(wanted));
              };
              const candidates = Array.from(document.querySelectorAll('[role="dialog"], div[role="article"], main, [role="main"], section, div'))
                .filter(visible)
                .map((el, i) => {
                  const r = el.getBoundingClientRect();
                  const text = clean(el.innerText || '');
                  const hasComments = /comentarios|comments|responder|reply|comentar|comment/i.test(text);
                  const wantedScore = containsWanted(el) ? 300 : 0;
                  const dialogScore = /dialog/i.test(el.getAttribute('role') || '') ? 120 : 0;
                  const articleScore = /article/i.test(el.getAttribute('role') || '') ? 80 : 0;
                  const rightScore = r.left > vw * 0.25 ? 45 : 0;
                  const textScore = hasComments ? Math.min(180, 70 + text.length / 40) : 0;
                  const sizeScore = Math.min(90, (r.width * r.height) / 15000);
                  const rightPanelBonus = (r.left > vw * 0.55 && r.width > 220) ? 140 : 0;
                  const leftPenalty = r.right < vw * 0.35 ? -200 : 0;
                  return {
                    i, tag: el.tagName, role: el.getAttribute('role') || '',
                    score: wantedScore + dialogScore + articleScore + rightScore + rightPanelBonus + textScore + sizeScore + leftPenalty,
                    rect: {left: Math.round(r.left), top: Math.round(r.top), width: Math.round(r.width), height: Math.round(r.height)},
                    text: text.slice(0, 180)
                  };
                })
                .sort((a, b) => b.score - a.score);
              return candidates[0] || {};
            }
            """,
            wanted,
        ) or {}
    except Exception:
        return {}


async def click_en_superficie_publicacion(page, patrones: List[str], descripcion: str = "elemento") -> bool:
    """Hace click en texto/aria solo dentro del modal o publicación visible."""
    try:
        clicked = await page.evaluate(
            """
            ({patterns}) => {
              const vw = window.innerWidth || 1600;
              const vh = window.innerHeight || 900;
              const clean = (txt) => (txt || '').replace(/\\s+/g, ' ').trim();
              const regexes = patterns.map(p => new RegExp(p, 'i'));
              const visible = (el) => {
                const r = el.getBoundingClientRect();
                const style = window.getComputedStyle(el);
                return r.width > 4 && r.height > 4 && r.bottom > 0 && r.top < vh &&
                       r.right > 0 && r.left < vw && style.visibility !== 'hidden' && style.display !== 'none';
              };
              const wanted = window.__VANTIA_FB_WANTED_POST || '';
              const containsWanted = (el) => {
                if (!wanted) return false;
                if ((el.innerText || '').includes(wanted)) return true;
                return Array.from(el.querySelectorAll('a[href]')).some(a => String(a.href || '').includes(wanted));
              };
              const surfaceCandidates = Array.from(document.querySelectorAll('[role="dialog"], div[role="article"], main, [role="main"], section, div'))
                .filter(el => {
                  const r = el.getBoundingClientRect();
                  return r.width > 260 && r.height > 180 && r.bottom > 80 && r.top < vh && r.right > vw * 0.30;
                })
                .map(el => {
                  const r = el.getBoundingClientRect();
                  const text = clean(el.innerText || '');
                  const hasComments = /comentarios|comments|responder|reply|comentar|comment/i.test(text);
                  const rightPanelBonus = (r.left > vw * 0.55 && r.width > 220) ? 140 : 0;
                  const score =
                    (containsWanted(el) ? 300 : 0) +
                    (/dialog/i.test(el.getAttribute('role') || '') ? 120 : 0) +
                    (/article/i.test(el.getAttribute('role') || '') ? 80 : 0) +
                    (r.left > vw * 0.25 ? 45 : 0) +
                    rightPanelBonus +
                    (hasComments ? Math.min(180, 70 + text.length / 40) : 0) +
                    Math.min(90, (r.width * r.height) / 15000) +
                    (r.right < vw * 0.35 ? -200 : 0);
                  return {el, score};
                })
                .sort((a, b) => b.score - a.score);

              const roots = surfaceCandidates.length ? surfaceCandidates.map(x => x.el) : [document.body];
              for (const root of roots.slice(0, 3)) {
                const nodes = Array.from(root.querySelectorAll('div[role="button"], span, a, button, [aria-label]'));
                for (const node of nodes) {
                  if (!visible(node)) continue;
                  const label = clean(node.getAttribute('aria-label') || node.innerText || node.textContent || '');
                  if (!label || !regexes.some(rx => rx.test(label))) continue;
                  const r = node.getBoundingClientRect();
                  if (r.left < 180 || r.top < 0 || r.bottom > vh + 10) continue;
                  node.scrollIntoView({block: 'center', inline: 'nearest'});
                  node.click();
                  return {ok: true, label};
                }
              }
              return {ok: false, label: ''};
            }
            """,
            {"patterns": patrones},
        )
        if isinstance(clicked, dict) and clicked.get("ok"):
            print(f"  Click Facebook ({descripcion}): {clicked.get('label')}")
            await asyncio.sleep(0.8)
            return True
    except Exception:
        pass
    return False


async def activar_panel_comentarios(page):
    """En reels/videos fuerza la pestaña/panel de comentarios dentro del post activo."""
    return await click_en_superficie_publicacion(
        page,
        [
            r"^comentarios$",
            r"^comments$",
            r"^coment[aá]rios$",
            r"ver comentarios",
            r"ver coment[aá]rios",
            r"view comments",
        ],
        "panel comentarios",
    )


async def panel_comentarios_visible(page) -> bool:
    """Comprueba si el panel/lista de comentarios ya está abierto."""
    try:
        return bool(await page.evaluate(
            """
            () => {
              const txt = (document.body && document.body.innerText || '').replace(/\\s+/g, ' ');
              return /\\b(comentarios|comments|responder|reply|todos los comentarios|all comments)\\b/i.test(txt);
            }
            """
        ))
    except Exception:
        return False


async def abrir_comentarios_visibles(page):
    """Busca el botón/ícono de comentarios sin tocar posts del feed."""
    return await click_en_superficie_publicacion(
        page,
        [
            r"comentar",
            r"comment",
            r"coment[aá]rio",                     # portugués: «Comentário, 782 comentários»
            r"ver comentarios",
            r"ver coment[aá]rios",
            r"view comments",
        ],
        "abrir comentarios",
    )


async def mover_cursor_a_panel_comentarios(page):
    """Ubica el mouse sobre el lado derecho para que la rueda baje comentarios, no el video."""
    try:
        size = page.viewport_size or VIEWPORT_MINIMO_FACEBOOK
        x = max(900, int(size["width"] * 0.78))
        y = max(350, int(size["height"] * 0.52))
        await page.mouse.move(x, y)
    except Exception:
        pass


async def sigue_en_publicacion_objetivo(page, post_url: str, post_id: str) -> bool:
    """Valida que Facebook no haya navegado al inicio u otra publicación.

    Antes se hacía page.goto(post_url) para volver al reel original. Eso era
    peligroso porque reiniciaba la captura y podía crear el bucle que el usuario
    veía: avanza a otro reel -> recarga el original -> vuelve a empezar.
    Ahora solo detectamos el cambio y detenemos este post sin mezclar datos.
    """
    actual = page.url or ""
    if url_sigue_siendo_objetivo(actual, post_url, post_id):
        return True
    print("  ADVERTENCIA: Facebook salió de la publicación objetivo. Se detiene este post para no mezclar comentarios.")
    print(f"  URL esperada: {post_url}")
    print(f"  URL actual:   {actual}")
    return False


async def scroll_contenedor_comentarios(page) -> bool:
    """Baja el panel interno de comentarios sin usar la rueda global de la página.

    En Facebook Reels, page.mouse.wheel() puede mover el carrusel de reels en
    vez de bajar comentarios. Esta función busca el contenedor scrollable más
    probable del panel derecho y le aplica scroll directamente por JavaScript.
    """
    try:
        moved = await page.evaluate(
            """
            () => {
              const viewportW = window.innerWidth || document.documentElement.clientWidth || 1600;
              const viewportH = window.innerHeight || document.documentElement.clientHeight || 900;
              const limpiar = (txt) => (txt || '').replace(/\\s+/g, ' ').trim();
              const candidates = Array.from(document.querySelectorAll('div, section, main, [role="dialog"], [role="main"]'))
                .map((el) => {
                  const rect = el.getBoundingClientRect();
                  const style = window.getComputedStyle(el);
                  const scrollable = el.scrollHeight > el.clientHeight + 120;
                  const visible = rect.width > 240 && rect.height > 220 && rect.bottom > 120 && rect.top < viewportH;
                  const rightSide = rect.left > viewportW * 0.38 || rect.right > viewportW * 0.70;
                  const text = limpiar(el.innerText || '');
                  const hasCommentsText = /comentarios|comments|responder|reply|me gusta|like/i.test(text);
                  const overflowScore = /auto|scroll/i.test(style.overflowY || '') ? 60 : 0;
                  const roleScore = /dialog|main/i.test(el.getAttribute('role') || '') ? 40 : 0;
                  const textScore = hasCommentsText ? Math.min(80, text.length / 25) : 0;
                  const sideScore = rightSide ? 45 : 0;
                  const sizeScore = Math.min(80, (el.scrollHeight - el.clientHeight) / 20);
                  return { el, scrollable, visible, score: overflowScore + roleScore + textScore + sideScore + sizeScore };
                })
                .filter(x => x.scrollable && x.visible)
                .sort((a, b) => b.score - a.score);

              const target = candidates[0]?.el || document.scrollingElement || document.documentElement;
              const before = target.scrollTop;
              target.scrollBy({ top: 1250, left: 0, behavior: 'instant' });
              return Math.abs(target.scrollTop - before) > 5;
            }
            """
        )
        if moved:
            return True
    except Exception:
        pass

    # Respaldo: si no se encontró contenedor, usar rueda más corta encima del
    # panel derecho. Esto es menos estable, por eso queda como último recurso.
    try:
        await mover_cursor_a_panel_comentarios(page)
        await page.mouse.wheel(0, 850)
        return True
    except Exception:
        return False


async def navegar_a_publicacion_objetivo(page, post_url: str, post_id: str, intentos: int = 3) -> bool:
    """Abre la publicación y espera a que Facebook no quede en inicio/feed.

    Facebook a veces redirige al home por sesión vencida, enlaces /share
    intermedios, carga lenta o cambios de modal. Reintentamos en la misma
    ventana para evitar el efecto visual de cerrar/abrir el navegador.
    """
    redirigido_al_inicio = False
    for intento in range(1, intentos + 1):
        print(f"  Navegación Facebook intento {intento}/{intentos}: {post_url}")
        try:
            await page.goto(post_url, wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(2.5)
            await ajustar_layout_facebook(page, aplicar_zoom=True)
            await cerrar_popups(page, modo_seguro_publicacion=True)
            await bloquear_autoplay_reels(page)
            await instalar_guardia_publicacion_objetivo(page, post_url, post_id)
            if es_reel_url(post_url):
                await bloquear_navegacion_a_otro_reel(page, post_id)

            actual = page.url or ""
            print(f"  URL actual después de cargar: {actual}")
            if "login" in actual.lower():
                raise RuntimeError("Facebook redirigió a login. Actualiza la sesión de Facebook.")
            redirigido_al_inicio = es_url_inicio_facebook(actual) and not es_reel_url(post_url)
            if redirigido_al_inicio:
                print("  ADVERTENCIA: Facebook redirigió al inicio; no se reintentará para evitar abrir posts del feed.")
                break
            if url_sigue_siendo_objetivo(actual, post_url, post_id):
                superficie = await diagnosticar_superficie_publicacion(page, post_url, post_id)
                if superficie:
                    print(f"  Superficie Facebook objetivo: {superficie.get('role') or superficie.get('tag')} {superficie.get('rect')} score={superficie.get('score')}")
                return True

            # En enlaces compartidos Facebook puede resolver tarde el destino.
            await asyncio.sleep(2)
            actual = page.url or ""
            if url_sigue_siendo_objetivo(actual, post_url, post_id):
                return True
        except RuntimeError:
            raise
        except Exception as exc:
            print(f"  ADVERTENCIA: fallo navegando al post: {exc}")
        await asyncio.sleep(1.5)
    if redirigido_al_inicio:
        raise RuntimeError(
            "La publicación no está disponible: Facebook redirigió al inicio. "
            f"Posible URL antigua/borrada o sin permisos para verla: {post_url}"
        )
    return False


async def seleccionar_todos_los_comentarios(page):
    """Intenta cambiar de 'Más relevantes' a 'Todos los comentarios'."""
    opened = await click_en_superficie_publicacion(
        page,
        [
            r"m[aá]s relevantes",
            r"mais relevantes",
            r"most relevant",
            r"todos los comentarios",
            r"todos os coment[aá]rios",
            r"all comments",
        ],
        "orden comentarios",
    )
    if not opened:
        return

    # El menú puede quedar fuera del modal; aquí sí buscamos globalmente, pero
    # solo opciones exactas del menú, no botones genéricos del feed.
    try:
        opciones = await page.query_selector_all('div[role="menuitem"], [role="option"], span')
        for option in opciones[:160]:
            try:
                text = limpiar_texto(await option.inner_text()).lower()
                if re.fullmatch(r"(todos los comentarios|todos os coment[aá]rios|all comments)", text, re.I):
                    await option.click(timeout=1500)
                    await asyncio.sleep(0.8)
                    return
            except Exception:
                continue
    except Exception:
        pass


async def expandir_comentarios(page) -> int:
    clicks = 0
    patrones = [
        rf"ver m[aá]s comentarios",
        rf"ver comentarios anteriores",
        rf"m[aá]s comentarios",
        rf"view more comments",
        rf"more comments",
        rf"previous comments",
        rf"ver\s+\d+\s+(respuesta|respuestas)",
        rf"ver m[aá]s\s+(respuesta|respuestas)",
        rf"view\s+\d+\s+(reply|replies)",
        rf"view more\s+(reply|replies)",
        rf"ver mais coment[aá]rios",              # portugués
        rf"ver coment[aá]rios anteriores",
        rf"mais coment[aá]rios",
        rf"ver\s+\d+\s+(resposta|respostas)",
        rf"ver mais\s+(resposta|respostas)",
        rf"ver todas as\s+\d*\s*respostas",
    ]
    for _ in range(15):
        ok = await click_en_superficie_publicacion(page, patrones, "expandir comentarios")
        if not ok:
            break
        clicks += 1
        await asyncio.sleep(0.35)
    return clicks


async def capturar_dom(page, post_url: str, post_id: str, ts: str) -> List[Dict]:
    """Fallback visual. Puede capturar menos que la red, pero evita CSV vacío."""
    raw = await page.evaluate(
        """
        () => {
          const limpiar = (txt) => (txt || '').replace(/\\s+/g, ' ').trim();
          const ignore = /^(me gusta|curtir|responder|compartir|compartilhar|editar|editado|ver traducci[oó]n|ver tradu[cç][aã]o|ocultar|ocultar tradu[cç][aã]o|like|reply|share|edited|follow|seguir)$/i;
          const junkAuthor = /^(buscar amigos|facebook|marketplace|grupos|reels|recuerdos|guardado|eventos|feeds|mensajes|notifications|amigos)$/i;
          const junkText = /no hay m[aá]s publicaciones|agrega amigos|publicaciones del feed|crear una publicaci[oó]n/i;
          const isPostLink = (href) => /(\\/posts\\/|\\/videos\\/|\\/reel\\/|\\/watch\\/|photo\\.php|story\\.php|permalink\\.php)/i.test(href || '');
          const escapeRx = (txt) => String(txt || '').replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&');
          const cleanCommentText = (full, authorName) => {
            let text = limpiar(full);
            if (authorName) {
              text = text.replace(new RegExp('^' + escapeRx(authorName) + '\\\\s*'), '');
            }
            text = text
              .replace(/^·?\\s*(hace\\s+|há\\s+)?\\d+\\s*(segundos?|seg|minutos?|min|horas?|hrs?|h|d[ií]as?|d|semanas?|sem|meses|mes|a[ñn]os?|seconds?|minutes?|hours?|days?|weeks?|months?|years?|s|w|y)(?![a-záéíóúñ])\\.?\\s*/i, '')
              .replace(/\\b(me gusta|like)\\b\\s*\\d*\\s*/ig, ' ')
              .replace(/\\b(responder|reply)\\b\\s*\\d*\\s*/ig, ' ')
              .replace(/\\b(ver|view)\\s+\\d+\\s+(respuesta|respuestas|resposta|respostas|reply|replies)\\b.*$/ig, ' ')
              .replace(/\\b(curtir|ver tradu[cç][aã]o)\\b\\s*\\d*\\s*/ig, ' ')
              .replace(/\\b(ver m[aá]s|ver mais|see more)\\b/ig, ' ')
              .replace(/\\s+/g, ' ')
              .trim();
            return text;
          };
          const vw = window.innerWidth || 1600;
          const vh = window.innerHeight || 900;
          const wanted = window.__VANTIA_FB_WANTED_POST || '';
          const visible = (el) => {
            const r = el.getBoundingClientRect();
            return r.width > 260 && r.height > 180 && r.bottom > 80 && r.top < vh && r.right > vw * 0.30;
          };
          const containsWanted = (el) => {
            if (!wanted) return false;
            if ((el.innerText || '').includes(wanted)) return true;
            return Array.from(el.querySelectorAll('a[href]')).some(a => String(a.href || '').includes(wanted));
          };
          const surfaces = Array.from(document.querySelectorAll('[role="dialog"], main, [role="main"], section, div[role="article"], div'))
            .filter(visible)
            .map(el => {
              const r = el.getBoundingClientRect();
              const text = limpiar(el.innerText || '');
              const hasComments = /comentarios|comments|responder|reply|comentar|comment/i.test(text);
              const rightPanelBonus = (r.left > vw * 0.55 && r.width > 220) ? 140 : 0;
              const score =
                (containsWanted(el) ? 300 : 0) +
                (/dialog/i.test(el.getAttribute('role') || '') ? 120 : 0) +
                (/article/i.test(el.getAttribute('role') || '') ? 80 : 0) +
                (r.left > vw * 0.25 ? 45 : 0) +
                rightPanelBonus +
                (hasComments ? Math.min(180, 70 + text.length / 40) : 0) +
                Math.min(90, (r.width * r.height) / 15000) +
                (r.right < vw * 0.35 ? -200 : 0);
              return {el, score};
            })
            .sort((a, b) => b.score - a.score);
          const root = surfaces[0]?.el || document.body;
          const articles = Array.from(root.querySelectorAll('div[role="article"]'));
          const out = [];
          const seen = new Set();

          for (const article of articles) {
            const full = limpiar(article.innerText);
            if (!full || full.length < 4) continue;

            const links = Array.from(article.querySelectorAll('a[href]'))
              .map(a => ({ text: limpiar(a.innerText), href: a.href || a.getAttribute('href') || '' }))
              .filter(x => x.text && x.href && x.href.includes('facebook.com'));

            const aria = limpiar(article.getAttribute('aria-label') || '');
            const ariaAuthor = (
              aria.match(/^Comentario de (.+?) hace\\b/i) ||
              aria.match(/^Coment[aá]rio de (.+?) h[aá]\\b/i) ||
              aria.match(/^Comment by (.+?)\\b/i)
            );
            const author = links.find(x => !isPostLink(x.href) && !junkAuthor.test(x.text));
            const authorName = limpiar((ariaAuthor && ariaAuthor[1]) || (author && author.text) || '');
            if (!authorName) continue;
            if (junkAuthor.test(authorName)) continue;
            if (junkText.test(full)) continue;

            const candidates = Array.from(article.querySelectorAll('div[dir="auto"], span[dir="auto"]'))
              .map(el => limpiar(el.innerText || el.textContent || ''))
              .filter(Boolean)
              .filter(line => line !== authorName)
              .filter(line => !ignore.test(line))
              .filter(line => !/^(hace\\s+|há\\s+)?\\d+\\s*(segundos?|seg|minutos?|min|horas?|hrs?|h|d[ií]as?|d|semanas?|sem|meses|mes|a[ñn]os?|seconds?|minutes?|hours?|days?|weeks?|months?|years?|s|w|y)\\.?$/i.test(line))
              .filter(line => !/^(autor|fan destacado|top fan)$/i.test(line))
              .map(line => cleanCommentText(line, authorName))
              .filter(line => line && line.length >= 2 && line !== authorName);

            let text = candidates.sort((a, b) => b.length - a.length)[0] || cleanCommentText(full, authorName);
            if (!text) continue;
            if (text === authorName) continue;

            const key = `${authorName}|${text}`;
            if (seen.has(key)) continue;
            seen.add(key);

            // Marca de tiempo que Facebook pone junto al comentario («5 h», «1 d», «2 sem»): da su fecha aproximada.
            const relRx = /^(hace\\s+|há\\s+)?\\d+\\s*(segundos?|seg|minutos?|min|horas?|hrs?|h|d[ií]as?|d|semanas?|sem|meses|mes|a[ñn]os?|seconds?|minutes?|hours?|days?|weeks?|months?|years?|s|w|y)\\.?$/i;
            const relativo = Array.from(article.querySelectorAll('a, span'))
              .map(el => limpiar(el.innerText || el.textContent || ''))
              .find(t => relRx.test(t)) || '';

            out.push({
              autor: authorName,
              perfil_url: author ? author.href : '',
              texto: text,
              fecha: '',
              relativo: relativo,
              likes: 0
            });
          }
          return out;
        }
        """
    )

    rows = []
    for item in raw or []:
        autor = limpiar_texto(item.get("autor"))
        texto = limpiar_texto(item.get("texto"))
        if not autor or not texto or texto_es_fecha(texto):
            continue
        comment_id = "dom_" + hashlib.md5(f"{post_id}|{autor}|{texto}".encode("utf-8")).hexdigest()[:18]
        rows.append({
            "item_id": post_id,
            "item_nombre": post_url,
            "item_tipo": "post",
            "comment_id": comment_id,
            "comment_url": url_de_comentario(post_url, comment_id),
            "autor": autor,
            "perfil_url": limpiar_profile_url(item.get("perfil_url") or ""),
            "texto": texto,
            "fecha": item.get("fecha") or fecha_de_marca_relativa(item.get("relativo") or ""),
            "likes": item.get("likes") or 0,
            "extraido_en": ts,
        })
    return rows


_MARCA_RELATIVA = re.compile(
    r"^(?:hace\s+|há\s+)?(\d+)\s*(segundos?|seg|seconds?|s|minutos?|min|minutes?|horas?|hrs?|hours?|h|"
    r"d[ií]as?|days?|d|semanas?|sem|weeks?|w|meses|mes|months?|a[ñn]os?|a|years?|y)\.?$", re.IGNORECASE)
# De la más específica a la menos: «sem» antes que «s», «mes» antes que «m».
_SEGUNDOS_POR_UNIDAD = (("sem", 604800), ("seg", 1), ("second", 1), ("min", 60), ("mes", 2592000), ("month", 2592000),
                        ("hora", 3600), ("hr", 3600), ("hour", 3600), ("h", 3600), ("d", 86400), ("week", 604800), ("w", 604800),
                        ("a", 31536000), ("year", 31536000), ("y", 31536000), ("s", 1))


def fecha_de_marca_relativa(marca: str, ahora: Optional[datetime] = None) -> str:
    """«5 h» / «1 d» / «2 sem» / «hace 3 días» -> fecha aproximada (hora local) restándola al momento de la captura.
    Precisión de día: alcanza para filtrar «de ayer a hoy». "" si no es una marca de tiempo."""
    m = _MARCA_RELATIVA.match((marca or "").strip())
    if not m:
        return ""
    unidad = m.group(2).lower()
    segundos = next((s for prefijo, s in _SEGUNDOS_POR_UNIDAD if unidad.startswith(prefijo)), None)
    if segundos is None:
        return ""
    from datetime import timedelta

    momento = (ahora or datetime.now()) - timedelta(seconds=int(m.group(1)) * segundos)
    return momento.strftime("%Y-%m-%d %H:%M:%S")


# Fecha larga que Facebook pone como texto emergente de la hora del comentario («· Quinta, 5 de novembro de 2026 às 10:12»,
# «jueves, 5 de noviembre», «Thursday, November 5»): si la lectura de la pantalla la toma como texto, no es un comentario.
_FECHA_LARGA = re.compile(
    r"^[·•\s]*(lunes|martes|mi[ée]rcoles|jueves|viernes|s[áa]bado|domingo|segunda|ter[çc]a|quarta|quinta|sexta|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)(-feira)?\s*,?\s+(\d{1,2}\s+(de\s+)?[a-zçñ]+|[a-z]+\s+\d{1,2})\b",
    re.IGNORECASE)


def texto_es_fecha(texto: str) -> bool:
    return bool(_FECHA_LARGA.match(limpiar_texto(texto)))


def normalizar_para_comparar(texto: str) -> str:
    """Minúsculas, sin tildes, sin emojis ni signos: «Felicitaciones 👏👏» y «Felicitaciones» quedan iguales."""
    texto = unicodedata.normalize("NFD", limpiar_texto(texto).lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return " ".join(re.findall(r"[a-z0-9ñ]+", texto))


def _mismo_comentario_ya_guardado(destino: Dict[str, Dict], autor: str, texto: str) -> Optional[str]:
    """Clave de un comentario ya guardado del mismo autor con el mismo texto (sin contar emojis, signos ni lo que la
    pantalla corta con «Ver más»), o None."""
    autor_n, texto_n = normalizar_para_comparar(autor), normalizar_para_comparar(texto)
    for clave, previo in destino.items():
        if normalizar_para_comparar(previo.get("autor")) != autor_n:
            continue
        previo_n = normalizar_para_comparar(previo.get("texto"))
        if previo_n == texto_n or (min(len(previo_n), len(texto_n)) >= 4 and (previo_n in texto_n or texto_n in previo_n)):
            return clave
    return None


def publicacion_de_comentario(comment_id: str) -> str:
    """Id numérico de la publicación a la que pertenece un comentario ("" si no se puede saber).
    Facebook arma el id como base64 de "comment:<publicacion>_<comentario>"."""
    crudo = unquote(str(comment_id or "")).strip()
    if not crudo or crudo.startswith("dom_"):
        return ""
    try:
        texto = base64.b64decode(crudo + "=" * (-len(crudo) % 4)).decode("utf-8", "ignore")
    except Exception:
        return ""
    m = re.match(r"comment:(\d+)_\d+", texto)
    return m.group(1) if m else ""


def ids_de_la_publicacion(html_text: str, post_id: str) -> set:
    """Ids numéricos que identifican la publicación abierta: el del enlace y, en reels/videos, el post_id cuyo
    top_level_post_id es el del enlace (los comentarios de un reel cuelgan de ese post_id, no del id del video)."""
    ids = {post_id} if re.fullmatch(r"\d+", str(post_id or "")) else set()
    for m in re.finditer(r'"post_id":"(\d+)","tracking":"\{\\"top_level_post_id\\":\\"(\d+)\\"', html_text or ""):
        if m.group(2) in ids:
            ids.add(m.group(1))
    return ids


def solo_de_la_publicacion(capturados: Dict[str, Dict], ids_validos: set) -> int:
    """Quita los comentarios que, por su id, son de OTRA publicación. Solo actúa si al menos un comentario coincide con
    la publicación objetivo (si no se pudo identificar, no se descarta nada). Devuelve cuántos quitó."""
    if not ids_validos:
        return 0
    de_cada = {clave: publicacion_de_comentario(fila.get("comment_id") or clave) for clave, fila in capturados.items()}
    if not any(pub in ids_validos for pub in de_cada.values()):
        return 0
    ajenos = [clave for clave, pub in de_cada.items() if pub and pub not in ids_validos]
    for clave in ajenos:
        del capturados[clave]
    return len(ajenos)


# Pedazos que quedaban de una fecha relativa mal cortada: «1 día» -> «ía», «2 días» -> «ías», «1 sem» -> «em».
_FRAGMENTO_DE_FECHA = re.compile(r"(?:[ií]as?|em|emanas?|oras?|inutos?|eg|[ñn]os?)(?:\s*\W?\s*\w?\W?)?", re.IGNORECASE)


def es_fragmento_de_fecha(texto: str) -> bool:
    return bool(_FRAGMENTO_DE_FECHA.fullmatch((texto or "").strip()))


def agregar_resultados(destino: Dict[str, Dict], rows: Iterable[Dict]) -> int:
    """Suma comentarios sin repetir. Los que llegan por la red traen su id real; los que se leen de la pantalla llevan
    un id «dom_…» inventado, así que no basta comparar ids: si uno de pantalla coincide en autor y texto con uno ya
    guardado, se descarta, y si llega por la red uno que ya estaba solo «de pantalla», lo reemplaza (trae fecha y likes)."""
    nuevos = 0
    for row in rows:
        texto = limpiar_texto(row.get("texto"))
        autor = limpiar_texto(row.get("autor"))
        if not texto or not autor:
            continue
        if len(texto) < 2:
            continue
        if str(row.get("comment_id") or "").startswith("dom_") and es_fragmento_de_fecha(texto):
            continue                                   # leído de la pantalla y es solo un pedazo de la fecha
        key = row.get("comment_id") or hashlib.md5(f"{autor}|{texto}".encode("utf-8")).hexdigest()
        if key in destino:
            continue
        igual = _mismo_comentario_ya_guardado(destino, autor, texto)
        if igual is not None:
            if str(key).startswith("dom_"):
                continue
            if str(igual).startswith("dom_"):
                del destino[igual]
                nuevos -= 1
        row = {field: row.get(field, "") for field in CAMPOS_CSV}
        destino[key] = row
        nuevos += 1
    return nuevos


async def procesar_publicacion(context, url: str, ts: str) -> List[Dict]:
    post_url = normalizar_url_facebook(url)
    post_id = extraer_item_id(post_url)
    capturados: Dict[str, Dict] = {}

    page = await context.new_page()
    await bloquear_autoplay_reels(page)

    async def procesar_response(response):
        try:
            if "facebook.com" not in response.url:
                return
            if not url_sigue_siendo_objetivo(page.url, post_url, post_id):
                return
            if not any(part in response.url for part in ("/api/graphql", "graphql", "ufi", "comment")):
                return
            text = await response.text()
            rows = []
            payloads = parse_graphql_payload(text)
            for payload in payloads:
                rows.extend(collect_comments_from_json(payload, post_url, post_id, ts))
            # Firma 2026: blobs {author,body,created_time} también viajan en XHR
            # de paginación ("Ver más comentarios"), no solo en el HTML inicial.
            rows.extend(extraer_comentarios_embebidos(text, post_url, post_id, ts))
            nuevos = agregar_resultados(capturados, rows)
            if nuevos:
                print(f"    +{nuevos} por red (total: {len(capturados)})")
        except Exception:
            return

    page.on("response", lambda response: asyncio.create_task(procesar_response(response)))

    print("-" * 60)
    print(f"Procesando Facebook: {post_url}")

    if es_reel_url(post_url):
        await bloquear_navegacion_a_otro_reel(page, post_id)
        await bloquear_autoplay_reels(page)

    abierto = await navegar_a_publicacion_objetivo(page, post_url, post_id, intentos=3)

    if "login" in page.url.lower():
        await page.close()
        raise RuntimeError("Facebook redirigió a login. Actualiza cookies de Facebook en Configuración.")

    if not abierto:
        actual = page.url or ""
        await page.close()
        raise RuntimeError(
            "Facebook no abrió la publicación solicitada; quedó en otra vista "
            f"({actual}). Revisa que la URL sea directa del post/reel y que la sesión tenga permiso para verla."
        )

    await activar_panel_comentarios(page)
    if not await panel_comentarios_visible(page):
        await abrir_comentarios_visibles(page)
    await seleccionar_todos_los_comentarios(page)
    await mover_cursor_a_panel_comentarios(page)

    ids_validos = set()
    # Primer barrido del HTML inicial: Facebook entrega los primeros
    # comentarios incrustados sin necesidad de scroll ni XHR.
    try:
        html_inicial = await page.content()
        # Un enlace de compartir (share/r/...) no trae el id: se toma también de la página ya abierta (reel/<id>).
        ids_validos = ids_de_la_publicacion(html_inicial, post_id) | ids_de_la_publicacion(html_inicial, extraer_item_id(page.url or ""))
        embebidos = extraer_comentarios_embebidos(html_inicial, post_url, post_id, ts)
        nuevos_emb = agregar_resultados(capturados, embebidos)
        if nuevos_emb:
            print(f"    +{nuevos_emb} embebidos HTML (total: {len(capturados)})")
    except Exception as exc:
        print(f"  ADVERTENCIA: extracción embebida inicial falló: {exc}")

    sin_nuevos = 0
    start = datetime.now()
    for intento in range(1, MAX_INTENTOS_SCROLL + 1):
        if not await sigue_en_publicacion_objetivo(page, post_url, post_id):
            break
        await bloquear_autoplay_reels(page)
        before = len(capturados)

        await expandir_comentarios(page)

        # Fuente 1: JSON incrustado en el HTML vivo (comentarios iniciales y
        # los que Facebook renderiza server-side al paginar).
        try:
            html_vivo = await page.content()
            embebidos = extraer_comentarios_embebidos(html_vivo, post_url, post_id, ts)
            nuevos_emb = agregar_resultados(capturados, embebidos)
            if nuevos_emb:
                print(f"    +{nuevos_emb} embebidos HTML (total: {len(capturados)})")
        except Exception as exc:
            print(f"  ADVERTENCIA: extracción embebida falló: {exc}")

        dom_rows = await capturar_dom(page, post_url, post_id, ts)
        nuevos_dom = agregar_resultados(capturados, dom_rows)
        if nuevos_dom:
            print(f"    +{nuevos_dom} visibles (total: {len(capturados)})")

        await scroll_contenedor_comentarios(page)
        await asyncio.sleep(ESPERA_RED_SEGUNDOS)

        if not await sigue_en_publicacion_objetivo(page, post_url, post_id):
            break

        if len(capturados) == before:
            sin_nuevos += 1
        else:
            sin_nuevos = 0

        # Página vacía (permalink borrado/privado): no insistan 60 veces.
        if len(capturados) == 0 and sin_nuevos >= 2:
            try:
                articulos = await page.evaluate(
                    "() => document.querySelectorAll('div[role=\"article\"]').length"
                )
                if not articulos:
                    print("  ADVERTENCIA: la vista no contiene la publicación (posible post borrado/privado).")
                    break
            except Exception:
                pass

        print(f"  Scroll {intento}/{MAX_INTENTOS_SCROLL} | comentarios={len(capturados)} | sin nuevos={sin_nuevos}")

        if sin_nuevos >= MAX_INTENTOS_SIN_NUEVOS:
            break
        if (datetime.now() - start).total_seconds() > TIEMPO_MAX_POR_POST:
            print("  INFO: Tiempo máximo por publicación alcanzado.")
            break

    await page.close()
    ajenos = solo_de_la_publicacion(capturados, ids_validos)
    if ajenos:
        print(f"  INFO: se descartaron {ajenos} comentarios de otra publicación (Facebook precarga el siguiente reel).")
    print(f"OK Total Facebook extraídos: {len(capturados)}")
    return list(capturados.values())


async def main():
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    all_rows: List[Dict] = []
    errores_por_url: Dict[str, str] = {}

    async with async_playwright() as p:
        engine = (BROWSER_ENGINE or "chrome").strip().lower()
        if engine == "firefox":
            browser = await p.firefox.launch(headless=HEADLESS)
            print("OK Navegador Facebook comentarios: Firefox")
        else:
            launch_args = [
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--start-maximized",
                "--disable-features=CalculateNativeWinOcclusion",
            ]
            if engine == "chrome":
                try:
                    browser = await p.chromium.launch(
                        channel="chrome",
                        headless=HEADLESS,
                        args=launch_args,
                    )
                    print("OK Navegador Facebook comentarios: Google Chrome")
                except Exception as exc:
                    print(f"ADVERTENCIA: No se pudo abrir Google Chrome ({exc}). Usando Chromium de Playwright.")
                    browser = await p.chromium.launch(headless=HEADLESS, args=launch_args)
                    print("OK Navegador Facebook comentarios: Chromium")
            else:
                browser = await p.chromium.launch(headless=HEADLESS, args=launch_args)
                print("OK Navegador Facebook comentarios: Chromium")

        context_kwargs = {
            "locale": "es-CO",
            "timezone_id": "America/Bogota",
        }
        if VIEWPORT_FACEBOOK is None:
            context_kwargs["no_viewport"] = True
        else:
            context_kwargs["viewport"] = VIEWPORT_FACEBOOK
        if engine != "firefox":
            context_kwargs["user_agent"] = (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
            )
        estado_sesion = _boveda.storage_state(SESSION_PATH) if SESSION_PATH else None
        if estado_sesion:
            context_kwargs["storage_state"] = estado_sesion
            print(f"OK Usando sesión guardada de Facebook: {SESSION_PATH}")

        context = await browser.new_context(**context_kwargs)

        cookies = cookies_para_playwright(COOKIES_RAW, C_USER, XS)
        if cookies:
            await context.add_cookies(cookies)
        elif not estado_sesion:
            print("ADVERTENCIA: No hay cookies de Facebook configuradas. Facebook probablemente pedirá login.")

        total_urls = len(PUBLICACIONES_A_EXTRAER)
        for indice, url in enumerate(PUBLICACIONES_A_EXTRAER, start=1):
            error = None
            rows = []
            try:
                rows = await procesar_publicacion(context, url, ts)
                all_rows.extend(rows)
                if not rows:
                    errores_por_url[url] = "0 comentarios extraídos (posible post sin comentarios o contenido no accesible)."
            except Exception as exc:
                error = str(exc)
                errores_por_url[url] = str(exc)
                print(f"ERROR Error procesando {url}: {exc}")
            if PROGRESS_CALLBACK is not None:
                try:
                    PROGRESS_CALLBACK(indice, total_urls, url, len(rows), error)
                except Exception:
                    pass

        await context.close()
        await browser.close()

    output_path = Path(ARCHIVO_SALIDA)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CAMPOS_CSV)
        writer.writeheader()
        writer.writerows(all_rows)

    if all_rows:
        print(f"OK Archivo generado: {output_path}")
        print(f"OK Total comentarios Facebook: {len(all_rows)}")
    else:
        print("ADVERTENCIA: No se extrajeron comentarios de Facebook.")
        motivo = "\n".join(f"{url} -> {detalle}" for url, detalle in errores_por_url.items()) or "Sin detalles."
        aviso = output_path.parent / (output_path.stem + "_motivo_fallo.txt")
        try:
            aviso.write_text(
                "No se extrajo ningún comentario de Facebook.\n" + motivo + "\n",
                encoding="utf-8",
            )
            print(f"ADVERTENCIA: Motivo detallado en: {aviso}")
        except Exception:
            pass
    if errores_por_url and all_rows:
        print("ADVERTENCIA: URLs con problemas durante la corrida:")
        for url, detalle in errores_por_url.items():
            print(f"  - {url}: {detalle}")


if __name__ == "__main__":
    asyncio.run(main())

