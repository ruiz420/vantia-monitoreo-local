"""Texto completo, periodista y nombre del medio de una nota de prensa (Menciones por URL).

El sistema de carga espera en «Full Text» TODO el texto de la nota (no el resumen), el periodista en «Author» y el
medio en «Publication Name». Se saca del HTML de la nota:

1. El cuerpo que declara el propio medio (JSON-LD articleBody), que es lo más fiel.
2. Si no lo hay, trafilatura (extracción de texto de noticias, libre, Apache 2.0) en modo preciso; el modo amplio solo
   si el preciso se quedó corto.
3. Limpieza: menús, «Noticias relacionadas», pies de foto, secciones del sitio (horóscopo, crucigrama), líneas
   repetidas y noticias de la barra lateral (la nota va desde el primer párrafo relacionado con el título/resumen
   hasta el último).
4. Páginas de video (sin nota escrita) o textos muy cortos: se deja el resumen.
"""
from __future__ import annotations

import json
import re
import unicodedata

import logging

logging.getLogger("trafilatura").setLevel(logging.CRITICAL)   # sus avisos internos no le sirven al usuario
MINIMO_NOTA = 400
LIMITE_EXCEL = 32000                     # una celda de Excel admite 32.767 caracteres

_CORTE = re.compile(
    r"^(noticias? relacionadas?|hor[oó]scopo|crucigrama|nuestro mundo|lea tambi[eé]n|le puede interesar|"
    r"te puede interesar|m[aá]s noticias|tambi[eé]n te puede|s[ií]guenos|suscr[ií]bete|descarga la app|temas relacionados|"
    r"etiquetas|comentarios|publicidad|recomendados|lo m[aá]s le[ií]do|te recomendamos|otras noticias|[uú]ltimas noticias)\b",
    re.I)
_PIE_DE_FOTO = re.compile(r"(\bfoto(?:graf[ií]a)?s?\s*:|\bEFE/|\bimagen\s*:|\bcr[eé]dito\s*:|\(foto\b|AFP/)", re.I)
_BASURA = re.compile(r"^(equipo period[ií]stico.*|actualizado:?.*|noticia|video|compartir|whatsapp|facebook|x|twitter|"
                     r"telegram|copiar enlace|escuchar|guardar|autor|/\s*[\w ]{2,30}|redacci[oó]n\b.{0,40})$", re.I)
_VACIAS = set("para como este esta estos estas desde entre sobre pero porque cuando donde tras ante bajo hasta luego "
              "fueron había habían tiene tienen todos todas otras otros según durante también mientras".split())
_VIDEO = re.compile(r"/videos?[-/]", re.I)


def _jsonld(html_text: str):
    for bloque in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html_text or "", re.S | re.I):
        try:
            datos = json.loads(bloque.strip())
        except Exception:
            continue
        pila = datos if isinstance(datos, list) else [datos]
        while pila:
            d = pila.pop()
            if isinstance(d, dict):
                yield d
                pila.extend(v for v in d.values() if isinstance(v, (dict, list)))
            elif isinstance(d, list):
                pila.extend(d)


def _nombre(valor) -> str:
    if isinstance(valor, list):
        return ", ".join(n for n in (_nombre(v) for v in valor) if n)
    if isinstance(valor, dict):
        valor = valor.get("name") or ""
    valor = re.sub(r"\s+", " ", str(valor or "")).strip()
    return "" if re.match(r"https?://", valor) else valor


def _meta(html_text: str, clave: str) -> str:
    for patron in (rf'<meta[^>]+(?:property|name)=["\']{re.escape(clave)}["\'][^>]+content=["\']([^"\']*)["\']',
                   rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']{re.escape(clave)}["\']'):
        m = re.search(patron, html_text or "", re.I)
        if m:
            import html as _html
            return _html.unescape(m.group(1)).strip()
    return ""


def periodista(html_text: str) -> str:
    """Autor de la nota (persona), o "" si el medio no lo declara."""
    for d in _jsonld(html_text):
        if str(d.get("@type", "")).lower() in ("newsarticle", "article", "reportagenewsarticle", "blogposting") and d.get("author"):
            nombre = _nombre(d["author"])
            if nombre:
                return nombre
    for clave in ("author", "article:author", "dc.creator", "parsely-author"):
        nombre = _nombre(_meta(html_text, clave))
        if nombre:
            return nombre
    return ""


def separar_parrafos(texto: str) -> str:
    """El articleBody de muchos medios trae los párrafos pegados: «…en Cartagena.Las imágenes…», «…secuestradoresEn…»."""
    texto = re.sub(r"([.!?»”\"])(?=[A-ZÁÉÍÓÚÑ¿¡])", r"\1\n", texto or "")
    return re.sub(r"(?<=[a-záéíóúñ]{3})(?=[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+)", "\n", texto)


def _letras(texto: str) -> str:
    base = unicodedata.normalize("NFKD", (texto or "").lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in base if not unicodedata.combining(c)))


