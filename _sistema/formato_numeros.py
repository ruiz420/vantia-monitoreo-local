"""Conversión de textos de conteos sociales ("41.595", "807 mil", "1,2 M",
"3.4K", "686M") a entero.

Esta misma función existía copiada, casi idéntica, en cuatro scrapers
distintos (Instagram Stories, Facebook Stories, LinkedIn Comments, URL List).
Cubre tanto el formato en inglés (coma de miles,
sufijo K/M/B) como el español (punto de miles, sufijo mil/M/millones).
"""
import re


def parse_social_count(texto: str) -> int:
    texto = (texto or "").strip().lower().replace("\xa0", " ")
    match = re.search(r"([\d.,]+)\s*(mil|k|m|millones|million|millón|b)?", texto)
    if not match:
        return 0
    number = match.group(1)
    suffix = (match.group(2) or "").lower()
    try:
        if suffix in {"mil", "k"}:
            value = float(number.replace(".", "").replace(",", ".")) * 1_000
        elif suffix in {"m", "millones", "million", "millón"}:
            value = float(number.replace(".", "").replace(",", ".")) * 1_000_000
        elif suffix == "b":
            value = float(number.replace(".", "").replace(",", ".")) * 1_000_000_000
        else:
            if "," in number and "." in number:
                value = float(number.replace(".", "").replace(",", "."))
            elif "." in number and len(number.rsplit(".", 1)[-1]) == 3:
                value = float(number.replace(".", ""))
            elif "," in number and len(number.rsplit(",", 1)[-1]) == 3:
                value = float(number.replace(",", ""))
            else:
                value = float(number.replace(",", "."))
        return int(round(value))
    except (ValueError, OverflowError):
        return 0
