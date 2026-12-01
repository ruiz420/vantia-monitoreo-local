"""Posts de TikTok: la fila del post lleva la descripción, la fecha y las cifras que dice la página del video (no el texto genérico)."""
import asyncio
import json

import pytest

from vantia.config import SCRAPERS_ROOT, load_module
from vantia.tandas import publicaciones as pub

scraper = load_module("tiktok_post_desc_test", SCRAPERS_ROOT / "TikTok Comments Scraper" / "tiktok_comments_scraper_v2.py")

VIDEO = "7704281140202458376"
DATOS = {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": {"itemStruct": {
    "id": VIDEO, "desc": "Rescatamos el Centro de Popayán   #seguridad #popayan\n con todos", "createTime": 1793778336,
    "author": {"uniqueId": "alcaldeejemplo", "nickname": "Federico Gutiérrez"},
    "stats": {"diggCount": 1200, "commentCount": 85, "shareCount": 40, "playCount": 50000, "collectCount": 7},
    "video": {"duration": 31}, "textExtra": [{"hashtagName": "seguridad"}, {"hashtagName": "popayan"}, {"type": 1}]}}}}}


def test_info_desde_la_pagina():
    info = scraper.info_desde_datos_pagina(DATOS, VIDEO)
    assert info["descripcion"] == "Rescatamos el Centro de Popayán #seguridad #popayan con todos"      # en una línea
    assert (info["autor"], info["likes"], info["comentarios"], info["compartidos"], info["vistas"]) == ("alcaldeejemplo", 1200, 85, 40, 50000)
    assert info["fecha_unix"] == 1793778336 and info["duracion_s"] == 31 and info["hashtags"] == ["seguridad", "popayan"]


def test_si_la_pagina_es_de_otro_video_no_se_usa():
    assert scraper.info_desde_datos_pagina(DATOS, "999") == {} and scraper.info_desde_datos_pagina({}, VIDEO) == {}


def test_leer_info_video_del_json_incrustado_y_con_respaldo_de_la_descripcion_visible():
    pytest.importorskip("playwright")

    async def ir(html):
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            try:
                navegador = await p.chromium.launch(headless=True)
            except Exception as exc:
                pytest.skip(f"Playwright sin Chromium: {exc}")
            pagina = await navegador.new_page()
            await pagina.set_content(html)
            info = await scraper.leer_info_video(pagina, VIDEO)
            await navegador.close()
            return info

    con_json = f'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">{json.dumps(DATOS)}</script>'
    assert asyncio.run(ir(con_json))["likes"] == 1200
    solo_visible = '<h1 data-e2e="browse-video-desc">  Hola   desde el DOM </h1>'
    assert asyncio.run(ir(solo_visible)) == {"descripcion": "Hola desde el DOM"}
    assert asyncio.run(ir("<p>nada</p>")) == {}


def test_los_datos_de_los_posts_se_guardan_junto_al_csv(tmp_path, monkeypatch):
    monkeypatch.setattr(scraper, "INFO_VIDEOS", {VIDEO: {"descripcion": "hola"}})
    csv = tmp_path / "comentarios_tiktok_20261105_100000.csv"
    scraper.guardar_info_videos(csv)
    assert json.loads((tmp_path / "comentarios_tiktok_20261105_100000_videos.json").read_text(encoding="utf-8")) == {VIDEO: {"descripcion": "hola"}}
    assert pub.leer_info_tiktok(csv) == {VIDEO: {"descripcion": "hola"}}
    assert pub.leer_info_tiktok(tmp_path / "otro.csv") == {} and pub.leer_info_tiktok(None) == {}


def test_la_fila_del_post_usa_la_descripcion_y_las_cifras():
    info = scraper.info_desde_datos_pagina(DATOS, VIDEO)
    filas = pub.construir_filas("tiktok", [f"https://www.tiktok.com/@alcaldeejemplo/video/{VIDEO}"], consultar_tiktok=lambda u: {}, info_tiktok={VIDEO: info})
    fila = filas[0]
    assert fila["texto"] == "Rescatamos el Centro de Popayán #seguridad #popayan con todos" and fila["autor"] == "alcaldeejemplo"
    assert (fila["likes"], fila["comentarios_count"], fila["compartidos"]) == (1200, 85, 40)
    assert fila["fecha"].startswith("2026-") and fila["tipo"] == "reel"


def test_sin_datos_de_la_pagina_queda_el_texto_generico_como_antes():
    filas = pub.construir_filas("tiktok", [f"https://www.tiktok.com/@marca/video/{VIDEO}"], consultar_tiktok=lambda u: {}, info_tiktok={})
    assert filas[0]["texto"] == "Video de TikTok de @marca" and filas[0]["likes"] == 0
