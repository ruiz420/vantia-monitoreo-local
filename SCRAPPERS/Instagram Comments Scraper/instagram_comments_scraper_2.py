"""
Instagram Comments Scraper — vía Playwright (interceptación de red)
Extrae comentarios de posts/reels dados sus links.
Usa tu sesión activa de Instagram en un navegador real — sin problemas de headers.
Requiere: pip install playwright
Primer uso: python -m playwright install chromium
"""

import asyncio
import csv
import importlib.util
import re
from datetime import datetime, timezone
from pathlib import Path
from playwright.async_api import async_playwright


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


sesion_navegador = _cargar_modulo_hermano("browser_session.py")
_boveda = _cargar_modulo_hermano("boveda.py")          # sesiones cifradas con DPAPI

# ══════════════════════════════════════════════════════════════
#  CONFIGURACIÓN
# ══════════════════════════════════════════════════════════════

# Carpeta donde se guarda tu sesión de Instagram (se crea en el primer uso)
CARPETA_SESION = Path("sesion_instagram")

POSTS_A_EXTRAER = [
    "https://www.instagram.com/p/DZNPHHriHiI/",
    # Agrega más URLs aquí — funciona con /p/, /reel/, /reels/ y /tv/
]

ARCHIVO_SALIDA = f"comentarios_instagram_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
INCLUIR_RESPUESTAS = True
TIEMPO_MAX_POR_POST = 90   # segundos máximos esperando por post
MAX_INTENTOS_SIN_NUEVOS = 10
MAX_INTENTOS_SCROLL = 80
ESPERA_RED_SEGUNDOS = 3.0
HEADLESS = False

# Por calidad de datos, la captura confiable es la de red. El fallback DOM se
# deja apagado porque Instagram mezcla usuario, nombre visible y comentario.
USE_DOM_FALLBACK = False
USAR_API_COMENTARIOS = True
MAX_PAGINAS_API = 60
# Tope de comentarios por post (None = todos). Lo fija la app con «Máximo por URL».
MAX_COMENTARIOS_POR_POST = None

# Hook opcional para orquestación externa (p.ej. el modo "Posts + Comentarios"
# de visual_app.py). Si se asigna, se invoca así después de cada URL procesada:
#   PROGRESS_CALLBACK(indice_1_based, total, url, cantidad_comentarios, error_o_None)
# Por defecto es None y no cambia en nada el comportamiento normal del script.
PROGRESS_CALLBACK = None

# ══════════════════════════════════════════════════════════════

CAMPOS_CSV = [
    "post_url", "shortcode", "tipo", "comment_id", "comment_url",
    "autor", "usuario", "perfil_url", "texto", "fecha",
    "likes", "respuestas_count", "extraido_en",
]

ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'

def shortcode_to_media_id(shortcode):
    media_id = 0
    for char in shortcode:
        media_id = media_id * 64 + ALPHABET.index(char)
    return str(media_id)

def extraer_shortcode(url):
    # instagram.com/p/X, /reel/X, /reels/X (enlace de la pestaña Reels), /tv/X, y también /usuario/reel/X
    match = re.search(r'/(?:p|reels?|tv)/([A-Za-z0-9_-]+)', url)
    return match.group(1) if match else None

def unix_a_fecha(ts):
    if not ts:
        return ""
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

def parsear_comment(c, post_url, shortcode, tipo="comentario"):
    user = c.get("user") or {}
    username = user.get("username", "")
    comment_id = str(c.get("pk") or c.get("id") or "")
    comment_url = f"https://www.instagram.com/p/{shortcode}/?img_index=1#c_{comment_id}" if comment_id else post_url

    return {
        "post_url": post_url,
        "shortcode": shortcode,
        "tipo": tipo,
        "comment_id": comment_id,
        "comment_url": comment_url,
        "autor": user.get("full_name", "") or username,
        "usuario": username,
        "perfil_url": f"https://www.instagram.com/{username}/" if username else "",
        "texto": " ".join((c.get("text") or "").split()),
        "fecha": unix_a_fecha(c.get("created_at") or c.get("created_at_utc")),
        "likes": c.get("comment_like_count", 0) or 0,
        "respuestas_count": c.get("child_comment_count", 0) or 0,
    }

