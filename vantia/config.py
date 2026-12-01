"""Configuración del proyecto: rutas base, config_local.json,
perfiles_configurados.json y utilidades compartidas de perfil/fecha.

Extraído de visual_app.py para reducir sus responsabilidades (ver
documentacion/ARQUITECTURA.md). BASE_DIR sigue siendo la raíz real del proyecto
(el padre de vantia/), así que todas las rutas relativas existentes
(Configuracion/, SCRAPPERS/, knowledge/) no cambian.

Extracciones/ es la excepción: guarda datos capturados por el usuario, no
código de la app. En el proyecto de desarrollo vive junto al código, en
BASE_DIR; en la app instalada, en Documentos (ver más abajo).
"""
import importlib.util
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

# App instalada (Vantia Monitoreo.exe, construida con PyInstaller): el código
# va compilado dentro del ejecutable y la carpeta del programa es de solo
# lectura, así que los datos del usuario viven fuera de ella:
#   - Configuracion/ (claves, clientes, sesiones) en %APPDATA%\Vantia
#   - Extracciones/ en Documentos\Vantia\Extracciones
# Así reinstalar o actualizar nunca toca sus datos. En el proyecto de
# desarrollo todo sigue igual que antes (todo junto en BASE_DIR).
# VANTIA_DATA_DIR y VANTIA_EXTRACCIONES_DIR permiten cambiar ambas rutas.
FROZEN = bool(getattr(sys, "frozen", False))


def _carpeta_documentos() -> Path:
    """Carpeta Documentos real del usuario (puede estar redirigida a OneDrive)."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            import uuid

            folderid_documents = uuid.UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}")
            guid = (ctypes.c_byte * 16).from_buffer_copy(folderid_documents.bytes_le)
            ruta = ctypes.c_wchar_p()
            shell32 = ctypes.windll.shell32
            shell32.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
            if shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ruta)) == 0:
                try:
                    return Path(ruta.value)
                finally:
                    ctypes.windll.ole32.CoTaskMemFree(ruta)
        except Exception:
            pass
    return Path.home() / "Documents"


PACKAGE_DIR = Path(__file__).resolve().parent
# BASE_DIR: código y recursos de solo lectura (web, assets, knowledge,
# version.json). En la app empaquetada es la carpeta interna del ejecutable.
BASE_DIR = Path(getattr(sys, "_MEIPASS", PACKAGE_DIR.parent)) if FROZEN else PACKAGE_DIR.parent
CARPETA_DATOS = "Vantia"  # %APPDATA%\Vantia y Documentos\Vantia
if os.environ.get("VANTIA_DATA_DIR"):
    DATA_DIR = Path(os.environ["VANTIA_DATA_DIR"])
elif FROZEN:
    DATA_DIR = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")) / CARPETA_DATOS
else:
    DATA_DIR = BASE_DIR
CONFIG_DIR = DATA_DIR / "Configuracion"
CONFIG_PATH = CONFIG_DIR / "config_local.json"
CONFIG_TEMPLATE_PATH = BASE_DIR / "Configuracion" / "config_local.template.json"
PROFILES_PATH = CONFIG_DIR / "perfiles_configurados.json"
VERSION_PATH = BASE_DIR / "version.json"
LEGACY_CONFIG_PATH = DATA_DIR / "config_local.json"
LOGS_DIR = DATA_DIR / "Registros"
if os.environ.get("VANTIA_EXTRACCIONES_DIR"):
    EXTRACTIONS_DIR = Path(os.environ["VANTIA_EXTRACCIONES_DIR"])
elif FROZEN:
    EXTRACTIONS_DIR = _carpeta_documentos() / CARPETA_DATOS / "Extracciones"
else:
    EXTRACTIONS_DIR = BASE_DIR / "Extracciones"
COMMENTS_OUTPUT_DIR = EXTRACTIONS_DIR / "Comentarios"
POSTS_OUTPUT_DIR = EXTRACTIONS_DIR / "Posts"
STORIES_OUTPUT_DIR = EXTRACTIONS_DIR / "Historias"
MENTIONS_URL_OUTPUT_DIR = EXTRACTIONS_DIR / "Menciones URL"
SYSTEM_DIR = BASE_DIR / "_sistema"
INSTAGRAM_SESSION_DIR = CONFIG_DIR / "Sesiones" / "Instagram"
INSTAGRAM_SESSION_PATH = INSTAGRAM_SESSION_DIR / "state.json"
FACEBOOK_SESSION_DIR = CONFIG_DIR / "Sesiones" / "Facebook"
FACEBOOK_SESSION_PATH = FACEBOOK_SESSION_DIR / "state.json"
TIKTOK_SESSION_DIR = CONFIG_DIR / "Sesiones" / "TikTok"
# Cookies de TikTok traídas por el instalador, pendientes de cargarse en el perfil del navegador
# (el perfil de Chromium no se puede copiar entre equipos: sus cookies van cifradas por equipo).
TIKTOK_COOKIES_PENDIENTES = CONFIG_DIR / "Sesiones" / "tiktok_cookies_por_cargar.json"
LINKEDIN_SESSION_DIR = CONFIG_DIR / "Sesiones" / "LinkedIn"
LINKEDIN_SESSION_PATH = LINKEDIN_SESSION_DIR / "state.json"
SCRAPERS_ROOT = BASE_DIR / "SCRAPPERS"
KNOWLEDGE_DIR = BASE_DIR / "knowledge"

COLOMBIA_TZ = timezone(timedelta(hours=-5))


def safe_int(value, default=None):
    try:
        if value in (None, ""):
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def timestamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def allowed_roots():
    """Carpetas desde las que la interfaz puede leer/descargar archivos."""
    roots = []
    for root in (BASE_DIR, DATA_DIR, EXTRACTIONS_DIR):
        resolved = root.resolve()
        if resolved not in roots:
            roots.append(resolved)
    return roots


def resolve_inside_base(path_value):
    candidate = Path(path_value).resolve()
    for root in allowed_roots():
        if candidate.is_relative_to(root):
            return candidate
    raise ValueError("Ruta fuera del proyecto.")


def ensure_config_files():
    """Primer arranque: crea Configuracion/config_local.json desde la plantilla
    y la carpeta de Extracciones."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    EXTRACTIONS_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists() and not LEGACY_CONFIG_PATH.exists() and CONFIG_TEMPLATE_PATH.exists():
        CONFIG_PATH.write_text(CONFIG_TEMPLATE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    try:
        cifrados = migrar_secretos()
        if cifrados:
            print("Secretos cifrados con DPAPI: " + ", ".join(cifrados))
    except Exception as exc:  # nunca debe impedir abrir la app
        print(f"No se pudieron cifrar los secretos guardados: {exc}")


def empty_profiles_config():
    return {"profiles": {}}


def normalize_profile_id(value: str) -> str:
    value = (value or "").strip().lower().lstrip("@")
    value = value.replace(" ", "_")
    return "".join(ch for ch in value if ch.isalnum() or ch in ("_", "-", "."))


def load_profiles():
    if not PROFILES_PATH.exists():
        return empty_profiles_config()
    try:
        with PROFILES_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("profiles"), dict):
            return data
        if isinstance(data, dict):
            return {"profiles": data}
    except (OSError, json.JSONDecodeError):
        backup = PROFILES_PATH.with_suffix(f".bak_{timestamp()}.json")
        try:
            PROFILES_PATH.replace(backup)
        except OSError:
            pass
    return empty_profiles_config()


