"""Historial de lo ya capturado por cliente, para no repetirlo en tandas siguientes.

Cada fila de un Mention Export se reduce a una clave estable:
- historia / post: su URL (única por historia y por publicación);
- comentario: URL + autor + fecha + texto (en TikTok la URL del comentario es la del video).

Solo se guardan huellas cortas (no el contenido), en Configuracion/Tandas/historial/<cliente>.json.
Si el archivo falta o está dañado se trabaja como si no hubiera historial: nunca bloquea una tanda.
"""
import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple
from vantia.tipos_entrada import es_publicacion

_ESQUEMA = re.compile(r"^https?://(www\.)?", re.IGNORECASE)


def _normalizar_url(url) -> str:
    return _ESQUEMA.sub("", str(url or "").strip().split("#")[0]).rstrip("/")


def _normalizar_texto(texto) -> str:
    return " ".join(str(texto or "").lower().split())[:160]


def clave_fila(fila: Dict) -> Optional[str]:
    """Huella de la fila, o None si no se puede identificar (en ese caso nunca se descarta)."""
    tipo = fila.get("Thread Entry Type")
    url = _normalizar_url(fila.get("Url"))
    if not url:
        return None
    if tipo in ("stories", "post", "reel"):
        # Un reel usa la misma huella que un post: lo ya subido antes como «post» no se vuelve a subir.
        texto = f"{'post' if tipo == 'reel' else tipo}|{url}"
    elif tipo == "share":
        texto = "share|" + "|".join([
            url,
            _normalizar_texto(fila.get("Author")),
            str(fila.get("Date") or "").strip(),
            _normalizar_texto(fila.get("Full Text") or fila.get("Snippet") or fila.get("Title")),
        ])
    else:
        return None
    return hashlib.sha1(texto.encode("utf-8")).hexdigest()[:16]


class Historial:
    """Claves ya capturadas de un cliente (se guardan en disco con `guardar`)."""

    def __init__(self, ruta: Optional[Path] = None):
        self.ruta = Path(ruta) if ruta else None
        self.claves: Dict[str, str] = {}
        if self.ruta and self.ruta.exists():
            try:
                datos = json.loads(self.ruta.read_text(encoding="utf-8"))
                self.claves = {str(k): str(v) for k, v in (datos.get("claves") or {}).items()}
            except (OSError, ValueError, AttributeError):
                self.claves = {}

    def contiene(self, clave: str) -> bool:
        return clave in self.claves

    def registrar(self, filas: Iterable[Dict]) -> int:
        """Anota las filas capturadas; devuelve cuántas claves nuevas entraron."""
        hoy = date.today().isoformat()
        antes = len(self.claves)
        for fila in filas:
            clave = clave_fila(fila)
            if clave:
                self.claves.setdefault(clave, hoy)
        return len(self.claves) - antes

    def guardar(self) -> None:
        if not self.ruta:
            return
        try:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            temporal = self.ruta.with_name(self.ruta.name + ".tmp")
            temporal.write_text(json.dumps({"version": 1, "claves": self.claves}, ensure_ascii=False), encoding="utf-8")
            os.replace(temporal, self.ruta)
        except OSError:
            pass  # sin historial en disco solo se pierde la omisión de repetidos en la próxima tanda


def ruta_historial(carpeta: Path, cliente_id) -> Path:
    seguro = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(cliente_id)) or "cliente"
    return Path(carpeta) / "historial" / f"{seguro}.json"


def filtrar(filas: List[Dict], historial: Optional[Historial]) -> Tuple[List[Dict], Dict[str, int], Set[int]]:
    """Quita lo que ya estaba en el historial o se repite dentro del mismo lote.

    - Historia / comentario ya capturado: se descarta.
    - Post ya capturado: se descarta, salvo que traiga comentarios nuevos; en ese caso
      se conserva como encabezado de esos comentarios (para que el Excel los agrupe).
    Devuelve (filas que se quedan, conteo de omitidas por tipo, posiciones omitidas)."""
    historial = historial or Historial()
    vistas: Set[str] = set()
    es_nueva: List[bool] = []
    nuevos_por_hilo: Dict[str, int] = {}
    for fila in filas:
        clave = clave_fila(fila)
        nueva = clave is None or (clave not in vistas and not historial.contiene(clave))
        if clave is not None:
            vistas.add(clave)
        es_nueva.append(nueva)
        if nueva and fila.get("Thread Entry Type") == "share":
            hilo = _normalizar_url(fila.get("Thread URL"))
            nuevos_por_hilo[hilo] = nuevos_por_hilo.get(hilo, 0) + 1

    quedan: List[Dict] = []
    omitidas: Dict[str, int] = {}
    descartadas: Set[int] = set()
    contexto: Set[str] = set()
    for posicion, (fila, nueva) in enumerate(zip(filas, es_nueva)):
        tipo = fila.get("Thread Entry Type")
        conservar = nueva
        if es_publicacion(tipo):
            clave = clave_fila(fila)
            if nueva:
                contexto.add(clave)
            elif clave not in contexto:
                # Post repetido que sí trae comentarios nuevos: se queda una sola vez como encabezado.
                conservar = nuevos_por_hilo.get(_normalizar_url(fila.get("Thread URL")), 0) > 0
                if conservar:
                    contexto.add(clave)
        if conservar:
            quedan.append(fila)
        else:
            descartadas.add(posicion)
            nombre = {"stories": "historias", "post": "posts", "reel": "posts", "share": "comentarios"}.get(tipo, "otras")
            omitidas[nombre] = omitidas.get(nombre, 0) + 1
    return quedan, omitidas, descartadas


def texto_de_omitidas(omitidas: Dict[str, int]) -> str:
    if not omitidas:
        return ""
    partes = [f"{n} {nombre}" for nombre, n in omitidas.items() if n]
    return "Omitidos por estar ya capturados en una tanda anterior: " + ", ".join(partes) + "."
