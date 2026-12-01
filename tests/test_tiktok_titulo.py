"""Título de un post de TikTok = primera frase de su descripción (no "Video de TikTok de @usuario" ni la descripción entera)."""
import pytest

from vantia.tandas import excel_cliente, publicaciones as pub

VIDEO = "7704149320358055189"
URL = f"https://www.tiktok.com/@alcaldiapopayan/video/{VIDEO}"


@pytest.mark.parametrize("descripcion,esperado", [
    ("¡En Popayán no desperdiciamos ni una gota de agua potable! 🙌🏻 Utilizamos agua subterránea para el riego de jardines.",
     "¡En Popayán no desperdiciamos ni una gota de agua potable!"),
    ("‼️ Asesinaron a uno de nuestros Policías 🙏🏻. Desde la 1 am estoy en contacto con el Coronel Fajardo.",
     "‼️ Asesinaron a uno de nuestros Policías 🙏🏻."),
    ("Hoy celebramos 135 años de nuestra Policía Nacional🇨🇴. A cada uno de nuestros policías, gracias.",
     "Hoy celebramos 135 años de nuestra Policía Nacional🇨🇴."),
    ("¿Sabías que Popayán renovó 360 colegios? Cuéntanos qué opinas.", "¿Sabías que Popayán renovó 360 colegios?"),
    ("El Dr. Gutiérrez entregó la obra. Luego habló con la comunidad.", "El Dr. Gutiérrez entregó la obra."),     # «Dr.» no corta
    ("Más de 1.000 días haciendo que las cosas pasen. Popayán está mejorando.", "Más de 1.000 días haciendo que las cosas pasen."),
    ("Primera línea\ncon salto y  espacios. Segunda frase.", "Primera línea con salto y espacios."),
    ("#popayan #cerohambre", "#popayan #cerohambre"),
    ("", ""),
])
def test_primera_frase(descripcion, esperado):
    assert pub.primera_frase(descripcion) == esperado


def test_sin_donde_cortar_se_toman_las_primeras_palabras():
    titulo = pub.primera_frase("palabra " * 60)
    assert len(titulo) <= pub.MAX_TITULO + 1 and titulo.endswith("…") and not titulo.endswith(" …")


def test_en_el_excel_el_titulo_es_la_primera_frase_y_el_texto_la_descripcion_completa(tmp_path):
    descripcion = "¡En Popayán no desperdiciamos ni una gota de agua potable! 🙌🏻 Utilizamos agua subterránea para el riego de jardines."
    filas = pub.construir_filas("tiktok", [URL], consultar_tiktok=lambda u: {}, info_tiktok={VIDEO: {"descripcion": descripcion, "autor": "alcaldiapopayan"}})
    posts = pub.escribir_csv_posts(filas, tmp_path / "p.csv")
    fila = excel_cliente.filas_posts_y_comentarios(posts, None, "tiktok", "1", "Q", {}, False, [], False)[0]
    assert fila["Title"] == "¡En Popayán no desperdiciamos ni una gota de agua potable!"
    assert fila["Snippet"] == descripcion and fila["Full Text"] == descripcion
    assert "Video de TikTok" not in fila["Title"]
