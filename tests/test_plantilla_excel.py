"""Plantilla configurable del Excel (para que otra empresa defina su formato) y seguidores de TikTok sin sesión."""
import asyncio
import csv
import json
import types

import pytest
from openpyxl import load_workbook

from vantia import plantilla_excel as pe
from vantia import seguidores_publicos as sp

CAMPOS = ["Date", "Title", "Full Text", "Url", "Page Type", "Author", "Thread Entry Type", "Potential Audience", "Sentiment", "Resource Id"]


@pytest.fixture(autouse=True)
def carpeta(tmp_path, monkeypatch):
    monkeypatch.setattr(pe, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(pe, "campos_disponibles", lambda: CAMPOS)
    monkeypatch.setattr(sp, "_ruta_memoria", lambda: tmp_path / "memoria.json")
    return tmp_path


def test_sin_plantilla_no_hay_copia(tmp_path):
    assert pe.cargar() is None
    assert pe.escribir_copia(tmp_path / "x.xlsx", [], {}) is None


def test_validacion_con_mensajes_claros():
    with pytest.raises(ValueError, match="columnas"):
        pe.validar({"columnas": []}, CAMPOS)
    with pytest.raises(ValueError, match="no existe"):
        pe.validar({"columnas": [{"titulo": "X", "campo": "Inventado"}]}, CAMPOS)
    with pytest.raises(ValueError, match="no ambos"):
        pe.validar({"columnas": [{"titulo": "X", "campo": "Date", "valor": "1"}]}, CAMPOS)
    with pytest.raises(ValueError, match="repetida"):
        pe.validar({"columnas": [{"titulo": "X", "campo": "Date"}, {"titulo": "x", "valor": "1"}]}, CAMPOS)
    with pytest.raises(ValueError, match="debajo del encabezado"):
        pe.validar({"encabezado": [["a", ""], ["b", ""]], "fila_columnas": 2, "columnas": [{"titulo": "X", "valor": "1"}]}, CAMPOS)
    assert pe.validar(pe.ejemplo(), CAMPOS + ["Publication Name", "Likes"])["nombre"] == "Mi empresa"


def test_copia_con_el_formato_de_la_empresa(tmp_path):
    pe.guardar({
        "nombre": "Agencia XYZ", "hoja": "Menciones",
        "encabezado": [["Reporte", ""], ["Consulta", "{query_name}"], ["Registros", "{total}"]],
        "fila_columnas": 5, "numerar_filas": True, "formato_fecha": "%d/%m/%Y",
        "columnas": [{"titulo": "Fecha", "campo": "Date"}, {"titulo": "Red", "campo": "Page Type", "valores": {"news": "Prensa"}},
                     {"titulo": "Texto", "campo": "Full Text"}, {"titulo": "Fuente", "valor": "Vantia"}],
    })
    filas = [{"Date": "2026-11-25 09:38:51", "Page Type": "news", "Full Text": "Nota completa"},
             {"Date": "2026-11-26 10:00:00", "Page Type": "instagram", "Full Text": "Comentario"}]
    destino = pe.escribir_copia(tmp_path / "menciones_web_1.xlsx", filas, {"query_name": "(SM) Institucional"})
    assert destino.name == "menciones_web_1 - Agencia XYZ.xlsx"
    ws = load_workbook(destino).active
    assert ws.title == "Menciones" and ws["B2"].value == "(SM) Institucional" and ws["B3"].value == 2
    assert [c.value for c in ws[5]] == ["#", "Fecha", "Red", "Texto", "Fuente"]
    assert [c.value for c in ws[6]] == [1, "25/11/2026", "Prensa", "Nota completa", "Vantia"]
    assert [c.value for c in ws[7]][2] == "instagram"


def test_plantilla_con_error_no_tumba_nada(tmp_path, capsys):
    (tmp_path / pe.ARCHIVO).write_text(json.dumps({"columnas": [{"titulo": "X", "campo": "Inventado"}]}), encoding="utf-8")
    assert pe.cargar() is None and "formato estándar" in capsys.readouterr().out


def test_la_app_tiene_la_seccion_y_la_ruta():
    import visual_app

    assert "/api/plantilla_excel" in visual_app.RUTAS_POST
    html = (visual_app.WEB_STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert 'id="plantillaJson"' in html and "Plantilla del Excel" in html


# ---------------------------------------------------------------- TikTok
def test_perfil_de_tiktok():
    assert sp.url_de_perfil("tiktok", {"usuario": "orozco3235"}) == "https://www.tiktok.com/@orozco3235"
    assert sp.url_de_perfil("tiktok", {"perfil_url": "https://www.tiktok.com/@elsamaria109"}) == "https://www.tiktok.com/@elsamaria109"
    assert sp.url_de_perfil("tiktok", {}) == ""


class _PaginaTikTok:
    def __init__(self, html_text, url="https://www.tiktok.com/@ana"):
        self._html, self.url = html_text, url

    async def goto(self, *a, **k):
        return types.SimpleNamespace(status=200)

    async def wait_for_timeout(self, ms):
        pass

    async def content(self):
        return self._html


def test_cifra_exacta_de_tiktok_y_bloqueo():
    html = '{"uniqueId":"otra","followerCount":999} ... {"uniqueId":"ana","followerCount":130}' + " " * 30000
    assert asyncio.run(sp._leer_perfil(_PaginaTikTok(html), "tiktok", "https://www.tiktok.com/@ana")) == (130, False)
    assert asyncio.run(sp._leer_perfil(_PaginaTikTok("<html>verify</html>"), "tiktok", "https://www.tiktok.com/@ana")) == (None, True)


def test_tiktok_conserva_lo_que_ya_trajo_el_scraper(tmp_path):
    ruta = tmp_path / "c.csv"
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["comment_url", "usuario", "seguidores"])
        w.writeheader()
        w.writerows([{"comment_url": "u1", "usuario": "ana", "seguidores": "63"},
                     {"comment_url": "u2", "usuario": "luis", "seguidores": "No disponible"}])
    pedidos = []
    sp.enriquecer_csv(ruta, "tiktok", tope=0, log=lambda m: None,
                      lector=lambda red, urls, log: (pedidos.extend(urls) or {u: 41 for u in urls}, False))
    assert pedidos == ["https://www.tiktok.com/@luis"]                      # «ana» ya tenía cifra: no se vuelve a pedir
    filas = list(csv.DictReader(open(ruta, encoding="utf-8-sig")))
    assert [f["seguidores"] for f in filas] == ["63", "41"]
