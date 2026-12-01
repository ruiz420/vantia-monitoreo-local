"""Facebook: los comentarios que llegan por la red y los que se leen de la pantalla no se repiten (caso real del 12-nov-2026:
10 comentarios salían en 15 filas)."""
from vantia.config import SCRAPERS_ROOT, load_module

fb = load_module("fb_duplicados_test", SCRAPERS_ROOT / "Facebook Comments Scraper" / "facebook_comments_scraper.py")


def _fila(cid, autor, texto, perfil="https://www.facebook.com/x", likes=0, fecha=""):
    return {"item_id": "1", "item_nombre": "https://www.facebook.com/p/1", "item_tipo": "post", "comment_id": cid, "comment_url": "",
            "autor": autor, "perfil_url": perfil, "texto": texto, "fecha": fecha, "likes": likes, "extraido_en": "2026-11-12 00:00:31"}


RED = [_fila("Y29tbWVudDox", "Claudia F", "Excelente cambio", fecha="2026-11-05 10:00:00", likes=2),
       _fila("Y29tbWVudDoy", "Luis G", "María Fernanda Suárez muchos éxitos 🙌"),
       _fila("Y29tbWVudDoz", "Gracia H", "GH. SALUDOS y SALUD. FELICIDADES"),
       _fila("Y29tbWVudDo0", "Maria R", "Felicitaciones 👏👏👏👏🌻"),
       _fila("Y29tbWVudDo1", "Eldi P", "🌟🌟🌟🌟🌟🌟🌟🌟")]
PANTALLA = [_fila("dom_a1", "Claudia F", "Excelente cambio"),
            _fila("dom_a2", "Luis G", "María Fernanda Suárez muchos éxitos"),              # sin el emoji
            _fila("dom_a3", "Gracia H", "GH. SALUDOS y SALUD. FELI"),                      # cortado por «Ver más»
            _fila("dom_a4", "Maria R", "Felicitaciones"),                                  # sin los emojis
            _fila("dom_a6", "Guillermo M", "Mafe muchos éxitos en este nuevo reto"),
            _fila("dom_a7", "Sandra B", "Bienvenida María Fernanda"),
            _fila("dom_a8", "Diana C", "Ayudan a los reportados"),
            _fila("dom_a9", "Mercedes V", "Esperemos que se sienta en casa"),
            _fila("dom_b0", "Lina T", "Felicitaciones mujer adorable")]


def test_caso_real_diez_comentarios_no_quince():
    destino = {}
    fb.agregar_resultados(destino, RED)
    nuevos = fb.agregar_resultados(destino, PANTALLA)
    assert len(destino) == 10 and nuevos == 5
    textos = [r["texto"] for r in destino.values()]
    assert "Felicitaciones 👏👏👏👏🌻" in textos and "Felicitaciones" not in textos   # se queda la copia completa


def test_si_la_pantalla_llega_primero_la_copia_de_red_la_reemplaza():
    destino = {}
    fb.agregar_resultados(destino, PANTALLA[:4])
    nuevos = fb.agregar_resultados(destino, RED[:4])
    assert len(destino) == 4 and nuevos == 0
    assert all(not k.startswith("dom_") for k in destino)                           # quedan los ids reales
    assert destino["Y29tbWVudDox"]["fecha"] == "2026-11-05 10:00:00" and destino["Y29tbWVudDox"]["likes"] == 2


def test_dos_comentarios_distintos_de_la_misma_persona_se_conservan():
    destino = {}
    fb.agregar_resultados(destino, [_fila("Y29tbWVudDox", "Ana", "Felicitaciones")])
    fb.agregar_resultados(destino, [_fila("dom_x", "Ana", "Y además, ¿cuándo abren la sede de Cali?")])
    assert len(destino) == 2


def test_dos_comentarios_reales_iguales_no_se_funden():
    destino = {}
    fb.agregar_resultados(destino, [_fila("Y29tbWVudDox", "Ana", "Felicitaciones"), _fila("Y29tbWVudDoy", "Ana", "Felicitaciones")])
    assert len(destino) == 2                                                       # ids reales distintos: son dos comentarios


def test_la_fecha_emergente_no_es_un_comentario():
    for texto in ("· Quinta, 5 de novembro de 2026 às 10:12", "jueves, 5 de noviembre de 2026", "Thursday, November 5, 2026 at 10:12"):
        assert fb.texto_es_fecha(texto), texto
    for texto in ("Quinta vez que escribo y nadie responde", "Felicitaciones", "El jueves 5 hay reunión"):
        assert not fb.texto_es_fecha(texto), texto


def test_normalizacion_para_comparar():
    assert fb.normalizar_para_comparar("Felicitaciones 👏👏🌻") == fb.normalizar_para_comparar("felicitaciones") == "felicitaciones"
    assert fb.normalizar_para_comparar("María  Suárez!!") == "maria suarez"
