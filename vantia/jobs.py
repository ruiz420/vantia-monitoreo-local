"""Sistema de jobs: registro de scrapers, cola de trabajos en memoria y
ejecución en segundo plano.

Extraído de visual_app.py para separar la responsabilidad de "orquestar
extracciones" del servidor HTTP. El diccionario `jobs` sigue siendo el único
sistema de jobs de la app (Handler.do_POST lo usa vía `run_scraper`, y
Handler.do_GET lo expone vía `job_snapshot`/`/api/job`); el temporizador
(REQUISITO 2) y el modo Posts + Comentarios (REQUISITO 3) se construyen sobre
esta misma cola, sin crear un sistema paralelo.
"""
import asyncio
import csv
import threading
import traceback
from datetime import datetime
from pathlib import Path

from vantia.config import (
    sesion_guardada,
    COMMENTS_OUTPUT_DIR,
    EXTRACTIONS_DIR,
    FACEBOOK_SESSION_PATH,
    FROZEN,
    INSTAGRAM_SESSION_DIR,
    INSTAGRAM_SESSION_PATH,
    LINKEDIN_SESSION_DIR,
    MENTIONS_URL_OUTPUT_DIR,
    POSTS_OUTPUT_DIR,
    SCRAPERS_ROOT,
    STORIES_OUTPUT_DIR,
    TIKTOK_SESSION_DIR,
    get_profile_meta,
    normalize_platform_family,
    seguidores_de_cuenta,
    load_config,
    load_module,
    profile_input_to_username,
    profile_project_id,
    protected_terms_from_profile,
    resolve_inside_base,
    safe_int,
    timestamp,
    title_cleaning_options,
)
from vantia.exporters import create_combined_posts_comments_export, create_mention_export_xlsx
from vantia.stories.duplication import (
    apply_profile_meta_to_story_workbook,
    duplicate_story_rows_in_workbook,
)


# Cuántas veces seguidas se insiste en un post cuando ya no aparecen comentarios
# nuevos. Mientras sigan llegando comentarios se sigue bajando; esto solo corta
# antes el final de cada post (antes eran 12-14 intentos y retrasaba mucho).
INTENTOS_SIN_COMENTARIOS_NUEVOS = 4

ALLOWED_DOWNLOAD_SUFFIXES = {".csv", ".xls", ".xlsx", ".json", ".jpg", ".jpeg", ".png", ".mp4"}


SCRAPERS = {
    "youtube": {
        "label": "YouTube comentarios",
        "path": SCRAPERS_ROOT / "YouTube Scraper" / "youtube_comments_scraper.py",
        "output_dir": COMMENTS_OUTPUT_DIR / "YouTube",
    },
    "tiktok": {
        "label": "TikTok comentarios",
        "path": SCRAPERS_ROOT / "TikTok Comments Scraper" / "tiktok_comments_scraper_v2.py",
        "output_dir": COMMENTS_OUTPUT_DIR / "TikTok",
    },
    "instagram_comments": {
        "label": "Instagram comentarios",
        "path": SCRAPERS_ROOT / "Instagram Comments Scraper" / "instagram_comments_scraper_2.py",
        "output_dir": COMMENTS_OUTPUT_DIR / "Instagram",
    },
    "instagram_posts": {
        "label": "Instagram posts por perfil",
        "path": SCRAPERS_ROOT / "Instagram Posts Scraper" / "instagram_posts_scraper.py",
        "output_dir": POSTS_OUTPUT_DIR / "Instagram",
    },
    "facebook_posts": {
        "label": "Facebook posts por perfil",
        "path": SCRAPERS_ROOT / "Facebook Comments Scraper" / "facebook_posts_scraper.py",
        "output_dir": POSTS_OUTPUT_DIR / "Facebook",
    },
    "instagram_stories": {
        "label": "Instagram historias",
        "path": SCRAPERS_ROOT / "Instagram Stories Scraper" / "instagram_stories_analyzer.py",
        "output_dir": STORIES_OUTPUT_DIR / "Instagram",
    },
    "facebook_stories": {
        "label": "Facebook historias",
        "path": SCRAPERS_ROOT / "Facebook Stories Scraper" / "facebook_stories_scraper.py",
        "output_dir": STORIES_OUTPUT_DIR / "Facebook",
    },
    "facebook": {
        "label": "Facebook comentarios",
        "path": SCRAPERS_ROOT / "Facebook Comments Scraper" / "facebook_comments_scraper.py",
        "output_dir": COMMENTS_OUTPUT_DIR / "Facebook",
    },
    "web_mentions": {
        "label": "Menciones desde lista de URLs",
        "path": SCRAPERS_ROOT / "URL List Scraper" / "url_list_scraper.py",
        "output_dir": MENTIONS_URL_OUTPUT_DIR,
    },
    "linkedin": {
        "label": "LinkedIn comentarios",
        "path": SCRAPERS_ROOT / "LinkedIn Comments Scraper" / "linkedin_comments_scraper.py",
        "output_dir": COMMENTS_OUTPUT_DIR / "LinkedIn",
    },
}


# Modo "Posts + Comentarios" (REQUISITO 3): solo existe donde YA hay tanto
# captura de Posts como de Comentarios para la misma plataforma. TikTok y
# YouTube quedan fuera a propósito: solo tienen scraper de Comentarios.
POSTS_COMMENTS_PLATFORM_MAP = {
    "instagram_posts": "instagram_comments",
    "facebook_posts": "facebook",
}

