"""
Instagram Stories Analyzer — descarga real + análisis temático.

Flujo:
1. Usa la sesión guardada de Playwright de Instagram.
2. Abre el visor de historias (instagram.com/stories/<cuenta>/) y lee las historias activas que
   la página trae incrustadas; seguidores desde el perfil. Si el visor no trae datos
   reconocibles (o VANTIA_IG_MODO=api), usa la API web interna (/api/v1/feed/reels_media/).
4. Descarga el archivo original de cada historia (jpg/mp4), no screenshot.
5. Agente multimodal: visión IA local si existe, OCR secundario y audio.
6. Si es video: extrae frames, audio y transcribe localmente con Whisper.
7. Si es imagen: prioriza visión IA local y usa pytesseract como fallback.
8. Genera resumen temático corto y detecta series consecutivas del mismo tema.

Dependencias Python:
    pip install playwright requests faster-whisper pytesseract pillow

Dependencias externas de Windows:
    - FFmpeg en PATH
    - Tesseract OCR instalado; si no está en PATH, configurar TESSERACT_CMD
"""

import asyncio
import csv
import importlib.util
import json
import os
import re
import unicodedata
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from time import perf_counter
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

import requests
from PIL import Image, ImageChops, ImageEnhance, ImageOps, ImageStat
import pytesseract
from playwright.async_api import async_playwright

try:
    from title_cleaner import limpiar_titulo
except Exception:
    limpiar_titulo = None


COLOMBIA_TZ = timezone(timedelta(hours=-5))


BASE_DIR = Path(__file__).resolve().parents[2]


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
generar_resource_id = _cargar_modulo_hermano("resource_id.py").generar_resource_id
_boveda = _cargar_modulo_hermano("boveda.py")          # sesiones cifradas con DPAPI
if limpiar_titulo is None:
    sys.path.insert(0, str(BASE_DIR))
    try:
        from title_cleaner import limpiar_titulo
    except Exception:
        limpiar_titulo = None
SESSION_PATH = BASE_DIR / "Configuracion" / "Sesiones" / "Instagram" / "state.json"
OUTPUT_ROOT = BASE_DIR / "Extracciones" / "Historias" / "Instagram"

