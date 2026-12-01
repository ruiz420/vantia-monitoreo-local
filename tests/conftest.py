"""Configuración compartida de pruebas.

Estas pruebas importan visual_app.py como módulo real (no lo reimplementan).
visual_app.py calcula BASE_DIR = Path(__file__).resolve().parent, así que basta
con que el archivo viva en la raíz del proyecto (como ya ocurre) para que todas
las rutas relativas (Configuracion/, Extracciones/, vantia/web/static/, etc.)
apunten al proyecto real usado en las pruebas.
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
