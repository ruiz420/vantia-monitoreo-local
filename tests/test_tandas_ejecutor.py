"""Tandas 2.0: filas de posts por enlace, armado de pasos y ejecución en cola."""
import csv
from datetime import datetime
from pathlib import Path

import pytest

from vantia import jobs as J
from vantia.tandas import ejecutor, publicaciones as pub


# ── publicaciones.py ──────────────────────────────────────────────────────

def test_ids_y_fechas_desde_el_enlace():
    assert pub.id_youtube("https://www.youtube.com/watch?v=jNQXAC9IVRw&t=3") == "jNQXAC9IVRw"
    assert pub.id_youtube("https://youtu.be/jNQXAC9IVRw") == "jNQXAC9IVRw"
    assert pub.id_youtube("https://www.youtube.com/shorts/jNQXAC9IVRw") == "jNQXAC9IVRw"
    assert pub.id_tiktok("https://www.tiktok.com/@a.b/video/7668820946555309333") == "7668820946555309333"
    assert pub.id_linkedin("https://www.linkedin.com/feed/update/urn:li:activity:7000000000000000000/") == "7000000000000000000"
    assert pub.fecha_desde_id_tiktok("7668820946555309333").startswith("2026-")
    assert pub.fecha_desde_id_linkedin("7000000000000000000").startswith("2022-")
    assert pub.fecha_desde_id_tiktok("no es un id") == ""


def test_limpiar_urls_quita_vacias_y_repetidas():
    texto = " https://a.com/1 \n\nhttps://a.com/2,https://a.com/1\n"
    assert pub.limpiar_urls(texto) == ["https://a.com/1", "https://a.com/2"]
    assert pub.limpiar_urls("") == []


def test_filas_youtube_usan_la_api_y_url_canonica():
    def falsa(ids, key):
        assert key == "KEY" and ids == ["jNQXAC9IVRw"]
        return {"jNQXAC9IVRw": {"autor": "Canal", "fecha": "2026-10-09 10:00:00", "texto": "Titulo\nDesc",
                                "titulo": "Titulo", "likes": 5, "comentarios_count": 2}}
    filas = pub.construir_filas("youtube", ["https://youtu.be/jNQXAC9IVRw"], "KEY", consultar_youtube=falsa)
    assert filas[0]["url"] == "https://www.youtube.com/watch?v=jNQXAC9IVRw"
    assert (filas[0]["titulo"], filas[0]["autor"], filas[0]["likes"]) == ("Titulo", "Canal", 5)


def test_youtube_sin_api_no_rompe_y_tiktok_usa_el_id():
    def falla(ids, key):
        raise RuntimeError("cuota")
    filas = pub.construir_filas("youtube", ["https://youtu.be/jNQXAC9IVRw"], "KEY", consultar_youtube=falla)
    assert filas[0]["post_id"] == "jNQXAC9IVRw" and filas[0]["texto"] == "Video de YouTube"
    tt = pub.construir_filas("tiktok", ["https://www.tiktok.com/@marca/video/7668820946555309333"],
                             consultar_tiktok=lambda u: {"texto": "Mi video"})
    assert tt[0]["autor"] == "marca" and tt[0]["texto"] == "Mi video" and tt[0]["fecha"].startswith("2026-")


def test_sin_texto_el_titulo_no_es_la_url():
    tt = pub.construir_filas("tiktok", ["https://www.tiktok.com/@marca/video/7668820946555309333"], consultar_tiktok=lambda u: {})
    assert tt[0]["texto"] == "Video de TikTok de @marca"
    li = pub.construir_filas("linkedin", ["https://www.linkedin.com/feed/update/urn:li:activity:7000000000000000000/"])
    assert li[0]["texto"] == "Publicación de LinkedIn" and "http" not in li[0]["texto"]


def test_alinear_adopta_la_url_del_scraper(tmp_path):
    com = tmp_path / "c.csv"
    com.write_text("video_id,video_url,texto\n7668820946555309333,https://www.tiktok.com/@marca/video/7668820946555309333,hola\n", encoding="utf-8")
    filas = pub.construir_filas("tiktok", ["https://vm.tiktok.com/x/video/7668820946555309333"], consultar_tiktok=lambda u: {})
    pub.alinear_con_comentarios(filas, com)
    assert filas[0]["url"] == "https://www.tiktok.com/@marca/video/7668820946555309333"


# ── ejecutor.py: pasos ────────────────────────────────────────────────────

PERFILES = {
    "1": {"id": "1", "name": "Acme", "instagram": {"username": "acme_ig"}, "facebook": {"username": "acme_fb"},
          "youtube": {"username": "acme"}},
    "2": {"id": "2", "name": "Beta", "instagram": {"username": ""}, "facebook": {"username": "beta"}},
}


@pytest.fixture
def sesiones(tmp_path, monkeypatch):
    for nombre in ("INSTAGRAM_SESSION_PATH", "FACEBOOK_SESSION_PATH", "LINKEDIN_SESSION_PATH"):
        ruta = tmp_path / f"{nombre}.json"
        ruta.write_text("{}", encoding="utf-8")
        monkeypatch.setattr(ejecutor, nombre, ruta)
    monkeypatch.setattr(ejecutor, "TANDAS_DIR", tmp_path / "Tandas")
    monkeypatch.setattr(ejecutor, "ESTADO_DIR", tmp_path / "estado")
    return tmp_path


def _payload():
    return {"clientes": [
        {"profile_id": "1", "redes": {"linkedin": "https://www.linkedin.com/feed/update/urn:li:activity:7000000000000000000/",
                                       "youtube": "https://youtu.be/jNQXAC9IVRw\nhttps://youtu.be/aaaaaaaaaaa",
                                       "facebook": True, "instagram": True}},
        {"profile_id": "2", "redes": {"instagram": True, "facebook": True}},
    ]}