async def obtener_comentarios_api(page, media_id, post_url, shortcode, ts):
    """Obtiene comentarios usando la sesión web ya abierta.

    Esto evita depender del scroll visual. Instagram puede cambiar o limitar
    este endpoint; por eso, si falla, el flujo continúa con Playwright/scroll.
    """
    resultados = {}
    next_min_id = ""
    cursores_vistos = set()

    for pagina in range(1, MAX_PAGINAS_API + 1):
        data = await page.evaluate(
            """
            async ({ mediaId, minId }) => {
              const params = new URLSearchParams({
                can_support_threading: 'true',
                permalink_enabled: 'false'
              });
              if (minId) params.set('min_id', minId);

              const resp = await fetch(`/api/v1/media/${mediaId}/comments/?${params.toString()}`, {
                method: 'GET',
                credentials: 'include',
                headers: {
                  'accept': '*/*',
                  'x-ig-app-id': '936619743392459',
                  'x-requested-with': 'XMLHttpRequest'
                }
              });

              const text = await resp.text();
              let json = null;
              try { json = JSON.parse(text); } catch (e) {}
              return { ok: resp.ok, status: resp.status, text, json };
            }
            """,
            {"mediaId": media_id, "minId": next_min_id},
        )

        if not data.get("ok"):
            print(f"  ⚠ API comentarios Instagram respondió HTTP {data.get('status')}. Se usará scroll como respaldo.")
            break

        payload = data.get("json") or {}
        if payload.get("message") in {"login_required", "checkpoint_required"}:
            print("  ⚠ Instagram pidió login/challenge al consultar comentarios. Renueva la sesión.")
            break

        comentarios = payload.get("comments") or []
        nuevos = 0
        for c in comentarios:
            if not isinstance(c, dict):
                continue
            parsed = parsear_comment(c, post_url, shortcode, "comentario")
            cid = parsed.get("comment_id")
            if cid and parsed.get("texto") and cid not in resultados:
                parsed["extraido_en"] = ts
                resultados[cid] = parsed
                nuevos += 1

        print(f"  → API comentarios página {pagina}: +{nuevos} (total: {len(resultados)})")
        if MAX_COMENTARIOS_POR_POST and len(resultados) >= MAX_COMENTARIOS_POR_POST:
            print(f"  ✓ Se alcanzó el máximo pedido ({MAX_COMENTARIOS_POR_POST} comentarios).")
            break

        next_min_id = (
            payload.get("next_min_id") or
            payload.get("next_max_id") or
            payload.get("min_id") or
            ""
        )

        # Instagram a veces devuelve has_more_comments=False aunque incluye
        # next_min_id válido. En esos casos el cursor manda más que el flag.
        if not next_min_id or next_min_id in cursores_vistos or nuevos == 0:
            break
        cursores_vistos.add(next_min_id)

        await asyncio.sleep(0.8)

    return list(resultados.values())[:MAX_COMENTARIOS_POR_POST or None]

