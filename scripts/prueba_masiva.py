#!/usr/bin/env python3
"""Prueba masiva: N ofertas (reales, o de demo sin IA) -> CV + carta, sin registrar candidaturas.
Uso: prueba_masiva.py [N]   Resultado: data/prueba-masiva/resultado.json"""
import concurrent.futures as cf
import json
import shutil
import sys
import time
import traceback
from pathlib import Path

H = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(H))
import yaml  # noqa: E402

from cv_autopilot import ofertas as of, render, tailor  # noqa: E402
from cv_autopilot.config import CV_BASE, DATA  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 24
OUT = DATA / "prueba-masiva"
if OUT.exists():
    shutil.rmtree(OUT)
OUT.mkdir(parents=True)

# 1. búsqueda amplia (fuentes públicas reales, o la de demo si no hay IA)
kws = ["soporte it", "sistemas", "helpdesk", "cloud", "devops", "python", "redes", "ciberseguridad", "junior", "ia"]
r = of.buscar(kws, of.UBIC_DEFECTO, maximo=500)
con = of.db()
con.execute("UPDATE busquedas SET palabras = palabras || ' (prueba masiva)' WHERE id=?", (r["busqueda_id"],))
con.commit()
print(f"búsqueda: {r['encontradas']} ofertas ({r['nuevas']} nuevas), descartadas {r.get('descartadas')}, fallos {r['fallos']}", flush=True)

fichas = [of.ficha(i, completa=True) for i in r["ids"]]
fichas = [o for o in fichas if o and len(o.get("descripcion") or "") > 400]
te = [o for o in fichas if o["fuente"] == "tecnoempleo"]
otras = [o for o in fichas if o["fuente"] != "tecnoempleo"]
# mezcla: 2/3 locales (Tecnoempleo), 1/3 remotas internacionales
sel, i, j = [], 0, 0
while len(sel) < N and (i < len(te) or j < len(otras)):
    for _ in range(2):
        if i < len(te) and len(sel) < N:
            sel.append(te[i]); i += 1
    if j < len(otras) and len(sel) < N:
        sel.append(otras[j]); j += 1
PLANTILLAS = ["canva", "clasico", "dos-columnas"]
base = yaml.safe_load(CV_BASE.read_text(encoding="utf-8")) or {}


def una(k_o):
    k, o = k_o
    pl = PLANTILLAS[k % 3]
    res = {"n": k, "fuente": o["fuente"], "titulo": o["titulo"], "empresa": o["empresa"],
           "ubicacion": o["ubicacion"], "url": o["url"], "plantilla": pl}
    t0 = time.time()
    try:
        texto = f"{o['titulo']}\nEmpresa: {o['empresa']}\nUbicación: {o['ubicacion']}\n\n{o['descripcion']}"
        oferta = tailor.analizar_oferta(texto)
        oferta["empresa"] = oferta.get("empresa") or o["empresa"]
        oferta["puesto"] = oferta.get("puesto") or o["titulo"]
        # cada 4.ª oferta en español se fuerza a catalán, para probarlo también
        if k % 4 == 3 and oferta.get("idioma_oferta") == "es":
            oferta["idioma_oferta"] = "ca"
        idi = oferta.get("idioma_oferta") or "es"
        res["idioma"] = idi
        cv, _ = tailor.adaptar(base, oferta)
        rutas = render.render(cv, oferta, OUT / f"{k:02d}-{idi}-{pl}", pl, idi, base)
        res.update(ok=True, ficheros={x: str(y) for x, y in rutas.items()},
                   notas=cv.get("notas_para_candidato") or [])
    except Exception as e:  # noqa: BLE001
        res.update(ok=False, error=str(e)[:1500], traza=traceback.format_exc()[-1200:])
    res["segundos"] = round(time.time() - t0)
    print(f"[{k:02d}] {'OK ' if res.get('ok') else 'MAL'} {res.get('idioma', '?')}/{pl} {o['titulo'][:50]} ({res['segundos']}s)"
          + ("" if res.get("ok") else "\n     " + res["error"][:300].replace("\n", "\n     ")), flush=True)
    return res


with cf.ThreadPoolExecutor(3) as ex:
    resultados = list(ex.map(una, enumerate(sel)))
ok = sum(r["ok"] for r in resultados)
(OUT / "resultado.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=1))
print(f"\nTOTAL: {ok}/{len(resultados)} OK", flush=True)
