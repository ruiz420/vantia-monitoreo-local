"""Duplicación de historias entre Instagram y Facebook.

Extraído de visual_app.py: toda la lógica de "REGLA DE NEGOCIO 1"
(resolución de identidad de destino, limpieza de identificadores únicos,
reconciliación de métricas por red, validación cruzada) vive aquí.
"""
import csv
import re
from copy import copy
from datetime import datetime
from pathlib import Path
from typing import Dict
from urllib.parse import quote, urlparse

from title_cleaner import clean_csv_titles, clean_xlsx_titles

from vantia.config import (
    STORIES_OUTPUT_DIR,
    COLOMBIA_TZ,
    find_profile,
    find_profile_by_any_username,
    find_profile_by_query_id,
    find_profile_by_username,
    format_export_range_utc,
    generar_resource_id,
    normalize_platform_family,
    parse_export_row_datetime,
    platform_domain,
    profile_project_id,
    profile_value,
    is_blank_or_zero,
    protected_terms_from_profile,
    resolve_inside_base,
    safe_int,
    title_cleaning_options,
)


_STORY_FOLDER_TIMESTAMP_RE = re.compile(r"_\d{8}_\d{6}$")


def story_export_folder_username(resolved_path) -> str:
    """Extrae el username desde el nombre de carpeta que el propio scraper
    generó (p.ej. 'alcaldiapopayan_20260829_164914' -> 'alcaldiapopayan').

    Es la señal más confiable disponible para identificar al cliente: es
    exactamente el username que el operador configuró al lanzar la captura,
    sin las ambigüedades de la URL (Facebook expone ahí, a veces, el ID
    interno de página en vez del username) ni del Query Id (puede repetirse
    entre clientes).
    """
    try:
        folder_name = resolved_path.parent.name
    except Exception:
        return ""
    return _STORY_FOLDER_TIMESTAMP_RE.sub("", folder_name or "")


def story_platform_from_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    host = parsed.netloc.lower()
    if "instagram.com" in host:
        return "instagram"
    if "facebook.com" in host:
        return "facebook"
    return ""


def opposite_story_platform(platform: str) -> str:
    platform = (platform or "").lower()
    if platform == "instagram":
        return "facebook"
    if platform == "facebook":
        return "instagram"
    return ""


def transform_story_url_to_platform(url: str, target_platform: str) -> str:
    """Convierte una URL de historia al dominio de la red destino.

    Conserva exactamente la ruta /stories/usuario/id/ y cambia solo el dominio.
    Sirve para Instagram -> Facebook y Facebook -> Instagram.
    """
    url = (url or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    target_platform = (target_platform or "").lower()
    if target_platform not in {"instagram", "facebook"}:
        return url
    if "/stories/" not in parsed.path.lower():
        return ""
    return parsed._replace(netloc=f"www.{target_platform}.com").geturl()


def story_username_from_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) >= 2 and parts[0].lower() == "stories":
        return parts[1]
    return ""


def replace_story_url_account_segment(url: str, new_username: str) -> str:
    """Reconstruye /stories/<usuario>/<id>/ cambiando SOLO el segmento de
    cuenta por la identidad de destino ya resuelta, codificando caracteres
    que no son válidos en un path (p.ej. espacios en "Banco Ejemplo").
    """
    url = (url or "").strip()
    if not url or not new_username:
        return url
    parsed = urlparse(url)
    parts = parsed.path.split("/")
    non_empty_idx = [i for i, part in enumerate(parts) if part]
    if len(non_empty_idx) < 2 or parts[non_empty_idx[0]].lower() != "stories":
        return url
    parts[non_empty_idx[1]] = quote(new_username, safe="")
    new_path = "/".join(parts)
    return parsed._replace(path=new_path).geturl()


