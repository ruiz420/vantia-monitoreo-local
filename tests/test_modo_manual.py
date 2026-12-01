"""Modo manual (emergencia) de Configuración: todas las redes y guías paso a paso del asistente.

- La cookie de TikTok pegada a mano se interpreta y se escribe en el perfil de navegador de la app (sin abrir navegadores aquí).
- La pantalla trae un campo por red (Instagram, Facebook, TikTok, LinkedIn, YouTube) y app.js los guarda.
- Las guías del asistente nombran campos y botones que existen de verdad en la pantalla.
"""
import json
import os
import re
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from vantia import cuentas
from vantia.soporte import base

RAIZ = Path(__file__).resolve().parent.parent
HTML = (RAIZ / "vantia" / "web" / "static" / "index.html").read_text(encoding="utf-8")
JS = (RAIZ / "vantia" / "web" / "static" / "app.js").read_text(encoding="utf-8")


def _correr(codigo: str, datos: Path) -> dict:
    env = dict(os.environ, VANTIA_DATA_DIR=str(datos), VANTIA_EXTRACCIONES_DIR=str(datos / "Extracciones"))
    salida = subprocess.run([sys.executable, "-c", textwrap.dedent(codigo)], cwd=str(RAIZ), env=env, capture_output=True, text=True, check=True)
    return json.loads(salida.stdout.strip().splitlines()[-1])


# ---------------------------------------------------------------- lectura del header «cookie:»
def test_cookie_completa_con_o_sin_el_encabezado():
    a = cuentas.parsear_cookie_header("cookie: sessionid=abc123; ttwid=1%7Cxyz; tt_chain_token=AAA==")
    b = cuentas.parsear_cookie_header("  sessionid=abc123;ttwid=1%7Cxyz ;  tt_chain_token=AAA==\n")
    assert [c["name"] for c in a] == ["sessionid", "ttwid", "tt_chain_token"] == [c["name"] for c in b]
    assert next(c for c in a if c["name"] == "tt_chain_token")["value"] == "AAA=="        # el «=» del valor se conserva
    assert all(c["domain"] == ".tiktok.com" and c["secure"] and c["path"] == "/" for c in a)


def test_las_cookies_pegadas_llevan_vencimiento_para_no_perderse_al_cerrar():
    cookies = cuentas.parsear_cookie_header("sessionid=abc123")
    dias = (cookies[0]["expires"] - time.time()) / 86400
    assert 55 < dias <= cuentas.DIAS_VIGENCIA_COOKIE_MANUAL + 0.01


def test_solo_el_valor_de_sessionid_tambien_sirve():
    cookies = cuentas.parsear_cookie_header("a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6")
    assert [(c["name"], c["value"]) for c in cookies] == [("sessionid", "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6")]


@pytest.mark.parametrize("texto", ["", "   ", "hola", "=;;=", "no es una cookie"])
def test_texto_que_no_es_cookie_no_genera_cookies(texto):
    assert cuentas.parsear_cookie_header(texto) == []


def test_cookies_repetidas_se_toman_una_vez():
    assert [c["value"] for c in cuentas.parsear_cookie_header("sessionid=uno; sessionid=dos")] == ["uno"]


# ---------------------------------------------------------------- escritura en el perfil de TikTok
def test_tiktok_manual_escribe_las_cookies_en_el_perfil(monkeypatch):
    llamadas = []
    monkeypatch.setattr(cuentas, "_inyectar_cookies_en_perfil", lambda carpeta, cookies: llamadas.append((carpeta, cookies)))
    mensaje = cuentas.aplicar_cookies_manuales_tiktok("cookie: sessionid=abc123; ttwid=xyz")
    assert llamadas and llamadas[0][0] == cuentas.TIKTOK_SESSION_DIR
    assert {c["name"] for c in llamadas[0][1]} == {"sessionid", "ttwid"}
    assert "2 cookies" in mensaje and "TikTok" in mensaje


@pytest.mark.parametrize("texto, fragmento", [("", "No se reconoció"), ("ttwid=xyz; otra=1", "sessionid")])
def test_tiktok_manual_explica_que_falta(monkeypatch, texto, fragmento):
    monkeypatch.setattr(cuentas, "_inyectar_cookies_en_perfil", lambda *a: pytest.fail("no debe escribir un perfil sin sessionid"))
    with pytest.raises(ValueError, match=fragmento):
        cuentas.aplicar_cookies_manuales_tiktok(texto)


def test_tiktok_manual_traduce_los_fallos_del_navegador(monkeypatch):
    def falla(carpeta, cookies):
        raise RuntimeError("el perfil está en uso")
    monkeypatch.setattr(cuentas, "_inyectar_cookies_en_perfil", falla)
    with pytest.raises(ValueError, match="en uso"):
        cuentas.aplicar_cookies_manuales_tiktok("sessionid=abc123")