def test_orden_de_pasos_y_linkedin_al_final(sesiones):
    pasos = ejecutor.construir_pasos(_payload(), PERFILES, {"youtube_api_key": "K", "linkedin": {"li_at": "x"}})
    assert [(p["cliente_id"], p["red"]) for p in pasos] == [
        ("1", "instagram"), ("1", "facebook"), ("1", "youtube"), ("1", "linkedin"),
        ("2", "instagram"), ("2", "facebook"),
    ]
    assert len(pasos[2]["urls"]) == 2
    assert [p["numero"] for p in pasos] == [1, 2, 3, 4, 5, 6]


def test_requisitos_faltantes_omiten_el_paso_con_motivo(sesiones):
    pasos = ejecutor.construir_pasos(_payload(), PERFILES, {})
    estados = {(p["cliente_id"], p["red"]): p for p in pasos}
    assert estados[("1", "youtube")]["estado"] == "omitido" and "API Key" in estados[("1", "youtube")]["detalle"]
    assert estados[("2", "instagram")]["estado"] == "omitido" and "usuario" in estados[("2", "instagram")]["detalle"]
    assert estados[("1", "instagram")]["estado"] == "pendiente"


def test_enlaces_vacios_y_cliente_inexistente(sesiones):
    pasos = ejecutor.construir_pasos({"clientes": [{"profile_id": "1", "redes": {"tiktok": " \n "}}]}, PERFILES, {})
    assert len(pasos) == 1 and pasos[0]["estado"] == "omitido"  # se avisa, no se pierde en silencio
    with pytest.raises(ValueError):
        ejecutor.construir_pasos({"clientes": [{"profile_id": "99", "redes": {}}]}, PERFILES, {})


# ── ejecutor.py: cola ─────────────────────────────────────────────────────

def _fila(tipo, url, titulo="t", hilo=None):
    return {"Thread Entry Type": tipo, "Url": url, "Thread URL": hilo or url, "Title": titulo,
            "Resource Id": url[-8:].upper().ljust(14, "X")}


@pytest.fixture
def entorno(monkeypatch, sesiones):
    """Perfiles/config falsos y scrapers que 'generan' un Excel de historias real (vacío) en disco."""
    monkeypatch.setattr(ejecutor, "load_profiles", lambda: {"profiles": PERFILES})
    monkeypatch.setattr(ejecutor, "load_config", lambda: {"youtube_api_key": "K", "linkedin": {"li_at": "x"}})
    from vantia.tandas import excel_cliente
    monkeypatch.setattr(excel_cliente, "leer_filas_mention",
                        lambda ruta: [_fila("stories", f"https://x/{ruta.parent.name}/{i}", f"{i:03d} historia {i}") for i in (1, 2)])
    return sesiones


def _carpeta_historias(base: Path, nombre: str) -> Path:
    carpeta = base / "Historias" / nombre
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "resultados.xlsx").write_text("x", encoding="utf-8")
    for numero in ("001", "002"):  # cada captura numera sus adjuntos desde 001, como el scraper real
        (carpeta / f"{numero}.jpg").write_text(carpeta.name, encoding="utf-8")
    return carpeta / "resultados.xlsx"


def _correr(monkeypatch, scrape, payload=None, antes=None, filas_enlaces=None, guardar_filas=None):
    monkeypatch.setattr(J, "execute_selected_scraper", scrape)
    monkeypatch.setattr(ejecutor, "_filas_posts_y_comentarios",
                        filas_enlaces or (lambda paso, csv_com, comunidad, extra: [_fila("post", "https://p/1")]))
    def escribir(ruta, filas, *a, **k):
        Path(ruta).parent.mkdir(parents=True, exist_ok=True)
        Path(ruta).write_text(str(len(filas)), encoding="utf-8")
        if guardar_filas is not None:
            guardar_filas[str(ruta)] = [dict(f) for f in filas]
        return Path(ruta)

    monkeypatch.setattr("vantia.tandas.excel_cliente.escribir_excel_cliente", escribir)
    job_id = "t" + datetime.now().strftime("%f")
    J.jobs[job_id] = {"id": job_id, "status": "queued", "logs": [], "result": "", "error": ""}
    if antes:
        antes(J.jobs[job_id])
    ejecutor.run_tanda(job_id, payload or _payload())
    return J.jobs[job_id]


def test_la_tanda_corre_en_orden_y_un_fallo_no_la_detiene(monkeypatch, entorno):
    llamadas = []

    def scrape(datos, export=True):
        llamadas.append((datos["platform"], datos.get("username")))
        if datos["platform"] == "facebook_stories" and datos["username"] == "acme_fb":
            raise RuntimeError("sesión vencida")
        return _carpeta_historias(entorno, f"{datos['username']}_1")

    job = _correr(monkeypatch, scrape, filas_enlaces=lambda p, c, com, extra: [_fila("post", "https://p/" + p["red"])])
    pasos = job["tanda"]["pasos"]
    assert job["status"] == "done"
    assert [p["estado"] for p in pasos] == ["listo", "error", "listo", "listo", "omitido", "listo"]
    assert "sesión vencida" in pasos[1]["detalle"]
    assert [c[0] for c in llamadas] == ["instagram_stories", "facebook_stories", "youtube", "linkedin", "facebook_stories"]
    assert job["tanda"]["resumen"] == {"pendiente": 0, "en_curso": 0, "listo": 4, "error": 1, "omitido": 1, "detenido": 0}


