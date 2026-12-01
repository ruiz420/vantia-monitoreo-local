"""Seguidores de comentaristas: lectura en paralelo, «todas» (tope 0), completar un Excel ya descargado, audiencia de los
posts con los seguidores de la cuenta y nunca celdas vacías. Datos falsos; sin navegador ni red."""
import asyncio
import csv
import sys
import types

import pytest
from openpyxl import Workbook, load_workbook

from vantia import jobs
from vantia import seguidores_publicos as sp
from vantia.exporters import map_to_mention_export


@pytest.fixture(autouse=True)
def memoria_temporal(tmp_path, monkeypatch):
    monkeypatch.setattr(sp, "_ruta_memoria", lambda: tmp_path / "memoria.json")


# ---------------------------------------------------------------- lectura en paralelo con regla de parada común
class _Pagina:
    async def wait_for_timeout(self, ms):
        await asyncio.sleep(0)


def _playwright_falso(monkeypatch, paginas):
    class Contexto:
        async def new_page(self):
            paginas.append(_Pagina())
            return paginas[-1]

    class Navegador:
        async def new_context(self, **k):
            return Contexto()

        async def close(self):
            pass

    class Chromium:
        async def launch(self, **k):
            return Navegador()

    class PW:
        chromium = Chromium()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

    monkeypatch.setitem(sys.modules, "playwright.async_api", types.SimpleNamespace(async_playwright=lambda: PW()))
    monkeypatch.setattr(sp.asyncio, "sleep", _sleep_real_cero)


_SLEEP = asyncio.sleep


async def _sleep_real_cero(*_):
    await _SLEEP(0)


def test_lee_con_tres_pestanas(monkeypatch):
    paginas = []
    _playwright_falso(monkeypatch, paginas)
    vistos = []

    async def leer(pagina, red, url):
        vistos.append((id(pagina), url))
        await _SLEEP(0)
        return 100, False
    monkeypatch.setattr(sp, "_leer_perfil", leer)
    urls = [f"https://www.instagram.com/u{i}/" for i in range(30)]
    leidos, detenido = asyncio.run(sp._leer_varios("instagram", urls, lambda m: None))
    assert len(paginas) == 3 and len({p for p, _ in vistos}) == 3          # las tres pestañas trabajaron
    assert sorted(leidos) == sorted(urls) and not detenido


def test_si_instagram_bloquea_se_detienen_todas_las_pestanas(monkeypatch):
    _playwright_falso(monkeypatch, [])
    monkeypatch.setattr(sp, "_leer_perfil", lambda pagina, red, url: _login())
    urls = [f"https://www.instagram.com/u{i}/" for i in range(40)]
    leidos, detenido = asyncio.run(sp._leer_varios("instagram", urls, lambda m: None))
    assert detenido and leidos == {}                                      # un login no cuenta como perfil leído


async def _login():
    await _SLEEP(0)
    return None, True


def _csv_comentarios(ruta, filas):
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["comment_url", "usuario", "perfil_url", "texto"])
        w.writeheader()
        w.writerows(filas)


def test_tope_cero_lee_todas_las_cuentas(tmp_path):
    ruta = tmp_path / "c.csv"
    _csv_comentarios(ruta, [{"comment_url": f"https://www.instagram.com/p/X/#c_{i}", "usuario": f"u{i}"} for i in range(200)])
    pedidos = []
    sp.enriquecer_csv(ruta, "instagram", tope=0, log=lambda m: None, lector=lambda red, urls, log: (pedidos.extend(urls) or {u: 5 for u in urls}, False))
    assert len(pedidos) == 200
    pedidos.clear()
    ruta2 = tmp_path / "c2.csv"
    _csv_comentarios(ruta2, [{"comment_url": f"https://www.instagram.com/p/Y/#c_{i}", "usuario": f"v{i}"} for i in range(200)])
    sp.enriquecer_csv(ruta2, "instagram", tope=150, log=lambda m: None, lector=lambda red, urls, log: (pedidos.extend(urls) or {u: 5 for u in urls}, False))
    assert len(pedidos) == 150


# ---------------------------------------------------------------- completar un Excel ya descargado
CAB = ["Url", "Thread Entry Type", "Page Type", "Author", "Potential Audience", "Estimated Reach", "Instagram Followers"]


