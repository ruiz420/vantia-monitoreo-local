"""Fase 0 de seguridad: el servidor local solo obedece a la propia app (token, Host, origen, JSON)."""
import http.client
import json
import threading

import pytest

import visual_app as va
from vantia import seguridad_local as seg


@pytest.fixture()
def servidor(tmp_path, monkeypatch):
    monkeypatch.setattr(seg, "LOGS_DIR", tmp_path)                  # los registros van a la carpeta temporal
    server = va.ServidorLocal(("127.0.0.1", 0), va.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1], tmp_path
    server.shutdown()
    server.server_close()
    for _, manejador in seg._MANEJADORES.values():
        manejador.flush()


def pedir(puerto, metodo, ruta, cuerpo=None, cabeceras=None, host=None):
    con = http.client.HTTPConnection("127.0.0.1", puerto, timeout=10)
    datos = json.dumps(cuerpo).encode() if isinstance(cuerpo, (dict, list)) else (cuerpo or b"")
    h = {"Host": host or f"127.0.0.1:{puerto}"}
    if metodo == "POST":
        h["Content-Length"] = str(len(datos))
    h.update(cabeceras or {})
    con.putrequest(metodo, ruta, skip_host=True, skip_accept_encoding=True)
    for k, v in h.items():
        con.putheader(k, v)
    con.endheaders(datos or None)
    r = con.getresponse()
    cuerpo_r = r.read()
    con.close()
    try:
        return r.status, json.loads(cuerpo_r), dict(r.getheaders())
    except ValueError:
        return r.status, cuerpo_r.decode("utf-8", "replace"), dict(r.getheaders())


def propio(puerto, extra=None):
    return {"X-Vantia-Token": seg.TOKEN, "Content-Type": "application/json", "Origin": f"http://127.0.0.1:{puerto}",
            "Sec-Fetch-Site": "same-origin", **(extra or {})}


