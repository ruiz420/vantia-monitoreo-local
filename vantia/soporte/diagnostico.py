"""Diagnóstico sin IA: reconoce errores conocidos en el último trabajo y revisa lo que falta configurar."""
import re
from typing import Dict, List, Optional

# (patrón del error, id de la entrada que lo explica). El primero que coincide gana.
REGLAS_DE_ERROR = [
    (r"no encontr[eé] el anillo de historias|historias activas", "historias_sin_activas"),
    (r"winerror 5|acceso denegado|permission ?denied|\.xlsx\.tmp", "excel_abierto"),
    (r"no hay sesi[oó]n de instagram|falta la sesi[oó]n de instagram", "sesion_renovar"),
    (r"no hay sesi[oó]n de facebook|falta la sesi[oó]n de facebook|redirigi[oó] a login", "sesion_renovar"),
    (r"li_at|sesi[oó]n de linkedin", "linkedin_sesion"),
    (r"api[_ ]key|falta configurar tu api", "youtube_api"),
    (r"quota|cuota excedida|quotaexceeded", "youtube_cuota"),
    (r"publicaci[oó]n de comunidad|youtube\.com/post/", "youtube_comunidad"),
    (r"captcha|verificaci[oó]n|verify|intervenci[oó]n manual|bloque", "tiktok_captcha"),
    (r"nombre visible|no est[aá] disponible|isn.t available|no se puede mostrar", "facebook_usuario"),
    (r"qued[oó] en el inicio|home\.php|pesta[nñ]a de reels", "facebook_inicio"),
    (r"certificate|ssl|self-signed", "whisper_descarga"),
    (r"sin posts|no se extrajeron posts|no encontr[eé] publicaciones|rango", "posts_sin_resultados"),
    (r"no gener[oó] el archivo|no se extrajeron comentarios", "comentarios_no_captura"),
    (r"pytesseract|modulenotfounderror|no module named", "dependencias"),
]


def entrada_para_error(texto: str) -> Optional[str]:
    """Id de la entrada de soporte que explica este texto de error (o None)."""
    minusculas = str(texto or "").lower()
    for patron, entrada in REGLAS_DE_ERROR:
        if re.search(patron, minusculas):
            return entrada
    return None


def ultimo_trabajo(trabajos: Dict[str, dict]) -> Optional[dict]:
    """El trabajo más reciente con error (o, si no hay, el más reciente)."""
    if not trabajos:
        return None
    ordenados = sorted(trabajos.values(), key=lambda t: t.get("created_at") or t.get("started_at") or "", reverse=True)
    con_error = [t for t in ordenados if t.get("error") or any(p.get("estado") == "error" for p in (t.get("tanda") or {}).get("pasos", []))]
    return (con_error or ordenados)[0]


def textos_de_error(trabajo: Optional[dict]) -> List[str]:
    """Errores del trabajo: el general y los de cada paso de una tanda."""
    if not trabajo:
        return []
    textos = []
    if trabajo.get("error"):
        textos.append(str(trabajo["error"]))
    for paso in (trabajo.get("tanda") or {}).get("pasos", []):
        if paso.get("estado") in ("error", "omitido") and paso.get("detalle"):
            textos.append(str(paso["detalle"]))
    return textos


def pendientes_de_configuracion(estado: Dict) -> List[Dict[str, str]]:
    """Lo que falta para poder capturar, según el estado público de la configuración."""
    sesiones = estado.get("sessions", {})
    faltan: List[Dict[str, str]] = []
    if not sesiones.get("instagram"):
        faltan.append({"que": "Sesión de Instagram", "entrada": "sesion_renovar"})
    if not sesiones.get("facebook"):
        faltan.append({"que": "Sesión de Facebook", "entrada": "sesion_renovar"})
    if not estado.get("youtube_api_key"):
        faltan.append({"que": "API Key de YouTube", "entrada": "youtube_api"})
    if not (sesiones.get("linkedin") or (estado.get("linkedin") or {}).get("li_at")):
        faltan.append({"que": "Sesión de LinkedIn (solo si vas a capturar LinkedIn)", "entrada": "linkedin_sesion"})
    return faltan
