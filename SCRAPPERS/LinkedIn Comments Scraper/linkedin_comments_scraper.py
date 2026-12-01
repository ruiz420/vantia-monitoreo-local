"""
LinkedIn Comments Scraper — vía Playwright
Extrae comentarios de publicaciones de LinkedIn dados sus links: usuario,
texto del comentario y seguidores de cada comentarista.

Usa una sesión guardada de LinkedIn (Configuracion/Sesiones/LinkedIn) — a
diferencia de Instagram/Facebook, LinkedIn bloquea casi todo a quien no
tiene sesión iniciada, así que esto es obligatorio, no opcional.

IMPORTANTE — primera vez que se usa este scraper:
LinkedIn detecta navegación automatizada con más facilidad que Instagram o
Facebook, y puede restringir temporalmente la cuenta usada para esto. Usa
una cuenta secundaria dedicada a este propósito, no tu cuenta personal.

Nota para quien mantenga este archivo: los selectores de LinkedIn (clases
CSS) cambian con cierta frecuencia y no se pudieron probar contra una
sesión real al escribir este archivo (no había sesión de LinkedIn
disponible). Si algo deja de funcionar, lo primero a revisar es
_extraer_comentarios_visibles() y _extraer_seguidores_de_perfil() más
abajo — están escritos para tolerar varias variantes de selector, pero
LinkedIn puede introducir una que no esté contemplada.
"""

import asyncio
import csv
import importlib.util
import random
import re
import urllib.parse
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
parse_social_count = _cargar_modulo_hermano("formato_numeros.py").parse_social_count

# ══════════════════════════════════════════════════════════════
#  CONFIGURACIÓN
# ══════════════════════════════════════════════════════════════

CARPETA_SESION = Path("sesion_linkedin")

# Alternativa a "Guardar sesión LinkedIn" (navegador interactivo): pegar
# directamente la cookie li_at desde Configuración. li_at es la cookie de
# autenticación de LinkedIn — se saca abriendo linkedin.com ya logueado,
# F12 -> Application/Almacenamiento -> Cookies -> www.linkedin.com -> li_at.
# Si viene con valor, tiene prioridad sobre la sesión guardada (permite
# renovar pegando una cookie fresca sin volver a pasar por el login).
LI_AT_COOKIE = ""

POSTS_A_EXTRAER = [
    # "https://www.linkedin.com/posts/empresa_titulo-del-post-activity-1234567890/",
]

ARCHIVO_SALIDA = f"comentarios_linkedin_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
INCLUIR_RESPUESTAS = True
TIEMPO_MAX_POR_POST = 120
MAX_INTENTOS_SIN_NUEVOS = 8
MAX_INTENTOS_SCROLL = 60
HEADLESS = False

# Pausa al azar entre perfiles (los intervalos regulares delatan a un robot).
PAUSA_PERFILES_MIN_MS = 3500
PAUSA_PERFILES_MAX_MS = 7500
# Tope de perfiles distintos a visitar por post para leer sus seguidores (None = todos). Visitar decenas de perfiles
# seguidos es lo que más levanta sospechas en LinkedIn; los que queden fuera salen con "seguidores" vacío.
MAX_PERFILES_SEGUIDORES = 60

# Seguidores por Apify (opcional): con token, los seguidores de cada comentarista se piden al actor
# socialhz/apify-linkedin-scraper-API (sin sesión de LinkedIn) en vez de visitar sus perfiles con la cuenta.
APIFY_TOKEN = ""
APIFY_ACTOR = "socialhz~apify-linkedin-scraper-API"
APIFY_TAMANO_LOTE = 100

# Hook opcional para orquestación externa (mismo patrón que
# instagram_comments_scraper_2.py / facebook_comments_scraper.py):
#   PROGRESS_CALLBACK(indice_1_based, total, url, cantidad_comentarios, error_o_None)
PROGRESS_CALLBACK = None

# ══════════════════════════════════════════════════════════════

