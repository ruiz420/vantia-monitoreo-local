"""Si Instagram/Facebook piden verificar la cuenta en plena captura, se espera a la persona
(ventana abierta) en vez de cerrar con error; al completarla se guarda la sesión."""
import asyncio

import pytest

from vantia.config import load_module
from vantia.jobs import SCRAPERS


class Pagina:
    def __init__(self, urls):
        self.urls = list(urls)

    @property
    def url(self):
        return self.urls[0] if len(self.urls) == 1 else self.urls.pop(0)


class Contexto:
    def __init__(self, cookies):
        self.nombres = cookies
        self.pedido = False

    async def cookies(self):
        return [{"name": n} for n in self.nombres]

    async def storage_state(self, path=None):
        self.pedido = True
        return {"cookies": [{"name": n} for n in self.nombres], "origins": []}


@pytest.fixture(params=["instagram_stories", "facebook_stories"])
def modulo(request, monkeypatch):
    m = load_module(f"verif_{request.param}", SCRAPERS[request.param]["path"])
    real = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real(0))
    return m


def test_sin_verificacion_sigue_de_una(modulo):
    ctx = Contexto(["sessionid"])
    assert asyncio.run(modulo.esperar_verificacion(Pagina(["https://x.com/perfil"]), ctx, "Red", ("/challenge",), "sessionid", "s.json"))
    assert not ctx.pedido


def test_espera_a_que_la_persona_verifique_y_guarda_la_sesion(modulo, tmp_path):
    pagina = Pagina(["https://x.com/challenge/1", "https://x.com/challenge/1", "https://x.com/"])
    ctx = Contexto(["sessionid"])
    ruta = tmp_path / "state.json"
    assert asyncio.run(modulo.esperar_verificacion(pagina, ctx, "Red", ("/challenge",), "sessionid", str(ruta)))
    assert modulo._boveda.archivo_cifrado(ruta)                                   # la sesión renovada queda cifrada
    assert modulo._boveda.storage_state(ruta)["cookies"] == [{"name": "sessionid"}]


def test_sin_ventana_o_sin_completar_no_sigue(modulo, monkeypatch):
    pagina = Pagina(["https://x.com/challenge/1"])
    assert not asyncio.run(modulo.esperar_verificacion(pagina, Contexto([]), "Red", ("/challenge",), "sessionid", None, sin_ventana=True))
    monkeypatch.setattr(modulo, "TIEMPO_VERIFICACION_SEGUNDOS", 0)
    assert not asyncio.run(modulo.esperar_verificacion(pagina, Contexto([]), "Red", ("/challenge",), "sessionid", None))
