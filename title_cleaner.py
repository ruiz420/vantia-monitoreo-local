"""
Limpieza conservadora de títulos para exportaciones Vantia.

Objetivo:
- Corregir problemas evidentes de OCR/scraping sin inventar información.
- Mantener nombres propios, marcas, siglas, números y datos originales.
- Poder activarse/desactivarse desde configuración o variables de entorno.

Esta primera versión es 100% local y no instala dependencias externas.
"""

from __future__ import annotations

import math
import os
import re
import unicodedata
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, MutableMapping, Optional, Sequence


TITLE_CLEANING_ENABLED = os.getenv("TITLE_CLEANING_ENABLED", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}

PALABRAS_PROTEGIDAS = [
    "Instagram",
    "Facebook",
    "Vantia",
    "Telepopayán",
    "Caracol Radio",
    "YouTube",
    "TikTok",
    "WhatsApp",
    "Renault",
    "Duster",
    "Hybrid",
    "E-Tech",
    "4X4",
    "HP",
]

TITLE_COLUMNS = (
    "Title",
    "Snippet",
    "Full Text",
    "tema/resumen",
    "titulo",
    "título",
    "texto",
    "text",
)

_BASIC_REPLACEMENTS = {
    "camara": "Cámara",
    "comercio": "Comercio",
    "realiso": "realizó",
    "realizó": "realizó",
    "popayan": "Popayán",
    "bogota": "Bogotá",
    "pais": "país",
    "publicacion": "publicación",
    "informacion": "información",
    "conexion": "conexión",
    "comunicacion": "comunicación",
    "tecnologia": "tecnología",
    "tambien": "también",
    "mas": "más",
    # "esta" NO va aquí: es también el demostrativo ("esta medida", "esta época"), así que cambiarla siempre a
    # "está" metía errores en textos bien escritos (visto en la Tanda 1 del 29-nov-2026).
    "estan": "están",
    "ano": "año",
    "anos": "años",
    "victimas": "víctimas",
    "terremoto": "terremoto",
    "colchon": "colchón",
    "cobijas": "cobijas",
    "almoaditas": "almohaditas",
    "almoadas": "almohadas",
    "empezo": "empezó",
    "horrible": "horrible",
    "espana": "España",
}

_PROTECTED_TOKEN_RE = re.compile(r"(?<!@)\b(?:[A-ZÁÉÍÓÚÜÑ]{2,}|[A-Za-z]+(?:-[A-Za-z0-9]+)+|[A-Za-z]*\d+[A-Za-z0-9]*)\b(?!@)")
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.I)
# Correos y dominios sin http/www (p. ej. "popayan.gov.co/pot"): también se protegen, si no el diccionario
# los "corrige" ("Popayán.gov.co").
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_DOMAIN_RE = re.compile(
    r"\b(?:[\w-]+\.)+(?:com|co|org|net|gov|edu|info|io|me|tv|app|ly|gl|es|cr|mx|ec|pe|cl|ar|us|uk)\b(?:/[^\s]*)?",
    re.I,
)
# Marcador interno: caracteres Unicode de uso privado + dígitos. Ningún paso (mayúsculas, diccionario, tildes) los
# altera y nunca vienen en el texto (_strip_control_chars los quita de la entrada). Antes eran "@@@N@@@", que sí
# aparecen en textos ya dañados por versiones anteriores y se confundían con marcadores propios.
_TOKEN_ABRE, _TOKEN_CIERRA = "", ""
_TOKEN_RE = re.compile(_TOKEN_ABRE + r"\d+" + _TOKEN_CIERRA)
_MENTION_RE = re.compile(r"(?<!@)[@#][\w\.\-áéíóúüñÁÉÍÓÚÜÑ]+")
_WORD_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+")

# Nivel 1 (corrección ortográfica ligera post-OCR): qué tan parecida debe ser
# una palabra garabateada a un término protegido para recuperarla (0-100,
# rapidfuzz.fuzz.ratio). Más alto = más estricto = menos falsos positivos.
SPELLCHECK_FUZZY_THRESHOLD = 80

