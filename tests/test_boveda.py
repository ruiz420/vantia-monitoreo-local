"""Fase 1 de seguridad: sesiones, cookies y llaves cifradas con DPAPI (datos de prueba falsos, carpetas temporales)."""
import json
import re
from pathlib import Path

import pytest

import vantia.config as c

RAIZ = Path(__file__).resolve().parent.parent
b = c.boveda()
pytestmark = pytest.mark.skipif(not b.disponible(), reason="DPAPI solo existe en Windows")
SESION = {"cookies": [{"name": "sessionid", "value": "SECRETO-FALSO-123", "domain": ".instagram.com"}], "origins": []}


@pytest.fixture
def datos(tmp_path, monkeypatch):
    carpeta = tmp_path / "Configuracion"
    rutas = {
        "CONFIG_DIR": carpeta, "CONFIG_PATH": carpeta / "config_local.json", "LEGACY_CONFIG_PATH": tmp_path / "config_local.json",
        "INSTAGRAM_SESSION_PATH": carpeta / "Sesiones" / "Instagram" / "state.json",
        "FACEBOOK_SESSION_PATH": carpeta / "Sesiones" / "Facebook" / "state.json",
        "LINKEDIN_SESSION_PATH": carpeta / "Sesiones" / "LinkedIn" / "state.json",
        "TIKTOK_COOKIES_PENDIENTES": carpeta / "Sesiones" / "tiktok_cookies_por_cargar.json",
    }
    for nombre, ruta in rutas.items():
        monkeypatch.setattr(c, nombre, ruta)
    carpeta.mkdir(parents=True)
    return rutas


# ---------------------------------------------------------------- la bóveda
def test_cifra_y_descifra_textos():
    cifrado = b.cifrar_texto("cookie=ñandú; xs=1")
    assert cifrado.startswith("vantia-dpapi:1:") and "ñandú" not in cifrado
    assert b.descifrar_texto(cifrado) == "cookie=ñandú; xs=1"
    assert b.cifrar_texto("x") != b.cifrar_texto("x")                    # DPAPI usa sal: nunca dos veces igual
    assert b.descifrar_texto("texto viejo en claro") == "texto viejo en claro"


def test_archivo_ajeno_o_dañado_cuenta_como_sin_sesion(tmp_path):
    ruta = tmp_path / "state.json"
    ruta.write_text(b.PREFIJO + "AQAAANCMnd8BFdERjHoAwE", encoding="utf-8")   # bloque DPAPI que esta cuenta no puede abrir
    assert b.leer_json(ruta) is None and b.storage_state(ruta) is None
    ruta.write_text("{roto", encoding="utf-8")
    assert b.storage_state(ruta) is None
    assert b.storage_state(tmp_path / "no_existe.json") is None


def test_sesion_vieja_en_claro_se_sigue_leyendo_y_se_migra(tmp_path):
    ruta = tmp_path / "state.json"
    ruta.write_text(json.dumps(SESION), encoding="utf-8")
    assert b.storage_state(ruta) == SESION
    assert b.migrar_archivo(ruta) and b.archivo_cifrado(ruta)
    assert "SECRETO-FALSO" not in ruta.read_text(encoding="utf-8") and b.storage_state(ruta) == SESION
    assert not b.migrar_archivo(ruta)                                     # ya cifrado: no hace nada
    assert not list(tmp_path.glob("*.tmp"))                               # escritura atómica, sin restos


# ---------------------------------------------------------------- config_local.json
def test_las_llaves_quedan_cifradas_y_la_app_las_lee_igual(datos):
    c.save_config({"youtube_api_key": "AIza-FALSA", "facebook": {"cookies_raw": "c_user=1; xs=FALSO", "c_user": "1", "xs": "FALSO"},
                   "linkedin": {"li_at": "LI-FALSO"}, "automation": {"headless": True}})
    crudo = datos["CONFIG_PATH"].read_text(encoding="utf-8")
    for secreto in ("AIza-FALSA", "xs=FALSO", "LI-FALSO"):
        assert secreto not in crudo
    en_disco = json.loads(crudo)
    assert en_disco["_secretos"].startswith("vantia-dpapi:1:") and en_disco["automation"]["headless"] is True
    config = c.load_config()
    assert config["youtube_api_key"] == "AIza-FALSA" and config["facebook"]["xs"] == "FALSO" and config["linkedin"]["li_at"] == "LI-FALSO"
    assert "_secretos" not in config


