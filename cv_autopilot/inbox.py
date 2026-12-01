"""Revisión del correo entrante: detecta respuestas de reclutadores, las clasifica
con IA, las asocia a candidaturas de la base de datos y prepara la respuesta.

POR DEFECTO NO ENVÍA NADA. Deja un borrador en Gmail y avisa con CV_NOTIFY_CMD.
Solo con --auto-send se manda la respuesta sin intervención humana.
"""
from __future__ import annotations

import json
import re
import subprocess

from . import ai, apply
from .config import CUENTA_EMAIL, GOG, log, notificar
from .tailor import norm

CATEGORIAS = (
    "rechazo", "entrevista", "peticion_info", "oferta",
    "acuse_recibo", "seguimiento", "spam", "no_relacionado",
)

# Cómo se traduce cada categoría a un estado de la candidatura.
NUEVO_ESTADO = {
    "rechazo": "rechazada",
    "entrevista": "entrevista",
    "oferta": "oferta",
    "peticion_info": "respondida",
    "acuse_recibo": "respondida",
    "seguimiento": "respondida",
}

PALABRAS_RECLUTAMIENTO = (
    "candidatura", "curriculum", "currículum", "cv", "vacante", "puesto",
    "entrevista", "proceso de selección", "seleccion", "rrhh", "recursos humanos",
    "oferta de empleo", "application", "interview", "recruit", "hiring", "position",
    "talent", "candidat",
)

TABLA_VISTOS = """
CREATE TABLE IF NOT EXISTS correos_vistos (
  msg_id         TEXT PRIMARY KEY,
  fecha          TEXT,
  remitente      TEXT,
  asunto         TEXT,
  categoria      TEXT,
  candidatura_id INTEGER,
  accion         TEXT
);
"""


def _init() -> None:
    with apply.conectar() as con:
        con.executescript(TABLA_VISTOS)


def _visto(msg_id: str) -> bool:
    with apply.conectar() as con:
        return con.execute(
            "SELECT 1 FROM correos_vistos WHERE msg_id=?", (msg_id,)
        ).fetchone() is not None


def _marcar(msg_id: str, **campos) -> None:
    with apply.conectar() as con:
        con.execute(
            """INSERT OR REPLACE INTO correos_vistos
               (msg_id, fecha, remitente, asunto, categoria, candidatura_id, accion)
               VALUES (?,?,?,?,?,?,?)""",
            (msg_id, apply.ahora(), campos.get("remitente", ""),
             campos.get("asunto", ""), campos.get("categoria", ""),
             campos.get("candidatura_id"), campos.get("accion", "")),
        )


# --------------------------------------------------------------------------- #
# Gmail vía gog
# --------------------------------------------------------------------------- #
def _gog_json(args: list[str], cuenta: str) -> dict | list:
    if not cuenta:
        raise RuntimeError("No hay cuenta de correo configurada: define CV_EMAIL_CUENTA.")
    r = subprocess.run([GOG, *args, "-a", cuenta, "-j"],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"gog falló: {(r.stderr or r.stdout).strip()[:400]}")
    return json.loads(r.stdout or "{}")


def buscar(dias: int = 7, cuenta: str = CUENTA_EMAIL, maximo: int = 40) -> list[dict]:
    q = f"newer_than:{dias}d -in:sent -in:chats -in:drafts"
    d = _gog_json(["gmail", "search", q, "--max", str(maximo)], cuenta)
    return d.get("threads", []) if isinstance(d, dict) else []


def leer(msg_id: str, cuenta: str = CUENTA_EMAIL) -> dict:
    d = _gog_json(["gmail", "get", msg_id, "--format", "full"], cuenta)
    if not isinstance(d, dict):
        return {}
    m = d.get("message") or {}
    return {
        "id": m.get("id", msg_id),
        "thread_id": m.get("threadId", ""),
        "cuerpo": d.get("body", "") or "",
        **(d.get("headers") or {}),
    }


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _dominio(direccion: str) -> str:
    m = _EMAIL.search(direccion or "")
    return m.group(0).split("@")[-1].lower() if m else ""