CAMPOS_CSV = [
    "post_url", "comment_id", "comment_url", "autor", "usuario",
    "perfil_url", "texto", "seguidores", "fecha", "likes",
    "respuestas_count", "extraido_en",
]

LINKEDIN_COOKIE_BUTTON_TEXTS = ["Aceptar", "Accept", "Allow all cookies", "Permitir todas"]

# Config del flujo compartido de sesión (ver _sistema/browser_session.py —
# antes cada scraper con login tenía su propia copia casi idéntica de este
# bloque completo: menú, elegir navegador, cerrar cookies, guardar sesión).
SESION_CONFIG = sesion_navegador.SesionConfig(
    nombre_plataforma="LinkedIn",
    carpeta_sesion=CARPETA_SESION,
    login_url="https://www.linkedin.com/login",
    cookie_button_texts=LINKEDIN_COOKIE_BUTTON_TEXTS,
    cookie_click_wait_ms=500,
    advertencias_extra=[
        "⚠  Usa una cuenta SECUNDARIA/desechable, no tu cuenta personal:",
        "   LinkedIn detecta navegación automatizada más fácil que Instagram",
        "   o Facebook y puede restringir temporalmente la cuenta.",
    ],
    instrucciones_login=[
        "1. Inicia sesión con la cuenta secundaria destinada a este monitoreo.",
        "2. Si LinkedIn pide verificación (correo, captcha), complétala normalmente.",
        "3. Cuando veas tu feed (inicio) con la cuenta iniciada, vuelve aquí.",
    ],
)


def limpiar_texto(texto: str) -> str:
    return " ".join((texto or "").split())


async def iniciar_sesion(playwright):
    await sesion_navegador.iniciar_sesion_navegador(playwright, SESION_CONFIG)


# ══════════════════════════════════════════════════════════════
#  EXTRACCIÓN DE COMENTARIOS
# ══════════════════════════════════════════════════════════════

# Varias variantes porque LinkedIn cambia estas clases con cierta
# frecuencia — se prueban en orden hasta que una encuentre algo.
_SELECTORES_COMENTARIO = [
    '[componentkey^="replaceableComment_urn:li:comment"]',      # diseño nuevo (nov-2026): clases ofuscadas, componentkey estable
    "article.comments-comment-entity",
    ".comments-comment-item",
    ".comments-comment-entity",
]
_SELECTORES_CARGAR_MAS = [
    'button:has-text("Carregar mais comentários")',
    'button:has-text("Ver mais comentários")',
    'button:has-text("Mostrar más comentarios")',
    'button:has-text("Ver más comentarios")',
    'button.comments-comments-list__load-more-comments-button',
    'button:has-text("Load more comments")',
    'button:has-text("Cargar más comentarios")',
    'button:has-text("more comments")',
    'button:has-text("más comentarios")',
]
_SELECTORES_CARGAR_RESPUESTAS = [
    'button:has-text("Carregar mais respostas")',
    'button:has-text("Ver respostas")',
    'button:has-text("Ver más respuestas")',
    'button.comments-comment-social-bar__replies-count',
    'button:has-text("Load more replies")',
    'button:has-text("más respuestas")',
    'button:has-text("Ver respuestas")',
]


async def _click_todos(page, selectores, max_clicks=40):
    """Hace clic repetidamente en el primer selector que encuentre algo,
    hasta agotar clics disponibles o llegar a max_clicks. Devuelve cuántos
    clics logró dar (0 si no encontró nada que expandir)."""
    clics = 0
    for _ in range(max_clicks):
        boton = None
        for selector in selectores:
            try:
                candidato = page.locator(selector).first
                if await candidato.count() and await candidato.is_visible():
                    boton = candidato
                    break
            except Exception:
                continue
        if boton is None:
            break
        try:
            await boton.scroll_into_view_if_needed(timeout=3000)
            await boton.click(timeout=3000)
            clics += 1
            await page.wait_for_timeout(900)
        except Exception:
            break
    return clics