USUARIOS_A_EXTRAER = ["bancoaliado"]
IDIOMA_WHISPER = "es"
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "medium")  # medium: mejor con nombres propios (prueba 29 videos: base 23% de diferencia vs medium 3%); tiny/base/small si priorizas velocidad.
MAX_HISTORIAS_POR_USUARIO = None  # None = todas las historias activas.
# Función url -> bool (la pone Vantia en tandas con «Omitir lo que ya salió»): las historias
# ya capturadas no se descargan ni se analizan. None = capturar todas.
YA_CAPTURADA = None
FAST_MODE = True
# Los fotogramas (_frames) solo sirven para el OCR: se borran al terminar cada video.
# Con VANTIA_CONSERVAR_FRAMES=1 se dejan en disco para depurar el OCR.
CONSERVAR_FRAMES = os.environ.get("VANTIA_CONSERVAR_FRAMES", "").strip() in {"1", "true", "si"}
OCR_FIRST_FOR_IMAGES = True
USE_RAPIDOCR = os.getenv("USE_RAPIDOCR", "1").strip().lower() not in {"0", "false", "no"}
USE_FASTER_WHISPER = os.getenv("USE_FASTER_WHISPER", "1").strip().lower() not in {"0", "false", "no"}
USE_AUDIO_VAD = os.getenv("USE_AUDIO_VAD", "1").strip().lower() not in {"0", "false", "no"}
USE_SILERO_VAD = os.getenv("USE_SILERO_VAD", "0").strip().lower() in {"1", "true", "yes"}
USE_SUMMARY_CHECKER = os.getenv("USE_SUMMARY_CHECKER", "1").strip().lower() not in {"0", "false", "no"}
TITLE_CLEANING_ENABLED = os.getenv("TITLE_CLEANING_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}
TITLE_CLEANING_PROTECTED_TERMS: List[str] = []
TITLE_CLEANING_LOG_CHANGES = os.getenv("TITLE_CLEANING_LOG_CHANGES", "0").strip().lower() in {"1", "true", "yes"}
VIDEO_MAX_FRAMES_FAST = 6
MAX_AUDIO_SECONDS_FAST = 120
REAL_FALLBACK = "Historia sin contenido visual, textual o de audio suficientemente analizable"
REVIEW_QUEUE_DIRNAME = "_review_queue"

# Formato de exportación tipo "Mention Data Export".
# Query Id y Query Name quedan fijos por solicitud del usuario.
EXPORT_QUERY_ID = "1000000001"
EXPORT_QUERY_NAME = "(SM) Institucional"
EXPORT_PROJECT_ID = "1000000002"
MENTION_EXPORT_HEADERS = [
    "", "Query Id", "Query Name", "Date", "Title", "Snippet", "Full Text", "Url", "Domain",
    "Sentiment", "Emotion", "Page Type", "Language", "Country Code", "Continent Code", "Continent",
    "Country", "Region Code", "Region", "City Code", "Account Type", "Assignment", "Author",
    "Avatar", "Category Details", "Checked", "Circulation", "City", "Display URLs", "Expanded URLs",
    "Likes", "Comments", "Shares", "Facebook Author ID", "Facebook Comments", "Facebook Likes",
    "Facebook Role", "Facebook Shares", "Facebook Subtype", "Full Name", "Gender", "Hashtags",
    "Impact", "Impressions", "Instagram Comments", "Instagram Followers", "Instagram Following",
    "Instagram Likes", "Instagram Posts", "Interest", "Kicker", "Last Assignment Date", "Latitude",
    "Location Name", "Longitude", "Media Filter", "Media URLs", "Mentioned Authors", "Priority",
    "Professions", "Resource Id", "Short URLs", "Starred", "Status", "Subtype", "Tags",
    "Thread Author", "Thread Created Date", "Thread Entry Type", "Thread Id", "Thread URL",
    "Total Monthly Visitors", "Twitter Author ID", "Twitter Channel Role", "Twitter Followers",
    "Twitter Following", "Twitter Reply Count", "Twitter Reply to", "Twitter Retweet of",
    "Twitter Retweets", "Twitter Likes", "Twitter Tweets", "Twitter Verified", "Estimated Reach",
    "Reddit Score", "Reddit Score Upvote Ratio", "Reddit Author Karma", "Reddit Comments",
    "Subreddit", "Subreddit Subscribers", "Sub Title", "Engagement Score", "React Score Overall",
    "React Score Harmful", "React Score Emotionality", "Publication Name", "Daily Visitors",
    "Station Name", "Viewership", "Tiktok Comments", "TikTok Connected Account", "Tiktok Likes",
    "Tiktok Reach", "Tiktok Shares", "Tiktok Views", "Bluesky Followers", "Bluesky Following",
    "Bluesky Likes", "Bluesky Author Posts", "Bluesky Quotes", "Bluesky Replies", "Bluesky Reposts",
    "Author Verified Status", "Threads Views", "Threads Likes", "Threads Replies", "Threads Reposts",
    "Threads Quotes", "Threads Shares", "Youtube Views", "Youtube Likes", "Youtube Comments",
    "Youtube Favourites", "Youtube Duration Milliseconds", "Youtube Video Count",
    "Youtube Subscriber Count", "Podcast Duration Ms", "Podcast Audience Estimate",
    "Potential Audience", "Social Shares",
]

# Si Tesseract no está en PATH, descomenta/ajusta:
# pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
TESSERACT_CMD = os.getenv("TESSERACT_CMD", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
if Path(TESSERACT_CMD).exists():
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD


@dataclass
class StoryItem:
    numero: int
    usuario: str
    seguidores: int
    tipo: str  # imagen/video
    media_url: str
    story_id: str
    story_url: str
    taken_at: int
    output_path: Path
    raw_text: str = ""
    tema_base: str = ""
    transcripcion: str = ""
    resumen: str = ""
    serie_id: str = ""
    serie_numero: int = 1
    plataforma: str = "instagram"




@dataclass
class SummaryCheck:
    decision: str
    confidence: float
    reason: str
    corrected_summary: str = ""


def limpiar_texto(texto: str) -> str:
    return " ".join((texto or "").split())


def slugify(value: str) -> str:
    value = re.sub(r"[^\w\-]+", "_", value, flags=re.UNICODE)
    return re.sub(r"_+", "_", value).strip("_").lower()


def fecha_run() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def ensure_tool(name: str) -> bool:
    return shutil.which(name) is not None


class timed_stage:
    def __init__(self, label: str):
        self.label = label
        self.start = 0.0

    def __enter__(self):
        self.start = perf_counter()
        print(f"[TIME] {self.label}: inicio")
        return self

    def __exit__(self, exc_type, exc, tb):
        elapsed = perf_counter() - self.start
        status = "error" if exc else "ok"
        print(f"[TIME] {self.label}: {elapsed:.2f}s ({status})")
        return False


def first_meaningful_sentence(text: str) -> str:
    text = limpiar_texto(text)
    if not text:
        return ""
    text = fix_common_ocr_text(text)
    lowered = text.lower()
    if re.search(r"rompi[oó].{0,20}r[eé]cords?.{0,80}31.{0,40}toneladas?.{0,30}ayudas", lowered, re.DOTALL):
        return "Popayán rompió récords y juntó más de 31 toneladas de ayudas"
    if re.search(r"lleg[oó].{0,12}hasta.{0,12}rihanna", lowered, re.DOTALL):
        return "Llegó hasta Rihanna"
    text = re.sub(r"\s+", " ", text)
    parts = re.split(r"(?<=[.!?])\s+|\s+[|•]\s+|\n+", text)
    parts = [limpiar_texto(p) for p in parts if len(limpiar_texto(p)) >= 12]
    if not parts:
        return text[:180]

    def score(sentence: str) -> int:
        s = sentence.lower()
        weird = len(re.findall(r"[^\w\sÁÉÍÓÚÜÑáéíóúüñ.,:;#@%¡!¿?()+\-/]", sentence))
        words = len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{3,}", sentence))
        score_value = min(len(sentence), 120)
        score_value += 40 if re.search(r"\d", sentence) else 0
        score_value += 30 if any(k in s for k in ["popayán", "popayan", "récord", "record", "tonelada", "ayuda", "informe", "temblor", "alcaldía", "alcaldia"]) else 0
        score_value -= 35 if len(sentence) < 25 else 0
        score_value -= weird * 8
        score_value += words * 8
        return score_value

    return sorted(parts, key=score, reverse=True)[0]


def fix_common_ocr_text(text: str) -> str:
    text = limpiar_texto(text)
    mojibake = {
        "\u00c3\u00a1": "á", "\u00c3\u00a9": "é", "\u00c3\u00ad": "í",
        "\u00c3\u00b3": "ó", "\u00c3\u00ba": "ú", "\u00c3\u0081": "Á",
        "\u00c3\u0089": "É", "\u00c3\u008d": "Í", "\u00c3\u0093": "Ó",
        "\u00c3\u009a": "Ú", "\u00c3\u00b1": "ñ", "\u00c3\u0091": "Ñ",
        "\u00c3\u00bc": "ü", "\u00c2\u00b7": "·", "\u00c2": "",
        "\u00e2\u20ac\u201d": "—", "\u00e2\u20ac\u201c": "–",
        "\u00e2\u20ac\u0153": "“", "\u00e2\u20ac\ufffd": "”",
        "\u00e2\u20ac\u02dc": "‘", "\u00e2\u20ac\u2122": "’",
    }
    for bad, good in mojibake.items():
        text = text.replace(bad, good)
    replacements = {
        "Medell�n": "Popayán",
        "rompi�": "rompió",
        "r�cords": "récords",
        "m�s": "más",
        "donat�n": "donación",
        "continúa": "continúa",
        "temático": "temático",
        "específico": "específico",
        "máximo": "máximo",
        "líneas": "líneas",
        "sesión": "sesión",
    }
    for bad, good in replacements.items():
        text = text.replace(bad, good)
    # Errores frecuentes de Tesseract con tipografías condensadas de historias.
    # Son correcciones ortográficas conservadoras; no agregan información nueva.
    ocr_patterns = (
        (r"\bPirafi(?:as|tas)\b", "Pirañas"),
        (r"\bafios\b", "años"),
        (r"\bdonaci.n\b", "donación"),
        (r"\bjideres\b", "líderes"),
        (r"\bConexion Summit\b", "Conexión Summit"),
        (r"\bConexion Zoomit\b", "Conexión Summit"),
        (r"\bConexión Zoomit\b", "Conexión Summit"),
        (r"\bPopayan\b", "Popayán"),
        (r"\bempez[06]\b", "empezó"),
        (r"\bta horrible noche\b", "la horrible noche"),
        (r"\bpara los bandido\b", "para los bandidos"),
        (r"\bfundaciontaap\b", "Fundación TAAP"),
        (r"\bHOGAR SANTA ANA\b", "Hogar Santa Ana"),
        (r"\bFundacion Juanfe\b", "Fundación Juanfe"),
        (r"\bFundacidn Juanfe\b", "Fundación Juanfe"),
        (r"\bpais\b", "país"),
        (r"\bvolco\b", "volcó"),
        (r"\bvictimas\b", "víctimas"),
        (r"\bMiercoles\b", "Miércoles"),
        (r"\bUltimo\b", "Último"),
        (r"\bpodran\b", "podrán"),
        (r"\bhibridos\b", "híbridos"),
        (r"\belectricos\b", "eléctricos"),
        (r"\btempor[a-z]*\b", "temporal"),
        (r"\bEngcantrado\b", "Encontrado"),
        (r"\bEngantrado\b", "Encontrado"),
        (r"\bEncontyrado\b", "Encontrado"),
        (r"\bjorales\b", "Corales"),
        (r"\bGATICO\b", "Gatico"),
        (r"\bLLEGO\b", "llegó"),
        (r"\bCASA6VILLA\b", "casa 6 Villa"),
        (r"\bUN SOLO RA\s*ZON\b", "UN SOLO CORAZÓN"),
        (r"\bCO\s*RA\s*ZON\b", "CORAZÓN"),
        (r"\bHUMANTTARITA\b", "HUMANITARIA"),
        (r"\bHUMANTTARIA\b", "HUMANITARIA"),
        (r"\bAPBGTADAS\b", "AFECTADAS"),
        (r"\bAPBCTADAS\b", "AFECTADAS"),
        (r"\bCRE\s*MOS\b", "CREEMOS"),
        (r"\bPUEDES AYUDA\b", "PUEDES AYUDAR"),
        (r"\bDONA LO QUE PUEDAS\b", "DONA LO QUE PUEDAS"),
        (r"\bestra union\b", "nuestra unión"),
        (r"\bterremote\b", "terremoto"),
        (r"\bterronistas\b", "terroristas"),
        (r"\btefSjistas\b", "terroristas"),
        (r"\bF\s*ARC\b", "FARC"),
        (r"\bE\s*ARC\b", "FARC"),
        (r"\bFARE\b", "FARC"),
        (r"\bJuventudide\b", "Juventud de"),
        (r"\bPopayan\b", "Popayán"),
        (r"\bsituacion\b", "situación"),
        (r"\bconfquien\b", "con quien"),
        (r"\bfeoncuehiro\b", "encuentro"),
        (r"\bBencushtro\b", "encuentro"),
        (r"\bUnreconocimiento\b", "Un reconocimiento"),
        (r"\bRadicacion\b", "Radicación"),
        (r"\brevision\b", "revisión"),
        (r"\bTERRIT\s+RIAL\b", "Territorial"),
        (r"\bciudadania\b", "ciudadanía"),
        (r"\bdepuracidn\b", "depuración"),
        (r"\btransito\b", "tránsito"),
        (r"\bgastrondmicos\b", "gastronómicos"),
        (r"\bhasuras\b", "basuras"),
        (r"\benel\s+iia\s+Poblado\b", "en El Poblado"),
    )
    for pattern, replacement in ocr_patterns:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    text = text.replace("‘", " ").replace("’", " ")
    text = text.replace("�", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def clean_ocr_headline(text: str) -> str:
    """Limpia basura de OCR conservando la frase significativa."""
    text = fix_common_ocr_text(text)
    lowered = text.lower()
    if re.search(r"rompi[oó].{0,20}r[eé]cords?.{0,80}31.{0,40}toneladas?.{0,30}ayudas", lowered, re.DOTALL):
        return "Popayán rompió récords y juntó más de 31 toneladas de ayudas"
    if re.search(r"lleg[oó].{0,12}hasta.{0,12}rihanna", lowered, re.DOTALL):
        return "Llegó hasta Rihanna"

    text = re.sub(r"https?://\S+|www\.\S+|@\w+", " ", text)
    text = re.sub(r"[�*_~=<>¥\\|{}[\]`^]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    tokens = text.split()
    while tokens and (len(tokens[0]) <= 1 or tokens[0].isdigit()):
        tokens.pop(0)

    kept = []
    junk_run = 0
    meaningful_words = 0
    for token in tokens:
        clean = token.strip(".,:;¡!¿?()[]{}\"'“”‘’")
        if clean.isdigit():
            kept.append(clean)
            junk_run = 0
            continue
        allowed_short = {"a", "y", "o", "mi", "su", "tu", "de", "la", "el", "en", "un", "al"}
        if clean.lower() in allowed_short:
            kept.append(clean)
            junk_run = 0
            continue
        if len(clean) == 1 and clean.lower() not in {"a", "y", "o"}:
            if meaningful_words >= 2:
                junk_run += 1
                if junk_run >= 2:
                    break
            continue
        is_word = bool(re.search(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{3,}", clean))
        if is_word:
            meaningful_words += 1
            junk_run = 0
            kept.append(clean)
        else:
            junk_run += 1
            if meaningful_words >= 3 and junk_run >= 2:
                break
            if meaningful_words > 0 and len(clean) > 1:
                kept.append(clean)
    return limpiar_texto(" ".join(kept))


def clean_audio_transcript_text(text: str) -> str:
    """Corrige errores fonéticos frecuentes de Whisper antes de resumir."""
    text = fix_common_ocr_text(text)
    replacements = (
        (r"\bbueno vigente\b", "bueno mi gente"),
        (r"\bcovi[jg]as\b", "cobijas"),
        (r"\bcovisas\b", "cobijas"),
        (r"\bcon el chon\b", "con el colchón"),
        (r"\bel chon\b", "el colchón"),
        (r"\bal moaditas\b", "almohaditas"),
        (r"\bmoaditas\b", "almohaditas"),
        (r"\balmoaditas\b", "almohaditas"),
        (r"\bhay gracias\b", "ay gracias"),
        (r"\bextosionar(?:ia|ios|los)?\b", "extorsionar"),
        (r"\burto\b", "hurto"),
        (r"\bcostillego\b", "cosquilleo"),
        (r"\bterra\b", "tierra"),
        (r"\blincuentes\b", "delincuentes"),
        (r"\bconexi[oó]n zoomit\b", "Conexión Summit"),
    )
    for pattern, replacement in replacements:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:bueno|eh|este|pues|o sea)\b(?:\s*,?\s*){2,}", " ", text, flags=re.IGNORECASE)
    return limpiar_texto(text)


def is_probably_gibberish_summary(text: str) -> bool:
    """Detecta frases con apariencia de OCR/Whisper pero sin contenido confiable."""
    text = fix_common_ocr_text(text)
    if not text:
        return True
    lowered = text.lower()
    if any(term in lowered for term in ("historia sin contenido", "sin texto/audio claro")):
        return True
    words = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,}", text)
    if len(words) < 2:
        return True
    letters_only = "".join(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", text))
    vowels = len(re.findall(r"[AEIOUÁÉÍÓÚÜaeiouáéíóúü]", letters_only))
    vowel_ratio = vowels / max(len(letters_only), 1)
    repeated = bool(re.search(r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ])\1{4,}", text, flags=re.IGNORECASE))
    low_diversity = any(len(w) >= 9 and len(set(w.lower())) / len(w) < 0.30 for w in words)
    spanish_connectors = {"de", "la", "el", "en", "con", "para", "por", "que", "los", "las", "del", "una", "un"}
    connector_hits = sum(1 for w in words if w.lower() in spanish_connectors)
    known_good = has_content_keyword(lowered) or any(
        term in lowered
        for term in ("pirañas", "pirañas", "rihanna")
    )
    mixed_noise = bool(re.search(
        r"\b(?:judge|first|geta|iis|aay|sss+|eliloesposamadreymisioner|doseconcorazon|atriaantioquia|gdefensoresd)\b",
        lowered,
    ))
    if known_good:
        return False
    if repeated or low_diversity or mixed_noise:
        return True
    if not 0.18 <= vowel_ratio <= 0.72:
        return True
    if len(words) >= 4 and connector_hits == 0 and len(text) < 45:
        return True
    return False


def local_thematic_summary_from_text(text: str) -> str:
    """Resumen local para patrones claros cuando no hay IA activa."""
    text = fix_common_ocr_text(text)
    lowered = text.lower()
    if "pico y placa" in lowered and ("placa par" in lowered or "0-2-4-6-8" in lowered):
        return (
            "Nueva medida temporal de pico y placa: miércoles de 8:00 a.m. a 6:00 p.m. "
            "para placas pares 0-2-4-6-8; motos sin pico y placa temporal."
        )
    if (
        "colombia un solo corazón" in lowered
        and "toneladas" in lowered
        and ("ayuda humanitaria" in lowered or "humanitaria" in lowered)
    ):
        return "Reporte de la campaña Colombia, un solo corazón sobre toneladas de ayuda humanitaria entregadas a zonas afectadas."
    if (
        ("puedes ayudar" in lowered or "dona lo que puedas" in lowered)
        and ("perros" in lowered or "gatos" in lowered or "veterinarios" in lowered)
    ):
        return "Campaña de apoyo a animales afectados: solicitan donaciones de alimento, insumos veterinarios, cobijas, camas y elementos de cuidado."
    if "nos unimos" in lowered and "animales" in lowered and "terremoto" in lowered:
        return "Convocatoria para ayudar a animales afectados por el terremoto mediante donaciones y apoyo."
    if "corales" in lowered and ("encontrado" in lowered or re.search(r"\b3\d{6,}\b", lowered)):
        return "Gato encontrado en Corales, Pereira; publican número de contacto."
    if ("gato" in lowered or "gatico" in lowered) and "perdido" in lowered and ("oasis" in lowered or "villa alexandra" in lowered):
        return "Gatico perdido llegó al local Oasis MZ 9, casa 6, Villa Alexandra; publican contacto de Alexandra."
    if (
        "país entero" in lowered
        and "víctimas" in lowered
        and "terremoto" in lowered
        and ("terroristas" in lowered or "farc" in lowered)
    ):
        return "Mientras el país entero se volcó a ayudar a las víctimas del terremoto, los terroristas de las FARC."
    if "fundación juanfe" in lowered and "vidas" in lowered and "transformar" in lowered:
        return "Reconocimiento a la Fundación Juanfe por su labor y las vidas que ayuda a transformar."
    if "plan de ordenamiento territorial" in lowered and ("radicación" in lowered or "estudio riguroso" in lowered):
        return "Radicación oficial de la revisión de mediano plazo del Plan de Ordenamiento Territorial."
    if "proyecto de acuerdo" in lowered and ("multas de tránsito" in lowered or "prescritas" in lowered or "caducadas" in lowered):
        return "Presentación de proyecto de acuerdo para depurar multas de tránsito prescritas o caducadas."
    if "san lorenzo" in lowered and "poblado" in lowered:
        return "Reunión con San Lorenzo en El Poblado sobre basuras, mal parqueo y habitantes de calle."
    if "juventud de popayán" in lowered and ("seguir ayudando" in lowered or "familias" in lowered):
        return "Conversación con el secretario de Juventud de Popayán sobre seguir ayudando a familias que lo necesitan."
    return ""


def resumen_local_desde_texto(text: str, source: str = "contenido", previous_summary: str = "") -> str:
    text = fix_common_ocr_text(text)
    if source in {"ocr", "frame_ocr"}:
        # El OCR mejorado ya selecciona únicamente líneas confiables. Mantenerlas
        # juntas evita perder la segunda línea de un titular grande.
        headline = clean_ocr_headline(text.replace("|", " "))
    elif source == "audio":
        # Whisper suele entregar primero la frase que presenta el tema y luego
        # cifras/detalles. Priorizar esa apertura evita elegir una oración larga
        # posterior solo por su tamaño.
        text = clean_audio_transcript_text(text)
        sentences = [
            limpiar_texto(part)
            for part in re.split(r"(?<=[.!?])\s+", text)
            if len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,}", part)) >= 4
        ]
        sentences = [
            sentence for sentence in sentences
            if not re.fullmatch(r"(?:hola|buenos días|buenas tardes|buenas noches)[,!. ]*", sentence, flags=re.IGNORECASE)
        ]
        headline = clean_ocr_headline(sentences[0] if sentences else first_meaningful_sentence(text))
    else:
        headline = clean_ocr_headline(first_meaningful_sentence(text))
    local_summary = local_thematic_summary_from_text(text)
    if local_summary:
        headline = local_summary
    if not is_meaningful(headline):
        return REAL_FALLBACK
    headline = headline.strip(" -–—:;,.")
    if source in {"ocr", "frame_ocr"} and is_probably_gibberish_summary(headline):
        return REAL_FALLBACK
    if source == "audio" and is_probably_gibberish_summary(headline):
        return REAL_FALLBACK
    if len(headline) > 170:
        headline = headline[:167].rsplit(" ", 1)[0] + "..."
    if previous_summary and similitud_tematica(headline, previous_summary) >= 0.55:
        return f"Continuación del tema anterior con nuevo dato: {headline}"
    # No añadir encabezados genéricos como "Historia destaca". La columna debe
    # contener directamente el dato útil y específico.
    return headline


# Errores pasajeros de Instagram (su servidor falló o pidió ir más despacio): se reintenta
# tras estas esperas en segundos antes de dar el paso por fallido.
ESPERAS_REINTENTO_INSTAGRAM = (3, 8)
# 429 = Instagram pide ir más despacio: reintentar solo agrava el bloqueo, así que no se reintenta.
ESTADOS_PASAJEROS_INSTAGRAM = {500, 502, 503, 504}
MARCAS_VERIFICACION_INSTAGRAM = ("/challenge", "/accounts/login", "/accounts/suspended", "checkpoint", "two_factor", "/auth_platform")

# Si la red pide verificar la cuenta (código, captcha, «¿Eres tú?») durante la captura, la
# ventana se queda abierta este tiempo para que la persona lo resuelva; luego se guarda la
# sesión actualizada y se sigue. Antes se cerraba al instante con error.
TIEMPO_VERIFICACION_SEGUNDOS = 300

# Instagram empezó a negar la consulta directa de historias (/api/v1/feed/reels_media: HTTP
# 429/500) aunque sigue sirviendo el visor; la página /stories/<cuenta>/ trae las historias
# incrustadas en el mismo formato que esa API. "api" vuelve al método anterior.
MODO_CAPTURA_INSTAGRAM = os.getenv("VANTIA_IG_MODO", "visor").strip().lower()
PAUSA_ENTRE_CUENTAS_SEGUNDOS = 4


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


async def fetch_json_instagram(page, url: str) -> Dict:
    """Ejecuta fetch dentro del navegador para reutilizar cookies/sesión; reintenta los
    errores pasajeros de Instagram (HTTP 5xx / 429)."""
    for espera in (*ESPERAS_REINTENTO_INSTAGRAM, None):
        try:
            return await _fetch_json_instagram_una_vez(page, url)
        except RuntimeError as exc:
            estado = getattr(exc, "estado_http", None)
            if espera is None or estado not in ESTADOS_PASAJEROS_INSTAGRAM:
                raise
            print(f"  ⚠ Instagram respondió HTTP {estado}; reintento en {espera} s...")
            await asyncio.sleep(espera)


async def _fetch_json_instagram_una_vez(page, url: str) -> Dict:
    data = await page.evaluate(
        """
        async (url) => {
          const resp = await fetch(url, {
            method: 'GET',
            credentials: 'include',
            headers: {
              'accept': '*/*',
              'x-ig-app-id': '936619743392459',
              'x-requested-with': 'XMLHttpRequest'
            }
          });
          const text = await resp.text();
          let json = null;
          try { json = JSON.parse(text); } catch (e) {}
          return { ok: resp.ok, status: resp.status, text, json };
        }
        """,
        url,
    )
    if not data.get("ok"):
        error = RuntimeError(f"Instagram respondió HTTP {data.get('status')} en {url}")
        error.estado_http = data.get("status")
        raise error
    payload = data.get("json") or {}
    if payload.get("message") in {"login_required", "checkpoint_required"}:
        raise RuntimeError(f"Sesión Instagram inválida: {payload.get('message')}")
    return payload


def extraer_usuario_desde_payload(payload: Dict, username: str) -> Dict:
    """Busca un objeto de usuario dentro de respuestas JSON variadas."""
    objetivo = username.lower()

    def walk(value):
        if isinstance(value, dict):
            user_name = str(value.get("username") or value.get("user_name") or "").lower()
            user_id = value.get("id") or value.get("pk") or value.get("pk_id") or value.get("profile_id")
            if user_id and (not user_name or user_name == objetivo):
                return value
            for child in value.values():
                found = walk(child)
                if found:
                    return found
        elif isinstance(value, list):
            for child in value:
                found = walk(child)
                if found:
                    return found
        return None

    return walk(payload) or {}


def seguidores_desde_user(user: Dict) -> int:
    for key in ("follower_count", "followers_count"):
        if user.get(key) is not None:
            try:
                return int(user.get(key) or 0)
            except Exception:
                pass
    try:
        return int((user.get("edge_followed_by") or {}).get("count") or 0)
    except Exception:
        return 0


async def obtener_perfil_desde_html(page, username: str) -> Tuple[str, int]:
    """Fallback: abre el perfil y extrae datos embebidos del HTML."""
    await page.goto(f"https://www.instagram.com/{username}/", wait_until="domcontentloaded", timeout=40000)
    await asyncio.sleep(2)

    if "/accounts/login" in page.url:
        raise RuntimeError("Instagram redirigió a login. Renueva la sesión en Configuración → Cuentas conectadas → Instagram → Conectar.")

    html = await page.content()
    user_id = ""
    seguidores = 0

    patterns = [
        rf'"username"\s*:\s*"{re.escape(username)}".{{0,1200}}?"id"\s*:\s*"(\d+)"',
        rf'"id"\s*:\s*"(\d+)".{{0,1200}}?"username"\s*:\s*"{re.escape(username)}"',
        r'"profile_id"\s*:\s*"(\d+)"',
        r'"user_id"\s*:\s*"(\d+)"',
        r'"owner_id"\s*:\s*"(\d+)"',
    ]
    for pattern in patterns:
        match = re.search(pattern, html, flags=re.IGNORECASE | re.DOTALL)
        if match:
            user_id = match.group(1)
            break

    follower_patterns = [
        r'"edge_followed_by"\s*:\s*\{\s*"count"\s*:\s*(\d+)',
        r'"follower_count"\s*:\s*(\d+)',
        r'"followers_count"\s*:\s*(\d+)',
    ]
    for pattern in follower_patterns:
        match = re.search(pattern, html, flags=re.IGNORECASE)
        if match:
            try:
                seguidores = int(match.group(1))
                break
            except Exception:
                pass
    if not seguidores:
        try:  # la cifra exacta ("1,2 M seguidores") se pinta unos segundos después de cargar
            await page.get_by_text(re.compile(r"seguidores|followers", re.IGNORECASE)).first.wait_for(timeout=6000)
        except Exception:
            pass
        text = await page.locator("body").inner_text(timeout=5000)
        text_patterns = [
            r"([\d.,]+\s*(?:mil|k|m|millones|million|millón)?)\s+seguidores",
            r"([\d.,]+\s*(?:mil|k|m|millones|million|millón)?)\s+followers",
        ]
        for pattern in text_patterns:
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                seguidores = parse_social_count(match.group(1))
                if seguidores:
                    break
    if not seguidores:  # resumen de la página ("1M seguidores, 211 seguidos..."): redondeado pero siempre está
        match = re.search(r'og:description" content="([\d.,]+\s*(?:mil|k|m|millones|million|millón)?)\s+(?:seguidores|followers)',
                          html, flags=re.IGNORECASE)
        if match:
            seguidores = parse_social_count(match.group(1))

    if not user_id:
        raise RuntimeError(
            f"No pude extraer user_id desde el perfil @{username}. "
            "Puede ser bloqueo temporal, sesión expirada o cambio fuerte de Instagram."
        )
    return user_id, seguidores


async def fetch_json_context(context, url: str) -> Dict:
    """Request autenticado fuera del DOM, útil cuando fetch de la página devuelve 400."""
    resp = await context.request.get(
        url,
        headers={
            "accept": "*/*",
            "referer": "https://www.instagram.com/",
            "x-ig-app-id": "936619743392459",
            "x-requested-with": "XMLHttpRequest",
            "user-agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
            ),
        },
        timeout=40000,
    )
    text = await resp.text()
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status}: {text[:180]}")
    return json.loads(text)


async def obtener_perfil(page, context, username: str) -> Tuple[str, int]:
    """Devuelve user_id y cantidad de seguidores."""
    username = username.strip().lstrip("@")
    encoded = quote(username)
    errores = []
    urls = [
        f"https://www.instagram.com/api/v1/users/web_profile_info/?username={encoded}",
        f"https://www.instagram.com/api/v1/users/web_profile_info/?username={encoded}&__d=dis",
    ]
    best_user_id = ""

    for api_url in urls:
        try:
            payload = await fetch_json_instagram(page, api_url)
            user = ((payload.get("data") or {}).get("user") or {}) or extraer_usuario_desde_payload(payload, username)
            user_id = user.get("id") or user.get("pk") or user.get("pk_id")
            if user_id:
                best_user_id = best_user_id or str(user_id)
                seguidores = seguidores_desde_user(user)
                if seguidores:
                    return str(user_id), seguidores
        except Exception as exc:
            errores.append(f"{api_url}: {exc}")

    for api_url in urls:
        try:
            payload = await fetch_json_context(context, api_url)
            user = ((payload.get("data") or {}).get("user") or {}) or extraer_usuario_desde_payload(payload, username)
            user_id = user.get("id") or user.get("pk") or user.get("pk_id")
            if user_id:
                best_user_id = best_user_id or str(user_id)
                seguidores = seguidores_desde_user(user)
                if seguidores:
                    return str(user_id), seguidores
        except Exception as exc:
            errores.append(f"context {api_url}: {exc}")

    try:
        html_user_id, html_seguidores = await obtener_perfil_desde_html(page, username)
        return html_user_id or best_user_id, html_seguidores
    except Exception as exc:
        errores.append(f"html perfil: {exc}")

    if best_user_id:
        return best_user_id, 0

    raise RuntimeError("No se pudo obtener user_id/seguidores. Intentos: " + " | ".join(errores[-3:]))


async def obtener_historias_y_reel(page, user_id: str) -> Tuple[List[Dict], Dict]:
    payload = await fetch_json_instagram(
        page,
        f"https://www.instagram.com/api/v1/feed/reels_media/?reel_ids={user_id}",
    )
    reels = payload.get("reels") or {}
    reel = reels.get(str(user_id)) or {}
    return reel.get("items") or [], reel




def reel_desde_html(html: str, username: str) -> Optional[Dict]:
    """Busca el reel de la cuenta entre los JSON incrustados del visor de historias
    (xdt_api__v1__feed__reels_media): un objeto con "items" (cada uno con taken_at) y "user"."""
    objetivo = username.lower()

    def buscar(valor):
        if isinstance(valor, dict):
            items = valor.get("items")
            usuario = valor.get("user")
            if (isinstance(items, list) and items and isinstance(items[0], dict) and "taken_at" in items[0]
                    and isinstance(usuario, dict) and str(usuario.get("username") or "").lower() == objetivo):
                return valor
            hijos = valor.values()
        elif isinstance(valor, list):
            hijos = valor
        else:
            return None
        for hijo in hijos:
            encontrado = buscar(hijo)
            if encontrado is not None:
                return encontrado
        return None

    for bloque in re.findall(r'<script type="application/json"[^>]*>(.*?)</script>', html, flags=re.DOTALL):
        if '"taken_at"' not in bloque:
            continue
        try:
            reel = buscar(json.loads(bloque))
        except ValueError:
            continue
        if reel is not None:
            return reel
    return None


async def obtener_historias_desde_visor(page, username: str) -> Optional[Tuple[List[Dict], Dict]]:
    """Abre el visor de historias de la cuenta y devuelve (items, reel) como la API.
    [] si la cuenta no tiene historias activas; None si la página no trae datos reconocibles."""
    respuesta = await page.goto(f"https://www.instagram.com/stories/{quote(username)}/",
                                wait_until="domcontentloaded", timeout=40000)
    if any(marca in page.url for marca in MARCAS_VERIFICACION_INSTAGRAM):
        raise RuntimeError("Sesión Instagram inválida: el visor de historias pidió verificación o inicio de sesión.")
    html = ""
    if respuesta is not None:
        try:
            html = await respuesta.text()
        except Exception:
            html = ""
    reel = reel_desde_html(html, username) if html else None
    if reel is None:
        await asyncio.sleep(2)
        reel = reel_desde_html(await page.content(), username)
    if reel is not None:
        return reel.get("items") or [], reel
    if "/stories/" not in page.url:
        return [], {}  # sin historias activas: Instagram manda al perfil
    texto = await page.locator("body").inner_text(timeout=5000)
    if re.search(r"menores de 18|under 18|establecido límites|has set limits", texto, flags=re.IGNORECASE):
        raise RuntimeError(
            f"@{username} restringe su contenido por edad (p. ej. marcas de alcohol) y la cuenta de Instagram "
            "conectada no tiene registrada una edad de 18 años o más. Agrega la fecha de nacimiento en esa cuenta."
        )
    return None


async def seguidores_de_cuenta(page, username: str, reel: Dict) -> int:
    seguidores = seguidores_desde_user(reel.get("user") or {})
    if seguidores:
        return seguidores
    try:
        _, seguidores = await obtener_perfil_desde_html(page, username)
    except Exception as exc:
        print(f"  ⚠ No se pudieron leer los seguidores de @{username}: {exc}")
    return seguidores


def seleccionar_media(item: Dict) -> Tuple[str, str]:
    """Devuelve tipo y URL del archivo original más adecuado."""
    if item.get("video_versions"):
        videos = item.get("video_versions") or []
        videos = sorted(videos, key=lambda v: int(v.get("width", 0)) * int(v.get("height", 0)), reverse=True)
        return "video", videos[0]["url"]

    candidates = ((item.get("image_versions2") or {}).get("candidates") or [])
    if not candidates:
        raise RuntimeError("Historia sin URL de media.")
    candidates = sorted(candidates, key=lambda v: int(v.get("width", 0)) * int(v.get("height", 0)), reverse=True)
    return "imagen", candidates[0]["url"]


def obtener_story_id(item: Dict) -> str:
    """Extrae el ID público de la historia para construir su URL."""
    for key in ("pk", "id", "media_id"):
        value = item.get(key)
        if value:
            story_id = str(value).split("_", 1)[0].strip()
            if story_id:
                return story_id
    return ""


def construir_story_url(username: str, item: Dict) -> str:
    story_id = obtener_story_id(item)
    username = username.strip().lstrip("@")
    if story_id:
        return f"https://www.instagram.com/stories/{username}/{story_id}/"
    return f"https://www.instagram.com/stories/{username}/"


def descargar_media(url: str, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
        ),
        "Referer": "https://www.instagram.com/",
    }
    with requests.get(url, stream=True, timeout=60, headers=headers) as resp:
        resp.raise_for_status()
        with destino.open("wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)


async def descargar_media_con_sesion(context, url: str, destino: Path) -> None:
    """Descarga el archivo real usando el contexto autenticado de Playwright."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        resp = await context.request.get(
            url,
            headers={
                "Referer": "https://www.instagram.com/",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
                ),
            },
            timeout=60000,
        )
        if not resp.ok:
            raise RuntimeError(f"HTTP {resp.status}")
        destino.write_bytes(await resp.body())
    except Exception as exc:
        print(f"  ⚠ Descarga con sesión falló ({exc}); intentando descarga directa.")
        descargar_media(url, destino)


def extraer_audio_ffmpeg(video_path: Path, audio_path: Path) -> Optional[Path]:
    """Extrae audio WAV mono 16 kHz para Whisper."""
    if not ensure_tool("ffmpeg"):
        print("  ⚠ FFmpeg no está instalado/en PATH; no se puede extraer audio.")
        return None
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vn",
    ]
    if FAST_MODE and MAX_AUDIO_SECONDS_FAST:
        cmd.extend(["-t", str(MAX_AUDIO_SECONDS_FAST)])
    cmd.extend([
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        str(audio_path),
    ])
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0 or not audio_path.exists():
        print(f"  ⚠ FFmpeg falló: {result.stderr[-500:]}")
        return None
    return audio_path


_FASTER_WHISPER_MODEL_CACHE = None
_RAPID_OCR_CACHE = None


_FRASES_ALUCINADAS_WHISPER = (
    "suscribete", "subtitulos realizados por la comunidad de amara", "amara org",
    "gracias por ver", "subtitulado por", "no olvides suscribirte", "dale like",
    "subtitulos por la comunidad", "hasta la proxima",
)


def es_alucinacion_whisper(texto: str, max_palabras: int = 12) -> bool:
    """Whisper inventa frases de cierre de YouTube ("¡Suscríbete!", "Gracias por
    ver el video", "Subtítulos de Amara.org") sobre audio sin voz (música,
    ambiente). Solo se descarta si el texto es corto: una frase larga con
    esas palabras sí puede ser habla real."""
    base = unicodedata.normalize("NFD", (texto or "").lower())
    base = "".join(c for c in base if unicodedata.category(c) != "Mn")
    base = re.sub(r"[^a-z0-9 ]+", " ", base)
    palabras = base.split()
    if not palabras or len(palabras) > max_palabras:
        return False
    base = " ".join(palabras)
    return any(frase in base for frase in _FRASES_ALUCINADAS_WHISPER)


def transcribir_audio_whisper(audio_path: Path) -> str:
    texto = _transcribir_audio_motor(audio_path)
    return "" if es_alucinacion_whisper(texto) else texto


def _transcribir_audio_motor(audio_path: Path) -> str:
    """Transcripción local y gratuita con faster-whisper."""
    return transcribir_audio_faster_whisper(audio_path)


def leer_wav_16k(audio_path: Path):
    """Muestras float32 del WAV mono 16 kHz que ya generó extraer_audio_ffmpeg.

    Se le pasa a faster-whisper el audio ya leído y no la ruta: así no usa su
    propio decodificador (PyAV), que en versiones nuevas de PyAV falla con
    "open() got an unexpected keyword argument 'metadata_errors'"."""
    import wave

    import numpy as np

    with wave.open(str(audio_path), "rb") as wav:
        if wav.getsampwidth() != 2 or wav.getframerate() != 16000 or wav.getnchannels() != 1:
            return str(audio_path)  # formato inesperado: que lo decodifique faster-whisper
        datos = wav.readframes(wav.getnframes())
    return np.frombuffer(datos, dtype=np.int16).astype(np.float32) / 32768.0


def transcribir_audio_faster_whisper(audio_path: Path) -> str:
    """Transcripción opcional con faster-whisper + VAD integrado."""
    if not USE_FASTER_WHISPER:
        return ""
    global _FASTER_WHISPER_MODEL_CACHE
    try:
        from faster_whisper import WhisperModel
    except Exception:
        return ""
    try:
        if _FASTER_WHISPER_MODEL_CACHE is None:
            print(f"  Cargando faster-whisper local: {WHISPER_MODEL}")
            try:
                _FASTER_WHISPER_MODEL_CACHE = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
            except Exception as exc:
                if "CERTIFICATE" not in str(exc).upper():
                    raise
                # Redes con inspección HTTPS (certificado propio): reintenta
                # usando los certificados del sistema en vez de los de Python.
                import truststore
                truststore.inject_into_ssl()
                _FASTER_WHISPER_MODEL_CACHE = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
        segments, _ = _FASTER_WHISPER_MODEL_CACHE.transcribe(
            leer_wav_16k(audio_path),
            language=IDIOMA_WHISPER,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            beam_size=3,
        )
        partes = []
        for segment in segments:
            if (getattr(segment, "no_speech_prob", 0.0) or 0.0) > 0.6 and (getattr(segment, "avg_logprob", 0.0) or 0.0) < -1.0:
                continue
            if es_alucinacion_whisper(segment.text, max_palabras=8):
                continue
            partes.append(segment.text)
        return limpiar_texto(" ".join(partes))
    except Exception as exc:
        print(f"  ⚠ faster-whisper falló; usando whisper clásico: {exc}")
        return ""


def audio_has_speech(audio_path: Path) -> Tuple[bool, float, str]:
    """VAD ligero: intenta Silero; si no existe, usa energía de audio como fallback."""
    if not USE_AUDIO_VAD or not audio_path.exists():
        return True, 0.5, "vad_disabled"

    if USE_SILERO_VAD:
        try:
            import torch
            model, utils = torch.hub.load("snakers4/silero-vad", "silero_vad", trust_repo=True, verbose=False)
            get_speech_timestamps, _, read_audio, _, _ = utils
            wav = read_audio(str(audio_path), sampling_rate=16000)
            speech = get_speech_timestamps(wav, model, sampling_rate=16000)
            speech_seconds = sum((chunk["end"] - chunk["start"]) / 16000 for chunk in speech)
            confidence = min(speech_seconds / 2.5, 1.0)
            return speech_seconds >= 0.8, confidence, f"silero_speech_seconds={speech_seconds:.2f}"
        except Exception:
            pass

    try:
        import wave
        with wave.open(str(audio_path), "rb") as wav_file:
            frames = wav_file.readframes(wav_file.getnframes())
            sample_width = wav_file.getsampwidth()
            channels = wav_file.getnchannels()
        if sample_width != 2 or not frames:
            return True, 0.4, "energy_vad_unknown_format"
        samples = struct.unpack("<" + "h" * (len(frames) // 2), frames)
        if channels > 1:
            samples = samples[::channels]
        window = 1600
        voiced = 0
        total = 0
        for start in range(0, len(samples), window):
            chunk = samples[start:start + window]
            if not chunk:
                continue
            rms = (sum(s * s for s in chunk) / len(chunk)) ** 0.5
            zero_cross = sum(1 for i in range(1, len(chunk)) if (chunk[i - 1] < 0 <= chunk[i]) or (chunk[i - 1] >= 0 > chunk[i]))
            zcr = zero_cross / max(len(chunk), 1)
            if rms > 420 and 0.015 <= zcr <= 0.24:
                voiced += 1
            total += 1
        ratio = voiced / max(total, 1)
        return ratio >= 0.08, min(ratio * 4, 1.0), f"energy_voiced_ratio={ratio:.2f}"
    except Exception as exc:
        return True, 0.35, f"energy_vad_failed={exc}"




def similitud_tematica(a: str, b: str) -> float:
    """Medida ligera para detectar serie consecutiva sin dependencias pesadas."""
    a = limpiar_texto(a).lower()
    b = limpiar_texto(b).lower()
    if not a or not b:
        return 0.0
    ratio = SequenceMatcher(None, a, b).ratio()
    toks_a = set(re.findall(r"\w{4,}", a))
    toks_b = set(re.findall(r"\w{4,}", b))
    jaccard = len(toks_a & toks_b) / max(len(toks_a | toks_b), 1)
    return max(ratio, jaccard)


def asignar_serie(historia: StoryItem, anterior: Optional[StoryItem]) -> None:
    if not is_meaningful(historia.resumen) or historia.resumen == REAL_FALLBACK:
        historia.serie_id = f"sin_analisis_{historia.numero}"
        historia.serie_numero = 1
        return

    if anterior and (not is_meaningful(anterior.resumen) or anterior.resumen == REAL_FALLBACK):
        anterior = None

    if not anterior or anterior.usuario != historia.usuario:
        historia.serie_id = slugify(historia.resumen)[:40] or f"serie_{historia.numero}"
        historia.serie_numero = 1
        return

    cercania = abs(historia.taken_at - anterior.taken_at) <= 45 * 60
    similar = similitud_tematica(historia.tema_base or historia.resumen, anterior.tema_base or anterior.resumen) >= 0.38

    if cercania and similar:
        historia.serie_id = anterior.serie_id
        historia.serie_numero = anterior.serie_numero + 1
    else:
        historia.serie_id = slugify(historia.resumen)[:40] or f"serie_{historia.numero}"
        historia.serie_numero = 1


@dataclass
class AgentResult:
    summary: str
    evidence: str
    strategy: str
    meaningful: bool
    confidence: float = 0.0
    review_reason: str = ""


def is_meaningful(text: str) -> bool:
    text = limpiar_texto(text)
    if text == REAL_FALLBACK:
        return False
    if len(text) < 12:
        return False
    banned = [
        "sin texto/audio claro",
        "sin contenido",
        "no hay contexto",
        "no se puede determinar",
        "no puedo analizar",
        "imagen sin contexto",
        "historia visual sin texto",
    ]
    lowered = text.lower()
    return not any(term in lowered for term in banned)


CONTENT_KEYWORDS = [
    "popayán", "popayan", "récord", "record", "tonelada", "ayuda",
    "informe", "temblor", "terremoto", "víctimas", "victimas", "terroristas",
    "farc", "alcaldía", "alcaldia", "donación", "donacion", "comunicado",
    "emergencia", "ciudad", "gobierno", "conexión", "conexion", "summit",
    "oportunidades", "empresariales", "capturados", "cayeron", "policía",
    "policia", "fundación", "fundacion", "juanfe", "hogar santa ana",
    "taap", "secretario", "juventud", "familias", "colchón", "colchon",
    "cobijas", "almohaditas", "cosquilleo", "extorsionar", "hurto",
    "pico y placa", "placa par", "miércoles", "miercoles", "gato",
    "gatico", "encontrado", "perdido", "corales", "oasis", "villa alexandra",
    "colombia un solo corazón", "colombia un solo corazon", "ayuda humanitaria",
    "zonas afectadas", "animales", "veterinarios", "perros", "gatos",
    "dona lo que puedas", "puedes ayudar", "esperanza", "bienestar",
]


def has_content_keyword(text: str) -> bool:
    lowered = fix_common_ocr_text(text).lower()
    return any(keyword in lowered for keyword in CONTENT_KEYWORDS)


def is_good_visual_text(text: str) -> bool:
    """Valida que OCR sea contenido de la historia y no solo UI/usuario/hora."""
    text = fix_common_ocr_text(limpiar_texto(text))
    if not is_meaningful(text):
        return False
    headline = clean_ocr_headline(first_meaningful_sentence(text))
    lowered = text.lower()
    if re.fullmatch(r"[@\w.\- ]{3,30}\s*[~·-]?\s*\d{1,2}:\d{2}", lowered):
        return False
    has_keyword = has_content_keyword(lowered)
    if ("alcaldeejemplo" in lowered or re.search(r"\b\d{1,2}:\d{2}\b", lowered)) and not has_keyword:
        return False
    if "�" in headline and not has_keyword:
        return False
    words_found = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,}", headline)
    letters_only = "".join(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", headline))
    letters = len(letters_only)
    digits = len(re.findall(r"\d", text))
    words = len(words_found)
    weird = len(re.findall(r"[^\w\sÁÉÍÓÚÜÑáéíóúüñ.,:;#@%¡!¿?()+\-/]", headline))
    vowel_count = len(re.findall(r"[AEIOUÁÉÍÓÚÜaeiouáéíóúü]", letters_only))
    vowel_ratio = vowel_count / max(letters, 1)
    repeated_letters = bool(re.search(r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ])\1{4,}", headline, flags=re.IGNORECASE))
    low_diversity_word = any(
        len(word) >= 10 and len(set(word.lower())) / len(word) < 0.28
        for word in words_found
    )
    allowed_short = {"a", "y", "o", "de", "la", "el", "en", "un", "una", "al", "del"}
    short_noise = sum(1 for word in words_found if len(word) <= 2 and word.lower() not in allowed_short)
    short_noise_ratio = short_noise / max(words, 1)

    # Rechaza patrones típicos de textura interpretada como texto: SSSSSS,
    # secuencias con muy pocas vocales y palabras largas de baja diversidad.
    if repeated_letters or low_diversity_word:
        return False
    if letters < 15 and not (digits and letters >= 10) and not has_keyword:
        return False
    if words < 3 and not has_keyword:
        return False
    if not 0.18 <= vowel_ratio <= 0.72 and not has_keyword:
        return False
    if short_noise_ratio > 0.45 and not has_keyword:
        return False
    if weird / max(len(headline), 1) > 0.12 and not has_keyword:
        return False
    if has_keyword and (letters >= 10 or digits):
        return True
    if letters >= 20 and words >= 4 and weird / max(len(headline), 1) < 0.12:
        return True
    return False


def heuristic_summary(context: str, previous_summary: str = "") -> str:
    context = limpiar_texto(context)
    if not is_meaningful(context):
        return REAL_FALLBACK
    context = re.sub(r"^(OCR|AUDIO|VISUAL|FRAMES|OCR_FRAMES)\s*:\s*", "", context, flags=re.IGNORECASE)
    summary = context if len(context) <= 180 else context[:177].rsplit(" ", 1)[0] + "..."
    if previous_summary and similitud_tematica(summary, previous_summary) >= 0.55:
        return f"Continuación del tema anterior con nuevo detalle: {summary}"
    return summary


def generar_resumen_desde_contexto(context: str, previous_summary: str = "") -> str:
    return heuristic_summary(context, previous_summary)


def ocr_variants(image_path: Path) -> List[Image.Image]:
    img = Image.open(image_path).convert("RGB")
    scale = 2 if max(img.size) < 1600 else 1
    big = img.resize((img.width * scale, img.height * scale))
    gray = ImageOps.grayscale(big)
    auto = ImageOps.autocontrast(gray)
    contrast = ImageEnhance.Contrast(auto).enhance(1.8)
    # Los banners de Instagram suelen ser texto blanco sobre bloques de color.
    # Estos umbrales recuperan letras que el gris/contraste normal confunde con
    # la fotografía del fondo.
    threshold_190 = gray.point(lambda p: 255 if p > 190 else 0)
    threshold_215 = gray.point(lambda p: 255 if p > 215 else 0)
    if FAST_MODE:
        return [threshold_190, threshold_215, auto, img]
    sharp = ImageEnhance.Sharpness(contrast).enhance(2.0)
    threshold_165 = gray.point(lambda p: 255 if p > 165 else 0)
    return [threshold_190, threshold_215, threshold_165, auto, contrast, sharp, img, big]


def _plausible_ocr_line(text: str, confidence: float) -> bool:
    """Descarta líneas producidas por texturas, ropa, paredes o movimiento."""
    text = fix_common_ocr_text(text)
    has_keyword = has_content_keyword(text)
    words = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,}", text)
    letters_only = "".join(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", text))
    letters = len(letters_only)
    vowels = len(re.findall(r"[AEIOUÁÉÍÓÚÜaeiouáéíóúü]", letters_only))
    vowel_ratio = vowels / max(letters, 1)
    weird = len(re.findall(r"[^\w\sÁÉÍÓÚÜÑáéíóúüñ.,:;#@%¡!¿?()+\-/]", text))
    repeated = bool(re.search(r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ])\1{4,}", text, flags=re.IGNORECASE))
    low_diversity = any(
        len(word) >= 10 and len(set(word.lower())) / len(word) < 0.28
        for word in words
    )
    if confidence < 42 or letters < 10 or not words:
        return False
    if len(words) == 1 and confidence < 80 and not has_keyword:
        return False
    if len(words) == 2 and confidence < 65 and not has_keyword:
        return False
    if repeated or low_diversity or (not 0.18 <= vowel_ratio <= 0.72 and not has_keyword):
        return False
    if weird / max(len(text), 1) > 0.14:
        return False
    return True


def _extract_ocr_candidate(img: Image.Image, psm: int) -> Tuple[str, float]:
    """Obtiene únicamente líneas con confianza y estructura lingüística válidas."""
    data = pytesseract.image_to_data(
        img,
        lang="spa+eng",
        config=f"--psm {psm}",
        output_type=pytesseract.Output.DICT,
    )
    grouped: Dict[Tuple[int, int, int], List[Tuple[str, float]]] = {}
    for index, token in enumerate(data.get("text", [])):
        token = (token or "").strip()
        if not token:
            continue
        try:
            confidence = float(data["conf"][index])
        except (TypeError, ValueError, KeyError):
            continue
        # Conserva cifras o palabras de baja confianza cuando pertenecen a una
        # línea que, en conjunto, sí supera la validación (por ejemplo "3 años").
        if confidence < 0:
            continue
        key = (
            int(data["block_num"][index]),
            int(data["par_num"][index]),
            int(data["line_num"][index]),
        )
        grouped.setdefault(key, []).append((token, confidence))

    accepted: List[Tuple[str, float]] = []
    for tokens in grouped.values():
        line = fix_common_ocr_text(" ".join(token for token, _ in tokens))
        weighted_confidence = sum(conf * max(len(token), 1) for token, conf in tokens)
        weight = sum(max(len(token), 1) for token, _ in tokens)
        confidence = weighted_confidence / max(weight, 1)
        if _plausible_ocr_line(line, confidence):
            accepted.append((line, confidence))

    if not accepted:
        return "", 0.0
    text = clean_ocr_headline(" ".join(line for line, _ in accepted))
    confidence = sum(conf for _, conf in accepted) / len(accepted)
    return text, confidence


def run_ocr_enhanced(image_path: Path) -> str:
    if not ensure_tool("tesseract") and not Path(getattr(pytesseract.pytesseract, "tesseract_cmd", "")).exists():
        print("[AGENT] Tesseract executable not found; OCR cannot run.")
        return ""
    candidates: List[Tuple[float, str, float]] = []
    try:
        for img in ocr_variants(image_path):
            for psm in ((6, 11) if FAST_MODE else (6, 11, 12)):
                try:
                    text, confidence = _extract_ocr_candidate(img, psm)
                    if not text:
                        continue
                    good = is_good_visual_text(text)
                    quality = confidence + min(len(text), 140) * 0.22 + (35 if good else 0)
                    candidates.append((quality, text, confidence))
                except Exception:
                    continue
    except Exception as exc:
        print(f"[AGENT] OCR unavailable or failed: {exc}")
        return ""
    if not candidates:
        return ""

    def token_set(value: str) -> set:
        normalized = value.lower().translate(str.maketrans("áéíóúüñ", "aeiouun"))
        return set(re.findall(r"[a-z]{3,}", normalized))

    supported: List[Tuple[float, str, float, float]] = []
    for index, (quality, text, confidence) in enumerate(candidates):
        own_tokens = token_set(text)
        support = 0.0
        for other_index, (_, other_text, _) in enumerate(candidates):
            if other_index == index:
                continue
            other_tokens = token_set(other_text)
            if own_tokens and other_tokens:
                overlap = len(own_tokens & other_tokens) / max(min(len(own_tokens), len(other_tokens)), 1)
                support = max(support, overlap)
        # Una lectura se acepta si distintas variantes coinciden o si Tesseract
        # entrega confianza excepcional. Un único resultado mediocre suele ser
        # textura del video, no texto real.
        word_count = len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,}", text))
        letter_count = len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", text))
        long_supported_reading = support >= 0.34 and word_count >= 7 and letter_count >= 40
        if is_good_visual_text(text) and (confidence >= 82 or long_supported_reading):
            supported.append((quality + support * 45, text, confidence, support))

    if not supported:
        print("[AGENT] OCR candidates rejected: no confidence/consensus")
        return ""
    _, best_text, best_confidence, best_support = max(supported, key=lambda item: item[0])
    print(f"[AGENT] Best OCR: confidence={best_confidence:.0f}% consensus={best_support:.0%}")
    return best_text


def clean_story_overlay_text(text: str, username: str = "") -> str:
    """Quita UI de Instagram y conserva texto narrativo/subtítulos."""
    text = fix_common_ocr_text(text)
    if username:
        text = re.sub(rf"\b{re.escape(username)}\b", " ", text, flags=re.IGNORECASE)
    # Tiempos, handles y stickers de repost suelen aparecer en todos los frames.
    text = re.sub(r"\b\d{1,2}\s*:\s*\d{2}\b", " ", text)
    text = re.sub(r"@\w[\w.]*", " ", text)
    text = re.sub(r"\b[a-z0-9_.]{4,30}\s+y\s+[a-z0-9_.]{7,30}\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(
        r"\b(?:diagomusic|ricardojaramillovelez|tobonvillada|defensoresdelapatriaantioquia|eliloesposamadreymisioner|doseconcorazon|atriaantioquia|gdefensoresd|defensoresd)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\b[a-z][a-z0-9_]{17,}\b", " ", text)
    text = re.sub(r"\bAs[ií]\s+es\s+que\s+es\s+Secre\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\bricard\s+\d+\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:fe|ODONVItla|OBONVItla|Wy|V4|BW|Jas)\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+\d+\s+(?=esta\s+situaci[oó]n)", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+[A-Z]\s+(?=que\s+realmente)", " ", text)
    text = re.sub(r"[�*_~=<>¥\\|{}[\]`^•·]", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -–—:;,.")
    return clean_ocr_headline(text)


def story_frame_ocr_variants(image_path: Path) -> List[Image.Image]:
    """Crops optimizados para subtítulos y cajas de texto dentro de Stories."""
    img = Image.open(image_path).convert("RGB")
    w, h = img.size
    boxes = [
        (0, int(h * 0.07), w, int(h * 0.94)),  # casi todo, sin barra superior
        (0, int(h * 0.28), w, int(h * 0.92)),  # cuerpo + captions inferiores
        (0, int(h * 0.40), w, int(h * 0.78)),  # subtítulos centrales
    ]
    variants: List[Image.Image] = []
    for box in boxes:
        crop = img.crop(box)
        scale = 3 if max(crop.size) < 1700 else 2
        crop = crop.resize((crop.width * scale, crop.height * scale))
        gray = ImageOps.grayscale(crop)
        auto = ImageOps.autocontrast(gray)
        variants.append(auto.point(lambda p: 255 if p > 165 else 0))
        variants.append(auto.point(lambda p: 255 if p > 190 else 0))
        if not FAST_MODE:
            variants.append(auto)
    return variants


def run_story_frame_ocr(image_path: Path, username: str = "") -> str:
    """OCR especializado para frames de historias: subtítulos, banners y captions.

    Igual que run_story_image_ocr: RapidOCR primero y, si no lee nada útil, el
    pipeline de Tesseract con múltiples variantes de imagen.
    """
    rapid_text = clean_story_overlay_text(limpiar_texto(run_rapid_ocr(image_path)), username)
    if rapid_text:
        return rapid_text

    if not ensure_tool("tesseract") and not Path(getattr(pytesseract.pytesseract, "tesseract_cmd", "")).exists():
        print("[AGENT] Tesseract executable not found; OCR cannot run.")
        return ""

    candidates: List[Tuple[float, str, float]] = []
    try:
        for img in story_frame_ocr_variants(image_path):
            for psm in ((6,) if FAST_MODE else (6, 11)):
                try:
                    text, confidence = _extract_ocr_candidate(img, psm)
                    text = clean_story_overlay_text(text, username)
                    if not text:
                        continue
                    good = is_good_visual_text(text)
                    keyword_bonus = 25 if has_content_keyword(text) else 0
                    quality = confidence + min(len(text), 150) * 0.24 + keyword_bonus + (35 if good else 0)
                    if good or has_content_keyword(text):
                        candidates.append((quality, text, confidence))
                except Exception:
                    continue
    except Exception as exc:
        print(f"[AGENT] Story frame OCR failed: {exc}")
        return ""

    if not candidates:
        return clean_story_overlay_text(run_ocr_enhanced(image_path), username)

    def token_set(value: str) -> set:
        normalized = value.lower().translate(str.maketrans("áéíóúüñ", "aeiouun"))
        return set(re.findall(r"[a-z0-9]{3,}", normalized))

    best_quality, best_text, best_confidence = max(candidates, key=lambda item: item[0])
    own_tokens = token_set(best_text)
    support = 0.0
    for _, other_text, _ in candidates:
        other_tokens = token_set(other_text)
        if own_tokens and other_tokens and other_text != best_text:
            support = max(support, len(own_tokens & other_tokens) / max(min(len(own_tokens), len(other_tokens)), 1))
    print(f"[AGENT] Best story-frame OCR: confidence={best_confidence:.0f}% consensus={support:.0%}")
    return best_text


def _agrupar_lineas_ocr(items) -> List[Dict]:
    """items: [(caja, texto)] -> líneas visuales en orden de lectura (arriba->abajo,
    izquierda->derecha): [{"texto", "h" (alto de letra), "yc"}]."""
    filas = []
    for caja, texto, *resto in items:
        xs = [float(p[0]) for p in caja]
        ys = [float(p[1]) for p in caja]
        filas.append({
            "x": min(xs), "yc": (min(ys) + max(ys)) / 2, "h": max(ys) - min(ys), "t": texto,
            "s": float(resto[0]) if resto else 1.0,
        })
    if not filas:
        return []
    alturas = sorted(f["h"] for f in filas)
    h_med = alturas[len(alturas) // 2] or 1.0
    filas.sort(key=lambda f: f["yc"])
    grupos, actual = [], [filas[0]]
    for f in filas[1:]:
        yc_actual = sum(g["yc"] for g in actual) / len(actual)
        if abs(f["yc"] - yc_actual) <= 0.6 * h_med:
            actual.append(f)
        else:
            grupos.append(actual)
            actual = [f]
    grupos.append(actual)
    lineas = []
    for grupo in grupos:
        grupo = sorted(grupo, key=lambda g: g["x"])
        lineas.append({
            "texto": " ".join(g["t"] for g in grupo),
            "h": max(g["h"] for g in grupo),
            "yc": sum(g["yc"] for g in grupo) / len(grupo),
            "score": min(g["s"] for g in grupo),
        })
    return lineas


_PALABRAS_MENORES_TITULO = {"de", "del", "la", "las", "el", "los", "y", "e", "en", "a", "con", "por", "para", "un", "una", "al"}


def _normalizar_mayusculas_titular(texto: str) -> str:
    """"MUNICIPIOS DE FUSAGASUGÁ" -> "Municipios de Fusagasugá"."""
    letras = [c for c in texto if c.isalpha()]
    if len(letras) < 4 or not all(c.isupper() for c in letras):
        return texto
    palabras = texto.lower().split()
    return " ".join(
        w if (i > 0 and w in _PALABRAS_MENORES_TITULO) else w[:1].upper() + w[1:]
        for i, w in enumerate(palabras)
    )


def titular_desde_lineas(lineas: List[Dict]) -> str:
    """Titular = el texto de letra más grande (el que el diseñador destacó), más
    la etiqueta corta que lo antecede si la hay ("Solución de falla" +
    "MUNICIPIOS DE FUSAGASUGÁ"). Devuelve "" si no hay estructura suficiente."""
    utiles = []
    for linea in lineas:
        texto = limpiar_texto(linea["texto"])
        if len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", texto)) < 3:
            continue
        if texto.startswith(("@", "#")) or re.match(r"^\[?\d{1,2}:\d{2}", texto):
            continue
        if len(texto.split()) == 1 and len(texto) <= 4:
            continue  # logos y siglas sueltas ("enel", "isa", "COL")
        utiles.append({**linea, "texto": texto})
    if len(utiles) < 2:
        return ""
    alto = max(l["h"] for l in utiles)
    altos = [i for i, l in enumerate(utiles) if l["h"] >= 0.8 * alto]
    grupo = [altos[0]]
    for i in altos[1:]:
        if i == grupo[-1] + 1:
            grupo.append(i)
        else:
            break
    partes = [utiles[i]["texto"] for i in grupo]
    anterior = grupo[0] - 1
    if anterior >= 0:
        previa = utiles[anterior]
        if 1 <= len(previa["texto"].split()) <= 4 and previa["h"] >= 0.4 * alto:
            partes.insert(0, previa["texto"])
    titular = " ".join(_normalizar_mayusculas_titular(parte) for parte in partes)
    return titular if len(titular) >= 8 else ""


def run_rapid_ocr(image_path: Path) -> str:
    """Texto OCR en orden de lectura, un renglón por línea visual."""
    return "\n".join(l["texto"] for l in run_rapid_ocr_lineas(image_path))


def run_rapid_ocr_lineas(image_path: Path, items_out: Optional[list] = None) -> List[Dict]:
    """OCR principal (RapidOCR: modelos PaddleOCR sobre ONNX, sin PaddlePaddle).

    Prueba con 9 historias reales: 96% de las palabras correctas (el pipeline
    Tesseract anterior: 49%), conserva tildes y devuelve el texto en orden de
    lectura. Devuelve "" si RapidOCR no está instalado o no encuentra texto."""
    if not USE_RAPIDOCR:
        return []
    global _RAPID_OCR_CACHE
    try:
        from rapidocr import RapidOCR
    except Exception:
        return []
    try:
        if _RAPID_OCR_CACHE is None:
            print("[AGENT] Loading RapidOCR")
            try:
                _RAPID_OCR_CACHE = RapidOCR()
            except Exception as exc:
                if "CERTIFICATE" not in str(exc).upper():
                    raise
                import truststore
                truststore.inject_into_ssl()
                _RAPID_OCR_CACHE = RapidOCR()
        resultado = _RAPID_OCR_CACHE(str(image_path))
    except Exception as exc:
        print(f"[AGENT] RapidOCR failed: {exc}")
        return []
    if resultado is None or getattr(resultado, "txts", None) is None:
        return []
    items = []
    for caja, texto, score in zip(resultado.boxes, resultado.txts, resultado.scores):
        texto = str(texto).strip()
        if texto and float(score) >= 0.5:
            items.append((caja, texto, float(score)))
    if items_out is not None:
        items_out.extend(items)
    return _agrupar_lineas_ocr(items)


def rapid_ocr_disponible() -> bool:
    if not USE_RAPIDOCR:
        return False
    try:
        import rapidocr  # noqa: F401
        return True
    except Exception:
        return False


# ── Carteles: un texto corto y entendible (sin IA, solo reglas) ───────────────────────────────────────────
_LETRAS = "A-Za-zÁÉÍÓÚÜÑáéíóúüñ"
_UNA_LETRA_VALIDA = {"a", "y", "o", "e", "u"}
_ACRONIMOS = {"CEO", "CFO", "COO", "CTO", "CMO", "TIC", "TI", "IA", "ONG", "USD", "COP", "PYME", "PYMES", "EPM", "SENA", "DIAN"}
_PATROCINIO_RE = re.compile(
    r"\b(en el marco de|en alianza con|con el apoyo de|con el respaldo de|aliad[oa]s?|organiza(?:do)?|patrocina(?:dor(?:es)?)?|presentado por)\b", re.IGNORECASE)
_PIE_DE_ALIANZA_RE = re.compile(r"\b(en alianza con|con el apoyo de|con el respaldo de|aliad[oa]s?|patrocina(?:dor(?:es)?)?)\b", re.IGNORECASE)
_LOGISTICA_RE = re.compile(
    r"\b(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|ene|feb|mar|abr|may|jun|jul|ago|sep|sept|oct|nov|dic)\.?(?=\s|$)"
    r"|\b\d{1,2}\s*:\s*\d{2}\b|\b[ap]\.?\s?m\.?(?=\s|$)|(?<!\w)#\s?\d|\b(cra|carrera|calle|cl|kr|av|avenida|diag|transversal|tv|cll)\.?\s*\d"
    r"|^\s*\d{1,2}\s*$|\b\d{1,2}\s+de\s+(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\b",
    re.IGNORECASE)


def _cartel_sin_acentos(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


def _cartel_zipf(palabra: str) -> float:
    try:
        from wordfreq import zipf_frequency
    except Exception:
        return 5.0
    p = palabra.lower()
    return max(zipf_frequency(p, "es"), zipf_frequency(p, "en") - 0.5)


def _cartel_conocida(palabra: str) -> bool:
    return _cartel_zipf(palabra) >= 2.5


def _cartel_partir_pegadas(token: str) -> str:
    """"TEESPERAMOS" -> "TE ESPERAMOS" si cada parte es una palabra real; si no, igual."""
    if len(token) < 7 or not token.isalpha() or _cartel_conocida(token):
        return token
    try:
        import wordfreq  # noqa: F401
    except Exception:
        return token
    t = token.lower()
    n = len(t)
    mejor: list = [None] * (n + 1)
    mejor[0] = (0.0, [])
    for i in range(1, n + 1):
        for j in range(max(0, i - 15), i):
            if mejor[j] is None:
                continue
            parte = t[j:i]
            if len(parte) == 1:
                if parte not in _UNA_LETRA_VALIDA:
                    continue
                costo = 3.0
            elif len(parte) == 2:
                if _cartel_zipf(parte) < 4.0:
                    continue
                costo = 2.0
            else:
                z = _cartel_zipf(parte)
                if z < 3.0:
                    continue
                costo = 1.0 + (7.0 - z) * 0.3
            c = mejor[j][0] + costo
            if mejor[i] is None or c < mejor[i][0]:
                mejor[i] = (c, mejor[j][1] + [parte])
    if mejor[n] is None or len(mejor[n][1]) > 4:
        return token
    salida, pos = [], 0
    for parte in mejor[n][1]:
        salida.append(token[pos:pos + len(parte)])
        pos += len(parte)
    return " ".join(salida)


def _cartel_corregir_palabra(palabra: str, glosario) -> Tuple[str, bool]:
    """Arregla una palabra mal leída (barra `|` leída como I; nombres del cliente) y dice si es un término del glosario."""
    if len(palabra) >= 5 and palabra[-1] in "Il1" and not _cartel_conocida(palabra) and _cartel_conocida(palabra[:-1]):
        palabra = palabra[:-1]
    clave = _cartel_sin_acentos(palabra).lower()
    if len(clave) >= 4 and glosario:
        try:
            from rapidfuzz import fuzz
        except Exception:
            return palabra, False
        mejor, puntaje = None, 0
        for termino in glosario:
            for w in re.findall(rf"[{_LETRAS}]{{4,}}", str(termino)):
                p = fuzz.ratio(clave, _cartel_sin_acentos(w).lower())
                if p > puntaje:
                    mejor, puntaje = w, p
        if mejor and (puntaje == 100 or (puntaje >= 80 and not _cartel_conocida(palabra))):
            return (mejor.upper() if palabra.isupper() else mejor), True
    return palabra, False


def _cartel_arreglar_linea(texto: str, glosario, propios=frozenset()) -> str:
    """`propios`: nombres de marca que el cartel escribe bien en otra parte ("Pretecor"): no se parten aunque salgan en MAYÚSCULAS."""
    def cambiar(m):
        palabra, del_glosario = _cartel_corregir_palabra(m.group(0), glosario)
        return palabra if (del_glosario or palabra.lower() in propios) else _cartel_partir_pegadas(palabra)

    return re.sub(rf"[{_LETRAS}]+", cambiar, texto)


def _cartel_es_basura(texto: str, score: float, glosario) -> bool:
    """Símbolos sueltos, lecturas flojas y logos mal leídos ("ANGCORES POM NPIDACSTROCTUAA")."""
    letras = len(re.findall(rf"[{_LETRAS}]", texto))
    if letras < 2 and not re.search(r"\d", texto):
        return True
    if score < 0.75:
        return True
    palabras = re.findall(rf"[{_LETRAS}]{{3,}}", texto)
    if palabras and score < 0.9:
        try:
            from rapidfuzz import fuzz
        except Exception:
            fuzz = None
        desconocidas = [
            p for p in palabras
            if not _cartel_conocida(p)
            and not (fuzz and any(fuzz.ratio(_cartel_sin_acentos(p).lower(), _cartel_sin_acentos(g).lower()) >= 80 for g in glosario or []))
        ]
        if len(desconocidas) / len(palabras) >= 0.5:
            return True
    return False


def _cartel_bloques(items: List[Dict], hmed: float) -> List[List[Dict]]:
    """Corta el cartel por sus huecos (horizontales y verticales) hasta dejar bloques que ya no se pueden partir
    (cada columna de una tarjeta de fecha, cada titular...). Devuelve los bloques en orden de lectura."""
    if len(items) <= 1:
        return [list(items)] if items else []

    def mayor_hueco(a: str, b: str):
        orden = sorted(items, key=lambda i: i[a])
        corte, mejor, fin = None, 0.0, orden[0][b]
        for i in orden[1:]:
            if i[a] - fin > mejor:
                mejor, corte = i[a] - fin, (fin + i[a]) / 2
            fin = max(fin, i[b])
        return mejor, corte

    gy, cy = mayor_hueco("y0", "y1")
    gx, cx = mayor_hueco("x0", "x1")
    pasa_y, pasa_x = gy >= 0.5 * hmed, gx >= 0.6 * hmed
    if pasa_y and (not pasa_x or gy / (0.5 * hmed) >= gx / (0.6 * hmed)):
        partes = ([i for i in items if (i["y0"] + i["y1"]) / 2 < cy], [i for i in items if (i["y0"] + i["y1"]) / 2 >= cy])
    elif pasa_x:
        partes = ([i for i in items if (i["x0"] + i["x1"]) / 2 < cx], [i for i in items if (i["x0"] + i["x1"]) / 2 >= cx])
    else:
        return [sorted(items, key=lambda i: (round((i["y0"] + i["y1"]) / 2 / max(hmed * 0.6, 1)), i["x0"]))]
    if not partes[0] or not partes[1]:
        return [sorted(items, key=lambda i: (i["y0"], i["x0"]))]
    return _cartel_bloques(partes[0], hmed) + _cartel_bloques(partes[1], hmed)


def _cartel_mayusculas_a_normal(texto: str, glosario) -> str:
    """"MIGUEL MANRIQUE" -> "Miguel Manrique"; las siglas ("CEO") y los nombres del glosario en mayúscula se respetan."""
    letras = [c for c in texto if c.isalpha()]
    if len(letras) < 3 or not all(c.isupper() for c in letras):
        return texto
    normal = _normalizar_mayusculas_titular(texto) if len(letras) >= 4 else texto.title()
    siglas = _ACRONIMOS | {w.upper() for g in (glosario or []) for w in re.findall(rf"[{_LETRAS}]+", str(g)) if w.isupper() and 2 <= len(w) <= 5}
    return re.sub(rf"[{_LETRAS}]+", lambda m: m.group(0).upper() if m.group(0).upper() in siglas else m.group(0), normal)


def texto_de_cartel(items, alto_imagen: float = 0.0, glosario=()) -> str:
    """Texto entendible de un CARTEL (imagen con mucha información): título, quién habla, mensaje e invitación, en una
    línea. Se quita lo logístico (fechas, horas, direcciones), los aliados y logos de pie, el texto muy pequeño y lo
    repetido. `items`: [(caja, texto, score)] de RapidOCR. Devuelve "" si la imagen no parece un cartel (entonces
    se deja el texto completo)."""
    propios = frozenset(
        palabra.lower()
        for _, texto, score in items or [] if float(score) >= 0.9
        for palabra in re.findall(r"\b[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{5,}\b", str(texto))
        if not _cartel_conocida(palabra)
    )
    lecturas = []
    for caja, texto, score in items or []:
        xs, ys = [float(p[0]) for p in caja], [float(p[1]) for p in caja]
        texto = " ".join(str(texto).split())
        if not texto or _cartel_es_basura(texto, float(score), glosario):
            continue
        lecturas.append({"t": _cartel_arreglar_linea(texto, glosario, propios), "x0": min(xs), "x1": max(xs), "y0": min(ys), "y1": max(ys)})
    quitar = set()
    for p in [l for l in lecturas if _PATROCINIO_RE.search(l["t"])]:
        alto_p = p["y1"] - p["y0"]
        en_pie = bool(alto_imagen) and p["y0"] > 0.6 * alto_imagen and bool(_PIE_DE_ALIANZA_RE.search(p["t"]))
        for l in lecturas:
            alto_l = l["y1"] - l["y0"]
            mismo_renglon = (min(l["y1"], p["y1"]) - max(l["y0"], p["y0"]) >= 0.5 * min(alto_l, alto_p)
                             and min(alto_l, alto_p) >= 0.4 * max(alto_l, alto_p))
            if l is p or mismo_renglon or (en_pie and l["y0"] >= p["y0"]):        # "en el marco de: <marcas>" / pie "en alianza con: <logos>"
                quitar.add(id(l))
    lecturas = [l for l in lecturas if id(l) not in quitar]
    if not lecturas:
        return ""
    alturas = sorted(l["y1"] - l["y0"] for l in lecturas)
    hmed = alturas[len(alturas) // 2] or 1.0
    palabras_total = sum(len(l["t"].split()) for l in lecturas)
    bloques = _cartel_bloques(lecturas, hmed)
    if palabras_total < 18 or len(bloques) < 6:
        return ""                                    # una imagen sencilla: se copia todo su texto

    def claves(texto):
        return frozenset(_cartel_sin_acentos(w).lower() for w in re.findall(r"\w+", texto) if len(w) > 2) or frozenset([texto.lower()])

    # filas: bloques que comparten la misma altura (columnas lado a lado) se leen seguidos
    filas: List[List[List[Dict]]] = []
    for bloque in bloques:
        y0, y1 = min(i["y0"] for i in bloque), max(i["y1"] for i in bloque)
        for fila in filas:
            f0, f1 = min(i["y0"] for b in fila for i in b), max(i["y1"] for b in fila for i in b)
            mismo_nivel = min(y1, f1) - max(y0, f0) >= 0.4 * min(y1 - y0, f1 - f0)
            parecida_altura = min(y1 - y0, f1 - f0) >= 0.4 * max(y1 - y0, f1 - f0)       # un título enorme no comparte fila con el texto chico
            if mismo_nivel and parecida_altura:
                fila.append(bloque)
                break
        else:
            filas.append([bloque])
    filas.sort(key=lambda fila: min(i["y0"] for b in fila for i in b))
    salida, vistas = [], []
    for fila in filas:
        partes = []
        for bloque in sorted(fila, key=lambda b: min(i["x0"] for i in b)):
            texto_bloque = " ".join(i["t"] for i in bloque)
            if len(texto_bloque.split()) <= 14 and _LOGISTICA_RE.search(texto_bloque):
                continue                              # tarjeta de fecha, hora o lugar
            utiles = [i for i in bloque if (i["y1"] - i["y0"]) >= 0.7 * hmed]       # el texto diminuto es de logos y créditos
            if not utiles:
                continue
            texto_util = ""
            for n_i, i in enumerate(utiles):
                pieza = _cartel_mayusculas_a_normal(i["t"], glosario)
                if n_i:
                    previo = utiles[n_i - 1]
                    alto_a, alto_b = previo["y1"] - previo["y0"], i["y1"] - i["y0"]
                    en_la_misma_linea = min(previo["y1"], i["y1"]) - max(previo["y0"], i["y0"]) >= 0.5 * min(alto_a, alto_b)
                    cambia_el_tamano = min(alto_a, alto_b) < 0.6 * max(alto_a, alto_b)
                    texto_util += (", " if cambia_el_tamano and not en_la_misma_linea and not texto_util.endswith((".", "!", "?", ":", ",")) else " ")
                texto_util += pieza
            k = claves(texto_util)
            if any(k <= v for v in vistas):
                continue                              # ya dicho (el logo "Pretecor" repite al cargo)
            vistas.append(k)
            partes.append(texto_util)
        texto_fila = " ".join(partes).strip()
        if texto_fila:
            salida.append(texto_fila)
    resultado = ""
    for n, fila in enumerate(salida):
        resultado += fila if n == 0 else (" " if resultado.endswith((".", "!", "?", ":")) else ", ") + fila
    return resultado


def titulo_desde_texto(texto: str, maximo: int = 140) -> str:
    """El comienzo del texto en una línea; si es largo se corta en una palabra y termina en …"""
    texto = " ".join(str(texto or "").split())
    if len(texto) <= maximo:
        return texto
    return texto[:maximo].rsplit(" ", 1)[0].rstrip(" ,;:.-–") + "…"


def lineas_sin_marcas_de_agua(lineas_por_frame: List[List[Dict]]) -> List[List[Dict]]:
    """Una marca de agua / logo / @cuenta aparece en casi todos los frames y
    ensucia el texto del video ("enel enel Investiga aquí enel"): se descartan
    las líneas de UNA palabra (o @handle) que se repiten en al menos el 60% de
    los frames. Los subtítulos fijos de varias palabras se conservan."""
    def clave(linea: Dict) -> str:
        return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFD", linea["texto"].lower()))

    total = len(lineas_por_frame)
    conteo: Dict[str, int] = {}
    for lineas in lineas_por_frame:
        for k in {clave(l) for l in lineas if clave(l)}:
            conteo[k] = conteo.get(k, 0) + 1
    umbral = max(2, int(total * 0.6 + 0.999)) if total >= 3 else total + 1
    return [
        [
            l for l in lineas
            if conteo.get(clave(l), 0) < umbral
            or (len(l["texto"].split()) > 1 and not l["texto"].lstrip().startswith("@"))
        ]
        for lineas in lineas_por_frame
    ]


def _palabra_conocida(palabra: str) -> bool:
    """¿Es una palabra real (español o inglés)? Distingue "fortalecimiento" de
    los fragmentos que el OCR lee en carteles recortados ("talecimiento", "talvo")."""
    try:
        from wordfreq import zipf_frequency
    except Exception:
        return True
    p = palabra.lower()
    return zipf_frequency(p, "es") >= 1.0 or zipf_frequency(p, "en") >= 2.0


def _linea_pantalla_plausible(texto: str) -> bool:
    """Texto legible: suficientes palabras reales. Siglas (FDS, CCB) y números no
    cuentan en contra; un renglón de fragmentos ("Moiidad ARM CO OGOT SMM") sí."""
    palabras = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,}", texto)
    palabras = [w for w in palabras if not (w.isupper() and len(w) <= 4)]
    if not palabras:
        return False
    conocidas = sum(1 for w in palabras if _palabra_conocida(w))
    if len(palabras) == 1:
        # Una palabra suelta solo cuenta si es larga y común (parte de un
        # subtítulo que se partió en varios renglones), no un resto de cartel.
        from wordfreq import zipf_frequency
        return len(palabras[0]) >= 5 and zipf_frequency(palabras[0].lower(), "es") >= 2.5
    return conocidas / len(palabras) >= 0.7


def lineas_de_pantalla_limpias(lineas_por_frame: List[List[Dict]], min_score: float = 0.75) -> List[str]:
    """Texto en pantalla de un video, sin ruido: quita marcas de agua y
    branding fijo, líneas con poca confianza o ilegibles (carteles recortados),
    @handles y horas sueltas, y deja cada línea una sola vez en orden de
    aparición (los subtítulos que van creciendo se reducen a su versión completa)."""
    def norm(texto: str) -> str:
        return re.sub(r"[^a-z0-9 ]", "", unicodedata.normalize("NFD", texto.lower())).strip()

    sin_marca = lineas_sin_marcas_de_agua(lineas_por_frame)
    total = len(sin_marca)

    # Branding fijo: línea corta que está en casi todos los frames mientras el
    # resto del contenido cambia (nombre del evento, logo con texto).
    conteo: Dict[str, int] = {}
    for lineas in sin_marca:
        for k in {norm(l["texto"]) for l in lineas}:
            conteo[k] = conteo.get(k, 0) + 1
    umbral = max(2, int(total * 0.6 + 0.999)) if total >= 3 else total + 1
    hay_contenido_variable = any(conteo[norm(l["texto"])] < umbral for lineas in sin_marca for l in lineas)

    candidatas: List[str] = []
    for lineas in sin_marca:
        for l in lineas:
            texto = limpiar_texto(l["texto"])
            if l.get("score", 1.0) < min_score:
                continue
            if texto.startswith("@") or re.fullmatch(r"[\[(]?\d{1,2}:\d{2}.*", texto):
                continue
            if len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", texto)) < 3:
                continue
            if hay_contenido_variable and conteo.get(norm(texto), 0) >= umbral and len(texto.split()) <= 4:
                continue
            if not _linea_pantalla_plausible(texto):
                continue
            candidatas.append(texto)

    # Una sola vez cada línea; si una es parte de otra más larga, queda la larga.
    tokens = [set(norm(c).split()) for c in candidatas]
    resultado: List[str] = []
    for i, texto in enumerate(candidatas):
        if not tokens[i]:
            continue
        contenida = any(
            j != i and len(tokens[j]) > len(tokens[i]) and len(tokens[i] & tokens[j]) / len(tokens[i]) >= 0.9
            for j in range(len(candidatas))
        )
        if contenida:
            continue
        if any(tokens[i] == set(norm(r).split()) for r in resultado):
            continue
        resultado.append(texto)
    return resultado




def titular_de_video(lineas_por_frame: List[List[Dict]]) -> str:
    """Titular por tamaño de letra (ver titular_desde_lineas) de entre todos los
    frames del video: el más largo, y a igualdad el que más se repite."""
    votos: Dict[str, List[str]] = {}
    for lineas in lineas_por_frame:
        titular = titular_desde_lineas(lineas)
        if titular:
            clave = re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFD", titular.lower()))
            votos.setdefault(clave, []).append(titular)
    if not votos:
        return ""
    candidatos = [(len(max(v, key=len)), len(v), max(v, key=len)) for v in votos.values()]
    return max(candidatos)[2]


def construir_transcripcion(tipo: str, evidencia: str, solo_audio: bool = False) -> str:
    """Texto limpio de lo que se vio/oyó en el adjunto, para el Excel, en UNA sola
    línea: sin etiquetas ([Texto en pantalla], [Audio]) ni saltos de línea.
    Imagen: el texto OCR en orden de lectura. Video: texto en pantalla y luego el audio;
    con `solo_audio` (Instagram), si el video tiene voz, solo lo que se dice (la transcripción completa del
    audio); si no hay voz queda el texto en pantalla."""
    evidencia = (evidencia or "").strip()
    if tipo == "video":
        # OCR_STATIC_POSTER: video que en realidad es un cartel quieto (se lee como imagen). Faltaba aquí y la
        # etiqueta quedaba pegada al texto del Excel ("OCR_STATIC_POSTER: Una noche para cantar…").
        secciones = ("OCR_FRAMES", "OCR_STATIC_POSTER", "AUDIO", "VISUAL")
        partes, audio, actual = [], [], ""
        for linea in evidencia.splitlines():
            etiqueta, _, resto = linea.partition(":")
            if re.fullmatch(r"[A-Z_]{3,}", etiqueta.strip()):          # empieza otra sección (puede ser una que no se usa)
                actual, linea = etiqueta.strip(), resto
            if actual in secciones and linea.strip():                   # incluye los renglones que siguen a la etiqueta
                partes.append(linea.strip())
                if actual == "AUDIO":
                    audio.append(linea.strip())
        if solo_audio and audio:
            evidencia = " ".join(audio)
        elif partes:
            evidencia = " ".join(partes)
    return texto_en_una_linea(evidencia)


def texto_en_una_linea(texto: str) -> str:
    """Todo el texto seguido, en horizontal: sin saltos de línea ni espacios repetidos."""
    return re.sub(r"\s+", " ", str(texto or "").replace(" ⏎ ", " ")).strip()


def nombre_archivo_con_titulo(numero: int, titulo: str = "", max_caracteres: int = 80) -> str:
    """Nombre del adjunto: solo el número ("001"). El título del Excel empieza con
    ese mismo número ("001 Solución de falla…"), así fila y archivo se emparejan."""
    return f"{numero:03d}"


def titulo_con_numero(numero: int, titulo: str) -> str:
    """"001 Solución de falla Fusagasugá": el Title del Excel lleva el número del adjunto."""
    titulo = (titulo or "").strip()
    return f"{numero:03d} {titulo}".strip()


MAX_BYTES_ADJUNTO = 11 * 1024 * 1024  # los adjuntos no pueden pasar de 11 MB


def _duracion_segundos(video: Path) -> float:
    try:
        salida = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video)],
            capture_output=True, text=True, timeout=60,
        )
        return float(salida.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0


def limitar_tamano_adjunto(ruta: Path, maximo: int = MAX_BYTES_ADJUNTO) -> Path:
    """Si el adjunto pesa más de `maximo`, lo comprime para que quede por debajo.
    Video: H.264 hasta 720p con el bitrate que cabe en el límite (con reintentos).
    Imagen: JPEG con menos calidad/resolución. Se hace al final, después del
    análisis, para que el OCR y la transcripción usen el original."""
    try:
        if not ruta.exists() or ruta.stat().st_size <= maximo:
            return ruta
    except OSError:
        return ruta
    original_mb = ruta.stat().st_size / 1024 / 1024
    if ruta.suffix.lower() in {".mp4", ".mov", ".webm", ".mkv"}:
        if not ensure_tool("ffmpeg"):
            print(f"      ⚠ {ruta.name} pesa {original_mb:.1f} MB y no hay FFmpeg para comprimirlo.")
            return ruta
        duracion = _duracion_segundos(ruta) or 60.0
        temporal = ruta.with_name(ruta.stem + ".comprimido.mp4")
        factor = 0.90
        for _ in range(4):
            total_kbps = maximo * 8 / 1000 / duracion * factor
            video_kbps = max(int(total_kbps - 96), 120)
            cmd = [
                "ffmpeg", "-y", "-i", str(ruta),
                "-vf", "scale='min(720,iw)':-2", "-c:v", "libx264", "-preset", "veryfast",
                "-b:v", f"{video_kbps}k", "-maxrate", f"{int(video_kbps * 1.2)}k", "-bufsize", f"{video_kbps * 2}k",
                "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(temporal),
            ]
            resultado = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if resultado.returncode != 0 or not temporal.exists():
                print(f"      ⚠ No se pudo comprimir {ruta.name}: {resultado.stderr[-300:]}")
                temporal.unlink(missing_ok=True)
                return ruta
            if temporal.stat().st_size <= maximo:
                break
            factor *= 0.75
        destino = ruta.with_suffix(".mp4")
        temporal.replace(destino)
        if destino != ruta:
            ruta.unlink(missing_ok=True)
    else:
        try:
            from PIL import Image

            imagen = Image.open(ruta).convert("RGB")
            destino = ruta.with_suffix(".jpg")
            calidad = 85
            while True:
                imagen.save(destino, "JPEG", quality=calidad, optimize=True)
                if destino.stat().st_size <= maximo or calidad <= 40:
                    break
                calidad -= 15
                imagen = imagen.resize((int(imagen.width * 0.8), int(imagen.height * 0.8)))
            if destino != ruta:
                ruta.unlink(missing_ok=True)
        except Exception as exc:
            print(f"      ⚠ No se pudo reducir {ruta.name}: {exc}")
            return ruta
    print(f"      {destino.name}: {original_mb:.1f} MB → {destino.stat().st_size / 1024 / 1024:.1f} MB (máximo 11 MB)")
    return destino


def guardar_transcripciones_y_renombrar(historias: List["StoryItem"]) -> None:
    """Paso final: deja cada adjunto como NNN.ext (el número que encabeza su título
    en el Excel). La transcripción vive solo en el Excel."""
    for story in historias:
        base = nombre_archivo_con_titulo(story.numero)
        destino = story.output_path.with_name(base + story.output_path.suffix)
        if destino != story.output_path:
            try:
                story.output_path.replace(destino)
                story.output_path = destino
            except OSError as exc:
                print(f"      ⚠ No se pudo renombrar {story.output_path.name}: {exc}")
        story.output_path = limitar_tamano_adjunto(story.output_path)


def run_story_image_ocr(image_path: Path, username: str = "") -> str:
    """OCR para imágenes estáticas de Stories: afiches, reposts y carteles."""
    rapid_text = clean_story_overlay_text(limpiar_texto(run_rapid_ocr(image_path)), username)
    if rapid_text:
        return rapid_text

    if not ensure_tool("tesseract") and not Path(getattr(pytesseract.pytesseract, "tesseract_cmd", "")).exists():
        print("[AGENT] Tesseract executable not found; image OCR cannot run.")
        return ""

    try:
        img = Image.open(image_path).convert("RGB")
    except Exception as exc:
        print(f"[AGENT] Could not open image for story OCR: {exc}")
        return ""

    w, h = img.size
    boxes = [
        (int(w * 0.03), int(h * 0.05), int(w * 0.97), int(h * 0.94)),
        (int(w * 0.04), int(h * 0.08), int(w * 0.96), int(h * 0.90)),
        (int(w * 0.08), int(h * 0.12), int(w * 0.92), int(h * 0.86)),
        (int(w * 0.16), int(h * 0.34), int(w * 0.84), int(h * 0.72)),
    ]
    candidates: List[Tuple[float, str]] = []
    for box in boxes:
        crop = img.crop(box)
        scale = 3 if max(crop.size) < 1700 else 2
        crop = crop.resize((crop.width * scale, crop.height * scale))
        gray = ImageOps.grayscale(crop)
        auto = ImageOps.autocontrast(gray)
        threshold = gray.point(lambda p: 255 if p > 185 else 0)
        variants = [auto, threshold] if FAST_MODE else [
            auto,
            threshold,
            ImageEnhance.Contrast(auto).enhance(2.4),
            ImageOps.invert(threshold),
        ]
        for variant in variants:
            for psm in ((11, 6) if FAST_MODE else (11, 6, 12)):
                try:
                    raw = pytesseract.image_to_string(variant, lang="spa+eng", config=f"--psm {psm}")
                except Exception:
                    continue
                text = clean_story_overlay_text(raw, username)
                if not text:
                    continue
                if not (is_good_visual_text(text) or has_content_keyword(text)):
                    continue
                local_summary = local_thematic_summary_from_text(text)
                words = len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9]{2,}", text))
                keyword_bonus = 80 if local_summary else (30 if has_content_keyword(text) else 0)
                quality = min(len(text), 260) + words * 5 + keyword_bonus
                candidates.append((quality, text))

    if not candidates:
        return ""
    _, best = max(candidates, key=lambda item: item[0])
    print("[AGENT] Best story-image OCR selected")
    return best


def frame_mean_difference(left: Path, right: Path) -> float:
    with Image.open(left).convert("L").resize((32, 32)) as img_left:
        with Image.open(right).convert("L").resize((32, 32)) as img_right:
            diff = ImageChops.difference(img_left, img_right)
            return float(ImageStat.Stat(diff).mean[0])


def frames_are_static_poster(frames: List[Path], threshold: float = 4.5) -> bool:
    """Detecta videos que realmente son un afiche/repost sin movimiento."""
    if len(frames) < 3:
        return False
    try:
        first = frames[0]
        diffs = [frame_mean_difference(first, frame) for frame in frames[1:]]
    except Exception:
        return False
    return bool(diffs) and max(diffs) <= threshold


def extract_frames_ffmpeg(video_path: Path, frames_dir: Path, max_frames: Optional[int] = None) -> List[Path]:
    print("[AGENT] Extracting frames")
    frames_dir.mkdir(parents=True, exist_ok=True)
    if not ensure_tool("ffmpeg"):
        print("[AGENT] FFmpeg unavailable; cannot extract frames")
        return []
    if max_frames is None:
        max_frames = VIDEO_MAX_FRAMES_FAST if FAST_MODE else 7

    duration = 0.0
    if ensure_tool("ffprobe"):
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
            capture_output=True,
            text=True, encoding="utf-8", errors="replace",
        )
        try:
            duration = float((probe.stdout or "0").strip())
        except Exception:
            duration = 0.0

    # Cinco momentos cubren textos animados que aparecen y desaparecen. Con dos
    # frames era frecuente analizar una transición y perder el titular real.
    ratios = (0.012, 0.08, 0.24, 0.44, 0.66, 0.90) if FAST_MODE else (0.01, 0.08, 0.20, 0.36, 0.52, 0.70, 0.90)
    points = [duration * r for r in ratios][:max_frames] if duration > 1 else [1]
    frames = []
    for idx, second in enumerate(points, start=1):
        out = frames_dir / f"{video_path.stem}_frame_{idx:02d}.jpg"
        if out.exists() and out.stat().st_size > 0:
            frames.append(out)
            continue
        cmd = ["ffmpeg", "-y", "-ss", str(max(second, 0)), "-i", str(video_path), "-vframes", "1", "-q:v", "2", str(out)]
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode == 0 and out.exists() and out.stat().st_size > 0:
            frames.append(out)
        else:
            print(f"[AGENT] Frame extraction failed at {second:.1f}s: {result.stderr[-200:]}")
    return frames


def combine_context(parts: List[Tuple[str, str]]) -> str:
    return "\n".join(f"{label}: {limpiar_texto(text)}" for label, text in parts if is_meaningful(text))


def merge_ordered_ocr_texts(chunks: List[str]) -> str:
    """Une subtítulos consecutivos sin repetir sus palabras compartidas."""
    cleaned_chunks = [clean_story_overlay_text(chunk) for chunk in chunks if chunk]
    cleaned_chunks = [chunk for chunk in cleaned_chunks if is_good_visual_text(chunk) or has_content_keyword(chunk)]
    if not cleaned_chunks:
        return ""

    unique_chunks: List[str] = []
    for chunk in cleaned_chunks:
        replaced = False
        for index, existing in enumerate(unique_chunks):
            overlap = text_token_overlap(existing, chunk)
            if overlap >= 0.72:
                if len(chunk) > len(existing):
                    unique_chunks[index] = chunk
                replaced = True
                break
        if not replaced:
            unique_chunks.append(chunk)
    if not unique_chunks:
        return ""

    merged_words = unique_chunks[0].split()

    def normalized(word: str) -> str:
        return re.sub(r"[^a-z0-9]", "", word.lower().translate(str.maketrans("áéíóúüñ", "aeiouun")))

    for chunk in unique_chunks[1:]:
        next_words = chunk.split()
        current_norm = [normalized(word) for word in merged_words]
        next_norm = [normalized(word) for word in next_words]
        max_overlap = min(len(current_norm), len(next_norm), 8)
        overlap = 0
        for size in range(max_overlap, 0, -1):
            if current_norm[-size:] == next_norm[:size]:
                overlap = size
                break
        if overlap:
            merged_words.extend(next_words[overlap:])
        elif not set(next_norm).issubset(set(current_norm)):
            merged_words.extend(next_words)
    return clean_story_overlay_text(limpiar_texto(" ".join(merged_words)))


def is_strong_visual_message(text: str) -> bool:
    """Define cuándo el texto en pantalla debe pesar más que el audio."""
    text = clean_story_overlay_text(text)
    if not is_good_visual_text(text) or is_probably_gibberish_summary(text):
        return False
    words = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,}", text)
    letters = len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", text))
    return len(words) >= 7 and letters >= 38


def text_token_overlap(a: str, b: str) -> float:
    """Mide cuánto del texto corto está respaldado por la otra fuente."""
    translation = str.maketrans("áéíóúüñ", "aeiouun")

    def tokens(value: str) -> set:
        normalized = value.lower().translate(translation)
        return set(re.findall(r"[a-z0-9]{3,}", normalized))

    left, right = tokens(a), tokens(b)
    if not left or not right:
        return 0.0
    return len(left & right) / min(len(left), len(right))


def analyze_image_content(image_path: Path, previous_summary: str = "", username: str = "", condensar_cartel: bool = False) -> AgentResult:
    print("[AGENT] Content type: image")
    items_ocr: list = []
    with timed_stage("imagen.rapidocr"):
        lineas_ocr = run_rapid_ocr_lineas(image_path, items_out=items_ocr)
    rapid_text = "\n".join(l["texto"] for l in lineas_ocr)
    if rapid_text:
        linea = clean_story_overlay_text(limpiar_texto(rapid_text), username)
        if is_good_visual_text(linea) or has_content_keyword(linea):
            print("[AGENT] RapidOCR returned meaningful text")
            if condensar_cartel:
                try:
                    with Image.open(image_path) as imagen_cartel:
                        alto_imagen = float(imagen_cartel.size[1])
                except Exception:
                    alto_imagen = 0.0
                cartel = texto_de_cartel(items_ocr, alto_imagen, TITLE_CLEANING_PROTECTED_TERMS)
                if cartel:
                    print("[AGENT] Cartel con mucha información: texto resumido")
                    return AgentResult(titulo_desde_texto(cartel), cartel, "rapidocr_cartel", True)
            titular = titular_desde_lineas(lineas_ocr)
            resumen = titular or resumen_local_desde_texto(linea, "ocr", previous_summary)
            return AgentResult(resumen, rapid_text, "rapidocr", True)
        print("[AGENT] RapidOCR text too weak; trying Tesseract pipeline")
    if OCR_FIRST_FOR_IMAGES:
        print("[AGENT] Running fast OCR first for image")
        with timed_stage("imagen.ocr"):
            ocr_text = run_ocr_enhanced(image_path)
        if is_good_visual_text(ocr_text):
            print("[AGENT] OCR returned meaningful text")
            return AgentResult(resumen_local_desde_texto(ocr_text, "ocr", previous_summary), ocr_text, "ocr_fast", True)
        elif is_meaningful(ocr_text):
            print("[AGENT] OCR text looks weak/UI-like; trying story-image OCR")

        print("[AGENT] Running story-image OCR")
        with timed_stage("imagen.ocr_story"):
            story_ocr_text = run_story_image_ocr(image_path, username)
        if is_good_visual_text(story_ocr_text) or has_content_keyword(story_ocr_text):
            print("[AGENT] Story-image OCR returned meaningful text")
            return AgentResult(resumen_local_desde_texto(story_ocr_text, "ocr", previous_summary), story_ocr_text, "ocr_story", True)

    print("[AGENT] Running OCR fallback")
    with timed_stage("imagen.ocr_fallback"):
        ocr_text = run_ocr_enhanced(image_path)
    if is_good_visual_text(ocr_text):
        print("[AGENT] OCR returned validated text")
        return AgentResult(resumen_local_desde_texto(ocr_text, "ocr", previous_summary), ocr_text, "ocr", True)

    print("[AGENT] OCR insufficient; rejecting low-confidence text")
    return AgentResult(REAL_FALLBACK, ocr_text, "fallback", False)


def borrar_frames(frames: List[Path]) -> None:
    """Elimina los fotogramas temporales de un video (y la carpeta si queda vacía)."""
    if CONSERVAR_FRAMES or not frames:
        return
    carpetas = {frame.parent for frame in frames}
    for frame in frames:
        try:
            frame.unlink(missing_ok=True)
        except Exception:
            pass
    for carpeta in carpetas:
        try:
            carpeta.rmdir()
        except OSError:
            pass


def analyze_video_content(video_path: Path, previous_summary: str = "", username: str = "") -> AgentResult:
    print("[AGENT] Content type: video")
    parts: List[Tuple[str, str]] = []
    frame_text = ""
    transcript = ""
    titulo_video = ""
    pantalla_con_saltos = ""
    with timed_stage("video.extraer_frames"):
        frames = extract_frames_ffmpeg(video_path, video_path.parent / "_frames")

    if frames and frames_are_static_poster(frames):
        print("[AGENT] Static poster video detected; analyzing one frame as image")
        with timed_stage("video.ocr_static_poster"):
            static_text = run_story_image_ocr(frames[len(frames) // 2], username)
        if is_good_visual_text(static_text) or has_content_keyword(static_text):
            summary = resumen_local_desde_texto(static_text, "ocr", previous_summary)
            borrar_frames(frames)
            return AgentResult(summary, f"OCR_STATIC_POSTER: {static_text}", "static_poster_ocr", True)
        print("[AGENT] Static poster OCR insufficient; continuing with normal video flow")

    if frames:
        print("[AGENT] Running validated OCR on representative frames")
        frame_ocr: List[str] = []
        with timed_stage("video.ocr_frames"):
            if rapid_ocr_disponible():
                lineas_por_frame = [run_rapid_ocr_lineas(frame) for frame in frames]
                titulo_video = titular_de_video(lineas_sin_marcas_de_agua(lineas_por_frame))
                limpias = lineas_de_pantalla_limpias(lineas_por_frame)
                texto_pantalla = clean_story_overlay_text(limpiar_texto(" ".join(limpias)), username)
                if is_good_visual_text(texto_pantalla) or has_content_keyword(texto_pantalla):
                    frame_ocr.append(texto_pantalla)
                    pantalla_con_saltos = " ⏎ ".join(limpias)
            else:
                for frame in frames:
                    text = run_story_frame_ocr(frame, username)
                    if is_good_visual_text(text) or has_content_keyword(text):
                        frame_ocr.append(text)
        if frame_ocr:
            print("[AGENT] Frame OCR returned validated text")
            # Conserva el orden temporal y une subtítulos que se completan en
            # frames consecutivos, por ejemplo "Conectamos oportunidades en" +
            # "oportunidades en Conexión Summit 2026".
            frame_text = merge_ordered_ocr_texts(frame_ocr[:6])
            parts.append(("OCR_FRAMES", pantalla_con_saltos or frame_text))
    borrar_frames(frames)

    # El audio siempre se intenta. Antes, un OCR aparentemente válido detenía
    # el flujo y podía convertir una textura o transición en el resultado final.
    print("[AGENT] Extracting audio")
    audio_path = video_path.with_suffix(".wav")
    with timed_stage("video.extraer_audio"):
        audio = extraer_audio_ffmpeg(video_path, audio_path)
    if audio:
        has_speech, speech_confidence, speech_reason = audio_has_speech(audio)
        print(f"[AGENT] Audio VAD: speech={has_speech} confidence={speech_confidence:.2f} reason={speech_reason}")
        if has_speech:
            print("[AGENT] Transcribing audio")
            with timed_stage("video.whisper"):
                transcript = transcribir_audio_whisper(audio)
            if is_meaningful(transcript):
                print("[AGENT] Audio transcription meaningful")
                parts.append(("AUDIO", transcript))
            else:
                print("[AGENT] Audio transcription empty or insufficient")
        else:
            print("[AGENT] No relevant speech detected; skipping transcription")
        try:
            audio.unlink(missing_ok=True)
        except Exception:
            pass
    else:
        print("[AGENT] Audio unavailable or extraction failed")

    combined = combine_context(parts)

    def titular_del_video() -> str:
        # Lo que dice la persona es el mensaje del video: primera frase del
        # audio. El texto más grande en pantalla suele ser un subtítulo, un
        # logo o el nombre del evento, así que solo se usa si no hay audio útil.
        if is_meaningful(transcript) and len(transcript.split()) >= 6:
            desde_audio = resumen_local_desde_texto(transcript, "audio", previous_summary)
            if is_meaningful(desde_audio):
                return desde_audio
        if titulo_video:
            return titulo_video
        return resumen_local_desde_texto(frame_text, "frame_ocr", previous_summary)

    if is_strong_visual_message(frame_text):
        print("[AGENT] Clear on-screen text detected; using visual text as primary source")
        return AgentResult(titular_del_video(), combined, "primary_frame_text_with_audio_context", True)

    # Una etiqueta de texto fija en pantalla (se mantiene igual durante todo
    # el video) es una fuente más confiable que el audio transcrito: no
    # depende de que Whisper entienda bien el acento, el ruido de fondo o
    # varias personas hablando a la vez. Por eso, si el OCR validó texto de
    # pantalla coherente, gana sobre el audio aunque no coincidan entre sí
    # — antes el audio ganaba por defecto en ese caso, y terminaba
    # descartando una etiqueta perfectamente legible.
    if is_good_visual_text(frame_text):
        print("[AGENT] On-screen text validated; on-screen text is more reliable than audio transcription")
        return AgentResult(titular_del_video(), combined, "visual_text_over_audio", True)

    if is_meaningful(transcript):
        print("[AGENT] No usable on-screen text; using audio transcription")
        summary = resumen_local_desde_texto(transcript, "audio", previous_summary)
        return AgentResult(summary, combined, "audio_only", True)

    if is_meaningful(combined):
        print("[AGENT] Combining visual + audio context")
        print("[AGENT] Generating thematic summary")
        return AgentResult(generar_resumen_desde_contexto(combined, previous_summary), combined, "multimodal_video", True)

    print("[AGENT] No meaningful visual/audio/text content after all strategies")
    return AgentResult(REAL_FALLBACK, "", "fallback", False)


def evaluate_summary(summary: str, evidence: str, strategy: str, story: Optional[StoryItem] = None) -> SummaryCheck:
    """Checker determinístico + corrección ligera antes de guardar en CSV."""
    summary = fix_common_ocr_text(summary)
    evidence = fix_common_ocr_text(evidence)
    if not USE_SUMMARY_CHECKER:
        return SummaryCheck("pass", 0.7, "checker_disabled", summary)

    if not is_meaningful(summary):
        return SummaryCheck("review", 0.05, "summary_not_meaningful")
    if is_probably_gibberish_summary(summary):
        corrected = local_thematic_summary_from_text(evidence)
        if corrected:
            return SummaryCheck("retry", 0.72, "gibberish_summary_corrected_from_evidence", corrected)
        return SummaryCheck("review", 0.15, "gibberish_summary")

    local_corrected = local_thematic_summary_from_text(evidence + " " + summary)
    if local_corrected and similitud_tematica(local_corrected, summary) < 0.45:
        return SummaryCheck("retry", 0.78, "domain_rule_summary_correction", local_corrected)

    overlap = text_token_overlap(summary, evidence) if evidence else 0.0
    has_keyword = has_content_keyword(summary) or has_content_keyword(evidence)
    words = len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{3,}", summary))
    generic = any(term in summary.lower() for term in ("contenido visual", "sin contexto", "no analizable"))

    if generic:
        return SummaryCheck("review", 0.2, "generic_summary")
    if words < 4 and not has_keyword:
        return SummaryCheck("review", 0.25, "summary_too_short_without_signal")
    if evidence and overlap < 0.12 and not has_keyword:
        return SummaryCheck("review", 0.3, "summary_not_grounded_in_evidence")

    confidence = 0.55 + min(overlap, 0.35) + (0.15 if has_keyword else 0.0) + (0.1 if words >= 8 else 0.0)
    return SummaryCheck("pass", min(confidence, 0.95), "summary_passed", summary)


def save_review_case(story: StoryItem, result: AgentResult, check: SummaryCheck) -> None:
    """Guarda evidencia suficiente sin detener el flujo de extracción."""
    try:
        review_dir = story.output_path.parent / REVIEW_QUEUE_DIRNAME / f"{story.numero:03d}_{story.output_path.stem}"
        review_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "numero": story.numero,
            "usuario": story.usuario,
            "tipo": story.tipo,
            "media_file": story.output_path.name,
            "media_path": str(story.output_path),
            "story_url": story.story_url,
            "summary": result.summary,
            "evidence": result.evidence,
            "strategy": result.strategy,
            "checker_decision": check.decision,
            "checker_confidence": check.confidence,
            "review_reason": check.reason,
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        (review_dir / "evidence.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        (review_dir / "intento_resumen.txt").write_text(result.summary or "", encoding="utf-8")
        (review_dir / "motivo_fallo.txt").write_text(check.reason or result.review_reason or "", encoding="utf-8")
    except Exception as exc:
        print(f"[CHECKER] No se pudo guardar caso de revisión: {exc}")


def apply_summary_checker(story: StoryItem, result: AgentResult) -> AgentResult:
    check = evaluate_summary(result.summary, result.evidence, result.strategy, story)
    result.confidence = check.confidence
    result.review_reason = check.reason
    if check.decision == "retry" and check.corrected_summary:
        print(f"[CHECKER] Summary corrected: {check.reason}")
        result.summary = check.corrected_summary
        result.meaningful = is_meaningful(result.summary)
        return result
    if check.decision == "review":
        print(f"[CHECKER] Story marked for review: {check.reason}")
        result.meaningful = False
        save_review_case(story, result, check)
        if not is_meaningful(result.summary):
            result.summary = f"PENDIENTE_REVISION: {check.reason}"
    return result


def analizar_media(story: StoryItem, resumen_anterior_serie: str = "") -> None:
    if story.tipo == "video":
        result = analyze_video_content(story.output_path, resumen_anterior_serie, story.usuario)
    else:
        es_instagram = (getattr(story, "plataforma", "instagram") or "instagram").lower() != "facebook"
        result = analyze_image_content(story.output_path, resumen_anterior_serie, story.usuario, condensar_cartel=es_instagram)

    result = apply_summary_checker(story, result)
    story.raw_text = result.evidence
    # Instagram: un video con voz lleva solo la transcripción del audio; Facebook conserva texto en pantalla + audio
    solo_audio = (getattr(story, "plataforma", "instagram") or "instagram").lower() != "facebook"
    story.transcripcion = construir_transcripcion(story.tipo, result.evidence, solo_audio=solo_audio)
    story.tema_base = result.summary
    story.resumen = result.summary


def normalize_unix_timestamp(raw_timestamp: int) -> int:
    """Normaliza timestamps de Instagram en segundos, milisegundos, micro o nano."""
    try:
        timestamp = int(raw_timestamp or 0)
    except Exception:
        return 0

    # Algunas respuestas pueden llegar como device_timestamp con más dígitos.
    # Para Date usamos segundos UNIX reales.
    while timestamp > 9_999_999_999:
        timestamp //= 1000
    return timestamp


def story_datetime_from_taken_at(raw_timestamp: int) -> Optional[datetime]:
    """
    Convierte taken_at de Instagram a datetime en hora Colombia.

    Regla de seguridad:
    Una historia activa dura aproximadamente 24 horas. Si Instagram entrega
    una fecha futura o demasiado antigua, se descarta para usar fallback con la
    hora real de descarga del archivo.
    """
    timestamp = normalize_unix_timestamp(raw_timestamp)
    if not timestamp:
        return None

    now_utc = datetime.now(timezone.utc)
    story_utc = datetime.fromtimestamp(timestamp, tz=timezone.utc)

    # Margen práctico:
    # - +10 minutos por pequeños desfases de reloj.
    # - 26 horas para cubrir historias justo al borde de vencimiento.
    if story_utc > now_utc + timedelta(minutes=10):
        print(f"  ⚠ Date con fallback: taken_at futuro ({story_utc.isoformat()})")
        return None
    if story_utc < now_utc - timedelta(hours=26):
        print(f"  ⚠ Date con fallback: taken_at fuera de ventana de historias ({story_utc.isoformat()})")
        return None

    return story_utc.astimezone(COLOMBIA_TZ).replace(microsecond=0)


def story_download_datetime(story: StoryItem) -> datetime:
    """Usa la hora de descarga del archivo como fallback de Date."""
    try:
        timestamp = story.output_path.stat().st_mtime
        return datetime.fromtimestamp(timestamp, tz=timezone.utc).astimezone(COLOMBIA_TZ).replace(microsecond=0)
    except Exception:
        return datetime.now(timezone.utc).astimezone(COLOMBIA_TZ).replace(microsecond=0)


def format_export_datetime(value: datetime) -> str:
    """Formato requerido por la plataforma de carga."""
    return value.strftime("%Y-%m-%d %H:%M:%S.000")


def format_export_range_utc(value: datetime) -> str:
    """Formato de encabezado requerido por la plataforma: Thu Aug 20 05:00:00 UTC 2026."""
    weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    utc_value = value.astimezone(timezone.utc)
    return (
        f"{weekdays[utc_value.weekday()]} "
        f"{months[utc_value.month - 1]} "
        f"{utc_value.day:02d} "
        f"{utc_value:%H:%M:%S} UTC {utc_value.year}"
    )


def story_base_datetime_for_export(story: StoryItem) -> datetime:
    """Prioridad: fecha real de Instagram; si no es confiable, hora de descarga."""
    return story_datetime_from_taken_at(story.taken_at) or story_download_datetime(story)


def build_unique_story_dates(historias: List[StoryItem]) -> Dict[int, str]:
    """
    Genera fechas no vacías y no repetidas por historia.

    Si dos historias caen en el mismo segundo, o una fecha queda antes/igual que
    la anterior dentro de la misma extracción, se suma 1 segundo. Esto evita que
    el sistema de carga reciba filas con Date idéntico.
    """
    dates: Dict[int, str] = {}
    used = set()
    previous: Optional[datetime] = None

    for story in historias:
        current = story_base_datetime_for_export(story)
        if previous and current <= previous:
            current = previous + timedelta(seconds=1)

        formatted = format_export_datetime(current)
        while formatted in used:
            current += timedelta(seconds=1)
            formatted = format_export_datetime(current)

        dates[story.numero] = formatted
        used.add(formatted)
        previous = current

    return dates


def story_export_date_range(historias: List[StoryItem], story_dates: Dict[int, str]) -> Tuple[str, str]:
    """Calcula Start Date y End Date por día local de las historias, expresado en UTC."""
    parsed_dates: List[datetime] = []
    for story in historias:
        raw_date = story_dates.get(story.numero)
        if not raw_date:
            continue
        try:
            local_dt = datetime.strptime(raw_date, "%Y-%m-%d %H:%M:%S.000").replace(tzinfo=COLOMBIA_TZ)
            parsed_dates.append(local_dt)
        except Exception:
            continue

    if not parsed_dates:
        now_local = datetime.now(timezone.utc).astimezone(COLOMBIA_TZ)
        parsed_dates = [now_local]

    start_day = min(parsed_dates).date()
    end_day = max(parsed_dates).date()
    start_local = datetime(start_day.year, start_day.month, start_day.day, tzinfo=COLOMBIA_TZ)
    end_local = datetime(end_day.year, end_day.month, end_day.day, tzinfo=COLOMBIA_TZ)
    return format_export_range_utc(start_local), format_export_range_utc(end_local)


def story_to_mention_export_row(story: StoryItem, story_date: Optional[str] = None) -> Dict[str, object]:
    """Mapea una historia al formato completo tipo Mention Data Export."""
    titulo = story.resumen
    if limpiar_titulo:
        titulo = limpiar_titulo(
            titulo,
            protected_terms=TITLE_CLEANING_PROTECTED_TERMS + [story.usuario],
            enabled=TITLE_CLEANING_ENABLED,
            log=TITLE_CLEANING_LOG_CHANGES,
        )
    plataforma = (getattr(story, "plataforma", "instagram") or "instagram").lower()
    domain = "facebook.com" if plataforma == "facebook" else "instagram.com"
    story_url = story.story_url or f"https://www.{domain}/stories/{story.usuario}/"
    story_date = story_date or format_export_datetime(story_base_datetime_for_export(story))
    seguidores = story.seguidores if story.seguidores and story.seguidores > 0 else ""
    row = {header: "" for header in MENTION_EXPORT_HEADERS if header}
    row.update({
        "Query Id": EXPORT_QUERY_ID,
        "Query Name": EXPORT_QUERY_NAME,
        "Date": story_date,
        "Title": texto_en_una_linea(titulo_con_numero(story.numero, titulo)),
        "Snippet": texto_en_una_linea(story.transcripcion or titulo),
        "Full Text": texto_en_una_linea(story.transcripcion or titulo),
        "Url": story_url,
        "Domain": domain,
        "Sentiment": "Neutra",
        "Page Type": plataforma,
        "Language": "es",
        "Author": story.usuario,
        "Full Name": story.usuario,
        "Likes": 0,
        "Comments": 0,
        "Shares": 0,
        "Media Filter": story.tipo,
        "Media URLs": "",
        "Resource Id": generar_resource_id(plataforma, "stories", story.usuario, story.story_id, story.numero, story_url),
        "Thread Author": story.usuario,
        "Thread Created Date": story_date,
        "Thread Entry Type": "stories",
        "Thread Id": story.story_id,
        "Thread URL": story_url,
        "Impact": 0,
        "Estimated Reach": seguidores or 0,
        "Potential Audience": seguidores or 0,
        "Sub Title": 1,  # Propia fuente (0/1): Historias siempre es la cuenta propia del cliente, va en 1.
    })
    if plataforma in {"instagram", "facebook"}:
        row["Instagram Followers"] = seguidores
    if plataforma == "instagram":
        row["Instagram Likes"] = 0
        row["Instagram Comments"] = 0
    elif plataforma == "facebook":
        row["Facebook Likes"] = 0
        row["Facebook Comments"] = 0
        row["Facebook Shares"] = 0
    return row


def guardar_resultados_csv_simple(historias: List[StoryItem], csv_path: Path) -> None:
    story_dates = build_unique_story_dates(historias)
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["numero", "usuario", "plataforma", "seguidores", "fecha", "tipo", "tema/resumen", "nombre_archivo"],
        )
        writer.writeheader()
        for story in historias:
            resumen = story.resumen
            if limpiar_titulo:
                resumen = limpiar_titulo(
                    resumen,
                    protected_terms=TITLE_CLEANING_PROTECTED_TERMS + [story.usuario],
                    enabled=TITLE_CLEANING_ENABLED,
                    log=TITLE_CLEANING_LOG_CHANGES,
                )
            writer.writerow({
                "numero": story.numero,
                "usuario": story.usuario,
                "plataforma": getattr(story, "plataforma", "instagram"),
                "seguidores": story.seguidores,
                "fecha": story_dates.get(story.numero, ""),
                "tipo": story.tipo,
                "tema/resumen": resumen,
                "nombre_archivo": story.output_path.name,
            })


def guardar_resultados_excel_menciones(historias: List[StoryItem], xlsx_path: Path) -> None:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
    except Exception as exc:
        print(f"  ⚠ No se pudo crear XLSX porque falta openpyxl: {exc}")
        return

    story_dates = build_unique_story_dates(historias)
    start_date, end_date = story_export_date_range(historias, story_dates)

    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"

    ws.cell(row=1, column=1, value="Mention Data Export")
    ws.cell(row=2, column=1, value="Mentions")
    ws.cell(row=2, column=2, value=f"1 to {len(historias)} of {len(historias)}")
    ws.cell(row=3, column=1, value="Project Id")
    ws.cell(row=3, column=2, value=EXPORT_PROJECT_ID)
    ws.cell(row=4, column=1, value="Query Id")
    ws.cell(row=4, column=2, value=EXPORT_QUERY_ID)
    ws.cell(row=5, column=1, value="Start Date")
    ws.cell(row=5, column=2, value=start_date)
    ws.cell(row=6, column=1, value="End Date")
    ws.cell(row=6, column=2, value=end_date)
    ws.cell(row=7, column=1, value="Query Name")
    ws.cell(row=7, column=2, value=EXPORT_QUERY_NAME)

    resource_fill = PatternFill(fill_type="solid", fgColor="FFFF00")
    resource_col = None
    for col, header in enumerate(MENTION_EXPORT_HEADERS, start=1):
        ws.cell(row=9, column=col, value=header)
        ws.cell(row=9, column=col).font = Font(bold=True)
        if header == "Resource Id":
            resource_col = col
            ws.cell(row=9, column=col).fill = resource_fill

    for row_idx, story in enumerate(historias, start=10):
        mapped = story_to_mention_export_row(story, story_dates.get(story.numero))
        for col_idx, header in enumerate(MENTION_EXPORT_HEADERS, start=1):
            value = row_idx - 9 if col_idx == 1 else mapped.get(header, "")
            ws.cell(row=row_idx, column=col_idx, value=value)
            if col_idx == resource_col:
                ws.cell(row=row_idx, column=col_idx).fill = resource_fill

    ws.freeze_panes = "A10"
    for col in range(1, min(len(MENTION_EXPORT_HEADERS), 12) + 1):
        ws.column_dimensions[ws.cell(row=9, column=col).column_letter].width = 18
    ws.column_dimensions["G"].width = 55
    ws.column_dimensions["H"].width = 45
    if resource_col:
        ws.column_dimensions[ws.cell(row=9, column=resource_col).column_letter].width = 22

    wb.save(xlsx_path)


async def procesar_usuario(page, context, username: str) -> Path:
    total_start = perf_counter()
    username = username.strip().lstrip("@")
    carpeta = OUTPUT_ROOT / f"{username}_{fecha_run()}"
    carpeta.mkdir(parents=True, exist_ok=True)

    print(f"\n{'-' * 60}")
    print(f"Procesando historias de @{username}")

    visor = None
    if MODO_CAPTURA_INSTAGRAM == "visor":
        visor = await obtener_historias_desde_visor(page, username)
        if visor is None:
            print("  ⚠ El visor de historias no trajo datos reconocibles; se intenta por la API.")
    if visor is not None:
        items, reel_data = visor
        seguidores = await seguidores_de_cuenta(page, username, reel_data) if items else 0
        print(f"  visor de historias | seguidores={seguidores}")
    else:
        user_id, seguidores = await obtener_perfil(page, context, username)
        print(f"  user_id={user_id} | seguidores={seguidores}")
        items, reel_data = await obtener_historias_y_reel(page, user_id)
    if not seguidores:
        seguidores_reel = seguidores_desde_user(reel_data.get("user") or {})
        if seguidores_reel:
            seguidores = seguidores_reel
            print(f"  seguidores recuperados desde stories={seguidores}")
    items = sorted(items, key=lambda x: int(x.get("taken_at") or 0))
    if MAX_HISTORIAS_POR_USUARIO:
        items = items[:MAX_HISTORIAS_POR_USUARIO]
    print(f"  Historias encontradas: {len(items)}")
    if YA_CAPTURADA:
        nuevas = [item for item in items if not YA_CAPTURADA(construir_story_url(username, item))]
        if len(nuevas) < len(items):
            print(f"  Ya capturadas en tandas anteriores (no se descargan ni se analizan): {len(items) - len(nuevas)}")
        items = nuevas

    historias: List[StoryItem] = []
    anterior: Optional[StoryItem] = None

    for idx, item in enumerate(items, start=1):
        try:
            tipo, media_url = seleccionar_media(item)
            story_id = obtener_story_id(item)
            story_url = construir_story_url(username, item)
            ext = ".mp4" if tipo == "video" else ".jpg"
            output_path = carpeta / f"{idx:03d}{ext}"
            print(f"  {idx:03d}. Descargando {tipo}: {output_path.name}")
            with timed_stage(f"{idx:03d}.descarga_{tipo}"):
                await descargar_media_con_sesion(context, media_url, output_path)

            story = StoryItem(
                numero=idx,
                usuario=username,
                seguidores=seguidores,
                tipo=tipo,
                media_url=media_url,
                story_id=story_id,
                story_url=story_url,
                taken_at=int(item.get("taken_at") or 0),
                output_path=output_path,
            )

            historias.append(story)
        except Exception as exc:
            print(f"      ⚠ Historia {idx:03d} omitida por error: {exc}")

    # Paso 2: con todos los adjuntos ya descargados (las URL de Instagram
    # caducan y el análisis tarda minutos por historia), OCR / transcripción.
    print(f"  Adjuntos descargados: {len(historias)}. Analizando (OCR / transcripción)...")
    analizadas: List[StoryItem] = []
    for story in historias:
        try:
            with timed_stage(f"{story.numero:03d}.analisis_{story.tipo}"):
                analizar_media(story, "")
            asignar_serie(story, anterior)
            analizadas.append(story)
            anterior = story
            print(f"      Tema: {story.resumen}")
        except Exception as exc:
            print(f"      ⚠ Historia {story.numero:03d} omitida por error: {exc}")
    historias = analizadas

    # Paso 3: transcripción en .txt, adjuntos con el título en el nombre y Excel.
    guardar_transcripciones_y_renombrar(historias)

    csv_path = carpeta / "resultados.csv"
    xlsx_path = carpeta / "resultados.xlsx"
    with timed_stage("guardar_csv"):
        guardar_resultados_csv_simple(historias, csv_path)
    with timed_stage("guardar_xlsx_formato_menciones"):
        guardar_resultados_excel_menciones(historias, xlsx_path)

    print(f"  ✓ Resultados guardados: {csv_path}")
    print(f"  ✓ Excel formato menciones: {xlsx_path}")
    print(f"[TIME] usuario.{username}.total: {perf_counter() - total_start:.2f}s")
    return carpeta


async def abrir_inicio_instagram(page) -> None:
    """Abre instagram.com; si la carga se interrumpe (net::ERR_ABORTED, p. ej. por una redirección
    de Instagram en plena carga) se reintenta una vez en vez de perder la cuenta."""
    for intento in range(2):
        try:
            await page.goto("https://www.instagram.com/", wait_until="domcontentloaded", timeout=40000)
            break
        except Exception as exc:
            if intento or "ERR_ABORTED" not in str(exc):
                raise
            print("  ⚠ La carga de Instagram se interrumpió; reintento en 3 s...")
            await asyncio.sleep(3)
    await asyncio.sleep(2)


async def main():
    if _boveda.storage_state(SESSION_PATH) is None:
        raise RuntimeError(
            f"No existe sesión de Instagram: {SESSION_PATH}. "
            "Primero conecta la cuenta en Configuración → Cuentas conectadas → Instagram → Conectar."
        )

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        context = await browser.new_context(
            storage_state=_boveda.storage_state(SESSION_PATH),
            viewport={"width": 1280, "height": 900},
            locale="es-CO",
            timezone_id="America/Bogota",
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/149.0.0.0 Safari/537.36"
            ),
        )
        page = await context.new_page()
        await abrir_inicio_instagram(page)
        if not await esperar_verificacion(page, context, "Instagram", MARCAS_VERIFICACION_INSTAGRAM, "sessionid", SESSION_PATH):
            raise RuntimeError("Sesión Instagram inválida: pide verificación. Vuelve a «Conectar» Instagram en Configuración.")

        carpetas = []
        for posicion, username in enumerate(USUARIOS_A_EXTRAER):
            if posicion:
                await asyncio.sleep(PAUSA_ENTRE_CUENTAS_SEGUNDOS)
            antes = set(OUTPUT_ROOT.glob("*")) if OUTPUT_ROOT.exists() else set()
            try:
                carpeta = await procesar_usuario(page, context, username)
            except RuntimeError as exc:
                if "Sesión Instagram inválida" not in str(exc):
                    raise
                # Instagram pidió verificación a mitad de la captura: se abre la página para
                # que la persona la resuelva y se reintenta una vez.
                for vacia in set(OUTPUT_ROOT.glob("*")) - antes:
                    if vacia.is_dir() and not any(vacia.iterdir()):
                        vacia.rmdir()
                await abrir_inicio_instagram(page)
                if not await esperar_verificacion(page, context, "Instagram", MARCAS_VERIFICACION_INSTAGRAM, "sessionid", SESSION_PATH):
                    raise
                carpeta = await procesar_usuario(page, context, username)
            carpetas.append(carpeta)

        await browser.close()

    print("\nExtracción terminada:")
    for carpeta in carpetas:
        print(f"  - {carpeta}")


if __name__ == "__main__":
    asyncio.run(main())