def test_guardar_configuracion_aplica_tiktok_y_no_guarda_la_cookie_en_el_archivo(tmp_path):
    datos = _correr("""
        import json, visual_app
        from vantia.config import CONFIG_PATH
        from vantia import cuentas
        escritas = []
        cuentas._inyectar_cookies_en_perfil = lambda carpeta, cookies: escritas.append(len(cookies))
        ok = visual_app._guardar_config({"tiktok": {"cookies_raw": "cookie: sessionid=SECRETO123; ttwid=1"}}, "/api/config")
        malo = visual_app._guardar_config({"tiktok": {"cookies_raw": "ttwid=1"}}, "/api/config")
        sin = visual_app._guardar_config({"tiktok": {"cookies_raw": ""}}, "/api/config")
        guardado = open(CONFIG_PATH, encoding="utf-8").read()
        print(json.dumps({"ok": ok.get("tiktok_mensaje"), "malo": malo.get("tiktok_error"), "sin": [k for k in sin if k.startswith("tiktok")],
                          "escritas": escritas, "secreto_en_archivo": "SECRETO123" in guardado}))
    """, tmp_path)
    assert "2 cookies" in datos["ok"]
    assert "sessionid" in datos["malo"]
    assert datos["sin"] == []                     # campo vacío: no se toca el perfil ni se avisa nada
    assert datos["escritas"] == [2]
    assert datos["secreto_en_archivo"] is False


# ---------------------------------------------------------------- pantalla: una tarjeta por red
CAMPOS_MANUALES = {
    "Instagram": ["cfgIgCookies", "cfgFbDtsg", "cfgLsd", "cfgCsrf"],
    "Facebook": ["cfgFbCookies", "cfgFacebookDtsg", "cfgFacebookLsd", "cfgFacebookUser", "cfgFacebookXs"],
    "TikTok": ["cfgTiktokCookies"],
    "LinkedIn": ["cfgLinkedInLiAt"],
    "YouTube": ["cfgYoutubeKeyManual"],
}


def _bloque_manual():
    inicio = HTML.index('id="manualAccess"')
    return HTML[inicio:HTML.index("</details>", inicio)]


@pytest.mark.parametrize("red, campos", CAMPOS_MANUALES.items())
def test_modo_manual_tiene_todas_las_redes(red, campos):
    bloque = _bloque_manual()
    assert re.search(rf"<h2>{red}\b", bloque), f"falta la tarjeta de {red} en el modo manual"
    for campo in campos:
        assert f'id="{campo}"' in bloque, f"falta el campo {campo}"
        assert f'$("{campo}")' in JS, f"app.js no lee/limpia {campo}"


def test_app_js_envia_tiktok_y_la_clave_de_youtube_manual():
    assert 'cookies_raw: $("cfgTiktokCookies").value' in JS
    assert '$("cfgYoutubeKey").value || $("cfgYoutubeKeyManual").value' in JS
    assert "respuesta.tiktok_error" in JS


# ---------------------------------------------------------------- guías del asistente
GUIAS = ("cookies_manual_general", "cookies_linkedin", "cookies_tiktok", "cookies_instagram", "cookies_facebook")


def test_las_guias_de_cookies_existen_y_enlazan_bien():
    entradas = {e.id: e for e in base.cargar()}
    for id_ in GUIAS:
        assert id_ in entradas, id_
        e = entradas[id_]
        assert "Modo manual" in e.respuesta and "Guardar configuración" in e.respuesta
        assert all(r in entradas for r in e.relacionadas)
        assert all(a["entrada"] in entradas for a in e.acciones if "entrada" in a)


def test_las_guias_nombran_botones_y_campos_que_existen_en_pantalla():
    entradas = {e.id: e for e in base.cargar()}
    texto = " ".join(entradas[i].respuesta for i in GUIAS)
    etiquetas = ["Modo manual (emergencia)", "Cookie li_at", "Cookie completa", "Guardar configuración", "Cuentas conectadas",
                 "Navegador para capturar comentarios", "Instagram · posts por perfil", "Token de Apify"]
    for etiqueta in etiquetas:
        assert etiqueta in HTML, f"la pantalla ya no dice «{etiqueta}»"
        assert etiqueta in texto, f"las guías no mencionan «{etiqueta}»"
    for pestaña in ("Aplicación", "Almacenamiento", "Cookies", "Red", "Encabezados de solicitud", "Carga útil"):
        assert pestaña in texto


def test_cada_cookie_se_explica_en_su_guia():
    entradas = {e.id: e for e in base.cargar()}
    esperado = {"cookies_linkedin": ["li_at"], "cookies_tiktok": ["sessionid"], "cookies_instagram": ["csrftoken", "FB_DTSG", "LSD"],
                "cookies_facebook": ["c_user", "xs", "FB_DTSG", "LSD"]}
    for id_, nombres in esperado.items():
        for nombre in nombres:
            assert nombre in entradas[id_].respuesta, f"{id_} no explica {nombre}"
