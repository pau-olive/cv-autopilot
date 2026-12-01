"""cv-autopilot web: adapta el CV base a una oferta concreta desde el navegador.

Reutiliza el motor que ya existe en cv_autopilot/ (tailor, render, ai):
la IA nunca escribe nada que no esté en data/cv_base.yaml, y el validador
anti-invenciones se aplica igual que en la CLI.

Arranca con:  uvicorn web.app:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import datetime as _dt
import json
import sys
import tempfile
import threading
import traceback
import uuid
from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from cv_autopilot import ai, render, tailor  # noqa: E402
from cv_autopilot.config import CV_BASE, OFERTAS, SALIDAS, slug  # noqa: E402

WEB = Path(__file__).resolve().parent
TMP = Path(tempfile.gettempdir()) / "cv-autopilot-web"
TMP.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="CV Autopilot API",
    version="2.0",
    description=(
        "Adapta un CV real a una oferta concreta y devuelve los PDF.\n\n"
        "**Modo fiel**: la IA no reescribe la experiencia. Solo elige qué bullets se "
        "muestran y en qué orden, reordena certificaciones, monta la lista de "
        "habilidades a medida de la oferta (solo con términos que ya estén en el CV "
        "base) y redacta el titular, un enfoque breve y la carta. El texto de la experiencia "
        "se copia literalmente de `data/cv_base.yaml` y se verifica carácter a carácter.\n\n"
        "Para automatizar desde scripts o agentes usa `POST /api/generar` (una sola llamada, "
        "síncrona, devuelve las URLs de los PDF)."
    ),
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)
from web.ofertas_web import router as _router_ofertas  # noqa: E402
app.include_router(_router_ofertas)
app.mount("/static", StaticFiles(directory=str(WEB / "static")), name="static")


def cargar_base() -> dict:
    if not CV_BASE.exists():
        raise HTTPException(500, f"No existe el CV base en {CV_BASE}")
    return yaml.safe_load(CV_BASE.read_text(encoding="utf-8")) or {}


# --------------------------------------------------------------------------- #
# Modelos de petición
# --------------------------------------------------------------------------- #
class PeticionAdaptar(BaseModel):
    oferta: str = Field(..., min_length=1)
    plantilla: str = "canva"
    idioma: str = ""          # "" = el que detecte de la oferta


class PeticionGenerar(BaseModel):
    """Petición de `POST /api/generar`."""
    oferta: str = Field(
        ..., min_length=1,
        description="Texto de la oferta, ruta a un fichero o URL http(s).",
        examples=["Buscamos Técnico de Soporte IT con experiencia en redes…"],
    )
    plantilla: str = Field("canva", description="canva (calco del CV de Canva) | clasico | dos-columnas")
    idioma: str = Field("", description="es | ca | en. Vacío = el de la oferta.")
    carta: bool = Field(True, description="Generar también la carta en PDF.")
    etiqueta: str = Field("", description="Marca opcional (p. ej. 'PRUEBA 27/10') que "
                          "se guarda con la candidatura y se ve en el historial de la web.")


class PeticionPDF(BaseModel):
    cv: dict
    oferta: dict = {}
    plantilla: str = "canva"
    idioma: str = "es"
    tipo: str = "cv"          # "cv" | "carta"


# --------------------------------------------------------------------------- #
# Páginas
# --------------------------------------------------------------------------- #
@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (WEB / "templates" / "index.html").read_text(encoding="utf-8")


@app.get("/salud")
def salud() -> dict:
    base = cargar_base()
    try:
        motor, _ = render.motor_disponible()
    except RuntimeError as e:
        motor = f"ninguno ({e})"
    return {
        "ok": True,
        "cv_base": str(CV_BASE),
        "experiencias": len(base.get("experiencia") or []),
        "certificaciones": len(base.get("certificaciones") or []),
        "motor_pdf": motor,
        "modo_ia": ai.backend(),
        "hora": _dt.datetime.now().isoformat(timespec="seconds"),
    }


@app.get("/api/base")
def api_base() -> dict:
    """El CV base sin adaptar, para poder verlo o partir de él."""
    return cargar_base()


# --------------------------------------------------------------------------- #
# Adaptar — en segundo plano, porque la cadena de IA tarda varios minutos
# y una petición HTTP tan larga se la come cualquier proxy por el camino.
# --------------------------------------------------------------------------- #
TRABAJOS: dict[str, dict] = {}
_CANDADO = threading.Lock()
MAX_TRABAJOS = 40


def _fijar(tid: str, **campos) -> None:
    with _CANDADO:
        if tid in TRABAJOS:
            TRABAJOS[tid].update(campos)


def _trabajar(tid: str, pet: PeticionAdaptar) -> None:
    try:
        base = cargar_base()
        _fijar(tid, paso="Leyendo la oferta…")
        texto = tailor.texto_oferta(pet.oferta.strip())
        if len(texto.strip()) < 80:
            raise RuntimeError(
                "La oferta es demasiado corta para adaptar nada. Pega el texto "
                "completo del anuncio (o una URL que se pueda leer sin login)."
            )

        _fijar(tid, paso="Sacando requisitos y palabras clave…")
        oferta = tailor.analizar_oferta(texto)

        cv, _ = tailor.adaptar(
            base, oferta, progreso=lambda m: _fijar(tid, paso=m)
        )

        idioma = pet.idioma or oferta.get("idioma_oferta") or "es"
        ref = (f"{_dt.datetime.now():%Y%m%d-%H%M}-"
               f"{slug(oferta.get('empresa') or 'oferta')}-{slug(oferta.get('puesto') or '')}")
        oferta_limpia = {k: v for k, v in oferta.items() if k != "texto"}

        # Historial en disco, igual que la CLI. Es un extra: si falla, da igual.
        try:
            (OFERTAS / f"{ref}.txt").write_text(texto, encoding="utf-8")
            (SALIDAS / f"{ref}.json").write_text(
                json.dumps({"oferta": oferta_limpia, "cv": cv},
                           ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
        except OSError:
            pass

        _fijar(tid, estado="listo", paso="Listo", resultado={
            "ref": ref,
            "idioma": idioma,
            "oferta": oferta_limpia,
            "cv": cv,
            "texto_plano": render.cv_a_texto(cv, idioma),
        })
    except Exception as e:  # noqa: BLE001 - cualquier fallo debe llegar al navegador
        traceback.print_exc()
        _fijar(tid, estado="error", error=str(e))


@app.post("/api/adaptar")
def api_adaptar(pet: PeticionAdaptar) -> dict:
    if not pet.oferta.strip():
        raise HTTPException(400, "No has puesto ninguna oferta.")
    tid = uuid.uuid4().hex
    with _CANDADO:
        # Se tiran los trabajos más viejos para no acumular memoria sin límite.
        for viejo in sorted(TRABAJOS, key=lambda k: TRABAJOS[k]["creado"])[:-MAX_TRABAJOS + 1]:
            TRABAJOS.pop(viejo, None)
        TRABAJOS[tid] = {"estado": "trabajando", "paso": "Empezando…",
                         "creado": _dt.datetime.now().timestamp()}
    threading.Thread(target=_trabajar, args=(tid, pet), daemon=True).start()
    return {"id": tid}


@app.get("/api/trabajo/{tid}")
def api_trabajo(tid: str) -> dict:
    with _CANDADO:
        t = TRABAJOS.get(tid)
        if t is None:
            raise HTTPException(404, "Ese trabajo ya no existe. Vuelve a darle a adaptar.")
        return {k: v for k, v in t.items() if k != "creado"}


# --------------------------------------------------------------------------- #
# PDF (del CV ya editado a mano en el navegador)
# --------------------------------------------------------------------------- #
@app.post("/api/pdf")
def api_pdf(pet: PeticionPDF):
    base = cargar_base()
    cv = dict(pet.cv)
    cv["personal"] = base.get("personal", {})   # el contacto siempre del base

    # El usuario puede editar, pero no colar datos falsos: se revalida.
    v = tailor.validar(base, cv)
    if not v.ok:
        raise HTTPException(
            422,
            "El CV editado contiene datos que no están en tu CV base:\n- "
            + "\n- ".join(v.errores[:10]),
        )

    nombre = slug((pet.oferta.get("empresa") or "cv") + "-" + (pet.oferta.get("puesto") or ""))
    # 8/11: antes se pintaba aquí a mano, sin traducción ni control de calidad.
    # Ahora pasa por render.render como todo lo demás: si no está bien, no sale.
    if pet.tipo == "carta" and not (cv.get("carta") or {}).get("cuerpo"):
        raise HTTPException(400, "No hay carta que exportar.")
    try:
        if pet.tipo != "carta":   # solo el CV: la carta (quizá en otro idioma) no cuenta
            cv = {k: v for k, v in cv.items() if k != "carta"}
        rutas = render.render(cv, pet.oferta, TMP / f"{uuid.uuid4().hex}-{nombre}",
                              pet.plantilla, pet.idioma, base)
        destino = rutas["carta_pdf" if pet.tipo == "carta" else "cv_pdf"]
    except RuntimeError as e:
        raise HTTPException(422, str(e)) from e
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        raise HTTPException(500, f"No se pudo generar el PDF: {e}") from e

    descarga = f"{(base.get('personal') or {}).get('nombre', 'CV')} - {nombre}.pdf"
    return FileResponse(destino, media_type="application/pdf", filename=descarga)


@app.post("/api/texto")
def api_texto(pet: PeticionPDF) -> dict:
    """Versión en texto plano del CV editado, para formularios que piden pegarlo."""
    cv = dict(pet.cv)
    base = cargar_base()
    cv["personal"] = base.get("personal", {})
    from cv_autopilot import traduccion
    cv, _ = traduccion.traducir_cv(cv, pet.idioma, base)
    return {"texto": traduccion.fragmentos(render.cv_a_texto(cv, pet.idioma), pet.idioma)}


# --------------------------------------------------------------------------- #
# API para automatizaciones: una sola llamada, síncrona, y descarga por referencia
# --------------------------------------------------------------------------- #
def _adaptar_y_render(pet: PeticionGenerar) -> dict:
    """Todo el ciclo: oferta -> CV fiel -> PDFs en disco. Devuelve el resumen."""
    base = cargar_base()
    texto = tailor.texto_oferta(pet.oferta.strip())
    if len(texto.strip()) < 80:
        raise HTTPException(
            400,
            "La oferta es demasiado corta. Pega el anuncio completo, "
            "una ruta a fichero o una URL accesible sin login.",
        )
    oferta = tailor.analizar_oferta(texto)
    cv, _ = tailor.adaptar(base, oferta)

    idioma = pet.idioma or oferta.get("idioma_oferta") or "es"
    ref = (f"{_dt.datetime.now():%Y%m%d-%H%M%S}-"
           f"{slug(oferta.get('empresa') or 'oferta')}-"
           f"{slug(oferta.get('puesto') or '')}")
    oferta_limpia = {k: v for k, v in oferta.items() if k != "texto"}

    if not pet.carta:
        cv = dict(cv)
        cv.pop("carta", None)

    try:
        (OFERTAS / f"{ref}.txt").write_text(texto, encoding="utf-8")
    except OSError:
        pass
    rutas = render.render(cv, oferta, SALIDAS / ref, pet.plantilla, idioma,
                          cargar_base())
    try:
        (SALIDAS / f"{ref}.json").write_text(
            json.dumps({"oferta": oferta_limpia, "cv": cv,
                        **({"etiqueta": pet.etiqueta.strip()[:40]} if pet.etiqueta.strip() else {})},
                       ensure_ascii=False, indent=1),
            encoding="utf-8")
    except OSError:
        pass

    return {
        "ref": ref,
        "idioma": idioma,
        "oferta": oferta_limpia,
        "cv": cv,
        "notas_para_candidato": cv.get("notas_para_candidato") or [],
        "palabras_clave_ats": cv.get("palabras_clave_ats") or [],
        "pdf_cv": f"/api/pdf/{ref}?tipo=cv" if "cv_pdf" in rutas else None,
        "pdf_carta": f"/api/pdf/{ref}?tipo=carta" if "carta_pdf" in rutas else None,
        "texto_plano": render.cv_a_texto(cv, idioma),
        "ficheros": {k: str(v) for k, v in rutas.items()},
    }


@app.post("/api/generar", summary="Adaptar una oferta y generar los PDF (síncrono)")
def api_generar(pet: PeticionGenerar) -> dict:
    """Pensado para scripts y agentes: **una sola llamada**.

    Le pasas el texto (o la URL) de la oferta y te devuelve el CV adaptado en
    JSON más las URL de descarga de los PDF. Tarda entre 1 y 3 minutos porque
    encadena varias llamadas al modelo: usa un timeout de cliente generoso.
    """
    try:
        return _adaptar_y_render(pet)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        raise HTTPException(500, str(e)) from e


@app.get("/api/pdf/{ref}", summary="Descargar un PDF ya generado")
def api_pdf_ref(ref: str, tipo: str = "cv"):
    """`tipo` = `cv` o `carta`. La `ref` te la devuelve `/api/generar`."""
    if tipo not in ("cv", "carta"):
        raise HTTPException(400, "tipo debe ser 'cv' o 'carta'")
    if "/" in ref or ".." in ref:
        raise HTTPException(400, "referencia no válida")
    destino = SALIDAS / f"{ref}-{tipo}.pdf"
    if not destino.exists():
        raise HTTPException(404, f"No existe {destino.name}. ¿Seguro que esa ref existe?")
    nombre = (cargar_base().get("personal") or {}).get("nombre", "CV")
    # inline: que se abra en el visor de PDF del navegador, no que fuerce descarga.
    return FileResponse(destino, media_type="application/pdf",
                        filename=f"{nombre} - {ref}-{tipo}.pdf",
                        content_disposition_type="inline")


@app.get("/api/oferta-texto/{ref}", summary="Texto original de la oferta")
def api_oferta_texto(ref: str):
    if "/" in ref or ".." in ref:
        raise HTTPException(400, "referencia no válida")
    destino = OFERTAS / f"{ref}.txt"
    if not destino.exists():
        raise HTTPException(404, f"No existe el texto de la oferta para {ref}")
    return FileResponse(destino, media_type="text/plain; charset=utf-8",
                        content_disposition_type="inline")


@app.get("/api/candidaturas", summary="Listar las candidaturas generadas")
def api_candidaturas(limite: int = 30) -> dict:
    """Las últimas refs disponibles, con empresa/puesto y qué PDF tiene cada una."""
    refs = sorted((p.stem for p in SALIDAS.glob("*.json")), reverse=True)[:limite]
    salida = []
    for r in refs:
        oferta, etiqueta = {}, ""
        try:
            d = json.loads((SALIDAS / f"{r}.json").read_text(encoding="utf-8"))
            oferta = d.get("oferta") or {}
            etiqueta = str(d.get("etiqueta") or "")
        except Exception:  # noqa: BLE001
            pass
        salida.append({
            "ref": r,
            "empresa": oferta.get("empresa") or "",
            "puesto": oferta.get("puesto") or "",
            "etiqueta": etiqueta,
            "pdf_cv": (SALIDAS / f"{r}-cv.pdf").exists(),
            "pdf_carta": (SALIDAS / f"{r}-carta.pdf").exists(),
            "oferta_texto": (OFERTAS / f"{r}.txt").exists(),
        })
    return {"candidaturas": salida}
