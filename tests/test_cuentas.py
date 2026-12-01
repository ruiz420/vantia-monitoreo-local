"""Cuentas conectadas (vantia/cuentas.py): estado, guardado de datos y desconexión.

Corre en un proceso aparte con VANTIA_DATA_DIR temporal para no tocar la
configuración real del proyecto. No abre navegadores.
"""
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _correr(codigo: str, datos: Path) -> dict:
    env = dict(os.environ, VANTIA_DATA_DIR=str(datos), VANTIA_EXTRACCIONES_DIR=str(datos / "Extracciones"))
    salida = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(codigo)],
        cwd=str(PROJECT_ROOT), env=env, capture_output=True, text=True, check=True,
    )
    return json.loads(salida.stdout.strip().splitlines()[-1])


def _state(ruta: Path, cookies):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps({"cookies": cookies, "origins": []}), encoding="utf-8")


def test_estado_muestra_conectadas_y_vencidas(tmp_path):
    sesiones = tmp_path / "Configuracion" / "Sesiones"
    futuro, pasado = time.time() + 86400 * 30, time.time() - 3600
    _state(sesiones / "Instagram" / "state.json", [{"name": "sessionid", "value": "x", "domain": ".instagram.com", "expires": futuro}])
    _state(sesiones / "Facebook" / "state.json", [{"name": "c_user", "value": "1", "domain": ".facebook.com", "expires": pasado},
                                                 {"name": "xs", "value": "2", "domain": ".facebook.com", "expires": futuro}])
    datos = _correr("""
        import json
        from vantia import cuentas
        print(json.dumps(cuentas.estado_cuentas()["cuentas"]))
        """, tmp_path)
    assert datos["instagram"]["conectada"] and not datos["instagram"]["vencida"] and datos["instagram"]["vence"]
    assert datos["facebook"]["conectada"] and datos["facebook"]["vencida"]
    assert not datos["linkedin"]["conectada"]
    assert not datos["tiktok"]["conectada"]
    assert datos["youtube"]["conectada"] is False


def test_guardar_datos_de_una_cuenta_conserva_el_resto(tmp_path):
    datos = _correr("""
        import json
        from vantia import cuentas
        from vantia.config import ensure_config_files, load_config, save_config
        ensure_config_files()
        cfg = load_config()
        cfg["youtube_api_key"] = "clave-yt"
        cfg["automation"] = {"headless": True, "extra_scroll_attempts": 99}
        cfg["instagram_stories"] = {"whisper_model": "small", "whisper_engine": "faster"}
        save_config(cfg)
        cuentas._actualizar_config("linkedin", {"li_at": "token-li"})
        print(json.dumps(load_config()))
        """, tmp_path)
    assert datos["linkedin"]["li_at"] == "token-li"
    assert datos["youtube_api_key"] == "clave-yt"
    assert datos["automation"] == {"headless": True, "extra_scroll_attempts": 99,
                                   "seguidores_comentaristas": True, "tope_perfiles_seguidores": 150}   # los dos últimos: valores por defecto
    assert datos["instagram_stories"]["whisper_model"] == "small"


def test_desconectar_borra_sesion_y_secretos(tmp_path):
    sesiones = tmp_path / "Configuracion" / "Sesiones"
    _state(sesiones / "Instagram" / "state.json", [{"name": "sessionid", "value": "x", "domain": ".instagram.com", "expires": -1}])
    (sesiones / "Instagram" / "PerfilesNavegador" / "Chrome").mkdir(parents=True)
    datos = _correr("""
        import json
        from vantia import cuentas
        from vantia.config import ensure_config_files, load_config
        ensure_config_files()
        cuentas._actualizar_config("instagram_posts", {"cookies_raw": "a=b", "fb_dtsg": "t", "lsd": "l", "csrftoken": "c"})
        cuentas._actualizar_config("facebook", {"c_user": "123"})
        cuentas.desconectar("instagram")
        try:
            cuentas.marcar_listo("instagram")
            listo = "aceptado"
        except ValueError:
            listo = "rechazado"
        print(json.dumps({"cfg": load_config(), "estado": cuentas.estado_cuentas()["cuentas"]["instagram"], "listo": listo}))
        """, tmp_path)
    assert not (sesiones / "Instagram" / "state.json").exists()
    assert not (sesiones / "Instagram" / "PerfilesNavegador").exists()
    assert all(not v for v in datos["cfg"]["instagram_posts"].values())
    assert datos["cfg"]["facebook"]["c_user"] == "123", "desconectar Instagram no debe tocar Facebook"
    assert datos["estado"]["conectada"] is False
    assert datos["listo"] == "rechazado"


