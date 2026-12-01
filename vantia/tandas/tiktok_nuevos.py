"""Búsqueda automática de videos nuevos de TikTok para las tandas.

Por cada cuenta se recuerda el último video capturado (ver referencias.py).
En cada tanda se abre el perfil y se toman los videos de las últimas 48 horas;
con «Omitir», los publicados después del último capturado.

El id de un video de TikTok guarda su fecha de publicación (id >> 32 = segundos
Unix), así que "más nuevo" se decide sin leer fechas del texto de la página.
"""
import asyncio
import re
from typing import Dict, Iterable, List, Tuple

from vantia.config import TIKTOK_SESSION_DIR
from vantia.tandas import referencias

MAX_POR_TANDA = 10


def segundos_de_id(video_id) -> int:
    return int(video_id) >> 32


def elegir_nuevos(ids: Iterable[str], desde: float, maximo: int = MAX_POR_TANDA,
                  hay_referencia: bool = True) -> Tuple[List[str], int]:
    """Videos publicados después de `desde` (segundos Unix), del más antiguo al más
    reciente, hasta `maximo` (ver referencias.recortar). Devuelve (elegidos, cuántos sobran)."""
    nuevos = sorted({str(i) for i in ids if str(i).isdigit() and segundos_de_id(i) > desde}, key=int)
    return referencias.recortar(nuevos, maximo, hay_referencia)


async def _ids_del_perfil(usuario: str, headless: bool) -> List[str]:
    """Ids de los videos que muestra la cuadrícula del perfil (los más recientes)."""
    from playwright.async_api import async_playwright

    patron = re.compile(r"/video/(\d{10,})")
    ids: List[str] = []
    pendientes = []

    async def leer_lista(respuesta):
        # TikTok trae los videos del perfil por /api/post/item_list (no siempre los
        # dibuja como enlaces): se toman los ids de esa respuesta.
        try:
            datos = await respuesta.json()
        except Exception:
            return
        for item in (datos or {}).get("itemList") or []:
            video_id = str((item or {}).get("id") or "")
            if video_id.isdigit() and video_id not in ids:
                ids.append(video_id)

    def al_responder(respuesta):
        if "/api/post/item_list" in respuesta.url:
            pendientes.append(asyncio.ensure_future(leer_lista(respuesta)))

    TIKTOK_SESSION_DIR.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as playwright:
        # Mismo perfil y opciones que el scraper de comentarios de TikTok.
        contexto = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(TIKTOK_SESSION_DIR),
            headless=headless,
            viewport={"width": 1280, "height": 900},
            locale="es-CO",
            timezone_id="America/Bogota",
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        try:
            pagina = contexto.pages[0] if contexto.pages else await contexto.new_page()
            pagina.on("response", al_responder)
            await pagina.goto(f"https://www.tiktok.com/@{usuario}", wait_until="domcontentloaded", timeout=45000)
            for _ in range(4):
                await asyncio.sleep(2.5)
                enlaces = await pagina.eval_on_selector_all('a[href*="/video/"]', "els => els.map(e => e.getAttribute('href'))")
                for enlace in enlaces:
                    encontrado = patron.search(enlace or "")
                    if encontrado and encontrado.group(1) not in ids:
                        ids.append(encontrado.group(1))
                await pagina.mouse.wheel(0, 2500)
            if pendientes:
                await asyncio.gather(*pendientes, return_exceptions=True)
        finally:
            await contexto.close()
    return ids


def buscar_videos_nuevos(cliente_id, usuario: str, headless: bool = False, maximo: int = MAX_POR_TANDA,
                         usar_referencia: bool = True) -> Dict:
    """{"urls": [...], "publicados": {url: segundos}, "nota": "..."} con los videos nuevos de la cuenta."""
    usuario = (usuario or "").strip().lstrip("@")
    desde, hay_referencia = referencias.corte(cliente_id, "tiktok", usuario, usar_referencia=usar_referencia)
    try:
        ids = asyncio.run(_ids_del_perfil(usuario, headless))
    except Exception as exc:
        return {"urls": [], "publicados": {}, "nota": f"No se pudo revisar el perfil de TikTok @{usuario}: {str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__}"}
    if not ids:
        return {"urls": [], "publicados": {}, "nota": f"No se pudo leer el perfil de TikTok @{usuario} (¿sesión de TikTok, captcha o usuario incorrecto?)."}
    elegidos, quedan = elegir_nuevos(ids, desde, maximo, hay_referencia)
    texto = referencias.texto_desde(hay_referencia)
    if not elegidos:
        return {"urls": [], "publicados": {}, "nota": f"Sin videos nuevos de TikTok (@{usuario}) desde {texto}."}
    publicados = {f"https://www.tiktok.com/@{usuario}/video/{i}": float(segundos_de_id(i)) for i in elegidos}
    nota = f"{len(elegidos)} video(s) nuevo(s) de TikTok (@{usuario}) desde {texto}."
    nota += referencias.nota_sobrantes(quedan, maximo, hay_referencia)
    return {"urls": list(publicados), "publicados": publicados, "nota": nota}