def test_guardar_sin_tocar_las_llaves_las_conserva(datos):
    c.save_config({"youtube_api_key": "AIza-FALSA"})
    c.save_config({"automation": {"headless": False}})                    # la pantalla manda las llaves vacías
    assert c.load_config()["youtube_api_key"] == "AIza-FALSA"


def test_llaves_de_otro_equipo_no_rompen_la_app(datos, capsys):
    datos["CONFIG_PATH"].write_text(json.dumps({"_secretos": b.PREFIJO + "AQAAANCMnd8BFdERjHoAwE", "automation": {"headless": True}}),
                                    encoding="utf-8")
    config = c.load_config()
    assert config["automation"]["headless"] is True and not config.get("youtube_api_key")
    assert "Vuelve a ponerlas" in capsys.readouterr().out


def test_al_arrancar_se_cifra_todo_lo_que_estaba_en_claro(datos):
    datos["CONFIG_PATH"].write_text(json.dumps({"youtube_api_key": "AIza-FALSA", "facebook": {"cookies_raw": "xs=FALSO"}}), encoding="utf-8")
    for nombre in ("INSTAGRAM_SESSION_PATH", "FACEBOOK_SESSION_PATH"):
        datos[nombre].parent.mkdir(parents=True)
        datos[nombre].write_text(json.dumps(SESION), encoding="utf-8")
    datos["TIKTOK_COOKIES_PENDIENTES"].write_text('[{"name": "sessionid", "value": "TT-FALSO"}]', encoding="utf-8")
    cifrados = c.migrar_secretos()
    assert set(cifrados) == {"config_local.json", "Instagram/state.json", "Facebook/state.json", "Sesiones/tiktok_cookies_por_cargar.json"}
    for nombre in ("CONFIG_PATH", "INSTAGRAM_SESSION_PATH", "FACEBOOK_SESSION_PATH", "TIKTOK_COOKIES_PENDIENTES"):
        texto = datos[nombre].read_text(encoding="utf-8")
        assert "FALSO" not in texto and "FALSA" not in texto, nombre
    assert c.load_config()["facebook"]["cookies_raw"] == "xs=FALSO"
    assert c.sesion_guardada(datos["INSTAGRAM_SESSION_PATH"])
    assert c.migrar_secretos() == []                                      # la segunda vez no hay nada que cifrar


def test_sesion_de_otro_equipo_no_aparece_como_conectada(datos, monkeypatch):
    from vantia import cuentas

    datos["INSTAGRAM_SESSION_PATH"].parent.mkdir(parents=True)
    datos["INSTAGRAM_SESSION_PATH"].write_text(b.PREFIJO + "AQAAANCMnd8BFdERjHoAwE", encoding="utf-8")
    monkeypatch.setitem(cuentas.PLATAFORMAS["instagram"], "state", datos["INSTAGRAM_SESSION_PATH"])
    assert not c.sesion_guardada(datos["INSTAGRAM_SESSION_PATH"])
    info = cuentas.estado_cuentas()["cuentas"]["instagram"]
    assert not info["conectada"] and "otro equipo" in info["detalle"]
    assert c.public_config_status()["sessions"]["instagram"] is False


# ---------------------------------------------------------------- ningún código vuelve a escribir sesiones en claro
def test_ningun_scraper_pasa_la_sesion_como_archivo_a_playwright():
    prohibido = re.compile(r"storage_state\s*=\s*str\(|storage_state\(\s*path\s*=|\[\"storage_state\"\]\s*=\s*str\(")
    culpables = []
    for carpeta in ("SCRAPPERS", "_sistema", "vantia"):
        for py in (RAIZ / carpeta).rglob("*.py"):
            for n, linea in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
                if prohibido.search(linea) and not linea.strip().startswith(("#", '"""')) and "Reemplaza" not in linea:
                    culpables.append(f"{py.relative_to(RAIZ)}:{n}")
    assert not culpables, culpables


def test_config_local_solo_se_escribe_cifrado():
    culpables = []
    for py in (RAIZ / "vantia").rglob("*.py"):
        texto = py.read_text(encoding="utf-8")
        if re.search(r"CONFIG_PATH\.(write_text|open\(\s*\"w\")", texto):
            culpables.append(py.name)
    assert culpables == ["config.py"]                                     # solo la copia de la configuración vieja (legacy)
