"""Fila de "publicación" para las redes donde el operador pega los enlaces
(YouTube, TikTok, LinkedIn).

Los scrapers de esas redes solo traen comentarios. Para que el Excel de la tanda
tenga el mismo formato que Posts + Comentarios de Instagram/Facebook (la fila del
post seguida de sus comentarios) se arma aquí un CSV de posts con lo que se pueda
saber de cada enlace:

- YouTube: título, descripción, fecha, canal y contadores desde la API oficial.
- TikTok: título y autor desde oEmbed (público); la fecha sale del propio id del
  video (los primeros 32 bits del id son la hora en segundos).
- LinkedIn: la fecha sale del id de la publicación (milisegundos desde el bit 22).
"""
import csv
import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

ZONA_COLOMBIA = timezone(timedelta(hours=-5))

CAMPOS_POSTS = [
    "tipo", "url", "post_id", "autor", "fecha", "texto",
    "likes", "comentarios_count", "compartidos", "extraido_en", "titulo",
]


def limpiar_urls(texto) -> List[str]:
    """Una URL por línea (o separadas por espacios/comas); sin vacíos ni repetidas."""
    if isinstance(texto, (list, tuple)):
        piezas = [str(t) for t in texto]
    else:
        piezas = re.split(r"[\s,]+", str(texto or ""))
    vistas, salida = set(), []
    for pieza in piezas:
        pieza = pieza.strip()
        if pieza and pieza not in vistas:
            vistas.add(pieza)
            salida.append(pieza)
    return salida


