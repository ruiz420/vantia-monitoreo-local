"""Cuentas conectadas: conectar Instagram, Facebook, LinkedIn y TikTok desde la
interfaz, sin consola y sin copiar cookies a mano.

Flujo de "Conectar": se abre un navegador con el perfil propio de la app en la
página de inicio de sesión; la app revisa cada segundo si ya aparecieron las
cookies de sesión de esa red. En cuanto aparecen, guarda la sesión
(state.json), saca automáticamente los datos que antes se pegaban a mano
(cookies, fb_dtsg, lsd, csrftoken, li_at) y cierra el navegador.

Guarda las sesiones en las mismas carpetas de sesión y de perfil que leen los
scrapers (Configuracion/Sesiones/<Red>/).
"""
import asyncio
import re
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs

from vantia.config import (
    boveda,
    sesion_guardada,
    write_config_file,
    FACEBOOK_SESSION_DIR,
    FACEBOOK_SESSION_PATH,
    INSTAGRAM_SESSION_DIR,
    INSTAGRAM_SESSION_PATH,
    LINKEDIN_SESSION_DIR,
    LINKEDIN_SESSION_PATH,
    TIKTOK_COOKIES_PENDIENTES,
    TIKTOK_SESSION_DIR,
    load_config,
    save_config,
)

TIEMPO_MAX_LOGIN_SEGUNDOS = 15 * 60
ESPERA_TRAS_LOGIN_SEGUNDOS = 4

PLATAFORMAS = {
    "instagram": {
        "nombre": "Instagram",
        "login_url": "https://www.instagram.com/accounts/login/",
        "dominio": "instagram.com",
        "cookies_login": ["sessionid"],
        "carpeta": INSTAGRAM_SESSION_DIR,
        "state": INSTAGRAM_SESSION_PATH,
        "perfil": INSTAGRAM_SESSION_DIR / "PerfilesNavegador" / "Chrome",
        "usar_chrome": True,
    },
    "facebook": {
        "nombre": "Facebook",
        "login_url": "https://www.facebook.com/login",
        "dominio": "facebook.com",
        "cookies_login": ["c_user", "xs"],
        "carpeta": FACEBOOK_SESSION_DIR,
        "state": FACEBOOK_SESSION_PATH,
        "perfil": FACEBOOK_SESSION_DIR / "PerfilesNavegador" / "Chrome",
        "usar_chrome": True,
    },
    "linkedin": {
        "nombre": "LinkedIn",
        "login_url": "https://www.linkedin.com/login",
        "dominio": "linkedin.com",
        "cookies_login": ["li_at"],
        "carpeta": LINKEDIN_SESSION_DIR,
        "state": LINKEDIN_SESSION_PATH,
        "perfil": LINKEDIN_SESSION_DIR / "PerfilesNavegador" / "Chrome",
        "usar_chrome": True,
    },
    "tiktok": {
        # TikTok no exige sesión: el scraper usa esta carpeta directamente como
        # perfil de Chromium (ver tiktok_comments_scraper_v2.iniciar_sesion).
        "nombre": "TikTok",
        "login_url": "https://www.tiktok.com/login",
        "dominio": "tiktok.com",
        "cookies_login": ["sessionid"],
        "carpeta": TIKTOK_SESSION_DIR,
        "state": None,
        "perfil": TIKTOK_SESSION_DIR,
        "usar_chrome": False,
    },
}

_estado = {}
_estado_lock = threading.Lock()


def _set_estado(plataforma, **cambios):
    with _estado_lock:
        actual = dict(_estado.get(plataforma) or {})
        actual.update(cambios)
        actual["actualizado"] = time.time()
        _estado[plataforma] = actual
        return dict(actual)


def _get_estado(plataforma):
    with _estado_lock:
        return dict(_estado.get(plataforma) or {})


def _en_curso(plataforma) -> bool:
    return _get_estado(plataforma).get("estado") in {"abriendo", "esperando_login", "guardando"}


# ---------------------------------------------------------------- estado ---

def _vencimiento_cookie(state_path: Path, nombres, dominio):
    """Fecha (epoch) en que vence la primera de las cookies de sesión, o None."""
    datos = boveda().storage_state(state_path)
    if datos is None:
        return None
    vencimientos = [
        c.get("expires")
        for c in datos.get("cookies") or []
        if c.get("name") in nombres and dominio in (c.get("domain") or "") and (c.get("expires") or -1) > 0
    ]
    return min(vencimientos) if vencimientos else None


