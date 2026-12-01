"""LinkedIn (diseño de nov-2026, clases ofuscadas): los comentarios se leen por su componentkey. HTML de prueba sintético
con la misma estructura que la página real; no se visita LinkedIn."""
import asyncio

import pytest

from vantia.config import SCRAPERS_ROOT, load_module

pytest.importorskip("playwright")
scraper = load_module("linkedin_nuevo_test", SCRAPERS_ROOT / "LinkedIn Comments Scraper" / "linkedin_comments_scraper.py")

POST = "https://www.linkedin.com/posts/ejemplo-ugcPost-111-abcd/"


def _comentario(comentario_id, slug, nombre, texto, tiempo, reacciones="Situação do botão de reação: nenhuma reação"):
    return f"""
    <div componentkey="replaceableComment_urn:li:comment:(ugcPost:111,{comentario_id})">
      <div componentkey="CommentComponentReference_urn:li:comment:(ugcPost:111,{comentario_id})">
        <a href="https://www.linkedin.com/in/{slug}/"><figure><img alt="Ver perfil de {nombre}" src="x.png"></figure></a>
        <a href="https://www.linkedin.com/in/{slug}/?miniProfileUrn=abc">
          <p><span><span class="oculto">{nombre} Usuário verificado Perfil 3º e +</span><span aria-hidden="true">{nombre}<span> </span><span>• 3º e +</span></span></span></p>
          <p><span>Cargo de ejemplo</span></p>
        </a>
        <p><span>{tiempo}</span></p>
        <button aria-label="Ver mais opções para o comentário de {nombre}.">...</button>
        <div componentkey="translatable-commentary-FeTranslationUrn(commentId={comentario_id}, thread=urn:li:ugcPost:111)">
          <p><span>{texto}</span></p>
        </div>
        <div aria-label="{reacciones}"></div>
        <button aria-label="Responder">Responder</button>
      </div>
    </div>"""


HTML = f"""<html><body><main>
  <p>Texto del post</p>
  {_comentario("2001", "ana-perez-123", "Ana Pérez", "Quiero ser supervisor de malta en <a href='https://www.linkedin.com/company/x/'>Cervecería Andina</a>", "10 h")}
  {_comentario("2002", "luis-gomez-9", "Luis Gómez", "Quiero ser mecánico en Cervecería Andina", "2 d", "3 reações")}
  {_comentario("2001", "ana-perez-123", "Ana Pérez", "(repetido: el mismo comentario dos veces)", "10 h")}
</main></body></html>"""


def _leer(html):
    async def ir():
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            try:
                navegador = await p.chromium.launch(headless=True)
            except Exception as exc:                          # sin navegador de Playwright en este equipo
                pytest.skip(f"Playwright sin Chromium: {exc}")
            pagina = await navegador.new_page()
            await pagina.set_content(html)
            filas = await scraper._extraer_comentarios_visibles(pagina, POST)
            total = await scraper._contar_comentarios(pagina)
            await navegador.close()
            return filas, total

    return asyncio.run(ir())


def test_lee_autor_texto_fecha_y_likes_del_diseno_nuevo():
    filas, total = _leer(HTML)
    assert total == 3 and len(filas) == 2                       # el comentario repetido se cuenta una vez
    ana, luis = filas
    assert (ana["autor"], ana["usuario"], ana["comment_id"]) == ("Ana Pérez", "ana-perez-123", "2001")
    assert ana["perfil_url"] == "https://www.linkedin.com/in/ana-perez-123/"
    assert ana["texto"] == "Quiero ser supervisor de malta en Cervecería Andina" and ana["fecha"] == "10 h" and ana["likes"] == "0"
    assert (luis["autor"], luis["usuario"], luis["texto"], luis["fecha"], luis["likes"]) == ("Luis Gómez", "luis-gomez-9", "Quiero ser mecánico en Cervecería Andina", "2 d", "3")


def test_sin_comentarios_devuelve_lista_vacia():
    filas, total = _leer("<html><body><p>nada</p></body></html>")
    assert filas == [] and total == 0


def test_los_botones_de_cargar_mas_incluyen_portugues_y_espanol():
    texto = " ".join(scraper._SELECTORES_CARGAR_MAS + scraper._SELECTORES_CARGAR_RESPUESTAS)
    for frase in ("Carregar mais comentários", "Ver más comentarios", "Carregar mais respostas", "Load more comments"):
        assert frase in texto