async def _contar_comentarios(page) -> int:
    try:
        return await page.evaluate(
            "(sels) => { for (const s of sels) { const n = document.querySelectorAll(s).length; if (n) return n; } return 0; }",
            _SELECTORES_COMENTARIO,
        )
    except Exception:
        return 0


async def _cargar_todos_los_comentarios(page, selectores_mas, selectores_respuestas=None):
    """Carga los comentarios: pulsa «cargar más» y, si no hay botón, baja la página (LinkedIn carga más al llegar al
    final). Termina cuando MAX_INTENTOS_SIN_NUEVOS vueltas seguidas no traen comentarios nuevos."""
    sin_nuevos, total = 0, await _contar_comentarios(page)
    for _ in range(MAX_INTENTOS_SCROLL):
        clics = await _click_todos(page, selectores_mas, max_clicks=5)
        if selectores_respuestas:
            clics += await _click_todos(page, selectores_respuestas, max_clicks=5)
        if not clics:
            try:
                await page.mouse.move(640, 500)
                await page.mouse.wheel(0, 1400)
            except Exception:
                pass
            await page.wait_for_timeout(1500)
        nuevo_total = await _contar_comentarios(page)
        sin_nuevos = 0 if nuevo_total > total else sin_nuevos + 1
        total = nuevo_total
        if sin_nuevos >= MAX_INTENTOS_SIN_NUEVOS:
            break
    return total


async def _extraer_comentarios_visibles(page, post_url: str) -> list:
    """Lee del DOM los comentarios actualmente cargados en la página.
    Devuelve una lista de dicts con lo que se pudo sacar de cada uno —
    nunca lanza excepción por un comentario individual, lo omite."""
    data = await page.evaluate(
        """
        (selectores) => {
          const clean = (txt) => (txt || '').replace(/\\s+/g, ' ').trim();
          let nodos = [];
          for (const sel of selectores) {
            nodos = Array.from(document.querySelectorAll(sel));
            if (nodos.length) break;
          }
          const out = [];
          const visto = new Set();
          for (const nodo of nodos) {
            const clave = nodo.getAttribute('componentkey') || '';
            if (clave.startsWith('replaceableComment_urn:li:comment')) {
              // Diseño nuevo: id del comentario en el componentkey; autor = primer enlace /in/; texto = bloque "translatable-commentary"
              const m = clave.match(/\\((?:ugcPost|activity|share):\\d+,(\\d+)\\)/);
              const comentarioId = m ? m[1] : '';
              if (comentarioId && visto.has(comentarioId)) continue;
              visto.add(comentarioId);
              const enlace = nodo.querySelector('a[href*="/in/"]');
              const oculto = nodo.querySelector('a[href*="/in/"] span[aria-hidden="true"]');
              const imagen = nodo.querySelector('img[alt^="Ver perfil de"], img[alt^="View profile of"], img[alt^="Ver perfil do"]');
              let nombre = oculto && oculto.childNodes.length ? oculto.childNodes[0].textContent : '';
              if (!clean(nombre) && imagen) nombre = imagen.alt.replace(/^(Ver perfil (de|do)|View profile of)\\s+/i, '');
              const bloque = nodo.querySelector('[componentkey^="translatable-commentary-"]');
              const parrafo = bloque ? bloque.querySelector('p') : null;
              let fecha = '';
              for (const sp of nodo.querySelectorAll('p > span')) {
                const tx = clean(sp.innerText);
                if (/^\\d+\\s*(s|seg|min|h|d|sem|sem\\.|semanas?|mes(es)?|m|a|anos?|años?|w|mo|y|yr)\\b\\.?$/i.test(tx)) { fecha = tx; break; }
              }
              let likes = '';
              for (const el of nodo.querySelectorAll('[aria-label]')) {
                const et = el.getAttribute('aria-label') || '';
                const mm = et.match(/(\\d[\\d.,]*)\\s+(rea[cç]|reaction|me gusta|gostar|like)/i);
                if (mm) { likes = mm[1]; break; }
                if (/nenhuma rea[cç]|no reactions|sin reacciones/i.test(et)) likes = '0';
              }
              out.push({
                perfilUrl: enlace ? enlace.href : '',
                nombre: clean(nombre),
                texto: clean(parrafo ? parrafo.innerText : (bloque ? bloque.innerText : '')),
                fecha: fecha,
                likes: likes,
                comentarioId: comentarioId,
              });
              continue;
            }
            const nombreLink = nodo.querySelector(
              'a.comments-comment-meta__image-link, a[href*="/in/"]'
            );
            const nombreTexto = nodo.querySelector(
              '.comments-comment-meta__description-title, .comments-comment-meta__name'
            );
            const textoNodo = nodo.querySelector(
              '.comments-comment-item__main-content, .update-components-text'
            );
            const tiempoNodo = nodo.querySelector('.comments-comment-meta__data time, time');
            const likesNodo = nodo.querySelector(
              '.comments-comment-social-bar__reactions-count, [aria-label*="reaction"]'
            );
            out.push({
              perfilUrl: nombreLink ? nombreLink.href : '',
              nombre: clean((nombreTexto || nombreLink || {}).innerText || ''),
              texto: clean(textoNodo ? textoNodo.innerText : ''),
              fecha: clean(tiempoNodo ? (tiempoNodo.getAttribute('datetime') || tiempoNodo.innerText) : ''),
              likes: clean(likesNodo ? likesNodo.innerText : ''),
              comentarioId: nodo.id || nodo.getAttribute('data-id') || '',
            });
          }
          return out;
        }
        """,
        _SELECTORES_COMENTARIO,
    )

    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    filas = []
    for item in data:
        texto = limpiar_texto(item.get("texto"))
        if not texto:
            continue
        perfil_url = (item.get("perfilUrl") or "").split("?")[0]
        usuario = ""
        match_usuario = re.search(r"/in/([^/]+)/?", perfil_url)
        if match_usuario:
            usuario = match_usuario.group(1)
        filas.append({
            "post_url": post_url,
            "comment_id": item.get("comentarioId") or "",
            "comment_url": post_url,
            "autor": limpiar_texto(item.get("nombre")),
            "usuario": usuario,
            "perfil_url": perfil_url,
            "texto": texto,
            "seguidores": "",
            "fecha": limpiar_texto(item.get("fecha")),
            "likes": limpiar_texto(item.get("likes")),
            "respuestas_count": "",
            "extraido_en": ahora,
        })
    return filas


