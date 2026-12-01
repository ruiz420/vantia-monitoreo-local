"""Seguidores de quien comenta (YouTube, TikTok) y su paso al Excel."""
from types import SimpleNamespace

from vantia.config import load_module
from vantia.exporters import map_to_mention_export
from vantia.jobs import SCRAPERS

CLIENTE = {"followers": 999999}


def _fila(seguidores):
    return {"tipo": "comentario", "comment_id": "c1", "autor": "ana", "texto": "hola",
            "fecha": "2026-10-11 10:00:00", "seguidores": seguidores}


def test_excel_usa_los_seguidores_de_quien_comenta():
    fila = map_to_mention_export(_fila("1234"), "youtube", "share", "q", "n", CLIENTE)
    assert fila["Potential Audience"] == 1234 and fila["Estimated Reach"] == 1234


def test_excel_sin_cifra_va_en_cero_y_no_se_reemplaza_por_los_del_cliente():
    fila = map_to_mention_export(_fila("No disponible"), "tiktok", "share", "q", "n", CLIENTE)
    assert fila["Potential Audience"] == 0 and fila["Estimated Reach"] == 0


def test_excel_cero_seguidores_se_respeta():
    fila = map_to_mention_export(_fila("0"), "tiktok", "share", "q", "n", CLIENTE)
    assert fila["Potential Audience"] == 0


def test_excel_sin_columna_de_seguidores_sigue_usando_los_del_cliente():
    fila = map_to_mention_export({"tipo": "post", "texto": "x"}, "youtube", "post", "q", "n", CLIENTE)
    assert fila["Potential Audience"] == 999999


class _YouTubeFalso:
    def __init__(self):
        self.pedidos = []

    def channels(self):
        return self

    def list(self, part, id, maxResults):
        self.pedidos.append(id.split(","))
        items = [{"id": c, "statistics": {"subscriberCount": "7"}} for c in id.split(",") if c != "oculto"]
        items += [{"id": "oculto", "statistics": {"hiddenSubscriberCount": True}}] if "oculto" in id else []
        return SimpleNamespace(execute=lambda: {"items": items})


def test_youtube_pide_seguidores_en_lotes_de_50():
    yt = load_module("yt_seguidores", SCRAPERS["youtube"]["path"])
    falso = _YouTubeFalso()
    filas = [{"canal_autor": f"UC{i}"} for i in range(120)] + [{"canal_autor": "oculto"}, {"canal_autor": ""}]
    yt.agregar_seguidores(falso, filas)
    assert [len(p) for p in falso.pedidos] == [50, 50, 21]
    assert filas[0]["seguidores"] == 7
    assert filas[-2]["seguidores"] == yt.NO_DISPONIBLE and filas[-1]["seguidores"] == yt.NO_DISPONIBLE
    assert "canal_autor" not in filas[0]


def test_tiktok_lee_los_seguidores_del_perfil_correcto():
    tt = load_module("tt_seguidores", SCRAPERS["tiktok"]["path"])
    html = '"uniqueId":"otro","followerCount":5 ... "uniqueId":"ana","stats":{"followerCount":321}'
    sesion = SimpleNamespace(get=lambda *a, **k: SimpleNamespace(text=html))
    assert tt.seguidores_de_perfil("ana", sesion) == 321
    assert tt.seguidores_de_perfil("nadie", sesion) == tt.NO_DISPONIBLE


def test_tiktok_fecha_del_comentario_en_hora_de_colombia():
    tt = load_module("tt_fecha", SCRAPERS["tiktok"]["path"])
    fila = tt.parsear_comentario({"cid": "1", "create_time": 1760198400, "text": "hola"}, "9")
    assert fila["fecha"] == "2025-10-11 11:00:00"  # 16:00 UTC


def test_tiktok_recuerda_seguidores_por_7_dias(tmp_path):
    from datetime import date, timedelta

    tt = load_module("tt_memoria", SCRAPERS["tiktok"]["path"])
    tt.CARPETA_SESION = tmp_path / "TikTok"
    viejo = (date.today() - timedelta(days=8)).isoformat()
    tt.guardar_memoria_seguidores({"ana": [10, date.today().isoformat()], "beto": [5, viejo]})
    assert tt.leer_memoria_seguidores() == {"ana": [10, date.today().isoformat()]}
    assert (tmp_path / "tiktok_seguidores.json").exists()
