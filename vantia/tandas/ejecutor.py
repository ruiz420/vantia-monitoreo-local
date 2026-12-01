"""Ejecuta una tanda: una cola de pasos (historias y redes con enlaces) por cliente.

No reimplementa ninguna captura: cada paso llama a `execute_selected_scraper` con
el mismo payload que ya envía la pantalla correspondiente. Un paso que falla se
marca y la tanda sigue con el siguiente. El estado se guarda en disco después de
cada paso (Extracciones/Tandas/<fecha>/estado.json).

Resultado: Extracciones/Tandas/<fecha>/<cliente>/ con UN Excel por cliente (historias +
posts y comentarios de todas las redes) y las carpetas de adjuntos de cada paso.

Orden por cliente: historias de Instagram → historias de Facebook → YouTube →
TikTok → LinkedIn (LinkedIn al final: es la captura más delicada).
"""
import csv
import json
import re
import shutil
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

from vantia.config import (
    sesion_guardada,
    CONFIG_DIR,
    EXTRACTIONS_DIR,
    FACEBOOK_SESSION_PATH,
    INSTAGRAM_SESSION_PATH,
    LINKEDIN_SESSION_PATH,
    find_profile,
    load_config,
    load_profiles,
    timestamp,
)
from vantia.tandas import historial as historial_mod
from vantia.tandas import publicaciones, referencias, tiktok_nuevos, youtube_comunidad, youtube_nuevos
from vantia.tipos_entrada import es_publicacion

TANDAS_DIR = EXTRACTIONS_DIR / "Tandas"
HISTORIAS_DIR = EXTRACTIONS_DIR / "Historias"
# El estado de la tanda es interno: se guarda aparte para no ensuciar las carpetas de resultados.
ESTADO_DIR = CONFIG_DIR / "Tandas"
EXTENSIONES_ADJUNTOS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4", ".mov", ".webm", ".m4v"}
# Tope por post para no dejar una tanda atascada en un video viral (YouTube cuesta ~1 unidad de cuota por 100 comentarios).
MAX_COMENTARIOS_POR_DEFECTO = 1000

# (red, tipo). Las redes con enlaces llevan posts + comentarios.
ORDEN_PASOS = (
    ("instagram", "historias"),
    ("facebook", "historias"),
    ("youtube", "posts_comentarios"),
    ("tiktok", "posts_comentarios"),
    ("linkedin", "posts_comentarios"),
)
REDES_CON_ENLACES = ("youtube", "tiktok", "linkedin")
ORDEN_RED_CUENTAS = ("instagram", "facebook", "youtube", "tiktok", "linkedin")
# Tanda automática: red de la que se capturan las historias que se copian a la otra
# ("ambas" = capturar las dos). Instagram por defecto: trae la fecha real de publicación.
HISTORIAS_DESDE_POR_DEFECTO = "instagram"
ETIQUETA_RED = {"instagram": "Instagram", "facebook": "Facebook", "youtube": "YouTube", "tiktok": "TikTok", "linkedin": "LinkedIn"}
PLATAFORMA_COMENTARIOS = {"youtube": "youtube", "tiktok": "tiktok", "linkedin": "linkedin"}


def _paso_nuevo(numero: int, perfil: Dict, red: str, tipo: str, usuario: str, urls: List[str]) -> Dict:
    return {
        "numero": numero,
        "cliente_id": perfil.get("id", ""),
        "cliente": perfil.get("name") or perfil.get("id", ""),
        "red": red,
        "tipo": tipo,
        "usuario": usuario,
        "urls": urls,
        "duplicar": "",          # historias: red en la que se duplican las filas (en vez de capturarla)
        "usuario_duplicado": "", # historias: cuenta de esa red que recibe la copia (tanda automática)
        "estado": "pendiente",   # pendiente | en_curso | listo | error | omitido | detenido
        "detalle": "",
        "resultado": "",
        "inicio": "",
        "fin": "",
    }


def problema_de_requisitos(paso: Dict, config: Dict) -> str:
    """Motivo por el que el paso no puede correr (vacío si todo está listo)."""
    red, tipo = paso["red"], paso["tipo"]
    if tipo == "historias":
        if not paso["usuario"]:
            return f"El cliente no tiene usuario de {ETIQUETA_RED[red]} configurado."
        if red == "instagram" and not sesion_guardada(INSTAGRAM_SESSION_PATH):
            return "Falta la sesión de Instagram (Configuración → «Conectar» en Instagram)."
        if red == "facebook":
            fb = config.get("facebook") or {}
            if not sesion_guardada(FACEBOOK_SESSION_PATH) and not (fb.get("cookies_raw") or (fb.get("c_user") and fb.get("xs"))):
                return "Falta la sesión de Facebook (Configuración → «Conectar» en Facebook)."
        return ""
    if paso.get("buscar_nuevos"):
        if not paso["usuario"]:
            return f"El cliente no tiene cuenta de {ETIQUETA_RED[red]} configurada (Configuración → Clientes) para buscar posts nuevos."
    elif not paso["urls"]:
        return f"No se pegó ningún enlace de {ETIQUETA_RED[red]}."
    if red == "youtube" and not config.get("youtube_api_key"):
        return "Falta la API Key de YouTube (Configuración)."
    if red == "linkedin":
        li = (config.get("linkedin") or {}).get("li_at")
        if not li and not sesion_guardada(LINKEDIN_SESSION_PATH):
            return "Falta la sesión de LinkedIn o la cookie li_at (Configuración)."
    return ""


