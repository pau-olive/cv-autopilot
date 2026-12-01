"""CLI unificado de cv-autopilot. Punto de entrada: bin/cv"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import shutil
import subprocess
import sys
from pathlib import Path

from . import apply as ap
from . import parse, render, tailor
from .config import CV_BASE, OFERTAS, SALIDAS, log, notificar, slug


# --------------------------------------------------------------------------- #
# import
# --------------------------------------------------------------------------- #
def cmd_import(a) -> int:
    if a.plantilla:
        if CV_BASE.exists() and not a.force:
            print(f"Ya existe {CV_BASE}. Usa --force para sobrescribirlo.")
            return 1
        parse.guardar(parse.plantilla_vacia())
        print(f"Plantilla creada en {CV_BASE}. Rellena los TODO y guarda.")
        return 0

    if CV_BASE.exists() and not a.force:
        print(f"Ya existe {CV_BASE}. Usa --force para regenerarlo desde el PDF/DOCX.")
        return 1
    try:
        datos = parse.importar(Path(a.fichero) if a.fichero else None)
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    parse.guardar(datos)
    print(f"CV base escrito en {CV_BASE}")
    print(f"  experiencias : {len(datos.get('experiencia') or [])}")
    print(f"  formación    : {len(datos.get('formacion') or [])}")
    print(f"  certificados : {len(datos.get('certificaciones') or [])}")
    print("\nREVÍSALO A MANO antes de generar candidaturas: es la única fuente de "
          "datos que la IA puede usar.")
    return 0


# --------------------------------------------------------------------------- #
# tailor
# --------------------------------------------------------------------------- #
def cmd_tailor(a) -> int:
    try:
        base = parse.cargar()
    except (FileNotFoundError, RuntimeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    entrada = a.oferta
    if entrada == "-":
        entrada = sys.stdin.read()
    try:
        texto = tailor.texto_oferta(entrada)
    except RuntimeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    log("analizando la oferta")
    oferta = tailor.analizar_oferta(texto)
    if a.empresa:
        oferta["empresa"] = a.empresa
    if a.puesto:
        oferta["puesto"] = a.puesto
    if a.url:
        oferta["url"] = a.url
    elif entrada.strip().lower().startswith("http"):
        oferta["url"] = entrada.strip()
    print(f"Oferta: {oferta.get('puesto','?')} @ {oferta.get('empresa','?')} "
          f"({oferta.get('ubicacion','?')}, {oferta.get('modalidad','?')})")

    if a.idioma:  # 8/11: --idioma solo cambiaba etiquetas; ahora también la redacción
        oferta["idioma_oferta"] = a.idioma[:2].lower()
        oferta.pop("idioma_original", None)
    try:
        cv, _ = tailor.adaptar(base, oferta, intentos=a.intentos)
    except RuntimeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        notificar(f"cv-autopilot no pudo generar el CV para "
                  f"{oferta.get('puesto','?')} @ {oferta.get('empresa','?')}")
        return 1

    marca = _dt.datetime.now().strftime("%Y%m%d-%H%M")
    nombre = f"{marca}-{slug(oferta.get('empresa','empresa'))}-{slug(oferta.get('puesto','puesto'), 30)}"
    destino = SALIDAS / nombre

    ruta_oferta = OFERTAS / f"{nombre}.txt"
    ruta_oferta.write_text(texto, encoding="utf-8")

    idioma = a.idioma or oferta.get("idioma_oferta") or "es"
    ficheros = render.render(cv, oferta, destino, plantilla=a.plantilla, idioma=idioma)

    datos = {"cv": cv, "oferta": {k: v for k, v in oferta.items() if k != "texto"},
             "plantilla": a.plantilla, "idioma": idioma}
    (SALIDAS / f"{nombre}.json").write_text(
        json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")

    cid = None
    if not a.no_registrar:
        cid = ap.crear(
            oferta.get("empresa", ""), oferta.get("puesto", ""),
            url=oferta.get("url", ""), fuente=a.fuente,
            email_contacto=a.email or oferta.get("email_contacto", ""),
            ficheros={k: str(v) for k, v in ficheros.items()},
            oferta_txt=str(ruta_oferta), datos=datos,
        )

    print("\nGenerado:")
    for k, v in ficheros.items():
        print(f"  {k:10s} {v}")
    print(f"  json       {SALIDAS / (nombre + '.json')}")
    if cid:
        print(f"\nCandidatura #{cid} registrada (estado: borrador).")
    notas = cv.get("notas_para_candidato") or []
    if notas:
        print("\nHuecos detectados frente a la oferta:")
        for n in notas:
            print(f"  - {n}")
    notificar(
        f"CV adaptado listo\n{oferta.get('puesto','?')} @ "
        f"{oferta.get('empresa','?')}"
        + (f"\nCandidatura #{cid}" if cid else "")
        + f"\n{ficheros['cv_pdf'].name}"
    )
    return 0


# --------------------------------------------------------------------------- #
# render
# --------------------------------------------------------------------------- #
def cmd_render(a) -> int:
    if a.json:
        datos = json.loads(Path(a.json).read_text(encoding="utf-8"))
        nombre = Path(a.json).stem
    elif a.id:
        c = ap.obtener(a.id)
        if not c:
            print(f"No existe la candidatura {a.id}", file=sys.stderr)
            return 1
        datos = json.loads(c["datos_json"] or "{}")
        nombre = Path(c["cv_pdf"]).name.replace("-cv.pdf", "") if c["cv_pdf"] \
            else f"cand-{a.id}"
    else:
        print("Indica --id N o --json fichero.json", file=sys.stderr)
        return 1

    cv = datos.get("cv") or datos
    oferta = datos.get("oferta") or {}
    idioma = a.idioma or datos.get("idioma") or "es"
    plantilla = a.plantilla or datos.get("plantilla") or "clasico"
    ficheros = render.render(cv, oferta, SALIDAS / nombre,
                             plantilla=plantilla, idioma=idioma)
    if a.id:
        ap.actualizar(a.id, **{k: str(v) for k, v in ficheros.items()
                               if k in ("cv_pdf", "carta_pdf", "cv_txt")})
    for k, v in ficheros.items():
        print(f"  {k:10s} {v}")
    return 0


# --------------------------------------------------------------------------- #
# verify
# --------------------------------------------------------------------------- #
def _pdf_tiene_texto(ruta: Path) -> tuple[bool, str]:
    """Comprueba que el PDF existe y, si hay pdftotext, que contiene texto real."""
    if not ruta.exists():
        return False, "no existe"
    if ruta.stat().st_size < 800:
        return False, f"demasiado pequeño ({ruta.stat().st_size} bytes)"
    pdftotext = shutil.which("pdftotext")
    if not pdftotext:
        return True, f"existe ({ruta.stat().st_size} bytes; pdftotext no instalado)"
    try:
        r = subprocess.run([pdftotext, str(ruta), "-"], capture_output=True,
                           text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"pdftotext falló: {e}"
    texto = " ".join((r.stdout or "").split())
    if r.returncode != 0:
        return False, (r.stderr or "pdftotext devolvió error").strip()[:200]
    if len(texto) < 120:
        return False, "el PDF existe pero casi no tiene texto seleccionable"
    return True, f"texto OK ({ruta.stat().st_size} bytes, {len(texto)} caracteres)"


def cmd_verify(a) -> int:
    """Audita una candidatura generada: verdad frente al base y ficheros en disco."""
    try:
        base = parse.cargar()
    except (FileNotFoundError, RuntimeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    if a.json:
        ruta_json = Path(a.json)
        if not ruta_json.exists():
            print(f"ERROR: no existe {ruta_json}", file=sys.stderr)
            return 1
        datos = json.loads(ruta_json.read_text(encoding="utf-8"))
        ref = ruta_json.stem
    elif a.id:
        c = ap.obtener(a.id)
        if not c:
            print(f"ERROR: no existe la candidatura {a.id}", file=sys.stderr)
            return 1
        datos = json.loads(c["datos_json"] or "{}")
        ref = Path(c["cv_pdf"]).name.replace("-cv.pdf", "") if c["cv_pdf"] else ""
        ruta_json = SALIDAS / f"{ref}.json" if ref else Path("")
    else:
        print("Indica --json fichero.json o --id N", file=sys.stderr)
        return 1

    cv = datos.get("cv") or datos
    v = tailor.validar(base, cv)
    errores: list[str] = []
    if not v.ok:
        errores.extend(v.errores)

    print("Verificación de cv-autopilot")
    print(f"  origen JSON    : {ruta_json if str(ruta_json) else '(BD)'}")
    print(f"  antiinvenciones: {'OK' if v.ok else 'ERROR'}")

    rutas = {
        "cv_pdf": SALIDAS / f"{ref}-cv.pdf",
        "cv_txt": SALIDAS / f"{ref}-cv.txt",
    }
    if (cv.get("carta") or {}).get("cuerpo"):
        rutas["carta_pdf"] = SALIDAS / f"{ref}-carta.pdf"

    for nombre, ruta in rutas.items():
        if nombre.endswith("_pdf"):
            ok, detalle = _pdf_tiene_texto(ruta)
        else:
            ok = ruta.exists() and ruta.stat().st_size > 300
            detalle = (f"texto OK ({ruta.stat().st_size} bytes)"
                       if ok else "no existe o está vacío")
        print(f"  {nombre:12s}: {'OK' if ok else 'ERROR'} - {ruta} ({detalle})")
        if not ok:
            errores.append(f"{nombre}: {detalle}")

    if errores:
        print("\nProblemas:")
        for e in errores[:20]:
            print(f"  - {e}")
        return 1

    notas = cv.get("notas_para_candidato") or []
    if notas:
        print("\nHuecos honestos frente a la oferta:")
        for n in notas:
            print(f"  - {n}")
    print("\nOK: la candidatura está generada y validada contra el CV base.")
    return 0


# --------------------------------------------------------------------------- #
# apply
# --------------------------------------------------------------------------- #
def cmd_apply(a) -> int:
    c = ap.obtener(a.id)
    if not c:
        print(f"No existe la candidatura {a.id}", file=sys.stderr)
        return 1

    if a.set_email:
        ap.actualizar(a.id, email_contacto=a.set_email)
        print(f"Email de contacto de #{a.id}: {a.set_email}")
        return 0
    if a.estado:
        ap.actualizar(a.id, estado=a.estado, canal=a.canal or c["canal"])
        ap.evento(a.id, "estado_manual", a.estado)
        print(f"Candidatura #{a.id} -> {a.estado}")
        return 0
    if a.manual:
        ap.submit_manual(a.id, a.nota or "")
        print(f"Candidatura #{a.id} marcada como enviada a mano.")
        return 0
    if a.portal:
        try:
            ap.submit_portal(a.id, a.portal)
        except NotImplementedError as e:
            print(str(e))
            return 2
        return 0

    # Canal email (por defecto): borrador salvo --send
    try:
        r = ap.submit_email(a.id, destinatario=a.to or "", asunto=a.asunto or "",
                            cuenta=a.cuenta, enviar=a.send)
    except (ValueError, RuntimeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    if r["enviado"]:
        print(f"Enviada a {r['destinatario']}.")
    else:
        print(f"Borrador creado en Gmail para {r['destinatario']}. "
              "Revísalo y envíalo (o repite con --send).")
    return 0


# --------------------------------------------------------------------------- #
# inbox
# --------------------------------------------------------------------------- #
def cmd_inbox(a) -> int:
    from . import inbox

    base = None
    try:
        base = parse.cargar()
    except (FileNotFoundError, RuntimeError):
        log("sin cv_base.yaml: se clasificará igualmente, sin datos de contexto")

    if a.auto_send:
        print("AVISO: --auto-send activo: las respuestas se ENVIARÁN sin revisión.")
    procesados = inbox.revisar(dias=a.dias, cuenta=a.cuenta, maximo=a.max,
                               auto_send=a.auto_send, cv_base=base,
                               dry_run=a.dry_run)
    if not procesados:
        print("Nada nuevo relacionado con candidaturas.")
        return 0
    for p in procesados:
        print(f"  [{p.get('categoria','?'):14s}] {str(p.get('asunto',''))[:60]:60s} "
              f"cand={p.get('candidatura')} accion={p.get('accion')}")
    return 0


# --------------------------------------------------------------------------- #
# status / list
# --------------------------------------------------------------------------- #
def cmd_status(a) -> int:
    print("cv-autopilot\n")
    print(f"  CV base        : {CV_BASE if CV_BASE.exists() else 'NO IMPORTADO'}")
    if CV_BASE.exists():
        try:
            b = parse.cargar()
            print(f"                   {b.get('personal',{}).get('nombre','?')} — "
                  f"{len(b.get('experiencia') or [])} exp, "
                  f"{len(b.get('formacion') or [])} form, "
                  f"{len(b.get('certificaciones') or [])} cert")
        except (RuntimeError, OSError) as e:
            print(f"                   ERROR al leer: {e}")
    try:
        motor, binario = render.motor_disponible()
        print(f"  Motor PDF      : {motor} ({binario})")
    except RuntimeError as e:
        print(f"  Motor PDF      : NINGUNO — {e}")

    import shutil
    from . import ai
    from .config import GOG, NOTIFY_CMD
    print(f"  Correo (gog)   : {'OK' if shutil.which(GOG) or Path(GOG).exists() else 'NO'}"
          f"  cuenta={a.cuenta or '(sin configurar)'}")
    print(f"  Avisos         : {NOTIFY_CMD or '(desactivados: CV_NOTIFY_CMD vacío)'}")
    print(f"  Motor de IA    : {ai.descripcion()}")

    r = ap.resumen()
    print("\n--- Candidaturas ---")
    if not r:
        print("  (ninguna todavía)")
    for estado in ap.ESTADOS:
        if r.get(estado):
            print(f"  {estado:12s} {r[estado]}")
    return 0


def cmd_list(a) -> int:
    filas = ap.listar(estado=a.estado, limite=a.limite)
    if not filas:
        print("Sin candidaturas.")
        return 0
    print(f"{'ID':>3}  {'FECHA':10}  {'ESTADO':11}  {'EMPRESA':22}  PUESTO")
    for c in filas:
        print(f"{c['id']:>3}  {c['creada'][:10]}  {c['estado']:11}  "
              f"{(c['empresa'] or '')[:22]:22}  {(c['puesto'] or '')[:40]}")
    if a.id:
        c = ap.obtener(a.id)
        if c:
            print(f"\n--- Candidatura #{a.id} ---")
            for k in ("empresa", "puesto", "url", "estado", "canal",
                      "email_contacto", "cv_pdf", "carta_pdf", "oferta_txt"):
                if c.get(k):
                    print(f"  {k:14s} {c[k]}")
            print("  eventos:")
            for e in ap.eventos(a.id):
                print(f"    {e['fecha'][:16]}  {e['tipo']:20s} {e['detalle'] or ''}")
    return 0


# --------------------------------------------------------------------------- #
def construir_parser() -> argparse.ArgumentParser:
    from .config import CUENTA_EMAIL

    p = argparse.ArgumentParser(
        prog="cv", description="cv-autopilot: CVs y cartas a medida, sin inventar nada.")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("import", help="importar el CV base desde PDF/DOCX a YAML")
    s.add_argument("fichero", nargs="?", help="ruta al CV (por defecto, el más reciente de data/origen)")
    s.add_argument("--plantilla", action="store_true", help="crear un cv_base.yaml vacío con TODOs")
    s.add_argument("--force", action="store_true", help="sobrescribir el cv_base.yaml existente")
    s.set_defaults(func=cmd_import)

    s = sub.add_parser("tailor", help="generar CV + carta para una oferta")
    s.add_argument("oferta", help="texto de la oferta, ruta a un fichero, URL, o '-' para stdin")
    s.add_argument("--plantilla", default="clasico", choices=list(render.PLANTILLAS_CV))
    s.add_argument("--idioma", help="es|ca|en (por defecto, el de la oferta)")
    s.add_argument("--empresa", help="forzar el nombre de la empresa")
    s.add_argument("--puesto", help="forzar el nombre del puesto")
    s.add_argument("--url", help="URL de la oferta")
    s.add_argument("--email", help="email de contacto para enviar la candidatura")
    s.add_argument("--fuente", default="", help="portal de origen (linkedin, infojobs...)")
    s.add_argument("--intentos", type=int, default=tailor.MAX_INTENTOS,
                   help="reintentos ante alucinaciones")
    s.add_argument("--no-registrar", action="store_true", help="no guardar en la BD")
    s.set_defaults(func=cmd_tailor)

    s = sub.add_parser("render", help="volver a generar los PDF de una candidatura")
    s.add_argument("--id", type=int)
    s.add_argument("--json", help="fichero .json generado por tailor")
    s.add_argument("--plantilla", choices=list(render.PLANTILLAS_CV))
    s.add_argument("--idioma")
    s.set_defaults(func=cmd_render)

    s = sub.add_parser("verify", help="verificar una candidatura generada contra el CV base")
    s.add_argument("--json", help="fichero .json generado por tailor")
    s.add_argument("--id", type=int, help="id de candidatura en la base de datos")
    s.set_defaults(func=cmd_verify)

    s = sub.add_parser("apply", help="enviar/registrar una candidatura")
    s.add_argument("--id", type=int, required=True)
    s.add_argument("--to", help="destinatario del correo")
    s.add_argument("--asunto")
    s.add_argument("--send", action="store_true",
                   help="ENVIAR de verdad (sin esto solo se crea un borrador en Gmail)")
    s.add_argument("--manual", action="store_true", help="marcar como enviada a mano")
    s.add_argument("--portal", help="linkedin|infojobs|indeed|workday|greenhouse (stub)")
    s.add_argument("--estado", choices=list(ap.ESTADOS), help="cambiar el estado")
    s.add_argument("--canal", help="email|portal|manual")
    s.add_argument("--set-email", help="guardar el email de contacto")
    s.add_argument("--nota")
    s.add_argument("--cuenta", default=CUENTA_EMAIL)
    s.set_defaults(func=cmd_apply)

    s = sub.add_parser("inbox", help="revisar respuestas de reclutadores")
    s.add_argument("--dias", type=int, default=7)
    s.add_argument("--max", type=int, default=40)
    s.add_argument("--cuenta", default=CUENTA_EMAIL)
    s.add_argument("--dry-run", action="store_true",
                   help="solo listar qué correos se analizarían (sin IA ni borradores)")
    s.add_argument("--auto-send", action="store_true",
                   help="PELIGRO: enviar las respuestas sin revisión humana")
    s.set_defaults(func=cmd_inbox)

    s = sub.add_parser("status", help="estado del sistema")
    s.add_argument("--cuenta", default=CUENTA_EMAIL)
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("list", help="listar candidaturas")
    s.add_argument("--estado", choices=list(ap.ESTADOS))
    s.add_argument("--limite", type=int, default=30)
    s.add_argument("--id", type=int, help="detalle de una candidatura")
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("traducir-base", help="traducciones fijas del CV base a inglés y catalán")
    s.set_defaults(func=cmd_traducir_base)
    return p


def cmd_traducir_base(a) -> int:
    """8/11: genera/completa data/traducciones.yaml (en, ca) a partir del CV base."""
    import yaml
    from . import traduccion
    base = yaml.safe_load(CV_BASE.read_text(encoding="utf-8")) or {}
    textos = traduccion.textos_base(base)
    for idi in ("en", "ca"):
        d = traduccion.completar(textos, idi)
        falta = [t for t in textos if t not in d[idi]]
        print(f"{idi}: {len(textos) - len(falta)}/{len(textos)} traducidos"
              + (f"; FALTAN: {falta}" if falta else ""))
    print(f"Diccionario: {traduccion.DICC} (se puede corregir a mano)")
    return 0


def main(argv: list[str] | None = None) -> int:
    a = construir_parser().parse_args(argv)
    try:
        return a.func(a)
    except KeyboardInterrupt:
        print("\nCancelado.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
