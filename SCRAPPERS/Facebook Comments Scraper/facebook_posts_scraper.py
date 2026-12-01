"""
Facebook Profile Posts Scraper — Playwright.

Extrae publicaciones/reels de un perfil o página de Facebook leyendo los datos que
la propia Facebook entrega al navegador (respuestas GraphQL y JSON incrustado):
id, URL permanente, fecha y hora exactas, texto completo, autor y contadores.
Se integra con visual_app.py y reutiliza la sesión local de Facebook.
"""

import asyncio
import csv
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional


def _cargar_boveda():
    """_sistema/boveda.py: las sesiones guardadas van cifradas con DPAPI (solo esta cuenta de Windows las abre)."""
    import importlib.util
    ruta = Path(__file__).resolve().parent.parent.parent / "_sistema" / "boveda.py"
    spec = importlib.util.spec_from_file_location("boveda", ruta) if ruta.exists() else importlib.util.find_spec("boveda")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


_boveda = _cargar_boveda()
from urllib.parse import parse_qs, urlparse

from playwright.async_api import async_playwright


PROFILE = "facebook"
FECHA_INICIO = "2026-01-01"
FECHA_FIN = datetime.now().strftime("%Y-%m-%d")
TIPO_CONTENIDO = "ambos"  # post, reel, ambos
ARCHIVO_SALIDA = f"posts_facebook_{PROFILE}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

COOKIES_RAW = ""
C_USER = ""
XS = ""
SESSION_PATH = Path("sesion_facebook") / "state.json"
BROWSER_ENGINE = "chrome"
HEADLESS = False
VIEWPORT_FACEBOOK = None
VIEWPORT_MINIMO_FACEBOOK = {"width": 1366, "height": 820}
MAX_SCROLLS = 55
MAX_SIN_NUEVOS = 12
ESPERA_SCROLL = 1.4
PASO_SCROLL = 900
ZONA_COLOMBIA = timezone(timedelta(hours=-5))

CAMPOS_CSV = [
    "tipo", "url", "post_id", "autor", "fecha", "texto",
    "likes", "comentarios_count", "compartidos", "extraido_en",
]


def limpiar_texto(value) -> str:
    return " ".join(str(value or "").replace("\u200b", " ").split())


def normalizar_perfil(profile: str) -> str:
    profile = (profile or "").strip()
    if not profile:
        return ""
    if profile.startswith("http://") or profile.startswith("https://"):
        return profile
    return f"https://www.facebook.com/{profile.lstrip('@')}"


def nombre_perfil(profile: str) -> str:
    profile = (profile or "").strip().rstrip("/")
    if not profile:
        return "facebook"
    if profile.startswith("http"):
        parsed = urlparse(profile)
        parts = [p for p in parsed.path.split("/") if p]
        return parts[0] if parts else "facebook"
    return profile.lstrip("@").replace("/", "_")


def tipo_desde_url(url: str) -> str:
    path = urlparse(url or "").path.lower()
    if "/reel/" in path or "/watch/" in path or parse_qs(urlparse(url or "").query).get("v"):
        return "reel"
    return "post"


def cookies_para_playwright(cookies_raw: str, c_user: str = "", xs: str = "") -> List[Dict]:
    values: Dict[str, str] = {}
    for part in (cookies_raw or "").split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name, value = name.strip(), value.strip()
        if name and value:
            values[name] = value
    if c_user:
        values["c_user"] = c_user.strip()
    if xs:
        values["xs"] = xs.strip()
    return [
        {
            "name": name,
            "value": value,
            "domain": ".facebook.com",
            "path": "/",
            "secure": True,
            "httpOnly": name in {"xs", "c_user", "datr", "fr"},
            "sameSite": "None",
        }
        for name, value in values.items()
    ]


async def cerrar_popups(page):
    try:
        await page.keyboard.press("Escape")
    except Exception:
        pass
    for selector in ['[aria-label="Cerrar"]', '[aria-label="Close"]']:
        try:
            element = await page.query_selector(selector)
            if element:
                await element.click(timeout=1000)
                await asyncio.sleep(0.3)
        except Exception:
            continue


async def ajustar_layout(page):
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
    try:
        for _ in range(1):
            await page.keyboard.press("Control+-")
            await asyncio.sleep(0.1)
    except Exception:
        pass


# ── Lectura de los datos que Facebook entrega al navegador ─────────────────
# Facebook pinta cada publicación con un JSON ("Story") que trae post_id, fecha
# exacta (creation_time), enlace permanente, texto completo y contadores. Leer ese
# JSON evita los problemas del DOM: los comentarios también son "artículos", el
# enlace de cada publicación se oculta hasta pasar el cursor, el texto viene
# recortado ("Ver más") y la fecha solo aparece como "3 d" o al pasar el cursor.