# Carpeta del Excel combinado del modo Posts + Comentarios: un solo archivo
# con las filas de posts y de comentarios juntas (no dos exportaciones
# separadas en Extracciones/Posts/ y Extracciones/Comentarios/).
COMBINED_OUTPUT_DIRS = {
    "instagram_posts": EXTRACTIONS_DIR / "Posts + Comentarios" / "Instagram",
    "facebook_posts": EXTRACTIONS_DIR / "Posts + Comentarios" / "Facebook",
}


jobs = {}


jobs_lock = threading.Lock()


def crear_job(**extra) -> str:
    """Registra un trabajo nuevo en la cola (estado "queued") y devuelve su id."""
    job_id = datetime.now().strftime("%Y%m%d%H%M%S%f")
    with jobs_lock:
        jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "logs": ["Trabajo en cola..."],
            "result": "",
            "error": "",
            **extra,
        }
    return job_id


runner_lock = threading.Lock()


# ══════════════════════════════════════════════════════════════
# Temporizador de jobs (REQUISITO 2)
#
# started_at/finished_at ya vivían en el job (run_scraper los asigna). Lo
# que faltaba es que el BACKEND calcule el tiempo transcurrido/duración en
# segundos y su versión legible "HH:MM:SS", en vez de dejar que el frontend
# reste fechas por su cuenta. job_snapshot() se llama en cada GET /api/job,
# así que el número siempre se recalcula desde started_at/finished_at (que
# no se pierden al refrescar la página) — el backend es la fuente de verdad.
# ══════════════════════════════════════════════════════════════

def format_duration(total_seconds) -> str:
    total_seconds = max(0, int(total_seconds or 0))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def job_snapshot(job: dict) -> dict:
    """Copia del job con el tiempo calculado por el backend en el momento
    de la consulta. No modifica el job original (evita condiciones de
    carrera con el hilo que sigue escribiendo logs/estado)."""
    snapshot = dict(job)
    started_raw = job.get("started_at")
    finished_raw = job.get("finished_at")
    elapsed_seconds = 0
    if started_raw:
        try:
            started = datetime.fromisoformat(started_raw)
            if finished_raw:
                finished = datetime.fromisoformat(finished_raw)
                elapsed_seconds = (finished - started).total_seconds()
            else:
                elapsed_seconds = (datetime.now() - started).total_seconds()
        except ValueError:
            elapsed_seconds = 0
    snapshot["elapsed_seconds"] = round(max(0, elapsed_seconds))
    snapshot["elapsed_display"] = format_duration(elapsed_seconds)
    return snapshot


def clean_urls(raw):
    return [line.strip() for line in (raw or "").splitlines() if line.strip()]


def mensaje_de_error(exc: Exception, logs) -> str:
    """El error genérico "el scraper no generó el archivo" no dice por qué; el
    motivo real (p. ej. "Falta configurar tu API_KEY") está en los avisos ⚠ que
    el scraper imprimió. Se agrega al mensaje para que se vea sin abrir el log."""
    mensaje = str(exc)
    if "no generó el archivo" in mensaje:
        avisos = [linea.replace("⚠", "").strip() for linea in logs if "⚠" in linea]
        if avisos:
            mensaje += " Motivo: " + " ".join(avisos[:3])
    return mensaje


class JobLogger:
    def __init__(self, job):
        self.job = job

    def write(self, text):
        text = str(text)
        if not text:
            return
        with jobs_lock:
            for piece in text.replace("\r", "\n").splitlines():
                piece = piece.strip()
                if piece:
                    self.job["logs"].append(piece)

    def flush(self):
        pass


class redirect_output:
    def __init__(self, logger):
        self.logger = logger
        self.old_stdout = None
        self.old_stderr = None

    def __enter__(self):
        import sys
        self.old_stdout = sys.stdout
        self.old_stderr = sys.stderr
        sys.stdout = self.logger
        sys.stderr = self.logger

    def __exit__(self, exc_type, exc, tb):
        import sys
        sys.stdout = self.old_stdout
        sys.stderr = self.old_stderr


def run_scraper(job_id, payload):
    with jobs_lock:
        job = jobs[job_id]
        job["status"] = "running"
        job["started_at"] = datetime.now().isoformat(timespec="seconds")

    logger = JobLogger(job)

    try:
        # Los scrapers abren navegadores y algunos usan variables globales.
        # Para evitar cruces raros, ejecutamos una extracción a la vez.
        with runner_lock:
            with redirect_output(logger):
                output_file = execute_selected_scraper(payload)

        with jobs_lock:
            job["status"] = "done"
            job["finished_at"] = datetime.now().isoformat(timespec="seconds")
            job["result"] = str(output_file) if output_file else ""
            job["logs"].append("Proceso finalizado.")
    except Exception as exc:
        with jobs_lock:
            job["status"] = "error"
            job["finished_at"] = datetime.now().isoformat(timespec="seconds")
            job["error"] = mensaje_de_error(exc, job["logs"])
            job["logs"].append("Error durante la extracción:")
            job["logs"].extend(traceback.format_exc().splitlines())


