"""Generación del Excel/CSV estándar "Mention Data Export".

Extraído de visual_app.py: toma el CSV crudo que cada scraper produce y lo
convierte al formato de 129 columnas que el equipo ya usa (mismas cabeceras,
misma fila 9 de encabezados, mismos metadatos de fila 1-7). No cambia nombres
de columnas ni estructura del archivo — solo mueve el código que lo genera.
"""
import csv
import hashlib
import os
from datetime import datetime
from pathlib import Path

from title_cleaner import clean_csv_titles, clean_row_titles, review_mapped_rows

from vantia.tipos_entrada import es_publicacion, tipo_de_fila
from vantia.config import (
    COLOMBIA_TZ,
    SCRAPERS_ROOT,
    format_export_range_utc,
    generar_resource_id,
    is_blank_or_zero,
    load_module,
    normalize_platform_family,
    parse_export_row_datetime,
    platform_domain,
    profile_value,
    safe_int,
    timestamp,
)


def load_stories_export_schema():
    analyzer_path = SCRAPERS_ROOT / "Instagram Stories Scraper" / "instagram_stories_analyzer.py"
    analyzer = load_module(f"stories_schema_{timestamp()}", analyzer_path)
    return analyzer.MENTION_EXPORT_HEADERS, analyzer.EXPORT_PROJECT_ID, analyzer.EXPORT_QUERY_ID, analyzer.EXPORT_QUERY_NAME


def delimitador_csv(text: str) -> str:
    """"," o ";" según la fila de encabezados. Adivinar con una muestra del contenido (csv.Sniffer) fallaba con textos
    largos llenos de comas y punto y comas: tomaba ";" y corría las columnas (el texto de la nota caía en Author)."""
    encabezado = (text or "").split("\n", 1)[0]
    return ";" if encabezado.count(";") > encabezado.count(",") else ","


def read_csv_rows_flexible(csv_path: Path):
    import io

    text = csv_path.read_text(encoding="utf-8-sig", errors="replace")
    # io.StringIO y no text.splitlines(): un campo entre comillas puede traer saltos de línea (texto completo de una nota).
    return list(csv.DictReader(io.StringIO(text, newline=""), delimiter=delimitador_csv(text)))