def test_un_solo_excel_por_cliente_en_su_carpeta_fija(monkeypatch, entorno):
    def scrape(datos, export=True):
        return _carpeta_historias(entorno, f"{datos['username']}_{datos['platform']}")

    escritos = {}
    job = _correr(monkeypatch, scrape, payload={"tanda": "Tanda 1", "clientes": [
        {"profile_id": "1", "redes": {"instagram": True, "facebook": True, "youtube": "https://youtu.be/jNQXAC9IVRw"}},
        {"profile_id": "2", "redes": {"facebook": True}},
    ]}, guardar_filas=escritos)
    raiz = Path(job["tanda"]["carpeta"])
    assert raiz.name == "Tanda 1"
    # Tandas/<tanda>/<cliente>/<fecha y hora>/: UN solo Excel por cliente (historias + posts + comentarios)
    (acme,) = list((raiz / "Acme").iterdir())
    (beta,) = list((raiz / "Beta").iterdir())
    fecha = datetime.now().strftime("%Y-%m-%d")
    excel = f"Acme - {fecha}.xlsx"
    assert sorted(p.name for p in acme.iterdir()) == sorted(["Adjuntos historias", excel])  # nada más
    assert sorted(p.name for p in beta.iterdir()) == ["Adjuntos historias", f"Beta - {fecha}.xlsx"]
    # Instagram (001, 002) y Facebook (también 001, 002) siguen numerando de corrido: 001…004,
    # y el número del título coincide con el adjunto.
    filas = escritos[str(acme / excel)]
    titulos = [f["Title"] for f in filas if f["Thread Entry Type"] == "stories"]
    assert titulos == ["001 historia 1", "002 historia 2", "003 historia 1", "004 historia 2"]
    assert sorted(p.name for p in (acme / "Adjuntos historias").iterdir()) == ["001.jpg", "002.jpg", "003.jpg", "004.jpg"]
    # Primero las historias y después el post
    assert [f["Thread Entry Type"] for f in filas] == ["stories"] * 4 + ["post"]
    assert not (entorno / "Historias" / "acme_ig_instagram_stories").exists()           # la carpeta de captura desaparece
    assert [p["resultado"] for p in job["tanda"]["pasos"] if p["cliente_id"] == "1"] == [str(acme / excel)] * 3
    assert not list(raiz.rglob("*.json"))                                               # el estado interno va aparte


def test_duplicar_historias_captura_solo_una_red(monkeypatch, entorno):
    llamadas = []

    def scrape(datos, export=True):
        llamadas.append((datos["platform"], datos["duplicate_stories"]))
        return _carpeta_historias(entorno, "x")

    pedido = {"clientes": [{"profile_id": "1", "duplicar_historias": True, "redes": {"instagram": True, "facebook": True}}]}
    pasos = ejecutor.construir_pasos(pedido, PERFILES, {})
    assert [(p["red"], p["duplicar"]) for p in pasos] == [("instagram", "facebook")]
    job = _correr(monkeypatch, scrape, payload=pedido)
    assert llamadas == [("instagram_stories", True)]
    # solo Facebook marcada: la fuente es Facebook y se duplica en Instagram
    solo_fb = ejecutor.construir_pasos({"clientes": [{"profile_id": "1", "duplicar_historias": True, "redes": {"facebook": True}}]}, PERFILES, {})
    assert [(p["red"], p["duplicar"]) for p in solo_fb] == [("facebook", "instagram")]
    # sin duplicar: las dos, cada una por su cuenta
    ambas = ejecutor.construir_pasos({"clientes": [{"profile_id": "1", "redes": {"instagram": True, "facebook": True}}]}, PERFILES, {})
    assert [(p["red"], p["duplicar"]) for p in ambas] == [("instagram", ""), ("facebook", "")]


def test_sin_historias_activas_no_es_un_error(monkeypatch, entorno, tmp_path):
    from vantia.tandas import excel_cliente
    monkeypatch.setattr(excel_cliente, "leer_filas_mention", lambda ruta: [])
    job = _correr(monkeypatch, lambda d, export=True: _carpeta_historias(entorno, "vacia"),
                  payload={"clientes": [{"profile_id": "1", "redes": {"instagram": True}}]})
    paso = job["tanda"]["pasos"][0]
    assert paso["estado"] == "listo" and "Sin historias" in paso["detalle"] and paso["resultado"] == ""


def test_detener_cancela_los_pasos_siguientes(monkeypatch, entorno):
    jobs_vistos = []

    def scrape(datos, export=True):
        jobs_vistos[0]["stop_requested"] = True  # el operador pulsa Detener durante el primer paso
        return _carpeta_historias(entorno, "a")

    resultado = _correr(monkeypatch, scrape, antes=jobs_vistos.append)
    estados = [p["estado"] for p in resultado["tanda"]["pasos"]]
    assert estados[0] == "listo" and estados[1] == "detenido" and "detenido" in estados


def test_post_sin_comentarios_se_entrega_igual(monkeypatch, entorno):
    def scrape(datos, export=True):
        raise RuntimeError("El scraper no generó el archivo de salida esperado (x.csv).")

    recibido = {}

    def filas(paso, csv_com, comunidad, extra):
        recibido["csv"] = csv_com
        return [_fila("post", "https://p/solo")]

    job = _correr(monkeypatch, scrape, filas_enlaces=filas,
                  payload={"clientes": [{"profile_id": "1", "redes": {"youtube": "https://youtu.be/jNQXAC9IVRw"}}]})
    paso = job["tanda"]["pasos"][0]
    assert paso["estado"] == "listo" and paso["resultado"].endswith(".xlsx")
    assert recibido["csv"] is None and "Sin comentarios" in paso["detalle"]


# ── Excel de verdad: post + comentarios de YouTube ────────────────────────