async def capturar_comentarios_visibles(page, post_url, shortcode, capturados, ts):
    """Fallback: captura comentarios visibles cuando la API interna no se deja interceptar."""
    if not USE_DOM_FALLBACK:
        return 0
    try:
        visibles = await page.evaluate(
            """
            () => {
              const limpiar = (txt) => (txt || '').replace(/\\s+/g, ' ').trim();
              const ignorarUsuario = new Set(['p', 'reel', 'reels', 'tv', 'explore', 'accounts', 'direct', 'stories']);
              const nodos = Array.from(document.querySelectorAll('article ul li, div[role="dialog"] ul li, ul li'));
              const resultados = [];
              const vistos = new Set();

              for (const nodo of nodos) {
                const textoCompleto = limpiar(nodo.innerText);
                if (!textoCompleto || textoCompleto.length < 3) continue;

                const enlace = Array.from(nodo.querySelectorAll('a[href^="/"]'))
                  .map(a => {
                    const href = a.getAttribute('href') || '';
                    const user = href.split('/').filter(Boolean)[0] || '';
                    return { user, label: limpiar(a.innerText) };
                  })
                  .find(x => x.user && !ignorarUsuario.has(x.user) && !x.user.includes('?'));

                if (!enlace || !enlace.user) continue;
                const usuario = enlace.user;

                const spans = Array.from(nodo.querySelectorAll('span[dir="auto"], h3, span'))
                  .map(s => limpiar(s.innerText))
                  .filter(Boolean);

                let texto = spans
                  .filter(t => t !== usuario && t !== enlace.label)
                  .filter(t => !/^(me gusta|responder|ver traducci[oó]n|ver respuestas|ocultar respuestas)$/i.test(t))
                  .sort((a, b) => b.length - a.length)[0] || '';

                if (!texto) {
                  texto = textoCompleto
                    .replace(enlace.label || usuario, '')
                    .replace(/Me gusta|Responder|Ver traducci[oó]n/gi, '')
                    .trim();
                }

                if (!texto || texto.length < 2) continue;
                const key = `${usuario}|${texto}`;
                if (vistos.has(key)) continue;
                vistos.add(key);

                const time = nodo.querySelector('time');
                resultados.push({
                  usuario,
                  autor: usuario,
                  perfil_url: `https://www.instagram.com/${usuario}/`,
                  texto,
                  fecha: time ? (time.getAttribute('datetime') || '') : '',
                  likes: 0,
                  respuestas_count: 0
                });
              }
              return resultados;
            }
            """
        )

        nuevos = 0
        for c in visibles or []:
            texto = " ".join((c.get("texto") or "").split())
            usuario = c.get("usuario", "")
            if not texto or not usuario:
                continue
            cid = f"dom_{shortcode}_{abs(hash(usuario + texto))}"
            if cid in capturados:
                continue
            capturados[cid] = {
                "post_url": post_url,
                "shortcode": shortcode,
                "tipo": "comentario",
                "comment_id": cid,
                "comment_url": post_url,
                "autor": c.get("autor", usuario),
                "usuario": usuario,
                "perfil_url": c.get("perfil_url", ""),
                "texto": texto,
                "fecha": c.get("fecha", ""),
                "likes": c.get("likes", 0),
                "respuestas_count": c.get("respuestas_count", 0),
                "extraido_en": ts,
            }
            nuevos += 1
        return nuevos
    except Exception:
        return 0

INSTAGRAM_COOKIE_BUTTON_TEXTS = [
    "Permitir todas las cookies",
    "Permitir cookies",
    "Aceptar todas",
    "Aceptar",
    "Solo permitir cookies esenciales",
    "Rechazar cookies opcionales",
    "Rechazar",
    "Cerrar",
]

# Config del flujo compartido de sesión (ver _sistema/browser_session.py —
# antes cada scraper con login tenía su propia copia casi idéntica de este
# bloque completo: menú, elegir navegador, cerrar cookies, guardar sesión).
SESION_CONFIG = sesion_navegador.SesionConfig(
    nombre_plataforma="Instagram",
    carpeta_sesion=CARPETA_SESION,
    login_url="https://www.instagram.com",
    cookie_button_texts=INSTAGRAM_COOKIE_BUTTON_TEXTS,
    cookie_click_wait_ms=800,
    instrucciones_login=[
        "1. Inicia sesión con la cuenta de monitoreo del equipo.",
        "2. Si Instagram pide verificación en dos pasos, complétala normalmente.",
        "3. Cuando veas tu feed (inicio) con la cuenta iniciada, vuelve aquí.",
    ],
    consejos_extra=[
        "Si Instagram no pasa de la pantalla de verificación:",
        "- Espera 20-30 segundos.",
        "- Presiona F5 en esa ventana.",
        "- Si sigue igual, cierra la ventana y vuelve a ejecutar con:",
        "  opción de sesión 2 + navegador Firefox.",
    ],
)


async def iniciar_sesion(playwright):
    await sesion_navegador.iniciar_sesion_navegador(playwright, SESION_CONFIG)

async def cerrar_popups(page):
    for selector in [
        '[aria-label="Cerrar"]', '[aria-label="Close"]',
        'div[role="button"]:has-text("Ahora no")',
        'div[role="button"]:has-text("Not Now")',
        'div[role="button"]:has-text("No ahora")',
    ]:
        try:
            btn = await page.query_selector(selector)
            if btn:
                await btn.click()
                await asyncio.sleep(0.5)
        except Exception:
            pass

