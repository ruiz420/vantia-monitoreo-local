"""Instagram: enlaces de la pestaña Reels (/reels/…) y tope de comentarios por post («Máximo por URL»)."""
import asyncio
from pathlib import Path

import pytest

from vantia.config import SCRAPERS_ROOT, load_module

ig = load_module("ig_reels_test", SCRAPERS_ROOT / "Instagram Comments Scraper" / "instagram_comments_scraper_2.py")
RAIZ = Path(__file__).resolve().parent.parent
_PAUSA_REAL = asyncio.sleep


@pytest.mark.parametrize("url, codigo", [
    ("https://www.instagram.com/reels/DfYO7GqJiDZ/", "DfYO7GqJiDZ"),          # el caso que fallaba
    ("https://www.instagram.com/reel/DfYO7GqJiDZ/?igsh=abc", "DfYO7GqJiDZ"),
    ("https://www.instagram.com/p/DecKJV1sTKd/", "DecKJV1sTKd"),
    ("https://www.instagram.com/tv/ABC123/", "ABC123"),
    ("https://www.instagram.com/alcaldiapopayan/reel/XYZ_1-a/", "XYZ_1-a"),
    ("https://www.instagram.com/alcaldiapopayan/", None),
])
def test_shortcode_de_cada_tipo_de_enlace(url, codigo):
    assert ig.extraer_shortcode(url) == codigo


class PaginaFalsa:
    """Responde la API de comentarios con páginas de 50, como Instagram, y cuenta cuántas pidió."""

    def __init__(self, total=1000):
        self.total, self.pedidas = total, 0

    async def evaluate(self, js, args):
        self.pedidas += 1
        ini = (self.pedidas - 1) * 50
        comentarios = [{"pk": str(i), "text": f"comentario {i}", "user": {"username": f"u{i}"}, "created_at": 1700000000}
                       for i in range(ini, min(ini + 50, self.total))]
        return {"ok": True, "status": 200, "json": {"comments": comentarios, "next_min_id": f"c{self.pedidas}", "has_more_comments": True}}


def test_el_tope_detiene_la_api_y_recorta(monkeypatch):
    monkeypatch.setattr(ig, "MAX_COMENTARIOS_POR_POST", 120)
    monkeypatch.setattr(ig.asyncio, "sleep", lambda *_: _PAUSA_REAL(0))
    pagina = PaginaFalsa()
    datos = asyncio.run(ig.obtener_comentarios_api(pagina, "1", "https://www.instagram.com/reels/X/", "X", "2026-11-12 00:00:00"))
    assert len(datos) == 120 and pagina.pedidas == 3                       # 3 páginas de 50, no las 20 del post


def test_sin_tope_trae_todo(monkeypatch):
    monkeypatch.setattr(ig, "MAX_COMENTARIOS_POR_POST", None)
    monkeypatch.setattr(ig.asyncio, "sleep", lambda *_: _PAUSA_REAL(0))
    datos = asyncio.run(ig.obtener_comentarios_api(PaginaFalsa(total=230), "1", "u", "X", "ts"))
    assert len(datos) == 230


def test_la_app_pasa_el_maximo_y_lo_habilita_para_instagram():
    jobs = (RAIZ / "vantia" / "jobs.py").read_text(encoding="utf-8")
    js = (RAIZ / "vantia" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert 'module.MAX_COMENTARIOS_POR_POST = safe_int(payload.get("max_comments"), None) or None' in jobs
    assert '$("maxComments").disabled = !["youtube", "instagram_comments"].includes(platform);' in js