def _buscar_valor(obj, clave: str, validar=None, max_prof: int = 30):
    """Primer valor de `clave` (búsqueda por anchura: gana el más superficial)."""
    cola = [(obj, 0)]
    while cola:
        actual, prof = cola.pop(0)
        if prof > max_prof:
            continue
        if isinstance(actual, dict):
            if clave in actual and (validar is None or validar(actual[clave])):
                return actual[clave]
            cola.extend((v, prof + 1) for v in actual.values() if isinstance(v, (dict, list)))
        elif isinstance(actual, list):
            cola.extend((v, prof + 1) for v in actual if isinstance(v, (dict, list)))
    return None


def _entero(valor) -> int:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return 0


_URL_PUBLICACION = re.compile(
    r"facebook\.com/.+/(posts|reel|videos)/|permalink\.php|story\.php|/share/(p|r|v)/"
)


def _publicacion_desde_nodo(nodo: Dict) -> Optional[Dict]:
    """Nodo "Story" de Facebook (tiene post_id y creation_time) -> registro."""
    try:
        creation = int(nodo.get("creation_time"))
    except (TypeError, ValueError):
        return None
    post_id = str(nodo.get("post_id") or "").strip()
    url = nodo.get("permalink_url") if isinstance(nodo.get("permalink_url"), str) else ""
    if not url:
        url = _buscar_valor(nodo, "url", lambda v: isinstance(v, str) and _URL_PUBLICACION.search(v)) or ""
    if not post_id or not url:
        return None

    mensaje = _buscar_valor(nodo, "message", lambda v: isinstance(v, dict) and (v.get("text") or "").strip())
    texto = mensaje.get("text", "") if isinstance(mensaje, dict) else ""

    autor, autor_url = "", ""
    actores = _buscar_valor(nodo, "actors", lambda v: isinstance(v, list) and v and isinstance(v[0], dict))
    if actores:
        autor = str(actores[0].get("name") or "")
        autor_url = str(actores[0].get("url") or "")
    if not autor:
        propietario = _buscar_valor(nodo, "owning_profile", lambda v: isinstance(v, dict) and v.get("name"))
        autor = str((propietario or {}).get("name") or "")

    reacciones = _buscar_valor(nodo, "reaction_count", lambda v: isinstance(v, dict) and "count" in v)
    compartidos = _buscar_valor(nodo, "share_count", lambda v: isinstance(v, dict) and "count" in v)
    comentarios = _buscar_valor(nodo, "comments", lambda v: isinstance(v, dict) and "total_count" in v)
    if comentarios is None:
        comentarios = _buscar_valor(nodo, "comment_count", lambda v: isinstance(v, dict) and "total_count" in v)

    fecha = datetime.fromtimestamp(creation, ZONA_COLOMBIA)
    return {
        "post_id": post_id,
        "url": url,
        "autor": autor,
        "autor_url": autor_url,
        "fecha": fecha.strftime("%Y-%m-%d %H:%M:%S"),
        "texto": limpiar_texto(texto),
        "likes": _entero((reacciones or {}).get("count")),
        "comentarios_count": _entero((comentarios or {}).get("total_count")),
        "compartidos": _entero((compartidos or {}).get("count")),
    }


def publicaciones_desde_json(objeto) -> List[Dict]:
    """Recorre un JSON de Facebook y devuelve las publicaciones que contiene."""
    encontradas: List[Dict] = []
    pila = [objeto]
    while pila:
        actual = pila.pop()
        if isinstance(actual, dict):
            if "post_id" in actual and "creation_time" in actual:
                registro = _publicacion_desde_nodo(actual)
                if registro:
                    encontradas.append(registro)
            pila.extend(v for v in actual.values() if isinstance(v, (dict, list)))
        elif isinstance(actual, list):
            pila.extend(v for v in actual if isinstance(v, (dict, list)))
    return encontradas


def publicaciones_desde_texto(texto: str) -> List[Dict]:
    """Respuestas GraphQL: uno o varios JSON, uno por línea (a veces con prefijo)."""
    encontradas: List[Dict] = []
    for linea in (texto or "").split("\n"):
        linea = linea.strip()
        if linea.startswith("for (;;);"):
            linea = linea[len("for (;;);"):]
        if not linea or linea[0] not in "{[":
            continue
        try:
            encontradas.extend(publicaciones_desde_json(json.loads(linea)))
        except ValueError:
            continue
    return encontradas


