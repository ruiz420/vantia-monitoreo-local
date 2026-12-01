"""Publicaciones de la pestaña Comunidad de YouTube (youtube.com/post/<id>).

La YouTube Data API v3 no sabe nada de estas publicaciones (videos.list no las
devuelve y commentThreads.list da 404), así que se leen de la propia página
pública, sin sesión: el HTML trae el post (autor, texto, "hace N meses", me
gusta) y los comentarios llegan por la API interna de la página
(youtubei/v1/browse) paginados con un token de continuación.

Limitaciones:
- YouTube solo muestra la antigüedad relativa ("hace 2 meses"): la fecha del post
  y de los comentarios es aproximada.
- Solo se capturan los comentarios de primer nivel (no las respuestas).
"""
import json
import re
import time
import urllib.request
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
_UNIDADES = [
    (("segundo", "second"), timedelta(seconds=1)),
    (("minuto", "minute"), timedelta(minutes=1)),
    (("hora", "hour"), timedelta(hours=1)),
    (("día", "dia", "day"), timedelta(days=1)),
    (("semana", "week"), timedelta(weeks=1)),
    (("mes", "month"), timedelta(days=30)),
    (("año", "ano", "year"), timedelta(days=365)),
]


def id_publicacion(url: str) -> str:
    match = re.search(r"youtube\.com/post/([A-Za-z0-9_-]{15,})", str(url or ""))
    return match.group(1) if match else ""


def url_publicacion(post_id: str) -> str:
    return f"https://www.youtube.com/post/{post_id}"


def fecha_aproximada(texto: str, ahora: Optional[datetime] = None) -> str:
    """"hace 2 meses" / "2 months ago" -> "YYYY-MM-DD HH:MM:SS" (aproximada)."""
    ahora = ahora or datetime.now()
    minusculas = str(texto or "").lower()
    match = re.search(r"(\d+)\s*([a-záéíóúñ]+)", minusculas)
    if not match:
        return ahora.strftime("%Y-%m-%d %H:%M:%S") if re.search(r"moment|just now|ahora", minusculas) else ""
    cantidad, palabra = int(match.group(1)), match.group(2)
    for nombres, delta in _UNIDADES:
        if any(palabra.startswith(n) for n in nombres):
            return (ahora - cantidad * delta).strftime("%Y-%m-%d %H:%M:%S")
    return ""


def conteo(texto) -> int:
    """"4", "1,2 K", "62 k", "1,5 M", "2 mil" -> entero."""
    s = str(texto or "").replace("\xa0", " ").strip().lower()
    match = re.match(r"([\d.,]+)\s*(k|mil|m|mill\w*)?", s)
    if not match:
        return 0
    numero = match.group(1)
    if match.group(2):
        valor = float(numero.replace(".", "").replace(",", ".")) if "," in numero else float(numero.replace(",", ""))
        return int(round(valor * (1000 if match.group(2) in ("k", "mil") else 1_000_000)))
    return int(re.sub(r"\D", "", numero) or 0)


