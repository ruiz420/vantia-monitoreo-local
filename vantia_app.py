"""Punto de entrada de la app instalada (Vantia Monitoreo.exe).

- Sin argumentos: levanta el servidor local (visual_app.py) y lo muestra en
  una ventana propia (pywebview + Edge WebView2), con un ícono en la bandeja
  del sistema: Abrir, Abrir en el navegador, Carpeta de resultados, Salir.
  Si la ventana no se puede crear (p. ej. falta WebView2), abre el navegador.
- --navegador: igual que sin argumentos, pero usa el navegador en vez de la
  ventana propia.

En desarrollo también funciona:  .venv\\Scripts\\python.exe vantia_app.py
"""
import os
import sys
import threading
import traceback
import webbrowser
from pathlib import Path

APP_NAME = "Vantia Monitoreo"
# También lo usa el instalador (AppMutex en packaging/vantia.iss).
MUTEX_NAME = "VantiaMonitoreoUnicaInstancia"


def _preparar_entorno_empaquetado():
    """Antes de importar playwright/scrapers: herramientas que viajan con la app."""
    if not getattr(sys, "frozen", False):
        return
    interno = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    navegadores = interno / "ms-playwright"
    if navegadores.is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(navegadores))
    binarios = interno / "bin"  # ffmpeg.exe / ffprobe.exe
    if binarios.is_dir():
        os.environ["PATH"] = str(binarios) + os.pathsep + os.environ.get("PATH", "")
    _procesos_sin_ventana()


def _procesos_sin_ventana():
    """La app no tiene consola: sin esto, cada programa auxiliar que abre (FFmpeg, el
    controlador de Playwright, etc.) muestra un instante una ventana negra de CMD.
    Se aplica a todo subprocess.Popen, incluidos los de librerías y asyncio."""
    if os.name != "nt":
        return
    import subprocess

    original = subprocess.Popen.__init__
    if getattr(original, "_vantia_sin_ventana", False):
        return

    def iniciar(self, *args, **kwargs):
        kwargs["creationflags"] = (kwargs.get("creationflags") or 0) | subprocess.CREATE_NO_WINDOW
        original(self, *args, **kwargs)

    iniciar._vantia_sin_ventana = True
    subprocess.Popen.__init__ = iniciar


def _redirigir_salida_a_registro():
    """Sin consola, sys.stdout/stderr son None: todo va a un archivo de registro."""
    from vantia.config import LOGS_DIR

    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    registro = LOGS_DIR / "vantia.log"
    try:
        if registro.exists() and registro.stat().st_size > 5 * 1024 * 1024:
            registro.replace(registro.with_suffix(".log.1"))
    except OSError:
        pass
    archivo = open(registro, "a", encoding="utf-8", buffering=1, errors="replace")
    if sys.stdout is None or getattr(sys, "frozen", False):
        sys.stdout = archivo
    if sys.stderr is None or getattr(sys, "frozen", False):
        sys.stderr = archivo
    return registro


def _otra_instancia_activa() -> bool:
    if os.name != "nt":
        return False
    import ctypes

    kernel32 = ctypes.windll.kernel32
    # El handle se guarda en una global para que el mutex viva lo que vive el proceso.
    global _MUTEX
    _MUTEX = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    return kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def _url_de_instancia_activa():
    from vantia.config import DATA_DIR

    try:
        return (DATA_DIR / "url_activa.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _guardar_url_activa(url: str):
    from vantia.config import DATA_DIR

    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "url_activa.txt").write_text(url, encoding="utf-8")
    except OSError:
        pass


def _hay_trabajos_en_curso() -> bool:
    from vantia.jobs import jobs, jobs_lock

    with jobs_lock:
        return any(job.get("status") in {"queued", "running"} for job in jobs.values())


def _icono_ruta():
    from vantia.config import BASE_DIR

    for nombre in ("vantia.ico", "favicon.ico"):
        ruta = BASE_DIR / "assets" / nombre
        if ruta.exists():
            return ruta
    return None


