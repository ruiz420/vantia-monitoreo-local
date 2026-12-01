"""La carpeta licencias\\ del instalador: avisos de terceros tomados de los paquetes instalados."""
import sys
from importlib import metadata
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "packaging"))
import licencias  # noqa: E402


def test_copia_licencias_solo_de_paquetes_incluidos(tmp_path):
    filas = licencias._paquetes_python(tmp_path, {"requests"})
    nombres = {f[0].lower() for f in filas}
    assert "requests" in nombres
    assert "pyinstaller" not in nombres                      # herramientas de build fuera
    assert "openpyxl" not in nombres                         # no se pidió
    carpeta = next(tmp_path.glob("requests-*"))
    assert any(p.name.upper().startswith("LICENSE") for p in carpeta.rglob("*"))
    assert all(f[4] for f in filas)                          # todos con texto de licencia


def test_correcciones_de_licencias_verificadas_a_mano():
    assert licencias._licencia(metadata.distribution("pystray")).startswith("LGPL-3.0")
    assert "CC" in licencias._licencia(metadata.distribution("wordfreq")) or "Creative" in licencias._licencia(
        metadata.distribution("wordfreq"))
    assert licencias._licencia(metadata.distribution("locate")).startswith("MIT")


def test_paquete_sin_archivo_recibe_texto_estandar(tmp_path):
    try:
        dist = metadata.distribution("proxy_tools")
    except metadata.PackageNotFoundError:
        pytest.skip("proxy_tools no instalado")
    assert licencias._licencia_estandar(dist, tmp_path / "p")
    texto = (tmp_path / "p" / "LICENSE.txt").read_text(encoding="utf-8")
    assert "MIT License" in texto and "Permission is hereby granted" in texto and "@" not in texto


def test_construir_e_instalador_usan_la_carpeta():
    raiz = Path(__file__).resolve().parent.parent / "packaging"
    assert "licencias.armar(" in (raiz / "construir.py").read_text(encoding="utf-8")
    iss = (raiz / "vantia.iss").read_text(encoding="utf-8")
    assert r"{app}\licencias\AVISOS_DE_TERCEROS.txt" in iss