# Por debajo de este valor (escala Zipf de wordfreq, ~0-8) una palabra se
# considera "poco común" y candidata a revisión/corrección. Se eligió
# probando: palabras reales y frecuentes en español ("hemos", "gracias",
# "estamos"...) caen en 4-6; ruido real de OCR ("gaeroluz", "eet") cae en
# 0-2. El diccionario de pyspellchecker por sí solo NO sirve para esto:
# marca como "desconocidas" un tercio de las palabras españolas más
# comunes (verificado con "hemos", "somos", "estamos", "gracias", etc.),
# lo que generaría demasiadas falsas alarmas en la revisión.
WORDFREQ_SUSPICIOUS_THRESHOLD = 2.5


_WORDFREQ_AVAILABLE = None


def _word_zipf(word: str) -> float:
    """Qué tan común es `word` en español, escala Zipf (0 = no existe/rarísima,
    ~7-8 = palabra funcional muy frecuente). Si el paquete `wordfreq` no está
    instalado, devuelve 8.0 (trata todo como "común" — degrada a que la
    corrección/revisión no marquen nada, en vez de marcar todo como
    sospechoso y saturar de falsas alarmas)."""
    global _WORDFREQ_AVAILABLE
    if _WORDFREQ_AVAILABLE is False:
        return 8.0
    try:
        from wordfreq import zipf_frequency

        _WORDFREQ_AVAILABLE = True
        return zipf_frequency(word, "es")
    except Exception:
        _WORDFREQ_AVAILABLE = False
        return 8.0


# Mapa de "letra sin tilde" -> "letra con tilde". Genera candidatos DE
# ACENTO agregando un signo a la vez, nunca cambiando qué letra es — así el
# resultado siempre es, por construcción, una variante de solo-tildes del
# original (no hace falta un chequeo de seguridad aparte: no hay forma de
# que este generador produzca una palabra con letras distintas).
#
# OJO: "n" -> "ñ" se sacó de este mapa a propósito. A diferencia de un
# vocal con tilde, la ñ es una letra distinta en español: hay demasiados
# pares de palabras reales que solo difieren en n/ñ y significan algo
# completamente distinto (cono/coño, pena/peña, mono/moño, ano/año,
# sonar/soñar) — wordfreq muchas veces puntúa más alto la versión con ñ,
# así que este generador terminaba "corrigiendo" palabras correctas hacia
# una palabra real pero distinta (caso encontrado en producción: "cono"
# de helado -> "coño"). Los casos de ñ que sí queremos arreglar (p.ej.
# "espana" -> "España") se agregan a mano en _BASIC_REPLACEMENTS, donde
# el cambio es explícito por palabra y no una regla genérica por letra.
_ACCENT_MAP = {"a": "á", "e": "é", "i": "í", "o": "ó", "u": "ú"}

# Qué tan más común tiene que ser el candidato acentuado que el original
# para aceptarlo como corrección (escala Zipf). Evita "corregir" una
# palabra ya válida por una variante rara que casualmente calce.
_ACCENT_MIN_IMPROVEMENT = 0.3


def _guess_accent_correction(lowered: str) -> Optional[str]:
    """Encuentra la mejor variante de `lowered` agregando UNA tilde/eñe,
    comparando qué tan común es cada candidato en español (wordfreq) contra
    el original. Reemplaza la búsqueda general de pyspellchecker.correction()
    (~100ms por palabra, contra un diccionario de 86 mil palabras) por unas
    pocas consultas directas (~1ms cada una) — mismo resultado para el caso
    que de verdad importa (tildes que el OCR/scraping se comió), sin la
    lentitud ni el riesgo de que sugiera una palabra real pero distinta
    (comprobado que eso pasaba: "hemos" -> "menos", "aeroluz" -> "alianza").
    Devuelve None si ningún candidato mejora claramente al original.
    """
    original_freq = _word_zipf(lowered)
    best_candidate = None
    best_freq = original_freq
    for i, ch in enumerate(lowered):
        accented = _ACCENT_MAP.get(ch)
        if not accented:
            continue
        candidate = lowered[:i] + accented + lowered[i + 1:]
        freq = _word_zipf(candidate)
        if freq > best_freq:
            best_freq = freq
            best_candidate = candidate
    if best_candidate and best_freq >= original_freq + _ACCENT_MIN_IMPROVEMENT:
        return best_candidate
    return None