def first_value(row, *keys):
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def map_to_mention_export(row, platform: str, entry_type: str, query_id: str, query_name: str, profile_meta=None):
    text = first_value(row, "texto", "text", "Snippet", "Full Text")
    # "titulo" solo lo trae el scraper de URLs sueltas (url_list_scraper.py),
    # donde título y texto SÍ son cosas distintas (titular vs. descripción de
    # la nota). Los demás scrapers no traen esta clave, así que para ellos
    # el comportamiento queda idéntico al de antes.
    title = first_value(row, "titulo") or (text[:240] if text else first_value(row, "url", "comment_url", "video_url", "post_url", "item_nombre"))
    url = first_value(row, "comment_url", "url", "video_url", "post_url", "item_nombre")
    thread_url = first_value(row, "url", "video_url", "post_url", "item_nombre", "comment_url")
    author = first_value(row, "autor", "usuario", "Author")
    date = first_value(row, "fecha", "Date", "extraido_en")
    thread_id = first_value(row, "comment_id", "post_id", "shortcode", "video_id", "item_id")
    content_type = first_value(row, "tipo", "item_tipo") or entry_type
    likes = first_value(row, "likes")
    comments_count = first_value(row, "comentarios_count", "comentarios_count", "respuestas_count")
    # "dominio" también es propio de url_list_scraper.py: ahí cada fila puede
    # ser un sitio distinto, así que el dominio real de la URL manda sobre el
    # dominio fijo de la plataforma (platform_domain solo conoce redes sociales).
    domain = first_value(row, "dominio") or platform_domain(platform)
    # "red" la trae url_list_scraper.py cuando detecta que una URL suelta es
    # en realidad de Instagram o Facebook (dentro de un mismo lote mezclado
    # de URLs puede haber varias redes distintas, a diferencia de los demás
    # scrapers, que procesan una sola red por archivo) — manda sobre el
    # `platform` recibido como parámetro para decidir Page Type y a qué
    # columna de seguidores va cada fila.
    effective_platform = first_value(row, "red") or platform
    # "seguidores" también es propio de url_list_scraper.py: ahí se saca en
    # vivo de la cuenta real del post, así que debe tener la misma prioridad
    # que ya tienen los seguidores capturados por la herramienta sobre el
    # respaldo manual del cliente configurado (ver apply_profile_meta_to_export_row).
    seguidores_crudo = str(first_value(row, "seguidores") or "").strip()
    seguidores = safe_int(seguidores_crudo, 0) or 0

    mapped = {
        "Query Id": query_id,
        "Query Name": query_name,
        "Date": date,
        "Title": title,
        # Snippet y Full Text llevan siempre el mismo texto completo de la fila
        # (el post o el comentario, según corresponda) — ver
        # _group_comments_under_posts para cómo Title, en los comentarios de un
        # export combinado Posts + Comentarios, pasa a llevar el título del
        # post al que pertenecen en vez de repetir su propio texto.
        "Snippet": text or title,
        "Full Text": text or title,
        "Url": url,
        "Domain": domain,
        "Sentiment": "Neutra",
        "Page Type": "facebook" if effective_platform.startswith("facebook") else ("instagram" if effective_platform.startswith("instagram") else ("news" if effective_platform in {"web_mentions", "web"} else effective_platform)),
        "Language": "es",
        "Author": author,
        "Full Name": author,
        "Likes": likes,
        "Comments": comments_count,
        "Media Filter": content_type,
        "Resource Id": generar_resource_id(
            effective_platform, entry_type, thread_id or url, url, text[:80]
        ),
        "Thread Author": author,
        "Thread Entry Type": tipo_de_fila(entry_type, url or thread_url, first_value(row, "tipo", "item_tipo")),
        "Thread Id": thread_id,
        "Thread URL": thread_url,
        "Sub Title": 0,  # Propia fuente (0/1): se sube en 0, se marca 1 a mano antes de cargarlo a la plataforma de monitoreo.
    }
    if seguidores:
        mapped["Estimated Reach"] = seguidores
        mapped["Potential Audience"] = seguidores
        if normalize_platform_family(effective_platform) in {"instagram", "facebook"}:
            mapped["Instagram Followers"] = seguidores
    elif seguidores_crudo:
        # 0 seguidores, o «No disponible» cuando no se pudo leer la cifra: va 0 (si no hay dato, 0; nunca los del cliente).
        mapped["Estimated Reach"] = 0
        mapped["Potential Audience"] = 0
    if seguidores_crudo:
        # Son los seguidores de quien publicó o comentó: nunca se reemplazan por los del cliente.
        mapped["_seguidores_propios"] = True
    if mapped["Page Type"] == "news":
        _ajustar_nota_de_prensa(mapped, row, url, text)
    apply_profile_meta_to_export_row(mapped, platform, profile_meta)
    for campo in ("Estimated Reach", "Potential Audience"):
        if mapped.get(campo) in (None, ""):
            mapped[campo] = 0                 # sin dato de audiencia: 0, nunca la celda vacía
    return mapped


# Notas de prensa: así las exporta el sistema de carga (referencia: «mentions (12).xlsx»).
_CEROS_PRENSA = ("Facebook Comments", "Facebook Likes", "Facebook Shares", "Impressions", "Instagram Comments", "Instagram Followers",
                 "Instagram Following", "Instagram Likes", "Instagram Posts", "Latitude", "Longitude", "Thread Id",
                 "Twitter Followers", "Twitter Following", "Twitter Reply Count", "Twitter Retweets", "Twitter Tweets", "Engagement Score")
_FALSOS_PRENSA = ("Checked", "Starred", "Twitter Verified")