def test_excel_combinado_youtube_agrupa_comentarios_bajo_su_post(tmp_path):
    from openpyxl import load_workbook
    from vantia.exporters import create_combined_posts_comments_export

    filas = pub.construir_filas(
        "youtube", ["https://youtu.be/jNQXAC9IVRw"], "K",
        consultar_youtube=lambda ids, key: {"jNQXAC9IVRw": {"autor": "Canal", "fecha": "2026-10-09 10:00:00",
                                                           "texto": "Titulo del video\nDescripcion", "titulo": "Titulo del video",
                                                           "likes": 5, "comentarios_count": 2}})
    posts_csv = pub.escribir_csv_posts(filas, tmp_path / "posts.csv")
    com = tmp_path / "com.csv"
    with com.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["video_id", "video_url", "tipo", "comment_id", "comment_url", "autor", "perfil_url", "texto", "fecha", "likes", "respuestas_count", "extraido_en"])
        for i in (1, 2):
            w.writerow(["jNQXAC9IVRw", "https://www.youtube.com/watch?v=jNQXAC9IVRw", "comentario", f"c{i}",
                        f"https://www.youtube.com/watch?v=jNQXAC9IVRw&lc=c{i}", f"Persona {i}", "", f"comentario {i}",
                        "2026-10-09 11:00:00", 0, 0, "2026-10-09 12:00:00"])
    salida = tmp_path / "out.xlsx"
    create_combined_posts_comments_export(posts_csv, com, "youtube", "youtube", salida, "1", "Q", "2", {}, False, [], False)
    ws = load_workbook(salida).active
    ix = {c.value: i for i, c in enumerate(ws[9])}
    filas_x = list(ws.iter_rows(min_row=10, values_only=True))
    assert [f[ix["Thread Entry Type"]] for f in filas_x] == ["post", "share", "share"]
    assert filas_x[0][ix["Title"]] == "Titulo del video"
    assert filas_x[1][ix["Title"]] == "Titulo del video"  # el comentario hereda el título del post
    assert filas_x[0][ix["Page Type"]] == "youtube" and filas_x[0][ix["Domain"]] == "youtube.com"
    assert len({f[ix["Resource Id"]] for f in filas_x}) == 3


def test_excel_del_cliente_resalta_solo_posts_con_comentarios(tmp_path):
    from openpyxl import load_workbook
    from vantia.tandas import excel_cliente

    def api(ids, key):
        return {i: {"autor": "Canal", "fecha": "2026-10-09 10:00:00", "texto": f"Titulo {i}", "titulo": f"Titulo {i}",
                    "likes": 1, "comentarios_count": 0} for i in ids}

    filas = pub.construir_filas("youtube", ["https://youtu.be/aaaaaaaaaaa", "https://youtu.be/bbbbbbbbbbb"], "K", consultar_youtube=api)
    posts_csv = pub.escribir_csv_posts(filas, tmp_path / "posts.csv")
    com = tmp_path / "com.csv"
    with com.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["video_id", "video_url", "tipo", "comment_id", "comment_url", "autor", "perfil_url", "texto", "fecha", "likes", "respuestas_count", "extraido_en"])
        for i in (1, 2):
            w.writerow(["aaaaaaaaaaa", "https://www.youtube.com/watch?v=aaaaaaaaaaa", "comentario", f"c{i}", "u", f"P{i}", "", f"texto {i}", "2026-10-09 11:00:00", 0, 0, "2026-10-09 12:00:00"])
    posts = excel_cliente.filas_posts_y_comentarios(posts_csv, com, "youtube", "1", "Q", {}, False, [], False)
    historias = [{"Thread Entry Type": "stories", "Title": "Historia 1", "Url": "https://s/1", "Thread URL": "https://s/1", "Resource Id": "H1"}]
    destino = excel_cliente.escribir_excel_cliente(tmp_path / "cliente.xlsx", historias + posts, "1", "Q", "2")
    ws = load_workbook(destino).active
    ix = {c.value: i + 1 for i, c in enumerate(ws[9])}
    filas_xlsx = range(10, 15)  # 1 historia + post con 2 comentarios + post sin comentarios
    entrada = [ws.cell(r, ix["Thread Entry Type"]).value for r in filas_xlsx]
    assert entrada == ["stories", "post", "share", "share", "post"]
    relleno = [ws.cell(r, ix["Title"]).fill.fill_type for r in filas_xlsx]
    assert relleno == [None, "solid", None, None, None]  # solo el post que tiene comentarios


def test_cuenta_sin_historias_publicadas_no_marca_error(monkeypatch, entorno):
    def scrape(datos, export=True):
        raise RuntimeError("No encontré el anillo de historias activas para 'acme_fb'. Verifica que la cuenta tenga historias.")

    job = _correr(monkeypatch, scrape, payload={"clientes": [{"profile_id": "1", "redes": {"facebook": True}}]})
    paso = job["tanda"]["pasos"][0]
    assert paso["estado"] == "listo" and "Sin historias" in paso["detalle"]


def test_excel_abierto_en_excel_pasa_a_un_archivo_alterno(monkeypatch, tmp_path):
    from vantia.tandas import excel_cliente

    intentos = []

    def escribir(ruta, filas, *a, **k):
        intentos.append(Path(ruta).name)
        if Path(ruta).name.endswith("tanda.xlsx"):
            raise PermissionError("[WinError 5] Acceso denegado")  # Excel lo tiene abierto
        Path(ruta).write_text(str(len(filas)), encoding="utf-8")
        return Path(ruta)

    monkeypatch.setattr(excel_cliente, "escribir_excel_cliente", escribir)
    monkeypatch.setattr(ejecutor.time, "sleep", lambda s: None)
    cliente = ejecutor.ExcelCliente(tmp_path, {"id": "1", "name": "Acme"})
    cliente.excel = cliente.carpeta / "Acme - tanda.xlsx"
    salida = cliente.agregar([_fila("post", "https://p/1")])
    assert salida.name == "Acme - tanda (2).xlsx" and salida.read_text() == "1"
    assert intentos[:4] == ["Acme - tanda.xlsx"] * 4          # reintentó antes de rendirse
    # los pasos siguientes siguen escribiendo en el alterno, con todo lo acumulado
    assert cliente.agregar([_fila("post", "https://p/2")]).read_text() == "2"