def save_profiles(data):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    safe = {"profiles": data.get("profiles", {}) if isinstance(data, dict) else {}}
    with PROFILES_PATH.open("w", encoding="utf-8") as f:
        json.dump(safe, f, ensure_ascii=False, indent=2)
    return safe


def normalize_platform_family(platform: str) -> str:
    platform = (platform or "").lower()
    if platform.startswith("instagram"):
        return "instagram"
    if platform.startswith("facebook"):
        return "facebook"
    return platform


def normalize_platform_profile(raw):
    raw = raw or {}
    return {
        "username": (raw.get("username") or "").strip().lstrip("@"),
        "query_id": (raw.get("query_id") or "").strip(),
        "query_name": (raw.get("query_name") or "").strip(),
        "project_id": (raw.get("project_id") or "").strip(),
        "language": (raw.get("language") or "es").strip() or "es",
        "country_code": (raw.get("country_code") or "").strip().upper(),
        "followers": safe_int(raw.get("followers"), 0) or 0,
        # Consulta propia de una cuenta (ej. ANDI: una consulta de TikTok por cada cuenta).
        "consultas": {
            str(cuenta).strip().lstrip("@").lower(): {
                "query_id": str((datos or {}).get("query_id") or "").strip(),
                "query_name": str((datos or {}).get("query_name") or "").strip(),
            }
            for cuenta, datos in (raw.get("consultas") or {}).items()
            if str(cuenta).strip() and isinstance(datos, dict)
        },
    }


# Vantia 2.0 (tandas): Facebook e Instagram son siempre parte del cliente; estas
# redes se activan por cliente de forma permanente (lista "redes_monitoreadas").
REDES_OPCIONALES = ("youtube", "linkedin", "tiktok")
PRIORIDAD_MIN, PRIORIDAD_MAX, PRIORIDAD_DEFECTO = 1, 6, 6


def normalize_prioridad(value, default=PRIORIDAD_DEFECTO) -> int:
    """1 = más prioritario … 6 = menos. Valores fuera de rango se acotan."""
    numero = safe_int(value, None)
    if numero is None:
        return default
    return max(PRIORIDAD_MIN, min(PRIORIDAD_MAX, numero))


# Cuentas del cliente por red (un cliente puede tener varias por red: ANDI tiene
# 5 de Instagram). La tanda recorre todas. Se guardan como enlaces (o @usuario).
REDES_CUENTAS = ("instagram", "facebook", "youtube", "tiktok", "linkedin")


def normalize_cuentas(value) -> dict:
    """{"instagram": ["https://...", ...], ...}; acepta listas o texto (una por línea)."""
    cuentas = {}
    for red in REDES_CUENTAS:
        crudo = (value or {}).get(red) if isinstance(value, dict) else None
        if isinstance(crudo, str):
            crudo = crudo.splitlines()
        lista = []
        for item in crudo or []:
            item = str(item or "").strip()
            if item and item.upper() not in {"N/A", "NA", "-"} and item not in lista:
                lista.append(item)
        if lista:
            cuentas[red] = lista
    return cuentas


