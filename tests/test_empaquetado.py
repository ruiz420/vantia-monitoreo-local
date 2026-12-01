"""Rutas y carga de scrapers en la app instalada (Vantia Monitoreo.exe).

El modo empaquetado se simula en un proceso aparte (sys.frozen / sys._MEIPASS)
para no alterar vantia.config del proceso de pruebas.
"""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _correr(codigo: str, env_extra: dict) -> dict:
    env = dict(os.environ)
    env.pop("VANTIA_DATA_DIR", None)
    env.pop("VANTIA_EXTRACCIONES_DIR", None)
    env.update(env_extra)
    salida = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(codigo)],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(salida.stdout.strip().splitlines()[-1])


def test_empaquetado_separa_datos_del_programa(tmp_path):
    interno = tmp_path / "Programa" / "_internal"
    interno.mkdir(parents=True)
    appdata = tmp_path / "AppData"
    datos = _correr(
        f"""
        import json, sys
        sys.frozen = True
        sys._MEIPASS = {str(interno)!r}
        import vantia.config as c
        print(json.dumps({{
            "base": str(c.BASE_DIR), "data": str(c.DATA_DIR), "config": str(c.CONFIG_PATH),
            "ext": str(c.EXTRACTIONS_DIR), "ig": str(c.INSTAGRAM_SESSION_PATH),
        }}))
        """,
        {"APPDATA": str(appdata)},
    )
    assert Path(datos["base"]) == interno
    assert Path(datos["data"]) == appdata / "Vantia"
    assert Path(datos["config"]) == appdata / "Vantia" / "Configuracion" / "config_local.json"
    assert Path(datos["ig"]).is_relative_to(appdata / "Vantia" / "Configuracion" / "Sesiones")
    assert Path(datos["ext"]).parts[-2:] == ("Vantia", "Extracciones")
    assert not Path(datos["ext"]).is_relative_to(interno)


def test_variables_de_entorno_cambian_rutas_y_permiten_descargas(tmp_path):
    datos_dir = tmp_path / "datos"
    ext_dir = tmp_path / "resultados"
    archivo = ext_dir / "Comentarios" / "x.csv"
    archivo.parent.mkdir(parents=True)
    archivo.write_text("a\n1\n", encoding="utf-8")
    datos = _correr(
        f"""
        import json
        import vantia.config as c
        c.ensure_config_files()
        ok = str(c.resolve_inside_base({str(archivo)!r}))
        try:
            c.resolve_inside_base({str(tmp_path / "fuera.csv")!r})
            fuera = "permitido"
        except ValueError:
            fuera = "rechazado"
        print(json.dumps({{"config": str(c.CONFIG_PATH), "existe": c.CONFIG_PATH.exists(), "ok": ok, "fuera": fuera}}))
        """,
        {"VANTIA_DATA_DIR": str(datos_dir), "VANTIA_EXTRACCIONES_DIR": str(ext_dir)},
    )
    assert Path(datos["config"]) == datos_dir / "Configuracion" / "config_local.json"
    assert datos["existe"], "el primer arranque debe crear config_local.json desde la plantilla"
    assert Path(datos["ok"]) == archivo.resolve()
    assert datos["fuera"] == "rechazado"


def test_load_module_usa_el_modulo_compilado_si_no_existe_el_archivo(tmp_path, monkeypatch):
    from vantia.config import load_module

    (tmp_path / "scraper_falso_vantia.py").write_text("CONTADOR = []\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    ruta_inexistente = tmp_path / "No existe" / "scraper_falso_vantia.py"

    primero = load_module("scraper_a", ruta_inexistente)
    primero.CONTADOR.append(1)
    segundo = load_module("scraper_b", ruta_inexistente)
    assert segundo.CONTADOR == [], "cada carga debe empezar con un módulo limpio"
    assert "scraper_falso_vantia" not in sys.modules

    with pytest.raises(FileNotFoundError):
        load_module("nada", tmp_path / "modulo_que_no_existe_en_ningun_lado.py")


def test_procesos_auxiliares_sin_ventana_de_cmd(monkeypatch):
    """En la app empaquetada todo subprocess.Popen lleva CREATE_NO_WINDOW (sin parpadeo de CMD)."""
    import os
    import subprocess
    import sys

    import pytest

    if os.name != "nt":
        pytest.skip("solo Windows")
    import vantia_app

    monkeypatch.setattr(subprocess.Popen, "__init__", subprocess.Popen.__init__)  # se restaura al terminar
    vantia_app._procesos_sin_ventana()
    vantia_app._procesos_sin_ventana()  # dos veces no lo envuelve dos veces
    original = subprocess.Popen.__init__

    salida = subprocess.run([sys.executable, "-c", "print('ok')"], capture_output=True, text=True)
    assert salida.stdout.strip() == "ok"
    assert getattr(original, "_vantia_sin_ventana", False)


def test_equipo_nuevo_arranca_sin_clientes_ni_sesiones(tmp_path, monkeypatch):
    """El instalador no trae clientes ni cuentas: el primer arranque solo crea la configuración vacía."""
    import vantia.config as c

    datos = tmp_path / "datos"
    monkeypatch.setattr(c, "CONFIG_DIR", datos)
    monkeypatch.setattr(c, "CONFIG_PATH", datos / "config_local.json")
    monkeypatch.setattr(c, "LEGACY_CONFIG_PATH", tmp_path / "config_local.json")
    monkeypatch.setattr(c, "EXTRACTIONS_DIR", tmp_path / "ext")
    monkeypatch.setattr(c, "PROFILES_PATH", datos / "perfiles_configurados.json")

    c.ensure_config_files()
    assert (datos / "config_local.json").exists()
    assert not (datos / "perfiles_configurados.json").exists()
    assert not (datos / "Sesiones").exists()