def _ajustar_nota_de_prensa(mapped, row, url: str, resumen: str) -> None:
    """Snippet = resumen y Full Text = TODO el texto de la nota; Author = periodista; Publication Name = medio;
    Resource Id = MD5 de la URL (el mismo id que usa el sistema, así reconoce una nota ya cargada); contadores en 0."""
    completo = first_value(row, "texto_completo")
    medio = first_value(row, "medio") or first_value(row, "dominio")
    mapped["Snippet"] = resumen or mapped["Title"]
    mapped["Full Text"] = completo or resumen or mapped["Title"]
    mapped["Author"] = first_value(row, "autor") or medio
    mapped["Full Name"] = ""
    mapped["Thread Author"] = ""
    mapped["Publication Name"] = medio
    mapped["Resource Id"] = hashlib.md5((url or "").encode("utf-8")).hexdigest()
    mapped["Location Name"] = "COL"
    if mapped.get("Thread Entry Type") not in ("reel",):
        mapped["Thread Entry Type"] = "post"
    mapped["Media Filter"] = ""
    mapped["Thread URL"] = ""
    for campo, valor in (("Country Code", "COL"), ("Continent Code", "SOUTH AMERICA"), ("Continent", "South America"), ("Country", "Colombia")):
        if not mapped.get(campo):
            mapped[campo] = valor
    for campo in _CEROS_PRENSA:
        mapped[campo] = 0
    for campo in _FALSOS_PRENSA:
        mapped[campo] = "false"


def apply_profile_meta_to_export_row(mapped, platform: str, profile_meta=None):
    """Completa campos de Excel desde la ficha del cliente/red si existe."""
    if not isinstance(profile_meta, dict):
        return mapped
    family = normalize_platform_family(platform)
    language = profile_value(profile_meta, "language")
    country_code = profile_value(profile_meta, "country_code")
    followers = safe_int(profile_meta.get("followers"), 0) or 0
    username = profile_value(profile_meta, "username")

    if language:
        mapped["Language"] = language
    if country_code:
        mapped["Country Code"] = str(country_code).upper()
    if username and not mapped.get("Author"):
        mapped["Author"] = username
        mapped["Full Name"] = username
        mapped["Thread Author"] = username

    if followers and not mapped.get("_seguidores_propios"):
        if is_blank_or_zero(mapped.get("Estimated Reach")):
            mapped["Estimated Reach"] = followers
        if is_blank_or_zero(mapped.get("Potential Audience")):
            mapped["Potential Audience"] = followers
        if family in {"instagram", "facebook"}:
            if is_blank_or_zero(mapped.get("Instagram Followers")):
                mapped["Instagram Followers"] = followers
    return mapped


def export_date_range_from_mapped_rows(mapped_rows):
    dates = []
    for row in mapped_rows:
        parsed = parse_export_row_datetime(row.get("Date", ""))
        if parsed:
            dates.append(parsed)
    if not dates:
        return "", ""
    start_day = min(dates).date()
    end_day = max(dates).date()
    start_local = datetime(start_day.year, start_day.month, start_day.day, tzinfo=COLOMBIA_TZ)
    end_local = datetime(end_day.year, end_day.month, end_day.day, tzinfo=COLOMBIA_TZ)
    return format_export_range_utc(start_local), format_export_range_utc(end_local)


def _require_openpyxl():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    return Workbook, Font, PatternFill


def _map_csv_rows(csv_path: Path, platform: str, entry_type: str, query_id: str, query_name: str, profile_meta, clean_titles: bool, protected_terms, log_title_changes: bool):
    """Limpia (si aplica) y mapea un CSV crudo de scraper al esquema Mention Export."""
    if clean_titles:
        clean_csv_titles(csv_path, protected_terms=protected_terms, enabled=True, log=log_title_changes)
    rows = read_csv_rows_flexible(csv_path)
    mapped_rows = []
    for row in rows:
        mapped = map_to_mention_export(row, platform, entry_type, query_id, query_name, profile_meta)
        if clean_titles:
            clean_row_titles(mapped, protected_terms=protected_terms, enabled=True, log=log_title_changes)
        mapped_rows.append(mapped)
    return mapped_rows