def nombre_del_medio(html_text: str, url: str = "") -> str:
    """Nombre del medio: entre el og:site_name (sin eslogan) y el publisher del JSON-LD, gana el que coincide con el
    dominio (p. ej. Diario Ejemplo y no la empresa CONGRESODIARIO que la publica)."""
    candidatos = []
    sitio = _meta(html_text, "og:site_name")
    if sitio:
        candidatos.append(re.split(r"\s+[-|–—]\s+", sitio, maxsplit=1)[0].strip())
    for d in _jsonld(html_text):
        if str(d.get("@type", "")).lower() in ("newsarticle", "article", "reportagenewsarticle", "blogposting", "webpage") and d.get("publisher"):
            nombre = _nombre(d["publisher"])
            if nombre:
                candidatos.append(nombre)
                break
    titulo = re.search(r"<title[^>]*>(.*?)</title>", html_text or "", re.S | re.I)
    if titulo:                                          # «Grupo Ejemplo: … - Diario Ejemplo Colombia»
        partes = re.split(r"\s+[-|–—]\s+", re.sub(r"\s+", " ", titulo.group(1)).strip())
        if len(partes) > 1 and len(partes[-1]) <= 60:
            candidatos.append(partes[-1])
    candidatos = [c for c in candidatos if c]
    if not candidatos:
        return ""
    dominio = _letras(re.sub(r"^https?://(www\.)?", "", url or "").split("/")[0].rsplit(".", 2)[0])
    for c in candidatos:
        if dominio and _letras(c) and (_letras(c) in dominio or dominio in _letras(c)):
            return c if not c.isupper() or len(candidatos) == 1 else next((x for x in candidatos if _letras(x) == _letras(c) and not x.isupper()), c)
    return candidatos[-1] if len(candidatos) > 1 else candidatos[0]


def _palabras(texto: str) -> set:
    base = unicodedata.normalize("NFKD", (texto or "").lower())
    base = "".join(c for c in base if not unicodedata.combining(c))
    return {w for w in re.findall(r"[a-z0-9]{5,}", base) if w not in _VACIAS}


def _limpiar(texto: str, titulo: str) -> str:
    lineas, vistas = [], set()
    for linea in (texto or "").splitlines():
        linea = re.sub(r"\s+", " ", linea).strip(" -•·")
        if not linea:
            continue
        if _CORTE.match(linea):
            if sum(len(x) for x in lineas) >= 600:
                break                                  # ya pasó la nota: lo que sigue es del sitio
            continue                                   # menú o sección al comienzo de la página
        if _BASURA.match(linea) or (_PIE_DE_FOTO.search(linea) and len(linea) < 260):
            continue
        clave = linea.lower()
        if clave in vistas or (titulo and clave == titulo.lower().strip()):
            continue
        vistas.add(clave)
        lineas.append(linea)
    return "\n".join(lineas)


def _solo_la_nota(texto: str, titulo: str, resumen: str) -> str:
    """Desde el primer párrafo relacionado con el título/resumen hasta el último (fuera barras laterales y relacionadas)."""
    clave = _palabras(titulo) | _palabras(resumen)
    if len(clave) < 3:
        return texto
    parrafos = texto.splitlines()
    puntaje = [len(_palabras(p) & clave) for p in parrafos]
    inicio = next((i for i, s in enumerate(puntaje) if s >= 2), None)
    if inicio is None:
        return ""
    fin = max(i for i, s in enumerate(puntaje) if s >= 1) + 1
    return "\n".join(parrafos[inicio:fin])


def texto_completo(html_text: str, url: str = "", titulo: str = "", resumen: str = "") -> str:
    """Todo el texto de la nota, o "" si no se pudo (el que llama deja el resumen)."""
    if not html_text or _VIDEO.search(url or ""):
        return ""
    declarado = next((re.sub(r"<[^>]+>", " ", d["articleBody"]) for d in _jsonld(html_text)
                      if isinstance(d.get("articleBody"), str) and len(d["articleBody"]) > 200), "")
    declarado = separar_parrafos(declarado)
    preciso = amplio = ""
    try:
        import trafilatura

        preciso = trafilatura.extract(html_text, url=url or None, include_comments=False, include_tables=False, favor_precision=True) or ""
        amplio = trafilatura.extract(html_text, url=url or None, include_comments=False, include_tables=False, favor_recall=True) or ""
    except Exception:
        pass
    declarado, preciso, amplio = (_solo_la_nota(_limpiar(t, titulo), titulo, resumen) for t in (declarado, preciso, amplio))
    if len(declarado) > MINIMO_NOTA:
        texto = declarado
    elif len(preciso) >= MINIMO_NOTA and len(preciso) >= len(amplio) * 0.6:
        texto = preciso
    else:
        texto = max(preciso, amplio, key=len)
    return texto[:LIMITE_EXCEL] if len(texto) >= MINIMO_NOTA else ""
