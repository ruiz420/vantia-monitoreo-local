"""
Instagram Profile Posts Scraper — vía GraphQL API interna
Extrae posts y reels de un perfil público con filtro de fechas.
Requiere: pip install requests
"""

import requests
import json
import csv
from datetime import datetime, timezone
from pathlib import Path

# ══════════════════════════════════════════════════════════════
#  CONFIGURACIÓN DE SESIÓN
#  SEGURIDAD: no pegues cookies/tokens reales aquí. Este archivo se
#  versiona en Git y se distribuye en paquetes de equipo. Configura la
#  sesión desde la app (Configuración -> Instagram posts), que la
#  guarda en Configuracion/config_local.json (gitignored) y la inyecta
#  en tiempo de ejecución vía execute_selected_scraper(). Si necesitas
#  probar este script de forma aislada, pega los valores temporalmente
#  aquí y NO los comitees (revisa `git status` antes de cualquier commit).
# ══════════════════════════════════════════════════════════════

COOKIES_RAW = ""

FB_DTSG   = ""
LSD       = ""
JAZOEST   = "26362"
USER_ID   = "0"
REV       = "1042615712"
CSRFTOKEN = ""
APP_ID    = "936619743392459"
BLOKS_ID  = "9710744400aad993bd60d4784987ff111f0f5d8a9859069ba8ae7485ed483e3f"
DOC_ID    = "27839684308962379"

# ══════════════════════════════════════════════════════════════
#  CONFIGURACIÓN DE EXTRACCIÓN
# ══════════════════════════════════════════════════════════════

# Perfil a extraer (sin @)
USERNAME = "bancoaliado"

# Rango de fechas (inclusive). Formato: "YYYY-MM-DD"
FECHA_INICIO = "2026-01-01"
FECHA_FIN    = "2026-06-30"

# Tipos a incluir: "post", "reel", "ambos"
TIPO_CONTENIDO = "ambos"

ARCHIVO_SALIDA = f"posts_instagram_{USERNAME}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

# ══════════════════════════════════════════════════════════════

CAMPOS_CSV = [
    "tipo", "url", "shortcode", "autor", "fecha",
    "texto", "likes", "comentarios_count", "extraido_en",
]

URL_GRAPHQL = "https://www.instagram.com/graphql/query"

def parsear_cookies(raw):
    cookies = {}
    for parte in raw.split(";"):
        parte = parte.strip()
        if "=" in parte:
            k, v = parte.split("=", 1)
            cookies[k.strip()] = v.strip()
    return cookies