def publicaciones_desde_html(html: str) -> List[Dict]:
    """JSON incrustado en la página (las primeras publicaciones vienen aquí)."""
    encontradas: List[Dict] = []
    for bloque in re.findall(r'<script type="application/json"[^>]*>(.*?)</script>', html or "", flags=re.S):
        if '"post_id"' not in bloque or '"creation_time"' not in bloque:
            continue
        try:
            encontradas.extend(publicaciones_desde_json(json.loads(bloque)))
        except ValueError:
            continue
    return encontradas


def es_del_perfil(registro: Dict, slug: str) -> bool:
    """Descarta lo que Facebook mete en la página sin ser del perfil pedido (sugeridos,
    publicaciones de terceros): si el autor trae su URL y no es el perfil, se omite."""
    autor_url = (registro.get("autor_url") or "").lower()
    slug = (slug or "").lower()
    if not autor_url or not slug or slug == "facebook":
        return True
    segmento = urlparse(autor_url).path.strip("/").split("/")[0]
    if segmento == "profile.php":
        return True
    return segmento == slug


def agregar(destino: Dict[str, Dict], registros: Iterable[Dict], tipo_contenido: str, slug: str = "") -> int:
    nuevos = 0
    for registro in registros:
        if registro["post_id"] in destino or not es_del_perfil(registro, slug):
            continue
        tipo = tipo_desde_url(registro["url"])
        if tipo_contenido == "post" and tipo != "post":
            continue
        if tipo_contenido == "reel" and tipo != "reel":
            continue
        destino[registro["post_id"]] = {
            "tipo": tipo,
            "url": registro["url"],
            "post_id": registro["post_id"],
            "autor": registro["autor"],
            "fecha": registro["fecha"],
            "texto": registro["texto"],
            "likes": registro["likes"],
            "comentarios_count": registro["comentarios_count"],
            "compartidos": registro["compartidos"],
            "extraido_en": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        nuevos += 1
    return nuevos


async def main():
    profile_url = normalizar_perfil(PROFILE)
    username = nombre_perfil(PROFILE)
    capturados: Dict[str, Dict] = {}
    pendientes: set = set()

    print("=" * 60)
    print("  Facebook Posts Scraper — Vantia")
    print("=" * 60)
    print(f"  Perfil   : {profile_url}")
    print(f"  Rango    : {FECHA_INICIO} a {FECHA_FIN}")
    print(f"  Contenido: {TIPO_CONTENIDO}")

    async with async_playwright() as p:
        engine = (BROWSER_ENGINE or "chrome").lower()
        if engine == "firefox":
            browser = await p.firefox.launch(headless=HEADLESS)
            print("✓ Navegador Facebook posts: Firefox")
        else:
            launch_args = [
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--start-maximized",
                "--disable-features=CalculateNativeWinOcclusion",
            ]
            if engine == "chrome":
                try:
                    browser = await p.chromium.launch(channel="chrome", headless=HEADLESS, args=launch_args)
                    print("✓ Navegador Facebook posts: Google Chrome")
                except Exception as exc:
                    print(f"ADVERTENCIA: No se pudo abrir Google Chrome ({exc}). Usando Chromium de Playwright.")
                    browser = await p.chromium.launch(headless=HEADLESS, args=launch_args)
                    print("✓ Navegador Facebook posts: Chromium")
            else:
                browser = await p.chromium.launch(headless=HEADLESS, args=launch_args)
                print("✓ Navegador Facebook posts: Chromium")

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
            print(f"✓ Usando sesión guardada de Facebook: {SESSION_PATH}")

        context = await browser.new_context(**context_kwargs)
        cookies = cookies_para_playwright(COOKIES_RAW, C_USER, XS)
        if cookies:
            await context.add_cookies(cookies)

        page = await context.new_page()

        async def leer_respuesta(resp):
            try:
                if "/api/graphql" not in resp.url or resp.request.method != "POST":
                    return
                texto = await resp.text()
            except Exception:
                return
            agregar(capturados, publicaciones_desde_texto(texto), TIPO_CONTENIDO, username)

        def al_responder(resp):
            tarea = asyncio.ensure_future(leer_respuesta(resp))
            pendientes.add(tarea)
            tarea.add_done_callback(pendientes.discard)

        page.on("response", al_responder)

        await page.goto(profile_url, wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(4)
        await ajustar_layout(page)
        await cerrar_popups(page)

        if "login" in page.url.lower():
            raise RuntimeError("Facebook redirigió a login. Conecta la cuenta en Configuración → Cuentas conectadas → Facebook → Conectar.")

        cuerpo = limpiar_texto(await page.inner_text("body"))
        if any(frase in cuerpo for frase in (
            "Este contenido no está disponible",
            "This content isn't available",
            "La página que buscas no se puede mostrar",
        )):
            raise RuntimeError(
                f"Facebook dice que la página no está disponible ({profile_url}). "
                "Lo más probable es que 'usuario/página' en Configuración tenga el NOMBRE VISIBLE "
                "de la cuenta y no su identificador de URL real. Entra a la página en un navegador, "
                "copiá lo que aparece después de facebook.com/ en la barra de direcciones (sin espacios "
                "ni tildes) y usá eso como usuario/página."
            )

        path_actual = (urlparse(page.url).path or "/").strip("/").lower()
        segmentos = [s for s in path_actual.split("/") if s]
        if segmentos and segmentos[-1] in {"reels", "reel"} and username.lower() not in {"facebook"}:
            raise RuntimeError(
                f"Facebook abrió la pestaña de Reels en vez de Publicaciones ({page.url}). "
                "Revisá que 'usuario/página' en Configuración sea el identificador real de la URL "
                "(facebook.com/ESTO), no el nombre visible de la cuenta — esa es la causa más común."
            )
        if path_actual in {"", "home", "home.php", "watch", "reel"} and username.lower() not in {"facebook"}:
            raise RuntimeError(
                f"Facebook no abrió el perfil solicitado ({profile_url}); quedó en el inicio/feed. "
                "Verifica que el usuario/URL exista y que la sesión tenga acceso."
            )

        # Primeras publicaciones: vienen dentro del HTML de la página.
        agregar(capturados, publicaciones_desde_html(await page.content()), TIPO_CONTENIDO, username)
        print(f"  Publicaciones iniciales: {len(capturados)}")

        sin_nuevos = 0
        for intento in range(1, MAX_SCROLLS + 1):
            before = len(capturados)
            await page.mouse.wheel(0, PASO_SCROLL)
            await asyncio.sleep(ESPERA_SCROLL)
            if pendientes:
                await asyncio.gather(*list(pendientes), return_exceptions=True)
            sin_nuevos = sin_nuevos + 1 if len(capturados) == before else 0
            print(f"  Scroll {intento}/{MAX_SCROLLS} | items={len(capturados)} | sin nuevos={sin_nuevos}")
            if sin_nuevos >= MAX_SIN_NUEVOS:
                break
            # Facebook entrega de lo más nuevo a lo más viejo: con varias publicaciones
            # anteriores al inicio del rango ya no queda nada por capturar (una sola
            # puede ser una publicación fijada).
            antiguas = sum(1 for r in capturados.values() if r["fecha"][:10] < FECHA_INICIO)
            if antiguas >= 4:
                print(f"  Se llegó a publicaciones anteriores a {FECHA_INICIO}; fin del recorrido.")
                break

        agregar(capturados, publicaciones_desde_html(await page.content()), TIPO_CONTENIDO, username)
        await context.close()
        await browser.close()

    total_vistas = len(capturados)
    capturados = {k: r for k, r in capturados.items() if FECHA_INICIO <= r["fecha"][:10] <= FECHA_FIN}
    if total_vistas != len(capturados):
        print(f"  Descartadas {total_vistas - len(capturados)} publicaciones fuera del rango {FECHA_INICIO} a {FECHA_FIN}.")
    ordenadas = sorted(capturados.values(), key=lambda r: r["fecha"], reverse=True)

    output_path = Path(ARCHIVO_SALIDA)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CAMPOS_CSV)
        writer.writeheader()
        writer.writerows(ordenadas)

    if ordenadas:
        print(f"✓ Archivo generado: {output_path}")
        print(f"✓ Total posts/reels Facebook: {len(ordenadas)}")
    else:
        print("⚠ No se extrajeron posts/reels de Facebook en el rango indicado.")
        aviso = output_path.parent / (output_path.stem + "_motivo_fallo.txt")
        try:
            aviso.write_text(
                "No se extrajo ningún post/reel del perfil de Facebook.\n"
                f"Perfil: {profile_url}\n"
                f"Rango: {FECHA_INICIO} a {FECHA_FIN}. Posibles causas: el perfil no publicó en esas fechas, la sesión "
                "no tiene acceso, o Facebook sirvió una vista vacía. Reintenta con "
                "sesión renovada.\n",
                encoding="utf-8",
            )
            print(f"⚠ Motivo detallado en: {aviso}")
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(main())
