"""Funciones compartidas para guardar una sesión de navegador (login manual
+ storage_state) — usadas por los scrapers que necesitan sesión iniciada
para ver contenido: Instagram y LinkedIn.

Antes de este archivo, cada uno tenía su propia copia casi idéntica de este
flujo (menú continuar/borrar, elegir Chrome o Firefox, cerrar avisos de
cookies, guardar storage_state): unas 100-150 líneas duplicadas por archivo.

TikTok NO usa este módulo a propósito: su flujo es genuinamente distinto
(no requiere login — los comentarios públicos se ven sin sesión — así que
no guarda storage_state, y usa la carpeta de sesión directamente como
perfil de Chrome, sin el subdirectorio PerfilesNavegador/Chrome que sí usan
Instagram y LinkedIn). Forzarlo a esta misma forma cambiaría dónde guarda
su sesión y rompería sesiones de TikTok ya guardadas por usuarios
existentes, a cambio de compartir muy poco (~25 líneas sin la misma
estructura) — no vale el riesgo.
"""
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import List


def _cargar_boveda():
    """_sistema/boveda.py: las sesiones guardadas van cifradas con DPAPI (solo esta cuenta de Windows las abre)."""
    import importlib.util
    ruta = Path(__file__).resolve().parent / "boveda.py"
    spec = importlib.util.spec_from_file_location("boveda", ruta) if ruta.exists() else importlib.util.find_spec("boveda")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


_boveda = _cargar_boveda()


@dataclass
class SesionConfig:
    nombre_plataforma: str
    carpeta_sesion: Path
    login_url: str
    cookie_button_texts: List[str] = field(default_factory=list)
    cookie_click_wait_ms: int = 800
    goto_timeout_ms: int = 60000
    # Líneas extra que algunas plataformas necesitan (LinkedIn: aviso de
    # usar cuenta secundaria; Instagram: tips de F5/Firefox si se traba).
    advertencias_extra: List[str] = field(default_factory=list)
    instrucciones_login: List[str] = field(default_factory=list)
    consejos_extra: List[str] = field(default_factory=list)


def limpiar_sesion(carpeta_sesion: Path) -> None:
    """Borra solo la sesión/perfiles locales guardados de esta herramienta."""
    profile_root = carpeta_sesion / "PerfilesNavegador"
    session_path = carpeta_sesion / "state.json"
    for target in (session_path, profile_root):
        if target.exists():
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()


async def cerrar_avisos_cookies(page, textos_boton: List[str], espera_ms: int = 800) -> None:
    """Intenta cerrar avisos comunes de cookies sin bloquear el login/scraping."""
    for text in textos_boton:
        try:
            button = page.get_by_role("button", name=text, exact=False).first
            if await button.count():
                await button.click(timeout=1500)
                await page.wait_for_timeout(espera_ms)
                return
        except Exception:
            continue


async def abrir_chrome_o_chromium(playwright, carpeta_perfil: Path):
    carpeta_perfil.mkdir(parents=True, exist_ok=True)
    common_kwargs = dict(
        headless=False,
        viewport={"width": 1280, "height": 900},
        locale="es-CO",
        timezone_id="America/Bogota",
        args=[
            "--disable-blink-features=AutomationControlled",
            "--disable-infobars",
            "--no-sandbox",
        ],
    )
    # Preferimos Chrome real si está instalado; si no, cae a Chromium de Playwright.
    try:
        return await playwright.chromium.launch_persistent_context(
            str(carpeta_perfil), channel="chrome", **common_kwargs,
        )
    except Exception:
        return await playwright.chromium.launch_persistent_context(
            str(carpeta_perfil), **common_kwargs,
        )


async def abrir_firefox(playwright, carpeta_perfil: Path):
    carpeta_perfil.mkdir(parents=True, exist_ok=True)
    return await playwright.firefox.launch_persistent_context(
        str(carpeta_perfil),
        headless=False,
        viewport={"width": 1280, "height": 900},
        locale="es-CO",
        timezone_id="America/Bogota",
    )


async def iniciar_sesion_navegador(playwright, config: SesionConfig) -> None:
    """Flujo interactivo completo de "guardar sesión": menú (continuar o
    borrar sesión local), elegir navegador, abrir la red social, esperar
    login manual, y guardar storage_state. Usado por Instagram y LinkedIn."""
    print("\n" + "=" * 70)
    print(f"CONFIGURAR SESIÓN DE {config.nombre_plataforma.upper()}")
    print("=" * 70)
    print("Se abrirá una ventana de navegador con un perfil propio de la app.")
    print()
    for linea in config.advertencias_extra:
        print(linea)
    if config.advertencias_extra:
        print()
    print("Opciones de sesión:")
    print("  1. Continuar con la sesión local actual")
    print(f"  2. Borrar sesión local de {config.nombre_plataforma} y empezar limpio")
    print("  0. Salir")
    print()
    opcion = input("Selecciona una opción [1]: ").strip() or "1"

    if opcion == "0":
        return
    if opcion == "2":
        limpiar_sesion(config.carpeta_sesion)
        print(f"Sesión local de {config.nombre_plataforma} eliminada. Se abrirá {config.nombre_plataforma} limpio.")

    print()
    print("Navegador:")
    print("  1. Chrome/Chromium recomendado")
    print(f"  2. Firefox si {config.nombre_plataforma} se queda pegado en verificación")
    print()
    navegador = input("Selecciona navegador [1]: ").strip() or "1"

    print()
    print("Instrucciones:")
    for linea in config.instrucciones_login:
        print(linea)
    print()
    input(f"Presiona ENTER para abrir {config.nombre_plataforma}...")

    if navegador == "2":
        context = await abrir_firefox(playwright, config.carpeta_sesion / "PerfilesNavegador" / "Firefox")
    else:
        context = await abrir_chrome_o_chromium(playwright, config.carpeta_sesion / "PerfilesNavegador" / "Chrome")

    page = context.pages[0] if context.pages else await context.new_page()
    await context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
    )
    await page.goto(config.login_url, wait_until="domcontentloaded", timeout=config.goto_timeout_ms)
    await page.wait_for_timeout(2000)
    await cerrar_avisos_cookies(page, config.cookie_button_texts, config.cookie_click_wait_ms)

    if config.consejos_extra:
        print()
        for linea in config.consejos_extra:
            print(linea)

    print()
    input(f"Cuando {config.nombre_plataforma} esté cargado y logueado, presiona ENTER para guardar...")

    await cerrar_avisos_cookies(page, config.cookie_button_texts, config.cookie_click_wait_ms)
    config.carpeta_sesion.mkdir(parents=True, exist_ok=True)
    await _boveda.guardar_storage_state(context, config.carpeta_sesion / "state.json")     # cifrada (DPAPI)
    await context.close()

    print()
    print("=" * 70)
    print(f"Sesión de {config.nombre_plataforma} guardada en: {config.carpeta_sesion / 'state.json'}")
    print(f"Perfiles persistentes usados en: {config.carpeta_sesion / 'PerfilesNavegador'}")
    print("=" * 70)
