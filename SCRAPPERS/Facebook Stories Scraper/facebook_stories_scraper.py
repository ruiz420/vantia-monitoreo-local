"""
Facebook Stories Scraper — descarga + análisis temático.

Este módulo reutiliza el analizador de Instagram Stories para OCR, audio,
resumen, fechas únicas y exportación Excel. La captura usa INTERCEPTACIÓN DE
RED (mismo principio que el resto del proyecto: datos estructurados primero,
DOM solo como apoyo):

  1. Abre el perfil https://www.facebook.com/{usuario} (no /stories/{usuario}:
     esa ruta no abre el visor; puede caer en /stories/create).
  2. Registra todo el tráfico de media del CDN (fbcdn.net) mientras se abre y
     recorre el visor de historias (clic en el anillo del perfil).
  3. Imágenes: guarda la URL firmada completa observada en red y la descarga
     con la sesión del contexto.
  4. Videos: Facebook entrega el mp4 por rangos firmados (query bytestart /
     byteend). Se cosen los fragmentos que el propio navegador recibió y, si
     hay pista de audio (dash_*heaac) y ffmpeg está disponible, se muxean;
     si no, se guarda la mejor pista disponible.
  5. Avanza con el botón "Siguiente tarjeta" (o ArrowRight) hasta que el botón
     desaparece; barrido final de pendientes para no perder precargas.

Limitación honesta: si una historia no dejó rastro en red ni en DOM, se
conserva la evidencia con una captura visual (screenshot), igual que antes.
"""

import asyncio
import base64
import importlib.util
import io
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlsplit, parse_qsl

from playwright.async_api import async_playwright


BASE_DIR = Path(__file__).resolve().parents[2]
ANALYZER_PATH = BASE_DIR / "SCRAPPERS" / "Instagram Stories Scraper" / "instagram_stories_analyzer.py"
OUTPUT_ROOT = BASE_DIR / "Extracciones" / "Historias" / "Facebook"


def _cargar_modulo_hermano(nombre_archivo: str):
    """Carga un módulo compartido de _sistema/ por ruta (mismo patrón
    en todos los scrapers)."""
    ruta = BASE_DIR / "_sistema" / nombre_archivo
    if ruta.exists():
        spec = importlib.util.spec_from_file_location(nombre_archivo[:-3], ruta)
    else:  # app empaquetada: _sistema/ va compilado dentro del ejecutable
        spec = importlib.util.find_spec(nombre_archivo[:-3])
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


parse_social_count = _cargar_modulo_hermano("formato_numeros.py").parse_social_count
_boveda = _cargar_modulo_hermano("boveda.py")          # sesiones cifradas con DPAPI

USUARIOS_A_EXTRAER = ["facebook"]

COOKIES_RAW = ""
C_USER = ""
XS = ""
SESSION_PATH = BASE_DIR / "Configuracion" / "Sesiones" / "Facebook" / "state.json"
HEADLESS = False
VIEWPORT_FACEBOOK = {"width": 1680, "height": 1000}
MAX_HISTORIAS_POR_USUARIO = None
MAX_INTENTOS_SIN_NUEVAS = 3
MEDIA_WAIT_TIMEOUT_SEGUNDOS = 14.0
TAMANIO_MINIMO_IMAGEN_BYTES = 25000
# Recuperación de la última(s) tarjeta(s) que el visor cierra antes de poder
# capturarlas: solo imágenes del tamaño de una historia real (las miniaturas
# precargadas pesan < 40 KB; las historias, > 120 KB).
TAMANIO_MINIMO_PRECARGA_BYTES = 90000
DIMENSION_MINIMA_IMAGEN_PX = 350

# Variables compatibles con la configuración de historias.
WHISPER_MODEL = "medium"
TITLE_CLEANING_ENABLED = True
TITLE_CLEANING_PROTECTED_TERMS: List[str] = []
TITLE_CLEANING_LOG_CHANGES = False
EXPORT_QUERY_ID = "1000000001"
EXPORT_QUERY_NAME = "(SM) Institucional"

USER_AGENT_FACEBOOK = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
)


def load_analyzer():
    if ANALYZER_PATH.exists():
        spec = importlib.util.spec_from_file_location("shared_stories_analyzer", ANALYZER_PATH)
    else:  # app empaquetada: el analizador va compilado dentro del ejecutable
        spec = importlib.util.find_spec(ANALYZER_PATH.stem)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fecha_run() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def limpiar_texto(value) -> str:
    return " ".join(str(value or "").split())


def cookies_para_playwright(cookies_raw: str, c_user: str = "", xs: str = "") -> List[Dict]:
    values: Dict[str, str] = {}
    for part in (cookies_raw or "").split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        value = value.strip()
        if name and value:
            values[name] = value
    if c_user:
        values["c_user"] = c_user.strip()
    if xs:
        values["xs"] = xs.strip()

    return [
        {
            "name": name,
            "value": value,
            "domain": ".facebook.com",
            "path": "/",
            "secure": True,
            "httpOnly": name in {"xs", "c_user", "datr", "fr"},
            "sameSite": "None",
        }
        for name, value in values.items()
    ]


async def cerrar_popups(page):
    try:
        await page.keyboard.press("Escape")
    except Exception:
        pass
    for selector in [
        '[aria-label="Cerrar"]',
        '[aria-label="Close"]',
        'div[role="dialog"] [aria-label="Cerrar"]',
        'div[role="dialog"] [aria-label="Close"]',
    ]:
        try:
            element = await page.query_selector(selector)
            if element:
                await element.click(timeout=1200)
                await asyncio.sleep(0.4)
        except Exception:
            continue