def _fuzzy_recover_protected_term(word: str, protected_terms: Sequence[str]):
    """Intenta recuperar un término protegido (marca/nombre propio del
    cliente) a partir de una versión garabateada por OCR, ej. "Gaeroluz" ->
    "Aeroluz" si "Aeroluz" está en la lista de términos protegidos.

    Solo se usa con palabras que empiezan en mayúscula (candidatas a nombre
    propio) y SOLO contra la lista de términos protegidos — nunca contra el
    diccionario general, que es donde un corrector genérico puede inventar
    un reemplazo incorrecto para un nombre propio real (comprobado: el
    diccionario en español "corrige" aeroluz -> alianza, dos palabras reales
    pero completamente distintas).
    """
    try:
        from rapidfuzz import fuzz, process
    except Exception:
        return None
    candidates = [term for term in protected_terms if term and term[:1].isupper()]
    if not candidates:
        return None
    match = process.extractOne(word, candidates, scorer=fuzz.ratio, score_cutoff=SPELLCHECK_FUZZY_THRESHOLD)
    return match[0] if match else None


def _spellcheck_pass(text: str, protected_terms: Sequence[str]) -> str:
    """Segundo filtro (Nivel 1): corrige errores ortográficos obvios de una
    sola letra (típicamente tildes que el OCR/scraping se comió, ej.
    "proxima" -> "próxima") y recupera nombres propios garabateados que
    calzan con un término protegido del cliente.

    La corrección de palabras en minúscula usa _guess_accent_correction, que
    SOLO puede producir variantes de solo-tildes por construcción (nunca
    cambia una letra por otra) — no hace falta un corrector ortográfico
    general de por medio. Se probó primero con pyspellchecker.correction()
    y se descartó: además de tardar ~100ms por palabra (inviable con
    volúmenes reales de comentarios), sugiere constantemente reemplazos
    reales pero DISTINTOS para palabras perfectamente correctas (probado:
    "hemos" -> "menos", "vives" -> "vivez", "trajo" -> "trato", "aeroluz" ->
    "alianza").

    Palabras que empiezan en mayúscula (candidatas a nombre propio):
    primero se intenta recuperar contra un término protegido (ver
    _fuzzy_recover_protected_term); si no calza, caen igual a
    _guess_accent_correction, nunca a una corrección de letras distintas.
    """
    if not protected_terms and _WORDFREQ_AVAILABLE is False:
        return text

    def replace_word(match: "re.Match[str]") -> str:
        word = match.group(0)
        if len(word) < 3:
            return word
        is_capitalized = word[:1].isupper()
        # Solo se intenta recuperar una marca si la palabra NO es una palabra común del español: "Aire" se parece a
        # "Air-a" (cliente) y se reemplazaba en "Aire acondicionado" (Tanda 3 del 29-nov-2026). El ruido real de OCR
        # ("Gaeroluz") es rarísimo en wordfreq, así que se sigue recuperando.
        if is_capitalized and _word_zipf(word.lower()) < WORDFREQ_SUSPICIOUS_THRESHOLD:
            recovered = _fuzzy_recover_protected_term(word, protected_terms)
            if recovered:
                return recovered
        lowered = word.lower()
        correction = _guess_accent_correction(lowered)
        if not correction:
            return word
        if is_capitalized:
            correction = correction[:1].upper() + correction[1:]
        return correction

    return _WORD_RE.sub(replace_word, text)


def _is_blank(value) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    text = str(value).strip()
    return not text or text.lower() in {"nan", "none", "null"}


def _normalize_spaces(text: str) -> str:
    text = text.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _strip_control_chars(text: str) -> str:
    kept = []
    for ch in text:
      # Mantiene letras, números, puntuación normal y emojis básicos; elimina controles invisibles.
        cat = unicodedata.category(ch)
        if cat.startswith("C") and ch not in "\n\r\t":
            continue
        kept.append(ch)
    return "".join(kept)