def fecha_a_unix(fecha_str):
    dt = datetime.strptime(fecha_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return int(dt.timestamp())

def unix_a_fecha(ts):
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

def tipo_media(media_type):
    # 1 = foto, 2 = video/reel, 8 = carousel
    if media_type == 2:
        return "reel"
    return "post"

def hacer_request(cursor=None):
    variables = {
        "after": cursor,
        "before": None,
        "data": {
            "count": 12,
            "include_reel_media_seen_timestamp": True,
            "include_relationship_info": True,
            "latest_besties_reel_media": True,
            "latest_reel_media": True,
        },
        "first": 12,
        "last": None,
        "username": USERNAME,
        "__relay_internal__pv__PolarisImmersiveFeedChainingEnabledrelayprovider": True,
        "__relay_internal__pv__PolarisAIGMMediaWebLabelEnabledrelayprovider": False,
        "__relay_internal__pv__PolarisAIGMAccountLabelEnabledrelayprovider": False,
        "__relay_internal__pv__PolarisReelsRecoDebugOverlayEnabledrelayprovider": False,
    }

    headers = {
        "accept": "*/*",
        "accept-language": "es-419,es;q=0.9",
        "content-type": "application/x-www-form-urlencoded",
        "origin": "https://www.instagram.com",
        "referer": f"https://www.instagram.com/{USERNAME}/?hl=es",
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin",
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/149.0.0.0 Safari/537.36"
        ),
        "x-asbd-id": "359341",
        "x-bloks-version-id": BLOKS_ID,
        "x-csrftoken": CSRFTOKEN,
        "x-fb-friendly-name": "PolarisProfilePostsTabContentQuery_connection",
        "x-fb-lsd": LSD,
        "x-ig-app-id": APP_ID,
        "x-ig-max-touch-points": "0",
        "x-root-field-name": "xdt_api__v1__feed__user_timeline_graphql_connection",
    }

    payload = {
        "av": USER_ID,
        "__user": USER_ID,
        "__a": "1",
        "__req": "1n",
        "__hs": "20637.HYP:instagram_web_pkg.2.1...0",
        "dpr": "1",
        "__ccg": "EXCELLENT",
        "__rev": REV,
        "__comet_req": "7",
        "fb_dtsg": FB_DTSG,
        "jazoest": JAZOEST,
        "lsd": LSD,
        "__spin_r": REV,
        "__spin_b": "trunk",
        "fb_api_caller_class": "RelayModern",
        "fb_api_req_friendly_name": "PolarisProfilePostsTabContentQuery_connection",
        "server_timestamps": "true",
        "variables": json.dumps(variables),
        "doc_id": DOC_ID,
    }

    try:
        resp = requests.post(
            URL_GRAPHQL,
            headers=headers,
            cookies=parsear_cookies(COOKIES_RAW),
            data=payload,
            timeout=30,
        )
        resp.raise_for_status()

        datos = {}
        for linea in resp.text.strip().split("\n"):
            linea = linea.strip()
            if not linea:
                continue
            try:
                parte = json.loads(linea)
                def merge(base, nuevo):
                    for k, v in nuevo.items():
                        if k in base and isinstance(base[k], dict) and isinstance(v, dict):
                            merge(base[k], v)
                        else:
                            base[k] = v
                merge(datos, parte)
            except json.JSONDecodeError:
                continue
        return datos

    except requests.RequestException as e:
        print(f"  ✗ Error de red: {e}")
        return {}

def extraer_posts_de_respuesta(data):
    """Navega la estructura JSON y extrae los nodos de posts/reels."""
    posts = []

    def buscar_connection(obj, depth=0):
        if depth > 10 or not isinstance(obj, dict):
            return None
        # Buscar el nodo de conexión de posts
        for key in ("xdt_api__v1__feed__user_timeline_graphql_connection",
                    "user_timeline_graphql_connection"):
            if key in obj:
                return obj[key]
        for v in obj.values():
            resultado = buscar_connection(v, depth + 1)
            if resultado:
                return resultado
        return None

    connection = buscar_connection(data)
    if not connection:
        return posts, None, False

    edges = connection.get("edges", [])
    page_info = connection.get("page_info", {})
    has_next = page_info.get("has_next_page", False)
    cursor = page_info.get("end_cursor") if has_next else None

    for edge in edges:
        node = edge.get("node", {})
        if not node:
            continue

        shortcode = node.get("code", "") or node.get("shortcode", "")
        media_type = node.get("media_type", 1)
        tipo = tipo_media(media_type)
        taken_at = node.get("taken_at", 0)

        # Caption / texto
        caption_obj = node.get("caption") or {}
        texto = ""
        if isinstance(caption_obj, dict):
            texto = caption_obj.get("text", "") or ""
        elif isinstance(caption_obj, str):
            texto = caption_obj

        # Autor
        owner = node.get("owner") or node.get("user") or {}
        autor = owner.get("username", USERNAME) if isinstance(owner, dict) else USERNAME

        # Likes
        like_count = node.get("like_count", 0) or 0
        comment_count = node.get("comment_count", 0) or 0

        # URL
        if tipo == "reel":
            url = f"https://www.instagram.com/reel/{shortcode}/"
        else:
            url = f"https://www.instagram.com/p/{shortcode}/"

        posts.append({
            "tipo": tipo,
            "url": url,
            "shortcode": shortcode,
            "autor": autor,
            "fecha_unix": taken_at,
            "fecha": unix_a_fecha(taken_at) if taken_at else "",
            "texto": " ".join(texto.split()),
            "likes": like_count,
            "comentarios_count": comment_count,
        })

    return posts, cursor, has_next

