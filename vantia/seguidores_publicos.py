"""Seguidores de quien comenta en Instagram y Facebook, leídos de su perfil público SIN iniciar sesión.

La captura de comentarios usa la cuenta de monitoreo; abrir con esa cuenta el perfil de cada comentarista es lo que hace que
la red la bloquee. Aquí se abre un navegador aparte, sin sesión ni cookies, que solo lee lo que cualquiera ve sin entrar:
la cuenta nunca participa. A cambio hay límites: la red puede pedir login tras varias visitas (se detiene y lo dice), y los
perfiles personales de Facebook casi nunca muestran la cifra sin sesión.

En el CSV de comentarios se agrega la columna «seguidores»: el número, o «No disponible» si el perfil no muestra la cifra o no
se alcanzó a visitar (tope, bloqueo, comentario sin enlace al perfil). En el Excel, «No disponible» va como 0. Los perfiles
leídos se recuerdan 7 días para no repetir visitas; los no visitados se intentan otra vez en la próxima captura.
"""
import asyncio
import csv
import json
import random
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from vantia.config import COMMENTS_OUTPUT_DIR, CONFIG_DIR
from vantia.tipos_entrada import es_publicacion

NO_DISPONIBLE = "No disponible"
TOPE_PERFILES = 150                  # perfiles nuevos por captura; 0 = todos (sin tope)
PESTANAS = {"instagram": 3, "facebook": 2, "tiktok": 2}   # pestañas en paralelo, cada una con sus pausas
PAUSA_MIN_MS, PAUSA_MAX_MS = 3500, 7000
BLOQUEOS_SEGUIDOS_PARA_PARAR = 3     # Instagram: tres redirecciones seguidas a login = dejó de mostrar perfiles
MUROS_SEGUIDOS_PARA_PARAR = 12       # Facebook: muchos perfiles personales seguidos sin cifra = no vale la pena seguir
DIAS_MEMORIA = 7
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"

_CIFRA = r"(\d[\d.,]*\s*(?:mil|millones|millón|mill\.|k|m)?)"
_PATRONES = (re.compile(_CIFRA + r"\s+(?:seguidores|followers)\b", re.IGNORECASE),)


def a_numero(texto: str) -> Optional[int]:
    """«1.706», «1,706», «12,3 mil», «883K», «1.2M», «1,2 M» -> entero. None si no es una cifra."""
    m = re.fullmatch(r"\s*(\d[\d.,]*)\s*(mil|millones|millón|mill\.|k|m)?\s*", (texto or "").lower().replace("\xa0", " "))
    if not m:
        return None
    numero, sufijo = m.group(1).strip(".,"), m.group(2) or ""
    factor = {"mil": 1_000, "k": 1_000, "m": 1_000_000, "millones": 1_000_000, "millón": 1_000_000, "mill.": 1_000_000}.get(sufijo, 1)
    try:
        if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", numero) and not sufijo:          # separador de miles
            return int(re.sub(r"[.,]", "", numero))
        if re.fullmatch(r"\d+[.,]\d{1,2}", numero):                               # decimal: 12,3 mil · 1.2M
            return int(round(float(numero.replace(",", ".")) * factor))
        if re.fullmatch(r"\d+", numero):
            return int(numero) * factor
        return int(round(float(re.sub(r"[.,]", "", numero)) * factor))
    except ValueError:
        return None


def extraer_seguidores(*textos: str) -> Optional[int]:
    """Primera cifra «N seguidores» de los textos dados; si hay una exacta y otra abreviada (883K), gana la exacta."""
    exacta, abreviada = None, None
    for texto in textos:
        for patron in _PATRONES:
            for m in patron.finditer(texto or ""):
                valor = a_numero(m.group(1))
                if valor is None:
                    continue
                if re.search(r"[a-zA-Z]", m.group(1)):
                    abreviada = valor if abreviada is None else abreviada
                else:
                    exacta = valor if exacta is None else exacta
    return exacta if exacta is not None else abreviada