def _extract_post_urls_from_export(export_path) -> list:
    """Lee el Excel/CSV de exportación estándar que ya genera la captura de
    Posts (mismo formato "Mention Data Export": cabeceras en la fila 9, datos
    desde la fila 10) y devuelve la lista de URLs de cada post encontrado,
    tomando la columna "Url" — la misma columna que ya usa el resto de la
    app. No inventa un formato nuevo: solo lee el que ya existe.
    """
    export_path = Path(export_path)
    if not export_path.exists():
        return []

    if export_path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(export_path, read_only=True, data_only=True)
        ws = wb.active
        headers = [cell.value for cell in next(ws.iter_rows(min_row=9, max_row=9))]
        try:
            url_col = headers.index("Url")
        except ValueError:
            wb.close()
            return []
        urls = []
        for row in ws.iter_rows(min_row=10, values_only=True):
            if url_col < len(row) and row[url_col]:
                urls.append(str(row[url_col]).strip())
        wb.close()
        return [url for url in urls if url]

    if export_path.suffix.lower() == ".csv":
        with export_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            return [
                (row.get("url") or row.get("Url") or "").strip()
                for row in reader
                if (row.get("url") or row.get("Url") or "").strip()
            ]

    return []


def run_posts_then_comments(job_id, payload):
    """Orquesta el modo "Posts + Comentarios" (REQUISITO 3): captura los
    posts del rango de fechas seleccionado, toma sus URLs y captura los
    comentarios únicamente de esos posts — encadenado automáticamente.

    No reimplementa scraping: llama dos veces a execute_selected_scraper(),
    la misma función que ya usan las capturas "Solo Posts" y "Solo
    Comentarios", pero con export=False para quedarse con el CSV crudo de
    cada fase en vez de que cada una genere su propio Excel. El resultado
    final es UN SOLO archivo (posts y comentarios juntos, filas "post" y
    "share" en la misma hoja) vía create_combined_posts_comments_export —
    el objetivo explícito de este modo es no dejar dos exportaciones
    separadas que el operador tenga que unir a mano.
    """
    posts_platform = payload.get("platform")
    comments_platform = POSTS_COMMENTS_PLATFORM_MAP.get(posts_platform)
    if not comments_platform:
        with jobs_lock:
            job = jobs[job_id]
            job["status"] = "error"
            job["started_at"] = datetime.now().isoformat(timespec="seconds")
            job["finished_at"] = job["started_at"]
            job["error"] = (
                "Posts + Comentarios solo está disponible para Instagram y Facebook "
                "(las únicas plataformas con captura de Posts y de Comentarios)."
            )
            job["logs"].append(job["error"])
        return

    with jobs_lock:
        job = jobs[job_id]
        job["status"] = "running"
        job["started_at"] = datetime.now().isoformat(timespec="seconds")
        job["mode"] = "posts_comments"
        job["phase"] = "posts"
        job["posts_found"] = 0
        job["posts_processed"] = 0
        job["comments_found"] = 0
        job["logs"].append("Fase 1/2: capturando posts del período seleccionado...")

    logger = JobLogger(job)

    def on_comment_progress(index, total, url, comment_count, error):
        with jobs_lock:
            job["posts_processed"] = index
            job["comments_found"] = job.get("comments_found", 0) + comment_count
            if error:
                job["logs"].append(f"  ✗ Post {index}/{total} falló al capturar comentarios: {error}")
            else:
                job["logs"].append(f"  ✓ Post {index}/{total}: {comment_count} comentarios capturados")

    try:
        with runner_lock:
            with redirect_output(logger):
                posts_csv = execute_selected_scraper(payload, export=False)
                post_urls = _extract_post_urls_from_export(posts_csv) if posts_csv else []

            with jobs_lock:
                job["posts_found"] = len(post_urls)
                job["logs"].append(f"OK Posts encontrados: {len(post_urls)}")

            comments_csv = None
            if post_urls:
                with jobs_lock:
                    job["phase"] = "comments"
                    job["logs"].append(f"Fase 2/2: capturando comentarios de {len(post_urls)} posts...")

                comments_payload = dict(payload)
                comments_payload["platform"] = comments_platform
                comments_payload["urls"] = "\n".join(post_urls)

                with redirect_output(logger):
                    comments_csv = execute_selected_scraper(
                        comments_payload, progress_callback=on_comment_progress, export=False
                    )
            else:
                with jobs_lock:
                    job["logs"].append(
                        "No se encontraron posts en el período seleccionado; se genera "
                        "igual el Excel (solo con encabezados, sin comentarios que capturar)."
                    )

        # Combinar posts + comentarios en un único Excel es trabajo local
        # (lectura/escritura de CSV, sin navegador), no hace falta
        # mantenerlo dentro de runner_lock junto con el scraping.
        with jobs_lock:
            job["phase"] = "combinando"
            job["logs"].append("Generando Excel combinado (posts + comentarios en un solo archivo)...")

        app_config = load_config()
        selected_profile, profile_meta = get_profile_meta(payload, posts_platform)
        with redirect_output(logger):
            profile_meta = con_seguidores_de_la_cuenta(payload, posts_platform, selected_profile, profile_meta, app_config)
        export_query_id = (payload.get("query_id") or profile_meta.get("query_id") or "").strip()
        export_query_name = (payload.get("query_name") or profile_meta.get("query_name") or "").strip()
        export_project_id = (payload.get("project_id") or profile_project_id(selected_profile, profile_meta)).strip()
        cleaner_options = title_cleaning_options(app_config)
        cleaner_terms = cleaner_options["protected_terms"] + protected_terms_from_profile(profile_meta, selected_profile)

        username = profile_input_to_username(payload.get("username") or profile_meta.get("username") or "") or "perfil"
        safe_name = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in username) or "perfil"
        output_dir = COMBINED_OUTPUT_DIRS[posts_platform]
        output_path = output_dir / f"posts_y_comentarios_{safe_name}_{timestamp()}.xlsx"

        with redirect_output(logger):
            combined_result = create_combined_posts_comments_export(
                posts_csv,
                comments_csv,
                posts_platform,
                comments_platform,
                output_path,
                export_query_id,
                export_query_name,
                export_project_id,
                profile_meta,
                cleaner_options["enabled"],
                cleaner_terms,
                cleaner_options["log_changes"],
            )

        with jobs_lock:
            job["status"] = "done"
            job["phase"] = "done"
            job["finished_at"] = datetime.now().isoformat(timespec="seconds")
            job["result"] = str(combined_result) if combined_result else ""
            job["logs"].append("Proceso finalizado.")
    except Exception as exc:
        with jobs_lock:
            job["status"] = "error"
            job["finished_at"] = datetime.now().isoformat(timespec="seconds")
            job["error"] = mensaje_de_error(exc, job["logs"])
            job["logs"].append("Error durante la extracción:")
            job["logs"].extend(traceback.format_exc().splitlines())