def _fecha(epoch):
    return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M") if epoch else ""


def _perfil_con_sesion(carpeta: Path, dominio: str, nombres) -> bool:
    """¿El perfil de Chromium tiene las cookies de sesión iniciada? Los nombres de
    las cookies no están cifrados; se lee una copia porque el navegador puede tener
    la base abierta."""
    import sqlite3
    import tempfile

    for base in (carpeta / "Default" / "Network" / "Cookies", carpeta / "Default" / "Cookies"):
        if not base.exists():
            continue
        with tempfile.TemporaryDirectory(prefix="vantia_ck_", ignore_cleanup_errors=True) as temporal:
            copia = Path(temporal) / "Cookies"
            try:
                shutil.copy2(base, copia)
                conexion = sqlite3.connect(str(copia))
                try:
                    presentes = {n for (n,) in conexion.execute(
                        "SELECT name FROM cookies WHERE host_key LIKE ?", (f"%{dominio}",))}
                finally:
                    conexion.close()
            except (OSError, sqlite3.Error):
                continue
        return all(nombre in presentes for nombre in nombres)
    return False


def estado_cuentas():
    """Lo que muestra la sección Cuentas: conectada o no, desde cuándo, y si venció."""
    config = load_config()
    ahora = time.time()
    cuentas = {}
    for clave, p in PLATAFORMAS.items():
        info = {"nombre": p["nombre"], "conectada": False, "desde": "", "vence": "", "vencida": False}
        if p["state"] is not None and p["state"].exists() and not sesion_guardada(p["state"]):
            info["detalle"] = "La sesión guardada no se puede abrir con esta cuenta de Windows (viene de otro equipo). Pulsa Conectar."
        elif p["state"] is not None and p["state"].exists():
            info["conectada"] = True
            info["desde"] = _fecha(p["state"].stat().st_mtime)
            vence = _vencimiento_cookie(p["state"], p["cookies_login"], p["dominio"])
            if vence:
                info["vence"] = _fecha(vence)
                info["vencida"] = vence < ahora
        elif clave == "tiktok" and TIKTOK_COOKIES_PENDIENTES.exists():
            info["conectada"] = True
            info["desde"] = "cuenta del instalador"
        elif p["state"] is None and p["carpeta"].is_dir() and any(p["carpeta"].iterdir()):
            # TikTok guarda un perfil de navegador, no state.json: solo cuenta como
            # conectada si ese perfil tiene la cookie de sesión iniciada (sessionid).
            info["conectada"] = _perfil_con_sesion(p["carpeta"], p["dominio"], p["cookies_login"])
            info["desde"] = _fecha(p["carpeta"].stat().st_mtime) if info["conectada"] else ""
            if not info["conectada"]:
                info["detalle"] = "El perfil existe, pero no tiene una cuenta iniciada. Pulsa Conectar e inicia sesión."
        if clave == "linkedin" and not info["conectada"] and ((config.get("linkedin") or {}).get("li_at") or "").strip():
            info["conectada"] = True
            info["desde"] = "cookie li_at manual"
        info["proceso"] = _get_estado(clave)
        cuentas[clave] = info
    cuentas["youtube"] = {"nombre": "YouTube", "conectada": bool((config.get("youtube_api_key") or "").strip())}
    return {"cuentas": cuentas, "firefox_disponible": ruta_firefox() is not None}


# ------------------------------------------------------ guardar datos ---

def _actualizar_config(seccion, valores):
    """Guarda solo esta sección, conservando el resto de la configuración."""
    config = load_config()
    config.setdefault(seccion, {})
    config[seccion].update({k: v for k, v in valores.items() if v})
    save_config(config)


def _borrar_config(seccion, claves):
    """save_config nunca borra secretos (un campo vacío conserva el anterior),
    así que para desconectar se escribe el archivo directamente."""
    config = load_config()
    datos = config.get(seccion) or {}
    for clave in claves:
        if clave in datos:
            datos[clave] = ""
    config[seccion] = datos
    write_config_file(config)


def _cookies_de(cookies, dominio):
    return {c["name"]: c["value"] for c in cookies if dominio in (c.get("domain") or "")}