def separar_cuentas(texto) -> list:
    """Cuentas escritas en un solo campo: usuarios o URL completas separados por coma, punto y
    coma o saltos de línea. También separa URL/@usuarios pegados con espacios entre ellos
    («https://… https://…»), pero no un texto con espacios que sea una sola cuenta."""
    lista = []
    for trozo in re.split(r"[,;\n\r]+", str(texto or "")):
        trozo = trozo.strip()
        if not trozo:
            continue
        partes = trozo.split()
        if len(partes) > 1 and all(re.match(r"(https?://|www\.|@)", p, re.I) for p in partes):
            candidatos = partes
        else:
            candidatos = [trozo]
        for item in candidatos:
            if item.upper() not in {"N/A", "NA", "-"} and item not in lista:
                lista.append(item)
    return lista


def usuario_de_cuenta(red: str, cuenta: str) -> str:
    """Usuario que usan los scrapers de historias/TikTok a partir del enlace guardado.
    LinkedIn y YouTube se quedan con el enlace completo."""
    cuenta = (cuenta or "").strip()
    if red in ("linkedin", "youtube"):
        return cuenta
    arroba = re.search(r"\(@([\w.]+)\)", cuenta)  # "Banco Aliado (@bancoaliado) • Instagram ..."
    if arroba:
        return arroba.group(1)
    if red == "facebook":
        numero = re.search(r"profile\.php\?id=(\d+)|/people/[^/]+/(\d+)", cuenta)
        if numero:
            return numero.group(1) or numero.group(2)
    return profile_input_to_username(cuenta).lstrip("@")


# Seguidores por cuenta (TikTok, YouTube, LinkedIn... y las segundas cuentas de cada red): una lista por cliente,
# {"tiktok": {"alcaldeejemplo": 650000}, ...}. Se escribe en el editor, una cuenta por línea: «red cuenta = seguidores».
ALIAS_REDES_SEGUIDORES = {
    "instagram": "instagram", "ig": "instagram", "facebook": "facebook", "fb": "facebook",
    "youtube": "youtube", "yt": "youtube", "tiktok": "tiktok", "tt": "tiktok", "tk": "tiktok",
    "linkedin": "linkedin", "li": "linkedin", "lk": "linkedin",
}


def clave_cuenta(red: str, texto) -> str:
    """Nombre de una cuenta para compararla: «@alcaldeejemplo», «https://www.tiktok.com/@alcaldeejemplo» y
    «alcaldeejemplo» son la misma; en LinkedIn y YouTube se toma el nombre del enlace (/company/x, /user/x, /@x)."""
    t = unquote(str(texto or "").strip()).strip().rstrip("/")
    if not t:
        return ""
    if t.startswith(("http://", "https://")) or ("/" in t and "." in t.split("/", 1)[0]):
        if not t.startswith("http"):
            t = "https://" + t
        partes = [p for p in urlparse(t).path.split("/") if p]
        if red in ("linkedin", "youtube"):
            marcas = ("company", "in", "school", "showcase") if red == "linkedin" else ("user", "c", "channel")
            for i, parte in enumerate(partes[:-1]):
                if parte in marcas:
                    return partes[i + 1].lower()
        return (partes[0] if partes else "").lstrip("@").lower()
    return t.lstrip("@").lower()


def _numero_de_seguidores(texto):
    """«650000», «650.000», «1,2M», «850k», «25 mil» -> entero; None si no es un número."""
    m = re.fullmatch(r"([\d.,]+)\s*(k|m|mil|millon|millón|millones)?", str(texto or "").strip().lower())
    if not m:
        return None
    cifra, sufijo = m.groups()
    try:
        if sufijo:
            base = float(cifra.replace(",", ".")) if (cifra.count(".") + cifra.count(",")) == 1 else float(re.sub(r"[.,]", "", cifra))
            return int(round(base * (1_000 if sufijo in ("k", "mil") else 1_000_000)))
        return int(re.sub(r"[.,]", "", cifra))
    except ValueError:
        return None


def parsear_seguidores_cuentas(texto) -> dict:
    """«tiktok @alcaldeejemplo = 650.000» (una cuenta por línea) -> {"tiktok": {"alcaldeejemplo": 650000}}.
    Acepta alias de red (tt, tk, yt, lk, ig, fb), el enlace o el @usuario, y «=» o «:» antes del número.
    Una línea que no se entiende lanza ValueError con la línea, para que el editor la muestre."""
    salida: dict = {}
    for linea in str(texto or "").splitlines():
        linea = linea.split("#", 1)[0].strip()
        if not linea:
            continue
        if "=" in linea:
            izquierda, _, derecha = linea.rpartition("=")
        else:
            m = re.match(r"(.+?)[\s:]+([\d][\d.,]*\s*(?:k|m|mil|millon|millón|millones)?)\s*$", linea, flags=re.IGNORECASE)
            izquierda, derecha = (m.group(1), m.group(2)) if m else (linea, "")
        partes = izquierda.strip().split(None, 1)
        red = ALIAS_REDES_SEGUIDORES.get(partes[0].lower().rstrip(":")) if partes else None
        cuenta = clave_cuenta(red, partes[1]) if red and len(partes) > 1 else ""
        cantidad = _numero_de_seguidores(derecha)
        if not (red and cuenta and cantidad is not None):
            raise ValueError(f"No entendí esta línea de seguidores por cuenta: «{linea}». Escribe: red cuenta = seguidores (ej.: tiktok @usuario = 650000).")
        salida.setdefault(red, {})[cuenta] = cantidad
    return salida


