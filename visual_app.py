import json
import os
import socket
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


from vantia.config import (
    BASE_DIR,
    CONFIG_DIR,
    delete_profile,
    ensure_config_files,
    profiles_public_list,
    public_config_status,
    resolve_inside_base,
    save_config,
    upsert_profile,
)
from vantia.stories.duplication import (
    duplicate_instagram_stories,
    get_story_duplicate_candidates,
    list_instagram_story_exports,
)
from vantia.jobs import (
    ALLOWED_DOWNLOAD_SUFFIXES,
    crear_job,
    job_snapshot,
    jobs,
    jobs_lock,
    list_result_files,
    preview_csv,
    run_posts_then_comments,
    run_scraper,
)
from vantia.tandas.ejecutor import construir_pasos, resumen_de_pasos, run_tanda
from vantia import seguridad_local as seg


# Columnas que solo tienen sentido para UNA red social específica. Al
# duplicar una historia, las columnas de la red ORIGEN deben quedar en blanco
# (ya no describen la fila) y las de la red DESTINO deben inicializarse igual
# que lo haría una captura nativa de esa red (normalmente 0, nunca "heredado").

# Columnas de identidad/cuenta: SIEMPRE deben describir la red destino, nunca
# la red origen. Si el cliente no tiene la red destino configurada, se
# limpian (mejor vacío que mostrar la cuenta equivocada).

# Identificadores que son intrínsecos al recurso original (un pk/story id de
# Instagram, un Resource Id diligenciado a mano). Ninguno de los dos existe
# todavía para la copia recién creada en la red destino: deben quedar vacíos
# para que no aparenten ser un identificador real de la red destino.


def support_chat(payload):
    """Robot de soporte 100 % local (vantia/soporte): sin IA, sin internet y sin suscripción.

    payload: {"question": "..."} responde; {"accion": "diagnosticar" | "copiar_diagnostico" | "entrada", "id": "..."}.
    """
    from vantia.soporte import chat

    accion = (payload.get("accion") or "").strip()
    if accion in {"diagnosticar", "copiar_diagnostico"}:
        with jobs_lock:
            trabajos = {k: dict(v) for k, v in jobs.items()}
        estado = public_config_status()
        if accion == "diagnosticar":
            return chat.diagnosticar(estado, trabajos)
        return {"ok": True, "texto": chat.texto_para_soporte(estado, trabajos)}
    if accion == "entrada":
        return chat.abrir_entrada(payload.get("id") or "")
    return chat.responder(payload.get("question") or "", CONFIG_DIR / "soporte_sin_respuesta.jsonl")


WEB_STATIC_DIR = BASE_DIR / "vantia" / "web" / "static"
INDEX_HTML_PATH = WEB_STATIC_DIR / "index.html"


def load_index_html() -> str:
    """Página principal (HTML). El CSS y el JS ya no viven embebidos aquí:
    están en vantia/web/static/app.css y app.js, servidos por la ruta /static/.
    """
    html_text = INDEX_HTML_PATH.read_text(encoding="utf-8")
    return seg.html_con_token(html_text)