def _excel(ruta, filas):
    wb = Workbook()
    ws = wb.active
    for r in range(1, 9):
        ws.cell(r, 1, f"cabecera {r}")
    for c, nombre in enumerate(CAB, 1):
        ws.cell(9, c, nombre)
    for r, fila in enumerate(filas, 10):
        for c, valor in enumerate(fila, 1):
            ws.cell(r, c, valor)
    wb.save(ruta)


def test_completa_todos_los_comentaristas_y_los_autores_de_posts(tmp_path):
    carpeta = tmp_path / "Comentarios" / "Instagram"
    carpeta.mkdir(parents=True)
    _csv_comentarios(carpeta / "comentarios_instagram_1.csv", [
        {"comment_url": "https://www.instagram.com/p/A/#c_1", "usuario": "carlos"},
        {"comment_url": "https://www.instagram.com/p/A/#c_2", "usuario": "privada"},
        {"comment_url": "https://www.instagram.com/p/A/#c_3", "usuario": "carlos"},
    ])
    excel = tmp_path / "posts_y_comentarios_cliente.xlsx"
    _excel(excel, [
        ["https://www.instagram.com/p/A/", "post", "instagram", "cliente_oficial", None, None, None],
        ["https://www.instagram.com/p/A/#c_1", "share", "instagram", "Carlos Pérez", 0, 0, 0],
        ["https://www.instagram.com/p/A/#c_2", "share", "instagram", "Ana", 0, 0, 0],
        ["https://www.instagram.com/p/A/#c_3", "share", "instagram", "Carlos Pérez", 0, 0, 0],
    ])
    cifras = {"https://www.instagram.com/carlos/": 2485, "https://www.instagram.com/privada/": None,
              "https://www.instagram.com/cliente_oficial/": 95000}
    pedidos = []
    salida = sp.completar_excel(excel, log=lambda m: None, carpetas_csv=[carpeta],
                                lector=lambda red, urls, log: (pedidos.extend(urls) or {u: cifras[u] for u in urls}, False))
    assert salida.name == "posts_y_comentarios_cliente - seguidores completos.xlsx"
    assert sorted(pedidos) == sorted(cifras)                                     # cada perfil una sola vez
    ws = load_workbook(salida).active
    filas = [[ws.cell(r, c).value for c in range(1, 8)] for r in range(10, 14)]
    assert filas[0][4:] == [95000, 95000, 95000]                                # el post: seguidores de la cuenta
    assert filas[1][4:] == [2485, 2485, 2485] and filas[3][4:] == [2485, 2485, 2485]
    assert filas[2][4:] == [0, 0, 0]                                             # sin cifra pública: 0
    assert load_workbook(excel).active.cell(11, 5).value == 0                   # el original no se toca
    pedidos.clear()
    sp.completar_excel(excel, log=lambda m: None, carpetas_csv=[carpeta], lector=lambda red, urls, log: (pedidos.extend(urls) or {}, False))
    assert pedidos == []                                                         # la segunda vez todo sale de la memoria


def test_sin_el_csv_original_lo_explica(tmp_path):
    excel = tmp_path / "x.xlsx"
    _excel(excel, [["https://www.instagram.com/p/A/#c_1", "share", "instagram", "Carlos", 0, 0, 0]])
    with pytest.raises(ValueError, match="CSV"):
        sp.completar_excel(excel, log=lambda m: None, carpetas_csv=[tmp_path / "vacia"], lector=lambda *a: ({}, False))


def test_excel_de_otra_red_no_aplica(tmp_path):
    excel = tmp_path / "x.xlsx"
    _excel(excel, [["https://youtube.com/watch?v=1", "share", "youtube", "Ana", 0, 0, 0]])
    with pytest.raises(ValueError, match="Instagram, Facebook o TikTok"):
        sp.completar_excel(excel, log=lambda m: None, lector=lambda *a: ({}, False))


