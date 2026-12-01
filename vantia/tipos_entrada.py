"""Tipo de cada fila del Excel («Thread Entry Type»): post, reel, share (comentario), stories o mention.

El sistema donde se cargan los Excel tiene una opción propia para los reels: todo reel de Instagram o Facebook debe ir
como «reel», nunca como post, share ni mention. Sus comentarios siguen siendo «share» (debajo del reel, como con un post).
TikTok y YouTube no cambian.

Para todo lo demás (agrupar comentarios bajo su publicación, resaltar, contar contenidos, omitir repetidos entre
tandas, completar seguidores) un reel es una publicación más: usar es_publicacion() en vez de comparar con "post".
"""
import re

REEL = "reel"
TIPOS_PUBLICACION = ("post", REEL)
# Tipos de fila que, si son un reel de Instagram/Facebook, pasan a «reel» (los comentarios e historias nunca).
TIPOS_QUE_PUEDEN_SER_REEL = ("post", "mention")

_URL_REEL = re.compile(
    r"https?://(?:[\w-]+\.)?(?:instagram\.com/(?:[\w.]+/)?reels?/[\w-]+"
    r"|facebook\.com/(?:[^/?#]+/)?reels?/\d+"
    r"|facebook\.com/share/r/)",
    re.IGNORECASE,
)
_URL_IG_FB = re.compile(r"https?://(?:[\w-]+\.)?(?:instagram\.com|facebook\.com|fb\.watch)/", re.IGNORECASE)


def es_publicacion(tipo) -> bool:
    return str(tipo or "").strip().lower() in TIPOS_PUBLICACION


def es_reel(url: str, tipo_scraper: str = "") -> bool:
    """Reel de Instagram o Facebook: por el enlace (/reel/, /reels/, share/r/) o porque el scraper lo marcó como reel
    (los reels de Instagram también se abren con /p/, así que el enlace solo no basta)."""
    url = str(url or "")
    if _URL_REEL.search(url):
        return True
    return str(tipo_scraper or "").strip().lower() in ("reel", "reels") and bool(_URL_IG_FB.search(url))


def tipo_de_fila(entry_type: str, url: str, tipo_scraper: str = "") -> str:
    """El «Thread Entry Type» que va en el Excel."""
    if entry_type in TIPOS_QUE_PUEDEN_SER_REEL and es_reel(url, tipo_scraper):
        return REEL
    return entry_type