def _write_mention_export_workbook(xlsx_path: Path, mapped_rows, headers, query_id: str, query_name: str, project_id: str, clean_titles: bool, protected_terms, log_title_changes: bool, band_post_rows: bool = False, band_predicate=None) -> Path:
    """Escribe mapped_rows (ya en esquema Mention Export) como el Excel estándar de 129 columnas.

    band_predicate: función opcional fila -> bool que decide qué filas se colorean
    (la usa el Excel por cliente de las tandas); si se pasa, manda sobre band_post_rows.

    band_post_rows: si es True (modo "Posts + Comentarios"), colorea SOLO las
    filas de tipo post ("Thread Entry Type" == "post"), alternando entre dos
    colores para que se note dónde empieza cada post. Las filas de comentario
    quedan siempre sin color — sirven de referencia visual de qué comentarios
    caen debajo de qué post (ver _group_comments_under_posts, que ya deja los
    comentarios de cada post inmediatamente después de su fila post).
    """
    Workbook, Font, PatternFill = _require_openpyxl()
    start_date, end_date = export_date_range_from_mapped_rows(mapped_rows)
    post_band_fills = [
        PatternFill(fill_type="solid", fgColor="DDEBF7"),
        PatternFill(fill_type="solid", fgColor="E2EFDA"),
    ]

    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.cell(row=1, column=1, value="Mention Data Export")
    ws.cell(row=2, column=1, value="Mentions")
    ws.cell(row=2, column=2, value=f"1 to {len(mapped_rows)} of {len(mapped_rows)}")
    ws.cell(row=3, column=1, value="Project Id")
    ws.cell(row=3, column=2, value=project_id)
    ws.cell(row=4, column=1, value="Query Id")
    ws.cell(row=4, column=2, value=query_id)
    ws.cell(row=5, column=1, value="Start Date")
    ws.cell(row=5, column=2, value=start_date)
    ws.cell(row=6, column=1, value="End Date")
    ws.cell(row=6, column=2, value=end_date)
    ws.cell(row=7, column=1, value="Query Name")
    ws.cell(row=7, column=2, value=query_name)

    resource_fill = PatternFill(fill_type="solid", fgColor="FFFF00")
    resource_col = None
    for col, header in enumerate(headers, start=1):
        ws.cell(row=9, column=col, value=header)
        ws.cell(row=9, column=col).font = Font(bold=True)
        if header == "Resource Id":
            resource_col = col
            ws.cell(row=9, column=col).fill = resource_fill

    post_band_toggle = 0
    for row_idx, mapped in enumerate(mapped_rows, start=10):
        row_fill = None
        if band_predicate is not None:
            colorear = band_predicate(mapped)
        else:
            colorear = band_post_rows and es_publicacion(mapped.get("Thread Entry Type"))
        if colorear:
            row_fill = post_band_fills[post_band_toggle % 2]
            post_band_toggle += 1
        for col_idx, header in enumerate(headers, start=1):
            value = row_idx - 9 if col_idx == 1 else mapped.get(header, "")
            ws.cell(row=row_idx, column=col_idx, value=value)
            if row_fill is not None:
                ws.cell(row=row_idx, column=col_idx).fill = row_fill
            if col_idx == resource_col:
                ws.cell(row=row_idx, column=col_idx).fill = resource_fill

    ws.freeze_panes = "A10"
    for col in range(1, min(len(headers), 12) + 1):
        ws.column_dimensions[ws.cell(row=9, column=col).column_letter].width = 18
    ws.column_dimensions["G"].width = 55
    ws.column_dimensions["H"].width = 45
    if resource_col:
        ws.column_dimensions[ws.cell(row=9, column=resource_col).column_letter].width = 22

    # clean_titles ya se aplicó sobre mapped_rows ANTES de llegar aquí (ver
    # _map_csv_rows, llamado por create_mention_export_xlsx /
    # create_combined_posts_comments_export): lo que se escribe abajo ya
    # está limpio. Volver a limpiar el .xlsx recién guardado sería repetir
    # el mismo trabajo dos veces sobre el mismo texto (limpiar_titulo ya es
    # idempotente, así que la segunda pasada no encontraría nada nuevo) —
    # por eso NO se vuelve a llamar clean_xlsx_titles aquí.
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = xlsx_path.with_name(xlsx_path.name + ".tmp")
    wb.save(tmp_path)
    os.replace(tmp_path, xlsx_path)
    print(f"OK Excel estandar generado: {xlsx_path}")
    try:
        from vantia import plantilla_excel

        def _colorear(fila):
            if band_predicate is not None:
                return band_predicate(fila)
            return band_post_rows and es_publicacion(fila.get("Thread Entry Type"))

        plantilla_excel.escribir_copia(xlsx_path, mapped_rows, {
            "project_id": project_id, "query_id": query_id, "query_name": query_name, "inicio": start_date, "fin": end_date}, _colorear)
    except Exception as exc:                      # la copia con plantilla nunca debe tumbar la captura
        print(f"  ⚠ No se pudo generar la copia con la plantilla del Excel: {exc}")
    if clean_titles:
        _print_spellcheck_review(mapped_rows, headers, protected_terms)
    return xlsx_path


