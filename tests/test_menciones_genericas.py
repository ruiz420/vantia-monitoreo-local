"""Menciones por URL genérico: prensa, web, Instagram, Facebook y YouTube en la misma lista, con fecha real (sin red ni navegador)."""
import pytest

from vantia.config import SCRAPERS_ROOT, load_module

ul = load_module("url_list_generico_test", SCRAPERS_ROOT / "URL List Scraper" / "url_list_scraper.py")


@pytest.fixture(autouse=True)
def limpio(monkeypatch):
    monkeypatch.setattr(ul, "_CANALES_YOUTUBE", {})
    monkeypatch.setattr(ul, "_SEGUIDORES_INSTAGRAM", {})
    monkeypatch.setattr(ul.time, "sleep", lambda *_: None)


@pytest.mark.parametrize("valor, esperado", [
    ("2026-11-17T15:20:00Z", "2026-11-17 10:20:00"), ("2026-11-17T10:20:00-05:00", "2026-11-17 10:20:00"),
    ("2026-11-17T15:20:00+0000", "2026-11-17 10:20:00"), ("2026-11-17T15:20:00.000Z", "2026-11-17 10:20:00"),
    ("2026-11-17", "2026-11-17 00:00:00"), ("1792796416", "2026-10-23 18:00:16"), ("ayer", ""), ("", ""), ("2099-01-01", ""),
])
def test_fechas_a_hora_de_colombia(valor, esperado):
    assert ul._normalizar_fecha(valor) == esperado


@pytest.mark.parametrize("url, red", [
    ("https://www.eltiempo.com/colombia/nota", "web"), ("https://www.instagram.com/p/DaQKGMmJtXr/", "instagram"),
    ("https://www.facebook.com/share/p/1VZ8aMqBbH/", "facebook"), ("https://fb.watch/abc/", "facebook"),
    ("https://www.youtube.com/watch?v=AJ9nHlJgE60", "youtube"), ("https://youtu.be/AJ9nHlJgE60", "youtube"), ("https://m.youtube.com/shorts/AJ9nHlJgE60", "youtube"),
])
def test_cada_enlace_se_reconoce(url, red):
    assert ul._detectar_red(url) == red


# ---------------------------------------------------------------- prensa / web
@pytest.mark.parametrize("html_text, esperado", [
    ('<meta property="article:published_time" content="2026-11-17T08:00:00-05:00">', "2026-11-17 08:00:00"),
    ('<script type="application/ld+json">{"@type":"NewsArticle","datePublished":"2026-11-16T22:30:00Z"}</script>', "2026-11-16 17:30:00"),
    ('<meta itemprop="datePublished" content="2026-11-15">', "2026-11-15 00:00:00"),
    ('<time class="fecha" datetime="2026-11-14T09:15:00-05:00">14 nov</time>', "2026-11-14 09:15:00"),
    ('<meta property="og:updated_time" content="2026-11-13T12:00:00-05:00">', "2026-11-13 12:00:00"),
    ("<p>sin fecha</p>", ""),
])
def test_fecha_de_notas_de_prensa(html_text, esperado):
    assert ul._fecha_web(html_text) == esperado


def test_la_fecha_de_publicacion_manda_sobre_la_de_actualizacion():
    html_text = ('<meta property="og:updated_time" content="2026-11-18T12:00:00-05:00">'
                 '<meta property="article:published_time" content="2026-11-10T07:00:00-05:00">')
    assert ul._fecha_web(html_text) == "2026-11-10 07:00:00"


def test_fila_web_trae_la_fecha(monkeypatch):
    monkeypatch.setattr(ul, "_descargar_con_url_final", lambda url, h: (
        '<meta property="og:title" content="Nota"><script>{"datePublished":"2026-11-16T22:30:00Z"}</script>', url))
    assert ul.extraer_mencion("https://www.medio.com/nota")["fecha"] == "2026-11-16 17:30:00"


