"""Plantilla configurable del Excel de salida.

Por defecto Vantia escribe el formato «Mention Data Export» (129 columnas, encabezados en la fila 9). Otra empresa
puede definir el suyo en Configuración → «Plantilla del Excel» (se guarda en Configuracion/plantilla_excel.json):

{
  "nombre": "Mi empresa",
  "hoja": "Menciones",
  "encabezado": [["Reporte de menciones", ""], ["Consulta", "{query_name}"], ["Desde", "{inicio}"], ["Hasta", "{fin}"]],
  "fila_columnas": 6,
  "numerar_filas": false,
  "formato_fecha": "%d/%m/%Y %H:%M",
  "columnas": [
    {"titulo": "Fecha", "campo": "Date"},
    {"titulo": "Red", "campo": "Page Type", "valores": {"news": "Prensa", "instagram": "Instagram"}},
    {"titulo": "Texto", "campo": "Full Text"},
    {"titulo": "Fuente", "valor": "Vantia"}
  ]
}

- «campo»: cualquier columna del formato estándar (ver CAMPOS_DISPONIBLES / Configuración muestra la lista).
- «valor»: un texto fijo para todas las filas. Una columna lleva «campo» o «valor».
- «valores»: reemplazos opcionales del contenido (p. ej. {"Neutra": "neutral"}).
- En «encabezado» se pueden usar {project_id}, {query_id}, {query_name}, {inicio}, {fin}, {total} y {rango}
  («1 to N of N»).
- «formato_fecha» se aplica a las columnas que vienen de «Date» (formato de Python: %Y año, %m mes, %d día...).
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from vantia.config import CONFIG_DIR

ARCHIVO = "plantilla_excel.json"
_MARCADORES = ("project_id", "query_id", "query_name", "inicio", "fin", "total", "rango")


def ruta() -> Path:
    return CONFIG_DIR / ARCHIVO


def campos_disponibles() -> list:
    """Columnas del formato estándar que se pueden usar como «campo»."""
    from vantia.exporters import load_stories_export_schema

    headers = load_stories_export_schema()[0]
    return [h for h in headers if h]


def validar(plantilla: dict, campos=None) -> dict:
    """Devuelve la plantilla normalizada o lanza ValueError con un mensaje claro para la persona."""
    if not isinstance(plantilla, dict):
        raise ValueError("La plantilla debe ser un objeto JSON: { ... }.")
    columnas = plantilla.get("columnas")
    if not isinstance(columnas, list) or not columnas:
        raise ValueError("La plantilla necesita «columnas»: una lista con al menos una columna.")
    campos = set(campos if campos is not None else campos_disponibles())
    normalizadas, titulos = [], set()
    for n, col in enumerate(columnas, 1):
        if not isinstance(col, dict) or not str(col.get("titulo") or "").strip():
            raise ValueError(f"La columna {n} necesita un «titulo».")
        titulo = str(col["titulo"]).strip()
        if titulo.lower() in titulos:
            raise ValueError(f"La columna «{titulo}» está repetida.")
        titulos.add(titulo.lower())
        tiene_campo, tiene_valor = "campo" in col, "valor" in col
        if tiene_campo == tiene_valor:
            raise ValueError(f"La columna «{titulo}» debe llevar «campo» (un dato de la captura) o «valor» (texto fijo), no ambos.")
        if tiene_campo and col["campo"] not in campos:
            raise ValueError(f"La columna «{titulo}» usa el campo «{col['campo']}», que no existe. Revisa la lista de campos disponibles.")
        valores = col.get("valores") or {}
        if not isinstance(valores, dict):
            raise ValueError(f"En la columna «{titulo}», «valores» debe ser un objeto {{\"original\": \"nuevo\"}}.")
        normalizadas.append({"titulo": titulo, **({"campo": col["campo"]} if tiene_campo else {"valor": str(col["valor"])}),
                             **({"valores": {str(k): v for k, v in valores.items()}} if valores else {})})
    encabezado = plantilla.get("encabezado") or []
    if not isinstance(encabezado, list) or any(not isinstance(l, (list, tuple)) or len(l) > 2 for l in encabezado):
        raise ValueError("«encabezado» debe ser una lista de líneas [\"Etiqueta\", \"valor\"].")
    fila = int(plantilla.get("fila_columnas") or (len(encabezado) + 2))
    if fila <= len(encabezado):
        raise ValueError(f"«fila_columnas» ({fila}) debe ir debajo del encabezado (más de {len(encabezado)}).")
    formato = str(plantilla.get("formato_fecha") or "%Y-%m-%d %H:%M:%S")
    try:
        datetime(2026, 1, 2, 3, 4, 5).strftime(formato)
    except Exception as exc:
        raise ValueError(f"«formato_fecha» no es válido: {exc}") from exc
    return {
        "nombre": str(plantilla.get("nombre") or "Personalizada"),
        "hoja": str(plantilla.get("hoja") or "Sheet1")[:31],
        "encabezado": [[str(l[0]) if l else "", str(l[1]) if len(l) > 1 else ""] for l in encabezado],
        "fila_columnas": fila,
        "numerar_filas": bool(plantilla.get("numerar_filas", False)),
        "formato_fecha": formato,
        "columnas": normalizadas,
    }


def cargar():
    """La plantilla personalizada guardada, o None (formato estándar)."""
    try:
        datos = json.loads(ruta().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(datos, dict) or not datos.get("activa", True):
        return None
    try:
        return validar(datos)
    except ValueError as exc:
        print(f"La plantilla del Excel tiene un error y se usa el formato estándar: {exc}")
        return None


def guardar(plantilla: dict) -> dict:
    normalizada = validar(plantilla)
    ruta().parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta().with_name(ARCHIVO + ".tmp")
    temporal.write_text(json.dumps(normalizada, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporal, ruta())
    return normalizada


def quitar() -> None:
    ruta().unlink(missing_ok=True)


def ejemplo() -> dict:
    """Plantilla de ejemplo para empezar (columnas más usadas)."""
    return {
        "nombre": "Mi empresa",
        "hoja": "Menciones",
        "encabezado": [["Reporte de menciones", ""], ["Consulta", "{query_name}"], ["Desde", "{inicio}"], ["Hasta", "{fin}"], ["Total", "{total}"]],
        "fila_columnas": 7,
        "numerar_filas": True,
        "formato_fecha": "%d/%m/%Y %H:%M",
        "columnas": [
            {"titulo": "Fecha", "campo": "Date"},
            {"titulo": "Red", "campo": "Page Type", "valores": {"news": "Prensa", "instagram": "Instagram", "facebook": "Facebook",
                                                              "tiktok": "TikTok", "youtube": "YouTube", "linkedin": "LinkedIn"}},
            {"titulo": "Tipo", "campo": "Thread Entry Type", "valores": {"post": "Publicación", "reel": "Reel", "share": "Comentario", "stories": "Historia"}},
            {"titulo": "Autor", "campo": "Author"},
            {"titulo": "Título", "campo": "Title"},
            {"titulo": "Texto", "campo": "Full Text"},
            {"titulo": "Enlace", "campo": "Url"},
            {"titulo": "Medio", "campo": "Publication Name"},
            {"titulo": "Seguidores", "campo": "Potential Audience"},
            {"titulo": "Me gusta", "campo": "Likes"},
            {"titulo": "Sentimiento", "campo": "Sentiment", "valores": {"Neutra": "Neutral"}},
            {"titulo": "Fuente", "valor": "Vantia"},
        ],
    }


def _fecha(valor, formato: str):
    texto = str(valor or "").strip()
    for patron in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto[:26], patron).strftime(formato)
        except ValueError:
            continue
    return valor


def construir(plantilla: dict, mapped_rows, contexto: dict):
    """(líneas de encabezado ya llenas, títulos de columnas, filas de valores) según la plantilla."""
    datos = {k: ("" if contexto.get(k) is None else contexto.get(k)) for k in _MARCADORES}
    datos["total"] = len(mapped_rows)
    datos["rango"] = f"1 to {len(mapped_rows)} of {len(mapped_rows)}"
    encabezado = []
    for etiqueta, valor in plantilla["encabezado"]:
        if valor.strip() == "{total}":                      # el total como número, no como texto
            encabezado.append((etiqueta, len(mapped_rows)))
            continue
        try:
            encabezado.append((etiqueta.format(**datos), valor.format(**datos)))
        except (KeyError, IndexError, ValueError):
            encabezado.append((etiqueta, valor))
    titulos = (["#"] if plantilla["numerar_filas"] else []) + [c["titulo"] for c in plantilla["columnas"]]
    filas = []
    for n, mapped in enumerate(mapped_rows, 1):
        fila = [n] if plantilla["numerar_filas"] else []
        for col in plantilla["columnas"]:
            if "valor" in col:
                valor = col["valor"]
            else:
                valor = mapped.get(col["campo"], "")
                if col["campo"] == "Date":
                    valor = _fecha(valor, plantilla["formato_fecha"])
            reemplazos = col.get("valores")
            if reemplazos and str(valor) in reemplazos:
                valor = reemplazos[str(valor)]
            fila.append(valor)
        filas.append(fila)
    return encabezado, titulos, filas


def escribir_copia(xlsx_estandar: Path, mapped_rows, contexto: dict, colorear=None):
    """Si hay plantilla personalizada, escribe «<archivo> - <nombre>.xlsx» junto al Excel estándar (que se sigue
    generando igual: la app lo vuelve a leer para tandas, historias y «completar seguidores»). Devuelve la ruta o None."""
    plantilla = cargar()
    if plantilla is None:
        return None
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    encabezado, titulos, filas = construir(plantilla, mapped_rows, contexto)
    wb = Workbook()
    ws = wb.active
    ws.title = plantilla["hoja"]
    for n, (etiqueta, valor) in enumerate(encabezado, 1):
        ws.cell(row=n, column=1, value=etiqueta)
        if valor != "":
            ws.cell(row=n, column=2, value=valor)
    fila_titulos = plantilla["fila_columnas"]
    for c, titulo in enumerate(titulos, 1):
        ws.cell(row=fila_titulos, column=c, value=titulo).font = Font(bold=True)
    bandas = [PatternFill(fill_type="solid", fgColor="DDEBF7"), PatternFill(fill_type="solid", fgColor="E2EFDA")]
    turno = 0
    for r, (fila, mapped) in enumerate(zip(filas, mapped_rows), fila_titulos + 1):
        relleno = None
        if colorear is not None and colorear(mapped):
            relleno, turno = bandas[turno % 2], turno + 1
        for c, valor in enumerate(fila, 1):
            celda = ws.cell(row=r, column=c, value=valor)
            if relleno is not None:
                celda.fill = relleno
    ws.freeze_panes = ws.cell(row=fila_titulos + 1, column=1)
    for c in range(1, len(titulos) + 1):
        ws.column_dimensions[ws.cell(row=fila_titulos, column=c).column_letter].width = 20
    nombre = "".join(ch for ch in plantilla["nombre"] if ch.isalnum() or ch in " -_").strip() or "plantilla"
    destino = Path(xlsx_estandar).with_name(f"{Path(xlsx_estandar).stem} - {nombre}.xlsx")
    temporal = destino.with_name(destino.name + ".tmp")
    wb.save(temporal)
    os.replace(temporal, destino)
    print(f"OK Excel con la plantilla «{plantilla['nombre']}»: {destino}")
    return destino
