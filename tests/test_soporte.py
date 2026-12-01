"""Robot de soporte local: respuestas, diagnóstico y que la base no se quede obsoleta."""
import json
import re
from pathlib import Path

import pytest

from vantia.soporte import base, chat, diagnostico
from vantia.soporte.buscador import tokenizar

RAIZ = Path(__file__).resolve().parent.parent

# pregunta -> guía que debe responderla (si alguien cambia el buscador o la base, esto avisa)
PREGUNTAS_ESPERADAS = {
    "¿Cómo hago una tanda?": "tandas_que_son",
    "quiero capturar varios clientes": "tandas_que_son",
    "dónde quedan los archivos de la tanda": "tandas_resultado",
    "las historias son las mismas en fb e ig": "tandas_duplicar",
    "donde pongo los links de youtube": "tandas_enlaces",
    "la sesión de instagram venció": "sesion_vencida",
    "no me deja entrar a instagram": "sesion_renovar",
    "cómo configuro la api de youtube": "youtube_api",
    "se acabó la cuota de youtube": "youtube_cuota",
    "el enlace es una publicación de comunidad": "youtube_comunidad",
    "tiktok me pide captcha": "tiktok_captcha",
    "winerror 5 acceso denegado": "excel_abierto",
    "el excel no deja guardar": "excel_abierto",
    "por qué se repite el resource id": "excel_resource_id",
    "no abre la página": "iniciar_app",
    "como instalo esto desde github": "instalar_desde_git",
    "como actualizo la app": "actualizar_app",
    "me sale ModuleNotFoundError": "dependencias",
    "por qué el título dice PENDIENTE_Revisión": "historias_transcripcion",
    "no encontré el anillo de historias activas": "historias_sin_activas",
    "este contenido no está disponible en facebook": "facebook_usuario",
    "cuánto tarda una historia": "historias_lentas",
    "cómo evito que se repitan los comentarios de ayer": "tandas_repetidos",
    "quiero capturar todo otra vez": "tandas_repetidos",
    "cuál es la zona horaria del excel": "excel_fechas",
    "cómo pongo las cookies": "cookies_manual_general",
    "dónde está el modo manual": "cookies_manual_general",
    "cómo saco la cookie li_at": "cookies_linkedin",
    "cookie de tiktok": "cookies_tiktok",
    "dónde está sessionid": "cookies_tiktok",
    "dónde saco el csrftoken de instagram": "cookies_instagram",
    "dónde están c_user y xs": "cookies_facebook",
    "trae los seguidores de quien comenta en instagram": "seguidores_comentaristas",
}


@pytest.mark.parametrize("pregunta,esperada", PREGUNTAS_ESPERADAS.items())
def test_preguntas_frecuentes(pregunta, esperada):
    respuesta = chat.responder(pregunta)
    assert respuesta["id"] == esperada, (pregunta, respuesta["id"])
    assert respuesta["confianza"] in ("alta", "media")


def test_pregunta_desconocida_se_registra_y_ofrece_guias(tmp_path):
    registro = tmp_path / "soporte_sin_respuesta.jsonl"
    respuesta = chat.responder("receta de pizza napolitana", registro)
    assert respuesta["confianza"] == "baja" and respuesta["relacionadas"] and respuesta["sugerencias"]
    guardado = [json.loads(linea) for linea in registro.read_text(encoding="utf-8").splitlines()]
    assert guardado[0]["pregunta"] == "receta de pizza napolitana"


def test_pregunta_vacia_sugiere_ejemplos(tmp_path):
    respuesta = chat.responder("  ", tmp_path / "x.jsonl")
    assert respuesta["sugerencias"] and not (tmp_path / "x.jsonl").exists()


def test_buscador_ignora_tildes_mayusculas_y_vacias():
    assert tokenizar("¿CÓMO Configuro la API?") == tokenizar("como configuro api")
    assert "la" not in tokenizar("la sesión")


def test_parser_lee_acciones_y_relacionadas():
    texto = ("### a\nTítulo: Hola\nPreguntas: uno | dos\nPalabras: x, y\nAcciones: Ir -> panel:config; Ver -> entrada:b\n"
             "Relacionadas: b\nResponde:\nCuerpo\n- punto\n\n### b\nTítulo: Otra\nResponde:\nTexto")
    a, b = base.parsear(texto)
    assert a.preguntas == ["uno", "dos"] and a.palabras == ["x", "y"] and a.relacionadas == ["b"]
    assert a.acciones == [{"texto": "Ir", "panel": "config"}, {"texto": "Ver", "entrada": "b"}]
    assert a.respuesta == "Cuerpo\n- punto" and b.respuesta == "Texto"
    assert base.parsear("### sin_respuesta\nTítulo: Falta") == []  # una entrada incompleta se ignora


