"""Modelo de clientes de Vantia 2.0: prioridad, redes por cliente y plan de la tanda."""
import json

import pytest

from vantia import config


@pytest.fixture
def perfiles_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config, "PROFILES_PATH", tmp_path / "perfiles_configurados.json")
    return tmp_path / "perfiles_configurados.json"


def _base(**extra):
    datos = {"id": "acme", "name": "Acme", "instagram": {"username": "acme_ig"}, "facebook": {"username": "acme_fb"}}
    datos.update(extra)
    return datos


def test_cliente_viejo_sigue_valido_con_valores_por_defecto(perfiles_tmp):
    perfil = config.upsert_profile(_base())
    assert perfil["prioridad"] == 6
    assert perfil["redes_monitoreadas"] == []
    assert perfil["instagram"]["username"] == "acme_ig"


def test_guarda_prioridad_y_redes_y_las_acota(perfiles_tmp):
    perfil = config.upsert_profile(_base(
        prioridad="2",
        redes_monitoreadas=["YouTube", "tiktok", "twitter", "youtube"],
        youtube={"username": "@acmeoficial", "language": "es"},
    ))
    assert perfil["prioridad"] == 2
    assert perfil["redes_monitoreadas"] == ["youtube", "tiktok"]
    assert perfil["youtube"]["username"] == "acmeoficial"
    assert config.normalize_prioridad(0) == 1 and config.normalize_prioridad(99) == 6
    assert config.normalize_prioridad("x") == 6


def test_editar_con_la_pantalla_anterior_no_borra_los_campos_nuevos(perfiles_tmp):
    config.upsert_profile(_base(prioridad=1, redes_monitoreadas=["linkedin"], linkedin={"username": "acme-co"}))
    # La pantalla anterior solo envía instagram/facebook:
    perfil = config.upsert_profile(_base(name="Acme SA"))
    assert perfil["name"] == "Acme SA"
    assert perfil["prioridad"] == 1
    assert perfil["redes_monitoreadas"] == ["linkedin"]
    assert perfil["linkedin"]["username"] == "acme-co"
    guardado = json.loads(perfiles_tmp.read_text(encoding="utf-8"))["profiles"]["acme"]
    assert guardado["prioridad"] == 1


def test_sigue_exigiendo_instagram_o_facebook(perfiles_tmp):
    with pytest.raises(ValueError):
        config.upsert_profile({"id": "solo_yt", "name": "X", "youtube": {"username": "x"}})


def test_cada_cliente_pertenece_a_una_sola_tanda(perfiles_tmp):
    assert config.upsert_profile(_base())["tanda"] == ""
    assert config.upsert_profile(_base(tanda="  Tanda   1 "))["tanda"] == "Tanda 1"
    # Editar sin enviar la tanda (pantalla anterior) la conserva.
    assert config.upsert_profile(_base())["tanda"] == "Tanda 1"
    # Pasarlo a otra tanda lo saca de la anterior: es un solo campo.
    assert config.upsert_profile(_base(tanda="Tanda 2"))["tanda"] == "Tanda 2"
    guardado = json.loads(perfiles_tmp.read_text(encoding="utf-8"))["profiles"]["acme"]
    assert guardado["tanda"] == "Tanda 2"
    # Vacío = sin tanda.
    assert config.upsert_profile(_base(tanda=""))["tanda"] == ""
