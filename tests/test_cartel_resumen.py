"""Carteles con mucha información (Instagram): un texto corto y entendible, sin fechas, direcciones ni logos."""
from vantia.config import SCRAPERS_ROOT, load_module

analizador = load_module("cartel_resumen_test", SCRAPERS_ROOT / "Instagram Stories Scraper" / "instagram_stories_analyzer.py")


def _item(texto, x0, x1, y0, y1, score=1.0):
    return ([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], texto, score)


# Cartel "Ask a CEO" (1125 x 2000): lo que lee RapidOCR, con sus cajas
CARTEL = [
    _item("ASKACEO", 18, 1065, 3, 258), _item("EN EL MARCO DE: OPENNOVIA +", 60, 590, 233, 268), _item("StartupFriendly", 645, 840, 233, 270),
    _item("MIGUEL", 50, 400, 453, 531), _item("MANRIQUE", 46, 545, 529, 623), _item("GERENTE GENERAL DE PRETECOR", 55, 685, 623, 662, 0.99),
    _item("Pretecor", 150, 535, 762, 859), _item("INNOVACIONES PARA INFRAESTRUCTURA", 76, 535, 867, 890, 0.99),
    _item("Amplificar", 132, 360, 991, 1045, 0.96), _item("el impacto", 127, 370, 1028, 1093, 0.99), _item("Pretecor", 925, 1090, 1033, 1104, 0.98),
    _item("EFECTO", 145, 455, 1172, 1249), _item("COLMENAI", 50, 455, 1237, 1311, 0.97),
    _item("CUANDO ACTIVAR EL ECOSISTEMA", 475, 1085, 1235, 1271, 0.98), _item("MULTIPLICA LA PRODUCTIVIDAD.", 475, 1055, 1269, 1312),
    _item("JUEVES", 205, 340, 1357, 1394), _item("NOV.", 443, 538, 1357, 1396), _item("BUCARAMANGA", 679, 977, 1358, 1394), _item("田", 161, 193, 1369, 1394, 0.89),
    _item("05", 168, 360, 1394, 1522), _item("POLAS OPUESTAS", 657, 954, 1405, 1442), _item("05:00 P.M.", 395, 580, 1418, 1458),
    _item("BUCARAMANGA", 671, 947, 1439, 1472), _item("07:00 P.M.", 395, 579, 1449, 1489, 0.99), _item("CRA 24 #30-01, CAÑAVERAL", 625, 994, 1474, 1504, 0.98),
    _item("CUPOSLIMITADOS", 385, 740, 1570, 1610), _item("TEESPERAMOS", 225, 900, 1625, 1706),
    _item("EN ALIANZA CON:", 745, 917, 1782, 1808), _item("ANDI", 120, 215, 1830, 1880), _item("CÁMARADE", 860, 1010, 1817, 1855),
    _item("COMERCIO DE", 860, 1040, 1843, 1876, 0.99), _item("SANTANDER", 155, 297, 1893, 1919), _item("Creemos on Santander", 860, 1040, 1892, 1909, 0.99),
]

ESPERADO = ("Ask a CEO, Miguel Manrique, Gerente General de Pretecor, Amplificar el impacto, "
            "Efecto Colmena Cuando Activar el Ecosistema Multiplica la Productividad. Cupos Limitados, Te Esperamos")


def test_el_cartel_queda_en_un_texto_entendible():
    assert analizador.texto_de_cartel(CARTEL, 2000.0, []) == ESPERADO


def test_no_quedan_fechas_horas_direcciones_ni_logos():
    texto = analizador.texto_de_cartel(CARTEL, 2000.0, [])
    for sobra in ("JUEVES", "Jueves", "05:00", "07:00", "CRA", "Cra", "POLAS", "Polas", "Bucaramanga", "OPENNOVIA", "Startup", "Andi", "ANDI", "Cámara", "INNOVACIONES"):
        assert sobra not in texto


def test_las_palabras_pegadas_se_separan_y_la_barra_suelta_se_quita():
    texto = analizador.texto_de_cartel(CARTEL, 2000.0, [])
    assert "Ask a CEO" in texto and "Cupos Limitados" in texto and "Te Esperamos" in texto and "Colmena" in texto and "Colmenai" not in texto


def test_un_nombre_de_marca_no_se_parte():
    assert "Pretecor" in analizador.texto_de_cartel(CARTEL, 2000.0, []) and "Pre Te Cor" not in analizador.texto_de_cartel(CARTEL, 2000.0, [])


def test_una_imagen_sencilla_no_es_un_cartel():
    sencilla = [_item("Más de 12.260 hogares", 100, 900, 800, 880), _item("han participado en talleres", 100, 900, 890, 970),
                _item("Popayán está mejorando!", 100, 900, 1100, 1180)]
    assert analizador.texto_de_cartel(sencilla, 2000.0, []) == ""
    assert analizador.texto_de_cartel([], 2000.0, []) == ""


def test_la_imagen_cartel_usa_el_resumen_solo_si_se_pide(monkeypatch, tmp_path):
    lineas = [{"texto": t, "h": 40, "yc": 100 + 50 * n, "score": 1.0} for n, t in enumerate(["Ask a CEO", "Miguel Manrique", "Efecto Colmena"])]

    def falso(ruta, items_out=None):
        if items_out is not None:
            items_out.extend(CARTEL)
        return lineas

    monkeypatch.setattr(analizador, "run_rapid_ocr_lineas", falso)
    monkeypatch.setattr(analizador, "is_good_visual_text", lambda texto: True)
    imagen = tmp_path / "001.jpg"
    from PIL import Image
    Image.new("RGB", (1125, 2000), "white").save(imagen)
    con = analizador.analyze_image_content(imagen, "", "acme", condensar_cartel=True)
    assert con.strategy == "rapidocr_cartel" and con.evidence == ESPERADO
    assert con.summary == analizador.titulo_desde_texto(ESPERADO) and con.summary.startswith("Ask a CEO, Miguel Manrique")
    sin = analizador.analyze_image_content(imagen, "", "acme", condensar_cartel=False)
    assert sin.strategy == "rapidocr" and sin.evidence == "Ask a CEO\nMiguel Manrique\nEfecto Colmena"


def test_solo_instagram_resume_el_cartel_facebook_queda_como_antes(monkeypatch, tmp_path):
    pedidos = []

    def falso(ruta, anterior="", usuario="", condensar_cartel=False):
        pedidos.append(condensar_cartel)
        return analizador.AgentResult("Titulo de prueba", "texto", "rapidocr", True)

    monkeypatch.setattr(analizador, "analyze_image_content", falso)
    monkeypatch.setattr(analizador, "apply_summary_checker", lambda story, r: r)
    for plataforma in ("instagram", "facebook"):
        historia = analizador.StoryItem(1, "acme", 10, "imagen", "u", "1", "https://x/1", 1700000000, tmp_path / "001.jpg", plataforma=plataforma)
        analizador.analizar_media(historia, "")
    assert pedidos == [True, False]