def _pedir(url: str, datos: Optional[bytes] = None, timeout: int = 25) -> str:
    req = urllib.request.Request(url, data=datos, headers={
        "User-Agent": UA, "Accept-Language": "es-CO,es;q=0.9", "Cookie": "CONSENT=YES+1; SOCS=CAI",
        "Content-Type": "application/json", "Origin": "https://www.youtube.com",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def _buscar(obj, clave: str, salida: Optional[list] = None) -> list:
    salida = [] if salida is None else salida
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == clave:
                salida.append(v)
            _buscar(v, clave, salida)
    elif isinstance(obj, list):
        for v in obj:
            _buscar(v, clave, salida)
    return salida


def _texto_runs(nodo) -> str:
    if not isinstance(nodo, dict):
        return ""
    if "simpleText" in nodo:
        return nodo["simpleText"]
    return "".join(r.get("text", "") for r in nodo.get("runs", []))


def leer_publicacion(html: str) -> Tuple[Dict, str, Dict]:
    """(datos del post, token de continuación de comentarios, parámetros de la API interna)."""
    coincidencia = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not coincidencia:
        raise RuntimeError("YouTube no entregó los datos de la publicación (¿enlace privado o eliminado?).")
    datos = json.loads(coincidencia.group(1))
    posts = _buscar(datos, "backstagePostRenderer")
    if not posts:
        raise RuntimeError("El enlace no es una publicación de comunidad de YouTube accesible.")
    post = posts[0]
    boton_respuestas = _buscar(post.get("actionButtons", {}), "replyButton")
    comentarios = conteo(_texto_runs(((boton_respuestas[0] if boton_respuestas else {}).get("buttonRenderer") or {}).get("text") or {}))
    if not comentarios:
        for cabecera in _buscar(datos, "commentsHeaderRenderer"):
            corridas = (cabecera.get("countText") or {}).get("runs") or []
            if corridas:
                comentarios = conteo(corridas[0].get("text"))
                break
    info = {
        "post_id": post.get("postId", ""),
        "autor": _texto_runs(post.get("authorText")),
        "texto": _texto_runs(post.get("contentText")).strip(),
        "antiguedad": _texto_runs(post.get("publishedTimeText")),
        "likes": conteo(_texto_runs(post.get("voteCount"))),
        "comentarios_count": comentarios,
    }
    tokens = [c.get("token", "") for c in _buscar(datos, "continuationCommand") if c.get("token")]
    api = {
        "key": (re.search(r'"INNERTUBE_API_KEY":"([^"]+)"', html) or [None, ""])[1],
        "version": (re.search(r'"INNERTUBE_CLIENT_VERSION":"([^"]+)"', html) or [None, "2.20260101.00.00"])[1],
        "visitor": (re.search(r'"visitorData":"([^"]+)"', html) or [None, ""])[1],
    }
    return info, (tokens[0] if tokens else ""), api


def _comentarios_de_respuesta(respuesta: Dict) -> Tuple[List[Dict], str]:
    """Comentarios (en orden) y token de la página siguiente de una respuesta de browse."""
    entidades = {}
    for mutacion in respuesta.get("frameworkUpdates", {}).get("entityBatchUpdate", {}).get("mutations", []):
        carga = mutacion.get("payload", {}).get("commentEntityPayload")
        if carga:
            entidades[carga["properties"]["commentId"]] = carga
    comentarios, siguiente = [], ""
    for destino in respuesta.get("onResponseReceivedEndpoints", []):
        for item in destino.get("reloadContinuationItemsCommand", {}).get("continuationItems", []) \
                + destino.get("appendContinuationItemsAction", {}).get("continuationItems", []):
            hilo = item.get("commentThreadRenderer")
            if hilo:
                comentario_id = hilo["commentViewModel"]["commentViewModel"]["commentId"]
                carga = entidades.get(comentario_id)
                if carga:
                    toolbar = carga.get("toolbar", {})
                    comentarios.append({
                        "comment_id": comentario_id,
                        "autor": carga["author"].get("displayName", ""),
                        "channel_id": carga["author"].get("channelId", ""),
                        "texto": carga["properties"]["content"].get("content", "").strip(),
                        "antiguedad": carga["properties"].get("publishedTime", ""),
                        "likes": conteo(toolbar.get("likeCountNotliked")),
                        "respuestas_count": conteo(toolbar.get("replyCount")),
                    })
            elif "continuationItemRenderer" in item:
                tokens = _buscar(item, "continuationCommand")
                if tokens:
                    siguiente = tokens[0].get("token", "")
    return comentarios, siguiente


def capturar(url: str, max_comentarios: int = 1000, pausa: float = 0.5, pedir=_pedir) -> Tuple[Dict, List[Dict]]:
    """Devuelve (datos del post, comentarios de primer nivel) de una publicación de comunidad."""
    post_id = id_publicacion(url)
    if not post_id:
        raise ValueError(f"No es un enlace de publicación de comunidad de YouTube: {url}")
    info, token, api = leer_publicacion(pedir(url_publicacion(post_id)))
    comentarios: List[Dict] = []
    while token and len(comentarios) < max_comentarios:
        cuerpo = json.dumps({
            "context": {"client": {"clientName": "WEB", "clientVersion": api["version"], "hl": "es", "gl": "CO",
                                   "visitorData": api["visitor"]}},
            "continuation": token,
        }).encode("utf-8")
        respuesta = json.loads(pedir(f"https://www.youtube.com/youtubei/v1/browse?key={api['key']}&prettyPrint=false", cuerpo))
        if not info["comentarios_count"]:
            for cabecera in _buscar(respuesta, "commentsHeaderRenderer"):
                corridas = (cabecera.get("countText") or {}).get("runs") or []
                if corridas:
                    info["comentarios_count"] = conteo(corridas[0].get("text"))
        nuevos, token = _comentarios_de_respuesta(respuesta)
        comentarios.extend(nuevos)
        if not nuevos and not token:
            break
        time.sleep(pausa)
    return info, comentarios[:max_comentarios]


def filas_comentarios(url: str, info: Dict, comentarios: List[Dict], ahora: Optional[datetime] = None) -> List[Dict]:
    """Comentarios en el mismo formato de columnas que el CSV del scraper de comentarios de YouTube."""
    ahora = ahora or datetime.now()
    post_url = url_publicacion(info["post_id"] or id_publicacion(url))
    return [{
        "video_id": info["post_id"],
        "video_url": post_url,
        "tipo": "comentario",
        "comment_id": c["comment_id"],
        "comment_url": f"{post_url}?lc={c['comment_id']}",
        "autor": c["autor"],
        "perfil_url": f"https://www.youtube.com/channel/{c['channel_id']}" if c["channel_id"] else "",
        "texto": c["texto"],
        "fecha": fecha_aproximada(c["antiguedad"], ahora),
        "likes": c["likes"],
        "respuestas_count": c["respuestas_count"],
        "extraido_en": ahora.strftime("%Y-%m-%d %H:%M:%S"),
    } for c in comentarios]