def _remove_scraping_noise(text: str) -> str:
    text = re.sub(r"[|•]{2,}", " ", text)
    text = re.sub(r"[_=~]{2,}", " ", text)
    text = re.sub(r"([.,;:!?]){2,}", r"\1", text)
    text = re.sub(r"\b([A-Za-zÁÉÍÓÚÜÑáéíóúüñ])(?:\s+\1\b){3,}", " ", text)
    text = re.sub(r"\b([A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,})\s+\1\b", r"\1", text, flags=re.I)
    text = re.sub(r"\bSSS+[A-Z]*\b", " ", text)
    text = re.sub(r"^(?:[A-Z]{2,4}\s+){2,}", "", text.strip())
    text = re.sub(r"\b(?:[A-Za-z]\s+){6,}[A-Za-z]\b", " ", text)
    return _normalize_spaces(text)


def _collapse_repeated_letters(text: str) -> str:
    """Reduce cualquier racha de 3+ letras idénticas seguidas a 2 (ej.
    "criollla" -> "criolla", "pEErrros" no se toca porque "rr" ya son solo
    2). En español estándar no existen 3 letras idénticas consecutivas
    dentro de una palabra, así que esto es seguro sin revisar diccionario."""
    return re.sub(r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ])\1{2,}", r"\1\1", text)


# wordfreq le da frecuencia sorprendentemente alta a letras sueltas (ej.
# "r"=5.07, "g"=4.82 en escala Zipf) — probablemente porque aparecen mucho
# como iniciales, viñetas de lista ("a)", "b)") o ruido en el corpus. Eso
# hacía que el segmentador prefiriera partir palabras reales en letras
# sueltas antes que dejarlas completas (comprobado: "raza" -> "r a z a").
# Por eso los segmentos de 1-2 letras NO se evalúan por frecuencia: solo se
# permiten si están en esta lista cerrada de palabras reales de una o dos
# letras en español. Cualquier otro fragmento corto queda descartado como
# segmento válido.
_VALID_SHORT_WORDS = {
    "a", "e", "o", "u", "y",
    "de", "la", "el", "en", "es", "un", "no", "si", "ya", "va",
    "mi", "tu", "su", "me", "te", "se", "lo", "le", "ni", "os",
}


def _segment_word_score(word: str):
    """Puntaje de `word` como segmento válido, o None si no se acepta como
    palabra independiente (ver _VALID_SHORT_WORDS para el porqué de las
    palabras de 1-2 letras).

    A las palabras cortas de la lista blanca se les da un puntaje bajo a
    propósito (1.0, muy por debajo de lo que vale una palabra real más
    larga): sirven para TAPAR huecos que ninguna palabra más larga puede
    cubrir, no para que el algoritmo prefiera partir una palabra real en
    pedazos con tal de sumar el puntaje de "a"/"de"/etc. — probado: con un
    puntaje alto, "raza" terminaba partido en "raz" + "a" porque "a" sola
    valía más que completar la palabra.
    """
    lowered = word.lower()
    if len(word) <= 2:
        return 1.0 if lowered in _VALID_SHORT_WORDS else None
    freq = _word_zipf(lowered)
    if len(word) == 3:
        # A esta longitud wordfreq tiene ruido real (probado: "der"=4.02,
        # "aza"=2.49 puntúan como si existieran en español). Las palabras
        # de 3 letras genuinas y comunes ("que", "son", "ver", "ave"...)
        # siempre miden >= 4.12 en la muestra probada; 4.1 separa ambos
        # grupos con margen.
        return freq if freq >= 4.1 else None
    return freq if freq > 0 else None


