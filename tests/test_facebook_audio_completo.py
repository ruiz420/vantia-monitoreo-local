"""Facebook: video y audio de una historia se casan por el id de asset y se bajan completos (no lo que vio el reproductor)."""
import asyncio
import base64
import json

from vantia.config import SCRAPERS_ROOT, load_module

mod = load_module("fb_audio_completo_test", SCRAPERS_ROOT / "Facebook Stories Scraper" / "facebook_stories_scraper.py")


def _url(nombre, asset, etiqueta, extra="&bytestart=0&byteend=999"):
    efg = base64.urlsafe_b64encode(json.dumps({"xpv_asset_id": asset, "vencode_tag": etiqueta}).encode()).decode().rstrip("=")
    return f"https://video.xx.fbcdn.net/o1/v/t2/f2/m69/{nombre}.mp4?efg={efg}&oh=firma{extra}"


class _Resp:
    def __init__(self, cuerpo, estado=200):
        self._c, self.status, self.ok = cuerpo, estado, 200 <= estado < 300

    async def body(self):
        return self._c


class _Contexto:
    def __init__(self, respuestas):
        self.pedidos, self.request = [], self
        self._respuestas = respuestas

    async def get(self, url, **k):
        self.pedidos.append(url)
        for nombre, cuerpo in self._respuestas.items():
            if nombre in url:
                return _Resp(cuerpo)
        return _Resp(b"", 404)


def _pista(nombre, asset, etiqueta, visto, orden):
    return {"tag_efg": etiqueta, "parts": {0: visto}, "orden": orden, "url": _url(nombre, asset, etiqueta), "efg": mod.datos_efg(_url(nombre, asset, etiqueta))}


# cabezas mínimas que tipo_de_pista_mp4 reconoce
VIDEO = b"....moov....vide...." + b"V" * 30000
AUDIO = b"....moov....soun...." + b"A" * 30000
AUDIO_PARCIAL = b"....moov....soun...." + b"a" * 100


def test_datos_efg_y_url_sin_rango():
    url = _url("abc", "123", "dash_ln_heaac_vbr3_audio")
    assert mod.datos_efg(url)["xpv_asset_id"] == "123" and mod.datos_efg(url)["vencode_tag"] == "dash_ln_heaac_vbr3_audio"
    limpia = mod.url_sin_rango(url)
    assert "bytestart" not in limpia and "byteend" not in limpia and "oh=firma" in limpia and "efg=" in limpia


def test_el_audio_se_casa_por_asset_aunque_la_duracion_no_coincida(monkeypatch, tmp_path):
    rec = mod.RecolectorRed()
    rec.videos = {
        "https://x/video_1.mp4": _pista("video_1", "111", "dash_vp9-basic-gen2_720p", VIDEO[:25000], 1),
        "https://x/audio_otro.mp4": _pista("audio_otro", "999", "dash_ln_heaac_vbr3_audio", AUDIO_PARCIAL, 2),       # otro relato, decoy
        "https://x/audio_1.mp4": _pista("audio_1", "111", "dash_ln_heaac_vbr3_audio", AUDIO_PARCIAL, 3),
    }
    guardador = mod.GuardadoVideos()
    monkeypatch.setattr(guardador, "duracion", lambda r, b: 5.0 if "video" in b else 60.0)   # foto con voz: duraciones distintas
    unidos = {}
    monkeypatch.setattr(mod, "muxear_video_audio", lambda v, a, destino: unidos.update(v=v.read_bytes(), a=a.read_bytes()) or destino.write_bytes(b"x" * 20000) or True)
    contexto = _Contexto({"video_1": VIDEO, "audio_1": AUDIO})
    salida = asyncio.run(guardador.materializar(contexto, rec, "https://x/video_1.mp4", tmp_path / "001"))
    assert salida == tmp_path / "001.mp4" and salida.exists()
    assert unidos["v"] == VIDEO and unidos["a"] == AUDIO                  # las pistas COMPLETAS, no los trozos del reproductor
    assert not any("audio_otro" in p for p in contexto.pedidos)           # el audio de otra historia no se toca
    assert all("bytestart" not in p and "byteend" not in p for p in contexto.pedidos)
    assert "https://x/audio_1.mp4" in guardador.ya_guardadas


def test_si_la_pista_completa_no_responde_se_usa_lo_que_vio_el_reproductor(monkeypatch, tmp_path):
    rec = mod.RecolectorRed()
    rec.videos = {"https://x/video_2.mp4": _pista("video_2", "222", "dash_vp9-basic-gen2_720p", VIDEO, 1)}
    guardador = mod.GuardadoVideos()
    monkeypatch.setattr(mod, "muxear_video_audio", lambda *a, **k: False)
    salida = asyncio.run(guardador.materializar(_Contexto({}), rec, "https://x/video_2.mp4", tmp_path / "002"))
    assert salida is not None and salida.read_bytes() == VIDEO            # video sin audio, pero no se pierde la historia


def test_si_llega_primero_el_audio_se_busca_su_video_por_asset(monkeypatch, tmp_path):
    rec = mod.RecolectorRed()
    rec.videos = {
        "https://x/audio_3.mp4": _pista("audio_3", "333", "dash_ln_heaac_vbr3_audio", AUDIO_PARCIAL, 1),
        "https://x/video_3.mp4": _pista("video_3", "333", "dash_vp9-basic-gen2_720p", VIDEO, 2),
    }
    guardador = mod.GuardadoVideos()
    monkeypatch.setattr(mod, "muxear_video_audio", lambda v, a, destino: destino.write_bytes(b"x" * 20000) or True)
    salida = asyncio.run(guardador.materializar(_Contexto({"audio_3": AUDIO, "video_3": VIDEO}), rec, "https://x/audio_3.mp4", tmp_path / "003"))
    assert salida is not None and {"https://x/audio_3.mp4", "https://x/video_3.mp4"} <= guardador.ya_guardadas