class Handler(BaseHTTPRequestHandler):
    server_version = "Vantia"                  # sin anunciar versión de Python
    sys_version = ""

    def end_headers(self):
        for nombre, valor in seg.CABECERAS.items():
            self.send_header(nombre, valor)
        if seg.ruta_protegida(self.command, urlparse(self.path).path):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _rechazar(self, metodo, ruta, motivo):
        seg.registrar_rechazo(motivo, metodo, ruta, self.headers)
        self.send_json({"error": "Petición rechazada por seguridad. Si eres tú, recarga Vantia (F5).",
                        "codigo": seg.CODIGO_RECHAZO}, HTTPStatus.FORBIDDEN)

    def _motivo_rechazo(self, metodo, parsed):
        token_url = parse_qs(parsed.query).get("t", [""])[0]
        return seg.motivo_rechazo(self.headers, self.server.server_address[1], metodo, parsed.path, token_url)

    def send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        motivo = self._motivo_rechazo("GET", parsed)
        if motivo:
            self._rechazar("GET", parsed.path, motivo)
            return
        try:
            if parsed.path == "/":
                body = load_index_html().encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if parsed.path.startswith("/static/"):
                static_name = Path(parsed.path).name
                static_path = (WEB_STATIC_DIR / static_name).resolve()
                static_path.relative_to(WEB_STATIC_DIR)
                if not static_path.exists() or static_path.suffix.lower() not in {".css", ".js"}:
                    self.send_json({"error": "Recurso estático no disponible."}, HTTPStatus.NOT_FOUND)
                    return
                static_content_types = {".css": "text/css; charset=utf-8", ".js": "application/javascript; charset=utf-8"}
                data = static_path.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", static_content_types[static_path.suffix.lower()])
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if parsed.path.startswith("/assets/"):
                asset_name = Path(parsed.path).name
                asset_path = (BASE_DIR / "assets" / asset_name).resolve()
                asset_path.relative_to(BASE_DIR / "assets")
                if not asset_path.exists() or asset_path.suffix.lower() not in {".ico", ".png", ".jpg", ".jpeg", ".svg"}:
                    self.send_json({"error": "Asset no disponible."}, HTTPStatus.NOT_FOUND)
                    return
                content_types = {
                    ".ico": "image/x-icon",
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".svg": "image/svg+xml",
                }
                data = asset_path.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_types.get(asset_path.suffix.lower(), "application/octet-stream"))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if parsed.path == "/api/job":
                job_id = parse_qs(parsed.query).get("id", [""])[0]
                with jobs_lock:
                    job = jobs.get(job_id)
                    if not job:
                        self.send_json({"error": "Trabajo no encontrado."}, HTTPStatus.NOT_FOUND)
                        return
                    snapshot = job_snapshot(job)
                self.send_json(snapshot)
                return

            if parsed.path == "/api/results":
                self.send_json({"files": list_result_files()})
                return

            if parsed.path == "/api/config":
                self.send_json(public_config_status())
                return

            if parsed.path == "/api/plantilla_excel":
                self.send_json(_plantilla_excel())
                return

            if parsed.path == "/api/programacion":
                self.send_json(_programacion())
                return

            if parsed.path == "/api/profiles":
                self.send_json(profiles_public_list())
                return

            if parsed.path == "/api/videos":
                from vantia import videos

                self.send_json(videos.estado())
                return

            if parsed.path == "/api/cuentas":
                from vantia import cuentas

                self.send_json(cuentas.estado_cuentas())
                return

            if parsed.path == "/api/preview":
                path = parse_qs(parsed.query).get("path", [""])[0]
                self.send_json(preview_csv(path))
                return

            # --- Duplicar captura de historias (Instagram -> Facebook) ---
            if parsed.path == "/api/story_exports":
                self.send_json({"files": list_instagram_story_exports()})
                return

            if parsed.path == "/api/story_duplicates":
                path = parse_qs(parsed.query).get("path", [""])[0]
                if not path:
                    self.send_json({"error": "Falta el parámetro path (el Excel de historias a revisar)."}, status=400)
                    return
                self.send_json(get_story_duplicate_candidates(path))
                return

            if parsed.path == "/download":
                path = parse_qs(parsed.query).get("path", [""])[0]
                resolved = resolve_inside_base(path)
                if not resolved.exists() or resolved.suffix.lower() not in ALLOWED_DOWNLOAD_SUFFIXES:
                    self.send_json({"error": "Archivo no disponible."}, HTTPStatus.NOT_FOUND)
                    return
                data = resolved.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{resolved.name}"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            self.send_json({"error": "Ruta no encontrada."}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self.send_json({"error": seg.mensaje_de_error(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def leer_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))     # ya validado (0..5 MB) en motivo_rechazo
        datos = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        if not isinstance(datos, dict):
            raise ValueError("Se esperaba un objeto JSON.")
        return datos

    def do_POST(self):
        parsed = urlparse(self.path)
        motivo = self._motivo_rechazo("POST", parsed)
        if motivo:
            self._rechazar("POST", parsed.path, motivo)
            return
        accion = RUTAS_POST.get(self.path)
        if accion is None:
            self.send_json({"error": "Ruta no encontrada."}, HTTPStatus.NOT_FOUND)
            return
        try:
            self.send_json(accion(self.leer_json(), self.path))
        except (ValueError, FileNotFoundError) as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            # Solo duplicar historias distingue errores inesperados (500); el resto, 400 como siempre.
            estado = HTTPStatus.INTERNAL_SERVER_ERROR if self.path == "/api/duplicate_stories" else HTTPStatus.BAD_REQUEST
            self.send_json({"error": seg.mensaje_de_error(exc)}, estado)

    def log_message(self, format, *args):
        return


