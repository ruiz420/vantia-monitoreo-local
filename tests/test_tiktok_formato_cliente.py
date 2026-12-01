"""TikTok en el Excel del cliente, con el formato del archivo de referencia (export de la plataforma):
post con Title = primera frase y Snippet/Full Text = descripción completa; comentarios con el Title del post y su enlace
`<video>?comment_id=<id>`."""
import csv

from vantia.config import SCRAPERS_ROOT, load_module
from vantia.tandas import excel_cliente, publicaciones as pub

scraper = load_module("tiktok_formato_test", SCRAPERS_ROOT / "TikTok Comments Scraper" / "tiktok_comments_scraper_v2.py")

VIDEO = "7704149320358055189"
URL_VIDEO = f"https://www.tiktok.com/@alcaldiapopayan/video/{VIDEO}"
DESCRIPCION = ("¡En Popayán no desperdiciamos ni una gota de agua potable! 🙌🏻 Utilizamos agua subterránea para el riego de jardines "
               "y reforzamos los controles contra el despilfarro y el uso ilegal.")


def test_el_enlace_del_comentario_es_el_del_video_con_comment_id():
    comentario = {"cid": "7704284191181177606", "text": "AMENN", "digg_count": 1, "create_time": 1793778336,
                  "user": {"unique_id": "renovado", "nickname": "Renovado por DIOS."},
                  "share_info": {"url": "https://m.tiktok.com/v/7704149320358055189.html?_d=x&share_comment_id=1&u_code=y"}}
    assert scraper.parsear_comentario(comentario, VIDEO, URL_VIDEO)["comment_url"] == f"{URL_VIDEO}?comment_id=7704284191181177606"
    # la URL pegada puede traer parámetros de compartir: el enlace queda limpio
    sucio = f"{URL_VIDEO}?is_from_webapp=1&sender_device=pc"
    assert scraper.parsear_comentario(comentario, VIDEO, sucio)["comment_url"] == f"{URL_VIDEO}?comment_id=7704284191181177606"
    # sin URL del video se usa el enlace de compartir como último recurso
    assert "share_comment_id" in scraper.parsear_comentario(comentario, VIDEO, "")["comment_url"]


def test_excel_del_cliente_con_post_y_comentarios_de_tiktok(tmp_path):
    info = {"descripcion": DESCRIPCION, "autor": "alcaldiapopayan", "fecha_unix": 1793732045, "likes": 120, "comentarios": 2, "compartidos": 3}
    filas_post = pub.construir_filas("tiktok", [URL_VIDEO], consultar_tiktok=lambda u: {}, info_tiktok={VIDEO: info})
    posts_csv = pub.escribir_csv_posts(filas_post, tmp_path / "posts.csv")
    comentario = scraper.parsear_comentario({"cid": "7704284191181177606", "text": "AMENN", "digg_count": 1, "create_time": 1793778336,
                                             "user": {"unique_id": "renovado", "nickname": "Renovado por DIOS."}}, VIDEO, URL_VIDEO)
    comentario.update({"video_id": VIDEO, "video_url": URL_VIDEO, "seguidores": 234, "extraido_en": "2026-11-05 10:00:00"})
    com_csv = tmp_path / "comentarios.csv"
    with com_csv.open("w", newline="", encoding="utf-8-sig") as f:
        escritor = csv.DictWriter(f, fieldnames=scraper.CAMPOS_CSV)
        escritor.writeheader()
        escritor.writerow({k: comentario.get(k, "") for k in scraper.CAMPOS_CSV})

    filas = excel_cliente.filas_posts_y_comentarios(posts_csv, com_csv, "tiktok", "1000000004", "(SM) Institucional", {}, False, [], False)
    post, coment = filas[0], filas[1]

    assert post["Snippet"] == DESCRIPCION and post["Full Text"] == DESCRIPCION                  # la descripción completa
    assert post["Title"].strip().startswith("¡En Popayán no desperdiciamos ni una gota de agua potable!")
    assert post["Url"] == URL_VIDEO and post["Thread Entry Type"] == "post" and post["Author"] == "alcaldiapopayan"
    assert post["Query Id"] == "1000000004" and post["Page Type"] == "tiktok" and post["Media Filter"] == "reel"

    assert coment["Title"] == post["Title"]                                                        # el comentario lleva el título de su post
    assert coment["Snippet"] == "AMENN" and coment["Full Text"] == "AMENN"
    assert coment["Url"] == f"{URL_VIDEO}?comment_id=7704284191181177606"
    assert coment["Thread Entry Type"] == "share" and coment["Thread URL"] == URL_VIDEO and coment["Thread Id"] == "7704284191181177606"
    assert coment["Author"] == "Renovado por DIOS." and str(coment["Likes"]) == "1" and coment["Media Filter"] == "comentario"
