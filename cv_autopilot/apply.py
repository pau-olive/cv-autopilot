"""Cola de candidaturas (SQLite) y envío por los distintos canales.

Canales:
  * email  -> implementado con el CLI `gog` (Gmail desde la terminal, con adjuntos).
              La cuenta se configura con CV_EMAIL_CUENTA.
  * portal -> stub documentado: requiere navegador con sesión iniciada. Deja una
              tarea JSON para un agente de navegador (ver submit_portal).
"""
from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import subprocess
from pathlib import Path

from .config import CUENTA_EMAIL, DB, GOG, log, notificar

ESTADOS = (
    "borrador",     # generada, sin enviar
    "enviada",
    "respondida",
    "entrevista",
    "rechazada",
    "oferta",
    "cerrada",
)

ESQUEMA = """
CREATE TABLE IF NOT EXISTS candidaturas (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  creada         TEXT NOT NULL,
  actualizada    TEXT NOT NULL,
  empresa        TEXT NOT NULL,
  puesto         TEXT NOT NULL,
  url            TEXT,
  fuente         TEXT,
  email_contacto TEXT,
  estado         TEXT NOT NULL DEFAULT 'borrador',
  canal          TEXT,
  cv_pdf         TEXT,
  carta_pdf      TEXT,
  cv_txt         TEXT,
  oferta_txt     TEXT,
  datos_json     TEXT,
  gmail_thread_id TEXT,
  gmail_msg_id   TEXT,
  notas          TEXT
);
CREATE TABLE IF NOT EXISTS eventos (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  candidatura_id INTEGER NOT NULL REFERENCES candidaturas(id),
  fecha          TEXT NOT NULL,
  tipo           TEXT NOT NULL,
  detalle        TEXT
);
CREATE INDEX IF NOT EXISTS idx_cand_estado  ON candidaturas(estado);
CREATE INDEX IF NOT EXISTS idx_cand_empresa ON candidaturas(empresa);
CREATE INDEX IF NOT EXISTS idx_ev_cand      ON eventos(candidatura_id);
"""


def ahora() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def conectar(ruta: Path = DB) -> sqlite3.Connection:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(ruta))
    con.row_factory = sqlite3.Row
    con.executescript(ESQUEMA)
    return con


# --------------------------------------------------------------------------- #
# CRUD
# --------------------------------------------------------------------------- #
def crear(empresa: str, puesto: str, *, url: str = "", fuente: str = "",
          email_contacto: str = "", ficheros: dict | None = None,
          oferta_txt: str = "", datos: dict | None = None,
          notas: str = "") -> int:
    ficheros = ficheros or {}
    with conectar() as con:
        cur = con.execute(
            """INSERT INTO candidaturas
               (creada, actualizada, empresa, puesto, url, fuente, email_contacto,
                estado, cv_pdf, carta_pdf, cv_txt, oferta_txt, datos_json, notas)
               VALUES (?,?,?,?,?,?,?, 'borrador', ?,?,?,?,?,?)""",
            (ahora(), ahora(), empresa or "(sin empresa)", puesto or "(sin puesto)",
             url, fuente, email_contacto,
             str(ficheros.get("cv_pdf", "")), str(ficheros.get("carta_pdf", "")),
             str(ficheros.get("cv_txt", "")), oferta_txt,
             json.dumps(datos or {}, ensure_ascii=False), notas),
        )
        cid = int(cur.lastrowid)
        con.execute(
            "INSERT INTO eventos (candidatura_id, fecha, tipo, detalle) VALUES (?,?,?,?)",
            (cid, ahora(), "creada", f"{puesto} @ {empresa}"),
        )
    return cid


def evento(cid: int, tipo: str, detalle: str = "") -> None:
    with conectar() as con:
        con.execute(
            "INSERT INTO eventos (candidatura_id, fecha, tipo, detalle) VALUES (?,?,?,?)",
            (cid, ahora(), tipo, detalle),
        )
        con.execute("UPDATE candidaturas SET actualizada=? WHERE id=?", (ahora(), cid))