async def diagnosticar_bloqueo_instagram(page):
    """Detecta sesión expirada, login o avisos que impiden cargar comentarios."""
    try:
        actual = page.url.lower()
        texto = (await page.locator("body").inner_text(timeout=3000)).lower()
    except Exception:
        return ""

    if "login" in actual or "inicia sesión" in texto or "log in" in texto:
        return "Instagram pidió iniciar sesión. Renueva la sesión en Configuración → Cuentas conectadas → Instagram → Conectar."
    if "challenge" in actual or "suspicious" in texto or "actividad sospechosa" in texto:
        return "Instagram mostró verificación/challenge de seguridad."
    if "sorry, this page isn't available" in texto or "esta página no está disponible" in texto:
        return "El post/reel no está disponible, es privado o fue eliminado."
    return ""

async def hacer_scroll_comentarios(page):
    """Scroll automático del panel de comentarios de Instagram."""
    try:
        scrolleado = await page.evaluate(
            """
            () => {
              const candidates = Array.from(document.querySelectorAll('div, section, article, ul'));
              const visibles = candidates
                .map(el => {
                  const r = el.getBoundingClientRect();
                  const style = window.getComputedStyle(el);
                  const text = (el.innerText || '').toLowerCase();
                  return {
                    el,
                    r,
                    score:
                      (el.scrollHeight - el.clientHeight) +
                      (text.includes('responder') || text.includes('reply') ? 450 : 0) +
                      (text.includes('me gusta') || text.includes('like') ? 250 : 0) +
                      (r.left > window.innerWidth * 0.40 ? 250 : 0) +
                      ((style.overflowY === 'auto' || style.overflowY === 'scroll') ? 350 : 0)
                  };
                })
                .filter(x =>
                  x.r.width > 240 &&
                  x.r.height > 240 &&
                  x.el.scrollHeight > x.el.clientHeight + 80 &&
                  x.r.right > window.innerWidth * 0.40
                )
                .sort((a, b) => b.score - a.score);

              const target = visibles[0]?.el;
              if (!target) return false;
              const before = target.scrollTop;
              target.scrollTop = Math.min(
                target.scrollTop + Math.max(620, target.clientHeight * 0.9),
                target.scrollHeight
              );
              target.dispatchEvent(new Event('scroll', { bubbles: true }));
              return target.scrollTop !== before;
            }
            """
        )
        if scrolleado:
            return True
    except Exception:
        pass

    try:
        vp = page.viewport_size or {"width": 1280, "height": 900}
        await page.mouse.move(int(vp["width"] * 0.76), int(vp["height"] * 0.55))
        await page.mouse.wheel(0, 850)
        await page.keyboard.press("PageDown")
        return True
    except Exception:
        return False

async def esperar_nuevos_comentarios(evento_nuevo, total_actual, capturados, timeout=ESPERA_RED_SEGUNDOS):
    if len(capturados) > total_actual:
        return True
    try:
        await asyncio.wait_for(evento_nuevo.wait(), timeout=timeout)
        evento_nuevo.clear()
    except asyncio.TimeoutError:
        return len(capturados) > total_actual
    return len(capturados) > total_actual