# ── diagnóstico ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("texto,entrada", [
    ("[WinError 5] Acceso denegado: 'x.xlsx.tmp'", "excel_abierto"),
    ("No encontré el anillo de historias activas para 'x'", "historias_sin_activas"),
    ("No hay sesión de Instagram guardada. Conéctala en Configuración → Cuentas conectadas", "sesion_renovar"),
    ("Falta la API Key de YouTube (Configuración).", "youtube_api"),
    ("Facebook dice que la página no está disponible (...) NOMBRE VISIBLE", "facebook_usuario"),
    ("No module named 'pytesseract'", "dependencias"),
    ("Falta la sesión de LinkedIn o la cookie li_at", "linkedin_sesion"),
    ("el scraper no generó el archivo de salida esperado", "comentarios_no_captura"),
])
def test_errores_conocidos_apuntan_a_su_guia(texto, entrada):
    assert diagnostico.entrada_para_error(texto) == entrada


def test_diagnosticar_explica_el_ultimo_error_y_lo_que_falta():
    trabajos = {
        "viejo": {"id": "viejo", "created_at": "2026-10-08T10:00:00", "status": "done", "error": ""},
        "nuevo": {"id": "nuevo", "created_at": "2026-10-09T10:00:00", "status": "error",
                  "error": "No hay sesión de Instagram guardada.", "logs": ["a", "b"]},
    }
    estado = {"sessions": {"instagram": False, "facebook": True}, "youtube_api_key": False, "app_version": "2.0.0"}
    respuesta = chat.diagnosticar(estado, trabajos)
    assert "sesión de Instagram" in respuesta["answer"].lower() or "Sesión de Instagram" in respuesta["answer"]
    assert "API Key de YouTube" in respuesta["answer"] and "2.0.0" in respuesta["answer"]
    assert {"texto": "Abrir Configuración", "panel": "config"} in respuesta["acciones"]


def test_diagnosticar_en_una_tanda_lee_los_pasos():
    trabajos = {"t": {"id": "t", "created_at": "2026-10-09", "status": "done", "tanda": {"pasos": [
        {"estado": "listo", "detalle": ""},
        {"estado": "error", "detalle": "[WinError 5] Acceso denegado: 'x.xlsx.tmp'"},
        {"estado": "omitido", "detalle": "Falta la sesión de LinkedIn o la cookie li_at (Configuración)."},
    ]}}}
    respuesta = chat.diagnosticar({"sessions": {"instagram": True, "facebook": True, "linkedin": True}, "youtube_api_key": True}, trabajos)
    assert "abierto" in respuesta["answer"].lower() and "LinkedIn" in respuesta["answer"]


def test_todo_en_orden_lo_dice():
    estado = {"sessions": {"instagram": True, "facebook": True, "linkedin": True}, "youtube_api_key": True}
    assert "No veo errores" in chat.diagnosticar(estado, {})["answer"]


def test_texto_para_soporte_no_incluye_claves():
    estado = {"sessions": {"instagram": True}, "youtube_api_key": True, "app_version": "2.0.0"}
    trabajos = {"t": {"id": "t", "status": "error", "error": "boom", "logs": ["línea 1", "línea 2"]}}
    texto = chat.texto_para_soporte(estado, trabajos)
    assert "línea 2" in texto and "boom" in texto and "AIza" not in texto and "API YouTube: sí" in texto


# ── la base no debe quedarse obsoleta ─────────────────────────────────────

def test_la_base_es_consistente():
    entradas = base.cargar()
    ids = [e.id for e in entradas]
    assert len(ids) == len(set(ids)) and len(ids) >= 30
    # Pantallas: las de la barra lateral y las que se abren desde un botón (p. ej. Videos en Próximos módulos).
    paneles = set(re.findall(r'data-(?:nav|jump)-panel="(\w+)"', (RAIZ / "vantia/web/static/index.html").read_text(encoding="utf-8")))
    for e in entradas:
        assert e.preguntas, f"{e.id}: sin preguntas de ejemplo"
        for r in e.relacionadas:
            assert r in ids, f"{e.id}: relacionada inexistente {r}"
        for a in e.acciones:
            if "entrada" in a:
                assert a["entrada"] in ids, f"{e.id}: acción a guía inexistente {a['entrada']}"
            if "panel" in a:
                assert a["panel"] in paneles, f"{e.id}: acción a pantalla inexistente {a['panel']}"


def test_las_reglas_de_error_apuntan_a_guias_existentes():
    ids = {e.id for e in base.cargar()}
    for _, entrada in diagnostico.REGLAS_DE_ERROR:
        assert entrada in ids, entrada


def test_toda_pantalla_y_red_esta_documentada():
    texto = (RAIZ / "knowledge/soporte.md").read_text(encoding="utf-8").lower()
    from vantia import jobs
    html = (RAIZ / "vantia/web/static/index.html").read_text(encoding="utf-8")
    paneles = set(re.findall(r'data-nav-panel="(\w+)"', html)) - {"future"}
    for panel in paneles:
        assert f"panel:{panel}" in texto, f"ninguna guía lleva a la pantalla «{panel}»"
    for red in ("instagram", "facebook", "youtube", "tiktok", "linkedin"):
        assert red in texto, f"la red {red} no aparece en la base"
    for plataforma in jobs.SCRAPERS:
        assert plataforma.split("_")[0] in texto, f"plataforma sin documentar: {plataforma}"
