"""
TikTok Comments Scraper — vía interceptación de red con Playwright
Extrae comentarios de videos públicos de TikTok y los exporta a CSV.

A diferencia de Facebook, TikTok firma cada request con tokens dinámicos
(X-Bogus, X-Gnarly) generados por su propio JavaScript en el navegador.
Por eso este script NO replica la API directamente: abre un navegador real,
deja que TikTok genere esas requests de forma nativa (firmadas correctamente),
y captura las respuestas JSON que pasan por la red.

No requiere login (los comentarios públicos son visibles sin sesión).

Requiere: pip install playwright
Primer uso: python -m playwright install chromium
"""

import asyncio
import csv
import json
import re
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from playwright.async_api import async_playwright

# ══════════════════════════════════════════════════════════════
#  CONFIGURACIÓN
# ══════════════════════════════════════════════════════════════

VIDEOS_A_EXTRAER = [
    "https://www.tiktok.com/@bancoaliado.oficial/video/7647295545416994055"
]

CARPETA_SESION = Path("sesion_tiktok")

ARCHIVO_SALIDA = f"comentarios_tiktok_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

# Tiempo máximo (segundos) esperando que carguen comentarios por video
TIEMPO_MAX_POR_VIDEO = 75

# Intentos de scroll automático antes de detenerse
MAX_INTENTOS_SCROLL = 60

MAX_INTENTOS_SIN_NUEVOS = 8
# Intentos adicionales cuando lo capturado es mucho menor que el total visible (0 = ninguno).
INTENTOS_EXTRA_SI_FALTAN = 8

HEADLESS = False

# Fallback visual desactivado por defecto: TikTok muestra nombres de usuario y
# nombres visibles en el mismo bloque del comentario, y eso puede producir filas
# falsas. La captura confiable es la de red (/api/comment/list/).
USE_DOM_FALLBACK = False

# Pausa corta entre scrolls. TikTok suele disparar la siguiente página de
# comentarios entre 0.8 y 2.5 segundos después de mover el contenedor.
ESPERA_RED_SEGUNDOS = 1.8
TIEMPO_INTERVENCION_MANUAL = 180
# En el respaldo sin sesión (video bloqueado con la sesión), espera máxima por un captcha.
ESPERA_VERIFICACION_SIN_SESION = 30

# Nuevo modo preferido: capturar una request válida de TikTok y paginar por
# cursor. Evita scroll manual y evita cambiar al siguiente post.
USAR_PAGINACION_API = True
MAX_PAGINAS_API = 80
COUNT_POR_PAGINA = 50

# Balance velocidad/cobertura. 0.70 = no espera capturar absolutamente todo:
# si TikTok muestra 260 comentarios, el objetivo rápido será aprox. 182.
OBJETIVO_COBERTURA_VISIBLE = 0.70

# Pausas internas. Si TikTok empieza a devolver vacíos/bloqueos, subir un poco.
PAUSA_API_SEGUNDOS = 0.25
PAUSA_RESPUESTAS_SEGUNDOS = 0.18
PAUSA_CLICK_RESPUESTAS_SEGUNDOS = 0.3

# Intentar cargar también las respuestas a comentarios (clic en "Ver respuestas")
INTENTAR_CARGAR_RESPUESTAS = True
# Cuando ya llegaron todos los comentarios principales, rondas seguidas sin respuestas nuevas
# antes de terminar el video.
RONDAS_SOLO_RESPUESTAS = 3
# Intentos sin comentarios nuevos permitidos cuando TikTok sí indicó que quedan más páginas.
INTENTOS_SI_TIKTOK_TIENE_MAS = 10

CAMPOS_CSV = [
    "video_id", "video_url", "tipo", "comment_id", "comment_url",
    "autor", "usuario", "perfil_url", "texto", "fecha", "likes",
    "respuestas_count", "seguidores", "extraido_en",
]

# Valor de "seguidores" cuando no se pudo leer el perfil de quien comenta.
NO_DISPONIBLE = "No disponible"

# TikTok no entrega los seguidores en los comentarios: se leen del perfil público de cada
# persona (una petición liviana por perfil, sin navegador). False = no consultarlos.
LEER_SEGUIDORES = True

# Fechas en hora de Colombia, como el resto del Excel (TikTok las entrega en UTC).
ZONA_COLOMBIA = timezone(timedelta(hours=-5))

VIDEOS_OMITIDOS = []

# ══════════════════════════════════════════════════════════════

def limpiar_texto(t):
    return " ".join(str(t).split()) if t else ""

def clave_usuario_texto(usuario, texto):
    usuario_limpio = limpiar_texto(usuario).lower()
    texto_limpio = limpiar_texto(texto).lower()
    return f"{usuario_limpio}|{texto_limpio}"

def parece_texto_invalido(texto, usuario="", autor=""):
    texto_limpio = limpiar_texto(texto).lower()
    usuario_limpio = limpiar_texto(usuario).lower()
    autor_limpio = limpiar_texto(autor).lower()

    if not texto_limpio or len(texto_limpio) < 2:
        return True
    if texto_limpio in {usuario_limpio, autor_limpio}:
        return True
    if usuario_limpio and texto_limpio.replace("@", "") == usuario_limpio.replace("@", ""):
        return True
    if autor_limpio and texto_limpio.replace(" ", "") == autor_limpio.replace(" ", ""):
        return True
    return False

# Datos del POST (descripción, fecha, cifras) que trae la página de cada video: {video_id: {...}}. TikTok dejó de entregar el
# título por su servicio oEmbed, así que se leen del JSON que la página incrusta. Se guardan junto al CSV de comentarios.
INFO_VIDEOS = {}


def info_desde_datos_pagina(datos, video_id=""):
    """Datos del post desde el JSON `__UNIVERSAL_DATA_FOR_REHYDRATION__` de la página del video ({} si no están)."""
    try:
        item = datos["__DEFAULT_SCOPE__"]["webapp.video-detail"]["itemInfo"]["itemStruct"]
    except (KeyError, TypeError):
        return {}
    if not isinstance(item, dict) or (video_id and str(item.get("id") or "") not in ("", str(video_id))):
        return {}                                   # es otro video (p. ej. del feed lateral)
    estadisticas = item.get("stats") or {}
    autor = item.get("author") or {}
    return {
        "descripcion": " ".join(str(item.get("desc") or "").split()),
        "fecha_unix": int(item.get("createTime") or 0),
        "autor": str(autor.get("uniqueId") or ""),
        "nombre_autor": str(autor.get("nickname") or ""),
        "likes": int(estadisticas.get("diggCount") or 0),
        "comentarios": int(estadisticas.get("commentCount") or 0),
        "compartidos": int(estadisticas.get("shareCount") or 0),
        "vistas": int(estadisticas.get("playCount") or 0),
        "guardados": int(estadisticas.get("collectCount") or 0),
        "duracion_s": int((item.get("video") or {}).get("duration") or 0),
        "hashtags": [t.get("hashtagName") for t in (item.get("textExtra") or []) if t.get("hashtagName")],
    }


async def leer_info_video(page, video_id):
    """Lee la descripción y las cifras del post de la página abierta; si no trae el JSON, al menos la descripción visible."""
    try:
        texto = await page.evaluate("() => { const e = document.getElementById('__UNIVERSAL_DATA_FOR_REHYDRATION__'); return e ? e.textContent : ''; }")
        info = info_desde_datos_pagina(json.loads(texto), video_id) if texto else {}
    except Exception:
        info = {}
    if not info.get("descripcion"):
        try:
            visible = await page.evaluate(
                "() => { const e = document.querySelector('[data-e2e=\"browse-video-desc\"], [data-e2e=\"video-desc\"]'); return e ? e.innerText : ''; }")
            if " ".join(str(visible or "").split()):
                info = {**info, "descripcion": " ".join(str(visible).split())}
        except Exception:
            pass
    return info


