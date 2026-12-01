from fastapi.testclient import TestClient

from web.app import app

cliente = TestClient(app)


def test_salud_en_modo_demo():
    r = cliente.get("/salud")
    assert r.status_code == 200
    d = r.json()
    assert d["modo_ia"] == "demo" and d["experiencias"] == 3


def test_pdf_rechaza_datos_inventados():
    base = cliente.get("/api/base").json()
    cv = dict(base)
    cv["experiencia"] = [dict(base["experiencia"][0], empresa="Otra Empresa")]
    r = cliente.post("/api/pdf", json={"cv": cv})
    assert r.status_code == 422


def test_busqueda_de_ofertas_demo():
    r = cliente.post("/api/ofertas/buscar", json={"palabras": ["linux"]})
    assert r.status_code == 200
    assert r.json()["encontradas"] >= 2
