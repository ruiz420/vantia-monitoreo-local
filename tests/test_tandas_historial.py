"""Historial de tandas: no repetir historias, posts ni comentarios ya capturados."""
from vantia.tandas import historial as H


def _historia(n):
    return {"Thread Entry Type": "stories", "Url": f"https://www.instagram.com/stories/acme/{n}/", "Thread URL": f"https://www.instagram.com/stories/acme/{n}/"}


def _post(url="https://youtu.be/aaa"):
    return {"Thread Entry Type": "post", "Url": url, "Thread URL": url}


def _comentario(texto, url="https://youtu.be/aaa", autor="ana", fecha="2026-10-09 10:00:00"):
    return {"Thread Entry Type": "share", "Url": url, "Thread URL": url, "Author": autor, "Date": fecha, "Full Text": texto}


def test_la_clave_ignora_esquema_barra_final_y_mayusculas_del_texto():
    a = {"Thread Entry Type": "post", "Url": "https://www.tiktok.com/@x/video/1/"}
    b = {"Thread Entry Type": "post", "Url": "http://tiktok.com/@x/video/1"}
    assert H.clave_fila(a) == H.clave_fila(b)
    assert H.clave_fila(_comentario("Hola  Mundo")) == H.clave_fila(_comentario("hola mundo"))
    assert H.clave_fila(_comentario("hola")) != H.clave_fila(_comentario("hola", autor="luis"))
    assert H.clave_fila({"Thread Entry Type": "post", "Url": ""}) is None      # sin URL nunca se descarta
    assert H.clave_fila({"Thread Entry Type": "otra", "Url": "https://x"}) is None


def test_historias_y_comentarios_ya_capturados_se_omiten():
    historial = H.Historial()
    historial.registrar([_historia(1), _post(), _comentario("uno")])
    filas = [_historia(1), _historia(2), _post(), _comentario("uno"), _comentario("dos")]
    quedan, omitidas, descartadas = H.filtrar(filas, historial)
    assert quedan == [_historia(2), _post(), _comentario("dos")]      # el post sigue como encabezado del comentario nuevo
    assert omitidas == {"historias": 1, "comentarios": 1} and descartadas == {0, 3}


def test_post_repetido_sin_comentarios_nuevos_se_omite_completo():
    historial = H.Historial()
    historial.registrar([_post(), _comentario("uno")])
    quedan, omitidas, _ = H.filtrar([_post(), _comentario("uno")], historial)
    assert quedan == [] and omitidas == {"posts": 1, "comentarios": 1}


def test_post_nuevo_con_comentarios_ya_vistos_conserva_el_post():
    historial = H.Historial()
    historial.registrar([_comentario("uno")])
    quedan, omitidas, _ = H.filtrar([_post(), _comentario("uno")], historial)
    assert quedan == [_post()] and omitidas == {"comentarios": 1}


def test_repetidos_dentro_del_mismo_lote_se_quitan_y_el_post_no_se_duplica():
    quedan, omitidas, _ = H.filtrar([_post(), _comentario("a"), _post(), _comentario("a"), _comentario("b")], H.Historial())
    assert quedan == [_post(), _comentario("a"), _comentario("b")]
    assert omitidas == {"posts": 1, "comentarios": 1}


def test_filas_sin_clave_nunca_se_descartan():
    sin_url = {"Thread Entry Type": "stories", "Url": ""}
    quedan, omitidas, _ = H.filtrar([sin_url, dict(sin_url)], H.Historial())
    assert len(quedan) == 2 and omitidas == {}


def test_el_historial_se_guarda_y_se_recupera(tmp_path):
    ruta = H.ruta_historial(tmp_path, "1/../x")
    assert ruta.parent == tmp_path / "historial" and ".." not in ruta.name
    historial = H.Historial(ruta)
    assert historial.registrar([_historia(1), _historia(1)]) == 1
    historial.guardar()
    assert H.Historial(ruta).contiene(H.clave_fila(_historia(1)))
    ruta.write_text("{ dañado", encoding="utf-8")
    assert H.Historial(ruta).claves == {}      # un archivo dañado no bloquea la tanda


def test_texto_de_omitidas():
    assert H.texto_de_omitidas({}) == ""
    assert "2 comentarios" in H.texto_de_omitidas({"comentarios": 2})