def decodificar_tag_efg(url: str) -> str:
    """Extrae video_codec_tag del parámetro firmado 'efg' (ej. dash_vp9-basic).

    Facebook suele enviar el JSON truncado; se decodifica tolerante con regex.
    """
    try:
        qs = dict(parse_qsl(urlsplit(url).query))
        efg = qs.get("efg", "")
        if not efg:
            return ""
        padded = efg + "=" * (-len(efg) % 4)
        crudo = base64.b64decode(padded).decode("utf-8", errors="ignore")
        match = re.search(r'"video_codec_tag"\s*:\s*"([^"]+)', crudo)
        if match:
            return match.group(1)
        match = re.search(r'"(dash_[A-Za-z0-9_\-]+)', crudo)
        return match.group(1) if match else ""
    except Exception:
        return ""


def datos_efg(url: str) -> Dict[str, str]:
    """Campos útiles del parámetro firmado 'efg' (id del asset de video, etiqueta de codificación). El video y el audio
    de una misma historia comparten el id de asset; sirve para casarlos sin depender de la duración."""
    try:
        efg = dict(parse_qsl(urlsplit(url).query)).get("efg", "")
        if not efg:
            return {}
        crudo = base64.b64decode(efg + "=" * (-len(efg) % 4)).decode("utf-8", errors="ignore")
    except Exception:
        return {}
    salida = {}
    for clave in ("xpv_asset_id", "video_id", "vencode_tag", "video_codec_tag", "asset_id"):
        m = re.search(rf'"{clave}"\s*:\s*"?([^",}}]+)', crudo)
        if m:
            salida[clave] = m.group(1)
    salida["crudo"] = crudo[:200]
    return salida


def url_sin_rango(url: str) -> str:
    """La misma URL firmada sin bytestart/byteend: devuelve la pista completa, no solo el trozo que pidió el reproductor."""
    partes = urlsplit(url)
    consulta = "&".join(f"{k}={v}" for k, v in parse_qsl(partes.query, keep_blank_values=True) if k not in ("bytestart", "byteend"))
    return partes._replace(query=consulta).geturl()


class RecolectorRed:
    """Registra media de historias observado en respuestas del CDN de Facebook.

    - imagenes: base_url -> {url_firmada, content_length, orden}
    - videos:   base_url -> {tag_efg, parts{bytestart: body}, orden}
    """

    def __init__(self):
        self.imagenes: Dict[str, Dict] = {}
        self.videos: Dict[str, Dict] = {}
        self._orden = 0
        self.eventos = 0
        # Horas exactas de publicación (unix) que Facebook manda en sus consultas internas
        # ("creation_time"); se asignan a cada tarjeta con elegir_hora_publicacion.
        self.horas_publicacion: set = set()

    def _es_recurso_ui(self, base: str) -> bool:
        return "/rsrc.php" in base or "static.xx.fbcdn.net" in base or "hads-ak" in base

    async def on_response(self, resp):
        url = resp.url
        if "facebook.com/api/graphql" in url:
            try:
                texto = await resp.text()
            except Exception:
                return
            self.horas_publicacion.update(int(m) for m in re.findall(r'"creation_time":(\d{10})', texto))
            return
        if "fbcdn.net" not in url:
            return
        base = url.split("?")[0]
        if self._es_recurso_ui(base):
            return
        try:
            if re.search(r"\.(jpg|jpeg|png)$", base):
                cl = resp.headers.get("content-length") or "0"
                cl = int(cl) if cl.isdigit() else 0
                previa = self.imagenes.get(base)
                if previa is None or cl > previa["content_length"]:
                    self.imagenes[base] = {
                        "url_firmada": url,
                        "content_length": cl,
                        "orden": self._siguiente_orden(),
                    }
                self.eventos += 1
            elif re.search(r"\.mp4$", base):
                start = int((dict(parse_qsl(urlsplit(url).query)).get("bytestart")) or -1)
                if start < 0:
                    return
                try:
                    body = await resp.body()
                except Exception:
                    return
                video = self.videos.setdefault(
                    base,
                    {"tag_efg": decodificar_tag_efg(url), "parts": {}, "orden": self._siguiente_orden(),
                     "url": url, "efg": datos_efg(url)},
                )
                partes = video["parts"]
                existente = partes.get(start)
                if existente is None or len(body) > len(existente):
                    partes[start] = body
                self.eventos += 1
        except Exception:
            return

    def _siguiente_orden(self) -> int:
        self._orden += 1
        return self._orden


    def videos_con_datos_desde(self, cursor: int) -> List[Tuple[str, Dict]]:
        return sorted(
            ((base, v) for base, v in self.videos.items() if v["orden"] >= cursor),
            key=lambda kv: kv[1]["orden"],
        )


def ensamblar_mp4(partes: Dict[int, bytes]) -> Tuple[Optional[bytes], bool]:
    """Coloca cada fragmento en su posición real (bytestart). El reproductor pide
    rangos que se solapan y con tamaños irregulares; concatenarlos en orden
    duplicaba bytes y cortaba el video. Devuelve (datos, completo_sin_huecos)."""
    if not partes:
        return None, False
    total = max(start + len(cuerpo) for start, cuerpo in partes.items())
    buffer = bytearray(total)
    tramos = []
    for start in sorted(partes):
        cuerpo = partes[start]
        buffer[start:start + len(cuerpo)] = cuerpo
        tramos.append((start, start + len(cuerpo)))
    unidos = [list(tramos[0])]
    for a, b in tramos[1:]:
        if a <= unidos[-1][1]:
            unidos[-1][1] = max(unidos[-1][1], b)
        else:
            unidos.append([a, b])
    return bytes(buffer), len(unidos) == 1 and unidos[0][0] == 0


