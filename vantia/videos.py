"""Módulo Videos: descargar (yt-dlp), dividir en partes y comprimir a un tamaño máximo.

- yt-dlp no viaja en el instalador: se descarga la primera vez desde su página
  oficial a %APPDATA%\\Vantia\\bin (o Configuracion/../bin en desarrollo) y se
  puede actualizar desde la app, porque YouTube cambia seguido y yt-dlp también.
- FFmpeg es el que ya trae la app (en el PATH al arrancar).
- Uso bajo responsabilidad de quien descarga: solo contenido propio, con licencia
  libre o con permiso del autor, según los términos de YouTube.

Todo corre en un trabajo de la cola de vantia.jobs, con su log y progreso.
"""
import os
import re
import shutil
import subprocess
import threading
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from vantia.config import DATA_DIR, EXTRACTIONS_DIR

VIDEOS_DIR = EXTRACTIONS_DIR / "Videos"
BIN_DIR = DATA_DIR / "bin"
YTDLP_PATH = BIN_DIR / "yt-dlp.exe"
YTDLP_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"
ALTURAS = (1080, 720, 480)
EXTENSIONES_VIDEO = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}
EXTENSIONES_AUDIO = {".mp3", ".m4a", ".aac", ".wav", ".opus", ".ogg"}
AUDIO_KBPS = 128
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ------------------------------------------------------------------ util ---

def _log(job: dict, texto: str) -> None:
    from vantia.jobs import jobs_lock

    with jobs_lock:
        job["logs"].append(texto)


def _correr(cmd: List[str], job: Optional[dict] = None, patron_progreso=None) -> subprocess.CompletedProcess:
    """Ejecuta un comando; si hay patrón, va mostrando las líneas de progreso en el job."""
    salida = []
    ultimo = ""
    # "with" cierra la salida del proceso al terminar (antes quedaba abierta en cada corrida).
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace", creationflags=SIN_VENTANA,
    ) as proceso:
        for linea in proceso.stdout:
            linea = linea.rstrip()
            salida.append(linea)
            if job is not None and patron_progreso and patron_progreso.search(linea):
                texto = patron_progreso.search(linea).group(0)
                if texto != ultimo:
                    ultimo = texto
                    _log(job, f"  {texto}")
    return subprocess.CompletedProcess(cmd, proceso.returncode, "\n".join(salida), "")


def _nombre_seguro(texto: str) -> str:
    limpio = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", texto or "")
    limpio = re.sub(r"\s+", " ", limpio).strip(" .")
    return limpio[:120] or "video"