async def _extraer_seguidores_de_perfil(page, perfil_url: str) -> int:
    """Visita el perfil de un comentarista y devuelve sus seguidores (0 si
    no se pudo leer). LinkedIn no siempre muestra "seguidores": si el
    perfil no lo expone, se usa "contactos/connections" como respaldo —
    no es exactamente lo mismo, pero es la única cifra pública disponible
    en esos casos."""
    if not perfil_url:
        return 0
    try:
        await page.goto(perfil_url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(1500)
        texto = await page.locator("body").inner_text(timeout=5000)
    except Exception:
        return 0

    # En LinkedIn la cifra de cada persona son sus CONTACTOS; los seguidores solo si no muestra contactos.
    for patron in (
        r"([\d.,]+\s*(?:mil|k|m|millones|million|millón)?)\+?\s+(?:contactos|connections|conex[õo]es)",
        r"([\d.,]+\s*(?:mil|k|m|millones|million|millón)?)\s+(?:seguidores|followers)",
    ):
        match = re.search(patron, texto, re.IGNORECASE)
        if match:
            valor = parse_social_count(match.group(1))
            if valor:
                return valor
    return 0


def _usuario_de_perfil(url: str) -> str:
    """"https://www.linkedin.com/in/Ana-Perez-1a2/?x=1" -> "ana-perez-1a2" (clave para casar perfiles)."""
    m = re.search(r"/in/([^/?#]+)", str(url or ""))
    return urllib.parse.unquote(m.group(1)).lower() if m else ""


def seguidores_con_apify(perfil_urls: list, token: str) -> dict:
    """{usuario: contactos} pedidos a Apify en lotes. En LinkedIn la cifra que importa de cada persona son sus CONTACTOS
    (conexiones); solo si el perfil no la publica se usa la de seguidores. Lanza RuntimeError con un mensaje claro si Apify
    rechaza el token, no hay saldo o no responde."""
    import requests

    url_actor = f"https://api.apify.com/v2/acts/{APIFY_ACTOR}/run-sync-get-dataset-items"
    pendientes = list(dict.fromkeys(u for u in perfil_urls if _usuario_de_perfil(u)))
    encontrados: dict = {}
    for i in range(0, len(pendientes), APIFY_TAMANO_LOTE):
        lote = pendientes[i:i + APIFY_TAMANO_LOTE]
        try:
            resp = requests.post(url_actor, params={"token": token}, timeout=300,
                                 json={"urls": lote, "includePostComments": False, "includeRelatedProfiles": False})
        except requests.RequestException as exc:
            raise RuntimeError(f"No se pudo conectar con Apify: {exc}") from exc
        if resp.status_code in (401, 403):
            raise RuntimeError("Apify rechazó el token (revisa que esté bien copiado y vigente en Configuración).")
        if resp.status_code == 402:
            raise RuntimeError("Tu cuenta de Apify no tiene saldo para esta consulta.")
        if not resp.ok:
            raise RuntimeError(f"Apify respondió HTTP {resp.status_code}.")
        try:
            items = resp.json()
        except ValueError as exc:
            raise RuntimeError("Apify devolvió una respuesta que no se pudo leer.") from exc
        for item in items if isinstance(items, list) else []:
            usuario = _usuario_de_perfil(item.get("url") or "") or str(item.get("publicIdentifier") or "").lower()
            valor = item.get("connections") or item.get("followers")
            if usuario and isinstance(valor, (int, float)) and valor > 0:
                encontrados[usuario] = int(valor)
    return encontrados


async def procesar_post(page, url: str, cache_seguidores: dict) -> list:
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=TIEMPO_MAX_POR_POST * 1000)
    except Exception as exc:
        if "ERR_TOO_MANY_REDIRECTS" in str(exc):
            raise RuntimeError(
                "LinkedIn rechazó la sesión (redirecciones sin fin): la cookie li_at o la sesión guardada está vencida, "
                "bloqueada o LinkedIn frenó la cuenta por exceso de visitas. Vuelve a Configuración, conecta LinkedIn de nuevo "
                "o pega una cookie li_at nueva, y espera un tiempo antes de repetir."
            ) from exc
        raise
    await page.wait_for_timeout(2500)
    await sesion_navegador.cerrar_avisos_cookies(page, LINKEDIN_COOKIE_BUTTON_TEXTS, 500)

    if any(marca in page.url for marca in ("/authwall", "/uas/login", "/checkpoint/")):
        raise RuntimeError(
            "LinkedIn redirigió a login/verificación — la sesión o la cookie li_at "
            "está vencida o inválida. Vuelve a Configuración y guarda una sesión o "
            "cookie li_at nueva."
        )

    await _cargar_todos_los_comentarios(page, _SELECTORES_CARGAR_MAS, _SELECTORES_CARGAR_RESPUESTAS if INCLUIR_RESPUESTAS else None)

    filas = await _extraer_comentarios_visibles(page, url)

    if (APIFY_TOKEN or "").strip():
        # Flujo mixto: los comentarios salen de la página con la sesión; los contactos, de Apify (sin visitar perfiles).
        nuevos = [f["perfil_url"] for f in filas if f["perfil_url"] and f["perfil_url"] not in cache_seguidores]
        nuevos = list(dict.fromkeys(nuevos))
        if MAX_PERFILES_SEGUIDORES:
            nuevos = nuevos[:max(0, MAX_PERFILES_SEGUIDORES - len(cache_seguidores))]
        if nuevos:
            print(f"  Pidiendo a Apify los contactos de {len(nuevos)} comentaristas...")
            try:
                encontrados = await asyncio.to_thread(seguidores_con_apify, nuevos, APIFY_TOKEN.strip())
            except RuntimeError as exc:
                print(f"  ⚠ {exc} Los comentarios se guardan sin contactos.")
                encontrados = {}
            for perfil in nuevos:
                cache_seguidores[perfil] = encontrados.get(_usuario_de_perfil(perfil), 0)
            print(f"  Contactos obtenidos: {sum(1 for p in nuevos if cache_seguidores[p])} de {len(nuevos)}")
        for fila in filas:
            fila["seguidores"] = cache_seguidores.get(fila["perfil_url"]) or ""
        return filas

    for fila in filas:
        perfil_url = fila["perfil_url"]
        if not perfil_url:
            continue
        if perfil_url not in cache_seguidores:
            if MAX_PERFILES_SEGUIDORES and len(cache_seguidores) >= MAX_PERFILES_SEGUIDORES:
                continue
            cache_seguidores[perfil_url] = await _extraer_seguidores_de_perfil(page, perfil_url)
            await page.wait_for_timeout(random.randint(PAUSA_PERFILES_MIN_MS, PAUSA_PERFILES_MAX_MS))
        fila["seguidores"] = cache_seguidores[perfil_url] or ""
    if MAX_PERFILES_SEGUIDORES and len(cache_seguidores) >= MAX_PERFILES_SEGUIDORES and any(not f["seguidores"] for f in filas):
        print(f"  ℹ Se leyeron los contactos de los primeros {MAX_PERFILES_SEGUIDORES} comentaristas; el resto queda sin la cifra "
              "para no exponer la cuenta de LinkedIn (se puede subir el tope con max_profiles).")

    # Volver al post por si procesar_post se llama de nuevo con otra URL
    # justo después (evita arrastrar el estado de la página de perfil).
    return filas


