"""Lista «Seguidores por cuenta» del cliente: TikTok, YouTube, LinkedIn y las segundas cuentas de cada red."""
import pytest

from vantia import config as cfg
from vantia.tandas import excel_cliente, publicaciones as pub


@pytest.fixture
def perfiles(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(cfg, "PROFILES_PATH", tmp_path / "perfiles_configurados.json")
    return tmp_path


def test_clave_de_cuenta_acepta_usuario_arroba_y_enlaces():
    assert cfg.clave_cuenta("tiktok", "@AlcaldeEjemplo") == "alcaldeejemplo"
    assert cfg.clave_cuenta("tiktok", "https://www.tiktok.com/@alcaldeejemplo/") == "alcaldeejemplo"
    assert cfg.clave_cuenta("linkedin", "https://www.linkedin.com/company/alcaldiadepopayan/posts/?feedView=all") == "alcaldiadepopayan"
    assert cfg.clave_cuenta("youtube", "https://www.youtube.com/user/alcaldiapopayan") == "alcaldiapopayan"
    assert cfg.clave_cuenta("youtube", "https://www.youtube.com/@AlcaldiaMed") == "alcaldiamed"
    assert cfg.clave_cuenta("instagram", "https://www.instagram.com/alcaldiapopayan/") == "alcaldiapopayan"
    assert cfg.clave_cuenta("tiktok", "") == ""


@pytest.mark.parametrize("texto,esperado", [
    ("650000", 650000), ("650.000", 650000), ("1.200.000", 1200000), ("1,2M", 1200000), ("850k", 850000), ("85K", 85000),
    ("25 mil", 25000), ("2 millones", 2000000), ("0", 0),
])
def test_numeros_de_seguidores(texto, esperado):
    assert cfg._numero_de_seguidores(texto) == esperado


def test_parsea_la_lista_con_alias_enlaces_y_separadores():
    texto = """
    tiktok @alcaldiapopayan = 120000
    tt @alcaldeejemplo: 650.000
    youtube https://www.youtube.com/user/alcaldiapopayan = 1,2M
    lk https://www.linkedin.com/company/alcaldiadepopayan/ 85K
    instagram alcaldeejemplo = 3.100.000   # la segunda cuenta
    # línea comentada
    """
    assert cfg.parsear_seguidores_cuentas(texto) == {
        "tiktok": {"alcaldiapopayan": 120000, "alcaldeejemplo": 650000},
        "youtube": {"alcaldiapopayan": 1200000},
        "linkedin": {"alcaldiadepopayan": 85000},
        "instagram": {"alcaldeejemplo": 3100000},
    }
    assert cfg.parsear_seguidores_cuentas("") == {}


@pytest.mark.parametrize("linea", ["tiktok @usuario", "twitter @usuario = 10", "@usuario = 10", "tiktok = 10", "tiktok @usuario = muchos"])
def test_una_linea_que_no_se_entiende_se_dice(linea):
    with pytest.raises(ValueError, match="No entendí esta línea"):
        cfg.parsear_seguidores_cuentas(linea)


def test_el_cliente_guarda_la_lista_y_la_conserva_al_editar_otra_cosa(perfiles):
    base = {"id": "acme", "name": "Acme", "instagram": {"username": "acme_ig"}}
    guardado = cfg.upsert_profile({**base, "seguidores_cuentas_texto": "tiktok @acme = 1.500\nyt acme = 2M"})
    assert guardado["seguidores_cuentas"] == {"tiktok": {"acme": 1500}, "youtube": {"acme": 2000000}}
    assert cfg.seguidores_de_cuenta(guardado, "tiktok", "https://www.tiktok.com/@ACME") == 1500
    assert cfg.seguidores_de_cuenta(guardado, "tiktok", "@otra") == 0 and cfg.seguidores_de_cuenta(guardado, "linkedin", "acme") == 0
    editado = cfg.upsert_profile({**base, "name": "Acme SA"})                               # sin enviar la lista: se conserva
    assert editado["seguidores_cuentas"] == guardado["seguidores_cuentas"]
    vaciado = cfg.upsert_profile({**base, "seguidores_cuentas_texto": ""})                   # lista vacía: se borra
    assert vaciado["seguidores_cuentas"] == {}
    with pytest.raises(ValueError, match="No entendí"):
        cfg.upsert_profile({**base, "seguidores_cuentas_texto": "tiktok @acme"})


def test_el_post_de_tiktok_lleva_los_seguidores_de_su_cuenta_y_los_comentarios_los_suyos(tmp_path):
    video = "7704281140202458376"
    perfil = {"seguidores_cuentas": {"tiktok": {"alcaldeejemplo": 650000}}}
    seguidores = cfg.seguidores_de_cuenta(perfil, "tiktok", "alcaldeejemplo")
    filas = pub.construir_filas("tiktok", [f"https://www.tiktok.com/@alcaldeejemplo/video/{video}"], consultar_tiktok=lambda u: {},
                                info_tiktok={video: {"descripcion": "Hola Popayán. Más texto.", "autor": "alcaldeejemplo"}})
    posts = pub.escribir_csv_posts(filas, tmp_path / "p.csv")
    comentarios = tmp_path / "c.csv"
    comentarios.write_text(
        "video_id,video_url,tipo,comment_id,comment_url,autor,usuario,perfil_url,texto,fecha,likes,respuestas_count,seguidores,extraido_en\n"
        f"{video},https://www.tiktok.com/@alcaldeejemplo/video/{video},comentario,1,https://x/1,Ana,ana,https://www.tiktok.com/@ana,Genial,2026-11-05 10:00:00,2,0,234,2026-11-05 10:00:00\n"
        f"{video},https://www.tiktok.com/@alcaldeejemplo/video/{video},comentario,2,https://x/2,Luis,luis,https://www.tiktok.com/@luis,Bien,2026-11-05 10:01:00,0,0,0,2026-11-05 10:01:00\n",
        encoding="utf-8-sig")
    filas_excel = excel_cliente.filas_posts_y_comentarios(posts, comentarios, "tiktok", "1", "Q", {"followers": seguidores}, False, [], False)
    post, ana, luis = filas_excel
    assert str(post["Estimated Reach"]) == "650000" and str(post["Potential Audience"]) == "650000"       # el de la cuenta
    assert str(ana["Estimated Reach"]) == "234" and str(luis["Estimated Reach"]) == "0"                  # cada comentarista, el suyo
