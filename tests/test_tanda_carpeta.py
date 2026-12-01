"""Botón «Abrir carpeta de resultados» de las tandas."""
import pytest

import visual_app
from vantia.tandas import ejecutor


@pytest.fixture
def tandas(monkeypatch, tmp_path):
    monkeypatch.setattr(ejecutor, "TANDAS_DIR", tmp_path / "Tandas")
    abiertas = []
    monkeypatch.setattr(visual_app.os, "startfile", abiertas.append, raising=False)
    return tmp_path / "Tandas", abiertas


def test_abre_la_carpeta_de_la_tanda(monkeypatch, tandas):
    raiz, abiertas = tandas
    monkeypatch.setitem(visual_app.jobs, "t1", {"tanda": {"carpeta": str(raiz / "Tanda 1")}})
    assert visual_app._abrir_carpeta_tanda({"job_id": "t1"}, "")["ok"]
    assert abiertas == [str((raiz / "Tanda 1").resolve())]


def test_no_abre_carpetas_fuera_de_tandas(monkeypatch, tandas, tmp_path):
    monkeypatch.setitem(visual_app.jobs, "t2", {"tanda": {"carpeta": str(tmp_path / "otra")}})
    with pytest.raises(ValueError):
        visual_app._abrir_carpeta_tanda({"job_id": "t2"}, "")
    assert tandas[1] == []