def seguidores_de_comentaristas(csv_file: Path, red: str, app_config: dict) -> dict:
    """Completa en el CSV de comentarios los seguidores de quien comenta (Instagram/Facebook), leyéndolos de su perfil
    público en un navegador SIN sesión: la cuenta de monitoreo no se usa. Nunca hace fallar la captura."""
    ajustes = app_config.get("automation") or {}
    if not ajustes.get("seguidores_comentaristas", True) or not Path(csv_file).exists():
        return {}
    try:
        from vantia import seguidores_publicos

        return seguidores_publicos.enriquecer_csv(csv_file, red, tope=safe_int(ajustes.get("tope_perfiles_seguidores"), seguidores_publicos.TOPE_PERFILES))
    except Exception as exc:
        print(f"  ⚠ No se pudieron leer los seguidores de los comentaristas ({exc}). Los comentarios se guardan igual.")
        return {}


# Capturas cuya audiencia es la de la cuenta del cliente: si no está anotada, se lee de su perfil público sin sesión.
LEER_SEGUIDORES_DE_LA_CUENTA = {"instagram_posts", "instagram_stories"}


def con_seguidores_de_la_cuenta(payload, platform: str, selected_profile, profile_meta: dict, app_config: dict) -> dict:
    """Seguidores de la cuenta capturada para la audiencia de sus posts/historias: primero los anotados en el cliente
    («Seguidores por cuenta» o la ficha de la red); si no hay (0), en Instagram se leen de su perfil público SIN sesión
    (una sola visita, recordada 7 días). Nunca hace fallar la captura."""
    profile_meta = dict(profile_meta or {})
    anotados = seguidores_de_cuenta(selected_profile, normalize_platform_family(platform), payload.get("username") or "")
    if anotados:      # lista «Seguidores por cuenta» del cliente (segundas cuentas, TikTok, YouTube...)
        return {**profile_meta, "followers": anotados}
    if safe_int(profile_meta.get("followers"), 0) or platform not in LEER_SEGUIDORES_DE_LA_CUENTA:
        return profile_meta
    if not (app_config.get("automation") or {}).get("seguidores_comentaristas", True):
        return profile_meta
    usuario = profile_input_to_username(payload.get("username") or profile_meta.get("username") or "")
    if not usuario:
        return profile_meta
    try:
        from vantia import seguidores_publicos

        valor = seguidores_publicos.seguidores_de_perfil("instagram", usuario, log=lambda *_: None)
    except Exception as exc:
        print(f"  (no se pudieron leer los seguidores de @{usuario}: {exc})")
        return profile_meta
    if valor:
        print(f"  Seguidores de @{usuario} leídos de su perfil público (sin sesión): {valor:,}".replace(",", "."))
        return {**profile_meta, "followers": valor}
    print(f"  @{usuario} no muestra sus seguidores sin sesión: la audiencia de sus posts queda en 0. Anótalos en el cliente.")
    return profile_meta


def run_completar_seguidores(job_id, payload):
    """Botón «Completar seguidores» de Resultados: lee los seguidores que faltan de un Excel de comentarios ya descargado
    (todas las cuentas, sin tope) y deja una copia «… - seguidores completos.xlsx». Espera su turno detrás de cualquier
    captura (runner_lock): nunca corre a la vez que la cuenta de monitoreo está trabajando."""
    with jobs_lock:
        job = jobs[job_id]
        job["status"] = "running"
        job["started_at"] = datetime.now().isoformat(timespec="seconds")
    logger = JobLogger(job)
    try:
        ruta = resolve_inside_base(payload.get("path") or "")
        if ruta.suffix.lower() != ".xlsx" or not ruta.exists():
            raise ValueError("Elige un Excel (.xlsx) de comentarios de la lista de resultados.")
        with runner_lock:
            with redirect_output(logger):
                from vantia import seguidores_publicos

                salida = seguidores_publicos.completar_excel(ruta, log=print, tope=0)
        with jobs_lock:
            job["status"] = "done"
            job["finished_at"] = datetime.now().isoformat(timespec="seconds")
            job["result"] = str(salida)
            job["logs"].append("Proceso finalizado.")
    except Exception as exc:
        with jobs_lock:
            job["status"] = "error"
            job["finished_at"] = datetime.now().isoformat(timespec="seconds")
            job["error"] = mensaje_de_error(exc, job["logs"])
            job["logs"].append("Error al completar los seguidores:")
            job["logs"].extend(traceback.format_exc().splitlines())


