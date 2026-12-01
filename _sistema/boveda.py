"""Bóveda de secretos de Vantia: cifra sesiones, cookies y claves con DPAPI de Windows.

DPAPI (CryptProtectData) es el mismo mecanismo que usan Windows y Chrome para guardar contraseñas: lo cifrado
solo se puede descifrar con la MISMA cuenta de Windows en el MISMO equipo. Si alguien copia la carpeta
%APPDATA%\\Vantia a otro PC (o la lee otra cuenta de Windows), las sesiones no le sirven: hay que volver a
conectar las cuentas. Sin dependencias nuevas: solo ctypes (viene con Python).

Límite honesto: un programa malicioso que ya corre COMO tu usuario de Windows sí puede pedirle a DPAPI que
descifre. DPAPI protege contra copias de la carpeta, robos de disco, otras cuentas y respaldos expuestos.

Formato en disco: "vantia-dpapi:1:" + base64 del bloque cifrado. Los archivos viejos en texto plano se siguen
leyendo, y se cifran solos la próxima vez que se guardan (o al arrancar la app, ver vantia.config.migrar_secretos).
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
from pathlib import Path

PREFIJO = "vantia-dpapi:1:"
_ENTROPIA = b"Vantia Monitoreo / boveda v1"     # separa los secretos de Vantia de otros datos DPAPI del usuario
_SIN_INTERFAZ = 0x1                                 # CRYPTPROTECT_UI_FORBIDDEN


class BovedaError(Exception):
    """No se pudo cifrar o descifrar (p. ej., el archivo viene de otro equipo u otra cuenta de Windows)."""


def disponible() -> bool:
    return os.name == "nt"


if disponible():
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _crypt32.CryptProtectData.argtypes = [ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.POINTER(_Blob),
                                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob),
                                            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p


def _dpapi(cifrando: bool, datos: bytes) -> bytes:
    if not disponible():
        raise BovedaError("El cifrado de secretos (DPAPI) solo existe en Windows.")
    buf_datos = ctypes.create_string_buffer(datos, len(datos))
    buf_entropia = ctypes.create_string_buffer(_ENTROPIA, len(_ENTROPIA))
    entrada = _Blob(len(datos), ctypes.cast(buf_datos, ctypes.POINTER(ctypes.c_char)))
    entropia = _Blob(len(_ENTROPIA), ctypes.cast(buf_entropia, ctypes.POINTER(ctypes.c_char)))
    salida = _Blob()
    if cifrando:
        ok = _crypt32.CryptProtectData(ctypes.byref(entrada), "Vantia", ctypes.byref(entropia), None, None,
                                       _SIN_INTERFAZ, ctypes.byref(salida))
    else:
        ok = _crypt32.CryptUnprotectData(ctypes.byref(entrada), None, ctypes.byref(entropia), None, None,
                                         _SIN_INTERFAZ, ctypes.byref(salida))
    if not ok:
        raise BovedaError(f"DPAPI no pudo {'cifrar' if cifrando else 'descifrar'} (error {ctypes.get_last_error()}).")
    try:
        return ctypes.string_at(salida.pbData, salida.cbData)
    finally:
        _kernel32.LocalFree(ctypes.cast(salida.pbData, ctypes.c_void_p))


# ---------------------------------------------------------------- textos
def es_cifrado(valor) -> bool:
    return isinstance(valor, str) and valor.startswith(PREFIJO)


def cifrar_texto(texto: str) -> str:
    return PREFIJO + base64.b64encode(_dpapi(True, texto.encode("utf-8"))).decode("ascii")


def descifrar_texto(valor: str) -> str:
    """Devuelve el texto original. Un texto sin el prefijo se devuelve tal cual (archivos viejos en claro)."""
    if not es_cifrado(valor):
        return valor
    try:
        bloque = base64.b64decode(valor[len(PREFIJO):].strip(), validate=True)
    except ValueError as exc:
        raise BovedaError("El dato cifrado está dañado.") from exc
    return _dpapi(False, bloque).decode("utf-8")


# ---------------------------------------------------------------- archivos JSON (sesiones de Playwright, cookies)
def leer_json(ruta):
    """El contenido (dict o lista) o None si no existe, está dañado o no se puede descifrar en este equipo/cuenta
    (en ese caso hay que volver a conectar la cuenta)."""
    ruta = Path(ruta)
    try:
        texto = ruta.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    try:
        return json.loads(descifrar_texto(texto))
    except (BovedaError, ValueError):
        return None


def guardar_json(ruta, datos) -> None:
    """Guarda cifrado (escritura atómica: nunca queda un archivo a medias)."""
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(datos, ensure_ascii=False)
    contenido = cifrar_texto(texto) if disponible() else texto
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(contenido, encoding="utf-8")
    os.replace(temporal, ruta)


def archivo_cifrado(ruta) -> bool:
    try:
        with open(ruta, encoding="utf-8") as f:
            return f.read(len(PREFIJO)) == PREFIJO
    except OSError:
        return False


def migrar_archivo(ruta) -> bool:
    """Cifra un archivo JSON que todavía está en texto plano. True si lo cifró."""
    ruta = Path(ruta)
    if not disponible() or not ruta.is_file() or archivo_cifrado(ruta):
        return False
    datos = leer_json(ruta)
    if datos is None:
        return False
    guardar_json(ruta, datos)
    return True


# ---------------------------------------------------------------- sesiones de Playwright
def storage_state(ruta):
    """La sesión guardada como dict, listo para new_context(storage_state=...). None si no hay o no se puede usar."""
    datos = leer_json(ruta)
    return datos if isinstance(datos, dict) else None


async def guardar_storage_state(contexto, ruta) -> None:
    """Reemplaza contexto.storage_state(path=...), que escribiría las cookies en texto plano."""
    guardar_json(ruta, await contexto.storage_state())


