"""
YouTube Comments Scraper — vía YouTube Data API v3 (oficial)
Extrae comentarios de videos públicos y los exporta a CSV.
Requiere: pip install google-api-python-client
"""

import csv
import re
from datetime import datetime
from pathlib import Path
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# ══════════════════════════════════════════════════════════════
#  CONFIGURACIÓN
# ══════════════════════════════════════════════════════════════

# Tu API Key de Google Cloud Console (gratis, ver instrucciones abajo).
# SEGURIDAD: no pegues aquí la key real. Configúrala desde la app
# (Configuración -> YouTube API Key), que la guarda en
# Configuracion/config_local.json (gitignored) y la inyecta en tiempo
# de ejecución. Este archivo se distribuye en paquetes de equipo y se
# versiona en Git, así que debe quedar siempre vacío.
API_KEY = ""

# URLs o IDs de videos a procesar
VIDEOS_A_EXTRAER = [
    # Puedes pegar la URL completa o solo el ID (lo que está después de v=)
    "https://youtu.be/Nabro6EKFYw",
    "https://youtu.be/huu21U6gYrM"
]

ARCHIVO_SALIDA = f"comentarios_youtube_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

# Incluir respuestas a comentarios (subcomentarios)?
INCLUIR_RESPUESTAS = True

# Orden: "relevance" (más relevantes) o "time" (más recientes primero)
ORDEN = "time"

# Máximo de comentarios por video (None = todos los disponibles)
MAX_COMENTARIOS_POR_VIDEO = None

# ══════════════════════════════════════════════════════════════

CAMPOS_CSV = [
    "video_id", "video_url", "tipo", "comment_id", "comment_url",
    "autor", "perfil_url", "texto", "fecha", "likes", "respuestas_count",
    "seguidores", "extraido_en",
]

# Valor de "seguidores" cuando YouTube no lo entrega (canal con suscriptores ocultos,
# canal borrado o error de la API).
NO_DISPONIBLE = "No disponible"

def extraer_video_id(url_o_id):
    """Extrae el ID del video de una URL de YouTube o lo devuelve si ya es un ID."""
    patrones = [
        r"(?:v=|\/)([0-9A-Za-z_-]{11}).*",
        r"youtu\.be\/([0-9A-Za-z_-]{11})",
    ]
    for patron in patrones:
        match = re.search(patron, url_o_id)
        if match:
            return match.group(1)
    # Si no matchea ningún patrón, asumir que ya es el ID
    if len(url_o_id) == 11:
        return url_o_id
    return None

def generar_link_comentario(video_id, comment_id):
    return f"https://www.youtube.com/watch?v={video_id}&lc={comment_id}"