def normalize_seguidores_cuentas(valor) -> dict:
    """Acepta el texto del editor o el diccionario ya guardado; devuelve {red: {cuenta: seguidores}}."""
    if isinstance(valor, str):
        return parsear_seguidores_cuentas(valor)
    salida: dict = {}
    for red, cuentas in (valor or {}).items() if isinstance(valor, dict) else []:
        red_ok = ALIAS_REDES_SEGUIDORES.get(str(red).strip().lower())
        if not red_ok or not isinstance(cuentas, dict):
            continue
        for cuenta, cantidad in cuentas.items():
            numero = safe_int(cantidad, None)
            clave = clave_cuenta(red_ok, cuenta)
            if clave and numero is not None and numero >= 0:
                salida.setdefault(red_ok, {})[clave] = numero
    return salida


def seguidores_de_cuenta(perfil, red: str, cuenta) -> int:
    """Seguidores anotados en la lista del cliente para esa cuenta (0 si no está)."""
    red = ALIAS_REDES_SEGUIDORES.get(str(red or "").strip().lower(), str(red or "").strip().lower())
    lista = ((perfil or {}).get("seguidores_cuentas") or {}).get(red) or {}
    return safe_int(lista.get(clave_cuenta(red, cuenta)), 0) or 0


def normalize_tanda(value) -> str:
    """Nombre de la tanda del cliente ("Tanda 1"). Un cliente pertenece a una
    sola tanda; vacío = sin tanda."""
    return " ".join(str(value or "").split())[:40]


def normalize_redes_monitoreadas(value) -> list:
    if isinstance(value, str):
        value = [v for v in value.replace(";", ",").split(",")]
    redes = []
    for red in value or []:
        red = str(red).strip().lower()
        if red in REDES_OPCIONALES and red not in redes:
            redes.append(red)
    return redes