def url_de_perfil(red: str, fila: Dict[str, str]) -> str:
    """Dirección pública del perfil de quien comenta, o "" si la fila no la trae."""
    if red == "tiktok":
        usuario = (fila.get("usuario") or "").strip().lstrip("@")
        if not usuario:
            m = re.search(r"tiktok\.com/@([^/?#]+)", fila.get("perfil_url") or "")
            usuario = m.group(1) if m else ""
        return f"https://www.tiktok.com/@{usuario}" if re.fullmatch(r"[\w.-]+", usuario or "") else ""
    if red == "instagram":
        usuario = (fila.get("usuario") or "").strip().lstrip("@")
        if not usuario:
            m = re.search(r"instagram\.com/([^/?#]+)", fila.get("perfil_url") or "")
            usuario = m.group(1) if m else ""
        return f"https://www.instagram.com/{usuario}/" if re.fullmatch(r"[\w.]+", usuario or "") else ""
    url = (fila.get("perfil_url") or "").strip()
    m = re.match(r"https?://(?:[\w-]+\.)?facebook\.com/([^?#]*)(?:\?([^#]*))?", url)
    if not m or not m.group(1).strip("/"):
        return ""
    ruta, consulta = m.group(1).strip("/"), m.group(2) or ""
    if ruta.endswith("profile.php"):                  # profile.php?id=N: se conserva solo el id
        ident = re.search(r"(?:^|&)id=(\d+)", consulta)
        return f"https://www.facebook.com/profile.php?id={ident.group(1)}" if ident else ""
    return f"https://www.facebook.com/{ruta}"         # sin ?comment_id= ni rastreos: un perfil, una visita


# ------------------------------------------------------------------------------------------------ memoria de 7 días
def _ruta_memoria() -> Path:
    return CONFIG_DIR / "Sesiones" / "seguidores_comentaristas.json"


def leer_memoria() -> Dict[str, list]:
    try:
        datos = json.loads(_ruta_memoria().read_text(encoding="utf-8"))
    except Exception:
        return {}
    limite = (date.today() - timedelta(days=DIAS_MEMORIA)).isoformat()
    return {k: v for k, v in datos.items() if isinstance(v, list) and len(v) == 2 and str(v[1]) >= limite}


def guardar_memoria(memoria: Dict[str, list]) -> None:
    try:
        ruta = _ruta_memoria()
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(memoria, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


# ------------------------------------------------------------------------------------------------ lectura sin sesión
async def _leer_perfil(page, red: str, url: str) -> Tuple[Optional[int], bool]:
    """(seguidores o None, la red pidió login). Nunca lanza: un perfil que falla se cuenta como no disponible."""
    try:
        respuesta = await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2200)
        final = page.url
        estado = respuesta.status if respuesta else 0
        if "/accounts/login" in final or "/login" in final.split("?")[0] or "checkpoint" in final or estado == 429:
            return None, True
        if red == "tiktok":
            # La cifra exacta viaja en el JSON de la página del perfil ("followerCount" junto a su "uniqueId").
            html_text = await page.content()
            usuario = url.rsplit("@", 1)[-1].strip("/")
            inicio = html_text.find(f'"uniqueId":"{usuario}"')
            m = re.search(r'"followerCount"\s*:\s*(\d+)', html_text[inicio:] if inicio >= 0 else html_text)
            if m:
                return int(m.group(1)), False
            # Página de verificación o recortada (TikTok frenó): no dice nada del perfil, cuenta como bloqueo.
            return None, len(html_text) < 20000 or "verify" in final or "captcha" in html_text[:20000].lower()
        meta = await page.evaluate(
            "() => (document.querySelector('meta[property=\"og:description\"]') || document.querySelector('meta[name=\"description\"]') || {}).content || ''")
        cuerpo = (await page.locator("body").inner_text(timeout=5000))[:6000]
        if red == "facebook" and not meta.strip():
            # Bloqueo «suave»: tras muchas visitas Facebook entrega la página vacía (sin descripción) en vez de pedir
            # login. No dice nada del perfil: se trata como bloqueo (no se guarda y cuenta para detener la lectura).
            return None, True
        return extraer_seguidores(cuerpo, meta), False
    except Exception:
        return None, False