def test_publicacion_de_comunidad_se_captura_como_post_con_sus_comentarios(monkeypatch, entorno):
    from vantia.tandas import youtube_comunidad as yc

    llamadas = []
    info = {"post_id": "UgkxPOST0000000000000", "autor": "Banco", "texto": "Texto del post", "antiguedad": "hace 2 meses",
            "likes": 4, "comentarios_count": 1}
    com = [{"comment_id": "c1", "autor": "@ana", "channel_id": "UC1", "texto": "hola", "antiguedad": "hace 1 día",
            "likes": 2, "respuestas_count": 0}]
    monkeypatch.setattr(yc, "capturar", lambda url, maximo: (info, com))
    recibido = {}

    def filas(paso, csv_com, comunidad, extra):
        recibido.update(csv=csv_com, comunidad=comunidad, extra=extra)
        return [_fila("post", paso["urls"][0])]

    job = _correr(monkeypatch, lambda d, export=True: llamadas.append(d) or Path("x.csv"), filas_enlaces=filas,
                  payload={"clientes": [{"profile_id": "1", "redes": {
                      "youtube": "https://www.youtube.com/post/UgkxPOST0000000000000"}}]})
    paso = job["tanda"]["pasos"][0]
    assert llamadas == []                                    # no se llama al scraper de videos
    assert paso["estado"] == "listo" and paso["detalle"] == ""
    assert recibido["csv"] is None and recibido["comunidad"] == {"https://www.youtube.com/post/UgkxPOST0000000000000": info}
    assert recibido["extra"][0]["texto"] == "hola" and recibido["extra"][0]["video_url"] == "https://www.youtube.com/post/UgkxPOST0000000000000"
    assert recibido["extra"][0]["fecha"][:4].isdigit()


def test_enlace_de_youtube_irreconocible_se_avisa(monkeypatch, entorno):
    job = _correr(monkeypatch, lambda d, export=True: Path("x.csv"),
                  payload={"clientes": [{"profile_id": "1", "redes": {"youtube": "https://www.youtube.com/channel/UCxxxx"}}]})
    assert "no reconocido" in job["tanda"]["pasos"][0]["detalle"]


def test_fila_del_post_de_comunidad_lleva_los_datos_de_la_pagina():
    info = {"post_id": "UgkxPOST0000000000000", "autor": "Banco", "texto": "Texto del post", "antiguedad": "hace 2 meses",
            "likes": 4, "comentarios_count": 3}
    url = "https://www.youtube.com/post/UgkxPOST0000000000000"
    fila = pub.construir_filas("youtube", [url], "K", consultar_youtube=lambda i, k: {}, info_comunidad={url: info})[0]
    assert (fila["autor"], fila["texto"], fila["likes"], fila["comentarios_count"]) == ("Banco", "Texto del post", 4, 3)
    assert fila["url"] == url and fila["fecha"][:2] == "20"
    sin_datos = pub.construir_filas("youtube", [url], "K", consultar_youtube=lambda i, k: {})[0]
    assert "no se pudo leer" in sin_datos["texto"]


# ── youtube_comunidad.py: lectura de la página y paginación ───────────────

def _html_post(token="TOKEN1"):
    import json as _json
    datos = {"contents": {"post": {"backstagePostRenderer": {
        "postId": "UgkxPOST0000000000000",
        "authorText": {"runs": [{"text": "Banco Capital"}]},
        "contentText": {"runs": [{"text": "Disfruta tu "}, {"text": "jubilación"}]},
        "publishedTimeText": {"runs": [{"text": "hace 2 meses"}]},
        "voteCount": {"simpleText": "1,2 K"},
    }}, "comments": {"continuationItemRenderer": {"continuationEndpoint": {"continuationCommand": {"token": token}}}}}}
    return ('<script>var ytInitialData = ' + _json.dumps(datos) + ';</script>'
            '"INNERTUBE_API_KEY":"KEY123" "INNERTUBE_CLIENT_VERSION":"2.2026" "visitorData":"VIS"')


def _respuesta(ids, siguiente=None, total="3"):
    hilos = [{"commentThreadRenderer": {"commentViewModel": {"commentViewModel": {"commentId": i}}}} for i in ids]
    if siguiente:
        hilos.append({"continuationItemRenderer": {"continuationEndpoint": {"continuationCommand": {"token": siguiente}}}})
    return {
        "onResponseReceivedEndpoints": [
            {"reloadContinuationItemsCommand": {"slot": "RELOAD_CONTINUATION_SLOT_HEADER", "continuationItems": [
                {"commentsHeaderRenderer": {"countText": {"runs": [{"text": total}, {"text": " comentarios"}]}}}]}},
            {"reloadContinuationItemsCommand": {"slot": "RELOAD_CONTINUATION_SLOT_BODY", "continuationItems": hilos}},
        ],
        "frameworkUpdates": {"entityBatchUpdate": {"mutations": [{"payload": {"commentEntityPayload": {
            "properties": {"commentId": i, "content": {"content": f"texto {i}"}, "publishedTime": "hace 3 días"},
            "author": {"displayName": f"@{i}", "channelId": f"UC{i}"},
            "toolbar": {"likeCountNotliked": "7", "replyCount": ""}}}} for i in ids]}},
    }