# ---------------------------------------------------------------- audiencia de los posts
def test_posts_usan_los_seguidores_leidos_de_la_cuenta_si_el_cliente_no_los_tiene(monkeypatch):
    pedidos = []
    monkeypatch.setattr(sp, "seguidores_de_perfil", lambda red, usuario, log=None: pedidos.append(usuario) or 1_250_000)
    meta = jobs.con_seguidores_de_la_cuenta({"username": "cerveceria_andina"}, "instagram_posts", {}, {"followers": 0}, {})
    assert meta["followers"] == 1_250_000 and pedidos == ["cerveceria_andina"]
    assert jobs.con_seguidores_de_la_cuenta({"username": "x"}, "instagram_posts", {}, {"followers": 500}, {})["followers"] == 500
    assert jobs.con_seguidores_de_la_cuenta({"username": "x"}, "instagram_comments", {}, {"followers": 0}, {})["followers"] == 0
    apagado = {"automation": {"seguidores_comentaristas": False}}
    assert jobs.con_seguidores_de_la_cuenta({"username": "x"}, "instagram_posts", {}, {"followers": 0}, apagado)["followers"] == 0
    assert pedidos == ["cerveceria_andina"]


def test_sin_dato_de_audiencia_va_cero_y_no_vacio():
    fila = map_to_mention_export({"url": "https://www.instagram.com/p/A/", "texto": "hola", "usuario": "cliente"},
                                 "instagram_posts", "post", "1", "Consulta", {"followers": 0})
    assert fila["Potential Audience"] == 0 and fila["Estimated Reach"] == 0


def test_la_app_tiene_el_boton_y_la_ruta():
    import visual_app

    assert "/api/completar_seguidores" in visual_app.RUTAS_POST
    js = (visual_app.WEB_STATIC_DIR / "app.js").read_text(encoding="utf-8")
    assert "data-completar" in js and "puedeCompletarSeguidores" in js


# ---------------------------------------------------------------- Facebook
def test_facebook_completar_no_se_detiene_por_perfiles_sin_cifra(monkeypatch):
    _playwright_falso(monkeypatch, [])

    async def sin_cifra(pagina, red, url):
        await _SLEEP(0)
        return None, False
    monkeypatch.setattr(sp, "_leer_perfil", sin_cifra)
    urls = [f"https://www.facebook.com/persona{i}" for i in range(30)]
    leidos, detenido = asyncio.run(sp._leer_varios("facebook", urls, lambda m: None, parar_sin_cifra=False))
    assert len(leidos) == 30 and not detenido                                    # intenta con todos
    leidos, detenido = asyncio.run(sp._leer_varios("facebook", urls, lambda m: None))
    assert detenido and len(leidos) < 30                                         # en una captura sí corta


def test_facebook_posts_toman_los_seguidores_de_su_pagina(tmp_path):
    carpeta = tmp_path / "Comentarios" / "Facebook"
    carpeta.mkdir(parents=True)
    _csv_comentarios(carpeta / "comentarios_fb_1.csv", [
        {"comment_url": "https://www.facebook.com/reel/1/?comment_ref=a", "perfil_url": "https://www.facebook.com/ana.p?comment_id=9"},
    ])
    excel = tmp_path / "posts_y_comentarios_amigosCLIENTE.xlsx"
    _excel(excel, [
        ["https://www.facebook.com/amigosCLIENTE/posts/pfbid01", "post", "facebook", "Cliente", None, None, None],
        ["https://www.facebook.com/reel/1/", "post", "facebook", "Cliente", None, None, None],
        ["https://www.facebook.com/reel/1/?comment_ref=a", "share", "facebook", "Ana P", 0, 0, 0],
    ])
    cifras = {"https://www.facebook.com/amigosCLIENTE": 302000, "https://www.facebook.com/ana.p": 567}
    salida = sp.completar_excel(excel, log=lambda m: None, carpetas_csv=[carpeta],
                                lector=lambda red, urls, log: ({u: cifras[u] for u in urls}, False))
    ws = load_workbook(salida).active
    assert [ws.cell(r, 5).value for r in (10, 11, 12)] == [302000, 302000, 567]   # el reel usa la página del mismo autor


def test_facebook_pagina_vacia_es_bloqueo_y_no_se_guarda():
    class Pagina:
        url = "https://www.facebook.com/amigosCLIENTE"

        async def goto(self, *a, **k):
            return types.SimpleNamespace(status=200)

        async def wait_for_timeout(self, ms):
            pass

        async def evaluate(self, js):
            return ""                                   # sin og:description: Facebook entregó la página recortada

        def locator(self, sel):
            return types.SimpleNamespace(inner_text=lambda timeout=0: _texto(""))
    assert asyncio.run(sp._leer_perfil(Pagina(), "facebook", Pagina.url)) == (None, True)


async def _texto(t):
    return t