def _segment_fragment_run(chars: str, max_word_len: int = 15):
    """Programación dinámica: encuentra la partición de `chars` (sin
    espacios) en palabras reales de español que maximiza la frecuencia
    total — la misma técnica que se usa para separar hashtags pegados
    (ej. "amoelcafe" -> "amo el cafe"). Devuelve (palabras, puntaje) o
    (None, None) si no logra cubrir todo el texto con palabras reales
    reconocidas (ver _segment_word_score) — si una parte del texto no se
    puede explicar con ninguna palabra real, se descarta todo el intento
    en vez de forzar una partición dudosa.
    """
    n = len(chars)
    if n == 0 or n > max_word_len * 4:
        return None, None
    neg_inf = float("-inf")
    best_score = [neg_inf] * (n + 1)
    best_split = [None] * (n + 1)
    best_score[0] = 0.0
    for i in range(1, n + 1):
        for j in range(max(0, i - max_word_len), i):
            if best_score[j] == neg_inf:
                continue
            word = chars[j:i]
            score = _segment_word_score(word)
            if score is None:
                continue
            candidate = best_score[j] + score
            if candidate > best_score[i]:
                best_score[i] = candidate
                best_split[i] = (j, word)
    if best_score[n] == neg_inf:
        return None, None
    words: List[str] = []
    i = n
    while i > 0:
        step = best_split[i]
        if step is None:
            return None, None
        j, word = step
        words.append(word)
        i = j
    words.reverse()
    return words, best_score[n]


def _merge_split_word_fragments(text: str) -> str:
    """Corrige espacios espurios METIDOS DENTRO de una palabra — ruido
    típico de OCR sobre texto superpuesto en imagen/video (ej. "qu e" ->
    "que", "r a za" -> "raza"). Solo mira rachas de 2+ fragmentos cortos
    (<=3 letras) separados por espacios, y usa _segment_fragment_run para
    decidir si re-unirlos mejora claramente el puntaje total frente a
    dejarlos como estaban.

    Solo se INTENTA el re-armado si al menos uno de los fragmentos de la
    racha NO es ya una palabra válida por sí solo — si "de", "la" y "paz"
    ya son las tres palabras reales, no hay nada que reparar y ni se llama
    al segmentador. Sin este freno, una secuencia de palabras cortas
    correctas se llegó a dañar (probado: "de la paz" -> "Del a paz",
    porque "del" también es una contracción real de español y a veces
    puntúa más alto que "de" + "la" por separado).
    """
    tokens = text.split(" ")
    n = len(tokens)
    result: List[str] = []
    i = 0
    while i < n:
        token = tokens[i]
        if token and len(token) <= 3 and _WORD_RE.fullmatch(token):
            j = i
            run: List[str] = []
            while j < n and tokens[j] and len(tokens[j]) <= 3 and _WORD_RE.fullmatch(tokens[j]):
                run.append(tokens[j])
                j += 1
            has_invalid_fragment = any(_segment_word_score(w) is None for w in run)
            if len(run) >= 2 and has_invalid_fragment:
                original_score = sum((_segment_word_score(w) or 0.0) for w in run)
                segmented, segmented_score = _segment_fragment_run("".join(run))
                if segmented is not None and segmented != run and segmented_score > original_score + 1.0:
                    result.extend(segmented)
                    i = j
                    continue
            result.extend(run)
            i = j
            continue
        result.append(token)
        i += 1
    return " ".join(result)


def _protector(replacements: Dict[str, str]):
    """Devuelve la función que cambia cada coincidencia por su PROPIO marcador (guarda el texto exacto)."""
    def protect(match):
        token = f"{_TOKEN_ABRE}{len(replacements)}{_TOKEN_CIERRA}"
        replacements[token] = match.group(0)
        return token
    return protect


def _protect_web(text: str, replacements: Dict[str, str]) -> str:
    """Enlaces, correos, dominios y menciones/hashtags. Va ANTES de cualquier limpieza: si no, el paso que quita
    letras repetidas convertía "www" en "ww" y el enlace ya no se reconocía (visto: "ww.Popayán.gov.co")."""
    protect = _protector(replacements)
    for patron in (_URL_RE, _EMAIL_RE, _DOMAIN_RE, _MENTION_RE):
        text = patron.sub(lambda m: m.group(0) if _TOKEN_RE.fullmatch(m.group(0)) else protect(m), text)
    return text


