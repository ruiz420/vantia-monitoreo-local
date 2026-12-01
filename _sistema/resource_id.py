"""Generador único de "Resource Id" para todos los exports (posts, comentarios,
menciones e historias).

El ID es alfanumérico en mayúsculas (A-Z, 0-9), de 14 caracteres por defecto
(~36^14 combinaciones), y determinista: las mismas partes de identidad dan
siempre el mismo ID, así re-exportar una nota no le cambia el registro.
"""
import hashlib

ALFABETO = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
LONGITUD_POR_DEFECTO = 14


def generar_resource_id(*partes, longitud: int = LONGITUD_POR_DEFECTO) -> str:
    base = "|".join(str(parte or "").strip() for parte in partes)
    numero = int.from_bytes(hashlib.sha256(base.encode("utf-8")).digest(), "big")
    caracteres = []
    for _ in range(longitud):
        numero, resto = divmod(numero, len(ALFABETO))
        caracteres.append(ALFABETO[resto])
    return "".join(caracteres)