def minutos_estimados(red: str, perfiles: int) -> int:
    """Tiempo aproximado de lectura: ~9 s por perfil (carga + pausa), repartidos entre las pestañas."""
    return max(1, round(perfiles * 9 / PESTANAS.get(red, 1) / 60))


async def _leer_varios(red: str, urls: List[str], log: Callable[[str], None], pestanas: Optional[int] = None,
                       parar_sin_cifra: bool = True) -> Tuple[Dict[str, Optional[int]], bool]:
    """Visita los perfiles en un navegador aparte y SIN sesión, con varias pestañas a la vez (cada una con sus pausas).
    Devuelve ({url: seguidores o None}, se detuvo por bloqueo). La regla de parada es común a todas las pestañas.
    parar_sin_cifra: en Facebook, durante una captura, muchos perfiles seguidos sin cifra cortan la lectura (no vale la
    pena el tiempo). Al completar un Excel a pedido se quiere intentar con todos: solo un login de verdad la detiene."""
    from playwright.async_api import async_playwright

    leidos: Dict[str, Optional[int]] = {}
    sin_cifra_cuenta = red == "facebook" and parar_sin_cifra
    limite = MUROS_SEGUIDOS_PARA_PARAR if sin_cifra_cuenta else BLOQUEOS_SEGUIDOS_PARA_PARAR
    cola = list(urls)
    estado = {"seguidos": 0, "detenido": False, "hechos": 0}

    async def trabajador(pagina, numero: int):
        await asyncio.sleep(numero * 1.5)                 # arranques escalonados: nunca tres visitas en el mismo instante
        while cola and not estado["detenido"]:
            url = cola.pop(0)
            valor, pidio_login = await _leer_perfil(pagina, red, url)
            if pidio_login or (sin_cifra_cuenta and valor is None):
                estado["seguidos"] += 1
            else:
                estado["seguidos"] = 0
            if not pidio_login:
                leidos[url] = valor                        # un login no dice nada del perfil: queda sin visitar
            estado["hechos"] += 1
            if estado["seguidos"] >= limite:
                estado["detenido"] = True
                return
            if estado["hechos"] % 25 == 0:
                log(f"  Seguidores de comentaristas: {estado['hechos']}/{len(urls)} perfiles...")
            if cola:
                await pagina.wait_for_timeout(random.randint(PAUSA_MIN_MS, PAUSA_MAX_MS))

    async with async_playwright() as p:
        navegador = await p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        try:
            # Contexto nuevo: sin storage_state, sin cookies. La cuenta de monitoreo no se usa aquí.
            contexto = await navegador.new_context(locale="es-CO", timezone_id="America/Bogota", user_agent=USER_AGENT, viewport={"width": 1280, "height": 900})
            cantidad = max(1, min(pestanas or PESTANAS.get(red, 1), len(urls)))
            paginas = [await contexto.new_page() for _ in range(cantidad)]
            await asyncio.gather(*(trabajador(pagina, i) for i, pagina in enumerate(paginas)))
        finally:
            await navegador.close()
    return leidos, estado["detenido"]


def seguidores_de_perfil(red: str, usuario: str, log: Callable[[str], None] = print) -> Optional[int]:
    """Seguidores de UNA cuenta (p. ej. la del cliente, para la audiencia de sus posts), con la memoria de 7 días."""
    url = url_de_perfil(red, {"usuario": usuario} if red == "instagram" else {"perfil_url": usuario})
    if not url:
        return None
    memoria = leer_memoria()
    if f"{red}:{url}" in memoria:
        valor = memoria[f"{red}:{url}"][0]
        return valor if isinstance(valor, int) else None
    leidos, _ = asyncio.run(_leer_varios(red, [url], log, pestanas=1))
    if url in leidos:
        valor = leidos[url]
        memoria[f"{red}:{url}"] = [valor if valor is not None else NO_DISPONIBLE, date.today().isoformat()]
        guardar_memoria(memoria)
        return valor
    return None