def guardar_info_videos(archivo_comentarios):
    """Deja los datos de los posts junto al CSV de comentarios (mismo nombre + `_videos.json`)."""
    if not INFO_VIDEOS:
        return
    ruta = Path(str(archivo_comentarios)).with_name(Path(str(archivo_comentarios)).stem + "_videos.json")
    ruta.write_text(json.dumps(INFO_VIDEOS, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  ✓ Datos de {len(INFO_VIDEOS)} post(s): {ruta}")


def registrar_omitido(video_id, video_url, razon):
    VIDEOS_OMITIDOS.append({
        "video_id": video_id,
        "video_url": video_url,
        "razon": razon,
        "extraido_en": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    print(f"  ↷ Video omitido: {razon}")

def parsear_comentario(c, video_id, video_url="", tipo="comentario"):
    user = c.get("user", {}) or {}
    unique_id = user.get("unique_id", "")
    nickname = user.get("nickname", "")

    fecha_unix = c.get("create_time", 0)
    fecha_iso = ""
    if fecha_unix:
        try:
            fecha_iso = datetime.fromtimestamp(int(fecha_unix), tz=timezone.utc).astimezone(ZONA_COLOMBIA).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            fecha_iso = str(fecha_unix)

    # Link del comentario: el del video + ?comment_id= (formato que recibe la plataforma:
    # https://www.tiktok.com/@usuario/video/ID?comment_id=ID_DEL_COMENTARIO). El enlace de compartir de la app móvil
    # (m.tiktok.com/v/...&share_comment_id=...&u_code=...) solo se usa si no hay URL del video.
    cid = c.get("cid", "")
    share_info = c.get("share_info") or {}
    share_url = share_info.get("url", "") if isinstance(share_info, dict) else ""
    base_video = ""
    if video_url:
        m_base = re.match(r"(https?://[^/?#]+/@[^/?#]+/(?:video|photo)/\d+)", video_url)
        base_video = m_base.group(1) if m_base else video_url.split("?")[0]
    comment_url = f"{base_video}?comment_id={cid}" if (base_video and cid) else share_url

    return {
        "comment_id": cid,
        "comment_url": comment_url,
        "autor": nickname,
        "usuario": unique_id,
        "perfil_url": f"https://www.tiktok.com/@{unique_id}" if unique_id else "",
                "texto": limpiar_texto(c.get("text", "")),
        "fecha": fecha_iso,
        "likes": c.get("digg_count", 0),
        "respuestas_count": c.get("reply_comment_total", 0),
        "tipo": tipo,
    }

async def cerrar_popups(page):
    """Cierra el modal de login que TikTok muestra a usuarios sin sesión."""
    try:
        await page.keyboard.press("Escape")
    except Exception:
        pass
    for selector in [
        '[data-e2e="modal-close-inner-button"]',
        'div[role="dialog"] [aria-label="Close"]',
        'div[role="dialog"] [aria-label="Cerrar"]',
    ]:
        try:
            btn = await page.query_selector(selector)
            if btn:
                await btn.click()
                await asyncio.sleep(0.5)
        except Exception:
            pass

async def iniciar_sesion(playwright):
    """Guarda una sesión local de TikTok para reducir bloqueos/comentarios ocultos."""
    print("\n" + "=" * 60)
    print("  CONFIGURACIÓN DE SESIÓN DE TIKTOK")
    print("=" * 60)
    print("\n  Se abrirá TikTok en el navegador.")
    print("  1. Inicia sesión si TikTok lo pide.")
    print("  2. Cierra avisos/captcha si aparecen.")
    print("  3. Cuando veas TikTok cargado, vuelve aquí y presiona ENTER.\n")
    input("  Presiona ENTER para abrir TikTok...")

    CARPETA_SESION.mkdir(parents=True, exist_ok=True)
    context = await playwright.chromium.launch_persistent_context(
        user_data_dir=str(CARPETA_SESION),
        headless=False,
        viewport={"width": 1280, "height": 900},
        locale="es-CO",
        timezone_id="America/Bogota",
        args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
    )
    page = context.pages[0] if context.pages else await context.new_page()
    await page.goto("https://www.tiktok.com", wait_until="domcontentloaded", timeout=40000)
    input("\n  → Presiona ENTER cuando TikTok esté cargado y listo: ")
    await context.close()
    print(f"\n  ✓ Sesión TikTok guardada en: {CARPETA_SESION.resolve()}")

async def intentar_cargar_respuestas(page):
    """Hace clic en todos los «Ver N respuestas» / «Ver más» del panel, en una sola pasada
    dentro de la página. Se buscan los textos en los elementos finales (TikTok los pone en
    DIV/SPAN dentro del botón) y se hace clic en su botón. Antes se revisaban uno por uno
    desde Python solo los primeros 200 elementos y se saltaban muchos."""
    try:
        clicks = await page.evaluate(JS_CLIC_RESPUESTAS)
        if clicks:
            await asyncio.sleep(PAUSA_CLICK_RESPUESTAS_SEGUNDOS)
        return clicks > 0
    except Exception:
        return False


JS_CLIC_RESPUESTAS = r"""() => {
  const patron = /^(ver|view)\s.*(respuesta|repl|m[aá]s|more)/i;
  const hojas = [...document.querySelectorAll('*')].filter(e => {
    if (e.children.length !== 0) return false;
    const texto = (e.innerText || '').trim();
    return texto.length < 40 && patron.test(texto);
  });
  const botones = [...new Set(hojas.map(e => e.closest('button,[role=button]') || e))];
  botones.slice(0, 60).forEach(b => b.click());
  return botones.length;
}"""

async def video_no_disponible(page) -> bool:
    """TikTok abre la página pero dice que el video no está disponible (borrado o privado)."""
    try:
        return await page.evaluate(r"""() => !document.querySelector('[data-e2e="comment-icon"], [data-e2e="browse-comment-icon"]')
            && /no est[aá] disponible|not available|isn.t available|unavailable|video eliminado|privado/i.test(document.body.innerText || '')""")
    except Exception:
        return False


async def abrir_video_desde_perfil(page, url):
    """Entra al perfil del autor y hace clic en el video (navegación interna de TikTok).
    Devuelve True si el video quedó abierto."""
    m = re.search(r"tiktok\.com/(@[^/?#]+)/video/(\d+)", url)
    if not m:
        return False
    usuario, video_id = m.groups()
    try:
        # Tras el 403 el navegador sigue cargando su página de error: se espera a que termine,
        # si no, la navegación al perfil queda «interrumpida».
        try:
            await page.wait_for_load_state("load", timeout=5000)
        except Exception:
            pass
        await page.goto(f"https://www.tiktok.com/{usuario}", wait_until="domcontentloaded", timeout=40000)
        enlace = page.locator(f'a[href*="/video/{video_id}"]').first
        for _ in range(8):
            if await enlace.count():
                break
            await page.mouse.wheel(0, 1500)
            await asyncio.sleep(1.5)
        if not await enlace.count():
            print("  (el video no aparece en el perfil)")
            return False
        await enlace.click()
        await page.wait_for_url(f"**/video/{video_id}**", timeout=15000)
        print("  ↪ Abierto desde el perfil (TikTok bloqueó la apertura directa).")
        return True
    except Exception as exc:
        print(f"  (tampoco se pudo entrar por el perfil: {str(exc).splitlines()[0][:160]})")
        return False

async def abrir_panel_comentarios_si_hace_falta(page):
    """Abre y fija la pestaña Comentarios.

    En la vista desktop TikTok suele mostrar pestañas: Comentarios, Creador,
    Relacionado. Si queda activa otra pestaña, no aparece el listado real.

    Desde oct. 2026 TikTok no carga los comentarios hasta pulsar el ícono de
    comentarios del video (abre un panel lateral y recién ahí pide
    /api/comment/list/). El texto «Comentarios» suelto ya no abre nada, así que
    primero se pulsa ese ícono si la lista aún no está en pantalla.
    """
    try:
        if not await page.query_selector('[data-e2e="comment-level-1"]'):
            icono = await page.query_selector('[data-e2e="comment-icon"]')
            if icono:
                await icono.click()
                await asyncio.sleep(2.0)
                return True
    except Exception:
        pass
    try:
        clicked = await page.evaluate(
            """
            () => {
              const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
              const nodes = Array.from(document.querySelectorAll('button, div[role="tab"], div[role="button"], span, p'));
              const tab = nodes.find(el => norm(el.innerText || el.textContent) === 'comentarios');
              if (tab) {
                tab.click();
                return true;
              }
              return false;
            }
            """
        )
        if clicked:
            await asyncio.sleep(1.0)
            return True
    except Exception:
        pass

    for selector in [
        '[data-e2e="browse-comment"]',
        '[data-e2e="comment-icon"]',
        'button[aria-label*="comment" i]',
        'button[aria-label*="comentario" i]',
    ]:
        try:
            boton = await page.query_selector(selector)
            if boton:
                await boton.click()
                await asyncio.sleep(1.0)
                return True
        except Exception:
            continue
    return False

async def obtener_panel_comentarios(page):
    """Devuelve coordenadas/estado del panel derecho de comentarios."""
    try:
        return await page.evaluate(
            """
            () => {
              const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
              const isVisible = (el) => {
                const r = el.getBoundingClientRect();
                return r.width > 120 && r.height > 80 && r.bottom > 0 && r.right > 0;
              };

              const countNode = Array.from(document.querySelectorAll('div, span, p'))
                .find(el => /\\d+[\\s,.]*comentarios/.test(norm(el.innerText || el.textContent)) && isVisible(el));

              let panel = null;
              if (countNode) {
                let cur = countNode.parentElement;
                while (cur && cur !== document.body) {
                  const r = cur.getBoundingClientRect();
                  const text = norm(cur.innerText);
                  if (
                    r.left > window.innerWidth * 0.45 &&
                    r.height > 260 &&
                    text.includes('comentarios') &&
                    (text.includes('responder') || text.includes('respuesta') || text.includes('me gusta'))
                  ) {
                    panel = cur;
                    break;
                  }
                  cur = cur.parentElement;
                }
              }

              if (!panel) {
                const candidates = Array.from(document.querySelectorAll('div, aside, section'))
                  .filter(el => {
                    const r = el.getBoundingClientRect();
                    const text = norm(el.innerText);
                    return (
                      r.left > window.innerWidth * 0.45 &&
                      r.height > 300 &&
                      text.includes('comentarios') &&
                      (text.includes('responder') || text.includes('respuesta') || text.includes('me gusta'))
                    );
                  })
                  .sort((a, b) => b.getBoundingClientRect().height - a.getBoundingClientRect().height);
                panel = candidates[0] || null;
              }

              if (!panel) return null;
              const r = panel.getBoundingClientRect();

              const scrollables = Array.from(panel.querySelectorAll('div, section, ul'))
                .filter(el => el.scrollHeight > el.clientHeight + 40)
                .sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight));
              const scrollEl = scrollables[0] || (panel.scrollHeight > panel.clientHeight + 40 ? panel : null);

              return {
                x: Math.round(r.left + r.width / 2),
                y: Math.round(Math.min(r.top + r.height * 0.55, window.innerHeight - 80)),
                hasScrollable: Boolean(scrollEl),
                commentsText: norm(panel.innerText).slice(0, 500),
              };
            }
            """
        )
    except Exception:
        return None

async def preparar_scroll_seguro_tiktok(page):
    """Evita que el scroll global cambie al siguiente post/video/foto.

    TikTok usa scroll global para navegar entre publicaciones. El scraper debe
    desplazar únicamente el contenedor de comentarios; si ese contenedor no se
    encuentra, es mejor detenerse que mover la página principal.
    """
    try:
        await page.evaluate(
            """
            () => {
              if (window.__codexTikTokScrollGuard) return;
              window.__codexTikTokScrollGuard = true;
              window.addEventListener('wheel', (ev) => {
                const path = ev.composedPath ? ev.composedPath() : [];
                const insideComments = path.some((el) => {
                  if (!el || !el.querySelectorAll) return false;
                  const text = (el.innerText || '').toLowerCase();
                  return (
                    el.querySelector('[data-e2e="comment-item"], [data-e2e="comment-list"]') ||
                    (text.includes('comentarios') && (text.includes('responder') || text.includes('respuesta'))) ||
                    text.includes('reply')
                  );
                });
                if (!insideComments) {
                  ev.preventDefault();
                  ev.stopPropagation();
                }
              }, { capture: true, passive: false });
            }
            """
        )
    except Exception:
        pass

async def hacer_scroll_comentarios(page):
    """Hace scroll solo dentro del contenedor real de comentarios.

    No usa PageDown ni window.scroll ni mouse wheel global porque en TikTok eso
    puede cambiar al siguiente post o mover una imagen/carrusel.
    """
    try:
        scrolleado = await page.evaluate(
            """
            () => {
              const isScrollable = (el) =>
                el &&
                el.scrollHeight > el.clientHeight + 60 &&
                window.getComputedStyle(el).display !== 'none';

              const firstComment = document.querySelector(
                '[data-e2e="comment-item"], div[class*="DivCommentItem"], div[class*="CommentItem"]'
              );

              let target = null;
              if (firstComment) {
                let cur = firstComment.parentElement;
                while (cur && cur !== document.body) {
                  const r = cur.getBoundingClientRect();
                  if (isScrollable(cur) && r.height > 180) {
                    target = cur;
                    break;
                  }
                  cur = cur.parentElement;
                }
              }

              if (!target) {
                const candidates = Array.from(document.querySelectorAll(
                  '[data-e2e="comment-list"], [data-e2e="search-comment-container"], div[class*="CommentList"], div[class*="DivCommentList"]'
                ));
                target = candidates.find(isScrollable) || null;
              }

              if (!target) return false;

              const before = target.scrollTop;
              target.scrollTop = Math.min(
                target.scrollTop + Math.max(520, target.clientHeight * 0.82),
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

    # Fallback seguro: si localizamos el panel derecho de comentarios, la rueda
    # se aplica dentro de ese panel. No usamos PageDown ni window.scroll.
    panel = await obtener_panel_comentarios(page)
    if panel:
        try:
            await page.mouse.move(panel["x"], panel["y"])
            await page.mouse.wheel(0, 760)
            await asyncio.sleep(0.25)
            return True
        except Exception:
            return False
    return False

async def diagnosticar_bloqueo_tiktok(page):
    """Devuelve texto de error si TikTok muestra login/captcha/bloqueo."""
    try:
        texto = (await page.locator("body").inner_text(timeout=3000)).lower()
    except Exception:
        return ""

    patrones = [
        ("captcha", "TikTok mostró captcha/verificación humana."),
        ("verify", "TikTok mostró verificación humana."),
        ("verifica", "TikTok mostró verificación humana."),
        ("verification", "TikTok mostró verificación humana."),
        ("drag", "TikTok mostró verificación con arrastre/alineación."),
        ("slider", "TikTok mostró verificación con arrastre/alineación."),
        ("align", "TikTok mostró verificación con arrastre/alineación."),
        ("rompecabezas", "TikTok mostró verificación con arrastre/alineación."),
        ("desliza", "TikTok mostró una pantalla que requiere interacción manual."),
        ("swipe", "TikTok mostró una pantalla que requiere interacción manual."),
        ("too many attempts", "TikTok limitó temporalmente los intentos."),
    ]
    for patron, mensaje in patrones:
        if patron in texto:
            return mensaje
    return ""

async def obtener_total_comentarios_visible(page):
    try:
        texto = await page.evaluate(
            """
            () => {
              const contador = document.querySelector('[data-e2e="comment-count"], [data-e2e="browse-comment-count"]');
              const texto = contador ? (contador.innerText || '').trim() : '';
              return /^[\\d.,]+$/.test(texto) ? texto : '';
            }
            """
        )
        if not texto:
            return None
        return int(re.sub(r"[^\d]", "", texto))
    except Exception:
        return None

async def esperar_intervencion_manual_tiktok(page, motivo, timeout=TIEMPO_INTERVENCION_MANUAL):
    """Pausa el flujo para que el usuario resuelva verificaciones de TikTok.

    No intenta resolver captchas/sliders automáticamente. Eso sería frágil y
    puede romper reglas de la plataforma. En cambio, deja la ventana abierta,
    espera a que el usuario cierre avisos o resuelva el círculo/slider, y luego
    reintenta la captura automáticamente.
    """
    print(f"  ⏸ {motivo}")
    print(f"  Acción requerida: resuelve/cierra esa pantalla en la ventana de TikTok.")
    print(f"  Esperaré hasta {timeout} segundos y continuaré automáticamente cuando desaparezca.")

    inicio = asyncio.get_event_loop().time()
    ultimo_aviso = 0
    while asyncio.get_event_loop().time() - inicio < timeout:
        await asyncio.sleep(3)
        bloqueo = await diagnosticar_bloqueo_tiktok(page)
        if not bloqueo:
            print("  ✓ Intervención resuelta. Continuando extracción...")
            await cerrar_popups(page)
            await preparar_scroll_seguro_tiktok(page)
            return True
        transcurrido = int(asyncio.get_event_loop().time() - inicio)
        if transcurrido - ultimo_aviso >= 30:
            print(f"  … esperando intervención manual ({transcurrido}/{timeout}s)")
            ultimo_aviso = transcurrido

    print("  ⚠ Tiempo agotado esperando intervención manual.")
    return False

async def esperar_nuevos_comentarios(evento_nuevo, total_actual, capturados, timeout=ESPERA_RED_SEGUNDOS):
    """Espera una respuesta JSON nueva sin bloquear innecesariamente."""
    if len(capturados) > total_actual:
        return True
    try:
        await asyncio.wait_for(evento_nuevo.wait(), timeout=timeout)
        evento_nuevo.clear()
    except asyncio.TimeoutError:
        return len(capturados) > total_actual
    return len(capturados) > total_actual

async def asegurar_video_actual(page, video_id, video_url):
    """Si TikTok navegó accidentalmente a otro video, vuelve al esperado."""
    try:
        actual = page.url
        match = re.search(r"/video/(\d+)", actual)
        if match and match.group(1) != str(video_id):
            print("  ⚠ TikTok cambió a otro post; regresando al video esperado.")
            await page.goto(video_url, wait_until="domcontentloaded", timeout=40000)
            await asyncio.sleep(2)
            await cerrar_popups(page)
            await abrir_panel_comentarios_si_hace_falta(page)
            await preparar_scroll_seguro_tiktok(page)
            return False
    except Exception:
        pass
    return True

def actualizar_query_url(url, cambios):
    """Devuelve la URL con parámetros modificados, conservando los demás."""
    parsed = urlparse(url)
    query = parse_qs(parsed.query, keep_blank_values=True)
    for key, value in cambios.items():
        query[key] = [str(value)]
    new_query = urlencode(query, doseq=True)
    return urlunparse(parsed._replace(query=new_query))

def url_api_es_del_video(api_url, video_id):
    try:
        query = parse_qs(urlparse(api_url).query)
        aweme_id = (query.get("aweme_id") or [""])[0]
        return not aweme_id or str(aweme_id) == str(video_id)
    except Exception:
        return False

async def esperar_url_comentarios(page, timeout_ms=12000):
    """Espera la primera request válida de comentarios de TikTok."""
    try:
        async with page.expect_response(
            lambda r: "/api/comment/list/" in r.url and r.status == 200,
            timeout=timeout_ms,
        ) as resp_info:
            await abrir_panel_comentarios_si_hace_falta(page)
            await asyncio.sleep(1.0)
            await hacer_scroll_comentarios(page)
        response = await resp_info.value
        data = await response.json()
        return response.url, data
    except Exception:
        return "", {}

async def fetch_tiktok_json(page, api_url):
    """Ejecuta fetch dentro del navegador para conservar sesión/cookies/contexto."""
    return await page.evaluate(
        """
        async (url) => {
          const resp = await fetch(url, {
            method: 'GET',
            credentials: 'include',
            headers: {
              'accept': '*/*',
              'referer': location.href
            }
          });
          const text = await resp.text();
          let json = null;
          try { json = JSON.parse(text); } catch (e) {}
          return { ok: resp.ok, status: resp.status, json, text };
        }
        """,
        api_url,
    )

async def obtener_comentarios_tiktok_api(page, primera_url, primera_data, video_id, video_url):
    """Pagina comentarios de TikTok por cursor sin usar scroll visual."""
    capturados = {}
    claves = set()
    cursor = 0

    def agregar_comentarios(data, tipo_default="comentario"):
        nuevos = 0
        comentarios = (data or {}).get("comments") or []
        for c in comentarios:
            tipo = "respuesta" if tipo_default == "respuesta" else "comentario"
            parsed = parsear_comentario(c, video_id, video_url, tipo)
            cid = parsed["comment_id"]
            clave = clave_usuario_texto(parsed.get("usuario", ""), parsed.get("texto", ""))
            if (
                cid and
                cid not in capturados and
                clave not in claves and
                not parece_texto_invalido(parsed.get("texto", ""), parsed.get("usuario", ""), parsed.get("autor", ""))
            ):
                capturados[cid] = parsed
                claves.add(clave)
                nuevos += 1
        return nuevos

    total_nuevos = agregar_comentarios(primera_data)
    paginas_con_datos = 1
    cursor = int((primera_data or {}).get("cursor") or len(capturados) or 0)
    has_more = int((primera_data or {}).get("has_more") or 0)
    print(f"  → API TikTok página 1: +{total_nuevos} (total: {len(capturados)})")

    for pagina in range(2, MAX_PAGINAS_API + 1):
        if not has_more:
            break

        api_url = actualizar_query_url(
            primera_url,
            {
                "cursor": cursor,
                "count": COUNT_POR_PAGINA,
                "aweme_id": video_id,
            },
        )
        resp = await fetch_tiktok_json(page, api_url)
        if not resp.get("ok"):
            print(f"  ⚠ API TikTok respondió HTTP {resp.get('status')}.")
            break
        data = resp.get("json") or {}
        if data.get("status_code") not in (None, 0):
            print(f"  ⚠ API TikTok devolvió status_code={data.get('status_code')}.")
            break

        nuevos = agregar_comentarios(data)
        cursor_nuevo = int(data.get("cursor") or cursor)
        has_more = int(data.get("has_more") or 0)
        print(f"  → API TikTok página {pagina}: +{nuevos} (total: {len(capturados)})")

        if nuevos == 0 or cursor_nuevo == cursor:
            break
        paginas_con_datos += 1
        cursor = cursor_nuevo
        await asyncio.sleep(PAUSA_API_SEGUNDOS)

    if INTENTAR_CARGAR_RESPUESTAS and paginas_con_datos > 1:
        await obtener_respuestas_tiktok_api(page, primera_url, video_id, video_url, capturados, claves)

    return list(capturados.values())

async def obtener_respuestas_tiktok_api(page, primera_url, video_id, video_url, capturados, claves):
    """Intenta paginar respuestas de comentarios con reply_comment_total > 0."""
    comentarios_con_respuestas = [
        c for c in list(capturados.values())
        if c.get("tipo") == "comentario" and int(c.get("respuestas_count") or 0) > 0
    ]
    if not comentarios_con_respuestas:
        return

    print(f"  Buscando respuestas en {len(comentarios_con_respuestas)} comentarios...")
    parsed = urlparse(primera_url)
    reply_path = parsed.path.replace("/api/comment/list/", "/api/comment/list/reply/")
    if reply_path == parsed.path:
        reply_path = "/api/comment/list/reply/"
    base_reply_url = urlunparse(parsed._replace(path=reply_path))

    for top in comentarios_con_respuestas:
        parent_id = top.get("comment_id")
        cursor = 0
        for pagina in range(1, 8):
            api_url = actualizar_query_url(
                base_reply_url,
                {
                    "item_id": video_id,
                    "aweme_id": video_id,
                    "comment_id": parent_id,
                    "cursor": cursor,
                    "count": 20,
                },
            )
            resp = await fetch_tiktok_json(page, api_url)
            if not resp.get("ok"):
                break
            data = resp.get("json") or {}
            comentarios = data.get("comments") or []
            nuevos = 0
            for c in comentarios:
                parsed_comment = parsear_comentario(c, video_id, video_url, "respuesta")
                cid = parsed_comment["comment_id"]
                clave = clave_usuario_texto(parsed_comment.get("usuario", ""), parsed_comment.get("texto", ""))
                if (
                    cid and
                    cid not in capturados and
                    clave not in claves and
                    not parece_texto_invalido(parsed_comment.get("texto", ""), parsed_comment.get("usuario", ""), parsed_comment.get("autor", ""))
                ):
                    capturados[cid] = parsed_comment
                    claves.add(clave)
                    nuevos += 1

            if nuevos:
                print(f"  → Respuestas {parent_id} página {pagina}: +{nuevos}")

            cursor_nuevo = int(data.get("cursor") or cursor)
            has_more = int(data.get("has_more") or 0)
            if not has_more or cursor_nuevo == cursor or nuevos == 0:
                break
            cursor = cursor_nuevo
            await asyncio.sleep(PAUSA_RESPUESTAS_SEGUNDOS)

async def capturar_comentarios_visibles(page, video_id, video_url, capturados, claves_capturadas):
    """Fallback: lee comentarios visibles si la captura de red no produjo filas."""
    try:
        visibles = await page.evaluate(
            """
            () => {
              const limpiar = (txt) => (txt || '').replace(/\\s+/g, ' ').trim();
              const nodos = Array.from(document.querySelectorAll(
                '[data-e2e="comment-item"], div[class*="DivCommentItem"], div[class*="CommentItem"]'
              ));
              const resultados = [];
              const vistos = new Set();

              for (const nodo of nodos) {
                const textoCompleto = limpiar(nodo.innerText);
                if (!textoCompleto || textoCompleto.length < 3) continue;

                const enlace = Array.from(nodo.querySelectorAll('a[href*="/@"]'))
                  .map(a => {
                    const href = a.getAttribute('href') || '';
                    const match = href.match(/@([^/?]+)/);
                    return { user: match ? match[1] : '', label: limpiar(a.innerText), href };
                  })
                  .find(x => x.user);

                if (!enlace) continue;

                const piezas = Array.from(nodo.querySelectorAll('span, p'))
                  .map(s => limpiar(s.innerText))
                  .filter(Boolean);

                let texto = piezas
                  .filter(t => t !== enlace.user && t !== enlace.label)
                  .filter(t => t.toLowerCase() !== enlace.user.toLowerCase())
                  .filter(t => t.toLowerCase() !== enlace.label.toLowerCase())
                  .filter(t => !/^(responder|reply|ver traducci[oó]n|translate|me gusta|like)$/i.test(t))
                  .sort((a, b) => b.length - a.length)[0] || '';

                if (!texto) {
                  texto = textoCompleto
                    .replace(enlace.label || enlace.user, '')
                    .replace(/Responder|Reply|Ver traducci[oó]n|Translate|Me gusta|Like/gi, '')
                    .trim();
                }

                if (!texto || texto.length < 2) continue;
                if (texto.toLowerCase() === enlace.user.toLowerCase()) continue;
                if (texto.toLowerCase() === enlace.label.toLowerCase()) continue;
                const key = `${enlace.user}|${texto}`;
                if (vistos.has(key)) continue;
                vistos.add(key);

                resultados.push({
                  usuario: enlace.user,
                  autor: enlace.label || enlace.user,
                  perfil_url: `https://www.tiktok.com/@${enlace.user}`,
                  texto
                });
              }
              return resultados;
            }
            """
        )

        nuevos = 0
        for c in visibles or []:
            texto = limpiar_texto(c.get("texto", ""))
            usuario = c.get("usuario", "")
            autor = c.get("autor", usuario)
            clave = clave_usuario_texto(usuario, texto)
            if (
                not texto or
                not usuario or
                clave in claves_capturadas or
                parece_texto_invalido(texto, usuario, autor)
            ):
                continue
            cid = f"dom_{video_id}_{abs(hash(usuario + texto))}"
            if cid in capturados:
                continue
            capturados[cid] = {
                "video_id": video_id,
                "video_url": video_url,
                "tipo": "comentario",
                "comment_id": cid,
                "comment_url": video_url,
                "autor": autor,
                "usuario": usuario,
                "perfil_url": c.get("perfil_url", ""),
                "texto": texto,
                "fecha": "",
                "likes": 0,
                "respuestas_count": 0,
            }
            claves_capturadas.add(clave)
            nuevos += 1
        return nuevos
    except Exception:
        return 0

async def procesar_video(page, url, espera_verificacion=None):
    print(f"\n{'─'*60}")
    print(f"Procesando: {url}")

    match = re.search(r"/video/(\d+)", url)
    video_id = match.group(1) if match else url
    if not re.search(r"tiktok\.com/.*/(video|photo)/\d+", url):
        registrar_omitido(video_id, url, "el enlace no es de un video de TikTok")
        return []

    capturados = {}
    claves_capturadas = set()
    evento_nuevo_comentario = asyncio.Event()
    # Primera respuesta de comentarios (no de respuestas): sirve para paginar por la API.
    # Se guarda aquí porque TikTok la pide al abrir el panel, antes de que se empiece a esperarla.
    primera_respuesta = {}
    # has_more de la última página de comentarios principales: 0 = TikTok ya entregó todos.
    lista_principal = {}

    async def manejar_respuesta(response):
        try:
            req_url = response.url
            if "/api/comment/list/" not in req_url:
                return
            if not url_api_es_del_video(req_url, video_id):
                return
            if response.status != 200:
                return
            try:
                data = await response.json()
            except Exception:
                return
            if "/api/comment/list/reply/" not in req_url:
                if not primera_respuesta:
                    primera_respuesta.update(url=req_url, data=data)
                lista_principal["has_more"] = int(data.get("has_more") or 0)

            es_reply = "/api/comment/list/reply/" in req_url
            comentarios = data.get("comments") or []
            for c in comentarios:
                tipo = "respuesta" if es_reply else "comentario"
                parsed = parsear_comentario(c, video_id, url, tipo)
                cid = parsed["comment_id"]
                clave = clave_usuario_texto(parsed.get("usuario", ""), parsed.get("texto", ""))
                if (
                    cid and
                    cid not in capturados and
                    clave not in claves_capturadas and
                    not parece_texto_invalido(parsed.get("texto", ""), parsed.get("usuario", ""), parsed.get("autor", ""))
                ):
                    capturados[cid] = parsed
                    claves_capturadas.add(clave)
                    evento_nuevo_comentario.set()
        except Exception:
            pass

    page.on("response", lambda r: asyncio.ensure_future(manejar_respuesta(r)))

    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=40000)
    except Exception as e:
        # Con sesión iniciada, TikTok a veces responde 403 al abrir un video directamente,
        # pero sí lo muestra si se entra por el perfil y se hace clic en él.
        if not await abrir_video_desde_perfil(page, url):
            print(f"  ✗ Error cargando la página: {str(e).splitlines()[0]}")
            return None  # bloqueado: main() lo reintenta sin sesión

    await asyncio.sleep(3)
    await cerrar_popups(page)
    info_post = await leer_info_video(page, video_id)
    if info_post.get("descripcion") or info_post.get("fecha_unix"):
        INFO_VIDEOS[str(video_id)] = info_post
        print(f"  Post: {info_post.get('descripcion', '')[:90]!r} | likes={info_post.get('likes', '?')} comentarios={info_post.get('comentarios', '?')}")
    if await video_no_disponible(page):
        registrar_omitido(video_id, url, "el video no está disponible (borrado, privado o restringido)")
        return []
    await abrir_panel_comentarios_si_hace_falta(page)
    await preparar_scroll_seguro_tiktok(page)
    await asyncio.sleep(2)

    bloqueo = await diagnosticar_bloqueo_tiktok(page)
    if bloqueo:
        print(f"  ⚠ {bloqueo}")
        resuelto = await esperar_intervencion_manual_tiktok(page, bloqueo, timeout=espera_verificacion or TIEMPO_INTERVENCION_MANUAL)
        if not resuelto:
            registrar_omitido(video_id, url, bloqueo)
            return []
    print("  Cargando comentarios automáticamente...")
    if not primera_respuesta:
        for _ in range(10):  # TikTok suele responder 1-3 s después de abrir el panel
            if primera_respuesta:
                break
            await asyncio.sleep(0.5)
    # El total que entrega la API de TikTok es el del video; el texto de la página puede
    # ser el de otro video del feed lateral.
    total_api = (primera_respuesta.get("data") or {}).get("total") if primera_respuesta else None
    if primera_respuesta and not (primera_respuesta["data"].get("comments") or primera_respuesta["data"].get("has_more")):
        print("  Este video no tiene comentarios.")
        return []
    total_visible = int(total_api) if isinstance(total_api, int) and total_api > 0 else await obtener_total_comentarios_visible(page)
    objetivo_minimo = int(total_visible * OBJETIVO_COBERTURA_VISIBLE) if total_visible else None
    if total_visible:
        print(f"  Comentarios visibles en TikTok: {total_visible} | objetivo aprox.: {objetivo_minimo}")

    def incorporar_resultados_api(datos_api):
        """Mezcla resultados de la paginación API con la captura en vivo.

        Antes el scraper retornaba apenas la API entregaba cualquier cantidad
        de comentarios. En videos grandes eso podía cortar el proceso en 15-20
        filas y pasar al siguiente video. Ahora solo se considera suficiente si
        alcanza el objetivo calculado desde el contador visible de TikTok.
        """
        nuevos = 0
        for parsed in datos_api or []:
            cid = parsed.get("comment_id")
            clave = clave_usuario_texto(parsed.get("usuario", ""), parsed.get("texto", ""))
            if (
                cid and
                cid not in capturados and
                clave not in claves_capturadas and
                not parece_texto_invalido(parsed.get("texto", ""), parsed.get("usuario", ""), parsed.get("autor", ""))
            ):
                capturados[cid] = parsed
                claves_capturadas.add(clave)
                nuevos += 1
        return nuevos

    def captura_suficiente():
        if not objetivo_minimo:
            return len(capturados) >= COUNT_POR_PAGINA
        return len(capturados) >= objetivo_minimo

    if USAR_PAGINACION_API:
        print("  Buscando endpoint firmado de comentarios TikTok...")
        if primera_respuesta.get("data", {}).get("comments"):
            primera_url, primera_data = primera_respuesta["url"], primera_respuesta["data"]
        else:
            primera_url, primera_data = await esperar_url_comentarios(page, timeout_ms=12000)
        if not primera_url and primera_respuesta:  # llegó mientras se esperaba con otro filtro
            primera_url, primera_data = primera_respuesta["url"], primera_respuesta["data"]
        if primera_url and primera_data:
            print("  Endpoint detectado. Paginando por cursor sin scroll manual...")
            datos_api = await obtener_comentarios_tiktok_api(page, primera_url, primera_data, video_id, url)
            if datos_api:
                nuevos_api = incorporar_resultados_api(datos_api)
                print(f"  ✓ Total capturados por API TikTok: {len(capturados)} (+{nuevos_api})")
                if captura_suficiente():
                    return resultados_del_video(capturados, video_id, url)
                print("  API capturó poco frente al total visible; continúo con scroll automático del panel.")
            print("  ⚠ La paginación API no devolvió comentarios. Intentando método de respaldo.")
        else:
            print("  ⚠ No se detectó la primera request de comentarios.")
            resuelto = await esperar_intervencion_manual_tiktok(
                page,
                "TikTok no cargó el endpoint de comentarios. Cierra avisos, resuelve verificaciones o abre el panel de comentarios si aparece.",
                timeout=espera_verificacion or TIEMPO_INTERVENCION_MANUAL,
            )
            if resuelto:
                primera_url, primera_data = await esperar_url_comentarios(page, timeout_ms=12000)
                if primera_url and primera_data:
                    print("  Endpoint detectado tras intervención. Paginando por cursor...")
                    datos_api = await obtener_comentarios_tiktok_api(page, primera_url, primera_data, video_id, url)
                    if datos_api:
                        nuevos_api = incorporar_resultados_api(datos_api)
                        print(f"  ✓ Total capturados por API TikTok: {len(capturados)} (+{nuevos_api})")
                        if captura_suficiente():
                            return resultados_del_video(capturados, video_id, url)
                        print("  API capturó poco frente al total visible; continúo con scroll automático del panel.")
            print("  Intentando método de respaldo.")

    intentos_sin_nuevos = 0
    total_anterior = 0
    rondas_respuestas = 0
    motivo_fin = ""
    tiempo_inicio = asyncio.get_event_loop().time()

    for intento in range(MAX_INTENTOS_SCROLL):
        if asyncio.get_event_loop().time() - tiempo_inicio > TIEMPO_MAX_POR_VIDEO:
            print()
            print("  ⏱ Tiempo máximo alcanzado para este video.")
            motivo_fin = "tiempo máximo"
            break
        await asegurar_video_actual(page, video_id, url)

        total_antes_scroll = len(capturados)
        scrolleado = await hacer_scroll_comentarios(page)
        if not scrolleado:
            print("  ⚠ No se encontró el panel desplazable de comentarios; no se hará scroll global para evitar cambiar de post.")
            intentos_sin_nuevos += 1

        await esperar_nuevos_comentarios(
            evento_nuevo_comentario,
            total_antes_scroll,
            capturados,
            timeout=ESPERA_RED_SEGUNDOS,
        )

        if USE_DOM_FALLBACK and not capturados and intento >= 6:
            nuevos_dom = await capturar_comentarios_visibles(page, video_id, url, capturados, claves_capturadas)
            if nuevos_dom:
                print(f"  → Captura visible agregó {nuevos_dom} comentarios", end="\r")

        if INTENTAR_CARGAR_RESPUESTAS and intento % 4 == 0:
            await intentar_cargar_respuestas(page)
            await esperar_nuevos_comentarios(
                evento_nuevo_comentario,
                len(capturados),
                capturados,
                timeout=1.5,
            )

        total_actual = len(capturados)
        print(f"  → Comentarios capturados: {total_actual}", end="\r")

        if total_visible and total_actual >= total_visible:
            motivo_fin = "llegó al total del video"
            break
        if lista_principal.get("has_more") == 0:
            # TikTok ya entregó todos los comentarios principales: quedan solo respuestas.
            rondas_respuestas = rondas_respuestas + 1 if total_actual == total_anterior else 0
            total_anterior = total_actual
            if rondas_respuestas >= RONDAS_SOLO_RESPUESTAS:
                motivo_fin = "TikTok ya entregó todos los comentarios principales"
                break
            await intentar_cargar_respuestas(page)
            continue

        if total_actual == total_anterior:
            intentos_sin_nuevos += 1
        else:
            intentos_sin_nuevos = 0
        total_anterior = total_actual

        # Si TikTok avisó que quedan páginas (has_more=1), se insiste más: a veces tarda en entregarlas.
        limite = max(MAX_INTENTOS_SIN_NUEVOS, INTENTOS_SI_TIKTOK_TIENE_MAS) if lista_principal.get("has_more") == 1 else MAX_INTENTOS_SIN_NUEVOS
        if intentos_sin_nuevos >= limite:
            if objetivo_minimo and total_actual < objetivo_minimo and intentos_sin_nuevos < (MAX_INTENTOS_SIN_NUEVOS + INTENTOS_EXTRA_SI_FALTAN):
                await intentar_cargar_respuestas(page)
                continue
            motivo_fin = f"{intentos_sin_nuevos} intentos sin comentarios nuevos"
            break

    print(f"\n  ✓ Total capturados: {len(capturados)}" + (f" ({motivo_fin})" if motivo_fin else ""))

    return resultados_del_video(capturados, video_id, url)

def resultados_del_video(capturados, video_id, url):
    """Comentarios finales de un video, cada uno con el enlace y el id del video. Toda salida de
    procesar_video pasa por aquí: antes, cuando la API traía todo de una vez se devolvían sin
    video_url y el Excel no podía ponerlos debajo de su post."""
    resultados = []
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    claves_finales = set()
    for c in capturados.values():
        if str(c.get("comment_id", "")).startswith("dom_") and not USE_DOM_FALLBACK:
            continue
        clave = clave_usuario_texto(c.get("usuario", ""), c.get("texto", ""))
        if clave in claves_finales:
            continue
        if parece_texto_invalido(c.get("texto", ""), c.get("usuario", ""), c.get("autor", "")):
            continue
        claves_finales.add(clave)
        c["video_id"] = video_id
        c["video_url"] = url
        c["extraido_en"] = ts
        resultados.append(c)

    if not resultados:
        registrar_omitido(video_id, url, "sin comentarios capturables; se continúa con el siguiente video")

    return resultados


def seguidores_de_perfil(usuario, sesion=None):
    """Seguidores del perfil público de TikTok, o NO_DISPONIBLE."""
    import requests

    try:
        respuesta = (sesion or requests).get(
            f"https://www.tiktok.com/@{usuario}", timeout=10,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36",
                     "Accept-Language": "es-CO,es;q=0.9"},
        )
        texto = respuesta.text
        inicio = texto.find(f'"uniqueId":"{usuario}"')
        m = re.search(r'"followerCount":(\d+)', texto[inicio:] if inicio >= 0 else "")
        return int(m.group(1)) if m else NO_DISPONIBLE
    except Exception:
        return NO_DISPONIBLE


JS_SEGUIDORES = r"""async ([usuarios, hilos, pausa, segundos]) => {
  const salida = {}, fallos = {};
  const limite = Date.now() + segundos * 1000;
  let i = 0;
  async function trabajador() {
    while (i < usuarios.length && Date.now() < limite) {
      const u = usuarios[i++];
      try {
        const r = await fetch('/@' + encodeURIComponent(u), {credentials: 'include'});
        const t = await r.text();
        const k = t.indexOf('"uniqueId":"' + u + '"');
        const m = k >= 0 ? t.slice(k).match(/"followerCount":(\d+)/) : null;
        if (m) salida[u] = Number(m[1]);
        else { const clave = 'HTTP ' + r.status + (t.length < 5000 ? ' (página de verificación)' : ' (sin dato)'); fallos[clave] = (fallos[clave] || 0) + 1; }
      } catch (e) { fallos['error de red'] = (fallos['error de red'] || 0) + 1; }
      if (pausa) await new Promise(ok => setTimeout(ok, pausa));
    }
  }
  await Promise.all(Array.from({length: hilos}, trabajador));
  return {salida, fallos};
}"""

# Rondas de lectura de seguidores: (hilos en paralelo, pausa entre perfiles en ms, espera antes de
# la ronda en s, tiempo máximo de la ronda en s). Si TikTok frena (página de verificación), la
# segunda va más despacio; con el tope, los seguidores nunca alargan un paso más de ~2 min
# (lo que falte queda «No disponible» y la memoria de 7 días lo completa en las siguientes tandas).
RONDAS_SEGUIDORES = ((3, 0, 0, 60), (1, 900, 30, 60))

# Seguidores ya leídos (usuario -> [seguidores, fecha]); quienes comentan se repiten entre videos y
# tandas, así que no se vuelven a pedir durante DIAS_MEMORIA_SEGUIDORES días.
DIAS_MEMORIA_SEGUIDORES = 7


def _ruta_memoria_seguidores():
    return CARPETA_SESION.with_name("tiktok_seguidores.json")


def leer_memoria_seguidores() -> dict:
    import json
    from datetime import date, timedelta

    try:
        datos = json.loads(_ruta_memoria_seguidores().read_text(encoding="utf-8"))
    except Exception:
        return {}
    limite = (date.today() - timedelta(days=DIAS_MEMORIA_SEGUIDORES)).isoformat()
    return {u: v for u, v in datos.items() if isinstance(v, list) and len(v) == 2 and str(v[1]) >= limite}


def guardar_memoria_seguidores(memoria: dict) -> None:
    import json

    try:
        ruta = _ruta_memoria_seguidores()
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(memoria, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


async def agregar_seguidores_navegador(paginas, filas):
    """Seguidores leídos desde el navegador ya abierto (3 perfiles a la vez). Pedidos desde
    fuera del navegador, TikTok los frena tras ~30 perfiles; desde dentro no (86 de 86)."""
    if not LEER_SEGUIDORES:
        return filas
    pendientes = sorted({f.get("usuario") for f in filas if f.get("usuario")})
    if not pendientes:
        return filas
    from datetime import date

    memoria = leer_memoria_seguidores()
    encontrados = {u: memoria[u][0] for u in pendientes if u in memoria}
    print()
    print(f"  Leyendo los seguidores de {len(pendientes)} persona(s) que comentaron"
          f" ({len(encontrados)} ya conocidos de los últimos {DIAS_MEMORIA_SEGUIDORES} días)...")
    for hilos, pausa, espera, maximo in RONDAS_SEGUIDORES:
        for pagina in paginas:
            faltan = [u for u in pendientes if u not in encontrados]
            if not faltan:
                break
            if espera:
                print(f"  TikTok frenó la lectura de {len(faltan)} perfil(es); reintento en {espera} s, más despacio...")
                await asyncio.sleep(espera)
                espera = 0
            try:
                if not pagina.url.startswith("https://www.tiktok.com"):
                    await pagina.goto("https://www.tiktok.com/explore", wait_until="domcontentloaded", timeout=30000)
                resultado = await pagina.evaluate(JS_SEGUIDORES, [faltan, hilos, pausa, maximo]) or {}
                encontrados.update(resultado.get("salida") or {})
                if resultado.get("fallos"):
                    print(f"  Perfiles sin dato en esta ronda: {resultado['fallos']}")
            except Exception as exc:
                print(f"  ⚠ No se pudieron leer seguidores desde el navegador: {str(exc).splitlines()[0][:120]}")
        if len(encontrados) == len(pendientes):
            break
    print(f"  Seguidores leídos: {len(encontrados)} de {len(pendientes)} persona(s).")
    hoy = date.today().isoformat()
    memoria.update({u: [int(n), memoria.get(u, [0, hoy])[1] if u in memoria else hoy] for u, n in encontrados.items()})
    guardar_memoria_seguidores(memoria)
    for fila in filas:
        if fila.get("usuario") in encontrados:
            fila["seguidores"] = int(encontrados[fila["usuario"]])
    return filas


def agregar_seguidores(filas):
    """Completa "seguidores" de los comentarios que aún no lo tienen (respaldo sin navegador:
    4 perfiles a la vez, cada perfil una sola vez)."""
    if not LEER_SEGUIDORES:
        for fila in filas:
            fila["seguidores"] = NO_DISPONIBLE
        return filas
    from concurrent.futures import ThreadPoolExecutor
    import requests

    usuarios = sorted({f.get("usuario") for f in filas if f.get("usuario") and f.get("seguidores") in (None, "")})
    if not usuarios:
        return filas
    print()
    print(f"  Leyendo los seguidores de {len(usuarios)} persona(s) que comentaron...")
    sesion = requests.Session()
    with ThreadPoolExecutor(max_workers=4) as hilos:
        seguidores = dict(zip(usuarios, hilos.map(lambda u: seguidores_de_perfil(u, sesion), usuarios)))
    for fila in filas:
        if fila.get("seguidores") in (None, ""):
            fila["seguidores"] = seguidores.get(fila.get("usuario"), NO_DISPONIBLE)
    return filas


def guardar_csv(todos, archivo):
    with open(archivo, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CAMPOS_CSV)
        writer.writeheader()
        writer.writerows(todos)
    print(f"\n{'='*60}")
    print(f"✓ CSV guardado: {Path(archivo).resolve()}")
    print(f"  Total registros: {len(todos)}")
    print(f"{'='*60}")

def guardar_omitidos(archivo_comentarios):
    if not VIDEOS_OMITIDOS:
        return
    archivo = Path(archivo_comentarios)
    salida = archivo.with_name(archivo.stem + "_omitidos.csv")
    campos = ["video_id", "video_url", "razon", "extraido_en"]
    with open(salida, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=campos)
        writer.writeheader()
        writer.writerows(VIDEOS_OMITIDOS)
    print(f"\n  ↷ Reporte de omitidos guardado: {salida.resolve()}")

async def navegador_sin_sesion(p):
    """Navegador sin cuenta de TikTok: (browser o None, context, page).

    Si hay carpeta de sesión, se usa un perfil propio sin cuenta junto a ella y se conserva
    entre corridas: TikTok muestra menos verificaciones a un navegador que ya conoce que a
    uno nuevo cada vez."""
    if CARPETA_SESION.exists():
        perfil = CARPETA_SESION.with_name(CARPETA_SESION.name + "_sin_sesion")
        perfil.mkdir(parents=True, exist_ok=True)
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(perfil),
            headless=HEADLESS,
            viewport={"width": 1280, "height": 900},
            locale="es-CO",
            timezone_id="America/Bogota",
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        return None, context, context.pages[0] if context.pages else await context.new_page()
    browser = await p.chromium.launch(
        headless=HEADLESS,
        args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
    )
    context = await browser.new_context(
        viewport={"width": 1280, "height": 900},
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/149.0.0.0 Safari/537.36"
        ),
        locale="es-CO",
        timezone_id="America/Bogota",
    )
    await context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
    )
    return browser, context, await context.new_page()


async def main():
    print("=" * 60)
    print("  TikTok Comments Scraper — Vantia")
    print("=" * 60)

    if not VIDEOS_A_EXTRAER:
        print("\n⚠  Agrega URLs en VIDEOS_A_EXTRAER antes de correr el script.")
        return

    todos = []

    async with async_playwright() as p:
        if CARPETA_SESION.exists():
            print(f"\n  Usando sesión TikTok guardada: {CARPETA_SESION.resolve()}")
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(CARPETA_SESION),
                headless=HEADLESS,
                viewport={"width": 1280, "height": 900},
                locale="es-CO",
                timezone_id="America/Bogota",
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
            )
            browser = None
            page = context.pages[0] if context.pages else await context.new_page()
        else:
            print("\n  No hay sesión TikTok guardada. Usando navegador temporal.")
            browser, context, page = await navegador_sin_sesion(p)

        con_sesion = browser is None
        sin_sesion = None  # (browser, context, page) para videos que TikTok bloquea con la sesión
        for url in VIDEOS_A_EXTRAER:
            datos = await procesar_video(page, url)
            if datos is None and con_sesion:
                # Con la sesión, TikTok a veces bloquea (403) un video y hasta el perfil del autor;
                # sin sesión sí se ve con sus comentarios.
                print("  ↪ Reintentando sin sesión...")
                if sin_sesion is None:
                    sin_sesion = await navegador_sin_sesion(p)
                # Es un respaldo: si sin sesión aparece un captcha, no se espera 3 minutos.
                datos = await procesar_video(sin_sesion[2], url, espera_verificacion=ESPERA_VERIFICACION_SIN_SESION)
            if datos is None:
                match = re.search(r"/video/(\d+)", url)
                registrar_omitido(match.group(1) if match else url, url, "TikTok no dejó abrir el video")
                datos = []
            todos.extend(datos)

        if todos:
            await agregar_seguidores_navegador([page] + ([sin_sesion[2]] if sin_sesion else []), todos)
        await context.close()
        if browser:
            await browser.close()
        if sin_sesion:
            await sin_sesion[1].close()
            if sin_sesion[0]:
                await sin_sesion[0].close()

    if todos:
        agregar_seguidores(todos)
        guardar_csv(todos, ARCHIVO_SALIDA)
    else:
        print("\n⚠  No se capturaron comentarios.")
        print("   Se omitieron los videos sin comentarios capturables y se continuó con los demás.")
        guardar_csv([], ARCHIVO_SALIDA)
    guardar_omitidos(ARCHIVO_SALIDA)
    guardar_info_videos(ARCHIVO_SALIDA)

if __name__ == "__main__":
    asyncio.run(main())
