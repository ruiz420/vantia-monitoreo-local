"""Protege la orquestación del modo 'Posts + Comentarios' (REQUISITO 3):
- El mapa de plataformas debe limitarse a donde YA existen Posts y Comentarios
  (Instagram y Facebook); TikTok/YouTube quedan fuera a propósito.
- La extracción de URLs de posts debe leer el mismo formato de exportación
  estándar que ya usa el resto de la app (cabeceras en la fila 9, columna
  "Url"), sin inventar un formato nuevo.
- Si se pide el modo para una plataforma sin ambas capturas, el job debe
  terminar en error con un mensaje claro, sin intentar lanzar un scraper.
- El resultado debe quedar en UN SOLO Excel (posts y comentarios juntos en la
  misma hoja), no en dos exportaciones separadas: el pedido explícito del
  operador es no tener que unir dos archivos a mano.
"""
import csv

import visual_app as va


def test_posts_comments_platform_map_only_has_instagram_and_facebook():
    from vantia.jobs import POSTS_COMMENTS_PLATFORM_MAP

    assert POSTS_COMMENTS_PLATFORM_MAP == {
        "instagram_posts": "instagram_comments",
        "facebook_posts": "facebook",
    }


def test_extract_post_urls_from_xlsx_export(tmp_path):
    from openpyxl import Workbook

    from vantia.jobs import _extract_post_urls_from_export

    xlsx_path = tmp_path / "posts_export.xlsx"
    wb = Workbook()
    ws = wb.active
    headers = ["Query Id", "Query Name", "Date", "Title", "Url", "Author"]
    for col, header in enumerate(headers, start=1):
        ws.cell(row=9, column=col, value=header)
    rows = [
        ["1", "Cliente", "2026-08-01", "Post 1", "https://www.instagram.com/p/AAA/", "cliente"],
        ["1", "Cliente", "2026-08-02", "Post 2", "https://www.instagram.com/p/BBB/", "cliente"],
        ["1", "Cliente", "2026-08-03", "Post 3", "", "cliente"],  # fila sin URL: se ignora
    ]
    for row_idx, row in enumerate(rows, start=10):
        for col_idx, value in enumerate(row, start=1):
            ws.cell(row=row_idx, column=col_idx, value=value)
    wb.save(xlsx_path)

    urls = _extract_post_urls_from_export(xlsx_path)
    assert urls == [
        "https://www.instagram.com/p/AAA/",
        "https://www.instagram.com/p/BBB/",
    ]


def test_extract_post_urls_from_csv_export(tmp_path):
    from vantia.jobs import _extract_post_urls_from_export

    csv_path = tmp_path / "posts_export.csv"
    csv_path.write_text(
        "url,texto\nhttps://www.facebook.com/x/posts/1,hola\n,vacio\n",
        encoding="utf-8-sig",
    )
    urls = _extract_post_urls_from_export(csv_path)
    assert urls == ["https://www.facebook.com/x/posts/1"]


def test_run_posts_then_comments_rejects_unsupported_platform():
    job_id = "test-job-unsupported"
    with va.jobs_lock:
        va.jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "created_at": "2026-01-01T00:00:00",
            "logs": [],
            "result": "",
            "error": "",
        }
    # TikTok no tiene captura de Posts: no debería intentar ejecutar nada,
    # solo marcar el job como error con un mensaje claro.
    va.run_posts_then_comments(job_id, {"platform": "tiktok", "mode": "posts_comments"})
    with va.jobs_lock:
        job = va.jobs[job_id]
    assert job["status"] == "error"
    assert "Instagram y Facebook" in job["error"]


def test_create_combined_posts_comments_export_merges_into_one_file(tmp_path):
    """El Excel final debe traer las filas de posts ('post') y de
    comentarios ('share') juntas en la misma hoja, no en archivos separados."""
    from vantia.exporters import create_combined_posts_comments_export

    posts_csv = tmp_path / "posts_instagram_cliente.csv"
    with posts_csv.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["tipo", "url", "shortcode", "autor", "fecha", "texto", "likes", "comentarios_count", "extraido_en"])
        writer.writeheader()
        writer.writerow({
            "tipo": "reel", "url": "https://www.instagram.com/reel/AAA/", "shortcode": "AAA",
            "autor": "cliente", "fecha": "2026-08-29 20:00:00", "texto": "post de prueba",
            "likes": "10", "comentarios_count": "2", "extraido_en": "2026-08-29 20:05:00",
        })

    comments_csv = tmp_path / "comentarios_instagram.csv"
    with comments_csv.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["post_url", "shortcode", "tipo", "comment_id", "comment_url", "autor", "usuario", "perfil_url", "texto", "fecha", "likes", "respuestas_count", "extraido_en"])
        writer.writeheader()
        for i in range(2):
            writer.writerow({
                "post_url": "https://www.instagram.com/reel/AAA/", "shortcode": "AAA", "tipo": "comentario",
                "comment_id": f"c{i}", "comment_url": f"https://www.instagram.com/p/AAA/#c_{i}",
                "autor": f"user{i}", "usuario": f"user{i}", "perfil_url": f"https://www.instagram.com/user{i}/",
                "texto": f"comentario {i}", "fecha": "2026-08-29 20:10:00", "likes": "1",
                "respuestas_count": "0", "extraido_en": "2026-08-29 20:11:00",
            })

    output_path = tmp_path / "posts_y_comentarios_cliente.xlsx"
    result = create_combined_posts_comments_export(
        posts_csv, comments_csv, "instagram_posts", "instagram_comments", output_path,
        query_id="1", query_name="cliente", project_id="9", profile_meta={"username": "cliente"},
    )

    from openpyxl import load_workbook

    wb = load_workbook(result)
    ws = wb.active
    headers = [cell.value for cell in next(ws.iter_rows(min_row=9, max_row=9))]
    entry_col = headers.index("Thread Entry Type")
    rows = list(ws.iter_rows(min_row=10, values_only=True))

    assert result == output_path
    assert len(rows) == 3  # 1 post + 2 comentarios, en UN solo archivo
    assert rows[0][entry_col] == "reel"  # el contenido es un reel: el sistema de carga lo exige como «reel»
    assert [row[entry_col] for row in rows[1:]] == ["share", "share"]