def enriquecer_csv(csv_path: Path, red: str, tope: int = TOPE_PERFILES, log: Callable[[str], None] = print, lector=None) -> Dict[str, int]:
    """Agrega la columna «seguidores» al CSV de comentarios de Instagram o Facebook. Devuelve un resumen con las cuentas.
    `lector` permite probar sin navegador: recibe (red, urls, log) y devuelve ({url: valor}, detenido)."""
    csv_path = Path(csv_path)
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        lector_csv = csv.DictReader(f)
        campos = list(lector_csv.fieldnames or [])
        filas = list(lector_csv)
    resumen = {"perfiles": 0, "leidos": 0, "de_memoria": 0, "no_disponibles": 0, "sin_visitar": 0, "detenido": 0}
    if not filas:
        return resumen
    urls_de_fila = [url_de_perfil(red, fila) for fila in filas]
    distintas = list(dict.fromkeys(u for u in urls_de_fila if u))
    resumen["perfiles"] = len(distintas)
    memoria = leer_memoria()
    valores: Dict[str, object] = {}
    for fila, url in zip(filas, urls_de_fila):
        previo = str(fila.get("seguidores") or "").strip()
        if url and previo.isdigit() and url not in valores:
            valores[url] = int(previo)
    for url in distintas:
        if url in valores:
            continue
        if f"{red}:{url}" in memoria:
            valores[url] = memoria[f"{red}:{url}"][0]
            resumen["de_memoria"] += 1
    pendientes = [u for u in distintas if u not in valores]
    tope = TOPE_PERFILES if tope is None else int(tope)
    if tope > 0:                                          # 0 = sin tope: todas las cuentas
        pendientes = pendientes[:tope]
    if pendientes:
        log(f"  Leyendo los seguidores de {len(pendientes)} comentaristas de {red.capitalize()} en un navegador sin sesión "
            f"(la cuenta no se usa; unos {minutos_estimados(red, len(pendientes))} min)...")
        if lector is not None:
            leidos, detenido = lector(red, pendientes, log)
        else:
            leidos, detenido = asyncio.run(_leer_varios(red, pendientes, log))
        hoy = date.today().isoformat()
        for url, valor in leidos.items():
            valores[url] = valor if valor is not None else NO_DISPONIBLE
            memoria[f"{red}:{url}"] = [valores[url], hoy]
            resumen["leidos" if valor is not None else "no_disponibles"] += 1
        resumen["detenido"] = int(bool(detenido))
        guardar_memoria(memoria)
    resumen["sin_visitar"] = len([u for u in distintas if u not in valores])
    if "seguidores" not in campos:
        posicion = campos.index("extraido_en") if "extraido_en" in campos else len(campos)
        campos.insert(posicion, "seguidores")
    for fila, url in zip(filas, urls_de_fila):
        fila["seguidores"] = valores.get(url, NO_DISPONIBLE) if url else NO_DISPONIBLE
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        escritor = csv.DictWriter(f, fieldnames=campos)
        escritor.writeheader()
        escritor.writerows(filas)
    con_cifra = sum(1 for u in distintas if isinstance(valores.get(u), int))
    log(f"  Seguidores de comentaristas: {con_cifra} de {len(distintas)} con cifra"
        + (f", {sum(1 for u in distintas if valores.get(u) == NO_DISPONIBLE)} sin cifra pública" if any(valores.get(u) == NO_DISPONIBLE for u in distintas) else "")
        + (f", {resumen['sin_visitar']} sin visitar" if resumen["sin_visitar"] else "") + ".")
    if resumen["detenido"]:
        log(f"  ⚠ {red.capitalize()} dejó de mostrar perfiles sin iniciar sesión; se detuvo la lectura de seguidores. "
            "Los comentarios están completos; lo que faltó se completa en próximas capturas (se recuerdan 7 días).")
    return resumen


# ------------------------------------------------------------------------------------------------ completar un Excel ya descargado
COLUMNAS_AUDIENCIA = ("Potential Audience", "Estimated Reach", "Instagram Followers")
SUFIJO_COMPLETO = " - seguidores completos"