async def _capturar_tokens_graphql(contexto, url, intentos=6):
    """fb_dtsg y lsd salen de cualquier petición GraphQL de Instagram/Facebook."""
    capturado = {}

    def al_pedir(request):
        if capturado.get("fb_dtsg") or "graphql" not in request.url:
            return
        try:
            datos = parse_qs(request.post_data or "")
        except Exception:
            return
        if "fb_dtsg" in datos and "lsd" in datos:
            capturado["fb_dtsg"] = datos["fb_dtsg"][0]
            capturado["lsd"] = datos["lsd"][0]

    pagina = await contexto.new_page()
    pagina.on("request", al_pedir)
    try:
        await pagina.goto(url, wait_until="domcontentloaded", timeout=60000)
        await pagina.wait_for_timeout(2500)
        for _ in range(intentos):
            if capturado.get("fb_dtsg"):
                break
            await pagina.mouse.wheel(0, 2500)
            await pagina.wait_for_timeout(1500)
    finally:
        await pagina.close()
    return capturado


async def _datos_extra(plataforma, contexto):
    """Lo que antes se pegaba a mano en Configuración. Devuelve un aviso o ""."""
    cookies = await contexto.cookies()
    if plataforma == "instagram":
        mapa = _cookies_de(cookies, "instagram.com")
        tokens = await _capturar_tokens_graphql(contexto, "https://www.instagram.com/instagram/")
        _actualizar_config("instagram_posts", {
            "cookies_raw": "; ".join(f"{k}={v}" for k, v in mapa.items()),
            "csrftoken": mapa.get("csrftoken", ""),
            "fb_dtsg": tokens.get("fb_dtsg", ""),
            "lsd": tokens.get("lsd", ""),
        })
        if not tokens.get("fb_dtsg"):
            return "No se pudieron leer los tokens de Posts por perfil; si Posts falla, vuelve a conectar."
    elif plataforma == "facebook":
        mapa = _cookies_de(cookies, "facebook.com")
        tokens = await _capturar_tokens_graphql(contexto, "https://www.facebook.com/")
        _actualizar_config("facebook", {
            "cookies_raw": "; ".join(f"{k}={v}" for k, v in mapa.items()),
            "c_user": mapa.get("c_user", ""),
            "xs": mapa.get("xs", ""),
            "fb_dtsg": tokens.get("fb_dtsg", ""),
            "lsd": tokens.get("lsd", ""),
        })
    elif plataforma == "linkedin":
        li_at = _cookies_de(cookies, "linkedin.com").get("li_at", "")
        _actualizar_config("linkedin", {"li_at": li_at})
    return ""


# ------------------------------------------------------------ conectar ---

async def _abrir_navegador(playwright, p):
    p["perfil"].mkdir(parents=True, exist_ok=True)
    opciones = dict(
        headless=False,
        viewport=None,
        locale="es-CO",
        timezone_id="America/Bogota",
        args=["--disable-blink-features=AutomationControlled", "--no-sandbox", "--start-maximized"],
    )
    if p["usar_chrome"]:
        # Chrome real si está instalado (Meta lo bloquea menos); si no, el incluido.
        try:
            return await playwright.chromium.launch_persistent_context(str(p["perfil"]), channel="chrome", **opciones)
        except Exception:
            pass
    return await playwright.chromium.launch_persistent_context(str(p["perfil"]), **opciones)


def _tiene_sesion(cookies, p):
    mapa = _cookies_de(cookies, p["dominio"])
    return all(mapa.get(nombre) for nombre in p["cookies_login"])