# ---------------------------------------------------------------- Facebook
def test_hora_de_creacion_del_post_de_facebook():
    html_text = '{"post_id":"1590941166370055","creation_time":1783958580,"unpublished_content_type":"PUBLISHED"} ... "creation_time":1759345052'
    assert ul._fecha_de_html_facebook(html_text) == "2026-07-13 11:03:00"          # el reel real: la primera hora es la del post
    assert ul._fecha_de_html_facebook("<html>Inicia sesión</html>") == ""


def test_fila_de_facebook_usa_el_navegador_sin_sesion(monkeypatch):
    monkeypatch.setattr(ul, "_extraer_facebook", lambda url: {"titulo": "Post", "autor": "PrimerTiempo.CO", "seguidores": 95572})
    abiertos = []
    monkeypatch.setattr(ul._NAVEGADOR, "html", lambda url: abiertos.append(url) or '"creation_time":1783958580')
    fila = ul.extraer_mencion("https://www.facebook.com/share/r/1FGapQEttt/?mibextid=wwXIfr")
    assert fila["fecha"] == "2026-07-13 11:03:00" and fila["autor"] == "PrimerTiempo.CO" and len(abiertos) == 1


# ---------------------------------------------------------------- YouTube
class Respuesta:
    def __init__(self, datos, ok=True):
        self._d, self.ok = datos, ok

    def json(self):
        return self._d

    def raise_for_status(self):
        pass


def test_youtube_con_api_trae_canal_suscriptores_y_hora_de_la_emision(monkeypatch):
    llamadas = []

    def falso_get(url, timeout, params):
        llamadas.append(url.rsplit("/", 1)[-1])
        if url.endswith("/videos"):
            return Respuesta({"items": [{"id": "AJ9nHlJgE60", "snippet": {"title": "[En Vivo] Real Cartagena", "description": "", "channelTitle": "PrimerTiempoCO",
                                                                            "channelId": "UC1", "publishedAt": "2026-09-30T14:58:55Z"},
                                         "liveStreamingDetails": {"actualStartTime": "2026-09-29T22:43:35Z"}}]})
        return Respuesta({"items": [{"statistics": {"subscriberCount": "8290"}}]})
    monkeypatch.setattr(ul, "YOUTUBE_API_KEY", "clave")
    monkeypatch.setattr(ul.requests, "get", falso_get)
    fila = ul.extraer_mencion("https://www.youtube.com/watch?v=AJ9nHlJgE60")
    assert (fila["autor"], fila["seguidores"], fila["fecha"], fila["red"]) == ("PrimerTiempoCO", 8290, "2026-09-29 17:43:35", "youtube")
    ul.extraer_mencion("https://youtu.be/AJ9nHlJgE60")
    assert llamadas.count("channels") == 1                                      # el canal se consulta una sola vez


def test_youtube_sin_clave_lee_la_pagina(monkeypatch):
    pagina = ('<meta property="og:title" content="Video"><script>"ownerChannelName":"PrimerTiempoCO","publishDate":"2026-09-29T10:43:35-07:00",'
              '"subscriberCountText":{"accessibility":{},"simpleText":"8,29 mil suscriptores"}</script>')
    monkeypatch.setattr(ul, "YOUTUBE_API_KEY", "")
    monkeypatch.setattr(ul, "_descargar_con_url_final", lambda url, h: (pagina, url))
    fila = ul.extraer_mencion("https://www.youtube.com/watch?v=AJ9nHlJgE60")
    assert (fila["autor"], fila["seguidores"], fila["fecha"]) == ("PrimerTiempoCO", 8290, "2026-09-29 12:43:35")


