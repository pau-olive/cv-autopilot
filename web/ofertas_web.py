"""Rutas web de «Ofertas» (se enchufan en app.py con include_router)."""
from __future__ import annotations

import datetime as _dt
import threading
import traceback
import uuid

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pathlib import Path
from pydantic import BaseModel

from cv_autopilot import ofertas as of

router = APIRouter()
WEB = Path(__file__).resolve().parent
TR: dict[str, dict] = {}
_C = threading.Lock()


class PetBuscar(BaseModel):
    palabras: list[str] = []
    ubicacion: str = ""
    fuentes: list[str] = []
    maximo: int = 40


class PetPuntuar(BaseModel):
    ids: list[str] = []
    maximo: int = 15


class PetGenerar(BaseModel):
    plantilla: str = "canva"


class PetEnviada(BaseModel):
    nota: str = ""


def _job(fn) -> str:
    tid = uuid.uuid4().hex
    with _C:
        for v in sorted(TR, key=lambda k: TR[k]["t"])[:-30]:
            TR.pop(v, None)
        TR[tid] = {"estado": "trabajando", "paso": "Empezando…", "t": _dt.datetime.now().timestamp()}

    def paso(m):
        with _C:
            TR[tid]["paso"] = m

    def run():
        try:
            r = fn(paso)
            with _C:
                TR[tid].update(estado="listo", paso="Listo", resultado=r)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            with _C:
                TR[tid].update(estado="error", error=str(e))
    threading.Thread(target=run, daemon=True).start()
    return tid


@router.get("/ofertas", response_class=HTMLResponse)
def pagina() -> str:
    return (WEB / "templates" / "ofertas.html").read_text(encoding="utf-8")


@router.post("/api/ofertas/buscar")
def buscar(p: PetBuscar) -> dict:
    return of.buscar(p.palabras or None, p.ubicacion, p.fuentes or None, p.maximo)


@router.get("/api/ofertas")
def listar(minimo: int = 0, maximo: int = 1000, marca: str = "", busqueda_id: int = 0, q: str = "") -> dict:
    return {"ofertas": of.listar(minimo, maximo, marca=marca, busqueda_id=busqueda_id, q=q)}


@router.get("/api/ofertas/busquedas")
def busquedas() -> dict:
    h = of.historial()
    return {"busquedas": h, "ultima": h[0] if h else None}


class PetMarca(BaseModel):
    marca: str


@router.post("/api/ofertas/{oid}/marca")
def marca(oid: str, p: PetMarca) -> dict:
    try:
        return of.poner_marca(oid, p.marca)
    except RuntimeError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/api/ofertas/puntuar")
def puntuar(p: PetPuntuar) -> dict:
    return {"id": _job(lambda paso: of.puntuar(p.ids or None, p.maximo, progreso=paso))}


@router.post("/api/ofertas/{oid}/generar")
def generar(oid: str, p: PetGenerar) -> dict:
    if not of.ficha(oid):
        raise HTTPException(404, "Oferta no encontrada")
    return {"id": _job(lambda paso: of.generar(oid, p.plantilla, paso))}


@router.post("/api/ofertas/{oid}/enviada")
def enviada(oid: str, p: PetEnviada) -> dict:
    try:
        return of.marcar_enviada(oid, p.nota)
    except RuntimeError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/api/ofertas/trabajo/{tid}")
def trabajo(tid: str) -> dict:
    with _C:
        t = TR.get(tid)
        if not t:
            raise HTTPException(404, "Trabajo caducado")
        return {k: v for k, v in t.items() if k != "t"}
