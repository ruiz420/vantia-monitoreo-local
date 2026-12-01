"""Programación de capturas: corre TODAS las tandas solas, a una hora del PC, con espera y reconexión entre tandas.

- Hora de inicio (hora local del PC), una vez o todos los días.
- Tandas en orden (Tanda 1, Tanda 2, …): cada una con todos sus clientes y redes, igual que «Iniciar tanda» con la tanda
  elegida (LinkedIn queda fuera: necesita que se peguen los enlaces).
- Entre una tanda y la siguiente espera N minutos (15 por defecto) para no provocar bloqueos. Al empezar esa espera
  refresca las sesiones de Instagram y Facebook (las abre sin ventana con la sesión guardada, comprueba que sigan
  activas y guarda la sesión renovada, cifrada). Si una red cerró la sesión del todo, lo avisa y sigue: la app no guarda
  contraseñas para volver a entrar sola.
- Guarda en la carpeta elegida (p. ej. una carpeta de OneDrive), con la misma estructura de carpetas de las tandas.
- La app debe estar abierta y el PC encendido; mientras corre, evita que Windows suspenda el equipo.
Se guarda en Configuracion/programacion.json.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional

from vantia.config import CONFIG_DIR, EXTRACTIONS_DIR

ARCHIVO = "programacion.json"
INTERVALO_DEFECTO = 15
REDES_AUTOMATICAS = ("instagram", "facebook", "youtube", "tiktok")      # LinkedIn necesita enlaces pegados a mano
MAX_ATRASO_MIN = 60          # si la app estaba cerrada a la hora programada, solo arranca si va menos de una hora tarde
_estado = {"job_id": "", "vigilante": None}
_lock = threading.Lock()


def ruta() -> Path:
    return CONFIG_DIR / ARCHIVO


def carpeta_defecto() -> str:
    return str(EXTRACTIONS_DIR / "Tandas")


def cargar() -> Dict:
    try:
        datos = json.loads(ruta().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        datos = {}
    return {
        "activa": bool(datos.get("activa")),
        "hora": str(datos.get("hora") or ""),
        "diaria": bool(datos.get("diaria", True)),
        "intervalo_min": int(datos.get("intervalo_min") or INTERVALO_DEFECTO),
        "carpeta": str(datos.get("carpeta") or carpeta_defecto()),
        "proxima": str(datos.get("proxima") or ""),
        "ultima": datos.get("ultima") or {},
    }


def guardar(datos: Dict) -> Dict:
    ruta().parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta().with_name(ARCHIVO + ".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporal, ruta())
    return datos


def _validar_hora(hora: str) -> str:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", hora or "")
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError("Escribe la hora como HH:MM (por ejemplo 05:00).")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def proxima_ejecucion(hora: str, ahora: Optional[datetime] = None) -> datetime:
    """La próxima vez que el reloj del PC marque esa hora (hoy si aún no pasó, si no mañana)."""
    ahora = ahora or datetime.now()
    hh, mm = (int(x) for x in _validar_hora(hora).split(":"))
    objetivo = ahora.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return objetivo if objetivo > ahora else objetivo + timedelta(days=1)


def _orden_natural(nombre: str):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", nombre or "")]


def tandas_disponibles(perfiles: Optional[List[Dict]] = None) -> List[str]:
    """Nombres de las tandas con al menos un cliente, en orden natural (Tanda 2 antes que Tanda 10)."""
    perfiles = perfiles if perfiles is not None else _perfiles()
    return sorted({(p.get("tanda") or "").strip() for p in perfiles if (p.get("tanda") or "").strip()}, key=_orden_natural)


def _perfiles() -> List[Dict]:
    from vantia.config import profiles_public_list

    return list(profiles_public_list().get("profiles") or [])


def payload_de_tanda(tanda: str, perfiles: Optional[List[Dict]] = None, carpeta: str = "", max_comentarios: int = 1000) -> Dict:
    """Lo mismo que arma la pantalla al elegir una tanda: cada cliente con todas sus redes (salvo LinkedIn)."""
    perfiles = perfiles if perfiles is not None else _perfiles()
    clientes = []
    for p in perfiles:
        if (p.get("tanda") or "").strip() != tanda:
            continue
        redes = [r for r in REDES_AUTOMATICAS if (p.get("cuentas") or {}).get(r)]
        if redes:
            clientes.append({"profile_id": p.get("id"), "redes": redes, "enlaces": {"linkedin": ""}})
    return {"mode": "tanda", "clientes": clientes, "historias_desde": "instagram", "tanda": tanda,
            "max_comments": max_comentarios, "omitir_repetidos": True, **({"carpeta_base": carpeta} if carpeta else {})}


# ------------------------------------------------------------------------------------------------ reconexión de cuentas
_SESIONES = {"instagram": ("https://www.instagram.com/", "sessionid", ".instagram.com"),
             "facebook": ("https://www.facebook.com/", "c_user", ".facebook.com")}


def refrescar_sesiones(log: Callable[[str], None] = print) -> Dict[str, str]:
    """Abre Instagram y Facebook sin ventana con la sesión guardada, comprueba que sigan activas y guarda la sesión
    renovada (cifrada). Devuelve {red: "activa" | "vencida" | "sin sesión" | "error"}."""
    import asyncio

    from vantia.config import FACEBOOK_SESSION_PATH, INSTAGRAM_SESSION_PATH, boveda

    rutas = {"instagram": INSTAGRAM_SESSION_PATH, "facebook": FACEBOOK_SESSION_PATH}

    async def revisar() -> Dict[str, str]:
        from playwright.async_api import async_playwright

        resultado = {}
        async with async_playwright() as p:
            navegador = await p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
            try:
                for red, (url, cookie, dominio) in _SESIONES.items():
                    estado = boveda().storage_state(rutas[red])
                    if not estado:
                        resultado[red] = "sin sesión"
                        continue
                    contexto = await navegador.new_context(storage_state=estado, locale="es-CO")
                    try:
                        pagina = await contexto.new_page()
                        await pagina.goto(url, wait_until="domcontentloaded", timeout=40000)
                        await pagina.wait_for_timeout(5000)
                        nombres = {c["name"] for c in await contexto.cookies() if dominio.strip(".") in c.get("domain", "")}
                        if "/login" in pagina.url or "/accounts/login" in pagina.url or cookie not in nombres:
                            resultado[red] = "vencida"
                        else:
                            await boveda().guardar_storage_state(contexto, rutas[red])
                            resultado[red] = "activa"
                    except Exception:
                        resultado[red] = "error"
                    finally:
                        await contexto.close()
            finally:
                await navegador.close()
        return resultado

    try:
        resultado = asyncio.run(revisar())
    except Exception as exc:
        log(f"  ⚠ No se pudieron revisar las sesiones: {exc}")
        return {}
    for red, estado in resultado.items():
        texto = {"activa": "activa y renovada", "vencida": "VENCIDA: reconéctala en Configuración → Cuentas conectadas",
                 "sin sesión": "sin cuenta conectada", "error": "no se pudo revisar"}.get(estado, estado)
        log(f"  {red.capitalize()}: {texto}")
    return resultado


# ------------------------------------------------------------------------------------------------ ejecución
def _no_suspender(activo: bool) -> None:
    """Mientras corre la programación, Windows no suspende el equipo (vuelve a lo normal al terminar)."""
    try:
        import ctypes

        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if activo else 0))
    except Exception:
        pass


def run_programacion(job_id: str, plan: Dict, run_tanda=None, refrescar=None, dormir=time.sleep) -> None:
    """Corre todas las tandas en orden con la espera y la reconexión entre una y otra. `run_tanda`, `refrescar` y
    `dormir` se pueden reemplazar en las pruebas."""
    from vantia import jobs as J

    if run_tanda is None:
        from vantia.tandas.ejecutor import run_tanda
    refrescar = refrescar or refrescar_sesiones
    job = J.jobs[job_id]

    def log(texto: str) -> None:
        with J.jobs_lock:
            job["logs"].append(texto)

    tandas = plan.get("tandas") or tandas_disponibles()
    intervalo = max(0, int(plan.get("intervalo_min") or INTERVALO_DEFECTO))
    carpeta = plan.get("carpeta") or carpeta_defecto()
    with J.jobs_lock:
        job.update(status="running", mode="programacion", started_at=datetime.now().isoformat(timespec="seconds"),
                   stop_requested=False, programacion={"tandas": tandas, "actual": "", "hechas": [], "carpeta": carpeta})
    log(f"Programación: {len(tandas)} tandas ({', '.join(tandas)}), {intervalo} min entre tandas. Guarda en: {carpeta}")
    _no_suspender(True)
    resumen = []
    try:
        Path(carpeta).mkdir(parents=True, exist_ok=True)
        for n, tanda in enumerate(tandas, 1):
            if job.get("stop_requested"):
                log("Programación detenida antes de empezar " + tanda + ".")
                break
            payload = payload_de_tanda(tanda, carpeta=carpeta, max_comentarios=int(plan.get("max_comentarios") or 1000))
            if not payload["clientes"]:
                log(f"— {tanda}: sin clientes con redes automáticas; se salta.")
                continue
            sub = J.crear_job()
            with J.jobs_lock:
                job["programacion"]["actual"] = tanda
                job["sub_job"] = sub
            log(f"▶ {tanda} ({n} de {len(tandas)}): {len(payload['clientes'])} clientes.")
            vigia = threading.Thread(target=_reflejar, args=(job, J.jobs[sub], J), daemon=True)
            vigia.start()
            try:
                run_tanda(sub, payload)
            finally:
                J.jobs[sub]["_fin_reflejo"] = True
                vigia.join(timeout=5)
            sub_job = J.jobs[sub]
            res = (sub_job.get("tanda") or {}).get("resumen") or {}
            linea = f"✔ {tanda}: {sub_job.get('status')} — {res.get('listo', 0)} listos, {res.get('error', 0)} con error, {res.get('omitido', 0)} omitidos."
            log(linea)
            resumen.append({"tanda": tanda, "estado": sub_job.get("status"), **{k: res.get(k, 0) for k in ("listo", "error", "omitido")}})
            with J.jobs_lock:
                job["programacion"]["hechas"].append(tanda)
            if n < len(tandas) and not job.get("stop_requested"):
                log(f"⏸ Espera de {intervalo} min antes de la siguiente tanda. Reconectando cuentas...")
                refrescar(log)
                fin = time.time() + intervalo * 60
                while time.time() < fin and not job.get("stop_requested"):
                    dormir(min(5, max(0, fin - time.time())))
        estado_final = "detenida" if job.get("stop_requested") else "completa"
        with J.jobs_lock:
            job.update(status="done", finished_at=datetime.now().isoformat(timespec="seconds"), result=carpeta)
        log(f"Programación {estado_final}: {len(resumen)} tandas corridas.")
    except Exception as exc:
        with J.jobs_lock:
            job.update(status="error", error=str(exc), finished_at=datetime.now().isoformat(timespec="seconds"))
        log(f"Error en la programación: {exc}")
    finally:
        _no_suspender(False)
        datos = cargar()
        datos["ultima"] = {"fecha": datetime.now().isoformat(timespec="seconds"), "tandas": resumen, "job_id": job_id}
        guardar(datos)


def _reflejar(padre: Dict, hijo: Dict, J) -> None:
    """Muestra en el trabajo de la programación el avance de la tanda en curso y pasa el «detener» a la tanda."""
    vistos = 0
    while True:
        with J.jobs_lock:
            if hijo.get("tanda"):
                padre["tanda"] = hijo["tanda"]
            nuevos = hijo["logs"][vistos:]
            vistos += len(nuevos)
            padre["logs"].extend("   " + l for l in nuevos)
            if padre.get("stop_requested"):
                hijo["stop_requested"] = True
        if hijo.get("_fin_reflejo"):
            return
        time.sleep(1)


def iniciar_ahora(plan: Optional[Dict] = None) -> str:
    from vantia import jobs as J

    with _lock:
        en_curso = _estado["job_id"] and J.jobs.get(_estado["job_id"], {}).get("status") in ("queued", "running")
        if en_curso:
            raise ValueError("La programación ya está corriendo.")
        datos = cargar()
        plan = {**datos, **(plan or {})}
        job_id = J.crear_job()
        _estado["job_id"] = job_id
    threading.Thread(target=run_programacion, args=(job_id, plan), daemon=True).start()
    return job_id


def programar(hora: str, diaria: bool, intervalo_min: int, carpeta: str) -> Dict:
    hora = _validar_hora(hora)
    if int(intervalo_min) < 0 or int(intervalo_min) > 240:
        raise ValueError("La espera entre tandas debe estar entre 0 y 240 minutos.")
    carpeta = (carpeta or "").strip() or carpeta_defecto()
    datos = cargar()
    datos.update(activa=True, hora=hora, diaria=bool(diaria), intervalo_min=int(intervalo_min), carpeta=carpeta,
                 proxima=proxima_ejecucion(hora).isoformat(timespec="minutes"))
    return guardar(datos)


def cancelar() -> Dict:
    datos = cargar()
    datos.update(activa=False, proxima="")
    return guardar(datos)


def estado() -> Dict:
    from vantia import jobs as J

    datos = cargar()
    job = J.jobs.get(_estado["job_id"]) if _estado["job_id"] else None
    en_curso = None
    if job:
        prog = job.get("programacion") or {}
        en_curso = {"job_id": _estado["job_id"], "status": job.get("status"), "actual": prog.get("actual", ""),
                    "hechas": prog.get("hechas", []), "tandas": prog.get("tandas", []), "logs": job.get("logs", [])[-12:]}
    return {**datos, "tandas_disponibles": tandas_disponibles(), "en_curso": en_curso}


def _revisar_hora(ahora: Optional[datetime] = None) -> Optional[str]:
    """Si ya es la hora programada (y nada más está corriendo), arranca. Devuelve el id del trabajo o None."""
    from vantia import jobs as J

    datos = cargar()
    if not datos["activa"] or not datos["proxima"]:
        return None
    ahora = ahora or datetime.now()
    proxima = datetime.fromisoformat(datos["proxima"])
    if ahora < proxima:
        return None
    if any(j.get("status") in ("queued", "running") for j in list(J.jobs.values())):
        return None                                          # otra captura en curso: espera a que termine
    if (ahora - proxima).total_seconds() > MAX_ATRASO_MIN * 60:
        # La app estaba cerrada a esa hora: no arranca de sorpresa horas después; queda para la próxima.
        datos["proxima"] = proxima_ejecucion(datos["hora"], ahora).isoformat(timespec="minutes") if datos["diaria"] else ""
        datos["activa"] = datos["diaria"]
        guardar(datos)
        return None
    datos["proxima"] = proxima_ejecucion(datos["hora"], ahora + timedelta(minutes=1)).isoformat(timespec="minutes") if datos["diaria"] else ""
    datos["activa"] = datos["diaria"]
    guardar(datos)
    return iniciar_ahora(datos)


def iniciar_vigilante() -> None:
    """Hilo que mira el reloj cada 30 s mientras la app está abierta."""
    with _lock:
        if _estado["vigilante"] and _estado["vigilante"].is_alive():
            return

        def vigilar():
            while True:
                try:
                    _revisar_hora()
                except Exception as exc:
                    print(f"Programación de capturas: {exc}")
                time.sleep(30)

        _estado["vigilante"] = threading.Thread(target=vigilar, daemon=True, name="programacion-capturas")
        _estado["vigilante"].start()