def _perfiles_desde_csv(red: str, urls_comentario: set, carpetas: List[Path]) -> Dict[str, str]:
    """{url del comentario: url del perfil} buscando en los CSV originales de comentarios (los más nuevos primero).
    El Excel trae el nombre visible de quien comenta, no su usuario: el usuario solo está en el CSV de la captura."""
    encontrados: Dict[str, str] = {}
    archivos = [a for carpeta in carpetas if carpeta.is_dir() for a in carpeta.glob("*.csv")]
    for archivo in sorted(archivos, key=lambda a: a.stat().st_mtime, reverse=True):
        try:
            with open(archivo, encoding="utf-8-sig", newline="") as f:
                for fila in csv.DictReader(f):
                    url = fila.get("comment_url") or ""
                    if url in urls_comentario and url not in encontrados:
                        encontrados[url] = url_de_perfil(red, fila)
        except (OSError, csv.Error, UnicodeDecodeError):
            continue
        if len(encontrados) >= len(urls_comentario):
            break
    return encontrados


_NO_SON_PAGINAS = {"reel", "reels", "watch", "share", "photo", "photo.php", "photos", "permalink.php", "story.php", "groups",
                   "videos", "profile.php", "events", "posts", "hashtag", "people"}


def _paginas_facebook(posts, idx) -> Dict[str, str]:
    """{autor del post: URL de su página}. La página sale del enlace del post (facebook.com/{pagina}/posts/...); los reels
    no la traen, así que se usa la página más frecuente del mismo autor."""
    from collections import Counter

    conteo: Dict[str, Counter] = {}
    for f in posts:
        autor = f[idx["Author"]] if "Author" in idx else ""
        for columna in ("Url", "Thread URL"):
            m = re.match(r"https?://(?:[\w-]+\.)?facebook\.com/([^/?#]+)", str(f[idx[columna]] or "") if columna in idx else "")
            if m and m.group(1).lower() not in _NO_SON_PAGINAS:
                conteo.setdefault(autor, Counter())[m.group(1)] += 1
                break
    return {autor: f"https://www.facebook.com/{c.most_common(1)[0][0]}" for autor, c in conteo.items()}


