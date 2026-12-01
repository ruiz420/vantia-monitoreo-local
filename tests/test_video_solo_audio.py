"""Instagram: un video con voz lleva en el Excel solo la transcripción completa del audio; Facebook no cambia."""
from vantia.config import SCRAPERS_ROOT, load_module

analizador = load_module("video_solo_audio_test", SCRAPERS_ROOT / "Instagram Stories Scraper" / "instagram_stories_analyzer.py")

EVIDENCIA = "OCR_FRAMES: Alcaldía de Popayán ⏎ ESFUERZO\nAUDIO: Esto no es un problema solo de Popayán.\nNosotros necesitamos que todos ayuden."


def test_con_voz_solo_va_el_audio_completo_y_en_una_linea():
    assert analizador.construir_transcripcion("video", EVIDENCIA, solo_audio=True) == \
        "Esto no es un problema solo de Popayán. Nosotros necesitamos que todos ayuden."


def test_sin_voz_queda_el_texto_en_pantalla():
    assert analizador.construir_transcripcion("video", "OCR_FRAMES: Cine al aire libre ⏎ Este lunes", solo_audio=True) == "Cine al aire libre Este lunes"


def test_sin_pedir_solo_audio_sigue_igual_que_antes():
    esperado = "Alcaldía de Popayán ESFUERZO Esto no es un problema solo de Popayán. Nosotros necesitamos que todos ayuden."
    assert analizador.construir_transcripcion("video", EVIDENCIA) == esperado


def test_una_seccion_que_no_se_usa_no_se_cuela():
    evidencia = "OCR_STATIC_POSTER: Texto de un cartel\nAUDIO: hola a todos"
    assert analizador.construir_transcripcion("video", evidencia, solo_audio=True) == "hola a todos"


def _historia(plataforma, tmp_path):
    return analizador.StoryItem(1, "acme", 10, "video", "u", "1", "https://x/1", 1700000000, tmp_path / "001.mp4", plataforma=plataforma)


def test_analizar_media_instagram_solo_audio_y_facebook_como_antes(monkeypatch, tmp_path):
    resultado = analizador.AgentResult("Habla de ayuda", EVIDENCIA, "primary_frame_text_with_audio_context", True)
    monkeypatch.setattr(analizador, "analyze_video_content", lambda ruta, ant="", usuario="": resultado)
    monkeypatch.setattr(analizador, "apply_summary_checker", lambda story, r: r)
    instagram = _historia("instagram", tmp_path)
    analizador.analizar_media(instagram, "")
    assert instagram.transcripcion == "Esto no es un problema solo de Popayán. Nosotros necesitamos que todos ayuden."
    facebook = _historia("facebook", tmp_path)
    analizador.analizar_media(facebook, "")
    assert facebook.transcripcion.startswith("Alcaldía de Popayán ESFUERZO Esto no es")
