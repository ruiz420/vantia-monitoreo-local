"""Seguidores de quien comenta en Instagram/Facebook, leídos sin sesión (vantia/seguidores_publicos.py). Sin navegador ni red."""
import csv
from pathlib import Path

import pytest

from vantia import jobs
from vantia import seguidores_publicos as sp
from vantia.exporters import map_to_mention_export

RAIZ = Path(__file__).resolve().parent.parent
CAMPOS = ["post_url", "comment_id", "autor", "usuario", "perfil_url", "texto", "fecha", "likes", "extraido_en"]


@pytest.fixture(autouse=True)
def memoria_temporal(tmp_path, monkeypatch):
    monkeypatch.setattr(sp, "_ruta_memoria", lambda: tmp_path / "memoria.json")


def _csv(tmp_path, usuarios, red="instagram"):
    ruta = tmp_path / "comentarios.csv"
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        w.writeheader()
        for i, u in enumerate(usuarios):
            perfil = f"https://www.instagram.com/{u}/" if red == "instagram" else f"https://www.facebook.com/{u}"
            w.writerow({"post_url": "https://x/p/1", "comment_id": str(i), "autor": u, "usuario": u if red == "instagram" else "", "perfil_url": perfil if u else "",
                        "texto": "hola", "fecha": "2026-11-10 10:00:00", "likes": "0", "extraido_en": "2026-11-10 10:05:00"})
    return ruta


def _leer(ruta):
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f)
        return list(lector.fieldnames), list(lector)


@pytest.mark.parametrize("texto, esperado", [
    ("1.706", 1706), ("1,706", 1706), ("397", 397), ("12,3 mil", 12300), ("883K", 883000), ("883 mil", 883000), ("1.2M", 1200000),
    ("1,2 M", 1200000), ("2 millones", 2000000), ("501.583", 501583), ("1.234.567", 1234567), ("0", 0), ("hola", None), ("", None),
])
def test_cifras_en_espanol_y_en_ingles(texto, esperado):
    assert sp.a_numero(texto) == esperado


def test_extrae_los_seguidores_y_prefiere_la_cifra_exacta():
    assert sp.extraer_seguidores("883 mil seguidores · 120 seguidos", "883,954 seguidores, 120 seguidos, 4.000 publicaciones") == 883954
    assert sp.extraer_seguidores("Posse\n1.706 seguidores\n1.203 seguidos") == 1706
    assert sp.extraer_seguidores("12.3K followers") == 12300
    assert sp.extraer_seguidores("Inicia sesión para ver este perfil") is None


def test_url_del_perfil_por_red():
    assert sp.url_de_perfil("instagram", {"usuario": "@ana.perez_1"}) == "https://www.instagram.com/ana.perez_1/"
    assert sp.url_de_perfil("instagram", {"usuario": "", "perfil_url": "https://www.instagram.com/luis9/?hl=es"}) == "https://www.instagram.com/luis9/"
    assert sp.url_de_perfil("instagram", {"usuario": "", "perfil_url": ""}) == ""
    assert sp.url_de_perfil("facebook", {"perfil_url": "https://www.facebook.com/profile.php?id=100"}) == "https://www.facebook.com/profile.php?id=100"
    assert sp.url_de_perfil("facebook", {"perfil_url": "https://otro.sitio/x"}) == ""
    assert sp.url_de_perfil("facebook", {"perfil_url": "https://www.facebook.com/juan.perez?comment_id=Y29tbW"}) == "https://www.facebook.com/juan.perez"
    assert sp.url_de_perfil("facebook", {"perfil_url": "https://www.facebook.com/profile.php?id=100&comment_id=Y29t"}) == "https://www.facebook.com/profile.php?id=100"


def test_agrega_la_columna_con_cifra_no_disponible_o_vacio(tmp_path):
    ruta = _csv(tmp_path, ["ana", "luis", "ana", "privado", ""])
    pedidos = []

    def lector(red, urls, log):
        pedidos.extend(urls)
        return {"https://www.instagram.com/ana/": 1500, "https://www.instagram.com/luis/": 20, "https://www.instagram.com/privado/": None}, False

    resumen = sp.enriquecer_csv(ruta, "instagram", log=lambda *_: None, lector=lector)
    campos, filas = _leer(ruta)
    assert campos.index("seguidores") == campos.index("extraido_en") - 1
    assert [f["seguidores"] for f in filas] == ["1500", "20", "1500", sp.NO_DISPONIBLE, sp.NO_DISPONIBLE]
    assert len(pedidos) == 3                                   # «ana» comenta dos veces: su perfil se visita una sola
    assert (resumen["perfiles"], resumen["leidos"], resumen["no_disponibles"], resumen["sin_visitar"]) == (3, 2, 1, 0)


def test_respeta_el_tope_y_deja_vacio_lo_no_visitado(tmp_path):
    ruta = _csv(tmp_path, ["a1", "a2", "a3", "a4"])
    resumen = sp.enriquecer_csv(ruta, "instagram", tope=2, log=lambda *_: None, lector=lambda red, urls, log: ({u: 7 for u in urls}, False))
    assert [f["seguidores"] for f in _leer(ruta)[1]] == ["7", "7", sp.NO_DISPONIBLE, sp.NO_DISPONIBLE]
    assert resumen["sin_visitar"] == 2