def _videos(payload, ruta):
    from vantia import videos

    if ruta == "/api/videos/abrir_carpeta":
        return videos.abrir_carpeta()
    return {"job_id": videos.iniciar_trabajo(ruta.rsplit("/", 1)[1], payload)}


def _cuentas(payload, ruta):
    from vantia import cuentas

    plataforma = payload.get("plataforma") or ""
    if ruta == "/api/cuentas/conectar":
        return cuentas.conectar(plataforma, payload.get("navegador") or "chrome")
    if ruta == "/api/cuentas/listo":
        return cuentas.marcar_listo(plataforma)
    return cuentas.desconectar(plataforma)


def _guardar_config(payload, ruta):
    save_config(payload)
    respuesta = {"ok": True, "config": public_config_status()}
    cookie_tiktok = ((payload.get("tiktok") or {}).get("cookies_raw") or "").strip()
    if cookie_tiktok:
        # TikTok guarda la sesión en un perfil de navegador: la cookie pegada se escribe ahí.
        from vantia import cuentas

        try:
            respuesta["tiktok_mensaje"] = cuentas.aplicar_cookies_manuales_tiktok(cookie_tiktok)
        except ValueError as exc:
            respuesta["tiktok_error"] = str(exc)
    return respuesta


def _guardar_cliente(payload, ruta):
    return {"ok": True, "profile": upsert_profile(payload), "profiles": profiles_public_list()["profiles"]}


def _plan_tanda(payload, ruta):
    pasos = construir_pasos(payload)
    return {"pasos": pasos, "resumen": resumen_de_pasos(pasos)}


def _detener_tanda(payload, ruta):
    with jobs_lock:
        job = jobs.get(payload.get("job_id") or "")
        if not job:
            raise ValueError("Tanda no encontrada.")
        job["stop_requested"] = True
        job["logs"].append("Se pidió detener la tanda: termina el paso en curso y no inicia los siguientes.")
    return {"ok": True}


def _abrir_carpeta_tanda(payload, ruta):
    """Abre en el Explorador la carpeta de resultados de una tanda (la que guardó la propia tanda)."""
    from vantia.tandas.ejecutor import TANDAS_DIR

    with jobs_lock:
        job = jobs.get(payload.get("job_id") or "")
        carpeta = Path(((job or {}).get("tanda") or {}).get("carpeta") or TANDAS_DIR).resolve()
    from vantia import programacion

    permitidas = [TANDAS_DIR.resolve(), Path(programacion.cargar()["carpeta"]).resolve()]
    if not any(carpeta.is_relative_to(base) for base in permitidas):
        raise ValueError("Carpeta fuera de las tandas.")
    carpeta.mkdir(parents=True, exist_ok=True)
    os.startfile(str(carpeta))  # noqa: S606 - carpeta propia de la app
    return {"ok": True}


def _iniciar_trabajo(payload, ruta):
    job_id = crear_job()
    if payload.get("mode") == "tanda":
        target = run_tanda
    else:
        target = run_posts_then_comments if payload.get("mode") == "posts_comments" else run_scraper
    threading.Thread(target=target, args=(job_id, payload), daemon=True).start()
    return {"job_id": job_id}


def _programacion(payload=None):
    """GET: estado de la programación de capturas. POST {accion: programar|cancelar|ahora|detener, ...}."""
    from vantia import programacion

    payload = payload or {}
    accion = payload.get("accion")
    if accion == "programar":
        programacion.programar(payload.get("hora") or "", bool(payload.get("diaria", True)),
                               int(payload.get("intervalo_min") or 15), payload.get("carpeta") or "")
    elif accion == "cancelar":
        programacion.cancelar()
    elif accion == "ahora":
        datos = programacion.cargar()
        programacion.iniciar_ahora({**datos, "intervalo_min": int(payload.get("intervalo_min") or datos["intervalo_min"]),
                                    "carpeta": payload.get("carpeta") or datos["carpeta"]})
    elif accion == "detener":
        estado = programacion.estado().get("en_curso") or {}
        with jobs_lock:
            job = jobs.get(estado.get("job_id") or "")
            if job:
                job["stop_requested"] = True
                job["logs"].append("Se pidió detener la programación: termina el paso en curso y no inicia lo demás.")
    return programacion.estado()