def _print_spellcheck_review(mapped_rows, headers, protected_terms) -> None:
    """Filtro de revisión obligatorio antes de dar el archivo por terminado:
    corre siempre (si clean_titles está activo) y deja constancia en el log
    del job de qué celdas todavía podrían tener un error ortográfico, para
    que se revisen antes de aprobar el archivo. No bloquea la entrega — un
    corrector 100% infalible requeriría inventar contenido, que es
    justamente lo que este proyecto nunca debe hacer — pero garantiza que
    ningún error quede invisible.

    Revisa mapped_rows directamente (ya en memoria, lo mismo que se acaba
    de escribir al Excel) en vez de reabrir el archivo — evita un segundo
    parseo completo del .xlsx recién guardado.
    """
    report = review_mapped_rows(mapped_rows, headers, protected_terms=protected_terms)
    if report.get("note"):
        print(f"[REVISION] {report['note']}")
        return
    checked = report.get("cells_checked", 0)
    flagged = report.get("cells_flagged", 0)
    if not checked:
        return
    if not flagged:
        print(f"[REVISION] Revisión ortográfica final: {checked} celdas revisadas, sin errores evidentes pendientes.")
        return
    print(f"[REVISION] Revisión ortográfica final: {flagged} de {checked} celdas con posibles errores — revísalas antes de aprobar el archivo:")
    details = report.get("details", [])
    for item in details[:15]:
        palabras = ", ".join(item["words"])
        print(f"  Fila {item['row']} ({item['column']}): {palabras}")
    if len(details) > 15:
        print(f"  ... y {len(details) - 15} celdas más con posibles errores.")


def create_mention_export_xlsx(
    csv_path: Path,
    platform: str,
    entry_type: str,
    query_id: str = "",
    query_name: str = "",
    project_id: str = "",
    profile_meta=None,
    clean_titles=True,
    protected_terms=None,
    log_title_changes=False,
) -> Path:
    try:
        _require_openpyxl()
    except Exception as exc:
        print(f"  ⚠ No se pudo crear XLSX estándar porque falta openpyxl: {exc}")
        return csv_path

    headers, default_project_id, default_query_id, default_query_name = load_stories_export_schema()
    profile_meta = profile_meta if isinstance(profile_meta, dict) else {}
    query_id = (query_id or profile_meta.get("query_id") or default_query_id).strip()
    query_name = (query_name or profile_meta.get("query_name") or default_query_name).strip()
    project_id = (project_id or profile_meta.get("project_id") or default_project_id).strip()
    protected_terms = list(protected_terms or [])

    mapped_rows = _map_csv_rows(csv_path, platform, entry_type, query_id, query_name, profile_meta, clean_titles, protected_terms, log_title_changes)
    xlsx_path = csv_path.with_suffix(".xlsx")
    return _write_mention_export_workbook(xlsx_path, mapped_rows, headers, query_id, query_name, project_id, clean_titles, protected_terms, log_title_changes)