def upsert_profile(payload):
    profile_id = normalize_profile_id(payload.get("id") or payload.get("profile_id") or payload.get("nombre") or "")
    if not profile_id:
        raise ValueError("El perfil necesita un ID interno.")
    name = (payload.get("name") or payload.get("nombre") or profile_id).strip()
    data = load_profiles()
    previo = data["profiles"].get(profile_id) or {}

    # Campo de cuentas del editor: varias por red (usuarios o URL completas, separadas por coma).
    # La primera es la principal (el "username" de esa red); la lista completa va a "cuentas".
    texto_cuentas = payload.get("cuentas_texto") if isinstance(payload.get("cuentas_texto"), dict) else None
    if texto_cuentas is not None:
        cuentas_editor = {red: separar_cuentas(texto_cuentas.get(red)) for red in REDES_CUENTAS if red in texto_cuentas}
        payload = dict(payload)
        for red, lista in cuentas_editor.items():
            payload[red] = {**(payload.get(red) or {}), "username": usuario_de_cuenta(red, lista[0]) if lista else ""}

    def con_consultas_previas(red):
        # El editor no envía las consultas propias por cuenta: se conservan las ya guardadas.
        enviado = dict(payload.get(red) or {})
        if "consultas" not in enviado and (previo.get(red) or {}).get("consultas"):
            enviado["consultas"] = previo[red]["consultas"]
        return enviado

    instagram = normalize_platform_profile(con_consultas_previas("instagram"))
    facebook = normalize_platform_profile(con_consultas_previas("facebook"))
    project_id = (
        (payload.get("project_id") or "").strip()
        or instagram.get("project_id")
        or facebook.get("project_id")
    )
    if not instagram["username"] and not facebook["username"]:
        raise ValueError("Guarda al menos un usuario de Instagram o Facebook.")

    nuevo = {
        "id": profile_id,
        "name": name,
        "project_id": project_id,
        "instagram": instagram,
        "facebook": facebook,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    # Campos de tandas (2.0): si el editor no los envía (pantalla anterior) se
    # conservan los ya guardados, para no borrarlos al editar un cliente.
    nuevo["prioridad"] = normalize_prioridad(payload.get("prioridad"), previo.get("prioridad", PRIORIDAD_DEFECTO))
    nuevo["tanda"] = normalize_tanda(payload["tanda"] if "tanda" in payload else previo.get("tanda"))
    nuevo["cuentas"] = normalize_cuentas(payload["cuentas"] if "cuentas" in payload else previo.get("cuentas"))
    if texto_cuentas is not None:
        for red, lista in cuentas_editor.items():
            if lista:
                nuevo["cuentas"][red] = lista
            else:
                nuevo["cuentas"].pop(red, None)
    # Lista de seguidores por cuenta: si el editor no la envía se conserva la guardada.
    if "seguidores_cuentas_texto" in payload:
        nuevo["seguidores_cuentas"] = normalize_seguidores_cuentas(str(payload.get("seguidores_cuentas_texto") or ""))
    elif "seguidores_cuentas" in payload:
        nuevo["seguidores_cuentas"] = normalize_seguidores_cuentas(payload.get("seguidores_cuentas"))
    else:
        nuevo["seguidores_cuentas"] = normalize_seguidores_cuentas(previo.get("seguidores_cuentas"))
    if "redes_monitoreadas" in payload:
        nuevo["redes_monitoreadas"] = normalize_redes_monitoreadas(payload.get("redes_monitoreadas"))
    else:
        nuevo["redes_monitoreadas"] = normalize_redes_monitoreadas(previo.get("redes_monitoreadas"))
    for red in REDES_OPCIONALES:
        if red in payload:
            # El editor solo envía el usuario: se conservan Query, consultas por cuenta, etc.
            enviados = {k: v for k, v in (payload.get(red) or {}).items() if v not in (None, "")}
            # La consulta sí se puede borrar desde el editor (campo vacío = sin consulta propia).
            for clave in ("query_id", "query_name"):
                if clave in (payload.get(red) or {}):
                    enviados[clave] = str((payload.get(red) or {}).get(clave) or "").strip()
            nuevo[red] = normalize_platform_profile({**(previo.get(red) or {}), **enviados})
        elif red in previo:
            nuevo[red] = previo[red]
    data["profiles"][profile_id] = nuevo
    return save_profiles(data)["profiles"][profile_id]


def delete_profile(profile_id: str):
    profile_id = normalize_profile_id(profile_id)
    data = load_profiles()
    existed = profile_id in data["profiles"]
    if existed:
        del data["profiles"][profile_id]
        save_profiles(data)
    return {"ok": True, "deleted": existed}


def profiles_public_list():
    data = load_profiles()
    profiles = sorted(data.get("profiles", {}).values(), key=lambda p: (p.get("name") or p.get("id") or "").lower())
    return {"profiles": profiles}


def find_profile(profile_id: str):
    if not profile_id:
        return None
    return load_profiles().get("profiles", {}).get(normalize_profile_id(profile_id))


def find_profile_by_username(username: str, platform_family: str):
    username = profile_input_to_username(username or "").lower()
    if not username:
        return None
    family = normalize_platform_family(platform_family)
    for profile in load_profiles().get("profiles", {}).values():
        platform_data = profile.get(family) or {}
        candidate = profile_input_to_username(platform_data.get("username") or "").lower()
        if candidate == username:
            return profile
    return None


def find_profile_by_any_username(username: str):
    """Igual que find_profile_by_username, pero sin restringir a una red.

    En perfiles_configurados.json es común que el operador solo haya
    diligenciado el username en UNA de las dos redes del cliente (el otro
    campo queda ""). Si el nombre de carpeta del export coincide con
    cualquiera de los dos usernames configurados, ya identificamos al
    cliente correcto — no hace falta que coincida específicamente con el de
    la red origen.
    """
    username = profile_input_to_username(username or "").lower()
    if not username:
        return None
    for profile in load_profiles().get("profiles", {}).values():
        for family in ("instagram", "facebook"):
            platform_data = profile.get(family) or {}
            candidate = profile_input_to_username(platform_data.get("username") or "").lower()
            if candidate and candidate == username:
                return profile
    return None


def find_profile_by_query_id(query_id: str, platform_family: str):
    """Empareja un perfil configurado usando el Query Id ya presente en la fila.

    OJO: en perfiles_configurados.json el mismo Query Id puede repetirse en
    más de un cliente (ocurre en datos reales: dos perfiles distintos
    monitoreados bajo la misma query de Mention/Brand24). Por eso, si hay más
    de una coincidencia, esta función devuelve None en vez de adivinar cuál
    de los dos es el correcto — más vale no resolver que resolver mal.
    """
    query_id = str(query_id or "").strip()
    if not query_id:
        return None
    family = normalize_platform_family(platform_family)
    matches = [
        profile
        for profile in load_profiles().get("profiles", {}).values()
        if str((profile.get(family) or {}).get("query_id") or "").strip() == query_id
    ]
    return matches[0] if len(matches) == 1 else None


def get_profile_meta(payload, platform: str):
    family = normalize_platform_family(platform)
    profile = find_profile(payload.get("profile_id") or "")
    if not profile:
        profile = find_profile_by_username(payload.get("username") or "", family)
    platform_data = (profile or {}).get(family) or {}
    return profile, platform_data


def profile_value(meta, key, default=""):
    if not isinstance(meta, dict):
        return default
    value = meta.get(key)
    if value in (None, ""):
        return default
    return value


def profile_project_id(profile, platform_meta=None):
    if isinstance(profile, dict) and profile.get("project_id"):
        return str(profile.get("project_id")).strip()
    if isinstance(platform_meta, dict) and platform_meta.get("project_id"):
        return str(platform_meta.get("project_id")).strip()
    return ""


def is_blank_or_zero(value) -> bool:
    if value in (None, ""):
        return True
    try:
        return float(str(value).strip().replace(",", ".")) == 0
    except (TypeError, ValueError):
        return False


# ------------------------------------------------------------------ secretos cifrados (Fase 1 de seguridad)
# Campos de config_local.json que son llaves de acceso a cuentas o servicios. En disco van juntos y cifrados con
# DPAPI dentro de "_secretos" (ver _sistema/boveda.py); load_config() los devuelve ya descifrados, así que el
# resto del código los usa igual que antes.
CAMPOS_SECRETOS = (
    ("youtube_api_key",),
    ("instagram_posts", "cookies_raw"), ("instagram_posts", "fb_dtsg"), ("instagram_posts", "lsd"), ("instagram_posts", "csrftoken"),
    ("facebook", "cookies_raw"), ("facebook", "fb_dtsg"), ("facebook", "lsd"), ("facebook", "c_user"), ("facebook", "xs"),
    ("linkedin", "li_at"),
    ("apify", "token"),
)
CLAVE_SECRETOS = "_secretos"
_BOVEDA = None


def boveda():
    """_sistema/boveda.py (compartido con los scrapers). Se carga una sola vez."""
    global _BOVEDA
    if _BOVEDA is None:
        _BOVEDA = load_module("boveda", SYSTEM_DIR / "boveda.py")
    return _BOVEDA


def _separar_secretos(config: dict) -> tuple:
    """(copia sin secretos, {"seccion.campo": valor}). Los campos quedan con "" para conservar la estructura."""
    publico = json.loads(json.dumps(config))
    secretos = {}
    for ruta in CAMPOS_SECRETOS:
        contenedor = publico
        for parte in ruta[:-1]:
            contenedor = contenedor.get(parte) if isinstance(contenedor.get(parte), dict) else None
            if contenedor is None:
                break
        if contenedor is None:
            continue
        valor = contenedor.get(ruta[-1])
        if isinstance(valor, str) and valor.strip():
            secretos[".".join(ruta)] = valor
            contenedor[ruta[-1]] = ""
    return publico, secretos


def _unir_secretos(config: dict, secretos: dict) -> dict:
    for clave, valor in (secretos or {}).items():
        partes = clave.split(".")
        contenedor = config
        for parte in partes[:-1]:
            if not isinstance(contenedor.get(parte), dict):
                contenedor[parte] = {}
            contenedor = contenedor[parte]
        contenedor[partes[-1]] = valor
    return config


def _leer_config_de(ruta: Path) -> dict:
    try:
        data = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    bloque = data.pop(CLAVE_SECRETOS, None)
    if bloque:
        try:
            _unir_secretos(data, json.loads(boveda().descifrar_texto(bloque)))
        except Exception as exc:     # otra cuenta de Windows u otro equipo: hay que volver a poner las llaves
            print(f"No se pudieron descifrar las llaves guardadas ({exc}). Vuelve a ponerlas en Configuración.")
    return data


def write_config_file(config: dict, ruta: Path | None = None) -> None:
    """Escribe config_local.json con los secretos cifrados (única forma de escribir ese archivo)."""
    ruta = ruta or CONFIG_PATH
    publico, secretos = _separar_secretos(config)
    b = boveda()
    if secretos and b.disponible():
        publico[CLAVE_SECRETOS] = b.cifrar_texto(json.dumps(secretos, ensure_ascii=False))
    elif secretos:
        publico = config                     # fuera de Windows no hay DPAPI: se deja como antes
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(json.dumps(publico, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporal, ruta)


def config_tiene_secretos_en_claro(ruta: Path | None = None) -> bool:
    try:
        data = json.loads((ruta or CONFIG_PATH).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(data, dict) and bool(_separar_secretos(data)[1])


def migrar_secretos() -> list:
    """Al arrancar: cifra lo que todavía esté en texto plano (configuración y sesiones). Devuelve lo cifrado."""
    b = boveda()
    if not b.disponible():
        return []
    cifrados = []
    for ruta in (CONFIG_PATH, LEGACY_CONFIG_PATH):
        if ruta.is_file() and config_tiene_secretos_en_claro(ruta):
            write_config_file(_leer_config_de(ruta), ruta)
            cifrados.append(ruta.name)
    for ruta in (INSTAGRAM_SESSION_PATH, FACEBOOK_SESSION_PATH, LINKEDIN_SESSION_PATH, TIKTOK_COOKIES_PENDIENTES):
        try:
            if b.migrar_archivo(ruta):
                cifrados.append(f"{ruta.parent.name}/{ruta.name}")
        except Exception as exc:
            print(f"No se pudo cifrar {ruta}: {exc}")
    return cifrados


def sesion_guardada(ruta) -> bool:
    """Hay una sesión que ESTA cuenta de Windows puede abrir (un archivo copiado de otro equipo no cuenta)."""
    return boveda().storage_state(ruta) is not None


def load_config():
    if not CONFIG_PATH.exists() and LEGACY_CONFIG_PATH.exists():
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(LEGACY_CONFIG_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    if not CONFIG_PATH.exists():
        return {}
    return _leer_config_de(CONFIG_PATH)


def save_config(data):
    current = load_config()

    def secret(section, key):
        value = ((data.get(section, {}) or {}).get(key) or "").strip()
        if value:
            return value
        return ((current.get(section, {}) or {}).get(key) or "").strip()

    youtube_key = (data.get("youtube_api_key") or "").strip() or (current.get("youtube_api_key") or "").strip()

    safe = {
        "youtube_api_key": youtube_key,
        "instagram_posts": {
            "cookies_raw": secret("instagram_posts", "cookies_raw"),
            "fb_dtsg": secret("instagram_posts", "fb_dtsg"),
            "lsd": secret("instagram_posts", "lsd"),
            "csrftoken": secret("instagram_posts", "csrftoken"),
        },
        "facebook": {
            "cookies_raw": secret("facebook", "cookies_raw"),
            "fb_dtsg": secret("facebook", "fb_dtsg"),
            "lsd": secret("facebook", "lsd"),
            "c_user": secret("facebook", "c_user"),
            "xs": secret("facebook", "xs"),
            "browser_engine": (data.get("facebook", {}).get("browser_engine") or current.get("facebook", {}).get("browser_engine") or "chrome").strip() or "chrome",
        },
        "instagram_stories": {
            "whisper_model": (data.get("instagram_stories", {}).get("whisper_model") or "medium").strip() or "medium",
        },
        "linkedin": {
            "li_at": secret("linkedin", "li_at"),
        },
        "apify": {
            "token": secret("apify", "token"),
        },
        "title_cleaning": {
            "enabled": bool(data.get("title_cleaning", {}).get("enabled", current.get("title_cleaning", {}).get("enabled", True))),
            "protected_terms": data.get("title_cleaning", {}).get("protected_terms", current.get("title_cleaning", {}).get("protected_terms", [])) or [],
            "log_changes": bool(data.get("title_cleaning", {}).get("log_changes", current.get("title_cleaning", {}).get("log_changes", False))),
        },
        "automation": {
            "headless": bool(data.get("automation", {}).get("headless", False)),
            "extra_scroll_attempts": safe_int(data.get("automation", {}).get("extra_scroll_attempts"), 60),
            # Seguidores de quien comenta en Instagram/Facebook, leídos sin sesión (ver vantia/seguidores_publicos.py).
            "seguidores_comentaristas": bool((data.get("automation") or {}).get(
                "seguidores_comentaristas", (current.get("automation") or {}).get("seguidores_comentaristas", True))),
            "tope_perfiles_seguidores": max(0, safe_int(
                (data.get("automation") or {}).get("tope_perfiles_seguidores"),
                safe_int((current.get("automation") or {}).get("tope_perfiles_seguidores"), 150))),
        },
        # Tandas: hasta cuántos contenidos (historias + posts) de una carga se recomienda subirlos a mano.
        "tandas": {
            "umbral_carga_manual": max(0, safe_int(
                (data.get("tandas") or {}).get("umbral_carga_manual"),
                safe_int((current.get("tandas") or {}).get("umbral_carga_manual"), 3),
            )),
        },
    }
    write_config_file(safe)
    return safe


def get_app_version() -> dict:
    """Versión instalada de la app, leída de version.json (fuente única de
    verdad). Si no existe o está dañado, devuelve "desconocida" en vez de fallar."""
    if not VERSION_PATH.exists():
        return {"version": "desconocida", "fecha": "", "descripcion": ""}
    try:
        with VERSION_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return {
            "version": data.get("version") or "desconocida",
            "fecha": data.get("fecha") or "",
            "descripcion": data.get("descripcion") or "",
        }
    except (json.JSONDecodeError, OSError):
        return {"version": "desconocida", "fecha": "", "descripcion": ""}


def public_config_status():
    config = load_config()
    ig = config.get("instagram_posts", {}) or {}
    fb = config.get("facebook", {}) or {}
    li = config.get("linkedin", {}) or {}
    stories = config.get("instagram_stories", {}) or {}
    title_cleaning = config.get("title_cleaning", {}) or {}
    return {
        "youtube_api_key": bool(config.get("youtube_api_key")),
        "app_version": get_app_version(),
        "sessions": {
            "instagram": sesion_guardada(INSTAGRAM_SESSION_PATH),
            "facebook": sesion_guardada(FACEBOOK_SESSION_PATH),
            "tiktok": TIKTOK_SESSION_DIR.exists(),
            "linkedin": sesion_guardada(LINKEDIN_SESSION_PATH),
        },
        "instagram_posts": {
            "cookies_raw": bool(ig.get("cookies_raw")),
            "fb_dtsg": bool(ig.get("fb_dtsg")),
            "lsd": bool(ig.get("lsd")),
            "csrftoken": bool(ig.get("csrftoken")),
        },
        "facebook": {
            "cookies_raw": bool(fb.get("cookies_raw")),
            "fb_dtsg": bool(fb.get("fb_dtsg")),
            "lsd": bool(fb.get("lsd")),
            "c_user": bool(fb.get("c_user")),
            "xs": bool(fb.get("xs")),
            "browser_engine": fb.get("browser_engine") or "chrome",
        },
        "linkedin": {
            "li_at": bool(li.get("li_at")),
        },
        "apify": {
            "token": bool((config.get("apify") or {}).get("token")),
        },
        "instagram_stories": {
            "whisper_model": stories.get("whisper_model") or "medium",
        },
        "title_cleaning": {
            "enabled": bool(title_cleaning.get("enabled", True)),
            "protected_terms": title_cleaning.get("protected_terms") or [],
            "log_changes": bool(title_cleaning.get("log_changes", False)),
        },
        "automation": {"headless": False, "extra_scroll_attempts": 60, "seguidores_comentaristas": True, "tope_perfiles_seguidores": 150,
                       **(config.get("automation") or {})},
        "tandas": {"umbral_carga_manual": safe_int((config.get("tandas") or {}).get("umbral_carga_manual"), 3)},
    }


def title_cleaning_options(config=None):
    config = config if isinstance(config, dict) else load_config()
    title_cfg = config.get("title_cleaning", {}) or {}
    return {
        "enabled": bool(title_cfg.get("enabled", True)),
        "protected_terms": title_cfg.get("protected_terms") or [],
        "log_changes": bool(title_cfg.get("log_changes", False)),
    }


def protected_terms_from_profile(profile_meta=None, selected_profile=None):
    terms = []
    for source in (profile_meta or {}, selected_profile or {}):
        if not isinstance(source, dict):
            continue
        for key in ("username", "query_name", "name", "id"):
            value = source.get(key)
            if value:
                terms.append(str(value))
        for nested_key in ("instagram", "facebook"):
            nested = source.get(nested_key)
            if isinstance(nested, dict):
                for key in ("username", "query_name"):
                    value = nested.get(key)
                    if value:
                        terms.append(str(value))
    return terms


def profile_input_to_username(value: str) -> str:
    value = (value or "").strip().rstrip("/")
    if not value:
        return ""
    # También se acepta una URL sin esquema ("facebook.com/usuario",
    # "www.facebook.com/usuario"): antes quedaba como nombre con "/" y creaba
    # carpetas anidadas tipo "www.facebook.com/usuario_FECHA".
    primer_segmento = value.split("/", 1)[0]
    if "/" in value and "." in primer_segmento and not value.startswith("@"):
        value = "https://" + value
    if value.startswith("http://") or value.startswith("https://"):
        parsed = urlparse(value)
        parts = [part for part in parsed.path.split("/") if part]
        return parts[0] if parts else ""
    return value.lstrip("@")


_RESOURCE_ID_MODULE = None


def generar_resource_id(*partes, longitud: int = 14) -> str:
    """Resource Id alfanumérico (A-Z, 0-9) y determinista; ver _sistema/resource_id.py."""
    global _RESOURCE_ID_MODULE
    if _RESOURCE_ID_MODULE is None:
        _RESOURCE_ID_MODULE = load_module("resource_id_compartido", SYSTEM_DIR / "resource_id.py")
    return _RESOURCE_ID_MODULE.generar_resource_id(*partes, longitud=longitud)


def platform_domain(platform: str) -> str:
    if platform.startswith("instagram"):
        return "instagram.com"
    if platform.startswith("facebook"):
        return "facebook.com"
    if platform == "youtube":
        return "youtube.com"
    if platform == "tiktok":
        return "tiktok.com"
    if platform == "linkedin":
        return "linkedin.com"
    return ""


def format_export_range_utc(value: datetime) -> str:
    """Formato de encabezado requerido: Thu Aug 20 05:00:00 UTC 2026."""
    weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    utc_value = value.astimezone(timezone.utc)
    return (
        f"{weekdays[utc_value.weekday()]} "
        f"{months[utc_value.month - 1]} "
        f"{utc_value.day:02d} "
        f"{utc_value:%H:%M:%S} UTC {utc_value.year}"
    )


def load_module(name, path):
    """Carga un archivo .py como módulo de Python en tiempo de ejecución.

    Se usa para cargar dinámicamente los scripts de SCRAPPERS/ (que no son
    parte del paquete vantia) y también, puntualmente, para leer constantes
    de un scraper (p.ej. el esquema de exportación de Historias) sin
    duplicar esas constantes en otro lado.
    """
    path = Path(path)
    if path.exists():
        spec = importlib.util.spec_from_file_location(name, path)
    else:
        # App empaquetada: los scripts no existen como .py, van compilados
        # dentro del ejecutable con su nombre de archivo como módulo. Se crea
        # un módulo nuevo en cada llamada (no se reutiliza sys.modules), igual
        # que al cargarlo por ruta, para que cada corrida empiece limpia.
        spec = importlib.util.find_spec(path.stem)
        if spec is None:
            raise FileNotFoundError(f"No encontré el script: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse_export_row_datetime(value: str):
    value = (value or "").strip()
    if not value:
        return None
    formats = [
        "%Y-%m-%d %H:%M:%S.000",
        "%Y-%m-%d %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%Y %H:%M:%S",
        "%Y-%m-%d",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=COLOMBIA_TZ)
        except ValueError:
            continue
    return None


