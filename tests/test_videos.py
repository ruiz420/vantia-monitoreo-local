"""Módulo Videos: dividir y comprimir con FFmpeg (no descarga nada de internet)."""
import shutil
import subprocess

import pytest

from vantia import videos

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requiere FFmpeg")


@pytest.fixture
def video_corto_de_imagen(tmp_path):
    """Como el noticiero de prueba: 6 s de imagen y 12 s de audio en un .mkv."""
    ruta = tmp_path / "en vivo.mkv"
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=6",
        "-f", "lavfi", "-i", "sine=frequency=300:duration=12",
        "-c:v", "libx264", "-c:a", "libopus", str(ruta),
    ], check=True)
    return ruta


def test_detecta_menos_imagen_que_audio(video_corto_de_imagen):
    d = videos.duraciones(video_corto_de_imagen)
    assert 5 <= d["video"] <= 7 and 11 <= d["audio"] <= 13


def test_divide_en_partes_con_audio_completo_y_tamano_maximo(video_corto_de_imagen, tmp_path, monkeypatch):
    monkeypatch.setattr(videos, "VIDEOS_DIR", tmp_path / "Videos")
    job = {"logs": []}
    carpeta = videos.procesar(job, str(video_corto_de_imagen), partes=3, tamano_mb=1, altura=360)
    partes = sorted((tmp_path / "Videos").rglob("*.mp4"))
    assert [p.name for p in partes] == [f"en vivo - parte {i} de 3.mp4" for i in (1, 2, 3)]
    for parte in partes:
        d = videos.duraciones(parte)
        assert 3 <= d["audio"] <= 4.6, f"{parte.name}: audio {d['audio']}"
        assert 3 <= d["video"] <= 4.6, f"{parte.name}: imagen {d['video']}"  # negro donde no había imagen
        assert parte.stat().st_size <= 1024 * 1024
    assert str(carpeta).endswith("en vivo - 3 partes")


def test_rechaza_rutas_que_no_existen(tmp_path):
    with pytest.raises(ValueError):
        videos.procesar({"logs": []}, str(tmp_path / "no-existe.mp4"))