def _protect_terms(text: str, protected_terms: Sequence[str],
                   replacements: Dict[str, str] | None = None) -> tuple[str, Dict[str, str]]:
    replacements = {} if replacements is None else replacements
    protect = _protector(replacements)
    text = _protect_web(text, replacements)

    for term in sorted(set(protected_terms), key=len, reverse=True):
        if not term:
            continue
        # \b en ambos lados: protege el término como PALABRA completa, no
        # como subcadena. Sin esto, un término protegido como "Aeroluz"
        # también haría match dentro de una palabra garabateada como
        # "Gaeroluz" (G+aeroluz) y la dejaría intacta tal cual venía del
        # OCR, sin darle nunca la oportunidad al recuperador difuso de
        # _spellcheck_pass de reconstruirla correctamente.
        # Cada coincidencia lleva su propio marcador: con uno solo por término, "AlcaldiaPopayan" y
        # "alcaldiapopayan" volvían ambos escritos igual.
        pattern = re.compile(r"\b" + re.escape(term) + r"\b", re.I)
        text = pattern.sub(protect, text)

    text = _PROTECTED_TOKEN_RE.sub(protect, text)
    return text, replacements


def _restore_terms(text: str, replacements: Mapping[str, str]) -> str:
    """Devuelve cada marcador a su texto. Del último al primero y hasta que no quede ninguno: un marcador
    puede quedar guardado DENTRO de otro (antes salían "@@@0@@@" sueltos en el Excel)."""
    for _ in range(len(replacements) + 1):
        if not _TOKEN_RE.search(text):
            break
        for token in reversed(list(replacements)):
            text = text.replace(token, replacements[token])
    return text


def _apply_basic_dictionary(text: str) -> str:
    def replace_word(match):
        word = match.group(0)
        replacement = _BASIC_REPLACEMENTS.get(word.lower())
        return replacement if replacement else word

    return re.sub(r"\b[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+\b", replace_word, text)


def _sentence_case(text: str) -> str:
    if not text:
        return text
    # Si ya parece titular con mayúsculas controladas o contiene muchas siglas, no fuerza estilo.
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return text
    upper_ratio = sum(1 for ch in letters if ch.isupper()) / max(len(letters), 1)
    if upper_ratio > 0.45 and len(text) > 18:
        text = text.lower()
    text = text[0].upper() + text[1:] if text else text
    text = re.sub(r"([.!?]\s+)([a-záéíóúüñ])", lambda m: m.group(1) + m.group(2).upper(), text)
    return text


def _safe_enough(original: str, cleaned: str) -> bool:
    if not cleaned:
        return False
    if len(cleaned) < 4 and len(original.strip()) >= 4:
        return False
    # Evita cambios agresivos: si eliminó demasiado contenido, conserva original.
    if len(cleaned) < len(original.strip()) * 0.45 and len(original.strip()) > 40:
        return False
    return True


def limpiar_titulo(titulo_original, protected_terms: Iterable[str] | None = None, enabled: bool | None = None, log: bool = False) -> str:
    """Limpia un título de forma conservadora.

    Devuelve siempre un string. Si la corrección no es segura, devuelve el original normalizado.
    """
    if enabled is None:
        enabled = TITLE_CLEANING_ENABLED
    if _is_blank(titulo_original):
        return ""

    original = str(titulo_original)
    normalized_original = _normalize_spaces(_strip_control_chars(original))
    if not enabled or len(normalized_original) < 4:
        return normalized_original

    terms = list(PALABRAS_PROTEGIDAS)
    if protected_terms:
        terms.extend(str(term) for term in protected_terms if str(term).strip())

    replacements: Dict[str, str] = {}
    text = _protect_web(normalized_original, replacements)   # enlaces intactos en todos los pasos
    text = _remove_scraping_noise(text)
    text = _collapse_repeated_letters(text)
    text = _merge_split_word_fragments(text)
    normalized_original = _restore_terms(text, replacements)
    protected_text, replacements = _protect_terms(text, terms, replacements)
    cleaned = _remove_scraping_noise(protected_text)
    cleaned = _apply_basic_dictionary(cleaned)
    cleaned = _spellcheck_pass(cleaned, terms)
    cleaned = _sentence_case(cleaned)
    cleaned = _restore_terms(cleaned, replacements)
    cleaned = _normalize_spaces(cleaned)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    cleaned = re.sub(r"([¿¡])\s+", r"\1", cleaned)

    if not _safe_enough(normalized_original, cleaned):
        cleaned = normalized_original

    if log and cleaned != normalized_original:
        print("[TITLE CLEANER]")
        print(f'Original: "{normalized_original}"')
        print(f'Corregido: "{cleaned}"')

    return cleaned