def construir_pasos(payload: Dict, perfiles: Optional[Dict] = None, config: Optional[Dict] = None) -> List[Dict]:
    """payload["clientes"]: [{"profile_id": "2", "redes": {"instagram": true, "facebook": true,
    "youtube": "url\\nurl", "tiktok": "...", "linkedin": "..."}}] → lista de pasos en orden."""
    perfiles = perfiles if perfiles is not None else load_profiles().get("profiles", {})
    config = config if config is not None else load_config()
    pasos: List[Dict] = []
    for pedido in payload.get("clientes") or []:
        perfil = perfiles.get(str(pedido.get("profile_id"))) or find_profile(str(pedido.get("profile_id") or ""))
        if not perfil:
            raise ValueError(f"Cliente no encontrado: {pedido.get('profile_id')}")
        if isinstance(pedido.get("redes"), list):
            pedido = {"historias_desde": payload.get("historias_desde"), **pedido}
            pasos.extend(_pasos_por_cuenta(len(pasos), perfil, pedido, config))
            continue
        redes = pedido.get("redes") or {}
        # Historias de Instagram y Facebook suelen ser las mismas: con "duplicar_historias" solo se
        # captura una (Instagram si está marcada) y sus filas se copian a la red contraria.
        duplicar = bool(pedido.get("duplicar_historias"))
        fuente = next((r for r in ("instagram", "facebook") if redes.get(r)), None) if duplicar else None
        for red, tipo in ORDEN_PASOS:
            valor = redes.get(red)
            if not valor:
                continue
            if tipo == "historias" and duplicar and red != fuente:
                continue
            if tipo == "historias":
                usuario = ((perfil.get(red) or {}).get("username") or "").strip()
                urls: List[str] = []
            else:
                usuario = ((perfil.get(red) or {}).get("username") or "").strip()
                urls = publicaciones.limpiar_urls(valor)
            paso = _paso_nuevo(len(pasos) + 1, perfil, red, tipo, usuario, urls)
            if red == "tiktok" and pedido.get("buscar_nuevos_tiktok"):
                paso["buscar_nuevos"] = True
            if tipo == "historias" and duplicar:
                paso["duplicar"] = "facebook" if red == "instagram" else "instagram"
            motivo = problema_de_requisitos(paso, config)
            if motivo:
                paso["estado"], paso["detalle"] = "omitido", motivo
            pasos.append(paso)
    return pasos


def _clave_cuenta(red: str, cuenta: str) -> str:
    """Nombre de la cuenta sin mayúsculas ni signos, para emparejar Instagram con Facebook."""
    from vantia.config import usuario_de_cuenta

    return re.sub(r"[^a-z0-9]", "", usuario_de_cuenta(red, cuenta).lower())


def parejas_de_historias(cuentas: Dict[str, List[str]], desde: str) -> Dict[str, str]:
    """Cuentas de `desde` (instagram/facebook) cuyas historias se copian a la cuenta del mismo
    nombre en la otra red: {cuenta_origen: cuenta_destino}. Las demás se capturan aparte."""
    otra = {"instagram": "facebook", "facebook": "instagram"}.get(desde)
    if not otra:
        return {}
    destinos = {_clave_cuenta(otra, c): c for c in cuentas.get(otra) or []}
    parejas = {}
    for cuenta in cuentas.get(desde) or []:
        clave = _clave_cuenta(desde, cuenta)
        if clave and clave in destinos:
            parejas[cuenta] = destinos.pop(clave)
    return parejas


def _pasos_por_cuenta(inicio: int, perfil: Dict, pedido: Dict, config: Dict) -> List[Dict]:
    """Tanda automática: historias de cada cuenta de Instagram/Facebook y posts nuevos de
    cada cuenta de YouTube/TikTok (desde el último capturado). LinkedIn, por ahora, con
    los enlaces que se peguen. pedido = {"redes": ["instagram", ...], "enlaces": {"linkedin": "..."},
    "historias_desde": "instagram" | "facebook" | "ambas"}.

    Historias: la misma cuenta suele publicar lo mismo en Instagram y Facebook, así que por
    defecto se captura solo Instagram (trae la fecha real de publicación; Facebook no) y las
    filas se copian a la cuenta de Facebook del mismo nombre. "ambas" captura las dos."""
    from vantia.config import normalize_cuentas, usuario_de_cuenta

    elegidas = set(pedido.get("redes") or [])
    cuentas = normalize_cuentas(perfil.get("cuentas"))
    for red in ORDEN_RED_CUENTAS:
        # Cliente sin lista de cuentas en una red (creado con un solo usuario): se usa ese usuario.
        if not cuentas.get(red) and ((perfil.get(red) or {}).get("username") or "").strip():
            cuentas[red] = [perfil[red]["username"].strip()]
    enlaces = pedido.get("enlaces") or {}
    pasos: List[Dict] = []
    desde = pedido.get("historias_desde") or HISTORIAS_DESDE_POR_DEFECTO
    parejas = parejas_de_historias(cuentas, desde) if {"instagram", "facebook"} <= elegidas else {}
    if parejas and problema_de_requisitos(_paso_nuevo(0, perfil, desde, "historias", "cuenta", []), config):
        parejas = {}  # sin sesión en la red principal: cada red se captura por su cuenta
    copiadas = set(parejas.values())

    def agregar(red, tipo, usuario, urls, cuenta="", buscar=False):
        paso = _paso_nuevo(inicio + len(pasos) + 1, perfil, red, tipo, usuario, urls)
        paso["cuenta"] = cuenta
        if buscar:
            paso["buscar_nuevos"] = True
        motivo = problema_de_requisitos(paso, config)
        if motivo:
            paso["estado"], paso["detalle"] = "omitido", motivo
        pasos.append(paso)

    for red, tipo in ORDEN_PASOS:
        if red not in elegidas:
            continue
        extras = publicaciones.limpiar_urls(enlaces.get(red) or "") if red in REDES_CON_ENLACES else []
        if red == "linkedin":
            if extras:
                agregar(red, tipo, "", extras)
            else:
                paso = _paso_nuevo(inicio + len(pasos) + 1, perfil, red, tipo, "", [])
                paso["estado"], paso["detalle"] = "omitido", "La búsqueda automática de LinkedIn todavía no está lista: pega los enlaces de LinkedIn para capturarlos hoy."
                pasos.append(paso)
            continue
        lista = cuentas.get(red) or []
        if not lista:
            continue
        for posicion, cuenta in enumerate(lista):
            usuario = usuario_de_cuenta(red, cuenta)
            if tipo == "historias":
                if red != desde and cuenta in copiadas:
                    continue  # sus historias salen copiadas de la cuenta pareja
                agregar(red, tipo, usuario, [], cuenta)
                if cuenta in parejas:
                    otra = "facebook" if red == "instagram" else "instagram"
                    pasos[-1]["duplicar"] = otra
                    pasos[-1]["usuario_duplicado"] = usuario_de_cuenta(otra, parejas[cuenta])
            else:
                # Los enlaces pegados a mano van con la primera cuenta de esa red.
                agregar(red, tipo, usuario, extras if posicion == 0 else [], cuenta, buscar=True)
    return pasos


