"""Excel único por cliente de una tanda: historias + posts con comentarios de todas
las redes, en el formato Mention Data Export de 129 columnas.

- Cada post que tiene comentarios va resaltado (alternando dos colores); sus
  comentarios quedan debajo y sin color. Las historias y los posts sin
  comentarios no se colorean.
- El Excel se reescribe completo después de cada paso, así que si la tanda se
  interrumpe ya contiene todo lo capturado hasta ese momento.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

from vantia.exporters import (
    _group_comments_under_posts,
    _map_csv_rows,
    _write_mention_export_workbook,
    load_stories_export_schema,
)
from vantia.tipos_entrada import es_publicacion


def leer_filas_mention(xlsx_path: Path) -> List[Dict]:
    """Filas (dict por encabezado) de un Mention Data Export ya generado (encabezados en la fila 9)."""
    from openpyxl import load_workbook

    libro = load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        filas = list(libro.active.iter_rows(min_row=9, values_only=True))
    finally:
        libro.close()  # en Windows el archivo no se puede mover mientras siga abierto
    if not filas:
        return []
    encabezados = [str(c) if c is not None else "" for c in filas[0]]
    salida = []
    for valores in filas[1:]:
        if not any(v not in (None, "") for v in valores):
            continue
        salida.append({h: ("" if v is None else v) for h, v in zip(encabezados, valores) if h})
    return salida


def filas_posts_y_comentarios(
    posts_csv: Optional[Path],
    comentarios_csv: Optional[Path],
    red: str,
    query_id: str,
    query_name: str,
    meta: Dict,
    limpiar_titulos: bool,
    terminos_protegidos: List[str],
    registrar_cambios: bool,
) -> List[Dict]:
    """Filas del post seguidas de sus comentarios (mismo emparejamiento que Posts + Comentarios)."""
    posts, comentarios = [], []
    if posts_csv and Path(posts_csv).exists():
        posts = _map_csv_rows(Path(posts_csv), red, "post", query_id, query_name, meta,
                              limpiar_titulos, terminos_protegidos, registrar_cambios)
    if comentarios_csv and Path(comentarios_csv).exists():
        comentarios = _map_csv_rows(Path(comentarios_csv), red, "share", query_id, query_name, meta,
                                    limpiar_titulos, terminos_protegidos, registrar_cambios)
    filas = _group_comments_under_posts(posts, comentarios)
    for fila in filas:
        fila["Date"] = _fecha_colombia(fila.get("Date", ""))
    return marcar_posts_con_comentarios(filas)


def _fecha_colombia(valor):
    """El scraper de YouTube guarda fechas ISO en UTC ("2024-12-29T20:21:01Z"); el resto del Excel
    va en hora de Colombia con formato "AAAA-MM-DD HH:MM:SS"."""
    texto = str(valor or "")
    if "T" not in texto or not texto.endswith("Z"):
        return valor
    try:
        utc = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return valor
    return utc.astimezone(timezone(timedelta(hours=-5))).strftime("%Y-%m-%d %H:%M:%S")


def marcar_posts_con_comentarios(filas: List[Dict]) -> List[Dict]:
    """Marca (clave interna "_resaltar") los posts que traen comentarios justo debajo."""
    for i, fila in enumerate(filas):
        siguiente = filas[i + 1] if i + 1 < len(filas) else None
        fila["_resaltar"] = bool(
            es_publicacion(fila.get("Thread Entry Type"))
            and siguiente is not None
            and siguiente.get("Thread Entry Type") == "share"
            and siguiente.get("Thread URL") == fila.get("Thread URL")
        )
    return filas


def escribir_excel_cliente(
    ruta: Path,
    filas: List[Dict],
    query_id: str,
    query_name: str,
    project_id: str,
    limpiar_titulos: bool = False,
    terminos_protegidos: Optional[List[str]] = None,
) -> Path:
    """Escribe todas las filas del cliente en un solo Excel, resaltando los posts con comentarios."""
    encabezados, proyecto_def, query_def, nombre_def = load_stories_export_schema()
    return _write_mention_export_workbook(
        Path(ruta), filas, encabezados,
        (query_id or query_def).strip(), (query_name or nombre_def).strip(), (project_id or proyecto_def).strip(),
        limpiar_titulos, list(terminos_protegidos or []), False,
        band_predicate=lambda fila: bool(fila.get("_resaltar")),
    )