def test_si_fallan_los_datos_extra_la_sesion_queda_guardada(tmp_path):
    """Instagram: tras detectar el login se guarda state.json antes de buscar los
    tokens de Posts; si eso falla (o se cierra la ventana), la cuenta queda conectada."""
    datos = _correr("""
        import asyncio, json, sys, types
        from vantia import cuentas

        class Contexto:
            pages = []
            def on(self, *a): pass
            async def add_init_script(self, *a): pass
            async def new_page(self):
                if getattr(self, "lista", False):
                    raise RuntimeError("Target page, context or browser has been closed")
                self.lista = True
                return Pagina()
            async def cookies(self):
                return [{"name": "sessionid", "value": "x", "domain": ".instagram.com"}]
            async def storage_state(self, path=None):
                return {"cookies": [], "origins": []}
            async def close(self): pass

        class Pagina:
            async def goto(self, *a, **k): pass

        class Chromium:
            async def launch_persistent_context(self, *a, **k): return Contexto()

        class PW:
            chromium = Chromium()
            async def __aenter__(self): return self
            async def __aexit__(self, *a): pass

        sys.modules["playwright.async_api"] = types.SimpleNamespace(async_playwright=lambda: PW())
        cuentas.ESPERA_TRAS_LOGIN_SEGUNDOS = 0
        asyncio.run(cuentas._conectar("instagram"))
        print(json.dumps({"estado": cuentas._get_estado("instagram"), "existe": cuentas.PLATAFORMAS["instagram"]["state"].exists()}))
        """, tmp_path)
    assert datos["existe"], "state.json debe guardarse aunque fallen los datos extra"
    assert datos["estado"]["estado"] == "conectada"
    assert "no se pudieron leer" in datos["estado"]["mensaje"]


def test_lee_cookies_de_firefox_y_detecta_la_sesion(tmp_path):
    import sqlite3

    from vantia import cuentas

    perfil = tmp_path / "perfil"
    perfil.mkdir()
    con = sqlite3.connect(str(perfil / "cookies.sqlite"))
    con.execute("CREATE TABLE moz_cookies (name, value, host, path, expiry, isSecure, isHttpOnly, sameSite)")
    con.executemany("INSERT INTO moz_cookies VALUES (?,?,?,?,?,?,?,?)", [
        ("sessionid", "s", ".instagram.com", "/", 1900000000, 1, 1, 1),
        ("csrftoken", "c", ".instagram.com", "/", 1900000000000, 1, 0, 0),  # milisegundos
        ("otra", "x", ".facebook.com", "/", 1900000000, 1, 0, 0),
    ])
    con.commit()
    con.close()

    cookies = cuentas._cookies_firefox(perfil, "instagram.com")
    assert sorted(c["name"] for c in cookies) == ["csrftoken", "sessionid"]
    assert all(c["expires"] == 1900000000 for c in cookies)
    assert {c["name"]: c["sameSite"] for c in cookies} == {"sessionid": "Lax", "csrftoken": "None"}
    assert cuentas._tiene_sesion(cookies, cuentas.PLATAFORMAS["instagram"])
    assert cuentas._cookies_firefox(tmp_path / "no_existe", "instagram.com") == []


def test_tiktok_solo_cuenta_como_conectada_con_sesion_iniciada(tmp_path):
    import sqlite3

    from vantia import cuentas

    red = tmp_path / "Default" / "Network"
    red.mkdir(parents=True)
    con = sqlite3.connect(str(red / "Cookies"))
    con.execute("CREATE TABLE cookies (host_key, name)")
    con.executemany("INSERT INTO cookies VALUES (?, ?)", [(".tiktok.com", "ttwid"), (".tiktok.com", "msToken")])
    con.commit()
    assert cuentas._perfil_con_sesion(tmp_path, "tiktok.com", ["sessionid"]) is False  # solo cookies de visitante
    con.execute("INSERT INTO cookies VALUES ('.tiktok.com', 'sessionid')")
    con.commit()
    con.close()
    assert cuentas._perfil_con_sesion(tmp_path, "tiktok.com", ["sessionid"]) is True
    assert cuentas._perfil_con_sesion(tmp_path / "no_existe", "tiktok.com", ["sessionid"]) is False