def test_comunidad_lee_el_post_y_pagina_los_comentarios():
    import json as _json
    from vantia.tandas import youtube_comunidad as yc

    pedidos = []

    def pedir(url, datos=None, timeout=25):
        pedidos.append((url, datos))
        if datos is None:
            return _html_post()
        token = _json.loads(datos)["continuation"]
        return _json.dumps(_respuesta(["a", "b"], "TOKEN2") if token == "TOKEN1" else _respuesta(["c"]))

    info, comentarios = yc.capturar("https://www.youtube.com/post/UgkxPOST0000000000000", 10, pausa=0, pedir=pedir)
    assert (info["autor"], info["texto"], info["likes"], info["antiguedad"]) == ("Banco Capital", "Disfruta tu jubilación", 1200, "hace 2 meses")
    assert info["comentarios_count"] == 3
    assert [c["comment_id"] for c in comentarios] == ["a", "b", "c"]
    assert comentarios[0]["likes"] == 7 and comentarios[0]["autor"] == "@a"
    assert "key=KEY123" in pedidos[1][0]
    filas = yc.filas_comentarios("https://www.youtube.com/post/UgkxPOST0000000000000", info, comentarios)
    assert filas[0]["comment_url"].endswith("?lc=a") and filas[0]["perfil_url"].endswith("/channel/UCa")
    # el tope corta la paginación
    _, pocos = yc.capturar("https://www.youtube.com/post/UgkxPOST0000000000000", 2, pausa=0, pedir=pedir)
    assert [c["comment_id"] for c in pocos] == ["a", "b"]


def test_comunidad_enlace_invalido_y_utilidades():
    from vantia.tandas import youtube_comunidad as yc
    from datetime import datetime

    with pytest.raises(ValueError):
        yc.capturar("https://www.youtube.com/watch?v=jNQXAC9IVRw")
    with pytest.raises(RuntimeError):
        yc.leer_publicacion("<html>sin datos</html>")
    ahora = datetime(2026, 10, 9, 12, 0, 0)
    assert yc.fecha_aproximada("hace 2 meses", ahora) == "2026-08-10 12:00:00"
    assert yc.fecha_aproximada("3 days ago", ahora) == "2026-10-06 12:00:00"
    assert yc.fecha_aproximada("hace 1 año", ahora) == "2025-10-09 12:00:00"
    assert yc.fecha_aproximada("", ahora) == ""
    assert [yc.conteo(x) for x in ("4", "1,2 K", "62 k", "1,5 M", "2 mil", "")] == [4, 1200, 62000, 1500000, 2000, 0]


def test_fechas_iso_utc_pasan_a_hora_de_colombia():
    from vantia.tandas.excel_cliente import _fecha_colombia

    assert _fecha_colombia("2024-12-29T20:21:01Z") == "2024-12-29 15:21:01"
    assert _fecha_colombia("2026-10-09 10:00:00") == "2026-10-09 10:00:00"
    assert _fecha_colombia("") == ""


# ── historial: no repetir lo capturado en tandas anteriores ───────────────

def _comentario(texto, hilo="https://p/1"):
    return {"Thread Entry Type": "share", "Url": hilo, "Thread URL": hilo, "Author": "ana",
            "Date": "2026-10-09 10:00:00", "Full Text": texto, "Resource Id": "R" + texto}


def _pedido_youtube():
    return {"clientes": [{"profile_id": "1", "redes": {"youtube": "https://youtu.be/jNQXAC9IVRw"}}]}


def test_segunda_tanda_solo_trae_los_comentarios_nuevos(monkeypatch, entorno):
    scrape = lambda datos, export=True: None
    primera = _correr(monkeypatch, scrape, payload=_pedido_youtube(),
                      filas_enlaces=lambda p, c, com, extra: [_fila("post", "https://p/1"), _comentario("uno"), _comentario("dos")])
    assert Path(primera["tanda"]["pasos"][0]["resultado"]).read_text() == "3"

    segunda = _correr(monkeypatch, scrape, payload=_pedido_youtube(),
                      filas_enlaces=lambda p, c, com, extra: [_fila("post", "https://p/1"), _comentario("uno"), _comentario("dos"), _comentario("tres")])
    paso = segunda["tanda"]["pasos"][0]
    assert Path(paso["resultado"]).read_text() == "2"         # el post como encabezado + el comentario nuevo
    assert "2 comentarios" in paso["detalle"] and paso["repetidos"] == {"comentarios": 2}


def test_tanda_sin_nada_nuevo_no_genera_excel_ni_adjuntos(monkeypatch, entorno):
    pedido = {"clientes": [{"profile_id": "1", "redes": {"instagram": True}}]}
    scrape = lambda datos, export=True: _carpeta_historias(entorno, "ig")
    _correr(monkeypatch, scrape, payload=pedido)
    segunda = _correr(monkeypatch, scrape, payload=pedido)
    paso = segunda["tanda"]["pasos"][0]
    assert paso["estado"] == "listo" and paso["resultado"] == "" and "ya estaban capturadas" in paso["detalle"]
    assert not (entorno / "Historias" / "ig").exists()                       # la captura repetida se borra


def test_omitir_repetidos_desactivado_vuelve_a_capturar_todo(monkeypatch, entorno):
    pedido = {"clientes": [{"profile_id": "1", "redes": {"instagram": True}}]}
    scrape = lambda datos, export=True: _carpeta_historias(entorno, "ig")
    _correr(monkeypatch, scrape, payload=pedido)
    otra = _correr(monkeypatch, scrape, payload={**pedido, "omitir_repetidos": False})
    paso = otra["tanda"]["pasos"][0]
    assert paso["resultado"].endswith(".xlsx") and not paso.get("repetidos")


def test_historial_es_por_cliente(monkeypatch, entorno):
    scrape = lambda datos, export=True: _carpeta_historias(entorno, "ig")
    _correr(monkeypatch, scrape, payload={"clientes": [{"profile_id": "1", "redes": {"instagram": True}}]})
    # Mismas filas falsas para otro cliente (mismas URL): no deben considerarse repetidas
    otro = _correr(monkeypatch, lambda d, export=True: _carpeta_historias(entorno, "ig"),
                   payload={"clientes": [{"profile_id": "2", "redes": {"facebook": True}}]})
    assert otro["tanda"]["pasos"][0]["resultado"].endswith(".xlsx")


