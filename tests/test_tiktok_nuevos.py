"""Búsqueda automática de posts nuevos (TikTok y YouTube) y la referencia por cuenta."""
import pytest

from vantia.tandas import ejecutor, referencias, tiktok_nuevos

AHORA = 1_790_000_000


def _id(segundos: int, extra: int = 0) -> str:
    """Id de TikTok con la fecha de publicación en los 32 bits altos."""
    return str((segundos << 32) + extra)


def test_tiktok_elige_los_posteriores_al_corte_del_mas_viejo_al_mas_nuevo():
    ids = [_id(AHORA - 100), _id(AHORA - 9000), _id(AHORA - 5000), _id(AHORA - 3000), "no-es-id"]
    elegidos, quedan = tiktok_nuevos.elegir_nuevos(ids, AHORA - 5000, maximo=10)
    assert elegidos == [_id(AHORA - 3000), _id(AHORA - 100)]
    assert quedan == 0
    elegidos, quedan = tiktok_nuevos.elegir_nuevos(ids, AHORA - 9999, maximo=2)
    assert elegidos == [_id(AHORA - 9000), _id(AHORA - 5000)] and quedan == 2


@pytest.fixture
def refs(tmp_path, monkeypatch):
    monkeypatch.setattr(referencias, "RUTA", tmp_path / "referencias.json")


def test_sin_referencia_toma_las_ultimas_48_horas(refs):
    desde, hay = referencias.corte("c1", "tiktok", "acme", ahora=AHORA)
    assert desde == AHORA - 48 * 3600 and hay is False


def test_la_referencia_es_por_cuenta_y_solo_avanza(refs):
    referencias.guardar("c1", "tiktok", "Acme", AHORA - 10)
    assert referencias.corte("c1", "tiktok", "acme", ahora=AHORA) == (AHORA - 10, True)  # sin distinguir mayúsculas
    referencias.guardar("c1", "tiktok", "acme", AHORA - 900)  # un enlace viejo pegado a mano no la mueve
    assert referencias.leer("c1", "tiktok", "acme") == AHORA - 10
    assert referencias.leer("c1", "tiktok", "otra_cuenta") is None
    assert referencias.leer("c1", "youtube", "acme") is None


PERFIL = {"c1": {"id": "c1", "name": "Acme", "tanda": "Tanda 1", "cuentas": {
    "instagram": ["https://www.instagram.com/acme/", "https://www.instagram.com/acme_dos/"],
    "facebook": ["https://www.facebook.com/AcmeCo"],
    "tiktok": ["https://www.tiktok.com/@acme"],
    "youtube": ["https://www.youtube.com/@acme", "https://www.youtube.com/user/acmeviejo"],
    "linkedin": ["https://www.linkedin.com/company/acme/"]}}}


def test_tanda_automatica_un_paso_por_cuenta():
    pedido = {"clientes": [{"profile_id": "c1", "redes": ["instagram", "facebook", "youtube", "tiktok", "linkedin"]}]}
    pasos = ejecutor.construir_pasos(pedido, perfiles=PERFIL, config={"youtube_api_key": "x"})
    # (las historias pueden salir "omitido" si este equipo no tiene sesión de Instagram/Facebook)
    resumen = [(p["red"], p["usuario"], p.get("buscar_nuevos", False)) for p in pasos]
    assert resumen == [
        ("instagram", "acme", False),
        ("instagram", "acme_dos", False),
        ("facebook", "AcmeCo", False),
        ("youtube", "https://www.youtube.com/@acme", True),
        ("youtube", "https://www.youtube.com/user/acmeviejo", True),
        ("tiktok", "acme", True),
        ("linkedin", "", False),
    ]
    assert [p["estado"] for p in pasos if p["red"] in ("youtube", "tiktok")] == ["pendiente"] * 3
    assert pasos[-1]["estado"] == "omitido" and "LinkedIn" in pasos[-1]["detalle"]  # LinkedIn automático aún no: se avisa


