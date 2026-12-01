"""Casos reales de la Tanda 1 del 29-nov-2026: el limpiador de títulos dañaba enlaces y cambiaba "esta" por "está"."""
import title_cleaner as t

TERMINOS = ["Alcaldía de Popayán", "AlcaldiaPopayan", "alcaldiapopayan", "Facebook", "Instagram"]

DESCRIPCION = ("Más información en www.popayan.gov.co Twitter: https://twitter.com/AlcaldiaPopayan "
               "Facebook: https://www.facebook.com/AlcaldiaPopayan Instagram: http://instagram.com/alcaldiapopayan "
               "Linkedin: https://www.linkedin.com/company/alcaldiadepopayan")


def test_enlaces_quedan_intactos():
    limpio = t.limpiar_titulo(DESCRIPCION, protected_terms=TERMINOS)
    assert "@@@" not in limpio
    for enlace in ("www.popayan.gov.co", "https://twitter.com/AlcaldiaPopayan", "https://www.facebook.com/AlcaldiaPopayan",
                   "http://instagram.com/alcaldiapopayan", "https://www.linkedin.com/company/alcaldiadepopayan"):
        assert enlace in limpio, enlace


def test_dominio_sin_http_no_se_corrige():
    limpio = t.limpiar_titulo("Conoce más en popayan.gov.co/pot #popayán", protected_terms=TERMINOS)
    assert "popayan.gov.co/pot" in limpio and "Popayán.gov" not in limpio


def test_correo_intacto():
    limpio = t.limpiar_titulo("Escríbenos a contacto@popayan.gov.co para mas informacion")
    assert "contacto@popayan.gov.co" in limpio
    assert "más información" in limpio                       # el resto sí se sigue corrigiendo


def test_esta_demostrativo_no_se_vuelve_esta_verbo():
    assert "esta época" in t.limpiar_titulo("Vamos a disfrutar de esta época con conciencia")
    assert t.limpiar_titulo("Esta medida facilitará la movilidad").startswith("Esta medida")
    assert "está mejorando" in t.limpiar_titulo("¡Popayán está mejorando!")


def test_cada_coincidencia_conserva_sus_mayusculas():
    limpio = t.limpiar_titulo("Síguenos: AlcaldiaPopayan en X y alcaldiapopayan en TikTok", protected_terms=["AlcaldiaPopayan"])
    assert "AlcaldiaPopayan en X" in limpio and "alcaldiapopayan en TikTok" in limpio


def test_palabra_comun_no_se_cambia_por_la_marca_del_cliente():
    """Tanda 3 del 29-nov-2026: «Aire acondicionado» salía «Air-a acondicionado» (Air-a es el cliente)."""
    limpio = t.limpiar_titulo("Caribe, iBlack Friday! Aire acondicionado All Easy Pro", protected_terms=["Air-a"])
    assert "Aire acondicionado" in limpio
    # el ruido real de OCR sí se sigue recuperando
    assert "Aeroluz" in t.limpiar_titulo("Vuela con Gaeroluz a Cartagena", protected_terms=["Aeroluz"])


def test_marcador_dentro_de_otro_se_restaura():
    repl = {}
    texto = t._protect_web("ver https://www.facebook.com/AlcaldiaPopayan", repl)
    texto, repl = t._protect_terms(texto, ["AlcaldiaPopayan"], repl)
    assert t._restore_terms(texto, repl) == "ver https://www.facebook.com/AlcaldiaPopayan"
    # caso a mano: el marcador 0 quedó guardado dentro del 1
    m0, m1 = f"{t._TOKEN_ABRE}0{t._TOKEN_CIERRA}", f"{t._TOKEN_ABRE}1{t._TOKEN_CIERRA}"
    assert t._restore_terms(f"x {m1}", {m0: "Med", m1: f"https://a.co/{m0}"}) == "x https://a.co/Med"


def test_texto_ya_danado_por_versiones_viejas_no_se_multiplica():
    """Excel viejos traen "@@@0@@@" escritos de verdad: deben pasar sin cambios, nunca crecer."""
    danado = "Twitter: https://twitter.com/@@@0@@@ Facebook: https://ww.@@@2@@@.com/@@@0@@@ y mas informacion"
    limpio = t.limpiar_titulo(danado, protected_terms=TERMINOS)
    assert "https://twitter.com/@@@0@@@" in limpio and "https://ww.@@@2@@@.com/@@@0@@@" in limpio
    assert len(limpio) < len(danado) + 10
    assert "" not in limpio and "" not in limpio