def clean_row_titles(row: MutableMapping[str, object], protected_terms: Iterable[str] | None = None, enabled: bool = True, log: bool = False) -> MutableMapping[str, object]:
    """Limpia columnas de título/texto existentes sin alterar otras columnas.

    Title/Snippet/Full Text suelen traer el mismo texto repetido (así arma
    las filas map_to_mention_export): sin memoria, se limpiaba la MISMA
    cadena hasta 3 veces por fila — todo el trabajo de _spellcheck_pass y
    _merge_split_word_fragments multiplicado por 3 para nada. Con un caché
    por fila, el texto repetido se limpia una sola vez.
    """
    cache: Dict[str, str] = {}
    for col in TITLE_COLUMNS:
        if col in row and not _is_blank(row.get(col)):
            original = str(row.get(col))
            if original not in cache:
                cache[original] = limpiar_titulo(original, protected_terms=protected_terms, enabled=enabled, log=log)
            row[col] = cache[original]
    return row


def clean_csv_titles(csv_path: Path, protected_terms: Iterable[str] | None = None, enabled: bool = True, log: bool = False) -> Dict[str, int]:
    """Limpia títulos dentro de un CSV existente preservando columnas, filas y orden."""
    import csv

    csv_path = Path(csv_path)
    if not enabled or not csv_path.exists():
        return {"rows": 0, "changed": 0}
    text = csv_path.read_text(encoding="utf-8-sig", errors="replace")
    # El separador sale de la fila de encabezados: adivinarlo con una muestra del contenido fallaba con textos largos
    # (notas completas llenas de comas y punto y comas) y corría las columnas.
    encabezado = text.split("\n", 1)[0]
    delimiter = ";" if encabezado.count(";") > encabezado.count(",") else ","

    class RowDialect(csv.excel):
        pass

    RowDialect.delimiter = delimiter

    import io

    # io.StringIO y no text.splitlines(): un campo entre comillas puede traer saltos de línea.
    rows = list(csv.DictReader(io.StringIO(text, newline=""), dialect=RowDialect))
    if not rows:
        return {"rows": 0, "changed": 0}
    fieldnames = list(rows[0].keys())
    changed = 0
    for row in rows:
        before = {col: row.get(col) for col in TITLE_COLUMNS if col in row}
        clean_row_titles(row, protected_terms=protected_terms, enabled=enabled, log=log)
        after = {col: row.get(col) for col in TITLE_COLUMNS if col in row}
        if after != before:
            changed += 1
    # Escribir en un archivo temporal y reemplazar al final (en vez de abrir
    # csv_path directamente en "w") evita que un error a mitad de escritura
    # deje el CSV truncado: open(csv_path, "w") borra el contenido original
    # de inmediato, así que si writerows() falla después de escribir solo
    # una parte de las filas, se pierden datos reales ya capturados.
    tmp_path = csv_path.with_name(csv_path.name + ".tmp")
    with tmp_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, dialect=RowDialect)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp_path, csv_path)
    return {"rows": len(rows), "changed": changed}