def _sin_posts_en_el_rango(export: bool):
    """El scraper de posts no escribe CSV cuando no encuentra publicaciones. En el
    modo Posts + Comentarios eso es un resultado válido (se genera el Excel solo
    con encabezados); en una captura de solo posts se explica con claridad."""
    if not export:
        return None
    raise RuntimeError(
        "No se encontraron publicaciones en el rango de fechas seleccionado. Si esperabas "
        "resultados, revisa las fechas y que la sesión / los tokens estén vigentes "
        "(Configuración → Cuentas conectadas → Reconectar Instagram)."
    )


def execute_selected_scraper(payload, progress_callback=None, export=True):
    """Ejecuta el scraper de `payload["platform"]` sin cambios en su lógica.

    `progress_callback`, si se pasa, solo se conecta en los scrapers de
    comentarios (Instagram y Facebook) a través de su propio hook
    `PROGRESS_CALLBACK` (ver SCRAPPERS/.../instagram_comments_scraper_2.py y
    facebook_comments_scraper.py). Se usa para el modo Posts + Comentarios
    (run_posts_then_comments) y no cambia el comportamiento cuando es None,
    que sigue siendo el caso normal (run_scraper no lo pasa).

    `export=False` hace que se devuelva el CSV crudo del scraper (validando
    igual que exista) en vez de generar su propio Excel Mention Export.
    Lo usa run_posts_then_comments para combinar el CSV de posts y el de
    comentarios en un único Excel al final, en vez de que cada fase genere
    su propia exportación por separado.
    """
    platform = payload.get("platform")
    urls = clean_urls(payload.get("urls", ""))
    app_config = load_config()
    config = SCRAPERS.get(platform)
    if not config:
        raise ValueError("Selecciona una plataforma válida.")

    script_path = config["path"]
    if not FROZEN and not script_path.exists():
        raise FileNotFoundError(f"No encontré el script: {script_path}")

    output_dir = config["output_dir"]
    output_dir.mkdir(parents=True, exist_ok=True)

    if platform in {"youtube", "tiktok", "instagram_comments", "facebook", "web_mentions", "linkedin"} and not urls:
        raise ValueError("Pega al menos una URL para extraer.")

    module = load_module(f"scraper_{platform}_{timestamp()}", script_path)
    selected_profile, profile_meta = get_profile_meta(payload, platform)
    # Consulta propia de la cuenta (ej. Banco del Oeste: una por cada cuenta de Instagram/Facebook).
    cuenta = profile_input_to_username(payload.get("username") or "").lower()
    propia = ((profile_meta or {}).get("consultas") or {}).get(cuenta)
    if propia and propia.get("query_id"):
        profile_meta = {**profile_meta, "query_id": propia["query_id"], "query_name": propia.get("query_name") or profile_meta.get("query_name", "")}
    profile_meta = con_seguidores_de_la_cuenta(payload, platform, selected_profile, profile_meta, app_config)
    export_query_id = (payload.get("query_id") or profile_meta.get("query_id") or "").strip()
    export_query_name = (payload.get("query_name") or profile_meta.get("query_name") or "").strip()
    export_project_id = (payload.get("project_id") or profile_project_id(selected_profile, profile_meta)).strip()
    cleaner_options = title_cleaning_options(app_config)
    cleaner_terms = cleaner_options["protected_terms"] + protected_terms_from_profile(profile_meta, selected_profile)

    def export_xlsx(csv_file: Path, current_platform: str, entry_type: str):
        if not csv_file.exists():
            raise RuntimeError(
                f"El scraper no generó el archivo de salida esperado ({csv_file.name}). "
                "Revisa los mensajes anteriores en el log: normalmente indican la causa "
                "(sesión no configurada, tokens vencidos, etc.)."
            )
        if not export:
            return csv_file
        return create_mention_export_xlsx(
            csv_file,
            current_platform,
            entry_type,
            export_query_id,
            export_query_name,
            export_project_id,
            profile_meta,
            cleaner_options["enabled"],
            cleaner_terms,
            cleaner_options["log_changes"],
        )

    if platform == "youtube":
        if app_config.get("youtube_api_key"):
            module.API_KEY = app_config["youtube_api_key"]
        module.VIDEOS_A_EXTRAER = urls
        module.ORDEN = payload.get("order") or "time"
        module.INCLUIR_RESPUESTAS = bool(payload.get("include_replies", True))
        module.MAX_COMENTARIOS_POR_VIDEO = safe_int(payload.get("max_comments"), None)
        module.ARCHIVO_SALIDA = str(output_dir / f"comentarios_youtube_{timestamp()}.csv")
        module.main()
        return export_xlsx(Path(module.ARCHIVO_SALIDA), platform, "share")

    if platform == "web_mentions":
        module.URLS = urls
        module.YOUTUBE_API_KEY = app_config.get("youtube_api_key", "") or ""
        module.ARCHIVO_SALIDA = str(output_dir / f"menciones_web_{timestamp()}.csv")
        module.main()
        return export_xlsx(Path(module.ARCHIVO_SALIDA), platform, "mention")

    if platform == "tiktok":
        module.VIDEOS_A_EXTRAER = urls
        module.CARPETA_SESION = TIKTOK_SESSION_DIR
        module.HEADLESS = bool((app_config.get("automation") or {}).get("headless", False))
        module.USE_DOM_FALLBACK = False
        module.USAR_PAGINACION_API = True
        module.TIEMPO_MAX_POR_VIDEO = safe_int(payload.get("timeout_seconds"), 180)
        module.MAX_INTENTOS_SCROLL = safe_int(
            payload.get("scroll_attempts"),
            safe_int((app_config.get("automation") or {}).get("extra_scroll_attempts"), 60),
        )
        module.MAX_INTENTOS_SIN_NUEVOS = INTENTOS_SIN_COMENTARIOS_NUEVOS
        module.INTENTOS_EXTRA_SI_FALTAN = 0
        module.INTENTAR_CARGAR_RESPUESTAS = bool(payload.get("include_replies", True))
        module.ARCHIVO_SALIDA = str(output_dir / f"comentarios_tiktok_{timestamp()}.csv")
        asyncio.run(module.main())
        # El scraper lee seguidores con un tope de ~2 min: los que quedaron «No disponible» se completan sin sesión.
        seguidores_de_comentaristas(Path(module.ARCHIVO_SALIDA), "tiktok", app_config)
        return export_xlsx(Path(module.ARCHIVO_SALIDA), platform, "share")

    if platform == "instagram_comments":
        session_dir = INSTAGRAM_SESSION_DIR
        if not sesion_guardada(session_dir / "state.json"):
            raise RuntimeError(
                "No hay sesión de Instagram guardada. Ve a Configuración y pulsa "
                "«Conectar» en Instagram."
            )
        module.CARPETA_SESION = session_dir
        module.POSTS_A_EXTRAER = urls
        module.HEADLESS = bool((app_config.get("automation") or {}).get("headless", False))
        module.USE_DOM_FALLBACK = False
        module.USAR_API_COMENTARIOS = True
        module.INCLUIR_RESPUESTAS = bool(payload.get("include_replies", True))
        module.TIEMPO_MAX_POR_POST = safe_int(payload.get("timeout_seconds"), 90)
        module.MAX_INTENTOS_SIN_NUEVOS = safe_int(payload.get("max_without_new"), INTENTOS_SIN_COMENTARIOS_NUEVOS)
        module.MAX_INTENTOS_SCROLL = safe_int(
            payload.get("scroll_attempts"),
            safe_int((app_config.get("automation") or {}).get("extra_scroll_attempts"), 80),
        )
        module.MAX_COMENTARIOS_POR_POST = safe_int(payload.get("max_comments"), None) or None
        module.ARCHIVO_SALIDA = str(output_dir / f"comentarios_instagram_{timestamp()}.csv")
        if progress_callback is not None:
            module.PROGRESS_CALLBACK = progress_callback
        asyncio.run(module.main())
        seguidores_de_comentaristas(Path(module.ARCHIVO_SALIDA), "instagram", app_config)
        return export_xlsx(Path(module.ARCHIVO_SALIDA), platform, "share")

    if platform == "facebook":
        fb_config = app_config.get("facebook", {}) or {}
        if fb_config.get("cookies_raw"):
            module.COOKIES_RAW = fb_config["cookies_raw"]
        if fb_config.get("fb_dtsg"):
            module.FB_DTSG = fb_config["fb_dtsg"]
        if fb_config.get("lsd"):
            module.LSD = fb_config["lsd"]
        if fb_config.get("c_user"):
            module.C_USER = fb_config["c_user"]
        if fb_config.get("xs"):
            module.XS = fb_config["xs"]
        module.BROWSER_ENGINE = fb_config.get("browser_engine", "chrome") or "chrome"
        module.SESSION_PATH = FACEBOOK_SESSION_PATH
        module.PUBLICACIONES_A_EXTRAER = urls
        module.HEADLESS = bool((app_config.get("automation") or {}).get("headless", False))
        module.INCLUIR_RESPUESTAS = bool(payload.get("include_replies", True))
        module.TIEMPO_MAX_POR_POST = safe_int(payload.get("timeout_seconds"), 90)
        module.MAX_INTENTOS_SCROLL = safe_int(
            payload.get("scroll_attempts"),
            safe_int((app_config.get("automation") or {}).get("extra_scroll_attempts"), 60),
        )
        module.MAX_INTENTOS_SIN_NUEVOS = INTENTOS_SIN_COMENTARIOS_NUEVOS
        module.ARCHIVO_SALIDA = str(output_dir / f"comentarios_fb_{timestamp()}.csv")
        if progress_callback is not None:
            module.PROGRESS_CALLBACK = progress_callback
        asyncio.run(module.main())
        seguidores_de_comentaristas(Path(module.ARCHIVO_SALIDA), "facebook", app_config)
        return export_xlsx(Path(module.ARCHIVO_SALIDA), platform, "share")

    if platform == "linkedin":
        session_dir = LINKEDIN_SESSION_DIR
        li_config = app_config.get("linkedin", {}) or {}
        li_at = (li_config.get("li_at") or "").strip()
        if not li_at and not sesion_guardada(session_dir / "state.json"):
            raise RuntimeError(
                "No hay sesión de LinkedIn guardada ni cookie li_at configurada. "
                "Ve a Configuración y pulsa «Conectar» en LinkedIn, "
                "o pega la cookie li_at en Modo manual (usa una cuenta "
                "secundaria, no tu cuenta personal)."
            )
        module.CARPETA_SESION = session_dir
        module.LI_AT_COOKIE = li_at
        module.POSTS_A_EXTRAER = urls
        module.HEADLESS = bool((app_config.get("automation") or {}).get("headless", False))
        module.INCLUIR_RESPUESTAS = bool(payload.get("include_replies", True))
        if safe_int(payload.get("max_profiles"), 0):       # sin este dato queda el tope por defecto del scraper
            module.MAX_PERFILES_SEGUIDORES = safe_int(payload.get("max_profiles"), 0)
        module.APIFY_TOKEN = ((app_config.get("apify") or {}).get("token") or "").strip()
        module.TIEMPO_MAX_POR_POST = safe_int(payload.get("timeout_seconds"), 120)
        module.MAX_INTENTOS_SCROLL = safe_int(
            payload.get("scroll_attempts"),
            safe_int((app_config.get("automation") or {}).get("extra_scroll_attempts"), 60),
        )
        module.ARCHIVO_SALIDA = str(output_dir / f"comentarios_linkedin_{timestamp()}.csv")
        if progress_callback is not None:
            module.PROGRESS_CALLBACK = progress_callback
        asyncio.run(module.main())
        return export_xlsx(Path(module.ARCHIVO_SALIDA), platform, "share")

    if platform == "instagram_posts":
        ig_config = app_config.get("instagram_posts", {}) or {}
        if ig_config.get("cookies_raw"):
            module.COOKIES_RAW = ig_config["cookies_raw"]
        if ig_config.get("fb_dtsg"):
            module.FB_DTSG = ig_config["fb_dtsg"]
        if ig_config.get("lsd"):
            module.LSD = ig_config["lsd"]
        if ig_config.get("csrftoken"):
            module.CSRFTOKEN = ig_config["csrftoken"]
        username = (payload.get("username") or profile_meta.get("username") or "").strip().lstrip("@")
        if not username:
            raise ValueError("Escribe el usuario de Instagram sin @.")
        module.USERNAME = username
        module.FECHA_INICIO = payload.get("start_date") or "2026-01-01"
        module.FECHA_FIN = payload.get("end_date") or datetime.now().strftime("%Y-%m-%d")
        module.TIPO_CONTENIDO = payload.get("content_type") or "ambos"
        module.ARCHIVO_SALIDA = str(output_dir / f"posts_instagram_{username}_{timestamp()}.csv")
        module.main()
        if not Path(module.ARCHIVO_SALIDA).exists():
            return _sin_posts_en_el_rango(export)
        return export_xlsx(Path(module.ARCHIVO_SALIDA), platform, "post")

    if platform == "facebook_posts":
        fb_config = app_config.get("facebook", {}) or {}
        if fb_config.get("cookies_raw"):
            module.COOKIES_RAW = fb_config["cookies_raw"]
        if fb_config.get("c_user"):
            module.C_USER = fb_config["c_user"]
        if fb_config.get("xs"):
            module.XS = fb_config["xs"]
        profile = (payload.get("username") or profile_meta.get("username") or "").strip()
        if not profile:
            raise ValueError("Escribe la URL o usuario de Facebook.")
        module.PROFILE = profile
        module.FECHA_INICIO = payload.get("start_date") or "2026-01-01"
        module.FECHA_FIN = payload.get("end_date") or datetime.now().strftime("%Y-%m-%d")
        module.TIPO_CONTENIDO = payload.get("content_type") or "ambos"
        module.BROWSER_ENGINE = fb_config.get("browser_engine", "chrome") or "chrome"
        module.SESSION_PATH = FACEBOOK_SESSION_PATH
        module.HEADLESS = bool((app_config.get("automation") or {}).get("headless", False))
        module.MAX_SCROLLS = safe_int(
            payload.get("scroll_attempts"),
            safe_int((app_config.get("automation") or {}).get("extra_scroll_attempts"), 60),
        )
        safe_name = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in profile.strip().rstrip("/").split("/")[-1] or "facebook")
        module.ARCHIVO_SALIDA = str(output_dir / f"posts_facebook_{safe_name}_{timestamp()}.csv")
        asyncio.run(module.main())
        if not Path(module.ARCHIVO_SALIDA).exists():
            return _sin_posts_en_el_rango(export)
        return export_xlsx(Path(module.ARCHIVO_SALIDA), platform, "post")

    if platform == "instagram_stories":
        username = profile_input_to_username(payload.get("username") or profile_meta.get("username") or "")
        if not username:
            raise ValueError("Escribe el usuario de Instagram sin @.")
        session_path = INSTAGRAM_SESSION_PATH
        if not sesion_guardada(session_path):
            raise RuntimeError("No hay sesión de Instagram guardada. Ve a Configuración y pulsa «Conectar» en Instagram.")
        module.SESSION_PATH = session_path
        module.OUTPUT_ROOT = config["output_dir"]
        module.USUARIOS_A_EXTRAER = [username]
        module.YA_CAPTURADA = payload.get("ya_capturada")  # solo tandas (función, no viene de la web)
        stories_config = app_config.get("instagram_stories", {}) or {}
        module.WHISPER_MODEL = stories_config.get("whisper_model", "medium") or "medium"
        module.TITLE_CLEANING_ENABLED = cleaner_options["enabled"]
        module.TITLE_CLEANING_PROTECTED_TERMS = cleaner_terms
        module.TITLE_CLEANING_LOG_CHANGES = cleaner_options["log_changes"]
        if export_query_id:
            module.EXPORT_QUERY_ID = export_query_id
        if export_query_name:
            module.EXPORT_QUERY_NAME = export_query_name
        if export_project_id:
            module.EXPORT_PROJECT_ID = export_project_id
        asyncio.run(module.main())
        carpetas = sorted(config["output_dir"].glob(f"{username}_*"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not carpetas:
            return None
        xlsx_result = carpetas[0] / "resultados.xlsx"
        result = xlsx_result if xlsx_result.exists() else carpetas[0] / "resultados.csv"
        if xlsx_result.exists() and profile_meta:
            apply_profile_meta_to_story_workbook(
                str(xlsx_result),
                "instagram",
                profile_meta,
                export_query_id,
                export_query_name,
                export_project_id,
                selected_profile,
            )
        if payload.get("duplicate_stories") and xlsx_result.exists():
            duplicate_info = duplicate_story_rows_in_workbook(
                str(xlsx_result),
                source_platform="instagram",
                target_platform="facebook",
                profile_id=(selected_profile or {}).get("id", ""),
                target_username=payload.get("duplicate_target_username") or "",
            )
            print(f"OK Duplicación Instagram -> Facebook: {duplicate_info['message']}")
        return result

    if platform == "facebook_stories":
        username = profile_input_to_username(payload.get("username") or profile_meta.get("username") or "")
        if not username:
            raise ValueError("Escribe el usuario o página de Facebook sin @.")
        fb_config = app_config.get("facebook", {}) or {}
        if fb_config.get("cookies_raw"):
            module.COOKIES_RAW = fb_config["cookies_raw"]
        if fb_config.get("c_user"):
            module.C_USER = fb_config["c_user"]
        if fb_config.get("xs"):
            module.XS = fb_config["xs"]
        module.SESSION_PATH = FACEBOOK_SESSION_PATH
        stories_config = app_config.get("instagram_stories", {}) or {}
        module.WHISPER_MODEL = stories_config.get("whisper_model", "medium") or "medium"
        module.TITLE_CLEANING_ENABLED = cleaner_options["enabled"]
        module.TITLE_CLEANING_PROTECTED_TERMS = cleaner_terms
        module.TITLE_CLEANING_LOG_CHANGES = cleaner_options["log_changes"]
        if export_query_id:
            module.EXPORT_QUERY_ID = export_query_id
        if export_query_name:
            module.EXPORT_QUERY_NAME = export_query_name
        if export_project_id:
            module.EXPORT_PROJECT_ID = export_project_id
        module.HEADLESS = bool((app_config.get("automation") or {}).get("headless", False))
        module.OUTPUT_ROOT = config["output_dir"]
        module.USUARIOS_A_EXTRAER = [username]
        asyncio.run(module.main())
        carpetas = sorted(config["output_dir"].glob(f"{username}_*"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not carpetas:
            return None
        xlsx_result = carpetas[0] / "resultados.xlsx"
        result = xlsx_result if xlsx_result.exists() else carpetas[0] / "resultados.csv"
        if xlsx_result.exists() and profile_meta:
            apply_profile_meta_to_story_workbook(
                str(xlsx_result),
                "facebook",
                profile_meta,
                export_query_id,
                export_query_name,
                export_project_id,
                selected_profile,
            )
        if payload.get("duplicate_stories") and xlsx_result.exists():
            duplicate_info = duplicate_story_rows_in_workbook(
                str(xlsx_result),
                source_platform="facebook",
                target_platform="instagram",
                profile_id=(selected_profile or {}).get("id", ""),
                target_username=payload.get("duplicate_target_username") or "",
            )
            print(f"OK Duplicación Facebook -> Instagram: {duplicate_info['message']}")
        return result

    raise ValueError("Plataforma no implementada.")


def list_result_files():
    files = []
    search_roots = [
        COMMENTS_OUTPUT_DIR,
        POSTS_OUTPUT_DIR,
        STORIES_OUTPUT_DIR,
        MENTIONS_URL_OUTPUT_DIR,
        # Raíces antiguas: se mantienen solo por compatibilidad si una copia
        # vieja todavía conserva resultados fuera de Extracciones/.
        SCRAPERS_ROOT / "YouTube Scraper",
        SCRAPERS_ROOT / "TikTok Comments Scraper",
        SCRAPERS_ROOT / "Facebook Comments Scraper",
        SCRAPERS_ROOT / "Facebook Stories Scraper",
        SCRAPERS_ROOT / "Instagram Comments Scraper",
        SCRAPERS_ROOT / "Instagram Posts Scraper",
        SCRAPERS_ROOT / "Instagram Stories Scraper",
    ]
    for root in search_roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.is_file() and path.suffix.lower() in ALLOWED_DOWNLOAD_SUFFIXES:
                try:
                    relative_parts = path.relative_to(root).parts
                    if any(part.startswith("_") for part in relative_parts[:-1]):
                        continue
                    row_count = ""
                    if path.suffix.lower() == ".csv":
                        with path.open("r", encoding="utf-8-sig", newline="") as f:
                            row_count = max(sum(1 for _ in f) - 1, 0)
                    files.append({
                        "name": path.name,
                        "platform": str(path.parent.relative_to(EXTRACTIONS_DIR.parent)) if path.is_relative_to(EXTRACTIONS_DIR.parent) else root.name,
                        "path": str(path),
                        "size_kb": round(path.stat().st_size / 1024, 1),
                        "modified": datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                        "rows": row_count,
                    })
                except OSError:
                    continue
    files.sort(key=lambda item: item["modified"], reverse=True)
    return files


def preview_csv(path, limit=20):
    resolved = resolve_inside_base(path)
    if resolved.suffix.lower() != ".csv":
        return {"columns": [], "rows": []}
    with resolved.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = []
        for index, row in enumerate(reader):
            if index >= limit:
                break
            rows.append(row)
        return {"columns": reader.fieldnames or [], "rows": rows}