async def procesar_post(page, url):
    shortcode = extraer_shortcode(url)
    if not shortcode:
        print(f"  ✗ No se pudo extraer shortcode de: {url}")
        return []

    media_id = shortcode_to_media_id(shortcode)
    print(f"\n{'─'*60}")
    print(f"  Post: {url}")
    print(f"  Shortcode: {shortcode} | media_id: {media_id}")

    capturados = {}
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    evento_nuevo_comentario = asyncio.Event()

    async def manejar_respuesta(response):
        try:
            req_url = response.url
            # Capturar tanto API móvil como GraphQL de comentarios
            es_comentarios = (
                f"/media/{media_id}/comments" in req_url or
                "/comments/" in req_url or
                "graphql/query" in req_url
            )
            es_child = "child_comments" in req_url or "ChildComments" in req_url

            if not es_comentarios:
                return
            if response.status != 200:
                return

            try:
                data = await response.json()
            except Exception:
                return

            # Estructura API móvil
            listas = []

            def buscar_listas(obj, depth=0):
                if depth > 12:
                    return
                if isinstance(obj, dict):
                    for key in ("comments", "child_comments", "edges"):
                        valor = obj.get(key)
                        if isinstance(valor, list) and valor:
                            listas.append(valor)
                    for valor in obj.values():
                        buscar_listas(valor, depth + 1)
                elif isinstance(obj, list):
                    for valor in obj[:200]:
                        buscar_listas(valor, depth + 1)

            buscar_listas(data)

            tipo = "respuesta" if es_child else "comentario"
            for lista in listas:
                if lista and isinstance(lista[0], dict) and "node" in lista[0]:
                    lista = [e["node"] for e in lista if isinstance(e, dict) and e.get("node")]

                for c in lista:
                    if not isinstance(c, dict):
                        continue
                    cid = str(c.get("pk") or c.get("id") or "")
                    tiene_texto = c.get("text") or c.get("body") or c.get("comment")
                    if cid and tiene_texto and cid not in capturados:
                        parsed = parsear_comment(c, url, shortcode, tipo)
                        if parsed.get("texto"):
                            parsed["extraido_en"] = ts
                            capturados[cid] = parsed
                            evento_nuevo_comentario.set()

        except Exception:
            pass

    page.on("response", lambda r: asyncio.ensure_future(manejar_respuesta(r)))

    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=40000)
    except Exception as e:
        print(f"  ✗ Error cargando la página: {e}")
        return []

    await asyncio.sleep(3)
    await cerrar_popups(page)
    await asyncio.sleep(2)

    bloqueo = await diagnosticar_bloqueo_instagram(page)
    if bloqueo:
        print(f"  ⚠ {bloqueo}")
        return []

    try:
        actual = page.url
        titulo = await page.title()
        print(f"  Página cargada: {actual}")
        if "login" in actual.lower() or "instagram" not in titulo.lower():
            print("  ⚠ Parece que Instagram no abrió el post con una sesión válida.")
            print("    Vuelve a conectar la cuenta en Configuración → Cuentas conectadas → Instagram → Conectar.")
    except Exception:
        pass

    if USAR_API_COMENTARIOS:
        print("  Consultando comentarios por API interna con sesión guardada...")
        datos_api = await obtener_comentarios_api(page, media_id, url, shortcode, ts)
        if datos_api:
            print(f"  ✓ Total capturados por API: {len(datos_api)}")
            return datos_api
        print("  ⚠ La API interna no devolvió comentarios. Intentando scroll automático como respaldo.")

    print("  Cargando comentarios...")
    intentos_sin_nuevos = 0
    total_anterior = 0
    inicio = asyncio.get_event_loop().time()

    # En Instagram desktop, los comentarios están en el panel DERECHO.
    # Primero hacer clic en esa zona para darle foco antes de hacer scroll.
    vp = page.viewport_size or {"width": 1280, "height": 900}
    comentarios_x = int(vp["width"] * 0.75)   # 75% derecha = panel de comentarios
    comentarios_y = int(vp["height"] * 0.5)

    # Clic inicial para enfocar el panel de comentarios
    try:
        await page.mouse.click(comentarios_x, comentarios_y)
        await asyncio.sleep(1.0)
    except Exception:
        pass

    for intento in range(MAX_INTENTOS_SCROLL):
        if asyncio.get_event_loop().time() - inicio > TIEMPO_MAX_POR_POST:
            print("\n  ⏱ Tiempo máximo alcanzado.")
            break
        total_antes_scroll = len(capturados)

        # Estrategia 1: scroll directo sobre el elemento contenedor de comentarios
        scrolleado = False
        selectores_panel = [
            'div._a9-z',                           # clase conocida del panel de comentarios
            'div[class*="Comments"] ul',
            'ul._a9z6',
            'div[style*="overflow-y: auto"]',
            'div[style*="overflow-y:auto"]',
            'div[style*="overflow: auto"]',
        ]
        for selector in selectores_panel:
            try:
                panel = await page.query_selector(selector)
                if panel:
                    # Verificar que el elemento tiene altura suficiente (es el panel real)
                    box = await panel.bounding_box()
                    if box and box["height"] > 200:
                        await panel.evaluate("el => el.scrollBy(0, 600)")
                        scrolleado = True
                        break
            except Exception:
                continue

        # Estrategia 2: usar el último comentario visible como ancla de scroll
        if not scrolleado:
            try:
                comentarios_visibles = await page.query_selector_all('li._a9zj, li[class*="Comment"], ul > li')
                if comentarios_visibles:
                    ultimo = comentarios_visibles[-1]
                    await ultimo.scroll_into_view_if_needed()
                    scrolleado = True
            except Exception:
                pass

        # Estrategia 3: mouse wheel posicionado en el panel derecho
        if not scrolleado:
            try:
                await page.mouse.move(comentarios_x, comentarios_y)
                await page.mouse.wheel(0, 600)
            except Exception:
                pass

        # Intentar expandir respuestas
        if INCLUIR_RESPUESTAS:
            try:
                botones = await page.query_selector_all('span[role="button"], div[role="button"]')
                for boton in botones[:200]:
                    try:
                        texto = (await boton.inner_text() or "").strip().lower()
                        if re.search(r"ver\s+\d+\s+respuesta|view\s+\d+\s+repl", texto):
                            await boton.scroll_into_view_if_needed()
                            await boton.click()
                            await asyncio.sleep(1.0)
                            break
                    except Exception:
                        continue
            except Exception:
                pass

        await esperar_nuevos_comentarios(
            evento_nuevo_comentario,
            total_antes_scroll,
            capturados,
            timeout=ESPERA_RED_SEGUNDOS,
        )

        nuevos_dom = await capturar_comentarios_visibles(page, url, shortcode, capturados, ts)
        if nuevos_dom:
            print(f"  → Captura visible agregó {nuevos_dom} comentarios", end="\r")

        total_actual = len(capturados)
        print(f"  → Comentarios capturados: {total_actual}", end="\r")

        if total_actual == total_anterior:
            intentos_sin_nuevos += 1
        else:
            intentos_sin_nuevos = 0
        total_anterior = total_actual

        if intentos_sin_nuevos >= MAX_INTENTOS_SIN_NUEVOS:
            break
        if MAX_COMENTARIOS_POR_POST and total_actual >= MAX_COMENTARIOS_POR_POST:
            break

    print(f"\n  ✓ Total capturados: {len(capturados)}")
    return list(capturados.values())[:MAX_COMENTARIOS_POR_POST or None]