def test_si_la_red_bloquea_avisa_y_no_inventa_cifras(tmp_path):
    ruta = _csv(tmp_path, ["a1", "a2", "a3"])
    avisos = []
    resumen = sp.enriquecer_csv(ruta, "instagram", log=avisos.append, lector=lambda red, urls, log: ({urls[0]: 9}, True))
    assert [f["seguidores"] for f in _leer(ruta)[1]] == ["9", sp.NO_DISPONIBLE, sp.NO_DISPONIBLE]
    assert resumen["detenido"] == 1 and any("dejó de mostrar perfiles" in a for a in avisos)


def test_los_ya_leidos_se_recuerdan_y_no_se_vuelven_a_visitar(tmp_path):
    ruta = _csv(tmp_path, ["ana", "luis"])
    sp.enriquecer_csv(ruta, "instagram", log=lambda *_: None, lector=lambda red, urls, log: ({u: 5 for u in urls}, False))
    ruta2 = _csv(tmp_path, ["ana", "nuevo"])
    pedidos = []

    def lector(red, urls, log):
        pedidos.extend(urls)
        return {u: 8 for u in urls}, False

    resumen = sp.enriquecer_csv(ruta2, "instagram", log=lambda *_: None, lector=lector)
    assert pedidos == ["https://www.instagram.com/nuevo/"]
    assert [f["seguidores"] for f in _leer(ruta2)[1]] == ["5", "8"] and resumen["de_memoria"] == 1


def test_facebook_usa_el_enlace_del_perfil(tmp_path):
    ruta = _csv(tmp_path, ["BancoCapital", "juan.perez"], red="facebook")
    sp.enriquecer_csv(ruta, "facebook", log=lambda *_: None,
                      lector=lambda red, urls, log: ({"https://www.facebook.com/BancoCapital": 501583, "https://www.facebook.com/juan.perez": None}, False))
    assert [f["seguidores"] for f in _leer(ruta)[1]] == ["501583", sp.NO_DISPONIBLE]


def test_csv_vacio_no_falla(tmp_path):
    ruta = _csv(tmp_path, [])
    assert sp.enriquecer_csv(ruta, "instagram", log=lambda *_: None, lector=lambda *a: pytest.fail("no hay perfiles que visitar"))["perfiles"] == 0


# ---------------------------------------------------------------- enganche en la captura y paso al Excel
def test_se_puede_apagar_y_nunca_hace_fallar_la_captura(tmp_path, monkeypatch):
    ruta = _csv(tmp_path, ["ana"])
    monkeypatch.setattr(sp, "enriquecer_csv", lambda *a, **k: pytest.fail("apagado: no debe leer perfiles"))
    assert jobs.seguidores_de_comentaristas(ruta, "instagram", {"automation": {"seguidores_comentaristas": False}}) == {}

    def revienta(*a, **k):
        raise RuntimeError("sin navegador")
    monkeypatch.setattr(sp, "enriquecer_csv", revienta)
    assert jobs.seguidores_de_comentaristas(ruta, "instagram", {}) == {}            # por defecto encendido; el fallo no se propaga
    assert jobs.seguidores_de_comentaristas(tmp_path / "no_existe.csv", "instagram", {}) == {}


def test_el_tope_configurado_llega_al_lector(tmp_path, monkeypatch):
    ruta = _csv(tmp_path, ["ana"])
    visto = {}
    monkeypatch.setattr(sp, "enriquecer_csv", lambda csv_file, red, tope: visto.update(red=red, tope=tope) or {"perfiles": 1})
    jobs.seguidores_de_comentaristas(ruta, "facebook", {"automation": {"tope_perfiles_seguidores": 40}})
    assert visto == {"red": "facebook", "tope": 40}


def test_el_excel_pone_los_seguidores_del_comentarista_y_no_los_del_cliente():
    cliente = {"followers": 999999}
    fila = {"tipo": "comentario", "comment_id": "c1", "autor": "ana", "usuario": "ana", "texto": "hola", "fecha": "2026-11-10 10:00:00", "seguidores": "1706"}
    excel = map_to_mention_export(fila, "instagram_comments", "share", "q", "n", cliente)
    assert excel["Potential Audience"] == 1706 and excel["Estimated Reach"] == 1706
    sin_cifra = map_to_mention_export({**fila, "seguidores": sp.NO_DISPONIBLE}, "facebook", "share", "q", "n", cliente)
    assert sin_cifra["Potential Audience"] == 0 and sin_cifra["Estimated Reach"] == 0


def test_el_navegador_de_seguidores_nunca_carga_una_sesion():
    codigo = (RAIZ / "vantia" / "seguidores_publicos.py").read_text(encoding="utf-8")
    assert "storage_state=" not in codigo and "launch_persistent_context" not in codigo and "add_cookies" not in codigo


def test_la_pantalla_tiene_el_interruptor_y_el_tope():
    html = (RAIZ / "vantia" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    js = (RAIZ / "vantia" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    for campo in ("cfgSeguidoresComentaristas", "cfgTopeSeguidores"):
        assert f'id="{campo}"' in html and f'$("{campo}")' in js
    assert "seguidores_comentaristas:" in js and "tope_perfiles_seguidores:" in js
