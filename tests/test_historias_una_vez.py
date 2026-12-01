"""Tanda automática: historias capturadas una sola vez y copiadas a la cuenta pareja."""
import pytest

from vantia.stories.duplication import meta_de_cuenta_destino
from vantia.tandas import ejecutor

PERFIL = {"c1": {"id": "c1", "name": "Acme", "cuentas": {
    "instagram": ["https://www.instagram.com/acme_co/", "https://www.instagram.com/solo_ig/", "https://www.instagram.com/fico.g/"],
    "facebook": ["https://www.facebook.com/AcmeCo", "https://www.facebook.com/FicoG", "https://www.facebook.com/SoloFacebook"]}}}


@pytest.fixture
def con_sesiones(monkeypatch, tmp_path):
    sesion = tmp_path / "state.json"
    sesion.write_text("{}")
    monkeypatch.setattr(ejecutor, "INSTAGRAM_SESSION_PATH", sesion)
    monkeypatch.setattr(ejecutor, "FACEBOOK_SESSION_PATH", sesion)


def _historias(payload_extra=None):
    payload = {"clientes": [{"profile_id": "c1", "redes": ["instagram", "facebook"]}], **(payload_extra or {})}
    pasos = ejecutor.construir_pasos(payload, perfiles=PERFIL, config={})
    return [(p["red"], p["usuario"], p["duplicar"], p["usuario_duplicado"]) for p in pasos]


def test_por_defecto_captura_instagram_y_copia_a_la_cuenta_pareja_de_facebook(con_sesiones):
    assert _historias() == [
        ("instagram", "acme_co", "facebook", "AcmeCo"),
        ("instagram", "solo_ig", "", ""),
        ("instagram", "fico.g", "facebook", "FicoG"),
        ("facebook", "SoloFacebook", "", ""),
    ]


def test_desde_facebook(con_sesiones):
    assert _historias({"historias_desde": "facebook"}) == [
        ("instagram", "solo_ig", "", ""),
        ("facebook", "AcmeCo", "instagram", "acme_co"),
        ("facebook", "FicoG", "instagram", "fico.g"),
        ("facebook", "SoloFacebook", "", ""),
    ]


def test_ambas_captura_todo(con_sesiones):
    assert len(_historias({"historias_desde": "ambas"})) == 6


def test_sin_sesion_en_la_red_principal_no_se_deja_de_capturar_la_otra(monkeypatch, tmp_path):
    monkeypatch.setattr(ejecutor, "INSTAGRAM_SESSION_PATH", tmp_path / "no_existe.json")
    sesion = tmp_path / "fb.json"
    sesion.write_text("{}")
    monkeypatch.setattr(ejecutor, "FACEBOOK_SESSION_PATH", sesion)
    facebook = [h for h in _historias() if h[0] == "facebook"]
    assert [h[1] for h in facebook] == ["AcmeCo", "FicoG", "SoloFacebook"]


def test_si_falla_la_red_principal_captura_la_pareja():
    paso = {"cliente_id": "c1", "usuario": "acme_co", "red": "instagram", "tipo": "historias",
            "duplicar": "facebook", "usuario_duplicado": "AcmeCo"}
    pedidos = []

    def scrape(datos, export=True):
        pedidos.append(datos)
        if datos["platform"] == "instagram_stories":
            raise RuntimeError("sesión vencida")
        return "resultado.xlsx"

    filas, nota = ejecutor.ejecutar_paso(paso, {}, scrape, lambda p, r: ([{"red": p["red"]}], ""), None)
    assert [d["platform"] for d in pedidos] == ["instagram_stories", "facebook_stories"]
    assert pedidos[1]["username"] == "AcmeCo" and filas == [{"red": "facebook"}]
    assert "sesión vencida" in nota


def test_meta_de_la_cuenta_destino_usa_su_consulta_y_no_hereda_seguidores():
    meta = {"username": "AcmeCo", "followers": 500, "query_id": "1", "query_name": "General",
            "consultas": {"ficog": {"query_id": "2", "query_name": "Fico"}}}
    otra = meta_de_cuenta_destino(meta, "FicoG")
    assert (otra["username"], otra["query_id"], otra["query_name"], otra["followers"]) == ("FicoG", "2", "Fico", 0)
    principal = meta_de_cuenta_destino(meta, "acmeco")
    assert principal["followers"] == 500 and principal["query_id"] == "1"