def id_youtube(url: str) -> str:
    texto = str(url or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", texto):
        return texto
    parsed = urllib.parse.urlparse(texto)
    consulta = urllib.parse.parse_qs(parsed.query)
    if consulta.get("v"):
        return consulta["v"][0]
    match = re.search(r"(?:youtu\.be/|/shorts/|/live/|/embed/)([A-Za-z0-9_-]{11})", texto)
    return match.group(1) if match else ""


def id_tiktok(url: str) -> str:
    match = re.search(r"/video/(\d{10,})", str(url or ""))
    return match.group(1) if match else ""


def id_linkedin(url: str) -> str:
    match = re.search(r"(?:activity|ugcPost|share)[:\-](\d{15,})", str(url or ""))
    return match.group(1) if match else ""


def _formato(fecha: datetime) -> str:
    return fecha.astimezone(ZONA_COLOMBIA).strftime("%Y-%m-%d %H:%M:%S")


def fecha_desde_id_tiktok(video_id: str) -> str:
    try:
        return _formato(datetime.fromtimestamp(int(video_id) >> 32, timezone.utc))
    except (ValueError, OverflowError, OSError):
        return ""


def fecha_desde_id_linkedin(post_id: str) -> str:
    try:
        return _formato(datetime.fromtimestamp((int(post_id) >> 22) / 1000, timezone.utc))
    except (ValueError, OverflowError, OSError):
        return ""


def usuario_de_url_tiktok(url: str) -> str:
    match = re.search(r"tiktok\.com/@([^/?#]+)", str(url or ""))
    return match.group(1) if match else ""


def url_canonica(red: str, url: str) -> str:
    """La misma forma de URL que escribe el scraper de comentarios de esa red,
    para que post y comentarios se emparejen por 'Thread URL' en el Excel."""
    if red == "youtube":
        comunidad = re.search(r"youtube\.com/post/([A-Za-z0-9_-]{15,})", str(url or ""))
        if comunidad:
            return f"https://www.youtube.com/post/{comunidad.group(1)}"
        video_id = id_youtube(url)
        return f"https://www.youtube.com/watch?v={video_id}" if video_id else url
    return url


def datos_youtube(video_ids: Iterable[str], api_key: str) -> Dict[str, Dict]:
    """Título, descripción, fecha, canal y contadores de los videos (1 unidad de cuota por lote)."""
    ids = [v for v in video_ids if v]
    if not ids or not api_key:
        return {}
    from googleapiclient.discovery import build

    youtube = build("youtube", "v3", developerKey=api_key)
    salida: Dict[str, Dict] = {}
    for inicio in range(0, len(ids), 50):
        respuesta = youtube.videos().list(part="snippet,statistics", id=",".join(ids[inicio:inicio + 50])).execute()
        for item in respuesta.get("items", []):
            snippet = item.get("snippet", {})
            stats = item.get("statistics", {})
            titulo = (snippet.get("title") or "").strip()
            descripcion = (snippet.get("description") or "").strip()
            publicado = snippet.get("publishedAt") or ""
            try:
                fecha = _formato(datetime.fromisoformat(publicado.replace("Z", "+00:00")))
            except ValueError:
                fecha = ""
            salida[item["id"]] = {
                "autor": snippet.get("channelTitle", ""),
                "fecha": fecha,
                "texto": titulo + (". " + " ".join(descripcion.split()) if descripcion else ""),
                "titulo": titulo,
                "likes": stats.get("likeCount", 0),
                "comentarios_count": stats.get("commentCount", 0),
            }
    return salida


def datos_tiktok(url: str, timeout: int = 8) -> Dict:
    """Título y autor desde oEmbed; si falla, devuelve vacío y se usa lo que da el enlace."""
    try:
        consulta = urllib.parse.urlencode({"url": url})
        with urllib.request.urlopen(f"https://www.tiktok.com/oembed?{consulta}", timeout=timeout) as resp:
            datos = json.loads(resp.read().decode("utf-8"))
        return {"texto": (datos.get("title") or "").strip(), "autor": datos.get("author_unique_id") or datos.get("author_name") or ""}
    except Exception:
        return {}


def leer_info_tiktok(comentarios_csv) -> Dict[str, Dict]:
    """Datos de los posts que dejó el scraper de TikTok junto a su CSV (`<csv>_videos.json`): {video_id: info}."""
    if not comentarios_csv:
        return {}
    ruta = Path(str(comentarios_csv))
    ruta = ruta.with_name(ruta.stem + "_videos.json")
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


_ABREVIATURAS = {"dr", "dra", "sr", "sra", "srta", "ing", "lic", "arq", "av", "no", "nro", "tel", "etc", "vs", "ud", "uds", "pág", "pag", "prof"}
MAX_TITULO = 150


def primera_frase(texto: str, maximo: int = MAX_TITULO) -> str:
    """Título de un post a partir de su descripción: la PRIMERA FRASE ("¡En Popayán no desperdiciamos ni una gota de agua
    potable!"), sin lo que sigue. Una frase termina en . ! ? o … seguido de espacio; no se corta en abreviaturas («Dr.»),
    iniciales ni cifras («1.000»). Si no hay donde cortar, se toman las primeras palabras (hasta `maximo` letras)."""
    texto = " ".join(str(texto or "").split())
    for m in re.finditer(r"[.!?…]+(?=\s|$)", texto):
        previa = texto[:m.start()].split()
        ultima = previa[-1].lower().strip("¡¿(\"'") if previa else ""
        if m.group(0) == "." and (ultima in _ABREVIATURAS or (len(ultima) == 1 and ultima.isalpha())):
            continue
        frase = texto[:m.end()].strip()
        if len(re.findall(r"\w", frase)) >= 3:
            return frase if len(frase) <= maximo else _cortar_en_palabra(frase, maximo)
    return texto if len(texto) <= maximo else _cortar_en_palabra(texto, maximo)


def _cortar_en_palabra(texto: str, maximo: int) -> str:
    return texto[:maximo].rsplit(" ", 1)[0].rstrip(" ,;:-–") + "…"


def _fila_desde_info_tiktok(info: Dict) -> Dict:
    """Campos de la fila del post con lo que la página de TikTok dice del video."""
    descripcion = (info.get("descripcion") or "").strip()
    salida = {"texto": descripcion, "titulo": primera_frase(descripcion), "autor": info.get("autor") or "",
              "likes": info.get("likes") or 0, "comentarios_count": info.get("comentarios") or 0, "compartidos": info.get("compartidos") or 0}
    if info.get("fecha_unix"):
        try:
            salida["fecha"] = _formato(datetime.fromtimestamp(int(info["fecha_unix"]), timezone.utc))
        except (ValueError, OverflowError, OSError):
            pass
    return {k: v for k, v in salida.items() if v or k in ("likes", "comentarios_count", "compartidos")}


def construir_filas(
    red: str,
    urls: Iterable[str],
    api_key: str = "",
    consultar_youtube: Callable = datos_youtube,
    consultar_tiktok: Callable = datos_tiktok,
    info_comunidad: Optional[Dict[str, Dict]] = None,
    info_tiktok: Optional[Dict[str, Dict]] = None,
) -> List[Dict]:
    """Una fila de post por URL, en el orden en que las pegó el operador."""
    urls = list(urls)
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    filas: List[Dict] = []
    info_youtube: Dict[str, Dict] = {}
    youtube_consultado = False  # la API respondió: un video que no aparece no existe o es privado
    if red == "youtube":
        try:
            info_youtube = consultar_youtube([id_youtube(u) for u in urls], api_key)
            youtube_consultado = bool(api_key)
        except Exception as exc:
            print(f"  ⚠ No se pudo leer la información de los videos de YouTube: {exc}")

    for url in urls:
        fila = {campo: "" for campo in CAMPOS_POSTS}
        fila.update({"tipo": "post", "url": url_canonica(red, url), "extraido_en": ahora,
                     "likes": 0, "comentarios_count": 0, "compartidos": 0})
        if red == "youtube":
            video_id = id_youtube(url)
            if video_id and youtube_consultado and video_id not in info_youtube:
                print(f"  ⚠ El video {url} no existe, es privado o fue borrado: no se incluye en el Excel.")
                continue
            fila["post_id"] = video_id
            fila.update({k: v for k, v in info_youtube.get(video_id, {}).items() if k in fila})
            if not video_id:
                # Publicación de comunidad: la API no la conoce; sus datos vienen de la página (youtube_comunidad).
                info = (info_comunidad or {}).get(url)
                if info:
                    from vantia.tandas import youtube_comunidad
                    fila.update({
                        "post_id": info["post_id"], "autor": info["autor"], "texto": info["texto"],
                        "fecha": youtube_comunidad.fecha_aproximada(info["antiguedad"]),
                        "likes": info["likes"], "comentarios_count": info["comentarios_count"],
                    })
                else:
                    fila["texto"] = "Publicación de comunidad de YouTube (no se pudo leer)"
        elif red == "tiktok":
            video_id = id_tiktok(url)
            fila["post_id"] = video_id
            fila["autor"] = usuario_de_url_tiktok(url)
            fila["fecha"] = fecha_desde_id_tiktok(video_id)
            fila.update({k: v for k, v in consultar_tiktok(url).items() if v})
            fila.update(_fila_desde_info_tiktok((info_tiktok or {}).get(video_id) or {}))     # lo de la página manda
            fila["tipo"] = "reel"
        elif red == "linkedin":
            post_id = id_linkedin(url)
            fila["post_id"] = post_id
            fila["fecha"] = fecha_desde_id_linkedin(post_id)
        if not (fila["texto"] or fila["titulo"]):
            # Sin texto no se deja la URL como título: el corrector ortográfico la daña.
            fila["texto"] = {
                "youtube": "Video de YouTube",
                "tiktok": f"Video de TikTok de @{fila['autor']}" if fila["autor"] else "Video de TikTok",
                "linkedin": "Publicación de LinkedIn",
            }.get(red, "Publicación")
        filas.append(fila)
    return filas


def alinear_con_comentarios(filas: List[Dict], comentarios_csv: Optional[Path]) -> List[Dict]:
    """Si el scraper escribió la URL del post distinta a la pegada (parámetros, @usuario,
    etc.), la fila del post adopta la del scraper para que el Excel los agrupe."""
    if not comentarios_csv or not Path(comentarios_csv).exists():
        return filas
    with Path(comentarios_csv).open("r", encoding="utf-8-sig", newline="") as f:
        filas_com = list(csv.DictReader(f))
    por_id: Dict[str, str] = {}
    for fila in filas_com:
        url_post = fila.get("video_url") or fila.get("post_url") or ""
        clave = id_tiktok(url_post) or id_youtube(url_post) or id_linkedin(url_post) or fila.get("video_id") or ""
        if clave and url_post:
            por_id.setdefault(clave, url_post)
    for fila in filas:
        if fila.get("post_id") in por_id:
            fila["url"] = por_id[fila["post_id"]]
    return filas


def escribir_csv_posts(filas: List[Dict], ruta: Path) -> Path:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", newline="", encoding="utf-8-sig") as f:
        escritor = csv.DictWriter(f, fieldnames=CAMPOS_POSTS)
        escritor.writeheader()
        escritor.writerows({k: fila.get(k, "") for k in CAMPOS_POSTS} for fila in filas)
    return ruta