def completar_excel(excel_path, log: Callable[[str], None] = print, tope: int = 0, lector=None, carpetas_csv=None) -> Path:
    """Completa los seguidores de TODOS los comentaristas (y de los autores de posts en Instagram) de un Excel ya
    descargado, sin volver a capturar. Escribe una copia «… - seguidores completos.xlsx»; el original no se toca.
    Sin dato, la audiencia queda en 0. `lector` y `carpetas_csv` permiten probar sin navegador."""
    from openpyxl import load_workbook

    excel_path = Path(excel_path)
    libro = load_workbook(excel_path, read_only=True)
    filas = list(libro.active.iter_rows(values_only=True))
    libro.close()
    if len(filas) < 10:
        raise ValueError("El Excel no tiene filas de datos.")
    cab = filas[8]
    idx = {v: i for i, v in enumerate(cab) if v}
    if not {"Url", "Thread Entry Type", "Page Type"} <= set(idx):
        raise ValueError("Este Excel no tiene el formato de exportación de Vantia (encabezados en la fila 9).")
    datos = [f for f in filas[9:] if any(f)]
    redes = {str(f[idx["Page Type"]] or "").lower() for f in datos} & {"instagram", "facebook", "tiktok"}
    if len(redes) != 1:
        raise ValueError("Completar seguidores funciona con Excel de comentarios de Instagram, Facebook o TikTok.")
    red = redes.pop()
    urls_comentario = {f[idx["Url"]] for f in datos if f[idx["Thread Entry Type"]] == "share" and f[idx["Url"]]}
    if not urls_comentario:
        raise ValueError("Este Excel no tiene comentarios.")
    carpetas = carpetas_csv or [COMMENTS_OUTPUT_DIR / {"tiktok": "TikTok"}.get(red, red.capitalize())]
    perfil_de = _perfiles_desde_csv(red, urls_comentario, carpetas)
    if not perfil_de:
        raise ValueError("No encontré los comentarios originales (CSV) de este Excel en Extracciones\\Comentarios. "
                         "Sin ellos no se sabe de qué perfil es cada comentario.")
    posts = [f for f in datos if es_publicacion(f[idx["Thread Entry Type"]])]
    autores_posts = []
    if red == "instagram" and "Author" in idx:
        autores_posts = [f"https://www.instagram.com/{a}/" for a in {f[idx["Author"]] for f in posts} if re.fullmatch(r"[\w.]+", str(a or ""))]
    pagina_de_autor = _paginas_facebook(posts, idx) if red == "facebook" else {}
    if pagina_de_autor:
        autores_posts = list(dict.fromkeys(pagina_de_autor.values()))
    # Primero las cuentas de los posts (una cifra sirve para muchas filas y pesa más), luego los comentaristas.
    perfiles = list(dict.fromkeys(autores_posts + [u for u in perfil_de.values() if u]))
    memoria = leer_memoria()
    pendientes = [u for u in perfiles if f"{red}:{u}" not in memoria]
    if tope and tope > 0:
        pendientes = pendientes[:tope]
    log(f"{len(perfiles)} perfiles en el Excel: {len(perfiles) - len(pendientes)} ya leídos, {len(pendientes)} por leer"
        + (f" (unos {minutos_estimados(red, len(pendientes))} min, en un navegador sin sesión: la cuenta no se usa)." if pendientes else "."))
    detenido = False
    if pendientes:
        leidos, detenido = (lector(red, pendientes, log) if lector is not None else asyncio.run(_leer_varios(red, pendientes, log, parar_sin_cifra=False)))
        hoy = date.today().isoformat()
        for url, valor in leidos.items():
            memoria[f"{red}:{url}"] = [valor if valor is not None else NO_DISPONIBLE, hoy]
        guardar_memoria(memoria)

    def cifra(url: str) -> int:
        valor = (memoria.get(f"{red}:{url}") or [None])[0]
        return valor if isinstance(valor, int) else 0

    salida = excel_path if excel_path.stem.endswith(SUFIJO_COMPLETO) else excel_path.with_name(excel_path.stem + SUFIJO_COMPLETO + ".xlsx")
    libro = load_workbook(excel_path)
    hoja = libro.active
    col = {c.value: c.column for c in hoja[9] if c.value}
    con_cifra = {"share": 0, "post": 0}
    for r in range(10, hoja.max_row + 1):
        tipo = hoja.cell(r, col["Thread Entry Type"]).value
        if tipo == "share":
            valor = cifra(perfil_de.get(hoja.cell(r, col["Url"]).value, ""))
        elif es_publicacion(tipo) and (red == "instagram" or pagina_de_autor):
            tipo = "post"                                   # para el conteo: posts y reels juntos
            autor = hoja.cell(r, col["Author"]).value if "Author" in col else ""
            valor = cifra(f"https://www.instagram.com/{autor}/" if red == "instagram" else pagina_de_autor.get(autor, ""))
            if not valor:                                   # sin dato del autor: se conserva lo que ya tenía (o 0 si estaba vacío)
                valor = hoja.cell(r, col["Potential Audience"]).value or 0 if "Potential Audience" in col else 0
        else:
            continue
        for nombre in COLUMNAS_AUDIENCIA:
            if nombre in col:
                hoja.cell(r, col[nombre]).value = valor
        con_cifra[tipo] += bool(valor)
    libro.save(salida)
    distintos = {u for u in perfil_de.values() if u}
    log(f"Seguidores: {sum(1 for u in distintos if cifra(u))} de {len(distintos)} comentaristas con cifra; "
        f"{con_cifra['share']} comentarios y {con_cifra['post']} posts con audiencia.")
    if detenido:
        log(f"⚠ {red.capitalize()} dejó de mostrar perfiles sin iniciar sesión y se detuvo la lectura. "
            "Lo leído quedó guardado: vuelve a pulsar «Completar seguidores» más tarde para seguir donde quedó.")
    return salida