def guardar_csv(datos, archivo):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(archivo, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CAMPOS_CSV)
        writer.writeheader()
        for d in datos:
            writer.writerow({
                "tipo": d["tipo"],
                "url": d["url"],
                "shortcode": d["shortcode"],
                "autor": d["autor"],
                "fecha": d["fecha"],
                "texto": d["texto"],
                "likes": d["likes"],
                "comentarios_count": d["comentarios_count"],
                "extraido_en": ts,
            })
    print(f"\n{'='*60}")
    print(f"✓ CSV guardado: {Path(archivo).resolve()}")
    print(f"  Total registros: {len(datos)}")
    print(f"{'='*60}")

def main():
    print("=" * 60)
    print("  Instagram Posts Scraper — Vantia")
    print("=" * 60)
    print(f"\n  Perfil   : @{USERNAME}")
    print(f"  Desde    : {FECHA_INICIO}")
    print(f"  Hasta    : {FECHA_FIN}")
    print(f"  Contenido: {TIPO_CONTENIDO}")

    if not COOKIES_RAW or not FB_DTSG or not CSRFTOKEN:
        print("\n⚠  Falta configurar la sesión de Instagram.")
        print("   Configúrala desde la app (Configuración -> Instagram posts)")
        return

    ts_inicio = fecha_a_unix(FECHA_INICIO)
    ts_fin    = fecha_a_unix(FECHA_FIN) + 86399  # incluir todo el día final

    todos = []
    cursor = None
    pagina = 0
    detenerse = False

    while not detenerse:
        pagina += 1
        print(f"\n  Página {pagina}...", end=" ")

        data = hacer_request(cursor)

        if not data:
            print("sin respuesta")
            break

        # Debug solo primera página. Se guarda junto al CSV de salida (no en
        # la raíz del proyecto) para no dejar sueltos archivos debug_*.json.
        if pagina == 1:
            debug_dir = Path(ARCHIVO_SALIDA).resolve().parent / "_debug"
            debug_dir.mkdir(parents=True, exist_ok=True)
            debug_path = debug_dir / f"debug_ig_posts_{USERNAME}.json"
            with open(debug_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"(debug guardado en {debug_path})", end=" ")

        posts, cursor, has_next = extraer_posts_de_respuesta(data)

        if not posts:
            print("sin posts en respuesta")
            break

        nuevos = 0
        for p in posts:
            ts_post = p.get("fecha_unix", 0)

            # Si el post es más nuevo que FECHA_FIN, saltar
            if ts_post > ts_fin:
                continue

            # Si el post es más viejo que FECHA_INICIO, ya no hay más que ver
            if ts_post < ts_inicio:
                detenerse = True
                break

            # Filtrar por tipo
            if TIPO_CONTENIDO == "post" and p["tipo"] != "post":
                continue
            if TIPO_CONTENIDO == "reel" and p["tipo"] != "reel":
                continue

            todos.append(p)
            nuevos += 1

        print(f"+{nuevos} extraídos (total: {len(todos)})")

        if not has_next or not cursor:
            print("  → Sin más páginas.")
            break

    if todos:
        guardar_csv(todos, ARCHIVO_SALIDA)
    else:
        print("\n⚠  No se extrajeron posts.")
        print("   Revisa debug_ig_posts_*.json para ver la respuesta cruda.")
        print("   Si los tokens expiraron, actualiza COOKIES_RAW y FB_DTSG.")

if __name__ == "__main__":
    main()