def muxear_video_audio(video_path: Path, audio_path: Optional[Path], destino: Path) -> bool:
    """Muxea pistas con ffmpeg (dependencia ya usada por el analizador IG)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    cmd = [ffmpeg, "-y", "-i", str(video_path)]
    if audio_path and audio_path.exists():
        cmd += ["-i", str(audio_path)]
    cmd += ["-c", "copy", str(destino)]
    try:
        resultado = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except Exception:
        return False
    return destino.exists() and destino.stat().st_size > 10000 and resultado.returncode == 0


def url_historia_unica(url_base: str, idx: int, story_id: str) -> str:
    """Facebook deja la misma URL del visor en todas las tarjetas de una
    sesión; sin esto las 30 historias salen con el mismo Url/Thread URL y el
    sistema que carga el Excel las toma como una sola. Se agrega un parámetro
    propio (Facebook lo ignora y abre el mismo visor) para que cada historia
    tenga una URL distinta."""
    separador = "&" if "?" in url_base else "?"
    return f"{url_base}{separador}historia={idx:03d}_{story_id}"


def story_id_desde_media(base_url: str, idx: int) -> str:
    nombre = base_url.rsplit("/", 1)[-1]
    match = re.search(r"(\d{8,})_\d+", nombre)
    if match:
        return match.group(1)
    match = re.search(r"(\d{8,})", base_url)
    if match:
        return match.group(1)
    return f"fb_story_{idx:03d}"


async def descargar_imagen_firmada(context, recolector: RecolectorRed, base_url: str, destino: Path) -> bool:
    info = recolector.imagenes.get(base_url)
    if not info:
        return False
    try:
        resp = await context.request.get(
            info["url_firmada"],
            headers={"Referer": "https://www.facebook.com/", "User-Agent": USER_AGENT_FACEBOOK},
            timeout=60000,
        )
        if not resp.ok:
            return False
        body = await resp.body()
        if len(body) < TAMANIO_MINIMO_IMAGEN_BYTES:
            return False
        from PIL import Image
        imagen = Image.open(io.BytesIO(body))
        if imagen.width < DIMENSION_MINIMA_IMAGEN_PX or imagen.height < DIMENSION_MINIMA_IMAGEN_PX:
            return False
        destino.write_bytes(body)
        return True
    except Exception as exc:
        print(f"      ⚠ Descarga de imagen falló: {exc}")
        return False


def tipo_de_pista_mp4(datos: bytes) -> str:
    """Clasifica un mp4 (fragmentado) por sus handlers: 'video', 'audio' o 'mixto'."""
    cabeza = datos[:262144]
    tiene_video = b"vide" in cabeza
    tiene_audio = b"soun" in cabeza
    if tiene_video and tiene_audio:
        return "mixto"
    if tiene_video:
        return "video"
    if tiene_audio:
        return "audio"
    return "desconocido"


class GuardadoVideos:
    """Evita guardar dos veces la misma pista y materializa mp4 finales."""

    def __init__(self):
        self.ya_guardadas = set()
        self._duraciones: Dict[str, float] = {}

    def duracion(self, recolector: RecolectorRed, base: str) -> float:
        """Duración en segundos de una pista capturada (0 si no se pudo medir).
        El orden de llegada por la red NO sigue el de las tarjetas (el visor
        precarga varios videos a la vez), pero la duración sí identifica cada
        pista: se usa para casar cada tarjeta con su video y cada video con su audio."""
        if base in self._duraciones:
            return self._duraciones[base]
        valor = 0.0
        datos, _ = ensamblar_mp4(recolector.videos[base]["parts"])
        if datos and len(datos) >= 20000:
            tmp = Path(tempfile.mkdtemp(prefix="fbdur_"))
            try:
                pista = tmp / "p.mp4"
                pista.write_bytes(datos)
                salida = subprocess.run(
                    ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(pista)],
                    capture_output=True, text=True,
                )
                valor = float((salida.stdout or "0").strip() or 0)
            except Exception:
                valor = 0.0
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        self._duraciones[base] = valor
        return valor

    def _clase(self, recolector: RecolectorRed, base: str) -> str:
        datos, _ = ensamblar_mp4(recolector.videos[base]["parts"])
        if not datos:
            return "vacia"
        clase = tipo_de_pista_mp4(datos)
        if clase == "desconocido":
            # Fallback por tamaño cuando no hay átomos claros.
            total = len(datos)
            clase = "audio" if total < 400000 else "video"
        return clase

    def _hermano_mas_cercano(self, recolector: RecolectorRed, base_ref: str, clase_buscada: str) -> Optional[str]:
        orden_ref = recolector.videos[base_ref]["orden"]
        dur_ref = self.duracion(recolector, base_ref)
        mejor, distancia = None, (10**9, 10**9)
        for base, v in recolector.videos.items():
            if base == base_ref or base in self.ya_guardadas:
                continue
            if self._clase(recolector, base) != clase_buscada:
                continue
            dur = self.duracion(recolector, base)
            d_dur = abs(dur - dur_ref) if (dur_ref > 0 and dur > 0) else 10**6
            if dur_ref > 0 and dur > 0 and d_dur > 1.5:
                print(f"      · pista {clase_buscada} descartada: dura {dur:.1f} s y el video {dur_ref:.1f} s ({base[-24:]})")
                continue  # otra pista: mejor sin audio que con el audio de otro video
            clave = (round(d_dur, 1), abs(v["orden"] - orden_ref))
            if clave < distancia:
                mejor, distancia = base, clave
        return mejor


    @staticmethod
    def _asset(recolector: RecolectorRed, base: str) -> str:
        """Id del asset en el parámetro firmado: el video y el audio de una misma historia lo comparten."""
        efg = recolector.videos[base].get("efg") or {}
        return str(efg.get("xpv_asset_id") or efg.get("video_id") or "")

    def _hermano_por_asset(self, recolector: RecolectorRed, base_ref: str, clase_buscada: str) -> Optional[str]:
        """La pista de la otra clase (audio/video) con el mismo id de asset. No depende de la duración, que no sirve cuando
        el encabezado del audio llega sin duración o cuando la historia es una foto con voz (5 s de video, 60 s de audio)."""
        asset = self._asset(recolector, base_ref)
        if not asset:
            return None
        candidatas = [
            b for b in recolector.videos
            if b != base_ref and b not in self.ya_guardadas and self._asset(recolector, b) == asset and self._clase(recolector, b) == clase_buscada
        ]
        if not candidatas:
            return None
        return max(candidatas, key=lambda b: sum(len(x) for x in recolector.videos[b]["parts"].values()))

    async def _bytes_pista_completa(self, context, recolector: RecolectorRed, base: str) -> bytes:
        """Pista COMPLETA. El reproductor solo pide los trozos que necesita (y del audio de las tarjetas siguientes apenas
        el encabezado), así que lo capturado queda cortado aunque no tenga huecos. Se pide la misma URL firmada sin
        bytestart/byteend; si no responde, se usa lo que vio el reproductor."""
        video = recolector.videos[base]
        if "completa" in video:
            return video["completa"]
        visto, _ = ensamblar_mp4(video["parts"])
        mejor = visto or b""
        if video.get("url"):
            try:
                resp = await context.request.get(
                    url_sin_rango(video["url"]),
                    headers={"Referer": "https://www.facebook.com/", "User-Agent": USER_AGENT_FACEBOOK},
                    timeout=60000,
                )
                cuerpo = await resp.body() if resp.ok else b""
                if len(cuerpo) >= len(mejor) and tipo_de_pista_mp4(cuerpo) != "desconocido":
                    mejor = cuerpo
                elif not resp.ok:
                    print(f"      ⚠ La pista completa respondió HTTP {resp.status}; se usa lo que vio el reproductor.")
            except Exception as exc:
                print(f"      ⚠ No se pudo bajar la pista completa ({exc}); se usa lo que vio el reproductor.")
        video["completa"] = mejor
        return mejor

    async def materializar(self, context, recolector: RecolectorRed, base_media: str, destino_base: Path) -> Optional[Path]:
        video = recolector.videos.get(base_media)
        if not video or base_media in self.ya_guardadas:
            return None

        clase = self._clase(recolector, base_media)
        if clase not in {"video", "audio", "desconocido"}:
            return None

        base_video = base_media
        if clase == "audio":
            base_video = self._hermano_por_asset(recolector, base_media, "video") or self._hermano_mas_cercano(recolector, base_media, "video")
            if not base_video:
                return None  # El video hermano aún no llegó; se reintenta luego.

        base_audio = self._hermano_por_asset(recolector, base_video, "audio") or self._hermano_mas_cercano(recolector, base_video, "audio")
        datos_v = await self._bytes_pista_completa(context, recolector, base_video)
        if len(datos_v) < 20000:
            return None
        datos_a = await self._bytes_pista_completa(context, recolector, base_audio) if base_audio else b""
        visto_v = sum(len(x) for x in recolector.videos[base_video]["parts"].values())
        print(f"      · video {len(datos_v) / 1024:.0f} KB (el reproductor vio {visto_v / 1024:.0f} KB) | "
              f"audio {'%.0f KB' % (len(datos_a) / 1024) if len(datos_a) >= 1000 else 'no encontrado'}")

        tmp_dir = Path(tempfile.mkdtemp(prefix="fbstory_"))
        try:
            pista_v = tmp_dir / "v.mp4"
            pista_v.write_bytes(datos_v)
            pista_a = None
            if len(datos_a) >= 1000:
                pista_a = tmp_dir / "a.mp4"
                pista_a.write_bytes(datos_a)
            salida = destino_base.with_suffix(".mp4")

            mux_ok = pista_a and muxear_video_audio(pista_v, pista_a, salida)
            if not mux_ok and not salida.exists():
                # Sin audio disponible o sin ffmpeg: conservar la pista de video.
                shutil.copyfile(pista_v, salida)
                print("      ⚠ Video guardado sin pista de audio (no se encontró el audio de esta historia o falló ffmpeg).")
            elif mux_ok and base_audio:
                self.ya_guardadas.add(base_audio)

            self.ya_guardadas.add(base_video)
            self.ya_guardadas.add(base_media)
            return salida if salida.exists() else None
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


# El perfil trae sus historias activas en los datos de la página aunque no
# dibuje el anillo/enlace (pasa con algunas páginas, p. ej. AlcaldiaPopayan).
PATRON_STORY_BUCKET = re.compile(
    r'"story_bucket":\{"nodes":\[\{[^\[\]]*?"id":"(\d+)","first_story_to_show":\{"id":"([^"]+)"'
)


async def abrir_visor_desde_perfil(page) -> bool:
    """Abre el visor clicando el enlace real de historias del perfil; si
    Facebook no lo muestra, entra directo con el story_bucket del perfil."""
    try:
        if await page.evaluate(
            """
            () => {
              const a = document.querySelector('a[href*="/stories/"]');
              if (!a) return false;
              a.click();
              return true;
            }
            """
        ):
            return True
    except Exception:
        pass

    try:
        coincidencia = PATRON_STORY_BUCKET.search(await page.content())
    except Exception:
        coincidencia = None
    if not coincidencia:
        return False
    bucket_id, primera_historia = coincidencia.groups()
    print("  El perfil no muestra el enlace de historias; se abren desde los datos del perfil.")
    await page.goto(
        f"https://www.facebook.com/stories/{bucket_id}/{primera_historia}/?view_single=false",
        wait_until="domcontentloaded",
        timeout=60000,
    )
    await asyncio.sleep(3)
    # Al entrar directo, Facebook pide un clic antes de reproducir.
    for texto in ("Haz clic para ver la historia", "Click to view story"):
        try:
            aviso = page.get_by_text(texto, exact=False).first
            if await aviso.count():
                await aviso.click(timeout=3000)
                break
        except Exception:
            continue
    return True


UNIDADES_ANTIGUEDAD = {"s": 1, "seg": 1, "min": 60, "m": 60, "h": 3600, "d": 86400}
MARCAS_VERIFICACION_FACEBOOK = ("/login", "checkpoint", "two_step_verification", "/two_factor", "/recover")

# Si la red pide verificar la cuenta (código, captcha, «¿Eres tú?») durante la captura, la
# ventana se queda abierta este tiempo para que la persona lo resuelva; luego se guarda la
# sesión actualizada y se sigue. Antes se cerraba al instante con error.
TIEMPO_VERIFICACION_SEGUNDOS = 300


async def esperar_verificacion(page, context, red: str, marcas, cookie_sesion: str, ruta_sesion, sin_ventana: bool = False) -> bool:
    """True si la página no pide verificación o si la persona la completó a tiempo."""
    import time as _time

    if not any(m in page.url.lower() for m in marcas):
        return True
    if sin_ventana:
        print(f"⚠ {red} pide verificar la cuenta, pero el navegador está oculto (modo sin ventana).")
        return False
    print(f"⏸ {red} pide verificar la cuenta (código, captcha o «¿Eres tú?»).")
    print(f"  Complétala en la ventana del navegador que abrió Vantia; espero hasta {TIEMPO_VERIFICACION_SEGUNDOS // 60} minutos.")
    limite = _time.monotonic() + TIEMPO_VERIFICACION_SEGUNDOS
    while _time.monotonic() < limite:
        await asyncio.sleep(3)
        try:
            url = page.url.lower()
            nombres = {c["name"] for c in await context.cookies()}
        except Exception:
            return False  # la ventana se cerró
        if not any(m in url for m in marcas) and cookie_sesion in nombres:
            if ruta_sesion:
                await _boveda.guardar_storage_state(context, ruta_sesion)
            print("✓ Verificación completada: sesión actualizada, sigo con la captura.")
            return True
    print("⚠ Pasó el tiempo de espera sin completar la verificación.")
    return False


def segundos_de_antiguedad(texto: str) -> Optional[int]:
    """«17 h» / «5 min» / «hace 2 horas» / «1 d» -> segundos; None si no se reconoce."""
    m = re.match(r"^(?:hace\s+)?(\d+)\s*(seg|min|s|m|h|d)", (texto or "").strip().lower())
    if not m:
        return None
    return int(m.group(1)) * UNIDADES_ANTIGUEDAD[m.group(2)]


def elegir_hora_publicacion(segundos_atras: Optional[int], ahora: float, candidatas, usadas: set) -> int:
    """Hora de publicación (unix) de la tarjeta mostrada.

    Facebook muestra la antigüedad redondeada hacia abajo («17 h» = entre 17 y 18 h); dentro de
    ese margen se toma la hora exacta más antigua aún no usada de las que Facebook mandó
    (las tarjetas van de la más antigua a la más nueva). Si no hay ninguna, se estima con la
    antigüedad. 0 = desconocida (el Excel usará la hora de captura)."""
    if segundos_atras is None:
        return 0
    unidad = 86400 if segundos_atras >= 86400 else 3600 if segundos_atras >= 3600 else 60 if segundos_atras >= 60 else 1
    hasta = ahora - segundos_atras + 120
    desde = ahora - segundos_atras - unidad - 120
    libres = sorted(c for c in candidatas if c not in usadas and desde <= c <= hasta)
    if libres:
        usadas.add(libres[0])
        return libres[0]
    return int(ahora - segundos_atras - unidad // 2)


async def antiguedad_tarjeta(page) -> Optional[int]:
    """Antigüedad (segundos) que muestra el encabezado de la tarjeta abierta del visor."""
    try:
        textos = await page.evaluate(r"""() => [...document.querySelectorAll('span, abbr')]
            .map(e => ({t: (e.innerText || '').trim(), r: e.getBoundingClientRect()}))
            .filter(o => o.t.length < 20 && o.r.width > 0 && o.r.y < 200 && o.r.x > 300
                         && /^(hace\s+)?\d+\s*(s|seg|min|m|h|d)\b/i.test(o.t))
            .map(o => o.t)""")
    except Exception:
        return None
    for texto in textos or []:
        segundos = segundos_de_antiguedad(texto)
        if segundos is not None:
            return segundos
    return None


async def avanzar_historia(page) -> bool:
    selectors = [
        '[aria-label="Siguiente tarjeta"]',
        '[aria-label="Next card"]',
        'div[role="button"][aria-label*="Siguiente"]',
        'div[role="button"][aria-label*="Next"]',
    ]
    for selector in selectors:
        try:
            btn = await page.query_selector(selector)
            if btn:
                await btn.click(timeout=1800)
                await asyncio.sleep(0.6)
                return True
        except Exception:
            continue
    try:
        await page.keyboard.press("ArrowRight")
        await asyncio.sleep(0.6)
        return True
    except Exception:
        return False


async def obtener_seguidores_facebook(page) -> int:
    """Lectura best-effort desde el perfil. Si Facebook oculta el dato, retorna 0."""
    try:
        text = await page.locator("body").inner_text(timeout=7000)
    except Exception:
        return 0
    patterns = [
        r"([\d.,]+\s*(?:mil|k|m|millones|million|millón)?)\s+seguidores",
        r"([\d.,]+\s*(?:mil|k|m|millones|million|millón)?)\s+followers",
        r"seguido(?:res)?\s+por\s+([\d.,]+\s*(?:mil|k|m|millones|million|millón)?)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            value = parse_social_count(match.group(1))
            if value:
                return value
    return 0


async def medio_mostrado(page) -> Optional[Dict]:
    """Medio de la tarjeta que el visor está mostrando AHORA: el IMG/VIDEO más
    grande visible. El visor precarga decenas de imágenes (miniaturas, otras
    tarjetas, otras cuentas) que pasan por la red sin ser la historia actual;
    capturar solo lo que se muestra evita descargar adjuntos de más."""
    try:
        return await page.evaluate(
            """
            () => {
              const cand = [...document.querySelectorAll('img, video')].map(e => {
                const r = e.getBoundingClientRect();
                const src = e.currentSrc || e.src || '';
                return {tag: e.tagName, src: src, base: src.split('?')[0], w: r.width, h: r.height, area: r.width * r.height};
              }).filter(m => m.w >= 250 && m.h >= 350 && !/[.](png|gif|svg)$/i.test(m.base));
              cand.sort((a, b) => b.area - a.area);
              return cand[0] || null;
            }
            """
        )
    except Exception:
        return None


async def retroceder_al_inicio(page, max_pasos: int = 80) -> int:
    """Facebook abre el visor en la primera tarjeta SIN VER, no en la primera de
    todas (si ya viste las anteriores, abre en la última y el resto se
    perdía). Se retrocede con "Tarjeta anterior" hasta que el botón
    desaparece, que es el inicio real."""
    pasos = 0
    for _ in range(max_pasos):
        try:
            boton = await page.query_selector('[aria-label="Tarjeta anterior"], [aria-label="Previous card"]')
            if not boton:
                break
            await boton.click(timeout=1500)
        except Exception:
            break
        pasos += 1
        await asyncio.sleep(0.4)
    return pasos


async def reanudar_historia(page) -> bool:
    """Reanuda una tarjeta pausada (la primera se pausa al abrir el visor); un
    video pausado deja de almacenarse en búfer y sale cortado."""
    try:
        return await page.evaluate(
            """
            () => {
              const b = [...document.querySelectorAll('[aria-label]')].find(e =>
                /^(reproducir|reanudar|play|resume)$/i.test(e.getAttribute('aria-label') || ''));
              if (!b) return false;
              b.click();
              return true;
            }
            """
        )
    except Exception:
        return False


async def pausar_historia(page) -> bool:
    """Pausa el avance automático de la tarjeta actual (el visor pasa solo a la
    siguiente cada ~5 s y se perdían tarjetas mientras se descargaba la
    anterior). Al pulsar "Siguiente" la reproducción se reanuda sola."""
    try:
        return await page.evaluate(
            """
            () => {
              const b = [...document.querySelectorAll('[aria-label]')].find(e =>
                /^(pausar|pausa|pause)$/i.test(e.getAttribute('aria-label') || ''));
              if (!b) return false;
              b.click();
              return true;
            }
            """
        )
    except Exception:
        return False


async def esperar_tarjeta_nueva(page, clave_previa, timeout: float = 6.0):
    """Espera a que el visor muestre una tarjeta distinta de la anterior."""
    import time

    limite = time.monotonic() + timeout
    medio = await medio_mostrado(page)
    while time.monotonic() < limite:
        medio = await medio_mostrado(page)
        clave = (medio["tag"], medio["base"]) if medio else None
        if medio and clave != clave_previa:
            return medio
        await asyncio.sleep(0.25)
    return medio


async def procesar_usuario(page, context, analyzer, username: str) -> Path:
    """Igual que _procesar_usuario, pero si la cuenta no tiene historias (o falla) no deja
    carpetas vacías en Historias\\Facebook."""
    antes = set(OUTPUT_ROOT.glob("*"))
    try:
        return await _procesar_usuario(page, context, analyzer, username)
    except BaseException:
        for carpeta in set(OUTPUT_ROOT.glob("*")) - antes:
            if carpeta.is_dir() and not any(carpeta.iterdir()):
                carpeta.rmdir()
        raise


async def _procesar_usuario(page, context, analyzer, username: str) -> Path:
    username = username.strip().lstrip("@")
    carpeta = OUTPUT_ROOT / f"{username}_{fecha_run()}"
    carpeta.mkdir(parents=True, exist_ok=True)

    print("─" * 60)
    print(f"Procesando historias de Facebook: {username}")

    recolector = RecolectorRed()
    page.on("response", lambda r: asyncio.ensure_future(recolector.on_response(r)))

    # RC-1: entrar por el perfil; /stories/{usuario} no abre el visor.
    await page.goto(f"https://www.facebook.com/{username}", wait_until="domcontentloaded", timeout=60000)
    await asyncio.sleep(5)

    pidio_verificacion = any(m in page.url.lower() for m in MARCAS_VERIFICACION_FACEBOOK)
    if not await esperar_verificacion(page, context, "Facebook", MARCAS_VERIFICACION_FACEBOOK, "c_user", SESSION_PATH, HEADLESS):
        raise RuntimeError("Facebook redirigió a login/checkpoint. Actualiza la sesión de Facebook en Configuración.")
    if pidio_verificacion:
        # Tras verificar, Facebook suele dejar la página de inicio: se vuelve al perfil.
        await page.goto(f"https://www.facebook.com/{username}", wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(4)

    await cerrar_popups(page)
    seguidores = await obtener_seguidores_facebook(page)
    print(f"  seguidores Facebook={seguidores or 0}")

    # Videos que ya pasaron por la red ANTES de abrir el visor son del perfil
    # (p. ej. un video destacado que se reproduce solo), no historias.
    orden_antes_del_visor = recolector._orden
    if not await abrir_visor_desde_perfil(page):
        raise RuntimeError(
            f"No encontré el anillo de historias activas para '{username}'. "
            "Verifica que la cuenta tenga historias publicadas ahora mismo."
        )

    # Congela la primera tarjeta enseguida: el visor ya está avanzando solo.
    await asyncio.sleep(1.0)
    await pausar_historia(page)
    atras = await retroceder_al_inicio(page)
    if atras:
        print(f"  El visor abrió {atras} tarjeta(s) después del inicio; se volvió a la primera.")
        await pausar_historia(page)

    guardador_videos = GuardadoVideos()
    historias = []
    idx = 1
    sin_nuevas = 0
    imagenes_usadas = set()

    def registrar(story):
        # Solo se guarda el adjunto. El análisis (OCR/transcripción) tarda de
        # decenas de segundos a minutos por historia y el visor avanza solo:
        # analizar aquí hacía perder las tarjetas siguientes. Se analiza todo
        # al final, con las historias ya descargadas.
        historias.append(story)

    clave_previa = None
    horas_usadas: set = set()
    while True:
        if MAX_HISTORIAS_POR_USUARIO and idx > MAX_HISTORIAS_POR_USUARIO:
            break

        # Primero se espera a que el visor muestre la tarjeta nueva; después,
        # solo se captura ESE medio (no todo lo que pasó por la red).
        if clave_previa is not None and clave_previa[0] == "VIDEO":
            await asyncio.sleep(1.5)
            medio = await medio_mostrado(page)
        else:
            medio = await esperar_tarjeta_nueva(page, clave_previa, MEDIA_WAIT_TIMEOUT_SEGUNDOS if clave_previa is None else 6.0)
        capturado = False
        story_page_url = page.url if "facebook.com" in page.url else f"https://www.facebook.com/{username}"
        publicada = elegir_hora_publicacion(await antiguedad_tarjeta(page), time.time(), recolector.horas_publicacion, horas_usadas)

        if medio and medio["tag"] == "IMG":
            await pausar_historia(page)
            base = medio["base"]
            if base not in imagenes_usadas:
                if base not in recolector.imagenes and medio.get("src"):
                    recolector.imagenes[base] = {
                        "url_firmada": medio["src"], "content_length": 0, "orden": recolector._siguiente_orden(),
                    }
                destino = carpeta / f"{idx:03d}.jpg"
                if await descargar_imagen_firmada(context, recolector, base, destino):
                    imagenes_usadas.add(base)
                    print(f"  {idx:03d}. Historia Facebook (imagen) mostrada en el visor")
                    sid = story_id_desde_media(base, idx)
                    registrar(analyzer.StoryItem(
                        numero=idx, usuario=username, seguidores=seguidores, tipo="imagen",
                        media_url=recolector.imagenes[base]["url_firmada"], story_id=sid,
                        story_url=url_historia_unica(story_page_url, idx, sid),
                        taken_at=publicada, output_path=destino, plataforma="facebook",
                    ))
                    idx += 1
                    capturado = True
        elif medio and medio["tag"] == "VIDEO":
            # Un video por cada tarjeta de video mostrada: el visor precarga los
            # de otras tarjetas, que no deben guardarse todavía.
            await asyncio.sleep(1.0)
            dur_tarjeta = 0.0
            # El reproductor solo guarda ~20-30 s por delante de la reproducción:
            # en videos de 40-60 s hay que dejarlo avanzar hasta que el búfer
            # llegue al final (antes se pausaba a los 12 s y el video salía
            # cortado a 30-35 s). Se corta si el búfer se estanca o el video termina.
            await reanudar_historia(page)
            ultimo_buffer, sin_avance = -1.0, 0
            for _ in range(180):
                try:
                    estado = await page.evaluate(
                        "() => { const v = [...document.querySelectorAll('video')].find(e => e.getBoundingClientRect().width >= 250);"
                        " if (!v || !isFinite(v.duration)) return [0, 0, true];"
                        " return [v.duration, v.buffered.length ? v.buffered.end(v.buffered.length - 1) : 0, v.ended]; }"
                    )
                    dur_tarjeta, buffer_fin, terminado = float(estado[0] or 0), float(estado[1] or 0), bool(estado[2])
                except Exception:
                    break
                if terminado or (dur_tarjeta > 0 and buffer_fin >= dur_tarjeta - 0.4):
                    break
                if buffer_fin > ultimo_buffer + 0.05:
                    ultimo_buffer, sin_avance = buffer_fin, 0
                else:
                    sin_avance += 1
                    if sin_avance >= 24:  # 12 s sin que el búfer crezca
                        break
                await asyncio.sleep(0.5)
            await pausar_historia(page)
            candidatos = [
                (b, v) for b, v in recolector.videos_con_datos_desde(orden_antes_del_visor + 1)
                if b not in guardador_videos.ya_guardadas and sum(len(x) for x in v["parts"].values()) >= 20000
            ]
            if dur_tarjeta > 0:
                candidatos.sort(key=lambda bv: (
                    abs(guardador_videos.duracion(recolector, bv[0]) - dur_tarjeta)
                    if guardador_videos.duracion(recolector, bv[0]) > 0 else 10**6,
                    bv[1]["orden"],
                ))
            for base_video, _v in candidatos:
                destino = carpeta / f"{idx:03d}"
                salida = await guardador_videos.materializar(context, recolector, base_video, destino)
                if salida:
                    print(f"  {idx:03d}. Historia Facebook (video) mostrada en el visor: {salida.name}")
                    sid = story_id_desde_media(base_video, idx)
                    registrar(analyzer.StoryItem(
                        numero=idx, usuario=username, seguidores=seguidores, tipo="video",
                        media_url=base_video, story_id=sid,
                        story_url=url_historia_unica(story_page_url, idx, sid),
                        taken_at=publicada, output_path=salida, plataforma="facebook",
                    ))
                    idx += 1
                    capturado = True
                    break

        clave_previa = (medio["tag"], medio["base"]) if medio else None
        print(f"      · tarjeta del visor: {(medio or {}).get('tag', 'sin medio')} "
              f"{((medio or {}).get('base') or '')[-28:]} -> {'capturada' if capturado else 'NO capturada'}")

        if not capturado:
            sin_nuevas += 1
            if sin_nuevas >= MAX_INTENTOS_SIN_NUEVAS:
                break
        else:
            sin_nuevas = 0

        # El botón "Siguiente" puede desaparecer un instante (p. ej. con la
        # tarjeta pausada) y cortar antes de tiempo: siempre se intenta avanzar
        # y el fin lo marca no encontrar tarjeta nueva varias veces seguidas.
        await avanzar_historia(page)
        await asyncio.sleep(0.4)

    # Recuperación: el visor se cierra solo al terminar y a veces la última
    # tarjeta se va antes de capturarla. Se rescatan SOLO imágenes con tamaño y
    # proporción de historia, posteriores a abrir el visor y no repetidas.
    import hashlib
    from PIL import Image as _Image
    hashes = {hashlib.md5(f.read_bytes()).hexdigest() for f in carpeta.glob("*.jpg")}
    for base, info in sorted(recolector.imagenes.items(), key=lambda kv: kv[1]["orden"]):
        if base in imagenes_usadas or info["orden"] <= orden_antes_del_visor:
            continue
        if info["content_length"] < TAMANIO_MINIMO_PRECARGA_BYTES:
            continue
        destino = carpeta / f"{idx:03d}.jpg"
        if not await descargar_imagen_firmada(context, recolector, base, destino):
            continue
        try:
            with _Image.open(destino) as im:
                vertical = im.height >= im.width * 1.5
        except Exception:
            vertical = False
        huella = hashlib.md5(destino.read_bytes()).hexdigest()
        if not vertical or huella in hashes:
            destino.unlink(missing_ok=True)
            continue
        hashes.add(huella)
        imagenes_usadas.add(base)
        print(f"  {idx:03d}. Historia Facebook (imagen recuperada de la precarga)")
        sid = story_id_desde_media(base, idx)
        registrar(analyzer.StoryItem(
            numero=idx, usuario=username, seguidores=seguidores, tipo="imagen",
            media_url=info["url_firmada"], story_id=sid,
            story_url=url_historia_unica(f"https://www.facebook.com/{username}", idx, sid),
            taken_at=0, output_path=destino, plataforma="facebook",
        ))
        idx += 1

    print(f"Adjuntos descargados: {len(historias)}. Analizando (OCR / transcripción)...")
    previa = None
    for story in historias:
        with analyzer.timed_stage(f"{story.numero:03d}.analisis_{story.tipo}"):
            analyzer.analizar_media(story, "")
        analyzer.asignar_serie(story, previa)
        previa = story
        print(f"  {story.numero:03d} Tema: {story.resumen}")

    analyzer.guardar_transcripciones_y_renombrar(historias)

    csv_path = carpeta / "resultados.csv"
    xlsx_path = carpeta / "resultados.xlsx"
    analyzer.guardar_resultados_csv_simple(historias, csv_path)
    analyzer.guardar_resultados_excel_menciones(historias, xlsx_path)

    print(f"✓ Historias Facebook capturadas: {len(historias)}")
    print(f"✓ CSV: {csv_path}")
    print(f"✓ XLSX: {xlsx_path}")
    return carpeta


async def main():
    analyzer = load_analyzer()
    analyzer.WHISPER_MODEL = WHISPER_MODEL
    analyzer.TITLE_CLEANING_ENABLED = TITLE_CLEANING_ENABLED
    analyzer.TITLE_CLEANING_PROTECTED_TERMS = TITLE_CLEANING_PROTECTED_TERMS
    analyzer.TITLE_CLEANING_LOG_CHANGES = TITLE_CLEANING_LOG_CHANGES
    analyzer.OUTPUT_ROOT = OUTPUT_ROOT
    analyzer.EXPORT_QUERY_ID = EXPORT_QUERY_ID
    analyzer.EXPORT_QUERY_NAME = EXPORT_QUERY_NAME

    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=HEADLESS,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        context_kwargs = {
            "viewport": VIEWPORT_FACEBOOK,
            "locale": "es-CO",
            "timezone_id": "America/Bogota",
            "user_agent": USER_AGENT_FACEBOOK,
        }
        estado_sesion = _boveda.storage_state(SESSION_PATH) if SESSION_PATH else None
        if estado_sesion:
            context_kwargs["storage_state"] = estado_sesion
            print(f"✓ Usando sesión guardada de Facebook: {SESSION_PATH}")

        context = await browser.new_context(**context_kwargs)

        cookies = cookies_para_playwright(COOKIES_RAW, C_USER, XS)
        if cookies:
            await context.add_cookies(cookies)
        elif not estado_sesion:
            print("⚠ No hay cookies de Facebook configuradas. Facebook probablemente pedirá login.")

        page = await context.new_page()
        carpetas = []
        for username in USUARIOS_A_EXTRAER:
            carpetas.append(await procesar_usuario(page, context, analyzer, username))

        await context.close()
        await browser.close()

    print("\nExtracción terminada:")
    for carpeta in carpetas:
        print(f"  - {carpeta}")


if __name__ == "__main__":
    asyncio.run(main())