def guardar_csv(datos, archivo):
    with open(archivo, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CAMPOS_CSV)
        writer.writeheader()
        writer.writerows(datos)
    print(f"\n{'='*60}")
    print(f"✓ CSV guardado: {Path(archivo).resolve()}")
    print(f"  Total registros: {len(datos)}")
    print(f"{'='*60}")

async def main():
    print("=" * 60)
    print("  Instagram Comments Scraper v2 — Vantia")
    print("=" * 60)

    if not POSTS_A_EXTRAER:
        print("\n⚠  Agrega URLs en POSTS_A_EXTRAER.")
        return

    sesion_path = CARPETA_SESION / "state.json"

    async with async_playwright() as p:
        if _boveda.storage_state(sesion_path) is None:
            print("\n  No se encontró sesión guardada.")
            await iniciar_sesion(p)

        print("\n  Usando sesión guardada...")

        browser = await p.chromium.launch(headless=HEADLESS,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        context = await browser.new_context(
            storage_state=_boveda.storage_state(sesion_path),
            viewport={"width": 1280, "height": 900},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
            locale="es-CO", timezone_id="America/Bogota",
        )
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )
        page = await context.new_page()
        todos = []
        total_urls = len(POSTS_A_EXTRAER)

        for indice, url in enumerate(POSTS_A_EXTRAER, start=1):
            error = None
            datos = []
            try:
                datos = await procesar_post(page, url)
                todos.extend(datos)
            except Exception as exc:
                error = str(exc)
                print(f"  ✗ Error procesando {url}: {exc}")
            if PROGRESS_CALLBACK is not None:
                try:
                    PROGRESS_CALLBACK(indice, total_urls, url, len(datos), error)
                except Exception:
                    pass

        await browser.close()

    if todos:
        guardar_csv(todos, ARCHIVO_SALIDA)
    else:
        print("\n⚠  No se capturaron comentarios.")
        print("   Si la sesión expiró, elimina la carpeta 'sesion_instagram' y corre de nuevo.")

if __name__ == "__main__":
    asyncio.run(main())