def test_adjuntos_de_historias_repetidas_se_descartan(tmp_path):
    origen = tmp_path / "captura"
    origen.mkdir()
    for nombre in ("001 a.jpg", "002 b.jpg", "003 c.jpg"):
        (origen / nombre).write_text("x", encoding="utf-8")
    ejecutor._guardar_adjuntos(origen, tmp_path / "destino", "Instagram", {0, 2}, 3)
    assert [p.name for p in (tmp_path / "destino").iterdir()] == ["002 b.jpg"]

    # Historias duplicadas en la otra red: 6 filas para 3 adjuntos; solo se descarta si sus dos filas se omitieron
    origen = tmp_path / "captura2"
    origen.mkdir()
    for nombre in ("001 a.jpg", "002 b.jpg", "003 c.jpg"):
        (origen / nombre).write_text("x", encoding="utf-8")
    ejecutor._guardar_adjuntos(origen, tmp_path / "destino2", "Instagram", {0, 3, 2, 5}, 6)
    assert [p.name for p in (tmp_path / "destino2").iterdir()] == ["002 b.jpg"]

    # Si las cantidades no cuadran se conserva todo (mejor un repetido que perder una historia)
    origen = tmp_path / "captura3"
    origen.mkdir()
    for nombre in ("001 a.jpg", "002 b.jpg"):
        (origen / nombre).write_text("x", encoding="utf-8")
    ejecutor._guardar_adjuntos(origen, tmp_path / "destino3", "Instagram", {0}, 3)
    assert len(list((tmp_path / "destino3").iterdir())) == 2


def test_instagram_no_vuelve_a_descargar_lo_que_ya_salio(monkeypatch, entorno):
    """Con «Omitir», Instagram recibe una función que reconoce las historias ya capturadas
    (para no descargarlas ni analizarlas); sin «Omitir» no la recibe."""
    pedido = {"clientes": [{"profile_id": "1", "redes": {"instagram": True}}]}
    recibidas = []

    def scrape(datos, export=True):
        recibidas.append(datos.get("ya_capturada"))
        return _carpeta_historias(entorno, "ig")

    _correr(monkeypatch, scrape, payload=pedido)
    ya = recibidas[-1]
    # (las filas falsas del entorno usan https://x/<carpeta>/<n>)
    assert ya("https://x/ig/1") and ya("x/ig/2/") and not ya("https://x/ig/3")
    _correr(monkeypatch, scrape, payload={**pedido, "omitir_repetidos": False})
    assert recibidas[-1] is None


def test_video_de_youtube_borrado_o_privado_no_genera_fila():
    filas = pub.construir_filas(
        "youtube", ["https://youtu.be/AAAAAAAAAAA", "https://youtu.be/jNQXAC9IVRw"], api_key="K",
        consultar_youtube=lambda ids, key: {"jNQXAC9IVRw": {"titulo": "Me at the zoo", "fecha": "2005-04-23 22:31:52"}})
    assert [f["post_id"] for f in filas] == ["jNQXAC9IVRw"]
    # Sin API Key no se puede saber: se conserva la fila (como antes).
    sin_api = pub.construir_filas("youtube", ["https://youtu.be/AAAAAAAAAAA"], consultar_youtube=lambda ids, key: {})
    assert len(sin_api) == 1


# ── Un Excel por carga (Project Id) y alerta de carga pequeña ─────────────

PERFILES_ENEL = {
    "ec": {"id": "ec", "name": "Energia Andina", "project_id": "1000000003", "instagram": {"username": "energiaandina"}, "facebook": {"username": "EnergiaAndina"}},
    "ex": {"id": "ex", "name": "Energia X", "project_id": "1000000003", "instagram": {"username": "energiax"}, "facebook": {"username": "energiaxco"}},
    "otro": {"id": "otro", "name": "Otro", "project_id": "999", "instagram": {"username": "otro"}, "facebook": {"username": "otro"}},
}


def test_clientes_con_el_mismo_project_id_van_en_un_solo_excel(monkeypatch, entorno):
    monkeypatch.setattr(ejecutor, "load_profiles", lambda: {"profiles": PERFILES_ENEL})
    escritos = {}
    job = _correr(monkeypatch, lambda datos, export=True: _carpeta_historias(entorno, f"{datos['username']}_{datos['platform']}"),
                  payload={"tanda": "Tanda 5", "clientes": [
                      {"profile_id": "ec", "redes": {"instagram": True}},
                      {"profile_id": "ex", "redes": {"instagram": True}},
                      {"profile_id": "otro", "redes": {"instagram": True}}]}, guardar_filas=escritos)
    raiz = Path(job["tanda"]["carpeta"])
    assert sorted(p.name for p in raiz.iterdir() if p.is_dir()) == ["Energia Andina + Energia X", "Otro"]
    (resumen_txt,) = [p for p in raiz.iterdir() if p.is_file()]                      # el resumen de la tanda, junto a las carpetas
    assert resumen_txt.name.startswith("Resumen Tanda 5 - ") and resumen_txt.suffix == ".txt"
    texto = resumen_txt.read_text(encoding="utf-8-sig")
    assert texto.startswith("TANDA 5\n") and "* ENERGIA ANDINA + ENERGIA X:" in texto and "* OTRO:" in texto
    assert texto.rstrip().endswith("Revisar el LK de todos los clientes de esta tanda")
    (enel,) = list((raiz / "Energia Andina + Energia X").iterdir())
    excel = next(enel.glob("*.xlsx"))
    assert excel.name.startswith("Energia Andina + Energia X - ")
    titulos = [f["Title"] for f in escritos[str(excel)]]
    assert titulos == ["001 historia 1", "002 historia 2", "003 historia 1", "004 historia 2"]  # de corrido entre los dos clientes
    assert len(list((enel / "Adjuntos historias").iterdir())) == 4


