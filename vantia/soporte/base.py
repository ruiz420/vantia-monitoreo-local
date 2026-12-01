"""Lectura de knowledge/soporte.md: una entrada por bloque "### id".

Formato de cada entrada (se edita a mano, sin herramientas):

    ### sesion_renovar
    Título: Renovar la sesión de Instagram o Facebook
    Preguntas: ¿cómo renuevo la sesión? | la sesión venció | no me deja entrar
    Palabras: sesion, login, cookies
    Acciones: Abrir Configuración -> panel:config
    Relacionadas: sesion_vencida, iniciar_app
    Responde:
    Texto de la respuesta, con pasos y viñetas "- ".
"""
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from vantia.config import KNOWLEDGE_DIR

RUTA_CONOCIMIENTO = KNOWLEDGE_DIR / "soporte.md"


@dataclass
class Entrada:
    id: str
    titulo: str = ""
    preguntas: List[str] = field(default_factory=list)
    palabras: List[str] = field(default_factory=list)
    acciones: List[Dict[str, str]] = field(default_factory=list)
    relacionadas: List[str] = field(default_factory=list)
    respuesta: str = ""


def _separar(valor: str, separador: str) -> List[str]:
    return [parte.strip() for parte in valor.split(separador) if parte.strip()]


def _accion(texto: str) -> Optional[Dict[str, str]]:
    # "Abrir Configuración -> panel:config"  |  "Ver guía -> entrada:tandas_que_son"
    if "->" not in texto:
        return None
    etiqueta, destino = [p.strip() for p in texto.split("->", 1)]
    tipo, _, valor = destino.partition(":")
    return {"texto": etiqueta, tipo.strip(): valor.strip()} if etiqueta and valor else None


def parsear(texto: str) -> List[Entrada]:
    entradas: List[Entrada] = []
    for bloque in re.split(r"(?m)^### +", texto)[1:]:
        lineas = bloque.split("\n")
        entrada = Entrada(id=lineas[0].strip())
        cuerpo: List[str] = []
        en_respuesta = False
        for linea in lineas[1:]:
            if en_respuesta:
                cuerpo.append(linea)
                continue
            clave, _, valor = linea.partition(":")
            clave = clave.strip().lower()
            if clave == "título" or clave == "titulo":
                entrada.titulo = valor.strip()
            elif clave == "preguntas":
                entrada.preguntas = _separar(valor, "|")
            elif clave == "palabras":
                entrada.palabras = _separar(valor, ",")
            elif clave == "acciones":
                entrada.acciones = [a for a in (_accion(x) for x in _separar(valor, ";")) if a]
            elif clave == "relacionadas":
                entrada.relacionadas = _separar(valor, ",")
            elif clave == "responde":
                en_respuesta = True
        entrada.respuesta = "\n".join(cuerpo).strip()
        if entrada.id and entrada.titulo and entrada.respuesta:
            entradas.append(entrada)
    return entradas


_CACHE: Dict[str, object] = {"mtime": None, "ruta": None, "entradas": []}


def cargar(ruta: Optional[Path] = None) -> List[Entrada]:
    """Entradas de la base; se relee solo si el archivo cambió (se puede editar con la app abierta)."""
    ruta = Path(ruta or RUTA_CONOCIMIENTO)
    try:
        mtime = ruta.stat().st_mtime
    except OSError:
        return []
    if _CACHE["ruta"] != str(ruta) or _CACHE["mtime"] != mtime:
        _CACHE.update(ruta=str(ruta), mtime=mtime, entradas=parsear(ruta.read_text(encoding="utf-8")))
    return list(_CACHE["entradas"])  # type: ignore[arg-type]


def por_id(entradas: List[Entrada]) -> Dict[str, Entrada]:
    return {e.id: e for e in entradas}