def test_tanda_automatica_respeta_las_redes_elegidas_y_los_requisitos():
    pedido = {"clientes": [{"profile_id": "c1", "redes": ["youtube", "linkedin"],
                            "enlaces": {"linkedin": "https://www.linkedin.com/feed/update/urn:li:activity:7300000000000000000/"}}]}
    pasos = ejecutor.construir_pasos(pedido, perfiles=PERFIL, config={})
    assert [p["red"] for p in pasos] == ["youtube", "youtube", "linkedin"]
    assert all("API Key" in p["detalle"] for p in pasos if p["red"] == "youtube")
    assert pasos[-1]["urls"] and "LinkedIn" in pasos[-1]["detalle"]  # enlaces pegados: requiere sesión de LinkedIn


def test_avanzar_referencia_con_lo_capturado(refs):
    paso = {"red": "tiktok", "cliente_id": "c1", "usuario": "acme", "cuenta": "https://www.tiktok.com/@acme",
            "urls": [f"https://www.tiktok.com/@acme/video/{_id(AHORA - 50)}"], "publicados": {}}
    ejecutor._avanzar_referencia(paso)
    assert referencias.leer("c1", "tiktok", "acme") == AHORA - 50
    paso_yt = {"red": "youtube", "cliente_id": "c1", "usuario": "u", "cuenta": "https://www.youtube.com/@acme",
               "urls": ["https://www.youtube.com/watch?v=x"], "publicados": {"https://www.youtube.com/watch?v=x": AHORA - 7}}
    ejecutor._avanzar_referencia(paso_yt)
    assert referencias.leer("c1", "youtube", "https://www.youtube.com/@acme") == AHORA - 7


def test_nunca_trae_mas_de_48_horas(refs):
    hace_13_h, hace_10_dias, limite = AHORA - 13 * 3600, AHORA - 10 * 24 * 3600, AHORA - 48 * 3600
    referencias.guardar("vieja", "tiktok", "acme", hace_10_dias)
    referencias.guardar("reciente", "tiktok", "acme", hace_13_h)
    # sin «Omitir»: siempre las últimas 48 h
    assert referencias.corte("reciente", "tiktok", "acme", ahora=AHORA, usar_referencia=False) == (limite, False)
    # con «Omitir» y el último post de hace 10 días: igual solo las últimas 48 h
    assert referencias.corte("vieja", "tiktok", "acme", ahora=AHORA) == (limite, False)
    # con «Omitir» y el último post de hace 13 h: solo los posteriores a ese
    assert referencias.corte("reciente", "tiktok", "acme", ahora=AHORA) == (hace_13_h, True)


def test_en_las_48_horas_sobrantes_se_quedan_los_mas_recientes():
    ids = [_id(AHORA - s) for s in (500, 400, 300, 200, 100)]
    elegidos, sobran = tiktok_nuevos.elegir_nuevos(ids, AHORA - 9999, maximo=2, hay_referencia=False)
    assert elegidos == [_id(AHORA - 200), _id(AHORA - 100)] and sobran == 3
    assert "no entraron" in referencias.nota_sobrantes(3, 2, False)
    assert "próxima tanda" in referencias.nota_sobrantes(3, 2, True)


def test_la_tanda_pasa_la_casilla_omitir_a_la_busqueda(refs, monkeypatch):
    vistos = []
    monkeypatch.setattr(tiktok_nuevos, "_ids_del_perfil", lambda *a: _corutina([]))
    monkeypatch.setattr(referencias, "corte", lambda *a, usar_referencia=True, **k: vistos.append(usar_referencia) or (0, usar_referencia))
    tiktok_nuevos.buscar_videos_nuevos("c1", "acme", usar_referencia=False)
    tiktok_nuevos.buscar_videos_nuevos("c1", "acme")
    assert vistos == [False, True]


async def _corutina(valor):
    return valor