def _group_comments_under_posts(posts_rows, comments_rows):
    """Reordena para que cada post quede seguido de sus propios comentarios,
    en vez de dos bloques separados (todos los posts, luego todos los
    comentarios). El emparejamiento usa "Thread URL": map_to_mention_export
    ya deja ahí, tanto en filas post como en filas comentario, la URL del
    post (para un comentario viene de post_url/item_nombre) — así que no
    hace falta ningún dato nuevo, solo agrupar por ese campo que ya existe.

    De paso, cada comentario emparejado hereda en "Title" el título del post
    al que pertenece (en vez de repetir ahí su propio texto, que ya va en
    Snippet/Full Text) — así una fila de comentario sola deja ver de qué
    publicación viene, en lugar de solo su propio contenido suelto.

    Un comentario cuyo post no esté en este mismo archivo (no debería pasar
    en un run normal de "Posts + Comentarios") no se pierde: queda al final,
    con su propio texto como Title, igual que antes.
    """
    comments_by_thread_url = {}
    for row in comments_rows:
        comments_by_thread_url.setdefault(row.get("Thread URL", ""), []).append(row)

    ordered = []
    for post_row in posts_rows:
        ordered.append(post_row)
        matched = comments_by_thread_url.pop(post_row.get("Thread URL", ""), None)
        if matched:
            for comment_row in matched:
                comment_row["Title"] = post_row.get("Title", "")
            ordered.extend(matched)

    for leftover_comments in comments_by_thread_url.values():
        ordered.extend(leftover_comments)

    return ordered


def create_combined_posts_comments_export(
    posts_csv_path,
    comments_csv_path,
    posts_platform: str,
    comments_platform: str,
    output_path: Path,
    query_id: str = "",
    query_name: str = "",
    project_id: str = "",
    profile_meta=None,
    clean_titles=True,
    protected_terms=None,
    log_title_changes=False,
) -> Path:
    """Combina el CSV crudo de Posts y el de Comentarios en UN SOLO Excel Mention
    Data Export (filas 'post' y 'share' en el mismo archivo), en vez de generar
    dos exportaciones separadas. Usado por el modo "Posts + Comentarios"
    (vantia.jobs.run_posts_then_comments) — ver REQUISITO 3 del operador: el
    resultado debe quedar en un único archivo, no en dos procesos separados.
    """
    try:
        _require_openpyxl()
    except Exception as exc:
        print(f"  ⚠ No se pudo crear XLSX estándar porque falta openpyxl: {exc}")
        return Path(posts_csv_path or comments_csv_path)

    headers, default_project_id, default_query_id, default_query_name = load_stories_export_schema()
    profile_meta = profile_meta if isinstance(profile_meta, dict) else {}
    query_id = (query_id or profile_meta.get("query_id") or default_query_id).strip()
    query_name = (query_name or profile_meta.get("query_name") or default_query_name).strip()
    project_id = (project_id or profile_meta.get("project_id") or default_project_id).strip()
    protected_terms = list(protected_terms or [])

    posts_rows = []
    comments_rows = []
    if posts_csv_path and Path(posts_csv_path).exists():
        posts_rows = _map_csv_rows(Path(posts_csv_path), posts_platform, "post", query_id, query_name, profile_meta, clean_titles, protected_terms, log_title_changes)
    if comments_csv_path and Path(comments_csv_path).exists():
        comments_rows = _map_csv_rows(Path(comments_csv_path), comments_platform, "share", query_id, query_name, profile_meta, clean_titles, protected_terms, log_title_changes)

    mapped_rows = _group_comments_under_posts(posts_rows, comments_rows)

    return _write_mention_export_workbook(Path(output_path), mapped_rows, headers, query_id, query_name, project_id, clean_titles, protected_terms, log_title_changes, band_post_rows=True)
