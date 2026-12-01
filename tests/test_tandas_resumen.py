"""Resumen de la tanda en un TXT, con el formato que se usa para subir a mano."""

from vantia.tandas import resumen


class FakeExcel:
    def __init__(self, nombre, carpeta, filas):
        self.nombre, self.carpeta, self.filas = nombre, carpeta, filas


def historia(red):
    return {"Page Type": red, "Thread Entry Type": "stories", "Url": f"https://{red}.com/s"}


def post(red, url):
    return {"Page Type": red, "Thread Entry Type": "post", "Url": url}


def comentario(red):
    return {"Page Type": red, "Thread Entry Type": "share", "Url": "https://x/c"}


def armar(tmp_path, clientes_filas, pasos_extra=(), adjuntos=()):
    """clientes_filas: {nombre: filas}; adjuntos: nombres de clientes con carpeta 'Adjuntos historias' con archivos."""
    pasos, cargas, clientes = [], {}, {}
    for i, (nombre, filas) in enumerate(clientes_filas.items(), 1):
        cid = str(i)
        pasos.append({"cliente_id": cid, "cliente": nombre, "red": "instagram", "tipo": "historias", "estado": "listo"})
        cargas[cid] = (f"cliente:{cid}", nombre, {})
        carpeta = tmp_path / nombre
        carpeta.mkdir()
        if nombre in adjuntos:
            (carpeta / "Adjuntos historias").mkdir()
            (carpeta / "Adjuntos historias" / "001.jpg").write_bytes(b"x")
        clientes[f"cliente:{cid}"] = FakeExcel(nombre, carpeta, filas)
    for extra in pasos_extra:
        pasos.append(extra)
    return pasos, cargas, clientes


def test_el_formato_del_ejemplo(tmp_path):
    pasos, cargas, clientes = armar(tmp_path, {
        "Bancamía": [historia("facebook"), historia("instagram")],
        "Banco Vecinal": [historia("facebook"), historia("instagram")],
        "Cajaandina": [historia("instagram")] * 8,
        "ISA": [historia("instagram")] * 6,
        "Protección": [historia("facebook")] * 5,
    }, adjuntos=("Cajaandina", "ISA", "Protección"))
    texto = resumen.construir_resumen("Tanda 6", pasos, cargas, clientes, umbral=3)
    assert texto == (
        "TANDA 6\n\n"
        "* BANCAMÍA: 1 historia en Facebook y 1 en Instagram. Subir manualmente.\n"
        "* BANCO VECINAL: 1 historia en Facebook y 1 en Instagram. Subir manualmente.\n"
        "* CAJAANDINA: Subir adjuntos.\n"
        "* ISA: Subir adjuntos.\n"
        "* PROTECCIÓN: Subir adjuntos.\n\n"
        "Revisar el LK de todos los clientes de esta tanda\n")


def test_pocos_posts_de_tiktok_o_youtube_dejan_el_enlace(tmp_path):
    filas = [historia("instagram")] * 5 + [post("tiktok", "https://www.tiktok.com/@a/video/1"), comentario("tiktok"),
             post("tiktok", "https://www.tiktok.com/@a/video/2"), post("youtube", "https://www.youtube.com/watch?v=abc"), comentario("youtube")]
    pasos, cargas, clientes = armar(tmp_path, {"Acme": filas}, adjuntos=("Acme",))
    texto = resumen.construir_resumen("Tanda 1", pasos, cargas, clientes, umbral=3)
    assert "* ACME: Subir adjuntos." in texto
    assert "    TikTok (2 posts), enlaces:\n      https://www.tiktok.com/@a/video/1\n      https://www.tiktok.com/@a/video/2" in texto
    assert "    YouTube (1 video), enlace:\n      https://www.youtube.com/watch?v=abc" in texto


def test_con_muchos_posts_no_se_listan_los_enlaces(tmp_path):
    filas = [post("youtube", f"https://www.youtube.com/watch?v={i}") for i in range(4)]
    pasos, cargas, clientes = armar(tmp_path, {"Acme": filas})
    texto = resumen.construir_resumen("Tanda 1", pasos, cargas, clientes, umbral=3)
    assert "* ACME: Subir el Excel." in texto and "youtube.com" not in texto


def test_poco_contenido_de_posts_se_describe_y_se_sube_a_mano(tmp_path):
    filas = [historia("instagram"), post("tiktok", "https://www.tiktok.com/@a/video/1")]
    pasos, cargas, clientes = armar(tmp_path, {"Acme": filas})
    texto = resumen.construir_resumen("Tanda 1", pasos, cargas, clientes, umbral=3)
    assert "* ACME: 1 historia en Instagram y 1 post de TikTok. Subir manualmente." in texto


def test_cliente_sin_contenido_y_paso_con_error(tmp_path):
    pasos, cargas, clientes = armar(tmp_path, {"Vacío": [], "Acme": [historia("facebook")]})
    pasos.append({"cliente_id": "2", "cliente": "Acme", "red": "instagram", "tipo": "historias", "estado": "error",
                  "detalle": "Instagram respondió HTTP 500 en https://www.instagram.com/api/v1/feed/reels_media/"})
    texto = resumen.construir_resumen("Tanda 2", pasos, cargas, clientes, umbral=3)
    assert "* VACÍO: sin contenido nuevo." in texto
    assert "* ACME: 1 historia en Facebook. Subir manualmente." in texto
    assert "    ⚠ No se pudo capturar historias de Instagram: Instagram respondió HTTP 500" in texto and "Subir a mano." in texto


def test_un_cliente_sin_excel_por_haber_fallado_todo_aparece_igual(tmp_path):
    pasos = [{"cliente_id": "9", "cliente": "Caído", "red": "facebook", "tipo": "historias", "estado": "error", "detalle": "sin sesión"}]
    cargas = {"9": ("cliente:9", "Caído", {})}
    texto = resumen.construir_resumen("Tanda 3", pasos, cargas, {}, umbral=3)
    assert "* CAÍDO: sin contenido nuevo." in texto and "No se pudo capturar historias de Facebook: sin sesión" in texto


def test_el_archivo_queda_en_la_carpeta_de_la_tanda_con_bom(tmp_path):
    pasos, cargas, clientes = armar(tmp_path, {"Bancamía": [historia("facebook")]})
    ruta = resumen.escribir_resumen(tmp_path / "Tanda 6", "20261106_100000", "Tanda 6", pasos, cargas, clientes, 3)
    assert ruta == tmp_path / "Tanda 6" / "Resumen Tanda 6 - 20261106_100000.txt"
    crudo = ruta.read_bytes()
    assert crudo.startswith(b"\xef\xbb\xbf") and "BANCAMÍA" in crudo.decode("utf-8-sig")
