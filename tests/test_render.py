import shutil
import tempfile
from pathlib import Path

import pytest
import yaml

from cv_autopilot import render, tailor
from cv_autopilot.config import CV_BASE

RAIZ = Path(__file__).resolve().parent.parent
sin_weasyprint = not (shutil.which("weasyprint") or (Path.home() / ".local/bin/weasyprint").exists())


@pytest.mark.skipif(sin_weasyprint, reason="WeasyPrint no instalado")
@pytest.mark.parametrize("plantilla,idioma", [("canva", "es"), ("clasico", "en"), ("dos-columnas", "ca")])
def test_render_pasa_el_control_de_calidad(plantilla, idioma):
    base = yaml.safe_load(CV_BASE.read_text(encoding="utf-8"))
    texto = (RAIZ / "ejemplo/ofertas/datavia-sistemas-linux-cloud.txt").read_text(encoding="utf-8")
    oferta = tailor.analizar_oferta(texto)
    oferta["idioma_oferta"] = idioma
    cv, _ = tailor.adaptar(base, oferta)
    with tempfile.TemporaryDirectory() as d:
        rutas = render.render(cv, oferta, Path(d) / "prueba", plantilla, idioma, base)
        assert rutas["cv_pdf"].exists() and rutas["carta_pdf"].exists()