def guardar_csv(datos, archivo):
    Path(archivo).parent.mkdir(parents=True, exist_ok=True)
    with open(archivo, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CAMPOS_CSV)
        writer.writeheader()
        for fila in datos:
            writer.writerow(fila)
    print(f"\n✓ Guardado: {archivo} ({len(datos)} comentarios)")


async def main():
    print("=" * 60)
    print("  LinkedIn Comments Scraper — Vantia")
    print("=" * 60)

    if not POSTS_A_EXTRAER:
        print("\n⚠  Agrega URLs en POSTS_A_EXTRAER.")
        return

    sesion_path = CARPETA_SESION / "state.json"
    usar_cookie = bool((LI_AT_COOKIE or "").strip())

    async with async_playwright() as p:
        if not usar_cookie and _boveda.storage_state(sesion_path) is None:
            print("\n  No se encontró sesión guardada ni cookie li_at configurada.")
            await iniciar_sesion(p)

        browser = await p.chromium.launch(
            headless=HEADLESS,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        context_kwargs = dict(
            viewport={"width": 1280, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
            ),
            locale="es-CO", timezone_id="America/Bogota",
        )
        if usar_cookie:
            print("\n  Usando cookie li_at de Configuración...")
            context = await browser.new_context(**context_kwargs)
            await context.add_cookies([{
                "name": "li_at",
                "value": LI_AT_COOKIE.strip(),
                "domain": ".linkedin.com",
                "path": "/",
                "httpOnly": True,
                "secure": True,
            }])
        else:
            print("\n  Usando sesión guardada...")
            context = await browser.new_context(storage_state=_boveda.storage_state(sesion_path), **context_kwargs)
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )
        page = await context.new_page()

        todos = []
        cache_seguidores = {}
        total_urls = len(POSTS_A_EXTRAER)

        for indice, url in enumerate(POSTS_A_EXTRAER, start=1):
            error = None
            datos = []
            try:
                datos = await procesar_post(page, url, cache_seguidores)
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
        print("   Si la sesión expiró, elimina la carpeta 'sesion_linkedin' y corre de nuevo.")


if __name__ == "__main__":
    asyncio.run(main())