def _excel_con(filas):
    e = ejecutor.ExcelCliente(Path("."), {"name": "Acme"})
    e.filas = filas
    return e


def test_contenidos_cuenta_historias_una_vez_y_posts_sin_comentarios():
    filas = [_fila("stories", "https://instagram.com/s/1", "001 a"), _fila("stories", "https://facebook.com/s/1", "001 a"),  # copia a FB
             _fila("stories", "https://instagram.com/s/2", "002 b"), _fila("post", "https://p/1"),
             _fila("share", "https://p/1#c1"), _fila("share", "https://p/1#c2")]
    assert _excel_con(filas).contenidos() == 3   # 2 historias + 1 post (los comentarios no cuentan)


def test_alerta_de_carga_pequena_solo_recomienda():
    pequena = _excel_con([_fila("stories", "u1", "001 a"), _fila("stories", "u2", "002 b")])
    grande = _excel_con([_fila("stories", f"u{i}", f"{i:03d} x") for i in range(1, 9)])
    vacia = _excel_con([])
    alertas = ejecutor.alertas_de_carga_pequena([pequena, grande, vacia], 3)
    assert len(alertas) == 1 and alertas[0]["contenidos"] == 2
    assert "únicamente 2 publicaciones" in alertas[0]["mensaje"] and "carga manual" in alertas[0]["mensaje"]
    assert ejecutor.alertas_de_carga_pequena([pequena], 0) == []          # 0 = sin alerta
    assert ejecutor.umbral_carga_manual({}) == 3 and ejecutor.umbral_carga_manual({"tandas": {"umbral_carga_manual": "5"}}) == 5


def test_la_tanda_avisa_la_carga_pequena_y_genera_el_excel_igual(monkeypatch, entorno):
    job = _correr(monkeypatch, lambda datos, export=True: _carpeta_historias(entorno, "ig"),
                  payload={"clientes": [{"profile_id": "1", "redes": {"instagram": True}}]})
    (alerta,) = job["tanda"]["alertas"]
    assert alerta["contenidos"] == 2 and Path(alerta["excel"]).exists()
    assert any(linea.startswith("💡") for linea in job["logs"])


def test_comentario_de_tiktok_sin_enlace_del_video_queda_bajo_su_post(tmp_path):
    post = "https://www.tiktok.com/@alcaldiapopayan/video/7695617138047913236"
    filas = [
        {"video_url": "", "comment_url": "https://m.tiktok.com/v/7695617138047913236.html?_d=x&comment_author_id=1", "texto": "a"},
        {"video_url": post, "comment_url": post + "?comment_id=9", "texto": "b"},
        {"video_url": "", "comment_url": "https://m.tiktok.com/v/1111111111111111111.html", "texto": "c"},  # video ajeno: no se toca
    ]
    ruta = ejecutor._unir_comentarios_csv(None, filas, tmp_path / "c.csv", [post])
    with ruta.open(encoding="utf-8-sig") as f:
        unidas = list(csv.DictReader(f))
    assert [u["video_url"] for u in unidas] == [post, post, ""]


def test_tiktok_toda_salida_lleva_el_enlace_del_video():
    from vantia.config import load_module
    from vantia.jobs import SCRAPERS

    tt = load_module("tt_salida", SCRAPERS["tiktok"]["path"])
    capturados = {"1": {"comment_id": "1", "usuario": "ana", "texto": "hola qué tal", "autor": "Ana"}}
    (fila,) = tt.resultados_del_video(capturados, "7695617138047913236", "https://www.tiktok.com/@x/video/7695617138047913236")
    assert fila["video_url"].endswith("/video/7695617138047913236") and fila["video_id"] == "7695617138047913236"


def test_si_instagram_limita_la_cuenta_no_se_insiste_en_el_resto_de_la_tanda(monkeypatch, entorno):
    """Tras un 429/500 persistente, las demás cuentas de Instagram van directo a Facebook."""
    perfiles = {
        "a": {"id": "a", "name": "A", "instagram": {"username": "aaa"}, "facebook": {"username": "aaa"}, "cuentas": {}},
        "b": {"id": "b", "name": "B", "instagram": {"username": "bbb"}, "facebook": {"username": "bbb"}, "cuentas": {}},
    }
    monkeypatch.setattr(ejecutor, "load_profiles", lambda: {"profiles": perfiles})
    llamadas = []

    def scrape(datos, export=True):
        llamadas.append(datos["platform"])
        if datos["platform"] == "instagram_stories":
            raise RuntimeError("Instagram respondió HTTP 429 en https://www.instagram.com/api/v1/...")
        return _carpeta_historias(entorno, f"{datos['username']}_{len(llamadas)}")

    job = _correr(monkeypatch, scrape, payload={"clientes": [
        {"profile_id": "a", "redes": ["instagram", "facebook"]}, {"profile_id": "b", "redes": ["instagram", "facebook"]}]})
    assert llamadas == ["instagram_stories", "facebook_stories", "facebook_stories"]   # B ya no intenta Instagram
    assert all(p["estado"] == "listo" for p in job["tanda"]["pasos"]), [(p["estado"], p["detalle"]) for p in job["tanda"]["pasos"]]


def test_limpia_carpetas_de_captura_vacias_de_esta_tanda(tmp_path):
    vacia = tmp_path / "Instagram" / "cuenta_1"
    vacia.mkdir(parents=True)
    con_archivo = tmp_path / "Instagram" / "cuenta_2"
    con_archivo.mkdir()
    (con_archivo / "001.jpg").write_text("x")
    ejecutor.limpiar_capturas_vacias(tmp_path, desde=0)
    assert not vacia.exists() and con_archivo.exists()
