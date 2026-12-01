"""LinkedIn + Apify: los seguidores de los comentaristas se piden a Apify (flujo mixto) y el token se guarda en la configuración."""
import asyncio

import pytest

from vantia import config as cfg
from vantia.config import SCRAPERS_ROOT, load_module

scraper = load_module("linkedin_apify_test", SCRAPERS_ROOT / "LinkedIn Comments Scraper" / "linkedin_comments_scraper.py")


class _Resp:
    def __init__(self, datos, estado=200):
        self._d, self.status_code, self.ok = datos, estado, 200 <= estado < 300

    def json(self):
        return self._d


class _Peticiones:
    def __init__(self, respuestas):
        self.llamadas, self._respuestas = [], list(respuestas)

    def post(self, url, params=None, json=None, timeout=None):
        self.llamadas.append({"url": url, "token": (params or {}).get("token"), "urls": json["urls"], "comentarios": json["includePostComments"]})
        return self._respuestas.pop(0)


def _parchear_requests(monkeypatch, respuestas):
    import requests

    falso = _Peticiones(respuestas)
    monkeypatch.setattr(requests, "post", falso.post)
    return falso


def test_usuario_de_perfil_normaliza_el_enlace():
    assert scraper._usuario_de_perfil("https://www.linkedin.com/in/Ana-Perez-1a2/?miniProfile=x") == "ana-perez-1a2"
    assert scraper._usuario_de_perfil("https://www.linkedin.com/company/cerveceriaandina/") == ""


def test_la_cifra_de_cada_comentarista_son_sus_contactos_y_los_seguidores_solo_si_no_hay(monkeypatch):
    falso = _parchear_requests(monkeypatch, [_Resp([
        {"type": "person", "url": "https://www.linkedin.com/in/ana-perez-1a2", "followers": 1200, "connections": 500},   # gana contactos
        {"type": "person", "url": "https://www.linkedin.com/in/luis-9", "connections": 310},
        {"type": "person", "url": "https://www.linkedin.com/in/creador", "followers": 8800},                              # sin contactos: seguidores
        {"type": "person", "url": "https://www.linkedin.com/in/sin-datos", "status": "not_found"},
    ])])
    perfiles = ["https://www.linkedin.com/in/ana-perez-1a2/", "https://www.linkedin.com/in/luis-9/", "https://www.linkedin.com/in/creador/",
                "https://www.linkedin.com/in/sin-datos/", "https://www.linkedin.com/in/luis-9/"]                        # repetido: se pide una vez
    assert scraper.seguidores_con_apify(perfiles, "TOKEN") == {"ana-perez-1a2": 500, "luis-9": 310, "creador": 8800}
    assert len(falso.llamadas) == 1 and len(falso.llamadas[0]["urls"]) == 4
    assert falso.llamadas[0]["token"] == "TOKEN" and falso.llamadas[0]["comentarios"] is False
    assert "socialhz~apify-linkedin-scraper-API" in falso.llamadas[0]["url"]


def test_al_leer_el_perfil_con_el_navegador_tambien_se_prefieren_los_contactos():
    class Cuerpo:
        async def inner_text(self, timeout=None):
            return "Ana Pérez\n1.200 seguidores\n500+ contactos"

    class Pagina:
        async def goto(self, *a, **k):
            pass

        async def wait_for_timeout(self, ms):
            pass

        def locator(self, selector):
            return Cuerpo()

    assert asyncio.run(scraper._extraer_seguidores_de_perfil(Pagina(), "https://www.linkedin.com/in/ana/")) == 500


def test_los_perfiles_se_piden_en_lotes(monkeypatch):
    monkeypatch.setattr(scraper, "APIFY_TAMANO_LOTE", 2)
    falso = _parchear_requests(monkeypatch, [_Resp([]), _Resp([]), _Resp([])])
    scraper.seguidores_con_apify([f"https://www.linkedin.com/in/p{i}/" for i in range(5)], "T")
    assert [len(l["urls"]) for l in falso.llamadas] == [2, 2, 1]


