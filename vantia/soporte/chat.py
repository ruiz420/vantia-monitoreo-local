"""Motor del robot de soporte: pregunta -> respuesta escrita, acciones y sugerencias."""
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from vantia.soporte import base, diagnostico
from vantia.soporte.buscador import Indice

# Umbrales del puntaje BM25 (ver tests/test_soporte.py).
PUNTAJE_ALTO = 6.0
PUNTAJE_MINIMO = 2.5

PREGUNTAS_SUGERIDAS = [
    "¿Cómo hago una tanda?",
    "¿Dónde quedan los archivos?",
    "La sesión de Instagram venció",
    "¿Cómo configuro la API de YouTube?",
]

_indice: Dict[str, object] = {"entradas": None, "indice": None}


def _indice_actual() -> Indice:
    entradas = base.cargar()
    if _indice["entradas"] != entradas:
        _indice.update(entradas=entradas, indice=Indice(entradas))
    return _indice["indice"]  # type: ignore[return-value]


def _paquete(entrada: base.Entrada, confianza: str, todas: Dict[str, base.Entrada], extra: str = "") -> Dict:
    relacionadas = [{"id": r, "titulo": todas[r].titulo} for r in entrada.relacionadas if r in todas]
    return {
        "ok": True,
        "mode": "local",
        "id": entrada.id,
        "titulo": entrada.titulo,
        "answer": (extra + "\n\n" if extra else "") + entrada.respuesta,
        "acciones": entrada.acciones,
        "relacionadas": relacionadas,
        "confianza": confianza,
        "sources": [entrada.titulo],
    }


def registrar_sin_respuesta(pregunta: str, ruta: Optional[Path]) -> None:
    """Guarda las preguntas que el robot no supo contestar, para que se agreguen a la base."""
    if not ruta or not pregunta.strip():
        return
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with ruta.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"fecha": datetime.now().isoformat(timespec="seconds"), "pregunta": pregunta.strip()},
                               ensure_ascii=False) + "\n")
    except OSError:
        pass


def responder(pregunta: str, ruta_sin_respuesta: Optional[Path] = None) -> Dict:
    entradas = base.cargar()
    todas = base.por_id(entradas)
    pregunta = (pregunta or "").strip()
    if not pregunta or not entradas:
        return {"ok": True, "mode": "local", "answer": "Escribe tu duda y te respondo. Por ejemplo:",
                "acciones": [], "relacionadas": [], "sugerencias": PREGUNTAS_SUGERIDAS, "confianza": "ninguna", "sources": []}

    resultados = _indice_actual().buscar(pregunta, limite=3)
    if resultados and resultados[0][1] >= PUNTAJE_MINIMO:
        entrada, puntaje = resultados[0]
        confianza = "alta" if puntaje >= PUNTAJE_ALTO else "media"
        paquete = _paquete(entrada, confianza, todas)
        if confianza == "media":
            # Poco seguro: se contesta igual, pero se ofrecen las otras coincidencias.
            ya = {r["id"] for r in paquete["relacionadas"]}
            paquete["relacionadas"] += [{"id": e.id, "titulo": e.titulo} for e, _ in resultados[1:] if e.id not in ya]
        return paquete

    registrar_sin_respuesta(pregunta, ruta_sin_respuesta)
    return {
        "ok": True, "mode": "local", "confianza": "baja", "id": "", "titulo": "",
        "answer": ("No encontré una respuesta para eso. Anoté tu pregunta para que se agregue al robot. "
                   "Mientras tanto prueba con otras palabras, pulsa «¿Qué pasó?» para revisar el último error "
                   "o elige una de estas guías."),
        "acciones": [], "sources": [],
        "relacionadas": [{"id": e.id, "titulo": e.titulo} for e, _ in resultados] or
                        [{"id": e.id, "titulo": e.titulo} for e in entradas[:3]],
        "sugerencias": PREGUNTAS_SUGERIDAS,
    }


def abrir_entrada(entrada_id: str) -> Dict:
    entradas = base.cargar()
    todas = base.por_id(entradas)
    entrada = todas.get(entrada_id)
    if not entrada:
        return {"ok": False, "answer": "Esa guía ya no existe.", "acciones": [], "relacionadas": []}
    return _paquete(entrada, "alta", todas)


def diagnosticar(estado_config: Dict, trabajos: Dict[str, dict]) -> Dict:
    """«¿Qué pasó?»: explica el último error conocido y lista lo que falta configurar."""
    entradas = base.cargar()
    todas = base.por_id(entradas)
    trabajo = diagnostico.ultimo_trabajo(trabajos)
    hallazgos: List[str] = []
    acciones: List[Dict[str, str]] = []
    relacionadas: List[Dict[str, str]] = []
    vistos = set()

    for texto in diagnostico.textos_de_error(trabajo):
        entrada_id = diagnostico.entrada_para_error(texto)
        resumen = texto.strip().splitlines()[0][:220]
        if entrada_id and entrada_id in todas and entrada_id not in vistos:
            vistos.add(entrada_id)
            entrada = todas[entrada_id]
            hallazgos.append(f"• {entrada.titulo}\n  Error visto: «{resumen}»\n  {entrada.respuesta.splitlines()[0]}")
            acciones += [a for a in entrada.acciones if a not in acciones]
            relacionadas.append({"id": entrada.id, "titulo": "Ver la guía completa: " + entrada.titulo})
        elif not entrada_id:
            hallazgos.append(f"• Error sin guía conocida: «{resumen}». Pulsa «Copiar diagnóstico» y compártelo con soporte.")

    pendientes = diagnostico.pendientes_de_configuracion(estado_config)
    if pendientes:
        hallazgos.append("Falta configurar:\n" + "\n".join(f"  - {p['que']}" for p in pendientes))
        acciones.append({"texto": "Abrir Configuración", "panel": "config"})
    if not hallazgos:
        hallazgos.append("No veo errores recientes ni nada pendiente de configurar. Si algo no funciona, cuéntame qué intentabas hacer.")
    version = (estado_config.get("app_version") or {}).get("version", "—") if isinstance(estado_config.get("app_version"), dict) else estado_config.get("app_version", "—")
    return {
        "ok": True, "mode": "local", "id": "diagnostico", "titulo": "Diagnóstico",
        "answer": "Esto es lo que encontré (versión " + str(version) + "):\n\n" + "\n\n".join(hallazgos),
        "acciones": acciones, "relacionadas": relacionadas, "confianza": "alta", "sources": ["Estado de la app"],
    }


def texto_para_soporte(estado_config: Dict, trabajos: Dict[str, dict], limite_logs: int = 25) -> str:
    """Resumen para pegar en un mensaje a soporte: versión, estado y últimas líneas del log (sin claves)."""
    trabajo = diagnostico.ultimo_trabajo(trabajos) or {}
    sesiones = estado_config.get("sessions", {})
    lineas = [
        f"Versión: {estado_config.get('app_version')}",
        "Sesiones: " + ", ".join(f"{k}={'sí' if v else 'no'}" for k, v in sesiones.items()),
        f"API YouTube: {'sí' if estado_config.get('youtube_api_key') else 'no'}",
        f"Último trabajo: {trabajo.get('id', '—')} · estado={trabajo.get('status', '—')}",
        f"Error: {trabajo.get('error') or '—'}",
        "--- últimas líneas del log ---",
    ] + [str(x) for x in (trabajo.get("logs") or [])[-limite_logs:]]
    return "\n".join(lineas)
