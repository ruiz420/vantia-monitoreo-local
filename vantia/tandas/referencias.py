"""Última publicación capturada por cuenta (TikTok, YouTube, LinkedIn).

La tanda nunca trae posts de más de 48 horas. Con «Omitir lo que ya salió en tandas
anteriores» y una referencia dentro de esas 48 horas, solo los publicados DESPUÉS de
ella; si la referencia es más vieja (o no hay), las últimas 48 horas. Se guarda la fecha de
publicación (segundos Unix) del post más reciente capturado, por cliente y cuenta.
"""
import json
import time
from typing import Dict, List, Optional, Tuple

from vantia.config import CONFIG_DIR

RUTA = CONFIG_DIR / "Tandas" / "referencias.json"
HORAS_PRIMERA_VEZ = 48


def _clave(red: str, cuenta: str) -> str:
    return f"{red}:{(cuenta or '').strip().lower()}"


def _leer_todo() -> Dict:
    try:
        datos = json.loads(RUTA.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def leer(cliente_id, red: str, cuenta: str) -> Optional[float]:
    valor = (_leer_todo().get(str(cliente_id)) or {}).get(_clave(red, cuenta))
    try:
        return float(valor) if valor is not None else None
    except (TypeError, ValueError):
        return None


def corte(cliente_id, red: str, cuenta: str, ahora: Optional[float] = None,
          usar_referencia: bool = True) -> Tuple[float, bool]:
    """(desde qué momento buscar, si se usó la referencia). Nunca antes de las últimas 48 h:
    la referencia solo cuenta con usar_referencia (tanda con «Omitir») y si es más reciente."""
    limite = (ahora or time.time()) - HORAS_PRIMERA_VEZ * 3600
    referencia = leer(cliente_id, red, cuenta) if usar_referencia else None
    if referencia is not None and referencia > limite:
        return referencia, True
    return limite, False


def guardar(cliente_id, red: str, cuenta: str, segundos: Optional[float]) -> None:
    """Avanza la referencia (nunca retrocede: un enlace viejo pegado a mano no la mueve)."""
    if not segundos:
        return
    actual = leer(cliente_id, red, cuenta)
    if actual is not None and actual >= segundos:
        return
    datos = _leer_todo()
    datos.setdefault(str(cliente_id), {})[_clave(red, cuenta)] = float(segundos)
    RUTA.parent.mkdir(parents=True, exist_ok=True)
    RUTA.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")


def texto_desde(hay_referencia: bool) -> str:
    return "el último capturado" if hay_referencia else f"las últimas {HORAS_PRIMERA_VEZ} horas"


def recortar(nuevos: List, maximo: int, hay_referencia: bool) -> Tuple[List, int]:
    """Hasta `maximo` de `nuevos` (del más viejo al más nuevo). Desde la referencia se toman
    los más viejos y el resto sigue en la próxima tanda; en las últimas 48 h, los más recientes."""
    sobran = max(len(nuevos) - maximo, 0)
    return (nuevos[:maximo] if hay_referencia else nuevos[sobran:]), sobran


def nota_sobrantes(sobran: int, maximo: int, hay_referencia: bool) -> str:
    if not sobran:
        return ""
    if hay_referencia:
        return f" Quedan {sobran} para la próxima tanda (máximo {maximo})."
    return f" {sobran} más antiguo(s) de esas 48 horas no entraron (máximo {maximo} por tanda)."
