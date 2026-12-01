#!/usr/bin/env python3
"""Autoprueba diaria de cv-autopilot (pensada para un timer de systemd o cron).

Hace lo mismo que haría el usuario, con una oferta de hoy, sin registrar nada:
  1. busca ofertas (fuentes públicas, o la de demo si no hay IA configurada);
  2. coge la mejor oferta local y genera CV + carta en castellano;
  3. pinta ese mismo CV en inglés y en catalán (sin carta);
  4. todo pasa por el control de calidad obligatorio de render.render();
  5. si hay CV_WEB_URL, comprueba que la web responde en /salud; y si hay
     CV_WEB_PUBLICA_URL, que desde fuera sigue pidiendo contraseña (401).
Si algo falla avisa con CV_NOTIFY_CMD; si vuelve a ir bien después de un
fallo, también avisa. Deja el resultado en data/autoprueba.json.
"""
import os
import datetime as dt
import json
import shutil
import sys
import traceback
import urllib.error
import urllib.request
from pathlib import Path

H = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(H))
import yaml  # noqa: E402

from cv_autopilot import ofertas as of, render, tailor  # noqa: E402
from cv_autopilot.config import CV_BASE, DATA, notificar  # noqa: E402

EST = DATA / "autoprueba.json"
OUT = DATA / "autoprueba"


def http(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "cv-autoprueba"}), timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:  # noqa: BLE001
        return 0


def main() -> int:
    fallos, notas = [], []
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)

    # 1. búsqueda real
    r = of.buscar(["soporte it", "sistemas"], of.UBIC_DEFECTO, maximo=60)
    con = of.db()  # que en el historial se vea que la hizo la autoprueba
    con.execute("UPDATE busquedas SET palabras = palabras || ' (autoprueba diaria)' WHERE id=?", (r["busqueda_id"],))
    con.commit()
    notas.append(f"búsqueda: {r['encontradas']} ofertas, {r['nuevas']} nuevas, descartadas {r.get('descartadas')}")
    if r["fallos"]:
        notas.append("fuentes con fallo: " + "; ".join(r["fallos"][:4]))
    fichas = [of.ficha(i, completa=True) for i in r["ids"]]
    locales = [o for o in fichas if o and o["fuente"] in ("tecnoempleo", "demo")
               and len(o.get("descripcion") or "") > 200]
    if not locales:
        fallos.append(f"ninguna fuente local ha devuelto ofertas de {of.UBIC_DEFECTO} con descripción")
    elegida = (locales or [o for o in fichas if o and len(o.get("descripcion") or "") > 200] or [None])[0]

    # 2-3. CV real en es (con carta) + en y ca (solo CV)
    if elegida:
        notas.append(f"oferta: {elegida['titulo']} - {elegida['empresa']} ({elegida['url']})")
        base = yaml.safe_load(CV_BASE.read_text(encoding="utf-8")) or {}
        texto = f"{elegida['titulo']}\nEmpresa: {elegida['empresa']}\nUbicación: {elegida['ubicacion']}\n\n{elegida['descripcion']}"
        try:
            oferta = tailor.analizar_oferta(texto)
            oferta["empresa"] = oferta.get("empresa") or elegida["empresa"]
            oferta["puesto"] = oferta.get("puesto") or elegida["titulo"]
            oferta["idioma_oferta"] = "es"
            cv, _ = tailor.adaptar(base, oferta)
            render.render(cv, oferta, OUT / "es", "canva", "es", base)
            sin_carta = {k: v for k, v in cv.items() if k != "carta"}
            for idi, pl in (("en", "canva"), ("ca", "canva"), ("en", "clasico")):
                try:
                    render.render(sin_carta, oferta, OUT / f"{idi}-{pl}", pl, idi, base)
                except Exception as e:  # noqa: BLE001
                    fallos.append(f"CV {idi}/{pl}: {str(e)[:400]}")
        except Exception as e:  # noqa: BLE001
            fallos.append(f"generar CV: {str(e)[:400]}")
            traceback.print_exc()

    # 5. web
    web = os.environ.get("CV_WEB_URL", "").rstrip("/")
    if web and http(f"{web}/salud") != 200:
        fallos.append(f"la web no responde en {web}/salud")
    publica = os.environ.get("CV_WEB_PUBLICA_URL", "").rstrip("/")
    if publica:
        pub = http(f"{publica}/ofertas")
        if pub != 401:
            fallos.append(f"la web pública devuelve {pub} sin contraseña (debería ser 401)")

    antes = {}
    if EST.exists():
        try:
            antes = json.loads(EST.read_text())
        except ValueError:
            pass
    ok = not fallos
    EST.write_text(json.dumps({"fecha": dt.datetime.now().isoformat(timespec="seconds"), "ok": ok,
                               "fallos": fallos, "notas": notas}, ensure_ascii=False, indent=1))
    print("OK" if ok else "FALLOS:\n- " + "\n- ".join(fallos))
    print("\n".join(notas))
    if not ok:
        notificar("[FALLO] Autoprueba diaria del generador de CV: FALLA\n- " + "\n- ".join(f[:300] for f in fallos[:5]))
    elif antes and not antes.get("ok", True):
        notificar("[OK] Autoprueba del generador de CV: vuelve a funcionar todo")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
