"""Formato de las historias en el Excel y de sus adjuntos."""
import wave

import pytest

from vantia.config import SCRAPERS_ROOT, load_module

analizador = load_module("historias_formato_test", SCRAPERS_ROOT / "Instagram Stories Scraper" / "instagram_stories_analyzer.py")


def test_titulo_lleva_el_numero_del_adjunto_y_el_archivo_solo_el_numero():
    assert analizador.titulo_con_numero(1, "La Alcaldía de Popayán estará") == "001 La Alcaldía de Popayán estará"
    assert analizador.nombre_archivo_con_titulo(12, "Cualquier título") == "012"


def test_texto_de_video_en_una_sola_linea_sin_etiquetas():
    evidencia = 'OCR_FRAMES: En vivo en ⏎ +Talante Plan FDs ⏎ "Punto Clave"\nAUDIO: hola a todos'
    texto = analizador.construir_transcripcion("video", evidencia)
    assert texto == 'En vivo en +Talante Plan FDs "Punto Clave" hola a todos'
    assert "\n" not in texto and "[" not in texto
    assert analizador.construir_transcripcion("image", "linea 1\n\nlinea 2") == "linea 1 linea 2"


def test_video_que_es_cartel_quieto_no_deja_la_etiqueta():
    """Tanda 3 del 29-nov-2026: salía «OCR_STATIC_POSTER: Una noche para cantar…» en el Excel."""
    evidencia = "OCR_STATIC_POSTER: Una noche para cantar los clásicos de siempre 20% OFF"
    for solo_audio in (True, False):
        texto = analizador.construir_transcripcion("video", evidencia, solo_audio=solo_audio)
        assert texto == "Una noche para cantar los clásicos de siempre 20% OFF"


def test_lee_el_wav_para_whisper_sin_pyav(tmp_path):
    ruta = tmp_path / "a.wav"
    with wave.open(str(ruta), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes((b"\x00\x40") * 1600)
    muestras = analizador.leer_wav_16k(ruta)
    assert len(muestras) == 1600 and abs(float(muestras[0]) - 0.5) < 1e-6


def test_imagen_de_mas_del_limite_queda_por_debajo(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    import os

    ruta = tmp_path / "001.png"
    Image.frombytes("RGB", (1500, 1500), os.urandom(1500 * 1500 * 3)).save(ruta)
    limite = 2 * 1024 * 1024
    assert ruta.stat().st_size > limite
    final = analizador.limitar_tamano_adjunto(ruta, maximo=limite)
    assert final.name == "001.jpg" and final.stat().st_size <= limite
    assert not ruta.exists()


def test_instagram_reintenta_errores_pasajeros(monkeypatch):
    import asyncio

    from vantia.config import load_module
    from vantia.jobs import SCRAPERS

    ig = load_module("ig_reintentos", SCRAPERS["instagram_stories"]["path"])
    monkeypatch.setattr(ig, "ESPERAS_REINTENTO_INSTAGRAM", (0, 0))

    class Pagina:
        def __init__(self, estados):
            self.estados = list(estados)

        async def evaluate(self, js, url):
            estado = self.estados.pop(0)
            return {"ok": estado == 200, "status": estado, "json": {"reels": {}}}

    pagina = Pagina([500, 503, 200])
    assert asyncio.run(ig.fetch_json_instagram(pagina, "u")) == {"reels": {}}
    import pytest
    with pytest.raises(RuntimeError, match="HTTP 500"):
        asyncio.run(ig.fetch_json_instagram(Pagina([500, 500, 500]), "u"))  # se rinde tras los reintentos
    with pytest.raises(RuntimeError, match="HTTP 404"):
        asyncio.run(ig.fetch_json_instagram(Pagina([404]), "u"))  # un 404 no se reintenta
