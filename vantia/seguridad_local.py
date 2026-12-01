"""Seguridad del servidor local de Vantia (http://127.0.0.1:8765).

La app se abre en una ventana propia o en el navegador normal del usuario, donde también hay otras páginas
abiertas. Sin estas reglas, cualquier página web podría mandarle órdenes al servidor local (cambiar la
configuración, lanzar capturas con las cuentas conectadas, borrar clientes) o leer los resultados con la
técnica de "DNS rebinding". Las reglas:

1. Host: solo se atiende a "127.0.0.1:<puerto>" o "localhost:<puerto>" (corta el DNS rebinding).
2. Token de sesión: aleatorio en cada arranque, va dentro de la página de la app y se exige en toda la API.
   Otra página no puede leerlo (el navegador no deja leer respuestas de otro origen).
3. Origen: si el navegador dice de dónde viene la petición (Origin / Sec-Fetch-Site), debe ser la propia app.
4. Los POST solo aceptan JSON real (Content-Type: application/json) y de tamaño razonable.
5. Los errores inesperados no muestran detalles internos: se guardan en Registros\\errores_servidor.log.
6. Cada rechazo queda en Registros\\seguridad.log (sin tokens ni datos de la petición).
"""
from __future__ import annotations

import hmac
import logging
import secrets
import traceback
import uuid
from logging.handlers import RotatingFileHandler

from vantia.config import LOGS_DIR

TOKEN = secrets.token_urlsafe(32)
CABECERA_TOKEN = "X-Vantia-Token"
MAX_CUERPO = 5 * 1024 * 1024               # 5 MB: ningún formulario de la app se acerca a esto
HOSTS = ("127.0.0.1", "localhost")
CODIGO_RECHAZO = "acceso_denegado"

CABECERAS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
}

# Errores que el propio código lanza con un mensaje pensado para el usuario: se muestran tal cual.
ERRORES_VISIBLES = (ValueError, FileNotFoundError, PermissionError, RuntimeError)


def token_valido(token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(str(token), TOKEN)


def ruta_protegida(metodo: str, ruta: str) -> bool:
    """La API y las descargas exigen token y origen propio. La página, el CSS, el JS y los íconos no
    (no traen datos y otra página no puede leerlos), pero igual pasan por la regla del Host."""
    return metodo == "POST" or ruta.startswith("/api/") or ruta == "/download"


def motivo_rechazo(headers, puerto: int, metodo: str, ruta: str, token_url: str = "") -> str:
    """'' si la petición viene de la propia app; si no, el motivo (para el registro de seguridad)."""
    permitidos = {f"{h}:{puerto}" for h in HOSTS}
    if (headers.get("Host") or "").strip().lower() not in permitidos:
        return "host no permitido"
    if not ruta_protegida(metodo, ruta):
        return ""
    origen = headers.get("Origin")
    if origen is not None and origen.strip().lower() not in {f"http://{p}" for p in permitidos}:
        return "origen no permitido"
    sitio = (headers.get("Sec-Fetch-Site") or "").strip().lower()
    if sitio and sitio not in ("same-origin", "none"):
        return "petición desde otro sitio"
    # Los enlaces de descarga son navegación normal (no pueden llevar cabeceras): ahí el token va en la URL.
    token = headers.get(CABECERA_TOKEN) or (token_url if ruta == "/download" else "")
    if not token_valido(token):
        return "token de sesión ausente o inválido"
    if metodo == "POST":
        tipo = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if tipo != "application/json":
            return "tipo de contenido no permitido"
        try:
            largo = int(headers.get("Content-Length") or "0")
        except ValueError:
            return "tamaño inválido"
        if largo < 0 or largo > MAX_CUERPO:
            return "cuerpo demasiado grande"
    return ""


def html_con_token(html_text: str) -> str:
    meta = f'<meta name="vantia-token" content="{TOKEN}">'
    return html_text.replace("</head>", f"  {meta}\n</head>", 1) if "</head>" in html_text else meta + html_text


_MANEJADORES: dict = {}


def _registro(nombre: str, archivo: str) -> logging.Logger:
    """Archivo rotativo (1 MB x 3) en Registros. Si la carpeta cambia (pruebas), se reabre en la nueva."""
    registro = logging.getLogger(f"vantia.{nombre}")
    registro.setLevel(logging.INFO)
    registro.propagate = False
    ruta = LOGS_DIR / archivo
    actual = _MANEJADORES.get(nombre)
    if actual is None or actual[0] != ruta or actual[1] not in registro.handlers:
        if actual is not None:
            registro.removeHandler(actual[1])
            actual[1].close()
        try:
            ruta.parent.mkdir(parents=True, exist_ok=True)
            manejador = RotatingFileHandler(ruta, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
            manejador.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        except OSError:
            manejador = logging.NullHandler()
        registro.addHandler(manejador)
        _MANEJADORES[nombre] = (ruta, manejador)
    return registro


def registrar_rechazo(motivo: str, metodo: str, ruta: str, headers) -> None:
    """Sin la URL completa (puede traer rutas de archivos o el token) ni el cuerpo: solo lo necesario para ver un ataque."""
    _registro("seguridad", "seguridad.log").warning(
        "RECHAZADO %s %r | %s | Host=%r Origin=%r Sec-Fetch-Site=%r", metodo, ruta[:80], motivo,
        (headers.get("Host") or "")[:80], (headers.get("Origin") or "")[:80], (headers.get("Sec-Fetch-Site") or "")[:20])


def mensaje_de_error(exc: BaseException) -> str:
    if isinstance(exc, ERRORES_VISIBLES):
        return str(exc)
    referencia = uuid.uuid4().hex[:8]
    _registro("errores", "errores_servidor.log").error(
        "ref=%s\n%s", referencia, "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
    return f"Ocurrió un error inesperado (referencia {referencia}). El detalle quedó en Registros\\errores_servidor.log."
