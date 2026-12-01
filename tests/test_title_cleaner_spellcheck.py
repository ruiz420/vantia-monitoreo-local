"""Protege el filtro de corrección ortográfica ligera (Nivel 1) y el filtro
de revisión obligatorio antes de dar un archivo por terminado:

- Debe restaurar tildes evidentes que el OCR/scraping se comió ("proxima" ->
  "próxima"), incluso en nombres propios comunes ("Espana" -> "España").
- Debe recuperar nombres propios garabateados que calzan con un término
  protegido del cliente ("Gaeroluz" -> "Aeroluz" si "Aeroluz" está
  protegido).
- NUNCA debe cambiar una palabra correcta por otra palabra real pero
  distinta — el caso que motivó todo este diseño: el diccionario en español
  sugiere "aeroluz" -> "alianza", "hemos" -> "menos", "vives" -> "vivez",
  "trajo" -> "trato"; ninguno de esos cambios debe aplicarse nunca.
- El reporte de revisión no debe generar falsos positivos sobre palabras
  españolas comunes (el diccionario de pyspellchecker por sí solo marca
  "hemos"/"gracias"/"estamos" como inválidas; por eso se usa wordfreq).
"""
from title_cleaner import limpiar_titulo, spellcheck_report

PROTECTED = ["Aeroluz", "La Vuelta"]


def test_restores_missing_accents():
    assert limpiar_titulo("la proxima parada") == "La próxima parada"
    assert limpiar_titulo("entre 25 paises") == "Entre 25 países"


def test_restores_accent_on_common_proper_noun():
    result = limpiar_titulo("Vive en Espana desde hace anos", protected_terms=PROTECTED)
    assert "España" in result


def test_recovers_garbled_brand_name_via_protected_terms():
    result = limpiar_titulo("Nos encanta ver Gaeroluz tan de cerca", protected_terms=PROTECTED)
    assert "Aeroluz" in result
    assert "Gaeroluz" not in result


def test_never_replaces_a_correct_word_with_a_different_real_word():
    """Caso que motivó el diseño: el diccionario en español sugiere
    reemplazos reales pero incorrectos para palabras ya correctas. Ninguno
    de estos debe aplicarse jamás."""
    cases = {
        "Nos gusta volar con aeroluz siempre": "alianza",
        "Hemos estado muy felices, gracias a todos": "menos",
        "Trajo el paquete ayer": "trato",
        "Vives cerca de aqui": "vivez",
        "Conecta Espana con Latinoamerica": "conectar",
    }
    for original, forbidden_word in cases.items():
        result = limpiar_titulo(original, protected_terms=PROTECTED)
        assert forbidden_word not in result.lower(), f"{original!r} -> {result!r} (contiene {forbidden_word!r})"


def test_spellcheck_report_has_no_false_positives_on_common_words():
    text = "Hemos estado muy felices y agradecidos, gracias a todos"
    assert spellcheck_report(text, protected_terms=PROTECTED) == []


def test_spellcheck_report_flags_genuine_ocr_noise():
    text = limpiar_titulo(
        "Nos encanta ver Gaeroluz Glavuelta tan de cerca",
        protected_terms=PROTECTED,
    )
    report = spellcheck_report(text, protected_terms=PROTECTED)
    # "Aeroluz" ya se recuperó y es un término protegido: no debe aparecer.
    assert "Aeroluz" not in report
    # "Glavuelta" no calzó con ningún término protegido: sigue siendo ruido
    # genuino y debe quedar visible para revisión humana.
    assert "Glavuelta" in report


def test_merges_spurious_spaces_inserted_inside_a_word():
    """Ruido típico de OCR sobre texto superpuesto en imagen/video: un
    espacio se mete a mitad de una palabra."""
    assert limpiar_titulo("qu e") == "Que"
    assert limpiar_titulo("r a za") == "Raza"
    assert limpiar_titulo("de r a za criollla") == "De raza criolla"


def test_collapses_repeated_letters_inside_a_word():
    assert "criollla" not in limpiar_titulo("de raza criollla").lower()
    assert "criolla" in limpiar_titulo("de raza criollla").lower()


def test_never_turns_n_into_n_tilde_to_make_a_different_real_word():
    """Caso encontrado en producción: el corrector de tildes intentaba
    agregar la eñe como si fuera solo un acento más, y terminó cambiando
    "cono" (de helado) por "coño" (palabra vulgar) porque wordfreq puntúa
    más alto la versión con eñe. A diferencia de una vocal con tilde, la
    ñ es una letra distinta: hay demasiados pares reales que solo
    difieren en eso y significan algo totalmente distinto (cono/coño,
    pena/peña, mono/moño, sonar/soñar). Por eso "n" ya no está en
    _ACCENT_MAP; los casos de eñe que sí se quieren arreglar van a mano
    en _BASIC_REPLACEMENTS (ver "espana" -> "España")."""
    cases = ["cono", "pena", "mono", "sonar"]
    for text in cases:
        result = limpiar_titulo(text).lower()
        assert "ñ" not in result, f"{text!r} -> {result!r} (agregó una eñe indebida)"


def test_never_merges_a_sequence_of_already_valid_short_words():
    """Caso que motivó el freno de seguridad del re-armado de fragmentos:
    sin él, una secuencia de palabras cortas ya correctas se llegó a dañar
    (probado: "de la paz" -> "Del a paz", porque "del" también es una
    contracción real de español)."""
    cases = [
        "de la paz de mi tierra",
        "el que va a ver es el que sabe",
        "son las dos de la tarde y ya voy",
    ]
    for text in cases:
        result = limpiar_titulo(text)
        assert result.lower() == text.lower(), f"{text!r} -> {result!r} (no debía cambiar)"