async def _conectar(plataforma):
    from playwright.async_api import async_playwright

    p = PLATAFORMAS[plataforma]
    _set_estado(plataforma, estado="abriendo", mensaje=f"Abriendo {p['nombre']}...", listo=False)
    async with async_playwright() as playwright:
        contexto = await _abrir_navegador(playwright, p)
        cerrado = asyncio.Event()
        contexto.on("close", lambda *_: cerrado.set())
        try:
            await contexto.add_init_script("Object.defineProperty(navigator, 'webdriver', { get: () => undefined });")
            pagina = contexto.pages[0] if contexto.pages else await contexto.new_page()
            await pagina.goto(p["login_url"], wait_until="domcontentloaded", timeout=60000)
            _set_estado(
                plataforma,
                estado="esperando_login",
                mensaje=f"Inicia sesión en la ventana de {p['nombre']}. La app la detecta sola.",
            )

            limite = time.time() + TIEMPO_MAX_LOGIN_SEGUNDOS
            while True:
                if cerrado.is_set():
                    _set_estado(plataforma, estado="cancelada", mensaje="Se cerró el navegador antes de terminar.")
                    return
                if time.time() > limite:
                    _set_estado(plataforma, estado="error", mensaje="Pasaron 15 minutos sin iniciar sesión.")
                    return
                if _tiene_sesion(await contexto.cookies(), p) or _get_estado(plataforma).get("listo"):
                    break
                await asyncio.sleep(1)

            _set_estado(
                plataforma,
                estado="guardando",
                mensaje="Sesión detectada. Guardando... No cierres la ventana: se cierra sola en unos segundos.",
            )
            # Deja terminar las redirecciones del login antes de leer la sesión.
            await asyncio.sleep(ESPERA_TRAS_LOGIN_SEGUNDOS)
            # La sesión se guarda ANTES de buscar tokens extra: si eso falla o se
            # cierra la ventana, la cuenta queda conectada igual.
            if p["state"] is not None:
                p["carpeta"].mkdir(parents=True, exist_ok=True)
                await boveda().guardar_storage_state(contexto, p["state"])     # cifrada (DPAPI)
            try:
                aviso = await _datos_extra(plataforma, contexto)
            except Exception:
                aviso = "Se guardó la sesión, pero no se pudieron leer los datos extra (Posts por perfil). Si Posts falla, pulsa Reconectar."
            mensaje = f"{p['nombre']} conectado."
            _set_estado(plataforma, estado="conectada", mensaje=f"{mensaje} {aviso}".strip())
        finally:
            if not cerrado.is_set():
                try:
                    await contexto.close()
                except Exception:
                    pass


def _correr_conexion(plataforma):
    try:
        asyncio.run(_conectar(plataforma))
    except Exception as exc:
        texto = str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__
        if "user data directory is already in use" in texto.lower() or "processsingleton" in texto.lower():
            texto = "El navegador de esta cuenta ya está abierto (¿hay una extracción corriendo?). Ciérralo y vuelve a intentar."
        _set_estado(plataforma, estado="error", mensaje=f"No se pudo conectar: {texto}")


# ------------------------------------------------ conectar con Firefox ---
# Instagram/Meta a veces rechazan el login en un navegador automatizado
# (reCAPTCHA y luego "no encontramos la cuenta"). Con Firefox el usuario
# inicia sesión en el Firefox normal del equipo, sin automatización; la app
# solo lee las cookies del perfil propio de Vantia (Firefox no las cifra) y
# las guarda como state.json, que los scrapers usan igual que siempre.

PLATAFORMAS_FIREFOX = ("instagram", "facebook", "linkedin", "tiktok")


def cookies_para_chromium(cookies):
    """Cookies de Firefox listas para el perfil de Chromium de la app (Playwright rechaza SameSite=None sin Secure)."""
    listas = []
    for c in cookies:
        c = dict(c)
        if c.get("sameSite") == "None" and not c.get("secure"):
            c["sameSite"] = "Lax"
        listas.append(c)
    return listas


def _inyectar_cookies_en_perfil(carpeta, cookies):
    """Pone las cookies en el perfil de Chromium de la app. TikTok guarda un perfil de navegador (no un state.json),
    así que una sesión iniciada en Firefox se traslada escribiéndola ahí."""
    async def cargar():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            Path(carpeta).mkdir(parents=True, exist_ok=True)
            contexto = await playwright.chromium.launch_persistent_context(str(carpeta), headless=True)
            try:
                await contexto.add_cookies(cookies_para_chromium(cookies))
            finally:
                await contexto.close()

    asyncio.run(cargar())


