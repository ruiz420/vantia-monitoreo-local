"""Comentarios de reels de Facebook: solo los de la publicación pedida (Facebook precarga el siguiente reel y sus
comentarios viajan por la red) y la interfaz en portugués también funciona. Datos falsos."""
import base64

from vantia.config import SCRAPERS_ROOT, load_module

fb = load_module("fb_reel_test", SCRAPERS_ROOT / "Facebook Comments Scraper" / "facebook_comments_scraper.py")


def _id(publicacion, comentario):
    return base64.b64encode(f"comment:{publicacion}_{comentario}".encode()).decode().rstrip("=")


def test_de_que_publicacion_es_cada_comentario():
    assert fb.publicacion_de_comentario(_id("1705690554259278", "123")) == "1705690554259278"
    assert fb.publicacion_de_comentario(_id("1705690554259278", "123").replace("=", "%3D") + "%3D") == "1705690554259278"
    assert fb.publicacion_de_comentario("dom_abc") == "" and fb.publicacion_de_comentario("") == ""


def test_ids_del_reel_incluyen_su_post_id():
    html = '"post_id":"1705690554259278","tracking":"{\\"top_level_post_id\\":\\"1512710617398527\\",\\"x\\":1}"'
    otro = '"post_id":"999","tracking":"{\\"top_level_post_id\\":\\"888\\"}"'
    assert fb.ids_de_la_publicacion(html + otro, "1512710617398527") == {"1512710617398527", "1705690554259278"}
    assert fb.ids_de_la_publicacion(html, "pfbid0abc") == set()            # enlace sin id numérico: no se filtra


def test_se_descartan_los_comentarios_del_reel_precargado():
    capturados = {
        "a": {"comment_id": _id("1705690554259278", "1"), "texto": "del reel"},
        "b": {"comment_id": _id("1558468082985486", "2"), "texto": "de otro reel"},
        "c": {"comment_id": _id("1558468082985486", "3"), "texto": "de otro reel"},
        "dom_x": {"comment_id": "dom_x", "texto": "leído de la pantalla del reel"},
    }
    quitados = fb.solo_de_la_publicacion(capturados, {"1512710617398527", "1705690554259278"})
    assert quitados == 2 and sorted(capturados) == ["a", "dom_x"]


def test_si_no_se_identifica_la_publicacion_no_se_pierde_nada():
    capturados = {"b": {"comment_id": _id("1558468082985486", "2"), "texto": "x"}}
    assert fb.solo_de_la_publicacion(dict(capturados), set()) == 0
    assert fb.solo_de_la_publicacion(capturados, {"777"}) == 0 and "b" in capturados   # ninguno coincide: no se toca


def test_reconoce_la_interfaz_en_portugues():
    codigo = (SCRAPERS_ROOT / "Facebook Comments Scraper" / "facebook_comments_scraper.py").read_text(encoding="utf-8")
    for texto in ('r"coment[aá]rio"', 'ver mais coment[aá]rios', 'resposta|respostas', 'mais relevantes', 'todos os coment[aá]rios',
                  'ver tradu[cç][aã]o', 'Coment[aá]rio de (.+?) h[aá]'):
        assert texto in codigo, texto


def test_los_botones_de_respuestas_coinciden_de_verdad():
    """Los patrones tenían barras de más y nunca coincidían: las respuestas no se abrían en ninguna captura."""
    import ast
    import re

    arbol = ast.parse((SCRAPERS_ROOT / "Facebook Comments Scraper" / "facebook_comments_scraper.py").read_text(encoding="utf-8"))
    funcion = next(n for n in ast.walk(arbol) if isinstance(n, ast.AsyncFunctionDef) and n.name == "expandir_comentarios")
    lista = next(n for n in ast.walk(funcion) if isinstance(n, ast.List))
    patrones = [e.values[0].value if isinstance(e, ast.JoinedStr) else e.value for e in lista.elts]
    for texto in ("Ver 2\xa0respuestas", "Ver 1\xa0respuesta", "Ver 3\xa0respostas", "View 4 replies", "Ver más comentarios", "Ver mais comentários"):
        assert any(re.search(p, texto, re.I) for p in patrones), texto


def test_fragmentos_de_fecha_leidos_de_pantalla_no_son_comentarios():
    for basura in ("ía", "ías", "em", "Em L", "em ,"):
        assert fb.es_fragmento_de_fecha(basura), basura
    for real in ("Em mi opinión", "Hps", "Bien", "GIPHY", "días de gloria", "👏👏👏"):
        assert not fb.es_fragmento_de_fecha(real), real
    capturados = {}
    fb.agregar_resultados(capturados, [{"comment_id": "dom_1", "autor": "Ana", "texto": "ía"},
                                       {"comment_id": "dom_2", "autor": "Luis", "texto": "Gracias Wilson"}])
    assert [f["texto"] for f in capturados.values()] == ["Gracias Wilson"]


def test_fecha_de_los_comentarios_leidos_de_pantalla():
    """Facebook muestra «5 h», «1 d», «2 sem» junto a cada comentario: con eso las filas de pantalla tienen fecha
    (antes quedaban vacías y un filtro «de ayer a hoy» las tomaba todas como de hoy)."""
    from datetime import datetime

    ahora = datetime(2026, 11, 26, 10, 30)
    esperado = {"5 min": "2026-11-26", "3 h": "2026-11-26", "1 d": "2026-11-25", "hace 3 días": "2026-11-23",
                "1 sem": "2026-11-19", "2 semanas": "2026-11-12", "1 a": "2025-11-26"}
    for marca, dia in esperado.items():
        assert fb.fecha_de_marca_relativa(marca, ahora)[:10] == dia, marca
    assert fb.fecha_de_marca_relativa("Responder", ahora) == "" and fb.fecha_de_marca_relativa("", ahora) == ""
