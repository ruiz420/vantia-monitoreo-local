"""TikTok: «Con Firefox». La ventana automatizada de la app puede toparse con el bloqueo «máximo de intentos» de TikTok;
la persona inicia sesión en su Firefox normal y la app traslada la sesión a su propio perfil."""

from vantia import cuentas


def test_tiktok_esta_entre_las_redes_que_se_pueden_conectar_con_firefox():
    assert "tiktok" in cuentas.PLATAFORMAS_FIREFOX


def test_las_cookies_de_firefox_se_adaptan_al_perfil_de_chromium():
    origen = [
        {"name": "sessionid", "value": "a", "domain": ".tiktok.com", "path": "/", "expires": 1900000000, "httpOnly": True, "secure": True, "sameSite": "None"},
        {"name": "tt_chain", "value": "b", "domain": ".tiktok.com", "path": "/", "expires": -1, "httpOnly": False, "secure": False, "sameSite": "None"},
        {"name": "x", "value": "c", "domain": ".tiktok.com", "path": "/", "expires": -1, "httpOnly": False, "secure": False, "sameSite": "Lax"},
    ]
    listas = cuentas.cookies_para_chromium(origen)
    assert [c["sameSite"] for c in listas] == ["None", "Lax", "Lax"]          # None sin Secure no es válido: pasa a Lax
    assert origen[1]["sameSite"] == "None"                                      # no modifica la lista original


def test_conectar_con_firefox_arranca_el_flujo_de_tiktok(monkeypatch):
    arrancados = []
    monkeypatch.setattr(cuentas, "_en_curso", lambda p: False)
    monkeypatch.setattr(cuentas, "_correr_conexion_firefox", lambda p: arrancados.append(p))
    resultado = cuentas.conectar("tiktok", "firefox")
    assert resultado["ok"] is True
    import time
    for _ in range(50):
        if arrancados:
            break
        time.sleep(0.02)
    assert arrancados == ["tiktok"]


def test_la_sesion_de_firefox_se_escribe_en_el_perfil_de_chromium_y_no_en_state_json(monkeypatch, tmp_path):
    carpeta = tmp_path / "TikTok"
    monkeypatch.setitem(cuentas.PLATAFORMAS["tiktok"], "carpeta", carpeta)
    firefox = tmp_path / "firefox.exe"
    firefox.write_text("")
    cookies = [{"name": "sessionid", "value": "abc", "domain": ".tiktok.com", "path": "/", "expires": 1900000000,
                "httpOnly": True, "secure": True, "sameSite": "Lax"}]
    lanzados, inyectadas = [], []
    monkeypatch.setattr(cuentas, "ruta_firefox", lambda: firefox)
    monkeypatch.setattr("subprocess.Popen", lambda args, **k: lanzados.append(args))
    monkeypatch.setattr(cuentas, "_cookies_firefox", lambda perfil, dominio: cookies)
    monkeypatch.setattr(cuentas, "ESPERA_TRAS_LOGIN_SEGUNDOS", 0)
    monkeypatch.setattr(cuentas, "_inyectar_cookies_en_perfil", lambda destino, c: inyectadas.append((destino, c)))
    cuentas._conectar_firefox("tiktok")
    assert lanzados and "https://www.tiktok.com/login" in lanzados[0] and "-no-remote" in lanzados[0]
    assert inyectadas == [(carpeta, cookies)]
    assert cuentas._get_estado("tiktok")["estado"] == "conectada" and "Firefox" in cuentas._get_estado("tiktok")["mensaje"]
    assert not list(carpeta.glob("*.json"))                                     # TikTok no usa state.json