def duraciones(ruta: Path) -> Dict[str, float]:
    """Duración real de la imagen y del audio (pueden no coincidir en descargas
    de transmisiones en vivo: hoy un noticiero traía 6 min de imagen y 62 de audio)."""
    def una(selector, total):
        # Se lee desde 30 s antes del final declarado; si la pista termina antes,
        # ffprobe cae en sus últimos paquetes y el máximo es su final real.
        try:
            salida = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", selector, "-show_entries", "packet=pts_time",
                 "-read_intervals", f"{max(total - 30, 0):.0f}%", "-of", "csv=p=0", str(ruta)],
                capture_output=True, text=True, timeout=120, creationflags=SIN_VENTANA,
            )
            valores = [float(x) for x in salida.stdout.split() if x.replace(".", "", 1).isdigit()]
            return max(valores) if valores else 0.0
        except (OSError, ValueError, subprocess.SubprocessError):
            return 0.0

    def formato():
        try:
            salida = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(ruta)],
                capture_output=True, text=True, timeout=60, creationflags=SIN_VENTANA,
            )
            return float(salida.stdout.strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            return 0.0

    total = formato()
    return {"video": una("v:0", total), "audio": una("a:0", total), "total": total}


# ---------------------------------------------------------------- estado ---

def estado() -> Dict:
    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    archivos = []
    for ruta in sorted(VIDEOS_DIR.rglob("*"), key=lambda p: p.stat().st_mtime, reverse=True):
        if ruta.is_file() and ruta.suffix.lower() in EXTENSIONES_VIDEO | EXTENSIONES_AUDIO and ".parcial" not in ruta.name:
            archivos.append({
                "nombre": ruta.name,
                "ruta": str(ruta),
                "carpeta": str(ruta.parent.relative_to(VIDEOS_DIR)) if ruta.parent != VIDEOS_DIR else "",
                "mb": round(ruta.stat().st_size / 1024 / 1024, 1),
                "fecha": datetime.fromtimestamp(ruta.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
    return {
        "ytdlp_instalado": YTDLP_PATH.exists(),
        "ffmpeg": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
        "carpeta": str(VIDEOS_DIR),
        "archivos": archivos[:60],
    }


def abrir_carpeta() -> Dict:
    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    os.startfile(str(VIDEOS_DIR))  # noqa: S606 - carpeta propia de la app
    return {"ok": True}


# ----------------------------------------------------------------- yt-dlp ---

def _descargar_archivo(url: str, destino: Path) -> None:
    temporal = destino.with_suffix(".descargando")
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, temporal.open("wb") as f:
            shutil.copyfileobj(resp, f)
    except Exception as exc:
        if "CERTIFICATE" not in str(exc).upper():
            raise
        import truststore  # redes con inspección HTTPS: certificados del sistema

        truststore.inject_into_ssl()
        with urllib.request.urlopen(url, timeout=60) as resp, temporal.open("wb") as f:
            shutil.copyfileobj(resp, f)
    temporal.replace(destino)


def instalar_ytdlp(job: dict) -> str:
    """Primera vez: descarga yt-dlp.exe; si ya está, lo actualiza (yt-dlp -U)."""
    if YTDLP_PATH.exists():
        _log(job, "Actualizando yt-dlp...")
        resultado = _correr([str(YTDLP_PATH), "-U"])
        _log(job, resultado.stdout.strip().splitlines()[-1] if resultado.stdout.strip() else "yt-dlp revisado.")
    else:
        _log(job, "Descargando yt-dlp desde su página oficial (github.com/yt-dlp)...")
        _descargar_archivo(YTDLP_URL, YTDLP_PATH)
        _log(job, f"yt-dlp instalado en {YTDLP_PATH}")
    return str(YTDLP_PATH)


PROGRESO_YTDLP = re.compile(r"\d{1,3}(?:\.\d)?% of\s+~?\s*[\d.]+\w+")
DENO_PATH = BIN_DIR / "deno.exe"
DENO_URL = "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip"


def _motor_javascript(job: dict) -> List[str]:
    """YouTube exige un motor de JavaScript para entregar los formatos normales; sin
    él, yt-dlp solo ve versiones de transmisión (m3u8) que salen cortadas o
    incompletas. Se usa Node si está instalado; si no, Deno (se descarga una vez)."""
    node = shutil.which("node")
    if node:
        return ["--js-runtimes", f"node:{node}"]
    if not DENO_PATH.exists():
        import zipfile

        _log(job, "Descargando Deno (motor de JavaScript que YouTube exige; solo la primera vez)...")
        comprimido = BIN_DIR / "deno.zip"
        _descargar_archivo(DENO_URL, comprimido)
        with zipfile.ZipFile(comprimido) as zf:
            zf.extract("deno.exe", BIN_DIR)
        comprimido.unlink(missing_ok=True)
    return ["--js-runtimes", f"deno:{DENO_PATH}"]


def descargar(job: dict, url: str, tipo: str = "video", altura: int = 720) -> str:
    url = (url or "").strip()
    if not re.match(r"^https?://", url):
        raise ValueError("Pega un enlace válido (https://...).")
    if not YTDLP_PATH.exists():
        instalar_ytdlp(job)
    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    antes = {p for p in VIDEOS_DIR.iterdir() if p.is_file()}
    args = [str(YTDLP_PATH), "--no-playlist", "--no-warnings", "--newline", "--no-overwrites",
            "-P", str(VIDEOS_DIR), "-o", "%(title).120B [%(id)s].%(ext)s"]
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        args += ["--ffmpeg-location", str(Path(ffmpeg).parent)]
    args += _motor_javascript(job)
    h = altura if altura in ALTURAS else 720
    if tipo == "audio":
        args += ["-f", "ba[protocol^=http]/bestaudio/best", "-x", "--audio-format", "mp3", "--audio-quality", "4"]
    else:
        # Primero los formatos normales (https); los de transmisión (m3u8) solo si no hay otros.
        args += ["-f", (f"bv*[height<={h}][ext=mp4][protocol^=http]+ba[ext=m4a][protocol^=http]/"
                        f"bv*[height<={h}][protocol^=http]+ba[protocol^=http]/"
                        f"bv*[height<={h}]+ba/b[height<={h}]/b"),
                 "--merge-output-format", "mp4"]
    args.append(url)
    _log(job, f"Descargando ({'solo audio MP3' if tipo == 'audio' else f'video {h}p'})...")
    resultado = _correr(args, job, PROGRESO_YTDLP)
    nuevos = [p for p in VIDEOS_DIR.iterdir() if p.is_file() and p not in antes and p.suffix.lower() in EXTENSIONES_VIDEO | EXTENSIONES_AUDIO]
    if resultado.returncode != 0 or not nuevos:
        ultimas = "\n".join(l for l in resultado.stdout.splitlines() if "ERROR" in l)[-600:]
        raise RuntimeError(f"yt-dlp no pudo descargar el enlace. {ultimas or 'Revisa el enlace o actualiza yt-dlp.'}")
    archivo = max(nuevos, key=lambda p: p.stat().st_mtime)
    _log(job, f"Descargado: {archivo.name} ({archivo.stat().st_size / 1024 / 1024:.1f} MB)")
    d = duraciones(archivo)
    if tipo != "audio" and d["video"] and d["audio"] and d["video"] + 5 < d["audio"]:
        _log(job, f"⚠ El video trae {d['video'] / 60:.1f} min de imagen y {d['audio'] / 60:.1f} min de audio "
                  "(pasa con transmisiones en vivo). Al dividirlo se completa con negro para no perder audio.")
    return str(archivo)


# ------------------------------------------------------ dividir/comprimir ---

PROGRESO_FFMPEG = re.compile(r"time=\d\d:\d\d:\d\d")


def _codificar_parte(origen: Path, destino: Path, inicio: float, duracion: float, video_hasta: float,
                     tiene_video: bool, tamano_mb: Optional[float], altura: Optional[int], job: dict) -> None:
    """Codifica un tramo [inicio, inicio+duracion). Si la imagen termina antes que el
    audio, el resto se completa con negro. Con tamano_mb se ajusta el bitrate para
    quedar por debajo (se reintenta más bajo si se pasa)."""
    alto = altura or 720
    escala = f"scale=-2:'min({alto},ih)'"
    # El archivo se abre dos veces: entrada 0 para la imagen y entrada 1 para el
    # audio. En grabaciones de transmisiones en vivo la imagen puede terminar
    # antes; leyendo ambas pistas juntas FFmpeg perdía el audio desde ese punto.
    entradas = ["-ss", f"{inicio:.3f}", "-i", str(origen), "-ss", f"{inicio:.3f}", "-i", str(origen)]
    if tiene_video and video_hasta >= inicio + duracion - 0.5:
        filtros = ["-filter_complex", f"[0:v:0]{escala},format=yuv420p[v]"]
    else:
        # Fondo negro del largo del tramo y, encima, la imagen que haya.
        entradas += ["-f", "lavfi", "-i", f"color=c=black:s={int(alto * 16 / 9) // 2 * 2}x{alto}:r=30:d={duracion:.3f}"]
        if tiene_video and video_hasta > inicio:
            filtro = f"[0:v:0]{escala}[img];[2:v][img]overlay=(W-w)/2:(H-h)/2:eof_action=pass,format=yuv420p[v]"
        else:
            filtro = "[2:v]format=yuv420p[v]"
        filtros = ["-filter_complex", filtro]
    mapas = ["-map", "[v]", "-map", "1:a:0?"]
    factor = 0.92
    for _ in range(4):
        if tamano_mb:
            total_kbps = tamano_mb * 1024 * 1024 * 8 / 1000 / max(duracion, 1) * factor
            v_kbps = max(int(total_kbps - AUDIO_KBPS), 100)
            calidad = ["-b:v", f"{v_kbps}k", "-maxrate", f"{int(v_kbps * 1.25)}k", "-bufsize", f"{v_kbps * 2}k"]
        else:
            calidad = ["-crf", "23"]
        cmd = (["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-stats"] + entradas + filtros + mapas
               + ["-t", f"{duracion:.3f}", "-c:v", "libx264", "-preset", "veryfast"] + calidad
               + ["-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k", "-movflags", "+faststart", str(destino)])
        resultado = _correr(cmd, job, PROGRESO_FFMPEG)
        if resultado.returncode != 0 or not destino.exists():
            raise RuntimeError(f"FFmpeg falló en {destino.name}: {resultado.stdout[-400:]}")
        if not tamano_mb or destino.stat().st_size <= tamano_mb * 1024 * 1024:
            return
        factor *= 0.82
        _log(job, f"  {destino.name} quedó de {destino.stat().st_size / 1024 / 1024:.1f} MB; se vuelve a comprimir más.")


def procesar(job: dict, ruta: str, partes: int = 1, tamano_mb: Optional[float] = None, altura: Optional[int] = None) -> str:
    origen = Path((ruta or "").strip().strip('"'))
    if not origen.is_file():
        raise ValueError("No encuentro ese archivo. Elígelo de la lista o pega la ruta completa.")
    partes = max(1, min(int(partes or 1), 50))
    tamano_mb = float(tamano_mb) if tamano_mb not in (None, "", 0, "0") else None
    altura = int(altura) if altura not in (None, "", 0, "0") else None
    d = duraciones(origen)
    total = max(d["audio"], d["video"], d["total"])
    if total <= 0:
        raise RuntimeError("No pude leer la duración del archivo (¿está dañado o no es un video?).")
    tiene_video = d["video"] > 0
    _log(job, f"Archivo: {origen.name} · {total / 60:.1f} min"
              + (f" · imagen hasta {d['video'] / 60:.1f} min (se completa con negro)" if tiene_video and d["video"] + 5 < total else ""))
    salida = VIDEOS_DIR / f"{_nombre_seguro(origen.stem)} - {partes} partes" if partes > 1 else VIDEOS_DIR / "Comprimidos"
    salida.mkdir(parents=True, exist_ok=True)
    tramo = total / partes
    generados = []
    for i in range(partes):
        inicio = i * tramo
        duracion = min(tramo, total - inicio)
        nombre = f"{_nombre_seguro(origen.stem)} - parte {i + 1} de {partes}.mp4" if partes > 1 else f"{_nombre_seguro(origen.stem)}.mp4"
        destino = salida / nombre
        _log(job, f"▶ {nombre} ({inicio / 60:.1f}–{(inicio + duracion) / 60:.1f} min)")
        _codificar_parte(origen, destino, inicio, duracion, d["video"], tiene_video, tamano_mb, altura, job)
        generados.append(destino)
        _log(job, f"✓ {nombre}: {destino.stat().st_size / 1024 / 1024:.1f} MB")
    _log(job, f"Listo: {len(generados)} archivo(s) en {salida}")
    return str(salida)


# ------------------------------------------------------------- trabajos ---

def iniciar_trabajo(accion: str, payload: Dict) -> str:
    """Crea el trabajo en la cola de la app y lo corre en segundo plano."""
    from vantia.jobs import crear_job

    job_id = crear_job(mode=f"videos_{accion}")
    threading.Thread(target=_correr_trabajo, args=(job_id, accion, payload), daemon=True).start()
    return job_id


def _correr_trabajo(job_id: str, accion: str, payload: Dict) -> None:
    from vantia.jobs import jobs, jobs_lock

    job = jobs[job_id]
    with jobs_lock:
        job["status"] = "running"
        job["started_at"] = datetime.now().isoformat(timespec="seconds")
    try:
        if accion == "instalar":
            resultado = instalar_ytdlp(job)
        elif accion == "descargar":
            resultado = descargar(job, payload.get("url"), payload.get("tipo") or "video", int(payload.get("altura") or 720))
            if payload.get("partes") and int(payload["partes"]) > 1 or payload.get("tamano_mb"):
                resultado = procesar(job, resultado, payload.get("partes") or 1, payload.get("tamano_mb"), payload.get("altura_salida"))
        elif accion == "procesar":
            resultado = procesar(job, payload.get("ruta"), payload.get("partes") or 1, payload.get("tamano_mb"), payload.get("altura_salida"))
        else:
            raise ValueError("Acción no reconocida.")
        with jobs_lock:
            job.update(status="done", result=resultado, finished_at=datetime.now().isoformat(timespec="seconds"))
    except Exception as exc:
        with jobs_lock:
            job.update(status="error", error=str(exc), finished_at=datetime.now().isoformat(timespec="seconds"))
            job["logs"].append(f"✗ {exc}")