@pytest.mark.parametrize("estado,texto", [(401, "rechazó el token"), (403, "rechazó el token"), (402, "no tiene saldo"), (500, "HTTP 500")])
def test_errores_de_apify_se_explican(monkeypatch, estado, texto):
    _parchear_requests(monkeypatch, [_Resp({}, estado)])
    with pytest.raises(RuntimeError, match=texto):
        scraper.seguidores_con_apify(["https://www.linkedin.com/in/a/"], "T")


def test_procesar_post_usa_apify_y_no_visita_perfiles(monkeypatch):
    filas = [{"perfil_url": "https://www.linkedin.com/in/ana-perez-1a2/", "seguidores": ""}, {"perfil_url": "https://www.linkedin.com/in/luis-9/", "seguidores": ""}]

    class Pagina:
        url = "https://www.linkedin.com/posts/x"

        async def goto(self, *a, **k):
            pass

        async def wait_for_timeout(self, ms):
            pass

    async def sin_clics(*a, **k):
        return 0

    async def leer(page, url):
        return [dict(f) for f in filas]

    async def prohibido(*a, **k):
        pytest.fail("con token de Apify no se visitan perfiles")

    async def sin_cargar(*a, **k):
        return 2

    monkeypatch.setattr(scraper, "_cargar_todos_los_comentarios", sin_cargar)
    monkeypatch.setattr(scraper, "_extraer_comentarios_visibles", leer)
    monkeypatch.setattr(scraper, "_extraer_seguidores_de_perfil", prohibido)
    monkeypatch.setattr(scraper.sesion_navegador, "cerrar_avisos_cookies", sin_clics)
    monkeypatch.setattr(scraper, "APIFY_TOKEN", "TOKEN")
    _parchear_requests(monkeypatch, [_Resp([{"url": "https://www.linkedin.com/in/ana-perez-1a2", "followers": 40}])])
    resultado = asyncio.run(scraper.procesar_post(Pagina(), "https://www.linkedin.com/posts/x", {}))
    assert [f["seguidores"] for f in resultado] == [40, ""]               # el que Apify no encontró queda vacío


def test_si_apify_falla_los_comentarios_se_guardan_sin_seguidores(monkeypatch, capsys):
    class Pagina:
        url = "https://www.linkedin.com/posts/x"

        async def goto(self, *a, **k):
            pass

        async def wait_for_timeout(self, ms):
            pass

    async def leer(page, url):
        return [{"perfil_url": "https://www.linkedin.com/in/ana/", "seguidores": ""}]

    async def sin_cargar(*a, **k):
        return 1

    async def sin_clics(*a, **k):
        return 0

    monkeypatch.setattr(scraper, "_cargar_todos_los_comentarios", sin_cargar)
    monkeypatch.setattr(scraper, "_extraer_comentarios_visibles", leer)
    monkeypatch.setattr(scraper.sesion_navegador, "cerrar_avisos_cookies", sin_clics)
    monkeypatch.setattr(scraper, "APIFY_TOKEN", "MALO")
    _parchear_requests(monkeypatch, [_Resp({}, 401)])
    resultado = asyncio.run(scraper.procesar_post(Pagina(), "https://www.linkedin.com/posts/x", {}))
    assert resultado[0]["seguidores"] == "" and "rechazó el token" in capsys.readouterr().out


def test_el_token_de_apify_se_guarda_y_no_se_muestra(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "CONFIG_PATH", tmp_path / "config_local.json", raising=False)
    monkeypatch.setattr(cfg, "CONFIG_DIR", tmp_path, raising=False)
    cfg.save_config({"apify": {"token": "apify_api_SECRETO"}})
    assert cfg.load_config()["apify"]["token"] == "apify_api_SECRETO"
    estado = cfg.public_config_status()
    assert estado["apify"] == {"token": True} and "SECRETO" not in str(estado)
    cfg.save_config({"youtube_api_key": "x"})                                # guardar otra cosa no borra el token
    assert cfg.load_config()["apify"]["token"] == "apify_api_SECRETO"