def procesar_video(youtube, video_id):
    print(f"\n{'─'*60}")
    print(f"  Procesando video: {video_id}")

    resultados = []
    next_page_token = None
    total_extraidos = 0

    while True:
        try:
            request = youtube.commentThreads().list(
                part="snippet,replies",
                videoId=video_id,
                maxResults=100,
                order=ORDEN,
                pageToken=next_page_token,
                textFormat="plainText",
            )
            response = request.execute()

        except HttpError as e:
            if "commentsDisabled" in str(e):
                print("  ✗ Los comentarios están deshabilitados en este video.")
            elif "videoNotFound" in str(e):
                print("  ✗ Video no encontrado (puede ser privado o eliminado).")
            else:
                print(f"  ✗ Error de API: {e}")
            break

        for item in response.get("items", []):
            top_comment = item["snippet"]["topLevelComment"]["snippet"]
            comment_id = item["snippet"]["topLevelComment"]["id"]

            resultados.append({
                "video_id": video_id,
                "video_url": f"https://www.youtube.com/watch?v={video_id}",
                "tipo": "comentario",
                "comment_id": comment_id,
                "comment_url": generar_link_comentario(video_id, comment_id),
                "autor": top_comment.get("authorDisplayName", ""),
                "perfil_url": top_comment.get("authorChannelUrl", ""),
                "canal_autor": (top_comment.get("authorChannelId") or {}).get("value", ""),
                "texto": top_comment.get("textDisplay", "").strip(),
                "fecha": top_comment.get("publishedAt", ""),
                "likes": top_comment.get("likeCount", 0),
                "respuestas_count": item["snippet"].get("totalReplyCount", 0),
                "extraido_en": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
            total_extraidos += 1

            # Respuestas (vienen incluidas si totalReplyCount <= 5,
            # si no, hay que paginar por separado con comments().list)
            if INCLUIR_RESPUESTAS:
                respuestas = item.get("replies", {}).get("comments", [])
                total_reply_count = item["snippet"].get("totalReplyCount", 0)

                # Si hay más respuestas de las que vinieron incluidas, pedirlas aparte
                if total_reply_count > len(respuestas):
                    respuestas = obtener_todas_respuestas(youtube, comment_id)

                for resp in respuestas:
                    resp_snippet = resp["snippet"]
                    resultados.append({
                        "video_id": video_id,
                        "video_url": f"https://www.youtube.com/watch?v={video_id}",
                        "tipo": "respuesta",
                        "comment_id": resp["id"],
                        "comment_url": generar_link_comentario(video_id, comment_id),
                        "autor": resp_snippet.get("authorDisplayName", ""),
                        "perfil_url": resp_snippet.get("authorChannelUrl", ""),
                        "canal_autor": (resp_snippet.get("authorChannelId") or {}).get("value", ""),
                        "texto": resp_snippet.get("textDisplay", "").strip(),
                        "fecha": resp_snippet.get("publishedAt", ""),
                        "likes": resp_snippet.get("likeCount", 0),
                        "respuestas_count": 0,
                        "extraido_en": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    })
                    total_extraidos += 1

            if MAX_COMENTARIOS_POR_VIDEO and total_extraidos >= MAX_COMENTARIOS_POR_VIDEO:
                break

        print(f"  → Extraídos hasta ahora: {total_extraidos}", end="\r")

        next_page_token = response.get("nextPageToken")
        if not next_page_token:
            break
        if MAX_COMENTARIOS_POR_VIDEO and total_extraidos >= MAX_COMENTARIOS_POR_VIDEO:
            break

    print(f"\n  ✓ Total extraídos: {total_extraidos}")
    return resultados

def obtener_todas_respuestas(youtube, parent_comment_id):
    """Obtiene todas las respuestas de un comentario cuando hay más de 5."""
    respuestas = []
    next_page_token = None

    while True:
        try:
            request = youtube.comments().list(
                part="snippet",
                parentId=parent_comment_id,
                maxResults=100,
                pageToken=next_page_token,
                textFormat="plainText",
            )
            response = request.execute()
            respuestas.extend(response.get("items", []))

            next_page_token = response.get("nextPageToken")
            if not next_page_token:
                break
        except HttpError:
            break

    return respuestas

def seguidores_de_canales(youtube, canales):
    """Suscriptores de cada canal: {id_canal: número o NO_DISPONIBLE}. Pide 50 canales por
    consulta (1 unidad de cuota cada una)."""
    canales = [c for c in dict.fromkeys(canales) if c]
    resultado = {c: NO_DISPONIBLE for c in canales}
    for i in range(0, len(canales), 50):
        try:
            respuesta = youtube.channels().list(part="statistics", id=",".join(canales[i:i + 50]), maxResults=50).execute()
        except HttpError as e:
            print(f"  ✗ No se pudieron leer los seguidores de quienes comentan: {e}")
            continue
        for canal in respuesta.get("items", []):
            estadisticas = canal.get("statistics") or {}
            if not estadisticas.get("hiddenSubscriberCount") and estadisticas.get("subscriberCount") is not None:
                resultado[canal["id"]] = int(estadisticas["subscriberCount"])
    return resultado


def agregar_seguidores(youtube, filas):
    """Completa la columna "seguidores" de cada comentario con los suscriptores de su autor."""
    seguidores = seguidores_de_canales(youtube, [f.get("canal_autor") for f in filas])
    for fila in filas:
        fila["seguidores"] = seguidores.get(fila.pop("canal_autor", ""), NO_DISPONIBLE)
    return filas


def guardar_csv(datos, archivo):
    with open(archivo, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CAMPOS_CSV, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(datos)
    print(f"\n{'='*60}")
    print(f"✓ CSV guardado: {Path(archivo).resolve()}")
    print(f"  Total registros: {len(datos)}")
    print(f"{'='*60}")

def main():
    print("=" * 60)
    print("  YouTube Comments Scraper — Vantia")
    print("=" * 60)

    if not API_KEY or API_KEY == "PEGA_AQUI_TU_API_KEY":
        print("\n⚠  Falta configurar tu API_KEY.")
        print("   Configúrala desde la app (Configuración -> YouTube API Key)")
        print("   o ver instrucciones en el archivo INSTRUCCIONES_youtube.md")
        return

    youtube = build("youtube", "v3", developerKey=API_KEY)

    todos = []
    for url_o_id in VIDEOS_A_EXTRAER:
        video_id = extraer_video_id(url_o_id)
        if not video_id:
            print(f"\n✗ No se pudo extraer el ID de: {url_o_id}")
            continue
        todos.extend(procesar_video(youtube, video_id))

    if todos:
        print()
        print("  Leyendo los seguidores de quienes comentan...")
        agregar_seguidores(youtube, todos)
        guardar_csv(todos, ARCHIVO_SALIDA)
    else:
        print("\n⚠  No se extrajeron comentarios.")

if __name__ == "__main__":
    main()