def actualizar(cid: int, **campos) -> None:
    permitidos = {
        "empresa", "puesto", "url", "fuente", "email_contacto", "estado", "canal",
        "cv_pdf", "carta_pdf", "cv_txt", "oferta_txt", "datos_json",
        "gmail_thread_id", "gmail_msg_id", "notas",
    }
    campos = {k: v for k, v in campos.items() if k in permitidos}
    if not campos:
        return
    if campos.get("estado") and campos["estado"] not in ESTADOS:
        raise ValueError(f"Estado inválido: {campos['estado']}. Válidos: {ESTADOS}")
    sets = ", ".join(f"{k}=?" for k in campos)
    with conectar() as con:
        con.execute(
            f"UPDATE candidaturas SET {sets}, actualizada=? WHERE id=?",
            (*campos.values(), ahora(), cid),
        )


def obtener(cid: int) -> dict | None:
    with conectar() as con:
        r = con.execute("SELECT * FROM candidaturas WHERE id=?", (cid,)).fetchone()
    return dict(r) if r else None


def listar(estado: str | None = None, limite: int = 50) -> list[dict]:
    q = "SELECT * FROM candidaturas"
    args: tuple = ()
    if estado:
        q += " WHERE estado=?"
        args = (estado,)
    q += " ORDER BY id DESC LIMIT ?"
    with conectar() as con:
        return [dict(r) for r in con.execute(q, (*args, limite)).fetchall()]


def eventos(cid: int) -> list[dict]:
    with conectar() as con:
        return [dict(r) for r in con.execute(
            "SELECT * FROM eventos WHERE candidatura_id=? ORDER BY id", (cid,)
        ).fetchall()]


def resumen() -> dict[str, int]:
    with conectar() as con:
        return {r["estado"]: r["n"] for r in con.execute(
            "SELECT estado, COUNT(*) n FROM candidaturas GROUP BY estado"
        ).fetchall()}


# --------------------------------------------------------------------------- #
# Canal: email (vía gog)
# --------------------------------------------------------------------------- #
def _gog(args: list[str], cuenta: str = CUENTA_EMAIL, timeout: int = 120) -> str:
    if not cuenta:
        raise RuntimeError("No hay cuenta de correo configurada: define CV_EMAIL_CUENTA "
                           "(y CV_GOG_BIN si gog no está en el PATH).")
    cmd = [GOG, *args, "-a", cuenta]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(
            f"gog falló ({' '.join(args[:3])}): {(r.stderr or r.stdout).strip()[:400]}"
        )
    return r.stdout


def submit_email(cid: int, *, destinatario: str = "", asunto: str = "",
                 cuerpo: str = "", cuenta: str = CUENTA_EMAIL,
                 enviar: bool = False, borrador: bool = True) -> dict:
    """Manda (o deja en borradores) la candidatura por correo con CV y carta adjuntos.

    Por seguridad `enviar=False` por defecto: se crea un BORRADOR en Gmail y se
    avisa al usuario. Solo con enviar=True sale de verdad el correo.
    """
    c = obtener(cid)
    if not c:
        raise ValueError(f"No existe la candidatura {cid}")
    destinatario = destinatario or c["email_contacto"]
    if not destinatario:
        raise ValueError(
            f"La candidatura {cid} no tiene email de contacto. "
            "Pásalo con --to o guárdalo con `cv apply --set-email`."
        )

    asunto = asunto or f"Candidatura: {c['puesto']}"
    if not cuerpo:
        datos = json.loads(c["datos_json"] or "{}")
        carta = (datos.get("cv") or {}).get("carta") or {}
        cuerpo = "\n\n".join(x for x in (
            carta.get("saludo", ""), carta.get("cuerpo", ""),
            carta.get("despedida", ""),
            (datos.get("cv") or {}).get("personal", {}).get("nombre", ""),
        ) if x) or (
            f"Buenos días,\n\nAdjunto mi CV para la posición de {c['puesto']}.\n\n"
            "Quedo a su disposición.\n\nUn cordial saludo."
        )

    adjuntos: list[str] = []
    for clave in ("cv_pdf", "carta_pdf"):
        ruta = c.get(clave)
        if ruta and Path(ruta).exists():
            adjuntos.append(f"--attach={ruta}")
        elif ruta:
            log(f"aviso: no existe el adjunto {ruta}")

    sub = "send" if enviar else ("drafts create" if borrador else "send")
    args = ["gmail", *sub.split(), "--to", destinatario,
            "--subject", asunto, "--body", cuerpo, *adjuntos]
    salida = _gog(args, cuenta=cuenta)

    if enviar:
        actualizar(cid, estado="enviada", canal="email", email_contacto=destinatario)
        evento(cid, "enviada_email", f"a {destinatario}")
        notificar(
            f"Candidatura enviada\n{c['puesto']} @ {c['empresa']}\n"
            f"Para: {destinatario}"
        )
    else:
        evento(cid, "borrador_email", f"borrador para {destinatario}")
        notificar(
            f"Borrador de candidatura listo\n{c['puesto']} @ {c['empresa']}\n"
            f"Destinatario: {destinatario}\nRevísalo en Gmail y envíalo."
        )
    return {"enviado": enviar, "destinatario": destinatario, "salida": salida.strip()}