def cargar_cookies_tiktok_pendientes() -> bool:
    """Si el instalador trajo la cuenta de TikTok, la carga en el perfil del navegador de la app
    (una vez; luego borra el archivo). Se llama al abrir la app, en segundo plano."""
    if not TIKTOK_COOKIES_PENDIENTES.exists():
        return False
    cookies = boveda().leer_json(TIKTOK_COOKIES_PENDIENTES)
    if not cookies:
        TIKTOK_COOKIES_PENDIENTES.unlink(missing_ok=True)
        return False

    async def cargar():
        from playwright.async_api import async_playwright

        async with async_playwright() as playwright:
            TIKTOK_SESSION_DIR.mkdir(parents=True, exist_ok=True)
            contexto = await playwright.chromium.launch_persistent_context(str(TIKTOK_SESSION_DIR), headless=True)
            try:
                await contexto.add_cookies(cookies)
            finally:
                await contexto.close()

    asyncio.run(cargar())
    TIKTOK_COOKIES_PENDIENTES.unlink(missing_ok=True)
    return True


# ------------------------------------------- cookies pegadas a mano (modo manual) ---
# Si «Conectar» no funciona, en Configuración → Modo manual se puede pegar la cookie de la red.
# Instagram, Facebook y LinkedIn la leen directo de la configuración; TikTok guarda su sesión en un perfil de
# navegador, así que la cookie pegada se escribe ahí (igual que la sesión que se trae de Firefox).

DIAS_VIGENCIA_COOKIE_MANUAL = 60


def parsear_cookie_header(texto, dominio=".tiktok.com", nombre_suelto="sessionid"):
    """Convierte el header «cookie: a=1; b=2» copiado de las herramientas del navegador en cookies de Playwright.

    Acepta que peguen la línea completa («cookie: ...»), con saltos de línea, o solo el valor de la cookie principal
    (sin «nombre=»), que se toma como `nombre_suelto`. Las cookies llevan fecha de vencimiento: sin ella Chromium las
    trata como de sesión y las descarta al cerrar."""
    texto = re.sub(r"^\s*cookie\s*:\s*", "", (texto or "").strip(), flags=re.IGNORECASE)
    texto = " ".join(texto.split())
    if texto and "=" not in texto and re.fullmatch(r"[\w%.\-]{20,}", texto):
        texto = f"{nombre_suelto}={texto}"
    vence = int(time.time()) + DIAS_VIGENCIA_COOKIE_MANUAL * 86400
    cookies, vistos = [], set()
    for parte in texto.split(";"):
        nombre, igual, valor = parte.strip().partition("=")
        nombre, valor = nombre.strip(), valor.strip()
        if not igual or not nombre or not valor or nombre in vistos or not re.fullmatch(r"[\w.\-%]+", nombre):
            continue
        vistos.add(nombre)
        cookies.append({"name": nombre, "value": valor, "domain": dominio, "path": "/", "secure": True,
                        "httpOnly": False, "sameSite": "Lax", "expires": vence})
    return cookies


def aplicar_cookies_manuales_tiktok(texto):
    """Escribe en el perfil de TikTok de la app la cookie pegada a mano. Devuelve un mensaje para mostrar al usuario.
    Lanza ValueError con un texto claro si lo pegado no sirve (la sesión de TikTok se reconoce por la cookie sessionid)."""
    cookies = parsear_cookie_header(texto, ".tiktok.com", "sessionid")
    if not cookies:
        raise ValueError("No se reconoció ninguna cookie en lo que pegaste para TikTok. Pega la línea «cookie:» completa "
                         "o solo el valor de la cookie sessionid (el asistente explica dónde está).")
    if not any(c["name"] == "sessionid" for c in cookies):
        raise ValueError("La cookie de TikTok pegada no trae «sessionid», que es la que indica que la sesión está iniciada. "
                         "Cópiala con la sesión de TikTok abierta (el asistente explica el paso a paso).")
    try:
        _inyectar_cookies_en_perfil(TIKTOK_SESSION_DIR, cookies)
    except Exception as exc:  # perfil en uso por una captura, navegador no disponible...
        raise ValueError(f"No se pudo guardar la sesión de TikTok: {exc}. Cierra las capturas de TikTok en curso y vuelve a intentar.") from exc
    return f"Sesión de TikTok guardada con {len(cookies)} cookies. Aparecerá como conectada en Cuentas conectadas."


