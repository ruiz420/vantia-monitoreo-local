"""Menciones por URL: cuenta y seguidores de cada post de Instagram (caso real del 12-nov-2026: 4 de 14 salían con datos)."""
import pytest

from vantia.config import SCRAPERS_ROOT, load_module

ul = load_module("url_list_menciones_test", SCRAPERS_ROOT / "URL List Scraper" / "url_list_scraper.py")


def _post(og_url, desc):
    return (f'<meta property="og:title" content="Caribe Noticias 24 Horas on Instagram: &quot;Aguas de Cartagena informó&quot;">'
            f'<meta property="og:description" content="{desc}"><meta property="og:url" content="{og_url}">')


PERFIL = '<meta property="og:description" content="12K Followers, 300 Following, 4,000 Posts - See Instagram photos">'


@pytest.fixture(autouse=True)
def sin_memoria(monkeypatch):
    monkeypatch.setattr(ul, "_SEGUIDORES_INSTAGRAM", {})


@pytest.mark.parametrize("urls, usuario", [
    (["https://www.instagram.com/caribenoticias24horas/p/DaQKGMmJtXr/"], "caribenoticias24horas"),
    (["https://www.instagram.com/caribenoticias24horas/reel/Dadykjphh6f/"], "caribenoticias24horas"),
    (["", "https://www.instagram.com/p/DaQKGMmJtXr/?psln=x"], ""),            # el enlace pegado /p/ no trae la cuenta
    (["https://www.instagram.com/reels/DfYO7GqJiDZ/"], ""),
])
def test_usuario_desde_el_enlace_oficial(urls, usuario):
    assert ul._usuario_de_url_instagram(*urls) == usuario


def test_post_sin_likes_en_la_descripcion_igual_trae_cuenta_y_seguidores(monkeypatch):
    paginas = {"post": _post("https://www.instagram.com/caribenoticias24horas/p/DaQKGMmJtXr/", "La inversión de $4.000 millones busca reemplazar un tramo"),
               "perfil": PERFIL}
    pedidas = []

    def descargar(url, headers):
        pedidas.append(url)
        return (paginas["perfil"] if url.endswith("caribenoticias24horas/") else paginas["post"]), url
    monkeypatch.setattr(ul, "_descargar_con_url_final", descargar)
    datos = ul._extraer_instagram("https://www.instagram.com/p/DaQKGMmJtXr/?psln=MW0x")
    assert datos["autor"] == "caribenoticias24horas" and datos["seguidores"] == 12000
    assert datos["titulo"] == "Aguas de Cartagena informó"


def test_la_misma_cuenta_se_consulta_una_sola_vez(monkeypatch):
    pedidas = []

    def descargar(url, headers):
        pedidas.append(url)
        if url.endswith("caribenoticias24horas/"):
            return PERFIL, url
        return _post("https://www.instagram.com/caribenoticias24horas/p/X/", "texto"), url
    monkeypatch.setattr(ul, "_descargar_con_url_final", descargar)
    for codigo in ("A1", "B2", "C3"):
        assert ul._extraer_instagram(f"https://www.instagram.com/p/{codigo}/")["seguidores"] == 12000
    assert sum(1 for u in pedidas if u.endswith("caribenoticias24horas/")) == 1


def test_sigue_valiendo_la_descripcion_con_likes(monkeypatch):
    html = ('<meta property="og:title" content="X on Instagram: &quot;hola&quot;">'
            '<meta property="og:description" content="9 likes, 4 comments - otra.cuenta on July 6, 2026: &quot;hola&quot;.">')
    monkeypatch.setattr(ul, "_descargar_con_url_final", lambda url, h: ((PERFIL if url.endswith("otra.cuenta/") else html), url))
    assert ul._extraer_instagram("https://www.instagram.com/p/Z/")["autor"] == "otra.cuenta"


# ---------------------------------------------------------------- fecha real de publicación
@pytest.mark.parametrize("url, dia", [
    # Fechas que Instagram mostró en la vista previa de estos mismos posts (caso real): el código del enlace da el mismo día.
    ("https://www.instagram.com/reel/Dadykjphh6f/?exln=x", "2026-07-06"),
    ("https://www.instagram.com/p/DajZVoOOxUj/", "2026-07-08"),        # 01:05 UTC del 9 = 20:05 del 8 en Colombia
    ("https://www.instagram.com/p/Da0OPr-Fpas/", "2026-07-15"),
    ("https://www.instagram.com/p/DbzHrsuM6D0/?srtk=y", "2026-08-08"),
    ("https://www.instagram.com/caribenoticias24horas/p/DaQKGMmJtXr/", "2026-07-01"),
])
def test_fecha_del_post_desde_el_codigo_del_enlace(url, dia):
    fecha = ul._fecha_de_shortcode(url)
    assert fecha.startswith(dia) and len(fecha) == 19


def test_fecha_hora_de_colombia():
    assert ul._fecha_de_shortcode("https://www.instagram.com/p/DajZVoOOxUj/") == "2026-07-08 20:05:" + ul._fecha_de_shortcode("https://www.instagram.com/p/DajZVoOOxUj/")[-2:]


@pytest.mark.parametrize("url", ["https://www.instagram.com/caribenoticias24horas/", "https://www.instagram.com/p/A/", "https://ejemplo.com/p/x"])
def test_sin_codigo_creible_no_inventa_fecha(url):
    assert ul._fecha_de_shortcode(url) == ""


def test_la_fila_trae_la_fecha(monkeypatch):
    monkeypatch.setattr(ul, "_descargar_con_url_final", lambda url, h: ((PERFIL if url.endswith("caribenoticias24horas/") else
                        _post("https://www.instagram.com/caribenoticias24horas/p/DaQKGMmJtXr/", "texto")), url))
    assert ul._extraer_instagram("https://www.instagram.com/p/DaQKGMmJtXr/?psln=MW0x")["fecha"].startswith("2026-07-01")