# --------------------------------------------------------------------------- #
# Canal: portales web (stub para un agente de navegador)
# --------------------------------------------------------------------------- #
PORTALES = {
    "linkedin": {"login": True, "js": True,
                 "nota": "Easy Apply requiere sesión iniciada y pasos dinámicos."},
    "infojobs": {"login": True, "js": True,
                 "nota": "Formulario con preguntas de criba variables por oferta."},
    "indeed": {"login": True, "js": True,
               "nota": "Muchas ofertas redirigen al ATS del cliente (Workday, Greenhouse...)."},
    "workday": {"login": True, "js": True,
                "nota": "Requiere crear cuenta por empresa; formulario largo."},
    "greenhouse": {"login": False, "js": True,
                   "nota": "Formulario público; el más automatizable de todos."},
}


def submit_portal(cid: int, portal: str, **kwargs) -> dict:
    """STUB DOCUMENTADO — envío por portal web.

    No se implementa aquí porque todos estos portales necesitan un navegador real
    con la sesión del candidato iniciada (login, captchas, campos dinámicos). El
    plan es delegarlo en un agente que conduzca un navegador de escritorio:

      1. El agente recibe la tarea JSON que se deja junto al PDF, con:
           - la URL de la oferta,
           - la ruta del CV y la carta ya generados,
           - los datos del formulario en `datos_formulario` (nombre, email,
             teléfono, respuestas a preguntas de criba),
         y conduce el navegador hasta enviar el formulario.
      2. Al terminar, el agente llama de vuelta a:
           bin/cv apply --id <cid> --estado enviada --canal portal
         para cerrar el círculo en la base de datos.

    Mientras tanto, `bin/cv apply --id N --manual` deja la candidatura
    marcada como enviada a mano.
    """
    c = obtener(cid)
    if not c:
        raise ValueError(f"No existe la candidatura {cid}")
    info = PORTALES.get(portal.lower(), {"nota": "portal no catalogado"})
    tarea = {
        "accion": "cv_autopilot.submit_portal",
        "candidatura_id": cid,
        "portal": portal,
        "url": c["url"],
        "empresa": c["empresa"],
        "puesto": c["puesto"],
        "cv_pdf": c["cv_pdf"],
        "carta_pdf": c["carta_pdf"],
        "datos_formulario": kwargs,
        "requiere_navegador": True,
        "nota_portal": info.get("nota"),
    }
    if c["cv_pdf"]:
        (Path(c["cv_pdf"]).parent / f"tarea-portal-{cid}.json").write_text(
            json.dumps(tarea, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    notificar(
        f"Candidatura pendiente de portal\n{c['puesto']} @ {c['empresa']}\n"
        f"Portal: {portal}\nHay que enviarla desde el navegador."
    )
    evento(cid, "pendiente_portal", portal)
    raise NotImplementedError(
        f"El envío por {portal} necesita navegador. Tarea preparada para un agente de navegador "
        f"(ver docstring de submit_portal). Candidatura {cid} marcada como pendiente."
    )


def submit_manual(cid: int, nota: str = "") -> dict:
    """El candidato la ha enviado a mano: solo se registra."""
    actualizar(cid, estado="enviada", canal="manual")
    evento(cid, "enviada_manual", nota)
    return {"enviado": True, "canal": "manual"}
