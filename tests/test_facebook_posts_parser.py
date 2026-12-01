"""Lectura de publicaciones de Facebook desde el JSON que entrega la página."""
import importlib.util
import json
from pathlib import Path

RUTA = (
    Path(__file__).resolve().parent.parent
    / "SCRAPPERS" / "Facebook Comments Scraper" / "facebook_posts_scraper.py"
)
_spec = importlib.util.spec_from_file_location("facebook_posts_scraper_test", RUTA)
fp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fp)


def _story(post_id, creation, url, texto, slug="empresa", nombre="Empresa"):
    return {
        "post_id": post_id,
        "creation_time": creation,
        "permalink_url": url,
        "message": {"text": texto},
        "actors": [{"name": nombre, "url": f"https://www.facebook.com/{slug}"}],
        "feedback": {"reaction_count": {"count": 7}, "comments": {"total_count": 3}},
    }


def test_publicacion_con_fecha_texto_y_contadores():
    # 2026-10-09 20:00:00 UTC-5 -> 2026-10-10 01:00:00 UTC
    nodo = _story("1", 1791594000, "https://www.facebook.com/empresa/posts/pfbidAAA", "Hola\n mundo")
    reg = fp.publicaciones_desde_json({"data": [nodo]})[0]
    assert reg["fecha"] == "2026-10-09 20:00:00"
    assert reg["texto"] == "Hola mundo"
    assert (reg["likes"], reg["comentarios_count"]) == (7, 3)


def test_graphql_por_lineas_y_prefijo():
    n1 = _story("1", 1791594000, "https://www.facebook.com/empresa/posts/pfbidAAA", "uno")
    n2 = _story("2", 1791594100, "https://www.facebook.com/reel/222/", "dos")
    texto = "for (;;);" + json.dumps({"a": n1}) + "\n" + json.dumps({"b": [n2]})
    assert {r["post_id"] for r in fp.publicaciones_desde_texto(texto)} == {"1", "2"}


def test_agregar_filtra_tipo_perfil_y_duplicados():
    regs = fp.publicaciones_desde_json([
        _story("1", 1791594000, "https://www.facebook.com/empresa/posts/pfbidAAA", "post"),
        _story("2", 1791594100, "https://www.facebook.com/reel/222/", "reel"),
        _story("3", 1791594200, "https://www.facebook.com/otro/posts/pfbidBBB", "ajeno", slug="otro"),
    ])
    todo = {}
    fp.agregar(todo, regs + regs, "ambos", "empresa")
    assert set(todo) == {"1", "2"}
    solo_reels = {}
    fp.agregar(solo_reels, regs, "reel", "empresa")
    assert set(solo_reels) == {"2"}


def test_nodo_sin_url_o_sin_fecha_se_ignora():
    assert fp.publicaciones_desde_json({"post_id": "9", "creation_time": 1791594000}) == []
    assert fp.publicaciones_desde_json({"post_id": "9", "permalink_url": "https://x"}) == []
