"""Todos los scrapers deben poder cargarse (sintaxis válida, imports presentes)
y ningún archivo de código debe tener texto dañado por codificación (UTF-8 leído
como Windows-1252, que convierte la «ó» de «sesión» en dos letras raras)."""
import re
import subprocess
from pathlib import Path

import pytest

from vantia.config import load_module
from vantia.jobs import SCRAPERS

RAIZ = Path(__file__).resolve().parent.parent
# Primer byte de una letra acentuada o símbolo UTF-8 (Ã, Â, â) seguido de un segundo byte
# leído como Windows-1252. Escrito con escapes para que este archivo no se detecte a sí mismo.
TEXTO_DANADO = re.compile("[ÃÂâ][\u0080-¿Œ-™]")


@pytest.mark.parametrize("plataforma", sorted(SCRAPERS))
def test_el_scraper_carga(plataforma):
    assert load_module(f"carga_{plataforma}", SCRAPERS[plataforma]["path"])


def test_sin_texto_danado_por_codificacion():
    archivos = subprocess.check_output(["git", "ls-files", "*.py", "*.js", "*.html", "*.md"], cwd=RAIZ, text=True).splitlines()
    danados = []
    for nombre in archivos:
        texto = (RAIZ / nombre).read_text(encoding="utf-8", errors="replace")
        if TEXTO_DANADO.search(texto):
            danados.append(nombre)
    assert danados == [], f"texto con codificación dañada en: {danados}"
