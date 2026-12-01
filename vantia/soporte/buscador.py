"""Buscador BM25 en español, en Python puro (sin dependencias ni modelos).

Normaliza (minúsculas, sin tildes), quita palabras vacías, reduce cada palabra a su raíz
aproximada (los primeros 6 caracteres) y unifica sinónimos habituales del dominio.
"""
import math
import re
import unicodedata
from collections import Counter
from typing import Dict, List, Tuple

from vantia.soporte.base import Entrada

PALABRAS_VACIAS = set("""
a al algo ante con como cual cuales cuando de del desde donde el ella ellos en entre era es esta estan este esto
fue ha han hay la las le les lo los me mi mis mas muy no nos o para pero por porque que se si sin sobre su sus
te tengo tiene tu un una uno unos y ya yo quiero necesito puedo puede hacer hago hace favor ayuda ayudame
""".split())

# Variantes que significan lo mismo en esta aplicación (ya sin tildes y en minúsculas).
SINONIMOS = {
    "ingresar": "login", "entrar": "login", "acceder": "login", "contrasena": "login", "autenticar": "login",
    "caduco": "venc", "expiro": "venc", "vencio": "venc", "caducada": "venc", "expirada": "venc",
    "bajar": "descargar", "bajo": "descargar", "guardan": "guardar", "dejan": "guardar", "quedan": "guardar",
    "carpeta": "ruta", "directorio": "ruta", "ubicacion": "ruta",
    "fallo": "error", "falla": "error", "problema": "error", "fallando": "error", "roto": "error", "bug": "error",
    "lento": "tarda", "demora": "tarda", "demorando": "tarda", "tardando": "tarda", "demoro": "tarda",
    "reel": "reels", "tanda": "tandas", "grupo": "tandas", "lote": "tandas",
    "xlsx": "excel", "planilla": "excel", "hoja": "excel", "archivo": "excel",
    "comentarios": "comentario", "respuestas": "respuesta",
    "stories": "historia", "story": "historia", "estados": "historia",
    "clave": "api", "llave": "api", "key": "api", "token": "api", "tokens": "api",
    "duplicar": "duplic", "copiar": "duplic", "repetir": "duplic", "duplica": "duplic",
    "actualizacion": "actualiz", "actualizar": "actualiz", "update": "actualiz", "version": "actualiz",
    "instalar": "instal", "instalacion": "instal", "dependencias": "instal",
    "cierro": "cerrar", "cierra": "cerrar", "cerre": "cerrar", "abro": "abrir", "abre": "abrir", "abrir": "abrir",
    "aplicacion": "app", "programa": "app", "herramienta": "app",
    "links": "enlaces", "link": "enlaces", "enlace": "enlaces", "urls": "enlaces", "url": "enlaces", "direcciones": "enlaces",
    "pongo": "pegar", "poner": "pegar", "pego": "pegar", "pegar": "pegar", "agregar": "pegar", "agrego": "pegar",
    "captcha": "captcha", "verificacion": "captcha", "robot": "captcha", "bloqueo": "captcha", "bloqueado": "captcha",
}


def _sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def _raiz(palabra: str) -> str:
    palabra = SINONIMOS.get(palabra, palabra)
    return palabra if len(palabra) <= 6 else palabra[:6]


def tokenizar(texto: str) -> List[str]:
    palabras = re.findall(r"[a-z0-9ñ]+", _sin_tildes(str(texto or "").lower()))
    return [_raiz(p) for p in palabras if p not in PALABRAS_VACIAS and len(p) > 1]


class Indice:
    """Índice BM25 de las entradas. Título x3, preguntas x2, palabras clave x3, respuesta x1."""

    K1, B = 1.5, 0.75

    def __init__(self, entradas: List[Entrada]):
        self.entradas = entradas
        self.documentos: List[Counter] = []
        for e in entradas:
            tokens = (tokenizar(e.titulo) * 3 + tokenizar(" ".join(e.preguntas)) * 2
                      + tokenizar(" ".join(e.palabras)) * 3 + tokenizar(e.respuesta))
            self.documentos.append(Counter(tokens))
        # Una consulta casi igual a una pregunta de ejemplo debe ganar sobre coincidencias sueltas en el cuerpo.
        self.preguntas = [[set(tokenizar(q)) for q in e.preguntas] for e in entradas]
        self.largos = [sum(d.values()) for d in self.documentos]
        self.promedio = (sum(self.largos) / len(self.largos)) if self.largos else 1.0
        frecuencia: Counter = Counter()
        for d in self.documentos:
            frecuencia.update(d.keys())
        n = len(self.documentos)
        self.idf: Dict[str, float] = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in frecuencia.items()}

    def buscar(self, consulta: str, limite: int = 3) -> List[Tuple[Entrada, float]]:
        terminos = set(tokenizar(consulta))
        if not terminos:
            return []
        resultados = []
        for entrada, doc, largo, preguntas in zip(self.entradas, self.documentos, self.largos, self.preguntas):
            puntaje = 0.0
            for t in terminos:
                f = doc.get(t, 0)
                if f:
                    puntaje += self.idf.get(t, 0.0) * f * (self.K1 + 1) / (f + self.K1 * (1 - self.B + self.B * largo / self.promedio))
            # Premia que la consulta coincida con el título/preguntas, no solo con el cuerpo.
            tokens_clave = set(tokenizar(entrada.titulo + " " + " ".join(entrada.preguntas) + " " + " ".join(entrada.palabras)))
            cobertura = len(terminos & tokens_clave) / len(terminos)
            parecido = max((len(terminos & q) / len(terminos | q) for q in preguntas if q), default=0.0)
            if puntaje:
                resultados.append((entrada, puntaje * (0.5 + cobertura) + 10 * parecido))
        resultados.sort(key=lambda par: par[1], reverse=True)
        return resultados[:limite]