def _crear_bandeja(url, al_abrir, al_salir):
    """Ícono en la bandeja del sistema. Si pystray no está, la app sigue sin él."""
    try:
        import pystray
        from PIL import Image

        from vantia.config import BASE_DIR, EXTRACTIONS_DIR
    except Exception:
        return None
    ruta = _icono_ruta() or (BASE_DIR / "assets" / "vantia_icono_512.png")
    try:
        imagen = Image.open(ruta)
    except Exception:
        imagen = Image.new("RGB", (64, 64), (37, 99, 235))

    def abrir_resultados(icon, item):
        EXTRACTIONS_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(str(EXTRACTIONS_DIR))

    menu = pystray.Menu(
        pystray.MenuItem("Abrir", lambda icon, item: al_abrir(), default=True),
        pystray.MenuItem("Abrir en el navegador", lambda icon, item: webbrowser.open(url)),
        pystray.MenuItem("Carpeta de resultados", abrir_resultados),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Salir", lambda icon, item: al_salir()),
    )
    icono = pystray.Icon("vantia", imagen, APP_NAME, menu)
    icono.run_detached()
    return icono


def _carpeta_webview():
    from vantia.config import DATA_DIR

    carpeta = DATA_DIR / "WebView"
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def ejecutar_app(usar_navegador: bool = False) -> int:
    registro = _redirigir_salida_a_registro()
    print(f"\n===== {APP_NAME} =====")

    if _otra_instancia_activa():
        url = _url_de_instancia_activa()
        if url:
            webbrowser.open(url)
        return 0

    import visual_app

    server, url = visual_app.crear_servidor()
    _guardar_url_activa(url)
    print(f"Servidor local en {url} (registro: {registro})")
    threading.Thread(target=server.serve_forever, daemon=True).start()

    salir = threading.Event()
    estado = {"ventana": None, "bandeja": None}

    def terminar():
        salir.set()
        ventana = estado["ventana"]
        if ventana is not None:
            try:
                ventana.destroy()
            except Exception:
                pass
        bandeja = estado["bandeja"]
        if bandeja is not None:
            try:
                bandeja.stop()
            except Exception:
                pass

    def mostrar():
        ventana = estado["ventana"]
        if ventana is not None:
            ventana.show()
            ventana.restore()
        else:
            webbrowser.open(url)

    estado["bandeja"] = _crear_bandeja(url, mostrar, terminar)

    ventana_ok = False
    if not usar_navegador:
        try:
            import webview

            ventana = webview.create_window(
                APP_NAME, url, width=1360, height=880, min_size=(960, 640), text_select=True
            )

            def al_cerrar():
                # Con una extracción corriendo, cerrar la ventana no la corta:
                # la app sigue en la bandeja hasta que termine o se elija Salir.
                if _hay_trabajos_en_curso() and not salir.is_set() and estado["bandeja"] is not None:
                    ventana.hide()
                    try:
                        estado["bandeja"].notify(
                            "La extracción sigue corriendo. Ábrela desde el ícono junto al reloj.", APP_NAME
                        )
                    except Exception:
                        pass
                    return False
                return True

            ventana.events.closing += al_cerrar
            estado["ventana"] = ventana
            webview.start(private_mode=False, storage_path=str(_carpeta_webview()))
            ventana_ok = True
        except Exception:
            print("No se pudo abrir la ventana propia; se usa el navegador.")
            traceback.print_exc()
            estado["ventana"] = None

    if ventana_ok:
        terminar()  # se cerró la ventana: la app termina
    else:
        webbrowser.open(url)
        # Sin ventana, la app se cierra desde la bandeja (Salir). Si tampoco hay
        # bandeja, queda abierta hasta apagar el equipo.
        salir.wait()

    try:
        server.shutdown()
    except Exception:
        pass
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    _preparar_entorno_empaquetado()
    try:
        return ejecutar_app(usar_navegador="--navegador" in argv)
    except Exception:
        traceback.print_exc()
        if os.name == "nt":
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None,
                "Vantia Monitoreo no pudo iniciar. Revisa el registro en %APPDATA%\\Vantia\\Registros\\vantia.log",
                APP_NAME,
                0x10,
            )
        return 1


if __name__ == "__main__":
    sys.exit(main())
