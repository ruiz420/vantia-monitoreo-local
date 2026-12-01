"""Programación de capturas: todas las tandas a una hora del PC, con espera y reconexión entre tandas."""
from datetime import datetime

import pytest

from vantia import jobs as J
from vantia import programacion as pr

PERFILES = [
    {"id": "a", "tanda": "Tanda 2", "cuentas": {"instagram": ["a_ig"], "facebook": ["a_fb"], "linkedin": ["x"]}},
    {"id": "b", "tanda": "Tanda 10", "cuentas": {"tiktok": ["b_tt"]}},
    {"id": "c", "tanda": "Tanda 1", "cuentas": {"youtube": ["c_yt"]}},
    {"id": "d", "tanda": "Tanda 1", "cuentas": {"linkedin": ["solo_li"]}},          # solo LinkedIn: no entra (necesita enlaces)
    {"id": "e", "tanda": "", "cuentas": {"instagram": ["e"]}},
]


@pytest.fixture(autouse=True)
def config_temporal(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(pr, "_perfiles", lambda: PERFILES)
    monkeypatch.setattr(pr, "_no_suspender", lambda activo: None)
    pr._estado["job_id"] = ""
    return tmp_path


def test_proxima_ejecucion_hoy_o_manana():
    ahora = datetime(2026, 11, 27, 4, 30)
    assert pr.proxima_ejecucion("05:00", ahora) == datetime(2026, 11, 27, 5, 0)
    assert pr.proxima_ejecucion("04:00", ahora) == datetime(2026, 11, 28, 4, 0)
    with pytest.raises(ValueError, match="HH:MM"):
        pr.proxima_ejecucion("25:00", ahora)


def test_tandas_en_orden_natural_y_pedido_como_la_pantalla():
    assert pr.tandas_disponibles() == ["Tanda 1", "Tanda 2", "Tanda 10"]
    p = pr.payload_de_tanda("Tanda 2", carpeta=r"C:\OneDrive\CARGAS")
    assert p["clientes"] == [{"profile_id": "a", "redes": ["instagram", "facebook"], "enlaces": {"linkedin": ""}}]
    assert p["tanda"] == "Tanda 2" and p["carpeta_base"] == r"C:\OneDrive\CARGAS" and p["omitir_repetidos"]
    assert [c["profile_id"] for c in pr.payload_de_tanda("Tanda 1")["clientes"]] == ["c"]


def _correr(plan, parar_despues=None):
    corridas, refrescos, esperas = [], [], []

    def run_tanda(sub, payload):
        corridas.append(payload["tanda"])
        J.jobs[sub].update(status="done", tanda={"resumen": {"listo": 2, "error": 0, "omitido": 1}})
        J.jobs[sub]["logs"].append("paso listo")
        if parar_despues == payload["tanda"]:
            J.jobs[job_id]["stop_requested"] = True

    job_id = J.crear_job()
    pr.run_programacion(job_id, plan, run_tanda=run_tanda, refrescar=lambda log: refrescos.append(1) or {},
                        dormir=lambda s: esperas.append(s))
    return job_id, corridas, refrescos, esperas


def test_todas_las_tandas_con_espera_y_reconexion_entre_ellas(tmp_path, monkeypatch):
    monkeypatch.setattr(pr.time, "time", iter(range(0, 100000, 400)).__next__)     # el reloj avanza rápido
    job_id, corridas, refrescos, esperas = _correr({"intervalo_min": 15, "carpeta": str(tmp_path / "CARGAS")})
    assert corridas == ["Tanda 1", "Tanda 2", "Tanda 10"]
    assert len(refrescos) == 2                       # entre tandas, no después de la última
    job = J.jobs[job_id]
    assert job["status"] == "done" and job["programacion"]["hechas"] == corridas
    assert any("Espera de 15 min" in l for l in job["logs"]) and any("   paso listo" in l for l in job["logs"])
    assert (tmp_path / "CARGAS").is_dir() and pr.cargar()["ultima"]["tandas"][0]["tanda"] == "Tanda 1"


def test_detener_no_inicia_las_siguientes(tmp_path):
    _, corridas, refrescos, _ = _correr({"intervalo_min": 0, "carpeta": str(tmp_path)}, parar_despues="Tanda 1")
    assert corridas == ["Tanda 1"] and refrescos == []


def test_a_la_hora_arranca_y_queda_para_manana(monkeypatch):
    arrancadas = []
    monkeypatch.setattr(pr, "iniciar_ahora", lambda plan=None: arrancadas.append(plan) or "job")
    pr.programar("05:00", True, 15, r"C:\OneDrive\CARGAS")
    datos = pr.cargar()
    datos["proxima"] = "2026-11-27T05:00"
    pr.guardar(datos)
    monkeypatch.setattr(J, "jobs", {})
    assert pr._revisar_hora(datetime(2026, 11, 27, 4, 59)) is None              # todavía no
    assert pr._revisar_hora(datetime(2026, 11, 27, 5, 0, 20)) == "job"
    assert pr.cargar()["proxima"] == "2026-11-28T05:00" and arrancadas[0]["carpeta"] == r"C:\OneDrive\CARGAS"


def test_si_hay_otra_captura_espera_y_si_la_app_estaba_cerrada_no_arranca_tarde(monkeypatch):
    monkeypatch.setattr(pr, "iniciar_ahora", lambda plan=None: "job")
    pr.programar("05:00", False, 15, "")
    datos = pr.cargar()
    datos["proxima"] = "2026-11-27T05:00"
    pr.guardar(datos)
    monkeypatch.setattr(J, "jobs", {"x": {"status": "running"}})
    assert pr._revisar_hora(datetime(2026, 11, 27, 5, 1)) is None                # espera a que termine la otra
    monkeypatch.setattr(J, "jobs", {})
    assert pr._revisar_hora(datetime(2026, 11, 27, 9, 0)) is None                # 4 h tarde: no arranca de sorpresa
    assert pr.cargar()["activa"] is False                                         # era de una sola vez


def test_la_tanda_guarda_en_la_carpeta_elegida():
    from vantia.config import BASE_DIR

    codigo = (BASE_DIR / "vantia" / "tandas" / "ejecutor.py").read_text(encoding="utf-8")
    assert 'Path(payload["carpeta_base"]) if payload.get("carpeta_base") else TANDAS_DIR' in codigo
    assert "carpeta_cliente = base_tandas / tanda" in codigo