def _plantilla_excel(payload=None):
    """GET: estado de la plantilla del Excel. POST {accion: "guardar", plantilla} o {accion: "quitar"}."""
    from vantia import plantilla_excel

    accion = (payload or {}).get("accion")
    if accion == "guardar":
        plantilla_excel.guardar(payload.get("plantilla"))
    elif accion == "quitar":
        plantilla_excel.quitar()
    return {"plantilla": plantilla_excel.cargar(), "ejemplo": plantilla_excel.ejemplo(), "campos": plantilla_excel.campos_disponibles()}


def _completar_seguidores(payload, ruta):
    from vantia.jobs import run_completar_seguidores

    job_id = crear_job()
    threading.Thread(target=run_completar_seguidores, args=(job_id, payload), daemon=True).start()
    return {"job_id": job_id}


# Rutas POST: cada una recibe (cuerpo JSON, ruta) y devuelve la respuesta. Un
# ValueError/FileNotFoundError responde 400 (ver Handler.do_POST).
RUTAS_POST = {
    **{f"/api/videos/{accion}": _videos for accion in ("descargar", "procesar", "instalar", "abrir_carpeta")},
    **{f"/api/cuentas/{accion}": _cuentas for accion in ("conectar", "listo", "desconectar")},
    "/api/config": _guardar_config,
    "/api/support_chat": lambda payload, ruta: support_chat(payload),
    "/api/profiles": _guardar_cliente,
    "/api/profiles/delete": lambda payload, ruta: delete_profile(payload.get("id") or ""),
    "/api/tanda/plan": _plan_tanda,
    "/api/tanda/stop": _detener_tanda,
    "/api/tanda/abrir_carpeta": _abrir_carpeta_tanda,
    "/api/duplicate_stories": lambda payload, ruta: duplicate_instagram_stories(payload),
    "/api/run": _iniciar_trabajo,
    "/api/completar_seguidores": _completar_seguidores,
    "/api/plantilla_excel": lambda payload, ruta: _plantilla_excel(payload),
    "/api/programacion": lambda payload, ruta: _programacion(payload),
}


class ServidorLocal(ThreadingHTTPServer):
    """En Windows, SO_REUSEADDR (el valor por defecto de HTTPServer) deja que dos
    instancias abran el mismo puerto y las peticiones caen en cualquiera de
    las dos. Con uso exclusivo, la segunda pasa al siguiente puerto libre."""

    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _cargar_tiktok_del_instalador():
    from vantia import cuentas

    try:
        if cuentas.cargar_cookies_tiktok_pendientes():
            print("Cuenta de TikTok del instalador cargada.")
    except Exception as exc:
        print(f"No se pudo cargar la cuenta de TikTok del instalador: {exc}")


def crear_servidor(host="127.0.0.1"):
    """Abre el servidor HTTP en el primer puerto libre entre 8765 y 8774."""
    ensure_config_files()
    threading.Thread(target=_cargar_tiktok_del_instalador, daemon=True).start()
    from vantia import programacion

    programacion.iniciar_vigilante()          # mira el reloj para arrancar las tandas programadas
    for candidate in range(8765, 8775):
        try:
            server = ServidorLocal((host, candidate), Handler)
            return server, f"http://{host}:{candidate}"
        except OSError:
            continue
    raise RuntimeError("No hay puertos disponibles entre 8765 y 8774.")


def main():
    server, url = crear_servidor()
    print("=" * 70)
    print("Extractor visual de comentarios")
    print(f"Abriendo: {url}")
    print("Deja esta ventana abierta mientras usas la app.")
    print("=" * 70)
    try:
        webbrowser.open(url)
    except Exception:
        pass
    server.serve_forever()


if __name__ == "__main__":
    main()
