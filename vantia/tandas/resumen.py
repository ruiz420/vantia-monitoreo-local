"""Resumen de la tanda en un TXT: qué hay que subir y cómo, cliente por cliente.

    TANDA 6

    * BANCAMÍA: 1 historia en Facebook y 1 en Instagram. Subir manualmente.
    * CAJAANDINA: Subir adjuntos.

    Revisar el LK de todos los clientes de esta tanda

Con poco contenido (hasta el umbral de carga manual) se dice qué es y que se suba a mano; con más, que se suba el Excel
con sus adjuntos. Si un cliente tiene pocos posts de TikTok o YouTube se deja el enlace de cada uno. El archivo queda en la
carpeta de la tanda, uno por ejecución, y se escribe con BOM para que el Bloc de notas muestre bien las tildes.
"""
from pathlib import Path
from typing import Dict, Iterable, List
from vantia.tipos_entrada import es_publicacion

ETIQUETA_RED = {"instagram": "Instagram", "facebook": "Facebook", "youtube": "YouTube", "tiktok": "TikTok", "linkedin": "LinkedIn"}
POST_DE = {"tiktok": "post{s} de TikTok", "youtube": "video{s} de YouTube", "linkedin": "post{s} de LinkedIn",
           "instagram": "post{s} de Instagram", "facebook": "post{s} de Facebook"}
REDES_CON_ENLACE = ("tiktok", "youtube")          # pocos posts de estas redes: se deja el enlace
ORDEN_HISTORIAS = ("facebook", "instagram")
CIERRE = "Revisar el LK de todos los clientes de esta tanda"


def _plural(n: int, palabra: str) -> str:
    return palabra.format(s="" if n == 1 else "s")


def _unir(partes: List[str]) -> str:
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " y " + partes[-1]


def contenido_de(filas: Iterable[Dict]) -> Dict:
    """Historias por red y posts (con su enlace) por red, a partir de las filas del Excel del cliente."""
    historias: Dict[str, int] = {}
    posts: Dict[str, List[str]] = {}
    for fila in filas:
        red = str(fila.get("Page Type") or "").strip().lower()
        tipo = str(fila.get("Thread Entry Type") or "").strip().lower()
        if tipo == "stories":
            historias[red] = historias.get(red, 0) + 1
        elif es_publicacion(tipo):                  # posts y reels
            posts.setdefault(red, []).append(str(fila.get("Url") or fila.get("Thread URL") or "").strip())
    return {"historias": historias, "posts": posts}


def descripcion_de(contenido: Dict) -> str:
    """«1 historia en Facebook y 1 en Instagram», «2 posts de TikTok»..."""
    partes: List[str] = []
    for red in ORDEN_HISTORIAS + tuple(r for r in contenido["historias"] if r not in ORDEN_HISTORIAS):
        n = contenido["historias"].get(red, 0)
        if n:
            texto = f"{n} historia{'' if n == 1 else 's'} en {ETIQUETA_RED.get(red, red)}" if not any("historia" in p for p in partes) \
                else f"{n} en {ETIQUETA_RED.get(red, red)}"
            partes.append(texto)
    for red, enlaces in contenido["posts"].items():
        partes.append(f"{len(enlaces)} {_plural(len(enlaces), POST_DE.get(red, 'post{s}'))}")
    return _unir(partes)


def total_de(contenido: Dict) -> int:
    return sum(contenido["historias"].values()) + sum(len(v) for v in contenido["posts"].values())


def lineas_de_cliente(nombre: str, contenido: Dict, hay_adjuntos: bool, errores: List[str], umbral: int) -> List[str]:
    total = total_de(contenido)
    if total == 0:
        lineas = [f"* {nombre.upper()}: sin contenido nuevo."]
    elif umbral and total <= umbral:
        lineas = [f"* {nombre.upper()}: {descripcion_de(contenido)}. Subir manualmente."]
    else:
        lineas = [f"* {nombre.upper()}: {'Subir adjuntos.' if hay_adjuntos else 'Subir el Excel.'}"]
    for red in REDES_CON_ENLACE:                                    # pocos posts de TikTok o YouTube: se deja el enlace
        enlaces = [e for e in contenido["posts"].get(red, []) if e]
        if enlaces and umbral and len(enlaces) <= umbral:
            lineas.append(f"    {ETIQUETA_RED[red]} ({len(enlaces)} {_plural(len(enlaces), 'post{s}' if red == 'tiktok' else 'video{s}')}), enlace{'' if len(enlaces) == 1 else 's'}:")
            lineas.extend(f"      {e}" for e in enlaces)
    lineas.extend(f"    ⚠ {e}" for e in errores)
    return lineas


def construir_resumen(nombre_tanda: str, pasos: List[Dict], cargas: Dict, clientes: Dict, umbral: int) -> str:
    """`cargas`: cliente_id -> (clave de carga, nombre, perfil); `clientes`: clave -> ExcelCliente (con .filas y .carpeta)."""
    orden: List[str] = []
    for paso in pasos:
        clave = cargas[str(paso["cliente_id"])][0]
        if clave not in orden:
            orden.append(clave)
    nombres = {cargas[c][0]: cargas[c][1] for c in cargas}
    lineas = [(nombre_tanda or "TANDA").upper(), ""]
    for clave in orden:
        excel = clientes.get(clave)
        contenido = contenido_de(excel.filas) if excel else {"historias": {}, "posts": {}}
        adjuntos = Path(excel.carpeta) / "Adjuntos historias" if excel else None
        hay_adjuntos = bool(adjuntos and adjuntos.is_dir() and any(adjuntos.iterdir()))
        errores = []
        for paso in pasos:
            if cargas[str(paso["cliente_id"])][0] == clave and paso.get("estado") == "error":
                que = "historias" if paso.get("tipo") == "historias" else "posts"
                detalle = " ".join(str(paso.get("detalle") or "").split())[:140]
                errores.append(f"No se pudo capturar {que} de {ETIQUETA_RED.get(paso.get('red'), paso.get('red'))}"
                               f"{': ' + detalle if detalle else ''}. Subir a mano.")
        lineas.extend(lineas_de_cliente(excel.nombre if excel else nombres.get(clave, clave), contenido, hay_adjuntos, errores, umbral))
    lineas.extend(["", CIERRE, ""])
    return "\n".join(lineas)


def escribir_resumen(carpeta_tanda: Path, sello: str, nombre_tanda: str, pasos: List[Dict], cargas: Dict, clientes: Dict, umbral: int) -> Path:
    carpeta_tanda = Path(carpeta_tanda)
    carpeta_tanda.mkdir(parents=True, exist_ok=True)
    ruta = carpeta_tanda / f"Resumen {nombre_tanda or 'tanda'} - {sello}.txt"
    ruta.write_text(construir_resumen(nombre_tanda, pasos, cargas, clientes, umbral), encoding="utf-8-sig")
    return ruta