# ---------------------------------------------------------------- repetidos
def test_enlaces_repetidos_se_consultan_una_vez(monkeypatch, tmp_path):
    consultas = []
    monkeypatch.setattr(ul, "extraer_mencion", lambda url: consultas.append(url) or {"url": url, "red": "facebook", "fecha": "2026-07-13 18:05:04"})
    monkeypatch.setattr(ul, "URLS", ["https://www.facebook.com/share/p/1VZ8aMqBbH/?mibextid=wwXIfr", "https://www.instagram.com/p/DaQKGMmJtXr/?igsh=1",
                                     "https://www.facebook.com/share/p/1VZ8aMqBbH/", "https://www.instagram.com/p/DaQKGMmJtXr/"])
    monkeypatch.setattr(ul, "ARCHIVO_SALIDA", str(tmp_path / "m.csv"))
    ul.main()
    assert len(consultas) == 2
    import csv
    filas = list(csv.DictReader(open(tmp_path / "m.csv", encoding="utf-8-sig")))
    assert len(filas) == 4 and [f["url"] for f in filas][2] == "https://www.facebook.com/share/p/1VZ8aMqBbH/"


def test_la_app_pasa_la_clave_de_youtube():
    from pathlib import Path
    jobs = (Path(__file__).resolve().parent.parent / "vantia" / "jobs.py").read_text(encoding="utf-8")
    assert 'module.YOUTUBE_API_KEY = app_config.get("youtube_api_key", "") or ""' in jobs


# ---------------------------------------------------------------- Facebook bloqueado ("inicia sesión")
LOGIN = ("https://www.facebook.com/login/?next=https%3A%2F%2Fwww.facebook.com%2Fstory.php%3Fstory_fbid%3D1606089644855207"
         "%26id%3D100063625597962%26mibextid%3DwwXIfr&rdid=OYOQVD46iWBAqoLi")
PAGINA = ('<meta property="og:title" content="PrimerTiempo.CO | Cartagena">'
          '<meta property="og:description" content="PrimerTiempo.CO, Cartagena de Indias. 95.631 seguidores · 26.999 personas están hablando de esto.">')


def test_la_pagina_sale_de_la_redireccion_a_login():
    assert ul._facebook_page_url(LOGIN, "") == "https://www.facebook.com/100063625597962"
    assert ul._facebook_page_url("https://www.facebook.com/login/", "") == ""


def test_post_bloqueado_igual_trae_cuenta_seguidores_y_fecha(monkeypatch):
    monkeypatch.setattr(ul, "_PERFILES_FACEBOOK", {})
    monkeypatch.setattr(ul, "_descargar_con_url_final", lambda url, h: ("<html>Inicia sesión</html>", LOGIN))
    monkeypatch.setattr(ul, "_descargar", lambda url, h: "<html>Inicia sesión</html>")       # la descarga simple de la página también bloqueada
    abiertos = []

    def navegador(url):
        abiertos.append(url)
        if url.endswith("100063625597962"):
            ul._NAVEGADOR.url_final = "https://www.facebook.com/PrimerTiempoCo"
            return PAGINA
        ul._NAVEGADOR.url_final = url
        return '<html>"creation_time":1783958580</html>'
    monkeypatch.setattr(ul._NAVEGADOR, "html", navegador)
    for enlace in ("https://www.facebook.com/share/p/1C5M8YoU7d/", "https://www.facebook.com/share/p/1VZ8aMqBbH/"):
        fila = ul.extraer_mencion(enlace)
        assert (fila["autor"], fila["seguidores"], fila["fecha"]) == ("PrimerTiempo.CO", 95631, "2026-07-13 11:03:00")
    assert abiertos.count("https://www.facebook.com/100063625597962") == 1                   # la página se lee una sola vez


def test_autor_que_es_un_enlace_no_es_un_periodista(monkeypatch):
    monkeypatch.setattr(ul, "_descargar_con_url_final", lambda url, h: ('<meta name="author" content="https://www.infobae.com/">', url))
    fila = ul.extraer_mencion("https://www.infobae.com/colombia/2026/11/19/nota/")
    assert fila["autor"] == "" and fila["medio"] == "infobae.com"          # en el Excel, Author cae al nombre del medio