def resumen_de_pasos(pasos: List[Dict]) -> Dict:
    conteo = {"pendiente": 0, "en_curso": 0, "listo": 0, "error": 0, "omitido": 0, "detenido": 0}
    for paso in pasos:
        conteo[paso["estado"]] = conteo.get(paso["estado"], 0) + 1
    return conteo


def _guardar_estado(ruta: Path, pasos: List[Dict], payload: Dict) -> None:
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(
            json.dumps({"payload": payload, "pasos": pasos, "resumen": resumen_de_pasos(pasos)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


def _nombre_carpeta(texto: str) -> str:
    limpio = "".join(ch if ch.isalnum() or ch in " -_+" else "_" for ch in (texto or "")).strip(" ._")
    return " ".join(limpio.split()) or "cliente"


def _mover(origen: Path, carpeta_destino: Path, nombre: str) -> Path:
    """Mueve una carpeta o archivo de resultados dentro de la carpeta del cliente."""
    carpeta_destino.mkdir(parents=True, exist_ok=True)
    destino = carpeta_destino / nombre
    contador = 2
    while destino.exists():
        destino = carpeta_destino / f"{Path(nombre).stem} ({contador}){Path(nombre).suffix}"
        contador += 1
    try:
        shutil.move(str(origen), str(destino))
        return destino
    except OSError:
        return Path(origen)  # si no se puede mover, se deja donde está y se sigue


SEGUIDORES_NO_DISPONIBLE = "No disponible"
PATRON_ID_VIDEO = re.compile(r"/(?:video|v)/(\d{15,})")


def _completar_video_de_comentarios(filas: List[Dict], urls_posts: List[str]) -> None:
    """Un comentario sin el enlace de su video (o con uno que no es de los posts del paso) no
    quedaría debajo de su post en el Excel: se le asigna el post cuyo número de video aparece en
    su propio enlace (TikTok: …/video/<id> o m.tiktok.com/v/<id>.html)."""
    por_id = {}
    for url in urls_posts:
        m = PATRON_ID_VIDEO.search(str(url))
        if m:
            por_id[m.group(1)] = url
    if not por_id:
        return
    for fila in filas:
        if fila.get("video_url") in urls_posts:
            continue
        for campo in ("video_url", "comment_url", "video_id"):
            valor = str(fila.get(campo) or "")
            m = PATRON_ID_VIDEO.search(valor) or (re.fullmatch(r"\d{15,}", valor) and re.match(r"(\d+)", valor))
            if m and m.group(1) in por_id:
                fila["video_url"] = por_id[m.group(1)]
                fila["video_id"] = m.group(1)
                break


def _unir_comentarios_csv(csv_videos, filas_extra: List[Dict], destino: Path, urls_posts=None) -> Optional[Path]:
    """Un solo CSV de comentarios (formato del scraper de YouTube) con los de los videos y los de comunidad."""
    campos = ["video_id", "video_url", "tipo", "comment_id", "comment_url", "autor", "perfil_url",
              "texto", "fecha", "likes", "respuestas_count", "seguidores", "extraido_en"]
    filas: List[Dict] = []
    if csv_videos and Path(csv_videos).exists():
        with Path(csv_videos).open("r", encoding="utf-8-sig", newline="") as f:
            filas.extend(csv.DictReader(f))
    filas.extend(filas_extra)
    if not filas:
        return None
    for fila in filas:
        # Seguidores de quien comenta; si el scraper no los trajo, se dice explícitamente
        # (si quedara vacío, el Excel pondría los seguidores de la cuenta del cliente).
        if fila.get("seguidores") in (None, ""):
            fila["seguidores"] = SEGUIDORES_NO_DISPONIBLE
    _completar_video_de_comentarios(filas, urls_posts or [])
    with destino.open("w", newline="", encoding="utf-8-sig") as f:
        escritor = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        escritor.writeheader()
        escritor.writerows(filas)
    return destino


def _historias_de_respaldo(paso: Dict, base: Dict, scrape: Callable, procesar_historias: Callable, error: Exception):
    otra = paso["duplicar"]
    aviso = f"{ETIQUETA_RED[paso['red']]} falló ({error}); se capturó directo en {ETIQUETA_RED[otra]} @{paso['usuario_duplicado']}."
    print(aviso)
    try:
        resultado = scrape({**base, "username": paso["usuario_duplicado"], "platform": f"{otra}_stories",
                            "content_type": "stories", "duplicate_stories": False, "include_replies": False})
    except Exception as exc:
        if "historias activas" in str(exc):
            return [], aviso + " Sin historias activas en este momento."
        raise
    filas, nota = procesar_historias({**paso, "red": otra, "usuario": paso["usuario_duplicado"]}, resultado)
    return filas, " ".join(x for x in (aviso, nota) if x)


def ejecutar_paso(paso: Dict, payload: Dict, scrape: Callable, procesar_historias: Callable, procesar_enlaces: Callable):
    """Corre un paso y devuelve (filas del Excel, nota). `procesar_*` convierten el
    resultado del scraper en filas del Excel del cliente y ordenan sus archivos."""
    base = {"profile_id": paso["cliente_id"], "username": paso["usuario"]}
    if paso["tipo"] == "historias":
        try:
            resultado = scrape({**base, "platform": f"{paso['red']}_stories", "content_type": "stories",
                                "duplicate_stories": bool(paso.get("duplicar")), "include_replies": False,
                                "duplicate_target_username": paso.get("usuario_duplicado", "")})
        except Exception as exc:
            # Una cuenta sin historias publicadas es lo normal en una tanda larga: no es un fallo.
            if "historias activas" in str(exc):
                return [], "Sin historias activas en este momento."
            if not paso.get("usuario_duplicado"):
                raise
            # Si la red principal falla (p. ej. sesión vencida), se captura directo la cuenta pareja.
            return _historias_de_respaldo(paso, base, scrape, procesar_historias, exc)
        return procesar_historias(paso, resultado)

    red = paso["red"]
    notas: List[str] = []
    maximo = payload.get("max_comments") or MAX_COMENTARIOS_POR_DEFECTO
    urls = list(paso["urls"])
    comunidad: Dict[str, Dict] = {}
    filas_comunidad: List[Dict] = []
    if red == "youtube":
        # Las publicaciones de comunidad (youtube.com/post/...) no existen para la API: se leen de la página.
        for url in [u for u in urls if youtube_comunidad.id_publicacion(u)]:
            try:
                info, comentarios = youtube_comunidad.capturar(url, maximo)
                comunidad[url] = info
                filas_comunidad.extend(youtube_comunidad.filas_comentarios(url, info, comentarios))
            except Exception as exc:
                notas.append(f"No se pudo leer la publicación de comunidad {url}: {exc}")
        desconocidos = [u for u in urls if not publicaciones.id_youtube(u) and not youtube_comunidad.id_publicacion(u)]
        if desconocidos:
            notas.append("Enlace(s) de YouTube no reconocido(s) (ni video ni publicación de comunidad): " + ", ".join(desconocidos))
        urls = [u for u in urls if publicaciones.id_youtube(u)]

    comentarios = None
    if urls:
        try:
            comentarios = scrape({
                **base,
                "platform": PLATAFORMA_COMENTARIOS[red],
                "urls": "\n".join(urls),
                "include_replies": bool(payload.get("include_replies", True)),
                "max_comments": maximo,
                "order": payload.get("order") or "time",
            }, export=False)
        except RuntimeError as exc:
            # El scraper no escribe CSV si ningún enlace trajo comentarios. El post
            # existe igual: se entrega su fila sola y se avisa en el detalle.
            if "no generó el archivo" not in str(exc):
                raise
            notas.append("Sin comentarios capturados (¿comentarios desactivados, sin comentarios o sesión vencida? Revisa el log).")
    return procesar_enlaces(paso, comentarios, comunidad, filas_comunidad), " ".join(notas)


class ExcelCliente:
    """Carpeta y Excel ÚNICO de una carga dentro de la tanda (un cliente, o varios clientes que
    comparten Project Id, como Energia Andina y Energia X). El Excel se reescribe tras cada paso:
    primero todas las historias (numeradas de corrido 001, 002…) y después los posts, cada uno
    seguido de sus comentarios."""

    def __init__(self, carpeta_cliente: Path, perfil: Dict, grupo: str = "", nombre: str = ""):
        self.perfil = perfil
        self.carpeta = carpeta_cliente
        self.nombre = nombre or perfil.get("name") or perfil.get("id", "")
        fecha = datetime.now().strftime("%Y-%m-%d")
        base = _nombre_carpeta(self.nombre)
        self.excel = self.carpeta / (f"{base} - {grupo} {fecha}.xlsx" if grupo else f"{base} - {fecha}.xlsx")
        self.filas: List[Dict] = []
        self.siguiente_historia = 1  # número del próximo adjunto de historia en este Excel

    def filas_ordenadas(self) -> List[Dict]:
        historias = [f for f in self.filas if f.get("Thread Entry Type") == "stories"]
        return historias + [f for f in self.filas if f.get("Thread Entry Type") != "stories"]

    def contenidos(self) -> int:
        """Historias (cada adjunto una vez, aunque se haya copiado a Facebook) + posts."""
        numeros = {m.group(1) for f in self.filas if f.get("Thread Entry Type") == "stories"
                   for m in [PATRON_NUMERO_HISTORIA.match(str(f.get("Title") or ""))] if m}
        sin_numero = sum(1 for f in self.filas if f.get("Thread Entry Type") == "stories"
                         and not PATRON_NUMERO_HISTORIA.match(str(f.get("Title") or "")))
        posts = sum(1 for f in self.filas if es_publicacion(f.get("Thread Entry Type")))       # posts y reels
        return len(numeros) + sin_numero + posts

    def agregar(self, filas: List[Dict]) -> Optional[Path]:
        if not filas:
            return None
        from vantia.config import profile_project_id
        from vantia.tandas.excel_cliente import escribir_excel_cliente as _escribir

        self.filas.extend(filas)

        def escribir_excel_cliente(ruta, _filas, *args):
            return _escribir(ruta, self.filas_ordenadas(), *args)
        # Cabecera del Excel: Query/Project del cliente (Instagram, o Facebook si no hay);
        # cada fila conserva el Query de su propia red.
        base = (self.perfil.get("instagram") or {}).get("query_id") and self.perfil.get("instagram") or self.perfil.get("facebook") or {}
        self.carpeta.mkdir(parents=True, exist_ok=True)
        argumentos = (base.get("query_id", ""), base.get("query_name", ""), profile_project_id(self.perfil, base))
        # Si el Excel está abierto en Excel (Windows lo bloquea) se reintenta unos segundos y,
        # si sigue bloqueado, se sigue en un archivo alterno sin perder lo capturado.
        for intento in range(4):
            try:
                return escribir_excel_cliente(self.excel, self.filas, *argumentos)
            except OSError:
                self._limpiar_temporal()
                time.sleep(2)
        original = self.excel
        numero = 2
        while True:
            self.excel = original.with_name(f"{original.stem} ({numero}){original.suffix}")
            if not self.excel.exists():
                break
            numero += 1
        print(f"⚠ No se pudo escribir {original.name} (¿está abierto en Excel?). Se guarda como {self.excel.name}.")
        return escribir_excel_cliente(self.excel, self.filas, *argumentos)

    def _limpiar_temporal(self) -> None:
        try:
            self.excel.with_name(self.excel.name + ".tmp").unlink(missing_ok=True)
        except OSError:
            pass


def run_tanda(job_id: str, payload: Dict) -> None:
    """Hilo de la tanda (mismo patrón que run_scraper / run_posts_then_comments)."""
    from vantia import jobs as J

    job = J.jobs[job_id]
    logger = J.JobLogger(job)
    sello = timestamp()
    inicio_tanda = time.time()
    # Carpetas fijas: Tandas/<tanda>/<cliente>/<fecha y hora de la ejecución>/
    tanda_elegida = _nombre_carpeta(payload.get("tanda") or "") if payload.get("tanda") else ""
    # La programación de capturas puede guardar en otra carpeta (p. ej. una carpeta de OneDrive compartida).
    base_tandas = Path(payload["carpeta_base"]) if payload.get("carpeta_base") else TANDAS_DIR
    carpeta = base_tandas / tanda_elegida if tanda_elegida else base_tandas
    ruta_estado = ESTADO_DIR / f"estado_{sello}.json"

    try:
        pasos = construir_pasos(payload)
    except Exception as exc:
        with J.jobs_lock:
            job.update(status="error", error=str(exc), finished_at=datetime.now().isoformat(timespec="seconds"))
        return

    with J.jobs_lock:
        job["status"] = "running"
        job["mode"] = "tanda"
        job["started_at"] = datetime.now().isoformat(timespec="seconds")
        job["tanda"] = {"pasos": pasos, "actual": 0, "carpeta": str(carpeta), "resumen": resumen_de_pasos(pasos)}
        job["stop_requested"] = False
        job["logs"].append(f"Tanda: {len(pasos)} pasos, {sum(1 for p in pasos if p['estado'] == 'omitido')} omitidos por requisitos.")
    _guardar_estado(ruta_estado, pasos, payload)

    instagram = {"limitado": ""}  # si Instagram bloquea la cuenta, no se insiste en el resto de la tanda

    def scrape(datos, export=True):
        es_instagram = datos.get("platform") == "instagram_stories"
        if es_instagram and instagram["limitado"]:
            raise RuntimeError(f"Instagram está limitando la cuenta en esta tanda ({instagram['limitado']}); no se insiste.")
        if omitir_repetidos and es_instagram:
            datos = {**datos, "ya_capturada": ya_capturada_de(datos.get("profile_id"))}
        with J.runner_lock:
            with J.redirect_output(logger):
                try:
                    return J.execute_selected_scraper(datos, export=export)
                except Exception as exc:
                    if es_instagram and re.search(r"HTTP (429|5\d\d)", str(exc)):
                        instagram["limitado"] = re.search(r"HTTP \d+", str(exc)).group(0)
                        print(f"⚠ Instagram respondió {instagram['limitado']} tras reintentar: el resto de la tanda "
                              "captura las historias directo en Facebook cuando la cuenta tiene pareja.")
                    raise

    clientes: Dict[str, ExcelCliente] = {}
    historiales: Dict[str, historial_mod.Historial] = {}
    # Por defecto no se repite lo que ya salió en tandas anteriores del mismo cliente.
    omitir_repetidos = bool(payload.get("omitir_repetidos", True))

    saltadas: Dict[str, int] = {}

    def ya_capturada_de(cliente_id):
        """Para Instagram: no descargar ni analizar historias que ya salieron (cuenta cuántas)."""
        historial = historial_de({"cliente_id": cliente_id})
        saltadas[cliente_id] = 0

        def ya_capturada(url):
            clave = historial_mod.clave_fila({"Thread Entry Type": "stories", "Url": url})
            if clave and historial.contiene(clave):
                saltadas[cliente_id] = saltadas.get(cliente_id, 0) + 1
                return True
            return False
        return ya_capturada

    def historial_de(paso) -> historial_mod.Historial:
        if paso["cliente_id"] not in historiales:
            historiales[paso["cliente_id"]] = historial_mod.Historial(historial_mod.ruta_historial(ESTADO_DIR, paso["cliente_id"]))
        return historiales[paso["cliente_id"]]

    def quitar_repetidos(paso, filas):
        """Filas que quedan y posiciones omitidas; el conteo queda en paso["repetidos"]."""
        if not omitir_repetidos:
            return filas, set()
        quedan, omitidas, descartadas = historial_mod.filtrar(filas, historial_de(paso))
        paso["repetidos"] = omitidas
        return quedan, descartadas

    perfiles_tanda = load_profiles().get("profiles", {})
    cargas = cargas_de_la_tanda(pasos, perfiles_tanda)

    def cliente_de(paso) -> ExcelCliente:
        """Un solo Excel por carga: el cliente, o los clientes que comparten Project Id."""
        clave, nombre, perfil = cargas[str(paso["cliente_id"])]
        if clave not in clientes:
            tanda = tanda_elegida or _nombre_carpeta(perfil.get("tanda") or "Sin tanda")
            carpeta_cliente = base_tandas / tanda / _nombre_carpeta(nombre) / sello
            clientes[clave] = ExcelCliente(carpeta_cliente, perfil, nombre=nombre)
        return clientes[clave]

    def procesar_historias(paso, resultado):
        destino = cliente_de(paso)
        origen = Path(resultado) if resultado else None
        if not origen or origen.suffix.lower() != ".xlsx" or not origen.exists():
            raise RuntimeError("La captura de historias no generó el Excel (revisa el log).")
        from vantia.tandas.excel_cliente import leer_filas_mention

        todas = leer_filas_mention(origen)
        previas = saltadas.pop(paso["cliente_id"], 0)
        if not todas:
            shutil.rmtree(origen.parent, ignore_errors=True)  # solo tenía un Excel vacío
            if previas:
                return [], f"Todas las historias ({previas}) ya estaban capturadas en una tanda anterior."
            return [], "Sin historias activas en este momento."
        filas, descartadas = quitar_repetidos(paso, todas)
        if not filas:
            shutil.rmtree(origen.parent, ignore_errors=True)  # nada nuevo: tampoco se guardan sus adjuntos
            return [], "Todas las historias ya estaban capturadas en una tanda anterior."
        destino.siguiente_historia = renumerar_historias(
            filas, origen.parent, destino.carpeta / "Adjuntos historias", destino.siguiente_historia)
        return filas, (f"{previas} historia(s) ya capturadas antes no se volvieron a descargar ni analizar." if previas else "")

    def procesar_enlaces(paso, comentarios_csv, comunidad=None, filas_comunidad=None):
        from vantia.tandas.excel_cliente import marcar_posts_con_comentarios

        filas = _filas_posts_y_comentarios(paso, comentarios_csv, comunidad or {}, filas_comunidad or [])
        filas, _ = quitar_repetidos(paso, filas)
        return marcar_posts_con_comentarios(filas)  # al quitar filas, los resaltados se recalculan

    for paso in pasos:
        if paso["estado"] == "omitido":
            with J.jobs_lock:
                job["logs"].append(f"— Paso {paso['numero']} omitido ({paso['cliente']} · {ETIQUETA_RED[paso['red']]}): {paso['detalle']}")
            continue
        with J.jobs_lock:
            if job.get("stop_requested"):
                paso["estado"], paso["detalle"] = "detenido", "Tanda detenida por el operador."
                continue
            paso["estado"], paso["inicio"] = "en_curso", datetime.now().isoformat(timespec="seconds")
            job["tanda"]["actual"] = paso["numero"]
            job["logs"].append(f"▶ Paso {paso['numero']}/{len(pasos)}: {paso['cliente']} · {ETIQUETA_RED[paso['red']]} ({'historias' if paso['tipo'] == 'historias' else str(len(paso['urls'])) + ' enlace(s)'})")
        try:
            nota_busqueda = ""
            if paso.get("buscar_nuevos"):
                cuenta = paso.get("cuenta") or paso["usuario"]
                with J.runner_lock:
                    with J.redirect_output(logger):
                        print(f"Buscando posts nuevos de {ETIQUETA_RED[paso['red']]}: {cuenta}...")
                        if paso["red"] == "youtube":
                            hallado = youtube_nuevos.buscar_videos_nuevos(
                                paso["cliente_id"], cuenta, load_config().get("youtube_api_key", ""),
                                usar_referencia=omitir_repetidos)
                        else:
                            hallado = tiktok_nuevos.buscar_videos_nuevos(
                                paso["cliente_id"], paso["usuario"],
                                headless=bool((load_config().get("automation") or {}).get("headless", False)),
                                usar_referencia=omitir_repetidos,
                            )
                        print(hallado["nota"])
                nota_busqueda = hallado["nota"]
                paso["publicados"] = hallado.get("publicados") or {}
                paso["urls"] = list(dict.fromkeys(list(paso["urls"]) + hallado["urls"]))
            if paso["tipo"] != "historias" and not paso["urls"]:
                with J.jobs_lock:
                    paso["estado"], paso["detalle"] = "listo", nota_busqueda or "Sin enlaces para capturar."
                    job["logs"].append(f"✓ Paso {paso['numero']}: {paso['detalle']}")
                continue
            filas, nota = ejecutar_paso(paso, payload, scrape, procesar_historias, procesar_enlaces)
            nota = " ".join(x for x in (nota_busqueda, nota) if x)
            _avanzar_referencia(paso)
            with J.redirect_output(logger):
                excel = cliente_de(paso).agregar(filas)
            if excel:  # solo se anota como capturado lo que de verdad quedó en el Excel
                historial_de(paso).registrar(filas)
                historial_de(paso).guardar()
            with J.jobs_lock:
                paso["estado"] = "listo"
                paso["filas"] = len(filas) if excel else 0
                paso["resultado"] = str(excel) if excel else ""
                paso["detalle"] = " ".join(x for x in (nota, historial_mod.texto_de_omitidas(paso.get("repetidos") or {})) if x)
                job["logs"].append(f"✓ Paso {paso['numero']} terminado ({len(filas)} filas)" + (f": {excel}" if excel else ""))
        except Exception as exc:
            with J.jobs_lock:
                paso["estado"] = "error"
                paso["detalle"] = J.mensaje_de_error(exc, job["logs"])
                job["logs"].append(f"✗ Paso {paso['numero']} falló: {paso['detalle']}")
                job["logs"].extend(traceback.format_exc().splitlines()[-3:])
        finally:
            with J.jobs_lock:
                paso["fin"] = datetime.now().isoformat(timespec="seconds")
                job["tanda"]["resumen"] = resumen_de_pasos(pasos)
            _guardar_estado(ruta_estado, pasos, payload)

    limpiar_capturas_vacias(HISTORIAS_DIR, desde=inicio_tanda)
    alertas = alertas_de_carga_pequena(clientes.values(), umbral_carga_manual(load_config()))
    try:                      # TXT con lo que hay que subir y cómo, cliente por cliente (nunca debe tumbar la tanda)
        from vantia.tandas import resumen as resumen_tanda

        ruta_resumen = resumen_tanda.escribir_resumen(
            carpeta, sello, tanda_elegida, pasos, cargas, clientes, umbral_carga_manual(load_config()))
        with J.jobs_lock:
            job["tanda"]["resumen_txt"] = str(ruta_resumen)
            job["logs"].append(f"📝 Resumen de la tanda: {ruta_resumen}")
    except Exception as exc:
        with J.jobs_lock:
            job["logs"].append(f"⚠ No se pudo escribir el resumen de la tanda: {exc}")
    with J.jobs_lock:
        job["tanda"]["alertas"] = alertas
        for alerta in alertas:
            job["logs"].append("💡 " + alerta["mensaje"])
        resumen = resumen_de_pasos(pasos)
        job["tanda"]["resumen"] = resumen
        job["finished_at"] = datetime.now().isoformat(timespec="seconds")
        job["status"] = "done"
        job["result"] = str(carpeta)
        job["logs"].append(
            f"Tanda finalizada: {resumen['listo']} listos, {resumen['error']} con error, "
            f"{resumen['omitido']} omitidos, {resumen['detenido']} detenidos."
        )


def limpiar_capturas_vacias(raiz: Path, desde: float) -> None:
    """Las carpetas de captura de historias se vacían al pasar sus adjuntos al Excel del cliente;
    si Windows no dejó borrar alguna en ese momento, se borra al final (solo vacías y de esta tanda)."""
    if not raiz.exists():
        return
    for carpeta in sorted(raiz.glob("*/*"), reverse=True):
        try:
            if carpeta.is_dir() and carpeta.stat().st_mtime >= desde - 5 and not any(carpeta.rglob("*.*")):
                shutil.rmtree(carpeta, ignore_errors=True)
        except OSError:
            continue


def cargas_de_la_tanda(pasos: List[Dict], perfiles: Dict) -> Dict[str, tuple]:
    """cliente_id -> (clave de carga, nombre del Excel, perfil base). Los clientes de la tanda que
    comparten Project Id van en un solo Excel (una sola carga); los demás, uno por cliente."""
    orden: List[str] = []
    for paso in pasos:
        if str(paso["cliente_id"]) not in orden:
            orden.append(str(paso["cliente_id"]))
    grupos: Dict[str, List[str]] = {}
    for cid in orden:
        perfil = perfiles.get(cid) or {}
        proyecto = str(perfil.get("project_id") or "").strip()
        grupos.setdefault(f"proyecto:{proyecto}" if proyecto else f"cliente:{cid}", []).append(cid)
    resultado = {}
    for clave, ids in grupos.items():
        nombres = [(perfiles.get(c) or {}).get("name") or next((p["cliente"] for p in pasos if str(p["cliente_id"]) == c), c) for c in ids]
        perfil = perfiles.get(ids[0]) or {"id": ids[0], "name": nombres[0]}
        for cid in ids:
            resultado[cid] = (clave, " + ".join(nombres), perfil)
    return resultado


UMBRAL_CARGA_MANUAL_POR_DEFECTO = 3


def umbral_carga_manual(config: Dict) -> int:
    """Hasta cuántos contenidos (historias + posts) se recomienda cargar a mano (0 = sin alerta)."""
    valor = (config.get("tandas") or {}).get("umbral_carga_manual", UMBRAL_CARGA_MANUAL_POR_DEFECTO)
    try:
        return max(0, int(valor))
    except (TypeError, ValueError):
        return UMBRAL_CARGA_MANUAL_POR_DEFECTO


def alertas_de_carga_pequena(excels, umbral: int) -> List[Dict]:
    """Recomendación (solo eso: el Excel se genera igual) para las cargas con muy poco contenido."""
    alertas = []
    for excel in excels:
        cantidad = excel.contenidos()
        if umbral and 0 < cantidad <= umbral:
            que = "una publicación" if cantidad == 1 else f"{cantidad} publicaciones"
            alertas.append({
                "cliente": excel.nombre, "contenidos": cantidad, "excel": str(excel.excel),
                "mensaje": (f"{excel.nombre}: esta tanda contiene únicamente {que}. Para este volumen se recomienda "
                            "la carga manual, ya que puede ser más rápida que el proceso automatizado. Esta "
                            "herramienta está pensada principalmente para grandes volúmenes de contenido. "
                            "El Excel se generó igual, por si prefieres usarlo."),
            })
    return alertas


def _avanzar_referencia(paso: Dict) -> None:
    """Deja como "último capturado" de la cuenta el post más reciente de este paso."""
    if paso["red"] not in ("tiktok", "youtube"):
        return
    fechas = list((paso.get("publicados") or {}).values())
    if paso["red"] == "tiktok":
        fechas += [tiktok_nuevos.segundos_de_id(i) for i in map(publicaciones.id_tiktok, paso["urls"]) if i]
    clave_cuenta = paso["usuario"] if paso["red"] == "tiktok" else (paso.get("cuenta") or paso["usuario"])
    if fechas and clave_cuenta:
        referencias.guardar(paso["cliente_id"], paso["red"], clave_cuenta, max(fechas))


PATRON_NUMERO_HISTORIA = re.compile(r"^(\d{3})(?=\s|$)")


def renumerar_historias(filas: List[Dict], origen: Path, destino: Path, siguiente: int) -> int:
    """Numera de corrido las historias de este Excel y mueve sus adjuntos con el mismo número.

    El título de cada historia empieza con el número de su adjunto («001 …» ↔ 001.jpg). Cada
    captura numera desde 001; al juntar varias cuentas o clientes en un solo Excel se continúa la
    numeración (001…, luego 004…) para que el «Name» siga coincidiendo con un solo archivo. Las
    copias a Facebook comparten número con su historia de Instagram. Los adjuntos de historias que
    no quedaron en el Excel (repetidas) se descartan. Devuelve el siguiente número libre."""
    numeros: List[str] = []
    for fila in filas:
        m = PATRON_NUMERO_HISTORIA.match(str(fila.get("Title") or ""))
        if m and m.group(1) not in numeros:
            numeros.append(m.group(1))
    if not numeros:  # títulos sin número: se mueven los adjuntos como antes
        _guardar_adjuntos(origen, destino, "Historias")
        return siguiente
    mapa = {viejo: f"{siguiente + i:03d}" for i, viejo in enumerate(sorted(numeros))}
    for fila in filas:
        titulo = str(fila.get("Title") or "")
        m = PATRON_NUMERO_HISTORIA.match(titulo)
        if m:
            fila["Title"] = mapa[m.group(1)] + titulo[3:]
    destino.mkdir(parents=True, exist_ok=True)
    for archivo in sorted(origen.iterdir()):
        m = PATRON_NUMERO_HISTORIA.match(archivo.stem) if archivo.is_file() else None
        if m and archivo.suffix.lower() in EXTENSIONES_ADJUNTOS and m.group(1) in mapa:
            _mover(archivo, destino, mapa[m.group(1)] + archivo.name[3:])
    shutil.rmtree(origen, ignore_errors=True)
    return siguiente + len(numeros)


def _guardar_adjuntos(origen: Path, destino: Path, etiqueta_red: str, filas_descartadas=None, total_filas: int = 0) -> None:
    """Deja solo las imágenes y videos de las historias en la carpeta del cliente y elimina el
    resto de la carpeta de captura (CSV/Excel sueltos, cola de revisión...).

    `filas_descartadas`: posiciones de filas omitidas por repetidas. Los adjuntos van numerados en el
    mismo orden que las filas (con historias duplicadas hay una copia de las filas por red), así que un
    adjunto se descarta solo si todas sus filas se omitieron; si no cuadran las cantidades se conservan todos."""
    destino.mkdir(parents=True, exist_ok=True)
    adjuntos = [a for a in sorted(origen.iterdir()) if a.is_file() and a.suffix.lower() in EXTENSIONES_ADJUNTOS]
    sobrantes = set()
    if filas_descartadas and adjuntos and total_filas % len(adjuntos) == 0:
        for j, archivo in enumerate(adjuntos):
            if all(i in filas_descartadas for i in range(j, total_filas, len(adjuntos))):
                sobrantes.add(archivo)
    for archivo in adjuntos:
        if archivo not in sobrantes:
            nombre = archivo.name
            if (destino / nombre).exists():  # Instagram y Facebook numeran igual: se distingue por la red
                nombre = f"{etiqueta_red} - {nombre}"
            _mover(archivo, destino, nombre)
    shutil.rmtree(origen, ignore_errors=True)


def _filas_posts_y_comentarios(paso: Dict, comentarios_csv, comunidad: Dict[str, Dict], filas_comunidad: List[Dict]) -> List[Dict]:
    """Fila del post + sus comentarios (formato Mention Export). Los CSV intermedios se
    crean en una carpeta temporal y se borran: solo queda el Excel del cliente."""
    from vantia.config import get_profile_meta, protected_terms_from_profile, seguidores_de_cuenta, title_cleaning_options
    from vantia.tandas.excel_cliente import filas_posts_y_comentarios

    red = paso["red"]
    app_config = load_config()
    temporal = Path(tempfile.mkdtemp(prefix="vantia_tanda_"))
    original = Path(comentarios_csv) if comentarios_csv else None
    try:
        filas = publicaciones.construir_filas(red, paso["urls"], api_key=app_config.get("youtube_api_key", ""),
                                              info_comunidad=comunidad,
                                              info_tiktok=publicaciones.leer_info_tiktok(original) if red == "tiktok" else None)
        unido = (_unir_comentarios_csv(original, filas_comunidad, temporal / "comentarios.csv",
                                       [f.get("url") for f in filas if f.get("url")])
                 if (original or filas_comunidad) else None)
        filas = publicaciones.alinear_con_comentarios(filas, unido)
        posts_csv = publicaciones.escribir_csv_posts(filas, temporal / "posts.csv")

        perfil, meta = get_profile_meta({"profile_id": paso["cliente_id"], "username": paso["usuario"]}, red)
        # Query/Project/idioma/país del cliente: las redes con enlaces no los tienen propios,
        # así que se toman de Instagram o Facebook (los seguidores NO: son de otra cuenta).
        meta = dict(meta or {})
        propia = (meta.get("consultas") or {}).get((paso.get("usuario") or "").strip().lstrip("@").lower())
        if propia and propia.get("query_id"):
            meta["query_id"], meta["query_name"] = propia["query_id"], propia.get("query_name", "")
        for base in ("instagram", "facebook"):
            for clave in ("query_id", "query_name", "project_id", "language", "country_code"):
                if not meta.get(clave) and (perfil or {}).get(base, {}).get(clave):
                    meta[clave] = perfil[base][clave]
        anotados = seguidores_de_cuenta(perfil, red, paso.get("usuario"))
        if anotados:             # lista «Seguidores por cuenta» del cliente
            meta["followers"] = anotados
        opciones = title_cleaning_options(app_config)
        terminos = opciones["protected_terms"] + protected_terms_from_profile(meta, perfil)
        return filas_posts_y_comentarios(
            posts_csv, unido, red, meta.get("query_id", ""), meta.get("query_name", ""), meta,
            opciones["enabled"], terminos, opciones["log_changes"],
        )
    finally:
        shutil.rmtree(temporal, ignore_errors=True)
        if original:
            for sobrante in (original, original.with_name(original.stem + "_videos.json")):      # el CSV y los datos de los posts
                try:
                    sobrante.unlink(missing_ok=True)
                except OSError:
                    pass