# --------------------------------------------------------------------------- #
# Emparejado con candidaturas
# --------------------------------------------------------------------------- #
GENERICOS = {"gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "icloud.com"}


def emparejar(msg: dict, candidaturas: list[dict]) -> dict | None:
    """Asocia un correo a una candidatura por dominio del remitente o por empresa."""
    remite = f"{msg.get('from','')}"
    dom = _dominio(remite)
    blob = norm(f"{msg.get('from','')} {msg.get('subject','')} {msg.get('cuerpo','')[:2500]}")

    if dom and dom not in GENERICOS:
        for c in candidaturas:
            d2 = _dominio(c.get("email_contacto") or "")
            if d2 and d2 == dom:
                return c
            raiz = dom.split(".")[0]
            if len(raiz) > 3 and raiz in norm(c["empresa"]).replace(" ", ""):
                return c

    for c in candidaturas:
        emp = norm(c["empresa"])
        if len(emp) > 3 and emp in blob:
            return c
    return None


def parece_reclutamiento(msg: dict) -> bool:
    blob = norm(f"{msg.get('subject','')} {msg.get('cuerpo','')[:1500]}")
    return any(norm(p) in blob for p in PALABRAS_RECLUTAMIENTO)


# --------------------------------------------------------------------------- #
# Clasificación + redacción
# --------------------------------------------------------------------------- #
SISTEMA_INBOX = """Eres el asistente de empleo de un candidato. Clasificas correos
recibidos durante procesos de selección y redactas su respuesta.

Reglas:
- No inventes disponibilidad, expectativas salariales, experiencia ni datos personales
  que no estén en el contexto que se te da. Si la respuesta los necesita, NO los inventes:
  ponlos en "requiere_datos_del_candidato" y deja un hueco marcado como [PENDIENTE: ...] en el texto.
- Tono profesional, cercano y breve. Nada de adulación ni de frases hechas largas.
- Responde en el mismo idioma del correo recibido.
- Si es spam, publicidad o no tiene que ver con una candidatura, categoría "spam" o
  "no_relacionado" y respuesta_sugerida vacía."""


def clasificar(msg: dict, candidatura: dict | None, cv_base: dict | None = None) -> dict:
    contexto = {
        "candidatura": {
            "empresa": candidatura["empresa"],
            "puesto": candidatura["puesto"],
            "estado": candidatura["estado"],
            "enviada": candidatura["creada"],
        } if candidatura else None,
        "datos_reales_del_candidato": {
            "nombre": (cv_base or {}).get("personal", {}).get("nombre", ""),
            "email": (cv_base or {}).get("personal", {}).get("email", ""),
            "telefono": (cv_base or {}).get("personal", {}).get("telefono", ""),
            "ubicacion": (cv_base or {}).get("personal", {}).get("ubicacion", ""),
            "formacion_actual": [f.get("titulo") for f in (cv_base or {}).get("formacion", [])][:2],
        } if cv_base else None,
    }
    prompt = (
        "Clasifica este correo y redacta la respuesta.\n\n"
        f"CONTEXTO:\n{json.dumps(contexto, ensure_ascii=False, indent=1)}\n\n"
        f"CORREO:\nDe: {msg.get('from','')}\nAsunto: {msg.get('subject','')}\n"
        f"Fecha: {msg.get('date','')}\n\n{str(msg.get('cuerpo',''))[:6000]}\n\n"
        "Devuelve este JSON:\n"
        '{"categoria":"' + "|".join(CATEGORIAS) + '",'
        '"confianza":0.0,"resumen":"1-2 frases",'
        '"urgencia":"alta|media|baja","fechas_propuestas":[],'
        '"accion_sugerida":"qué debería hacer el candidato",'
        '"requiere_datos_del_candidato":["datos que faltan para responder"],'
        '"respuesta_sugerida":{"asunto":"","cuerpo":""}}'
    )
    d = ai.preguntar_json(prompt, perfil="smart", system=SISTEMA_INBOX)
    if not isinstance(d, dict):
        raise RuntimeError("La clasificación no devolvió JSON de objeto")
    if d.get("categoria") not in CATEGORIAS:
        d["categoria"] = "no_relacionado"
    return d


# Categorías en las que la respuesta la valida SIEMPRE el candidato, aunque haya --auto-send:
# comprometen agenda, dinero o la imagen del candidato ante la empresa.
NUNCA_AUTOMATICO = ("entrevista", "oferta", "peticion_info")


def responder(msg: dict, analisis: dict, *, cuenta: str = CUENTA_EMAIL,
              auto_send: bool = False) -> dict:
    """Crea un borrador de respuesta (o la envía si auto_send=True y es seguro)."""
    resp = analisis.get("respuesta_sugerida") or {}
    cuerpo = (resp.get("cuerpo") or "").strip()
    if not cuerpo:
        return {"accion": "sin_respuesta"}

    # --- cortafuegos del auto-envío ---------------------------------------- #
    motivo = ""
    if auto_send:
        if analisis.get("requiere_datos_del_candidato"):
            motivo = ("la respuesta depende de datos que solo sabe el candidato: "
                      + ", ".join(analisis["requiere_datos_del_candidato"]))
        elif analisis.get("categoria") in NUNCA_AUTOMATICO:
            motivo = f"categoría '{analisis.get('categoria')}': la revisa siempre el candidato"
        elif "[PENDIENTE" in cuerpo.upper():
            motivo = "el borrador tiene huecos [PENDIENTE: ...] sin rellenar"
        elif float(analisis.get("confianza") or 0) < 0.6:
            motivo = f"confianza baja de la clasificación ({analisis.get('confianza')})"
        if motivo:
            log(f"auto-send cancelado: {motivo}")
            auto_send = False

    asunto = resp.get("asunto") or f"Re: {msg.get('subject','')}"
    destino = msg.get("from", "")
    sub = ["gmail", "send"] if auto_send else ["gmail", "drafts", "create"]
    args = [*sub, "--to", destino, "--subject", asunto, "--body", cuerpo,
            "--reply-to-message-id", msg["id"]]
    r = subprocess.run([GOG, *args, "-a", cuenta],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"gog no pudo {'enviar' if auto_send else 'crear el borrador'}: "
                           f"{(r.stderr or r.stdout).strip()[:400]}")
    return {"accion": "enviada" if auto_send else "borrador",
            "auto_send_cancelado": motivo, "salida": r.stdout.strip()}


# --------------------------------------------------------------------------- #
# Bucle principal
# --------------------------------------------------------------------------- #
ETIQUETA = {"rechazo": "[RECHAZO]", "entrevista": "[ENTREVISTA]", "peticion_info": "[INFO]",
            "oferta": "[OFERTA]", "acuse_recibo": "[ACUSE]", "seguimiento": "[SEGUIMIENTO]"}


def revisar(*, dias: int = 7, cuenta: str = CUENTA_EMAIL, maximo: int = 40,
            auto_send: bool = False, incluir_no_emparejados: bool = True,
            cv_base: dict | None = None, dry_run: bool = False) -> list[dict]:
    """Revisa el correo y devuelve la lista de correos procesados."""
    _init()
    candidaturas = [
        c for c in apply.listar(limite=300)
        if c["estado"] in ("enviada", "respondida", "entrevista", "oferta")
    ]
    log(f"{len(candidaturas)} candidatura(s) activas; buscando correos de {dias} días")

    procesados: list[dict] = []
    for hilo in buscar(dias=dias, cuenta=cuenta, maximo=maximo):
        mid = hilo.get("id")
        if not mid or _visto(mid):
            continue
        try:
            msg = leer(mid, cuenta)
        except (RuntimeError, json.JSONDecodeError) as e:
            log(f"no se pudo leer {mid}: {e}")
            continue

        cand = emparejar(msg, candidaturas)
        if cand is None and not (incluir_no_emparejados and parece_reclutamiento(msg)):
            _marcar(mid, remitente=msg.get("from", ""), asunto=msg.get("subject", ""),
                    categoria="ignorado", accion="no_relacionado")
            continue

        log(f"analizando: {msg.get('subject','(sin asunto)')[:70]}")
        if dry_run:
            procesados.append({"id": mid, "asunto": msg.get("subject"),
                               "candidatura": cand["id"] if cand else None,
                               "accion": "dry-run"})
            continue

        try:
            analisis = clasificar(msg, cand, cv_base)
        except RuntimeError as e:
            log(f"clasificación fallida: {e}")
            continue

        cat = analisis["categoria"]
        accion = {"accion": "ninguna"}
        if cat not in ("spam", "no_relacionado"):
            try:
                accion = responder(msg, analisis, cuenta=cuenta, auto_send=auto_send)
            except RuntimeError as e:
                log(f"no se pudo preparar la respuesta: {e}")
                accion = {"accion": "error", "detalle": str(e)}

            if cand and NUEVO_ESTADO.get(cat):
                apply.actualizar(cand["id"], estado=NUEVO_ESTADO[cat],
                                 gmail_thread_id=msg.get("thread_id", ""))
                apply.evento(cand["id"], f"correo_{cat}",
                             analisis.get("resumen", "")[:300])

            faltan = analisis.get("requiere_datos_del_candidato") or []
            notificar(
                f"{ETIQUETA.get(cat, '[CORREO]')} {cat.replace('_', ' ').title()}"
                + (f" — {cand['puesto']} @ {cand['empresa']}" if cand else "")
                + f"\nDe: {msg.get('from','')[:80]}\n"
                f"Asunto: {msg.get('subject','')[:90]}\n\n"
                f"{analisis.get('resumen','')[:400]}\n\n"
                f"Siguiente paso: {analisis.get('accion_sugerida','')[:300]}\n"
                + (f"\nFaltan datos: {', '.join(faltan)[:200]}" if faltan else "")
                + (f"\n\n{'RESPUESTA ENVIADA' if accion.get('accion') == 'enviada' else 'Borrador listo en Gmail para que lo revises'}"
                   if accion.get("accion") in ("enviada", "borrador") else "")
            )

        _marcar(mid, remitente=msg.get("from", ""), asunto=msg.get("subject", ""),
                categoria=cat, candidatura_id=cand["id"] if cand else None,
                accion=accion.get("accion", ""))
        procesados.append({"id": mid, "asunto": msg.get("subject"),
                           "de": msg.get("from"), "categoria": cat,
                           "candidatura": cand["id"] if cand else None,
                           **accion})
    return procesados