def clean_xlsx_titles(xlsx_path: Path, protected_terms: Iterable[str] | None = None, enabled: bool = True, log: bool = False) -> Dict[str, int]:
    """Limpia títulos dentro de un XLSX preservando formato, columnas, filas y orden."""
    if not enabled:
        return {"rows": 0, "changed": 0}
    from openpyxl import load_workbook

    xlsx_path = Path(xlsx_path)
    wb = load_workbook(xlsx_path)
    ws = wb.active
    header_row = None
    header_to_col: Dict[str, int] = {}
    for row_idx in range(1, min(ws.max_row, 15) + 1):
        values = [str(ws.cell(row=row_idx, column=col).value or "").strip() for col in range(1, ws.max_column + 1)]
        if any(value in TITLE_COLUMNS for value in values):
            header_row = row_idx
            header_to_col = {value: idx + 1 for idx, value in enumerate(values) if value}
            break
    if not header_row:
        return {"rows": 0, "changed": 0}

    cols = [header_to_col[col] for col in TITLE_COLUMNS if col in header_to_col]
    changed = 0
    for row_idx in range(header_row + 1, ws.max_row + 1):
        row_changed = False
        for col_idx in cols:
            cell = ws.cell(row=row_idx, column=col_idx)
            before = cell.value
            after = limpiar_titulo(before, protected_terms=protected_terms, enabled=enabled, log=log)
            if after != (_normalize_spaces(str(before)) if before is not None else ""):
                cell.value = after
                row_changed = True
        if row_changed:
            changed += 1
    if changed:
        # Mismo motivo que en clean_csv_titles: guardar primero en un
        # archivo temporal y reemplazar evita dejar el .xlsx corrupto si
        # wb.save() falla a mitad de escritura.
        tmp_path = xlsx_path.with_name(xlsx_path.name + ".tmp")
        wb.save(tmp_path)
        os.replace(tmp_path, xlsx_path)
    return {"rows": max(ws.max_row - header_row, 0), "changed": changed}


def spellcheck_report(text, protected_terms: Iterable[str] | None = None) -> List[str]:
    """Filtro de revisión: lista las palabras que TODAVÍA podrían tener un
    error ortográfico después de la limpieza (poco comunes en español, ver
    WORDFREQ_SUSPICIOUS_THRESHOLD). No modifica nada — es una revisión de lo
    ya corregido, no una corrección más. Palabras protegidas (marcas, URLs,
    menciones, siglas) se excluyen siempre.
    """
    if _is_blank(text):
        return []

    terms = list(PALABRAS_PROTEGIDAS)
    if protected_terms:
        terms.extend(str(term) for term in protected_terms if str(term).strip())

    protected_text, _ = _protect_terms(_normalize_spaces(_strip_control_chars(str(text))), terms)
    words = _WORD_RE.findall(protected_text)

    suspicious: List[str] = []
    seen = set()
    for word in words:
        if len(word) < 3:
            continue
        lowered = word.lower()
        if lowered in seen:
            continue
        if _word_zipf(lowered) < WORDFREQ_SUSPICIOUS_THRESHOLD:
            seen.add(lowered)
            suspicious.append(word)
    return suspicious




def review_mapped_rows(mapped_rows, headers: Iterable[str], protected_terms: Iterable[str] | None = None) -> Dict[str, object]:
    """Revisa los títulos de las filas ya mapeadas EN MEMORIA (mapped_rows, lo
    mismo que se acaba de escribir al .xlsx), sin volver a abrir el archivo.
    """
    result: Dict[str, object] = {"cells_checked": 0, "cells_flagged": 0, "details": []}

    if _WORDFREQ_AVAILABLE is None:
        _word_zipf("prueba")
    if _WORDFREQ_AVAILABLE is False:
        result["note"] = "wordfreq no está instalado; se omitió la revisión ortográfica."
        return result

    cols = [col for col in TITLE_COLUMNS if col in set(headers)]
    for row_idx, mapped in enumerate(mapped_rows, start=10):
        for col_name in cols:
            value = mapped.get(col_name)
            if _is_blank(value):
                continue
            result["cells_checked"] += 1
            suspicious = spellcheck_report(value, protected_terms=protected_terms)
            if suspicious:
                result["cells_flagged"] += 1
                result["details"].append({"row": row_idx, "column": col_name, "words": suspicious})
    return result
