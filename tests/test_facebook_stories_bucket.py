"""El scraper de historias de Facebook debe poder abrir el visor aunque el
perfil no dibuje el enlace /stories/ (pasa con AlcaldiaPopayan): toma el
story_bucket de los datos de la página."""
from vantia.config import SCRAPERS_ROOT, load_module

mod = load_module("fb_stories_bucket_test", SCRAPERS_ROOT / "Facebook Stories Scraper" / "facebook_stories_scraper.py")

HTML_PERFIL = (
    '"profile_active_messenger_room":null,"story_bucket":{"nodes":[{"should_show_close_friend_badge":false,'
    '"id":"107947371363514","first_story_to_show":{"id":"UzpfSVNDOjI4OTA5MDg4MDIyMDkwMjU5",'
    '"story_card_seen_state":{"is_seen_by_viewer":false}}}]}'
)


def test_extrae_bucket_y_primera_historia():
    coincidencia = mod.PATRON_STORY_BUCKET.search(HTML_PERFIL)
    assert coincidencia.groups() == ("107947371363514", "UzpfSVNDOjI4OTA5MDg4MDIyMDkwMjU5")


def test_sin_historias_no_hay_bucket():
    assert mod.PATRON_STORY_BUCKET.search('"story_bucket":{"nodes":[]}') is None


def test_sin_historias_no_deja_carpeta_vacia(tmp_path, monkeypatch):
    import asyncio

    from vantia.config import load_module
    from vantia.jobs import SCRAPERS

    fb = load_module("fb_carpeta_vacia", SCRAPERS["facebook_stories"]["path"])
    monkeypatch.setattr(fb, "OUTPUT_ROOT", tmp_path)

    async def sin_anillo(page, context, analyzer, username):
        (tmp_path / f"{username}_20260101_000000").mkdir()
        raise RuntimeError("No encontré el anillo de historias activas")

    monkeypatch.setattr(fb, "_procesar_usuario", sin_anillo)
    try:
        asyncio.run(fb.procesar_usuario(None, None, None, "pagina"))
    except RuntimeError:
        pass
    assert list(tmp_path.iterdir()) == []


def _fb():
    from vantia.config import load_module
    from vantia.jobs import SCRAPERS

    return load_module("fb_fecha_publicacion", SCRAPERS["facebook_stories"]["path"])


def test_antiguedad_del_visor_en_segundos():
    fb = _fb()
    assert [fb.segundos_de_antiguedad(t) for t in ("17 h", "5 min", "hace 2 horas", "1 d", "30 s", "Ayer")] == [
        17 * 3600, 300, 7200, 86400, 30, None]


def test_hora_exacta_de_facebook_segun_la_antiguedad_de_cada_tarjeta():
    fb = _fb()
    ahora = 1_000_000
    # Tres historias publicadas hace 17 h 20 min, 17 h 40 min y 16 h 10 min.
    exactas = {ahora - 62400, ahora - 63600, ahora - 58200}
    usadas = set()
    primera = fb.elegir_hora_publicacion(17 * 3600, ahora, exactas, usadas)
    segunda = fb.elegir_hora_publicacion(17 * 3600, ahora, exactas, usadas)
    tercera = fb.elegir_hora_publicacion(16 * 3600, ahora, exactas, usadas)
    assert (primera, segunda, tercera) == (ahora - 63600, ahora - 62400, ahora - 58200)
    # Sin hora exacta disponible: estimación a mitad del margen; sin antigüedad: desconocida.
    assert fb.elegir_hora_publicacion(5 * 3600, ahora, exactas, usadas) == ahora - 5 * 3600 - 1800
    assert fb.elegir_hora_publicacion(None, ahora, exactas, usadas) == 0