def ruta_firefox():
    """firefox.exe instalado en el equipo, o None."""
    import os

    candidatos = []
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            candidatos.append(Path(base) / "Mozilla Firefox" / "firefox.exe")
    try:
        import winreg

        for raiz in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(raiz, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe") as clave:
                    candidatos.insert(0, Path(winreg.QueryValue(clave, None)))
            except OSError:
                continue
    except ImportError:
        pass
    return next((c for c in candidatos if c and c.is_file()), None)


def _cookies_firefox(perfil: Path, dominio: str):
    """Cookies del perfil de Firefox en formato Playwright. Se copia la base (y su
    -wal) porque Firefox la mantiene abierta mientras corre."""
    import sqlite3
    import tempfile

    base = perfil / "cookies.sqlite"
    if not base.exists():
        return []
    # ignore_cleanup_errors: en Windows el antivirus/indexador puede tener abierta la copia un momento
    # (WinError 145 al borrar la carpeta); eso no debe tumbar la conexión, ya se leyó todo.
    with tempfile.TemporaryDirectory(prefix="vantia_ff_", ignore_cleanup_errors=True) as temporal:
        copia = Path(temporal) / "cookies.sqlite"
        try:
            shutil.copy2(base, copia)
            for extra in ("-wal", "-shm"):
                if (perfil / f"cookies.sqlite{extra}").exists():
                    shutil.copy2(perfil / f"cookies.sqlite{extra}", Path(temporal) / f"cookies.sqlite{extra}")
            conexion = sqlite3.connect(str(copia))
            try:
                filas = conexion.execute(
                    "SELECT name, value, host, path, expiry, isSecure, isHttpOnly, sameSite FROM moz_cookies WHERE host LIKE ?",
                    (f"%{dominio}",),
                ).fetchall()
            finally:
                conexion.close()
        except (OSError, sqlite3.Error):
            return []
    same_site = {0: "None", 1: "Lax", 2: "Strict"}
    cookies = []
    for nombre, valor, host, ruta, expira, segura, solo_http, sitio in filas:
        expira = float(expira or -1)
        if expira > 1e11:  # algunas versiones de Firefox guardan milisegundos
            expira /= 1000
        cookies.append({
            "name": nombre, "value": valor, "domain": host, "path": ruta or "/",
            "expires": expira, "httpOnly": bool(solo_http), "secure": bool(segura),
            "sameSite": same_site.get(sitio, "Lax"),
        })
    return cookies


def _guardar_datos_cookies(plataforma, cookies):
    """Lo que la conexión normal saca de las cookies (sin los tokens de GraphQL)."""
    mapa = {c["name"]: c["value"] for c in cookies}
    crudo = "; ".join(f"{k}={v}" for k, v in mapa.items())
    if plataforma == "instagram":
        _actualizar_config("instagram_posts", {"cookies_raw": crudo, "csrftoken": mapa.get("csrftoken", "")})
    elif plataforma == "facebook":
        _actualizar_config("facebook", {"cookies_raw": crudo, "c_user": mapa.get("c_user", ""), "xs": mapa.get("xs", "")})
    elif plataforma == "linkedin":
        _actualizar_config("linkedin", {"li_at": mapa.get("li_at", "")})


def _conectar_firefox(plataforma):
    import subprocess

    p = PLATAFORMAS[plataforma]
    firefox = ruta_firefox()
    if not firefox:
        _set_estado(plataforma, estado="error", mensaje="No encontré Firefox en este equipo. Instálalo desde mozilla.org y vuelve a intentar.")
        return
    perfil = p["carpeta"] / "PerfilesNavegador" / "FirefoxNormal"
    perfil.mkdir(parents=True, exist_ok=True)
    subprocess.Popen([str(firefox), "-no-remote", "-new-instance", "-profile", str(perfil), p["login_url"]])
    _set_estado(
        plataforma,
        estado="esperando_login",
        mensaje=f"Se abrió Firefox. Inicia sesión en {p['nombre']} (resuelve el captcha si lo pide). La app lo detecta sola.",
    )
    limite = time.time() + TIEMPO_MAX_LOGIN_SEGUNDOS
    while time.time() < limite:
        cookies = _cookies_firefox(perfil, p["dominio"])
        if _tiene_sesion(cookies, p) or (_get_estado(plataforma).get("listo") and cookies):
            break
        if _get_estado(plataforma).get("listo"):
            _set_estado(plataforma, listo=False, mensaje="Aún no veo la sesión. Termina de iniciar sesión en Firefox y espera unos segundos.")
        time.sleep(2)
    else:
        _set_estado(plataforma, estado="error", mensaje="Pasaron 15 minutos sin iniciar sesión en Firefox.")
        return

    _set_estado(plataforma, estado="guardando", mensaje="Sesión detectada. Guardando...")
    time.sleep(ESPERA_TRAS_LOGIN_SEGUNDOS)  # deja que Firefox escriba las cookies finales
    cookies = _cookies_firefox(perfil, p["dominio"])
    p["carpeta"].mkdir(parents=True, exist_ok=True)
    if p["state"] is None:
        # TikTok: el scraper usa un perfil de Chromium; la sesión de Firefox se escribe en él.
        _set_estado(plataforma, estado="guardando", mensaje="Pasando la sesión al navegador de la app...")
        _inyectar_cookies_en_perfil(p["carpeta"], cookies)
    else:
        boveda().guardar_json(p["state"], {"cookies": cookies, "origins": []})
        _guardar_datos_cookies(plataforma, cookies)
    _set_estado(plataforma, estado="conectada", mensaje=f"{p['nombre']} conectado con Firefox. Ya puedes cerrar la ventana de Firefox.")


def _correr_conexion_firefox(plataforma):
    try:
        _conectar_firefox(plataforma)
    except Exception as exc:
        texto = str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__
        _set_estado(plataforma, estado="error", mensaje=f"No se pudo conectar con Firefox: {texto}")


def conectar(plataforma, navegador="chrome"):
    plataforma = (plataforma or "").strip().lower()
    if plataforma not in PLATAFORMAS:
        raise ValueError("Red social no reconocida.")
    if _en_curso(plataforma):
        return {"ok": True, "proceso": _get_estado(plataforma)}
    if navegador == "firefox":
        if plataforma not in PLATAFORMAS_FIREFOX:
            raise ValueError("Conectar con Firefox está disponible para Instagram, Facebook, LinkedIn y TikTok.")
        _set_estado(plataforma, estado="abriendo", mensaje="Abriendo Firefox...", listo=False)
        threading.Thread(target=_correr_conexion_firefox, args=(plataforma,), daemon=True).start()
        return {"ok": True, "proceso": _get_estado(plataforma)}
    _set_estado(plataforma, estado="abriendo", mensaje="Abriendo navegador...", listo=False)
    threading.Thread(target=_correr_conexion, args=(plataforma,), daemon=True).start()
    return {"ok": True, "proceso": _get_estado(plataforma)}


def marcar_listo(plataforma):
    """Botón "Ya inicié sesión": guarda aunque no se hayan detectado las cookies
    (p. ej. TikTok, que funciona sin cuenta)."""
    plataforma = (plataforma or "").strip().lower()
    if not _en_curso(plataforma):
        raise ValueError("No hay una conexión abierta para esa red.")
    return {"ok": True, "proceso": _set_estado(plataforma, listo=True)}


def desconectar(plataforma):
    plataforma = (plataforma or "").strip().lower()
    if plataforma == "youtube":
        _borrar_config_raiz("youtube_api_key")
        return {"ok": True}
    if plataforma not in PLATAFORMAS:
        raise ValueError("Red social no reconocida.")
    if _en_curso(plataforma):
        raise ValueError("Espera a que termine la conexión en curso o cierra su navegador.")
    p = PLATAFORMAS[plataforma]
    objetivos = [p["carpeta"]] if p["state"] is None else [p["state"], p["carpeta"] / "PerfilesNavegador"]
    for objetivo in objetivos:
        if objetivo.is_dir():
            shutil.rmtree(objetivo, ignore_errors=True)
        elif objetivo.exists():
            objetivo.unlink()
    if plataforma == "instagram":
        _borrar_config("instagram_posts", ["cookies_raw", "fb_dtsg", "lsd", "csrftoken"])
    elif plataforma == "facebook":
        _borrar_config("facebook", ["cookies_raw", "fb_dtsg", "lsd", "c_user", "xs"])
    elif plataforma == "linkedin":
        _borrar_config("linkedin", ["li_at"])
    _set_estado(plataforma, estado="desconectada", mensaje=f"{p['nombre']} desconectado.")
    return {"ok": True}


def _borrar_config_raiz(clave):
    config = load_config()
    config[clave] = ""
    write_config_file(config)
