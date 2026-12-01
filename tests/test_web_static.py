"""Protege la separación de HTML/CSS/JS: la página principal debe servirse
completa, con el CSS y el JS como archivos estáticos reales (no embebidos)."""
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import visual_app as va


def _start_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), va.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.2)
    return server


def test_index_html_references_static_assets():
    html = va.load_index_html()
    assert '<link rel="stylesheet" href="/static/app.css">' in html
    assert '<script src="/static/app.js"></script>' in html
    # No debe quedar CSS/JS embebido de vuelta en el HTML.
    assert "<style>" not in html
    assert "function " not in html  # el JS vive en app.js, no en el HTML


def test_static_files_exist_and_are_not_empty():
    assert va.WEB_STATIC_DIR.joinpath("app.css").stat().st_size > 1000
    assert va.WEB_STATIC_DIR.joinpath("app.js").stat().st_size > 1000


def test_server_serves_index_and_static_assets():
    server = _start_server()
    try:
        port = server.server_address[1]
        for ruta, tipo in (("/", "text/html"), ("/static/app.css", "text/css"), ("/static/app.js", "javascript")):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{ruta}") as resp:
                assert resp.status == 200
                assert tipo in resp.headers.get("Content-Type", "")
    finally:
        server.shutdown()
        server.server_close()


def test_static_route_rejects_path_traversal():
    server = _start_server()
    try:
        port = server.server_address[1]
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/static/../visual_app.py").close()
            raised = False
        except urllib.error.HTTPError as exc:
            exc.close()
            raised = True
        except Exception:
            raised = True
        assert raised, "una ruta /static/ que escapa del directorio estático no debería servirse"
    finally:
        server.shutdown()
        server.server_close()
