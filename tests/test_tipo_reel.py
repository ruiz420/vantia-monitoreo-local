"""Reels: el sistema de carga exige «reel» en Thread Entry Type (nunca post, share ni mention). Sus comentarios siguen
como «share». Solo Instagram y Facebook. Para agrupar, contar y omitir repetidos, un reel cuenta como publicación."""
import pytest

from vantia.exporters import map_to_mention_export
from vantia.tandas import historial
from vantia.tandas.excel_cliente import marcar_posts_con_comentarios
from vantia.tipos_entrada import es_publicacion, es_reel, tipo_de_fila


@pytest.mark.parametrize("url, tipo, esperado", [
    ("https://www.instagram.com/reel/DfYO7GqJiDZ/", "", True),
    ("https://www.instagram.com/reels/DfYO7GqJiDZ/", "", True),
    ("https://www.instagram.com/cerveceria_andina/reel/DfYO7GqJiDZ/", "", True),
    ("https://www.instagram.com/p/DfYO7GqJiDZ/", "reel", True),            # reel abierto con /p/: lo dice el scraper
    ("https://www.instagram.com/p/DfYO7GqJiDZ/", "post", False),
    ("https://www.facebook.com/reel/2170320667254372/", "", True),
    ("https://www.facebook.com/share/r/1FGapQEttt/", "", True),
    ("https://www.facebook.com/amigosANDINA/posts/pfbid0Cx", "post", False),
    ("https://www.tiktok.com/@marca/video/123", "reel", False),            # TikTok y YouTube no cambian
    ("https://www.youtube.com/shorts/AJ9nHlJgE60", "", False),
    ("https://www.eltiempo.com/reel/nota", "", False),
])
def test_que_es_un_reel(url, tipo, esperado):
    assert es_reel(url, tipo) is esperado


def test_solo_publicaciones_y_menciones_pasan_a_reel():
    url = "https://www.facebook.com/reel/2170320667254372/?comment_ref=dom_1"
    assert tipo_de_fila("post", url) == "reel" and tipo_de_fila("mention", url) == "reel"
    assert tipo_de_fila("share", url) == "share" and tipo_de_fila("stories", url) == "stories"


def _fila(row, entry_type, platform="instagram_posts"):
    return map_to_mention_export(row, platform, entry_type, "1", "Consulta", {})


def test_excel_reel_de_instagram_y_sus_comentarios():
    reel = _fila({"tipo": "reel", "url": "https://www.instagram.com/p/AAA/", "shortcode": "AAA", "texto": "x"}, "post")
    post = _fila({"tipo": "post", "url": "https://www.instagram.com/p/BBB/", "shortcode": "BBB", "texto": "x"}, "post")
    comentario = _fila({"tipo": "comentario", "post_url": "https://www.instagram.com/reel/AAA/", "comment_url": "https://www.instagram.com/reel/AAA/#c_1",
                        "comment_id": "c1", "texto": "hola"}, "share", "instagram_comments")
    assert (reel["Thread Entry Type"], post["Thread Entry Type"], comentario["Thread Entry Type"]) == ("reel", "post", "share")


def test_excel_reel_de_facebook_y_mencion_por_url():
    fb = _fila({"tipo": "reel", "url": "https://www.facebook.com/reel/2170320667254372/", "post_id": "1", "texto": "x"}, "post", "facebook_posts")
    mencion = _fila({"url": "https://www.instagram.com/reel/AAA/", "red": "instagram", "titulo": "x"}, "mention", "web_mentions")
    nota = _fila({"url": "https://www.eltiempo.com/nota", "red": "web", "titulo": "x"}, "mention", "web_mentions")
    # Una nota de prensa va como «post», igual que en la exportación del sistema de carga.
    assert (fb["Thread Entry Type"], mencion["Thread Entry Type"], nota["Thread Entry Type"]) == ("reel", "reel", "post")


def test_el_resource_id_no_cambia_por_ser_reel():
    """El Resource Id sigue calculándose como publicación: un reel ya subido no aparece como nuevo en el sistema."""
    reel = _fila({"tipo": "reel", "url": "https://www.instagram.com/reel/AAA/", "shortcode": "AAA", "texto": "x"}, "post")
    import vantia.tipos_entrada as te
    original = te.tipo_de_fila
    try:
        te_tipo = lambda e, u, t="": e                                                        # noqa: E731
        import vantia.exporters as ex
        ex.tipo_de_fila = te_tipo
        como_post = _fila({"tipo": "reel", "url": "https://www.instagram.com/reel/AAA/", "shortcode": "AAA", "texto": "x"}, "post")
    finally:
        ex.tipo_de_fila = original
    assert reel["Resource Id"] == como_post["Resource Id"] and como_post["Thread Entry Type"] == "post"


def test_para_las_tandas_un_reel_es_una_publicacion():
    assert es_publicacion("reel") and es_publicacion("post") and not es_publicacion("share")
    reel = {"Thread Entry Type": "reel", "Url": "https://www.instagram.com/reel/AAA/", "Thread URL": "https://www.instagram.com/reel/AAA/"}
    assert historial.clave_fila(reel) == historial.clave_fila({**reel, "Thread Entry Type": "post"})   # misma huella que antes
    filas = marcar_posts_con_comentarios([reel, {"Thread Entry Type": "share", "Thread URL": reel["Thread URL"]}])
    assert filas[0]["_resaltar"]                                                             # se resalta como un post con comentarios
