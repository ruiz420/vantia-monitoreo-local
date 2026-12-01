"""Varias cuentas de una red en un solo campo del editor (usuarios o URL, separados por coma)."""
import pytest

import vantia.config as c
from vantia.tandas import ejecutor


def test_separar_cuentas_por_coma_lineas_y_urls_con_espacios():
    assert c.separar_cuentas("alcaldiapopayan, @alcaldeejemplo ; https://www.instagram.com/x/") == [
        "alcaldiapopayan", "@alcaldeejemplo", "https://www.instagram.com/x/"]
    assert c.separar_cuentas("https://a.com/1 https://a.com/2\nhttps://a.com/3") == [
        "https://a.com/1", "https://a.com/2", "https://a.com/3"]
    # Un texto con espacios que es UNA sola cuenta no se parte; repetidas y vacías se quitan.
    assert c.separar_cuentas("Banco Aliado (@bancoaliado) • Instagram, , N/A, x, x") == [
        "Banco Aliado (@bancoaliado) • Instagram", "x"]


@pytest.fixture
def perfiles(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "PROFILES_PATH", tmp_path / "perfiles.json")
    c.save_profiles({"profiles": {"acme": {
        "id": "acme", "name": "Acme",
        "instagram": {"username": "acme", "consultas": {"acme_dos": {"query_id": "77", "query_name": "Propia"}}},
        "facebook": {"username": "AcmeCo"},
        "cuentas": {"instagram": ["acme", "acme_dos"], "facebook": ["AcmeCo"]}}}})
    return c


def test_guardar_varias_cuentas_desde_el_editor(perfiles):
    p = perfiles.upsert_profile({
        "id": "acme", "name": "Acme", "instagram": {"username": "lo que sea"}, "facebook": {"username": "AcmeCo"},
        "cuentas_texto": {"instagram": "https://www.instagram.com/acme_nueva/, acme_dos",
                          "facebook": "AcmeCo", "tiktok": "@acme, https://www.tiktok.com/@acme_dos"}})
    assert p["cuentas"]["instagram"] == ["https://www.instagram.com/acme_nueva/", "acme_dos"]
    assert p["instagram"]["username"] == "acme_nueva"          # la primera es la principal
    assert p["cuentas"]["tiktok"] == ["@acme", "https://www.tiktok.com/@acme_dos"]
    assert p["tiktok"]["username"] == "acme"
    # La consulta propia de una cuenta no se pierde al guardar desde el editor.
    assert p["instagram"]["consultas"]["acme_dos"]["query_id"] == "77"


def test_quitar_todas_las_cuentas_de_una_red(perfiles):
    p = perfiles.upsert_profile({"id": "acme", "name": "Acme", "instagram": {}, "facebook": {"username": "AcmeCo"},
                                 "cuentas_texto": {"instagram": "", "facebook": "AcmeCo"}})
    assert "instagram" not in p["cuentas"] and p["instagram"]["username"] == ""


def test_editor_viejo_sin_campo_de_cuentas_las_conserva(perfiles):
    p = perfiles.upsert_profile({"id": "acme", "name": "Acme", "instagram": {"username": "acme"}, "facebook": {"username": "AcmeCo"}})
    assert p["cuentas"]["instagram"] == ["acme", "acme_dos"]


def test_tanda_usa_el_usuario_si_el_cliente_no_tiene_lista_de_cuentas(monkeypatch, tmp_path):
    sesion = tmp_path / "s.json"
    sesion.write_text("{}")
    monkeypatch.setattr(ejecutor, "INSTAGRAM_SESSION_PATH", sesion)
    perfil = {"x": {"id": "x", "name": "X", "instagram": {"username": "solo_ig"}, "tiktok": {"username": "solo_tt"}}}
    pasos = ejecutor.construir_pasos({"clientes": [{"profile_id": "x", "redes": ["instagram", "tiktok"]}]}, perfil, {})
    assert [(p["red"], p["usuario"]) for p in pasos] == [("instagram", "solo_ig"), ("tiktok", "solo_tt")]


def test_consulta_de_otras_redes_se_guarda_y_se_puede_borrar(perfiles):
    base = {"id": "acme", "name": "Acme", "instagram": {"username": "acme"}, "facebook": {"username": "AcmeCo"}}
    p = perfiles.upsert_profile({**base, "tiktok": {"username": "acme", "query_id": "555", "query_name": "(SM) Acme TikTok"}})
    assert (p["tiktok"]["query_id"], p["tiktok"]["query_name"]) == ("555", "(SM) Acme TikTok")
    p = perfiles.upsert_profile({**base, "tiktok": {"username": "acme", "query_id": "", "query_name": ""}})
    assert p["tiktok"]["query_id"] == "" and p["tiktok"]["username"] == "acme"