# ---------------------------------------------------------------- la app funciona igual
def test_la_pagina_trae_el_token_y_cabeceras_de_seguridad(servidor):
    puerto, _ = servidor
    estado, html, cab = pedir(puerto, "GET", "/")
    assert estado == 200 and f'<meta name="vantia-token" content="{seg.TOKEN}">' in html
    assert cab["X-Frame-Options"] == "DENY" and cab["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in cab["Content-Security-Policy"] and "Python" not in cab.get("Server", "")


def test_con_token_la_api_responde(servidor):
    puerto, _ = servidor
    estado, datos, cab = pedir(puerto, "GET", "/api/config", cabeceras={"X-Vantia-Token": seg.TOKEN})
    assert estado == 200 and "error" not in datos and cab["Cache-Control"] == "no-store"
    estado, datos, _ = pedir(puerto, "POST", "/api/support_chat", {"accion": "diagnosticar"}, propio(puerto))
    assert estado == 200


def test_tambien_por_localhost(servidor):
    puerto, _ = servidor
    estado, _, _ = pedir(puerto, "GET", "/api/config", cabeceras={"X-Vantia-Token": seg.TOKEN}, host=f"localhost:{puerto}")
    assert estado == 200


# ---------------------------------------------------------------- lo que viene de otras páginas
@pytest.mark.parametrize("cambio", [
    {"X-Vantia-Token": None},                                   # sin token (formulario o fetch desde otra página)
    {"X-Vantia-Token": "x" * 43},                                # token inventado
    {"Content-Type": "text/plain"},                              # el truco de los POST "simples" entre sitios
    {"Content-Type": "application/x-www-form-urlencoded"},
    {"Origin": "https://pagina-maliciosa.com"},
    {"Origin": "null"},                                          # iframes aislados y archivos locales
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site"},                             # otro servidor en 127.0.0.1 con otro puerto
])
def test_post_desde_otra_pagina_se_rechaza(servidor, cambio):
    puerto, carpeta = servidor
    cab = {k: v for k, v in {**propio(puerto), **cambio}.items() if v is not None}
    estado, datos, _ = pedir(puerto, "POST", "/api/profiles/delete", {"id": "cliente"}, cab)
    assert estado == 403 and datos["codigo"] == "acceso_denegado"
    registro = (carpeta / "seguridad.log").read_text(encoding="utf-8")
    assert "RECHAZADO POST '/api/profiles/delete'" in registro and seg.TOKEN not in registro


def test_dns_rebinding_no_puede_leer_nada(servidor):
    """Una página de ataque.com que hace que su dominio apunte a 127.0.0.1 manda Host: ataque.com."""
    puerto, _ = servidor
    for ruta in ("/", "/api/results", "/api/config", "/download?path=x.xlsx"):
        estado, _, _ = pedir(puerto, "GET", ruta, cabeceras={"X-Vantia-Token": seg.TOKEN}, host=f"ataque.com:{puerto}")
        assert estado == 403, ruta


def test_get_de_la_api_sin_token_se_rechaza(servidor):
    puerto, _ = servidor
    for ruta in ("/api/results", "/api/profiles", "/api/cuentas", "/api/preview?path=a.csv"):
        assert pedir(puerto, "GET", ruta)[0] == 403, ruta


def test_descargas_con_token_en_el_enlace(servidor):
    puerto, _ = servidor
    assert pedir(puerto, "GET", "/download?path=no_existe.xlsx")[0] == 403
    estado, datos, _ = pedir(puerto, "GET", f"/download?path=no_existe.xlsx&t={seg.TOKEN}", cabeceras={"Sec-Fetch-Site": "same-origin"})
    assert estado == 404                                              # pasó la seguridad; el archivo no existe
    assert pedir(puerto, "GET", f"/download?path=no_existe.xlsx&t={seg.TOKEN}", cabeceras={"Sec-Fetch-Site": "cross-site"})[0] == 403


def test_cuerpo_gigante_se_rechaza_sin_leerlo(servidor):
    puerto, _ = servidor
    cab = propio(puerto, {"Content-Length": str(seg.MAX_CUERPO + 1)})
    con = http.client.HTTPConnection("127.0.0.1", puerto, timeout=10)
    con.putrequest("POST", "/api/run", skip_host=True)
    con.putheader("Host", f"127.0.0.1:{puerto}")
    for k, v in cab.items():
        con.putheader(k, v)
    con.endheaders()
    r = con.getresponse()
    assert r.status == 403
    con.close()


def test_json_que_no_es_objeto_se_rechaza(servidor):
    puerto, _ = servidor
    estado, datos, _ = pedir(puerto, "POST", "/api/support_chat", [1, 2], propio(puerto))
    assert estado == 400 and "objeto JSON" in datos["error"]


# ---------------------------------------------------------------- errores
def test_error_inesperado_no_muestra_detalles_internos(servidor, monkeypatch):
    puerto, carpeta = servidor

    def revienta(payload, ruta):
        raise KeyError(r"C:\Users\pc\AppData\Roaming\Vantia\Configuracion\Sesiones\Instagram\state.json")
    monkeypatch.setitem(va.RUTAS_POST, "/api/support_chat", revienta)
    estado, datos, _ = pedir(puerto, "POST", "/api/support_chat", {"question": "x"}, propio(puerto))
    assert estado == 400 and "Sesiones" not in datos["error"] and "referencia" in datos["error"]
    referencia = datos["error"].split("referencia ")[1][:8]
    detalle = (carpeta / "errores_servidor.log").read_text(encoding="utf-8")
    assert referencia in detalle and "KeyError" in detalle


def test_los_errores_pensados_para_el_usuario_se_siguen_mostrando():
    assert seg.mensaje_de_error(ValueError("Falta la URL del post.")) == "Falta la URL del post."


def test_el_token_cambia_en_cada_arranque_y_es_largo():
    assert len(seg.TOKEN) >= 40
    assert not seg.token_valido("") and not seg.token_valido(None) and seg.token_valido(seg.TOKEN)


def test_la_pantalla_manda_el_token():
    js = (va.WEB_STATIC_DIR / "app.js").read_text(encoding="utf-8")
    assert '"X-Vantia-Token": tokenVantia()' in js
    for archivo in ("app.js", "tandas.js"):
        texto = (va.WEB_STATIC_DIR / archivo).read_text(encoding="utf-8")
        assert 'href="/download?path=' not in texto, archivo                  # toda descarga pasa por urlDescarga()
