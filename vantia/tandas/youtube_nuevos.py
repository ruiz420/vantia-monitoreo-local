"""Búsqueda automática de videos nuevos de un canal de YouTube (API oficial).

Del enlace del canal (/channel/UC…, /@usuario, /user/…, /c/… o youtube.com/nombre)
se obtiene su id; de ahí la lista de subidas ("UU…") trae los videos con su
fecha de publicación. Cuesta 1-2 unidades de cuota por canal.
"""
import re
from datetime import datetime
from typing import Dict, List, Tuple

import requests

from vantia.tandas import referencias

API = "https://www.googleapis.com/youtube/v3"
MAX_POR_TANDA = 10
_CACHE_CANALES: Dict[str, str] = {}


def _api(ruta: str, api_key: str, **parametros) -> Dict:
    respuesta = requests.get(f"{API}/{ruta}", params={**parametros, "key": api_key}, timeout=30)
    if respuesta.status_code != 200:
        try:
            motivo = respuesta.json()["error"]["message"]
        except Exception:
            motivo = respuesta.text[:200]
        raise RuntimeError(f"API de YouTube: {motivo}")
    return respuesta.json()


def id_de_canal(url: str, api_key: str) -> str:
    url = (url or "").strip()
    if url in _CACHE_CANALES:
        return _CACHE_CANALES[url]
    canal = ""
    directo = re.search(r"/channel/(UC[\w-]{22})", url)
    if directo:
        canal = directo.group(1)
    else:
        handle = re.search(r"youtube\.com/@([^/?#]+)", url)
        usuario = re.search(r"youtube\.com/user/([^/?#]+)", url)
        if handle:
            datos = _api("channels", api_key, part="id", forHandle="@" + requests.utils.unquote(handle.group(1)))
            canal = ((datos.get("items") or [{}])[0]).get("id", "")
        elif usuario:
            datos = _api("channels", api_key, part="id", forUsername=usuario.group(1))
            canal = ((datos.get("items") or [{}])[0]).get("id", "")
        if not canal:
            # /c/Nombre o youtube.com/Nombre: la API no los resuelve; se lee la página pública del canal.
            pagina = requests.get(url, timeout=30, headers={"Accept-Language": "es-CO"}).text
            encontrado = re.search(r'"(?:externalId|channelId)":"(UC[\w-]{22})"', pagina) or re.search(r"/channel/(UC[\w-]{22})", pagina)
            canal = encontrado.group(1) if encontrado else ""
    if not canal:
        raise RuntimeError(f"No pude identificar el canal de YouTube de {url}")
    _CACHE_CANALES[url] = canal
    return canal


def _segundos(fecha_iso: str) -> float:
    return datetime.fromisoformat(fecha_iso.replace("Z", "+00:00")).timestamp()


def videos_desde(canal: str, api_key: str, desde: float) -> List[Tuple[str, float]]:
    """(id, publicado) de los videos del canal publicados después de `desde`, más viejo primero."""
    datos = _api("playlistItems", api_key, part="contentDetails", playlistId="UU" + canal[2:], maxResults=50)
    videos = []
    for item in datos.get("items") or []:
        detalle = item.get("contentDetails") or {}
        publicado = detalle.get("videoPublishedAt")
        if detalle.get("videoId") and publicado and _segundos(publicado) > desde:
            videos.append((detalle["videoId"], _segundos(publicado)))
    return sorted(videos, key=lambda v: v[1])


def buscar_videos_nuevos(cliente_id, url_canal: str, api_key: str, maximo: int = MAX_POR_TANDA,
                         usar_referencia: bool = True) -> Dict:
    """{"urls": [...], "publicados": {url: segundos}, "nota": "..."}"""
    if not api_key:
        return {"urls": [], "publicados": {}, "nota": "Falta la API Key de YouTube (Configuración)."}
    desde, hay_referencia = referencias.corte(cliente_id, "youtube", url_canal, usar_referencia=usar_referencia)
    try:
        canal = id_de_canal(url_canal, api_key)
        videos = videos_desde(canal, api_key, desde)
    except Exception as exc:
        return {"urls": [], "publicados": {}, "nota": f"No se pudo revisar el canal {url_canal}: {exc}"}
    elegidos, quedan = referencias.recortar(videos, maximo, hay_referencia)
    texto = referencias.texto_desde(hay_referencia)
    if not elegidos:
        return {"urls": [], "publicados": {}, "nota": f"Sin videos nuevos en YouTube desde {texto}."}
    publicados = {f"https://www.youtube.com/watch?v={vid}": ts for vid, ts in elegidos}
    nota = f"{len(elegidos)} video(s) nuevo(s) de YouTube desde {texto}."
    nota += referencias.nota_sobrantes(quedan, maximo, hay_referencia)
    return {"urls": list(publicados), "publicados": publicados, "nota": nota}
