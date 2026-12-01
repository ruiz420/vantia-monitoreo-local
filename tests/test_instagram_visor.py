"""Instagram niega la consulta directa de historias (HTTP 429/500) pero sirve el visor: las
historias se leen de los JSON incrustados en instagram.com/stories/<cuenta>/."""
import asyncio
import json

import pytest

from vantia.config import load_module
from vantia.jobs import SCRAPERS


@pytest.fixture(scope="module")
def ig():
    return load_module("ig_visor", SCRAPERS["instagram_stories"]["path"])


def _html(*bloques):
    return "<html>" + "".join(
        f'<script type="application/json" data-sjs>{json.dumps(b)}</script>' for b in bloques) + "</html>"


REEL = {"id": "3080506426", "user": {"username": "Banco_Ejemplo", "pk": "3080506426"},
        "items": [{"pk": "1", "taken_at": 1792709423, "video_versions": [{"url": "v"}]},
                  {"pk": "2", "taken_at": 1792709500, "image_versions2": {"candidates": [{"url": "i"}]}}]}
ENVUELTO = {"require": [["x", {"__bbox": {"result": {"data": {"xdt_api__v1__feed__reels_media": {
    "reels_media": [{"user": {"username": "otra"}, "items": [{"taken_at": 1}]}, REEL]}}}}}]]}


def test_encuentra_el_reel_de_la_cuenta_entre_los_json_incrustados(ig):
    reel = ig.reel_desde_html(_html({"otro": 1}, ENVUELTO), "banco_ejemplo")
    assert [i["pk"] for i in reel["items"]] == ["1", "2"]


def test_sin_reel_de_la_cuenta_devuelve_none(ig):
    assert ig.reel_desde_html(_html(ENVUELTO), "aeroluz") is None
    assert ig.reel_desde_html("<html>sin datos</html>", "aeroluz") is None


class Respuesta:
    def __init__(self, html):
        self.html = html

    async def text(self):
        return self.html


class Pagina:
    def __init__(self, html, url_final, texto=""):
        self.html, self.url_final, self.texto, self.url = html, url_final, texto, ""

    async def goto(self, url, **_):
        self.url = self.url_final
        return Respuesta(self.html)

    async def content(self):
        return self.html

    def locator(self, _):
        pagina = self

        class Cuerpo:
            async def inner_text(self, timeout=None):
                return pagina.texto
        return Cuerpo()


@pytest.fixture
def sin_esperas(monkeypatch):
    real = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real(0))


def test_visor_con_historias(ig, sin_esperas):
    pagina = Pagina(_html(ENVUELTO), "https://www.instagram.com/stories/banco_ejemplo/")
    items, reel = asyncio.run(ig.obtener_historias_desde_visor(pagina, "banco_ejemplo"))
    assert len(items) == 2 and reel["id"] == "3080506426"


def test_sin_historias_instagram_manda_al_perfil(ig, sin_esperas):
    pagina = Pagina("<html></html>", "https://www.instagram.com/energiax_andina/")
    assert asyncio.run(ig.obtener_historias_desde_visor(pagina, "energiax_andina")) == ([], {})


def test_cuenta_restringida_por_edad_explica_que_hacer(ig, sin_esperas):
    pagina = Pagina("<html></html>", "https://www.instagram.com/stories/cerveceria_andina/",
                    "Los menores de 18 años no pueden ver este contenido")
    with pytest.raises(RuntimeError, match="fecha de nacimiento"):
        asyncio.run(ig.obtener_historias_desde_visor(pagina, "cerveceria_andina"))


def test_visor_irreconocible_deja_pasar_a_la_api(ig, sin_esperas):
    pagina = Pagina("<html></html>", "https://www.instagram.com/stories/x/", "algo distinto")
    assert asyncio.run(ig.obtener_historias_desde_visor(pagina, "x")) is None


def test_verificacion_en_el_visor_se_trata_como_sesion_invalida(ig, sin_esperas):
    pagina = Pagina("", "https://www.instagram.com/challenge/?next=/stories/x/")
    with pytest.raises(RuntimeError, match="Sesión Instagram inválida"):
        asyncio.run(ig.obtener_historias_desde_visor(pagina, "x"))


def test_el_modo_por_defecto_es_el_visor(ig):
    assert ig.MODO_CAPTURA_INSTAGRAM == "visor"
