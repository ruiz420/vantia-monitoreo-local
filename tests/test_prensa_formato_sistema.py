"""Notas de prensa (Menciones por URL) con el formato del sistema de carga (referencia «mentions (12).xlsx»):
Full Text = toda la nota, Author = periodista, Publication Name = medio, Resource Id = MD5 de la URL, contadores en 0."""
import csv
import hashlib
import sys

from vantia.config import BASE_DIR
from vantia.exporters import map_to_mention_export, read_csv_rows_flexible

sys.path.insert(0, str(BASE_DIR / "_sistema"))
import texto_notas  # noqa: E402

URL = "https://lagrannoticia.com/cultura/barranquilla-recibe-la-final-de-la-copa-sudamericana-con-la-alegria-de-su-carnaval"


def _nota(**extra):
    fila = {"url": URL, "red": "web", "dominio": "lagrannoticia.com", "titulo": "Barranquilla recibe la final",
            "texto": "Resumen corto de la nota.", "texto_completo": "Primer párrafo de la nota.\nSegundo párrafo.",
            "autor": "Jorge Medina Rendón", "medio": "La Gran Noticia", "fecha": "2026-11-19 22:03:00"}
    fila.update(extra)
    return map_to_mention_export(fila, "web_mentions", "mention", "2002988680", "Grupo Éxito (V)_Referencias", {})


def test_campos_como_el_sistema():
    m = _nota()
    assert m["Resource Id"] == "daeaf8524299fac204b6721b1963ca07" == hashlib.md5(URL.encode()).hexdigest()
    assert (m["Page Type"], m["Thread Entry Type"], m["Author"], m["Publication Name"]) == ("news", "post", "Jorge Medina Rendón", "La Gran Noticia")
    assert m["Full Text"].startswith("Primer párrafo") and m["Snippet"] == "Resumen corto de la nota."
    assert (m["Full Name"], m["Thread Author"], m["Media Filter"], m["Thread URL"]) == ("", "", "", "")
    assert (m["Country"], m["Continent"], m["Country Code"], m["Location Name"]) == ("Colombia", "South America", "COL", "COL")
    for campo in ("Facebook Comments", "Instagram Followers", "Twitter Tweets", "Impressions", "Latitude", "Engagement Score", "Thread Id"):
        assert m[campo] == 0, campo
    assert m["Checked"] == m["Starred"] == m["Twitter Verified"] == "false"


def test_sin_periodista_ni_texto_completo():
    m = _nota(autor="", texto_completo="")
    assert m["Author"] == "La Gran Noticia" and m["Full Text"] == "Resumen corto de la nota."


def test_las_redes_no_cambian():
    m = map_to_mention_export({"url": "https://www.instagram.com/p/AAA/", "tipo": "post", "texto": "hola", "autor": "cuenta"}, "instagram_posts", "post", "1", "Q", {})
    assert m["Page Type"] == "instagram" and m["Full Name"] == "cuenta" and "Publication Name" not in m


def test_csv_con_texto_largo_no_corre_columnas(tmp_path):
    """Un texto lleno de «;» hacía que el lector adivinara mal el separador y el texto caía en la columna Author."""
    ruta = tmp_path / "m.csv"
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["url", "texto_completo", "autor"])
        w.writeheader()
        w.writerow({"url": URL, "texto_completo": "uno; dos; tres; cuatro;\ncinco; seis; siete;" * 40, "autor": "Ana Pérez"})
    filas = read_csv_rows_flexible(ruta)
    assert filas[0]["autor"] == "Ana Pérez" and "\n" in filas[0]["texto_completo"]


def test_parrafos_pegados_del_medio():
    assert texto_notas.separar_parrafos("en Cartagena.Las imágenes de los secuestradoresEn el lugar. McDonald y iPhone") == \
        "en Cartagena.\nLas imágenes de los secuestradores\nEn el lugar. McDonald y iPhone"


def test_nombre_del_medio_el_que_coincide_con_el_sitio():
    html = ('<meta property="og:site_name" content="CONGRESODIARIO"><title>Grupo Ejemplo - Diario Ejemplo Colombia</title>')
    assert texto_notas.nombre_del_medio(html, "https://estrelladigital.com.co/economia/nota/") == "Diario Ejemplo Colombia"
    html2 = '<meta property="og:site_name" content="HOY DIARIO DEL MAGDALENA - Periódico líder en Noticias">'
    assert texto_notas.nombre_del_medio(html2, "https://hoydiariodelmagdalena.com.co/x") == "HOY DIARIO DEL MAGDALENA"


def test_periodista_y_video_sin_nota():
    html = '<script type="application/ld+json">{"@type":"NewsArticle","author":{"@type":"Person","name":"Anamaria Rodríguez"}}</script>'
    assert texto_notas.periodista(html) == "Anamaria Rodríguez"
    assert texto_notas.periodista('<meta name="author" content="https://medio.com/">') == ""
    assert texto_notas.texto_completo("<p>x</p>" * 50, "https://www.eltiempo.com/videos-eltiempo/nota-123", "t", "r") == ""