def list_instagram_story_exports():
    """Lista resultados.xlsx de historias disponibles para revisión/duplicación manual."""
    root = STORIES_OUTPUT_DIR
    if not root.exists():
        return []
    files = []
    for path in root.glob("*/*/*.xlsx"):
        if path.name.lower() not in {"resultados.xlsx", "resultados_simplificado.xlsx", "_resultados1.xlsx"}:
            continue
        try:
            files.append({
                "name": f"{path.parent.parent.name}/{path.parent.name}/{path.name}",
                "path": str(path),
                "modified": datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
        except OSError:
            continue
    files.sort(key=lambda item: item["modified"], reverse=True)
    return files


def _load_story_workbook_for_duplicate(path: str):
    try:
        from openpyxl import load_workbook
    except Exception as exc:
        raise RuntimeError(f"No se puede leer XLSX porque falta openpyxl: {exc}") from exc

    resolved = resolve_inside_base(path)
    expected_root = STORIES_OUTPUT_DIR.resolve()
    resolved.relative_to(expected_root)
    if resolved.suffix.lower() != ".xlsx":
        raise ValueError("Selecciona un archivo .xlsx de historias.")
    if not resolved.exists():
        raise FileNotFoundError("No encontré el archivo seleccionado.")
    wb = load_workbook(resolved)
    ws = wb.active
    headers = [ws.cell(9, col).value for col in range(1, ws.max_column + 1)]
    header_to_col = {header: idx + 1 for idx, header in enumerate(headers) if header}
    for required in ("Url", "Domain", "Page Type", "Thread Entry Type"):
        if required not in header_to_col:
            raise ValueError(f"El Excel no tiene la columna requerida: {required}")
    return resolved, wb, ws, headers, header_to_col


def get_story_duplicate_candidates(path: str):
    """Devuelve filas duplicables y marca las ya duplicadas en la red contraria."""
    resolved, wb, ws, headers, header_to_col = _load_story_workbook_for_duplicate(path)
    url_col = header_to_col.get("Url")
    title_col = header_to_col.get("Title")
    date_col = header_to_col.get("Date")
    media_filter_col = header_to_col.get("Media Filter")
    media_urls_col = header_to_col.get("Media URLs")
    entry_col = header_to_col.get("Thread Entry Type")

    existing_urls = {
        str(ws.cell(row=row_idx, column=url_col).value or "").strip()
        for row_idx in range(10, ws.max_row + 1)
    }
    rows = []
    for row_idx in range(10, ws.max_row + 1):
        url = str(ws.cell(row=row_idx, column=url_col).value or "").strip()
        entry_type = str(ws.cell(row=row_idx, column=entry_col).value or "").strip().lower()
        source_platform = story_platform_from_url(url)
        target_platform = opposite_story_platform(source_platform)
        if not source_platform or entry_type != "stories" or "/stories/" not in url.lower():
            continue
        target_url = transform_story_url_to_platform(url, target_platform)
        rows.append({
            "row": row_idx,
            "title": str(ws.cell(row=row_idx, column=title_col).value or ""),
            "date": str(ws.cell(row=row_idx, column=date_col).value or ""),
            "url": url,
            "source_platform": source_platform,
            "target_platform": target_platform,
            "target_url": target_url,
            "facebook_url": transform_story_url_to_platform(url, "facebook"),
            "media_filter": str(ws.cell(row=row_idx, column=media_filter_col).value or ""),
            "media_urls": str(ws.cell(row=row_idx, column=media_urls_col).value or ""),
            "already_duplicated": target_url in existing_urls,
        })
    return {"file": str(resolved), "rows": rows}


def _highlight_resource_id_column(ws, header_to_col):
    try:
        from openpyxl.styles import PatternFill
    except Exception:
        return
    resource_col = header_to_col.get("Resource Id")
    if not resource_col:
        return
    fill = PatternFill(fill_type="solid", fgColor="FFFF00")
    for row_idx in range(9, ws.max_row + 1):
        ws.cell(row=row_idx, column=resource_col).fill = fill


def apply_profile_meta_to_story_workbook(path: str, platform: str, profile_meta=None, query_id: str = "", query_name: str = "", project_id: str = "", profile=None):
    """Aplica configuración cliente/red sobre un Excel de historias ya generado."""
    if not isinstance(profile_meta, dict):
        profile_meta = {}
    resolved, wb, ws, headers, header_to_col = _load_story_workbook_for_duplicate(path)
    family = normalize_platform_family(platform)
    effective_query_id = (query_id or profile_meta.get("query_id") or "").strip()
    effective_query_name = (query_name or profile_meta.get("query_name") or "").strip()
    effective_project_id = (project_id or profile_project_id(profile, profile_meta)).strip()
    language = profile_value(profile_meta, "language")
    country_code = profile_value(profile_meta, "country_code")
    followers = safe_int(profile_meta.get("followers"), 0) or 0

    if effective_project_id:
        ws.cell(row=3, column=2, value=effective_project_id)
    if effective_query_id:
        ws.cell(row=4, column=2, value=effective_query_id)
    if effective_query_name:
        ws.cell(row=7, column=2, value=effective_query_name)

    for row_idx in range(10, ws.max_row + 1):
        page = str(ws.cell(row=row_idx, column=header_to_col["Page Type"]).value or "").strip().lower()
        if page != family:
            continue
        for header, value in (
            ("Query Id", effective_query_id),
            ("Query Name", effective_query_name),
            ("Language", language),
            ("Country Code", country_code),
        ):
            col = header_to_col.get(header)
            if col and value:
                ws.cell(row=row_idx, column=col, value=value)
        if followers:
            for header in ("Estimated Reach", "Potential Audience"):
                col = header_to_col.get(header)
                if col and is_blank_or_zero(ws.cell(row=row_idx, column=col).value):
                    ws.cell(row=row_idx, column=col, value=followers)
            if family in {"instagram", "facebook"}:
                col = header_to_col.get("Instagram Followers")
                if col and is_blank_or_zero(ws.cell(row=row_idx, column=col).value):
                    ws.cell(row=row_idx, column=col, value=followers)

    _highlight_resource_id_column(ws, header_to_col)
    _update_workbook_header_date_range(ws, header_to_col)
    wb.save(resolved)
    clean_opts = title_cleaning_options()
    if clean_opts["enabled"]:
        clean_xlsx_titles(
            resolved,
            protected_terms=clean_opts["protected_terms"] + protected_terms_from_profile(profile_meta, profile),
            enabled=True,
            log=clean_opts["log_changes"],
        )
    return resolved


def _next_sequence_number(ws):
    values = []
    for row_idx in range(10, ws.max_row + 1):
        try:
            values.append(int(ws.cell(row=row_idx, column=1).value or 0))
        except Exception:
            continue
    return (max(values) if values else 0) + 1


def _update_workbook_header_date_range(ws, header_to_col):
    date_col = header_to_col.get("Date")
    if not date_col:
        return
    dates = []
    for row_idx in range(10, ws.max_row + 1):
        parsed = parse_export_row_datetime(str(ws.cell(row=row_idx, column=date_col).value or ""))
        if parsed:
            dates.append(parsed)
    if not dates:
        return
    start_day = min(dates).date()
    end_day = max(dates).date()
    start_local = datetime(start_day.year, start_day.month, start_day.day, tzinfo=COLOMBIA_TZ)
    end_local = datetime(end_day.year, end_day.month, end_day.day, tzinfo=COLOMBIA_TZ)
    ws.cell(row=5, column=2, value=format_export_range_utc(start_local))
    ws.cell(row=6, column=2, value=format_export_range_utc(end_local))


def _append_story_duplicates_to_csv(csv_path: Path, source_urls: Dict[str, str], target_platform: str, target_meta=None):
    """Si existe resultados.csv y tiene URL, agrega filas duplicadas sin copiar media."""
    if not csv_path.exists():
        return 0
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    if not fieldnames:
        return 0

    url_keys = ["url", "story_url", "Url", "Thread URL"]
    existing_target_urls = {
        (row.get("url") or row.get("story_url") or "").strip()
        for row in rows
        if (row.get("plataforma") or row.get("Page Type") or "").strip().lower() == target_platform
    }
    next_num = 1
    if "numero" in fieldnames:
        nums = []
        for row in rows:
            try:
                nums.append(int(row.get("numero") or 0))
            except Exception:
                pass
        next_num = (max(nums) if nums else 0) + 1

    appended = 0
    for original_url, target_url in source_urls.items():
        if target_url in existing_target_urls:
            continue
        source = None
        for row in rows:
            row_url = ""
            for key in url_keys:
                row_url = (row.get(key) or "").strip()
                if row_url:
                    break
            if row_url == original_url:
                source = row
                break
        if not source:
            continue
        duplicate = dict(source)
        if "numero" in fieldnames:
            duplicate["numero"] = str(next_num)
            next_num += 1
        if "plataforma" in fieldnames:
            duplicate["plataforma"] = target_platform
        if "Page Type" in fieldnames:
            duplicate["Page Type"] = target_platform
        if "Domain" in fieldnames:
            duplicate["Domain"] = f"{target_platform}.com"
        target_username = profile_value(target_meta or {}, "username")
        if target_username:
            target_username = str(target_username).strip().lstrip("@")
            for key in ("usuario", "autor", "Author", "Full Name", "Thread Author", "Location Name", "Mentioned Authors"):
                if key in fieldnames:
                    duplicate[key] = target_username
        for key in url_keys:
            if key in fieldnames and (duplicate.get(key) or "").strip() == original_url:
                duplicate[key] = target_url
        rows.append(duplicate)
        existing_target_urls.add(target_url)
        appended += 1

    if appended:
        with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
    return appended


def _copy_excel_cell(source_cell, target_cell):
    target_cell.value = source_cell.value
    if source_cell.has_style:
        target_cell.font = copy(source_cell.font)
        target_cell.fill = copy(source_cell.fill)
        target_cell.border = copy(source_cell.border)
        target_cell.alignment = copy(source_cell.alignment)
        target_cell.number_format = source_cell.number_format
        target_cell.protection = copy(source_cell.protection)
    if source_cell.hyperlink:
        target_cell._hyperlink = copy(source_cell.hyperlink)
    if source_cell.comment:
        target_cell.comment = copy(source_cell.comment)


PLATFORM_SPECIFIC_ENGAGEMENT_COLUMNS = {
    "instagram": ["Instagram Likes", "Instagram Comments"],
    "facebook": [
        "Facebook Author ID",
        "Facebook Likes",
        "Facebook Comments",
        "Facebook Shares",
        "Facebook Role",
        "Facebook Subtype",
    ],
}


IDENTITY_COLUMNS = ("Author", "Full Name", "Thread Author", "Location Name", "Mentioned Authors")


UNIQUE_PER_RESOURCE_COLUMNS = ("Thread Id", "Resource Id")


def validate_story_duplicate_row(ws, header_to_col: Dict[str, int], source_row_idx: int, target_row_idx: int, effective_source: str, effective_target: str) -> list:
    """Validación cruzada automática de una fila recién duplicada.

    Compara la fila duplicada contra la fila origen y contra las reglas de
    negocio de la duplicación. Devuelve una lista de strings: vacía si todo
    pasa, o una entrada por cada problema encontrado. Pensada para poder
    llamarse justo después de duplicate_story_rows_in_workbook (o en un
    script de prueba) sin depender de nada externo al propio Excel.
    """

    def val(header, row):
        col = header_to_col.get(header)
        if not col:
            return None
        v = ws.cell(row=row, column=col).value
        return v.strip() if isinstance(v, str) else v

    problems = []

    if val("Page Type", target_row_idx) != effective_target:
        problems.append(f"Page Type de la fila duplicada no es '{effective_target}'.")
    if val("Domain", target_row_idx) != f"{effective_target}.com":
        problems.append(f"Domain de la fila duplicada no es '{effective_target}.com'.")

    source_identity = {h: val(h, source_row_idx) for h in IDENTITY_COLUMNS}
    for header in IDENTITY_COLUMNS:
        target_value = val(header, target_row_idx)
        source_value = source_identity[header]
        if target_value and source_value and target_value == source_value:
            problems.append(f"'{header}' de la fila duplicada sigue igual a la fila origen ('{target_value}') — parece identidad de la red origen sin reconstruir.")

    for header in UNIQUE_PER_RESOURCE_COLUMNS:
        target_value = val(header, target_row_idx)
        if target_value not in (None, ""):
            source_value = val(header, source_row_idx)
            if target_value == source_value:
                problems.append(f"'{header}' de la fila duplicada quedó igual al de la fila origen ('{target_value}') — un identificador único no puede repetirse entre redes.")

    for header in PLATFORM_SPECIFIC_ENGAGEMENT_COLUMNS.get(effective_source, []):
        target_value = val(header, target_row_idx)
        if target_value not in (None, ""):
            problems.append(f"'{header}' pertenece a la red origen ({effective_source}) pero sigue con valor ('{target_value}') en la fila destino ({effective_target}).")

    query_id_target = val("Query Id", target_row_idx)
    query_id_source = val("Query Id", source_row_idx)
    if query_id_target and query_id_source and query_id_target == query_id_source:
        # No es necesariamente un error (algunos clientes comparten Query Id
        # entre redes en este proyecto), pero se reporta como aviso porque es
        # la señal típica de que no se resolvió el perfil de la red destino.
        problems.append("AVISO: Query Id de la fila duplicada es igual al de la fila origen — confirmar si el cliente realmente comparte Query Id entre redes o si el perfil destino no se resolvió.")

    return problems


def resolve_target_profile_for_duplicate(profile_id: str, folder_username: str, source_meta_query_id: str, effective_source: str, story_username: str):
    """Punto único para encontrar el perfil configurado del cliente al duplicar.

    Orden de resolución (de más a menos confiable):
      1. profile_id explícito (cuando el llamador ya sabe qué cliente es).
      2. Username derivado del NOMBRE DE CARPETA del propio export
         ('alcaldiapopayan_20260829_164914' -> 'alcaldiapopayan'). Es el username
         que el operador realmente configuró al lanzar la captura, así que no
         sufre las ambigüedades de la URL ni del Query Id.
      3. Query Id de la fila origen contra perfiles_configurados.json. Se usa
         solo si es inequívoco (find_profile_by_query_id devuelve None si el
         Query Id aparece en más de un cliente configurado, lo cual ocurre en
         datos reales de este proyecto).
      4. Username extraído de la URL (comportamiento previo, último recurso:
         en Facebook la ruta /stories/<valor>/ suele traer el ID interno de
         página en vez del username, por lo que este paso puede fallar en
         silencio para historias de Facebook).
    """
    if profile_id:
        return find_profile(profile_id)
    by_folder = find_profile_by_any_username(folder_username)
    if by_folder:
        return by_folder
    by_query = find_profile_by_query_id(source_meta_query_id, effective_source)
    if by_query:
        return by_query
    return find_profile_by_username(story_username, effective_source)


def resolve_destination_identity(target_meta: dict, target_platform: str) -> dict:
    """Resuelve, en un solo lugar, todos los valores dependientes de la red
    destino para una fila duplicada (principio: resolver una vez, usar en
    todos los campos dependientes, en vez de si-instagram/si-facebook
    repetido por columna).

    Devuelve SIEMPRE username="" cuando el cliente no tiene esa red
    configurada — nunca deja que el llamador reutilice el valor de la red
    origen.
    """
    target_username = str(profile_value(target_meta, "username") or "").strip().lstrip("@")
    platform_domain_value = platform_domain(target_platform)
    profile_url = f"https://www.{platform_domain_value}/{target_username}" if (target_username and platform_domain_value) else ""
    return {
        "username": target_username,
        "profile_url": profile_url,
        "query_id": str(target_meta.get("query_id") or "").strip(),
        "query_name": str(target_meta.get("query_name") or "").strip(),
        "language": str(target_meta.get("language") or "").strip(),
        "country_code": str(target_meta.get("country_code") or "").strip().upper(),
        "followers": safe_int(target_meta.get("followers"), 0) or 0,
    }


def apply_duplicate_target_account_fields(ws, row_idx: int, header_to_col: Dict[str, int], target_platform: str, identity: dict):
    """Aplica la identidad de cuenta ya resuelta (resolve_destination_identity)
    a la fila duplicada.

    La duplicación conserva la nota, fecha, título, resumen y media, pero la
    fila final debe quedar asociada a la cuenta configurada de la red destino.
    Si esa red NO está configurada para el cliente, los campos de identidad
    se limpian explícitamente: antes se dejaban intactos y la fila terminaba
    mostrando la cuenta de la red ORIGEN como si fuera la de destino.
    """
    target_username = identity.get("username") or ""

    for header in IDENTITY_COLUMNS:
        col = header_to_col.get(header)
        if col:
            ws.cell(row=row_idx, column=col, value=target_username)

    for header in ("Author URL", "Profile URL", "Perfil URL"):
        col = header_to_col.get(header)
        if col:
            ws.cell(row=row_idx, column=col, value=identity.get("profile_url") or "")


def meta_de_cuenta_destino(target_meta: dict, target_username: str) -> dict:
    """Ficha de la red destino ajustada a una cuenta concreta del cliente (tandas con varias
    cuentas por red): su usuario, su consulta propia si la tiene, y los seguidores solo si
    es la cuenta principal (los de otra cuenta no se conocen)."""
    target_meta = dict(target_meta or {})
    usuario = str(target_username or "").strip().lstrip("@")
    if not usuario:
        return target_meta
    principal = str(target_meta.get("username") or "").strip().lstrip("@")
    if usuario.lower() != principal.lower():
        target_meta["followers"] = 0
    target_meta["username"] = usuario
    propia = (target_meta.get("consultas") or {}).get(usuario.lower()) or {}
    if propia.get("query_id"):
        target_meta["query_id"] = propia["query_id"]
        target_meta["query_name"] = propia.get("query_name") or target_meta.get("query_name", "")
    return target_meta


def duplicate_story_rows_in_workbook(path: str, selected_rows=None, source_platform: str = "", target_platform: str = "", profile_id: str = "", target_username: str = ""):
    """Duplica historias en el mismo Excel hacia la red contraria.

    Copia la fila completa para preservar exactamente la estructura actual del
    archivo. Solo cambia Url/Domain/Page Type/Thread URL. No repite OCR, IA ni
    descarga de media.
    """
    selected_set = None
    if selected_rows:
        try:
            selected_set = {int(row) for row in selected_rows}
        except Exception as exc:
            raise ValueError("Las filas seleccionadas no son válidas.") from exc

    clean_opts = title_cleaning_options()
    profile_for_terms = find_profile(profile_id) if profile_id else None
    clean_terms = clean_opts["protected_terms"] + protected_terms_from_profile(None, profile_for_terms)
    resolved = resolve_inside_base(path)
    if clean_opts["enabled"]:
        clean_xlsx_titles(resolved, protected_terms=clean_terms, enabled=True, log=clean_opts["log_changes"])
        csv_candidate = resolved.with_name("resultados.csv")
        if csv_candidate.exists():
            clean_csv_titles(csv_candidate, protected_terms=clean_terms, enabled=True, log=clean_opts["log_changes"])

    resolved, wb, ws, headers, header_to_col = _load_story_workbook_for_duplicate(path)
    url_col = header_to_col["Url"]
    domain_col = header_to_col["Domain"]
    page_type_col = header_to_col["Page Type"]
    thread_url_col = header_to_col.get("Thread URL")
    entry_col = header_to_col.get("Thread Entry Type")
    query_id_col = header_to_col.get("Query Id")
    query_name_col = header_to_col.get("Query Name")
    language_col = header_to_col.get("Language")
    country_col = header_to_col.get("Country Code")
    estimated_col = header_to_col.get("Estimated Reach")
    potential_col = header_to_col.get("Potential Audience")
    instagram_followers_col = header_to_col.get("Instagram Followers")

    existing_urls = {
        str(ws.cell(row=row_idx, column=url_col).value or "").strip()
        for row_idx in range(10, ws.max_row + 1)
    }
    appended = 0
    skipped = 0
    created_pairs = {}
    validation_problems = []
    next_sequence = _next_sequence_number(ws)
    folder_username = story_export_folder_username(resolved)

    source_platform = (source_platform or "").lower()
    target_platform = (target_platform or "").lower()
    source_rows = selected_set or set(range(10, ws.max_row + 1))

    for source_row_idx in sorted(source_rows):
        if source_row_idx < 10 or source_row_idx > ws.max_row:
            skipped += 1
            continue
        entry_type = str(ws.cell(row=source_row_idx, column=entry_col).value or "").strip().lower() if entry_col else ""
        if entry_type and entry_type != "stories":
            if selected_set:
                skipped += 1
            continue
        original_url = str(ws.cell(row=source_row_idx, column=url_col).value or "").strip()
        detected_source = story_platform_from_url(original_url)
        if not detected_source or "/stories/" not in original_url.lower():
            if selected_set:
                skipped += 1
            continue
        effective_source = source_platform or detected_source
        effective_target = target_platform or opposite_story_platform(effective_source)
        if detected_source != effective_source:
            if selected_set:
                skipped += 1
            continue
        if effective_target not in {"instagram", "facebook"}:
            skipped += 1
            continue
        target_url = transform_story_url_to_platform(original_url, effective_target)
        if not target_url or target_url in existing_urls:
            skipped += 1
            continue
        story_username = story_username_from_url(original_url)
        source_row_query_id = str(ws.cell(row=source_row_idx, column=query_id_col).value or "").strip() if query_id_col else ""
        target_profile = resolve_target_profile_for_duplicate(profile_id, folder_username, source_row_query_id, effective_source, story_username)
        target_meta = meta_de_cuenta_destino((target_profile or {}).get(effective_target) or {}, target_username)
        identity = resolve_destination_identity(target_meta, effective_target)

        target_row_idx = ws.max_row + 1
        for col_idx in range(1, ws.max_column + 1):
            _copy_excel_cell(ws.cell(row=source_row_idx, column=col_idx), ws.cell(row=target_row_idx, column=col_idx))
        ws.cell(row=target_row_idx, column=1, value=next_sequence)
        next_sequence += 1
        # Url/Thread URL: se conserva el ID nativo del recurso origen (no hay
        # forma de obtener el ID real que tendría en la red destino sin volver
        # a capturar), pero el segmento de usuario/cuenta SÍ debe reflejar la
        # identidad de destino cuando se pudo resolver, en vez de arrastrar
        # siempre el usuario de la red origen bajo el dominio nuevo.
        if identity["username"]:
            target_url = transform_story_url_to_platform(
                replace_story_url_account_segment(original_url, identity["username"]),
                effective_target,
            ) or target_url
        if target_url in existing_urls:
            skipped += 1
            continue
        ws.cell(row=target_row_idx, column=url_col, value=target_url)
        ws.cell(row=target_row_idx, column=domain_col, value=f"{effective_target}.com")
        ws.cell(row=target_row_idx, column=page_type_col, value=effective_target)
        if thread_url_col:
            ws.cell(row=target_row_idx, column=thread_url_col, value=target_url)
        if query_id_col:
            ws.cell(row=target_row_idx, column=query_id_col, value=identity["query_id"])
        if query_name_col:
            ws.cell(row=target_row_idx, column=query_name_col, value=identity["query_name"])
        if language_col and identity["language"]:
            ws.cell(row=target_row_idx, column=language_col, value=identity["language"])
        if country_col and identity["country_code"]:
            ws.cell(row=target_row_idx, column=country_col, value=identity["country_code"])
        followers = identity["followers"]
        if estimated_col:
            ws.cell(row=target_row_idx, column=estimated_col, value=followers or "")
        if potential_col:
            ws.cell(row=target_row_idx, column=potential_col, value=followers or "")
        if effective_target in {"instagram", "facebook"} and instagram_followers_col:
            ws.cell(row=target_row_idx, column=instagram_followers_col, value=followers or "")
        apply_duplicate_target_account_fields(ws, target_row_idx, header_to_col, effective_target, identity)

        # Identificadores únicos del recurso origen: no existen todavía en la
        # red destino (no hubo una captura real ahí), así que no deben viajar
        # copiados como si fueran válidos para la nueva fila.
        resource_col = header_to_col.get("Resource Id")
        source_resource_id = ws.cell(row=source_row_idx, column=resource_col).value if resource_col else ""
        for header in UNIQUE_PER_RESOURCE_COLUMNS:
            col = header_to_col.get(header)
            if col:
                ws.cell(row=target_row_idx, column=col, value="")
        if resource_col:
            # La nota duplicada es otra nota en la red destino: necesita su
            # propio Resource Id (si repitiera el de la origen, el sistema
            # externo la tomaría como duplicado y la descartaría).
            ws.cell(row=target_row_idx, column=resource_col, value=generar_resource_id(
                "stories-duplicada", effective_target, source_resource_id, target_url,
            ))

        # Columnas de métricas específicas de UNA red: las de la red origen ya
        # no describen esta fila (se limpian) y las de la red destino se
        # inicializan en 0, igual que lo haría una captura nativa recién
        # creada de esa red.
        for header in PLATFORM_SPECIFIC_ENGAGEMENT_COLUMNS.get(effective_source, []):
            col = header_to_col.get(header)
            if col:
                ws.cell(row=target_row_idx, column=col, value="")
        for header in PLATFORM_SPECIFIC_ENGAGEMENT_COLUMNS.get(effective_target, []):
            if header == "Facebook Author ID":
                continue  # requiere el ID real de la cuenta en Facebook; no se inventa.
            col = header_to_col.get(header)
            if col:
                ws.cell(row=target_row_idx, column=col, value=0)

        validation_problems.extend(
            validate_story_duplicate_row(ws, header_to_col, source_row_idx, target_row_idx, effective_source, effective_target)
        )

        existing_urls.add(target_url)
        created_pairs[original_url] = target_url
        appended += 1

    if appended:
        _highlight_resource_id_column(ws, header_to_col)
        ws.cell(row=2, column=2, value=f"1 to {ws.max_row - 9} of {ws.max_row - 9}")
        _update_workbook_header_date_range(ws, header_to_col)
        wb.save(resolved)
        csv_target_meta = {}
        if created_pairs:
            first_source_url = next(iter(created_pairs.keys()))
            first_source_platform = story_platform_from_url(first_source_url)
            first_target_platform = target_platform or opposite_story_platform(first_source_platform)
            first_profile = resolve_target_profile_for_duplicate(profile_id, folder_username, "", first_source_platform, story_username_from_url(first_source_url))
            csv_target_meta = meta_de_cuenta_destino((first_profile or {}).get(first_target_platform) or {}, target_username)
        _append_story_duplicates_to_csv(resolved.with_name("resultados.csv"), created_pairs, target_platform or "facebook", csv_target_meta)

    return {
        "ok": True,
        "message": f"Duplicadas: {appended}. Omitidas: {skipped}.",
        "duplicated": appended,
        "skipped": skipped,
        "file": str(resolved),
        "validation_problems": validation_problems,
    }


def duplicate_instagram_stories(payload):
    """Compatibilidad con el botón manual anterior."""
    path = payload.get("path") or ""
    selected_rows = payload.get("rows") or []
    if not selected_rows:
        raise ValueError("Selecciona al menos una historia para duplicar.")
    return duplicate_story_rows_in_workbook(
        path,
        selected_rows=selected_rows,
        source_platform=payload.get("source_platform") or "instagram",
        target_platform=payload.get("target_platform") or "facebook",
        profile_id=payload.get("profile_id") or "",
    )


