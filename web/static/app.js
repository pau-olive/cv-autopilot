'use strict';

const $ = (id) => document.getElementById(id);

let ESTADO = { cv: null, oferta: {}, idioma: 'es', certificaciones: [] };
let modo = 'texto';

/* --------------------------------- salud --------------------------------- */
fetch('/salud')
  .then((r) => r.json())
  .then((d) => {
    const e = $('estado-servicio');
    e.textContent = `${d.experiencias} experiencias · ${d.certificaciones} certificaciones · PDF: ${d.motor_pdf}`;
    e.className = 'estado vivo';
    if (d.modo_ia === 'demo') $('modo-demo').hidden = false;
  })
  .catch(() => {
    const e = $('estado-servicio');
    e.textContent = 'sin conexión con el servidor';
    e.className = 'estado muerto';
  });

/* ------------------------- historial de candidaturas ----------------------- */
let CANDS_POR_REF = {};

fetch('/api/candidaturas?limite=50')
  .then((r) => r.json())
  .then((d) => {
    const cands = d.candidaturas || [];
    $('hist-cargando').hidden = true;
    if (!cands.length) {
      $('hist-vacio').hidden = false;
      return;
    }
    cands.forEach((c) => { CANDS_POR_REF[c.ref] = c; });
    $('hist-lista').innerHTML = cands.map((c) => `
      <div class="hist-fila">
        <div class="hist-info">
          <div class="hist-puesto">${c.etiqueta ? `<span class="hist-etiqueta">${esc(c.etiqueta)}</span> ` : ''}${esc(c.puesto || c.ref)}</div>
          <div class="hist-empresa">${esc(c.empresa || '')}</div>
        </div>
        <div class="hist-acciones">
          <button class="secundario" data-ver="${esc(c.ref)}">Ver CV, carta y oferta</button>
        </div>
      </div>`).join('');
  })
  .catch(() => { $('hist-cargando').textContent = 'No se ha podido cargar el historial.'; });

$('hist-lista').addEventListener('click', (ev) => {
  const ref = ev.target?.dataset?.ver;
  if (!ref) return;
  const c = CANDS_POR_REF[ref];
  if (!c) return;
  $('visor-puesto').textContent = c.puesto || c.ref;
  $('visor-empresa').textContent = c.empresa || '';
  $('visor-cv').src = c.pdf_cv ? `/api/pdf/${encodeURIComponent(ref)}?tipo=cv` : 'about:blank';
  $('visor-carta').src = c.pdf_carta ? `/api/pdf/${encodeURIComponent(ref)}?tipo=carta` : 'about:blank';
  $('visor-oferta').src = c.oferta_texto ? `/api/oferta-texto/${encodeURIComponent(ref)}` : 'about:blank';
  $('visor').hidden = false;
  $('visor').scrollIntoView({ behavior: 'smooth', block: 'start' });
});

$('visor-cerrar').onclick = () => {
  $('visor').hidden = true;
  $('visor-cv').src = 'about:blank';
  $('visor-carta').src = 'about:blank';
  $('visor-oferta').src = 'about:blank';
};

/* -------------------------------- pestañas -------------------------------- */
document.querySelectorAll('.pest').forEach((b) => {
  b.onclick = () => {
    document.querySelectorAll('.pest').forEach((x) => x.classList.remove('activa'));
    b.classList.add('activa');
    modo = b.dataset.modo;
    $('campo-texto').hidden = modo !== 'texto';
    $('campo-url').hidden = modo !== 'url';
  };
});

/* -------------------------------- adaptar --------------------------------- */
/* El trabajo va en segundo plano en el servidor (tarda minutos): aquí se lanza
   y se pregunta cada 2 s por el estado, mostrando el paso real. */
const espera = (ms) => new Promise((r) => setTimeout(r, ms));
const LIMITE_MS = 15 * 60 * 1000;

$('btn-adaptar').onclick = async () => {
  const oferta = modo === 'texto' ? $('oferta').value.trim() : $('url').value.trim();
  if (!oferta) {
    alert(modo === 'texto' ? 'Pega el texto de la oferta.' : 'Escribe la URL de la oferta.');
    return;
  }

  ocultarError();
  $('vacio').hidden = true;
  $('resultado').hidden = true;
  $('cargando').hidden = false;
  $('btn-adaptar').disabled = true;
  $('paso-actual').textContent = 'Empezando…';

  try {
    const r = await fetch('/api/adaptar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        oferta,
        plantilla: $('plantilla').value,
        idioma: $('idioma').value,
      }),
    });
    const ini = await r.json();
    if (!r.ok) throw new Error(ini.detail || `Error ${r.status}`);

    const arranque = Date.now();
    for (;;) {
      await espera(2000);
      if (Date.now() - arranque > LIMITE_MS) {
        throw new Error('La IA está tardando demasiado. Vuelve a intentarlo.');
      }
      const t = await fetch(`/api/trabajo/${ini.id}`);
      const d = await t.json();
      if (!t.ok) throw new Error(d.detail || `Error ${t.status}`);
      if (d.paso) $('paso-actual').textContent = d.paso;
      if (d.estado === 'error') throw new Error(d.error);
      if (d.estado === 'listo') {
        const res = d.resultado;
        ESTADO = { cv: res.cv, oferta: res.oferta, idioma: res.idioma };
        pintar(res);
        break;
      }
    }
  } catch (e) {
    mostrarError(e.message);
  } finally {
    $('cargando').hidden = true;
    $('btn-adaptar').disabled = false;
  }
};

/* --------------------------------- pintar --------------------------------- */
function pintar(d) {
  const o = d.oferta || {};
  const cv = d.cv || {};

  $('r-puesto').textContent = o.puesto || 'Puesto sin identificar';
  $('r-empresa').textContent = [o.empresa, o.ubicacion, o.modalidad, o.tipo_contrato]
    .filter(Boolean).join(' · ') || '—';

  $('r-etiquetas').innerHTML = (o.tecnologias || []).slice(0, 12)
    .map((t) => `<span>${esc(t)}</span>`).join('');

  const notas = cv.notas_para_candidato || [];
  $('huecos').hidden = notas.length === 0;
  $('huecos-lista').innerHTML = notas.map((n) => `<li>${esc(n)}</li>`).join('');

  $('e-titular').value = cv.titular || '';
  $('e-perfil').value = cv.perfil || '';

  // Experiencia: los datos duros se muestran bloqueados; solo los bullets se editan.
  $('e-experiencia').innerHTML = (cv.experiencia || []).map((e, i) => `
    <div class="exp">
      <div class="exp-cab">${esc(e.puesto || '')}</div>
      <div class="exp-meta">${esc(e.empresa || '')} · ${esc(e.fechas_texto || '')}</div>
      <textarea data-exp="${i}" rows="${Math.max(3, (e.bullets || []).length + 1)}"
        >${esc((e.bullets || []).join('\n'))}</textarea>
    </div>`).join('');

  const habLista = Array.isArray(cv.habilidades)
    ? cv.habilidades
    : Object.values(cv.habilidades || {}).flat();
  $('e-habilidades').value = habLista
    .map((h) => (typeof h === 'string' ? h : h.nombre || '')).join('\n');

  ESTADO.certificaciones = (cv.certificaciones || []).map((c) =>
    (typeof c === 'string' ? { nombre: c } : c));
  $('e-certificaciones').innerHTML = ESTADO.certificaciones.map((c, i) => `
    <label>
      <input type="checkbox" data-cert="${i}" checked>
      <span>${esc(c.nombre || '')}
        <span class="cert-meta">${esc([c.emisor, c.fecha].filter(Boolean).join(' · '))}</span>
      </span>
    </label>`).join('');

  $('e-ats').innerHTML = (cv.palabras_clave_ats || [])
    .map((k) => `<span>${esc(k)}</span>`).join('');

  const carta = cv.carta || {};
  $('e-carta-asunto').value = carta.asunto || '';
  $('e-carta-cuerpo').value = carta.cuerpo || '';
  $('btn-carta').hidden = !carta.cuerpo;

  $('resultado').hidden = false;
  $('msg-descarga').textContent = '';
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

/* ------------------- recoger las ediciones antes de exportar -------------- */
function cvEditado() {
  const cv = JSON.parse(JSON.stringify(ESTADO.cv));
  cv.titular = $('e-titular').value.trim();
  cv.perfil = $('e-perfil').value.trim();

  document.querySelectorAll('[data-exp]').forEach((t) => {
    const i = Number(t.dataset.exp);
    if (cv.experiencia && cv.experiencia[i]) {
      cv.experiencia[i].bullets = t.value.split('\n')
        .map((l) => l.replace(/^\s*[-•*]\s*/, '').trim()).filter(Boolean);
    }
  });

  cv.habilidades = $('e-habilidades').value.split('\n').map((l) => l.trim()).filter(Boolean);

  cv.certificaciones = ESTADO.certificaciones.filter((_, i) => {
    const chk = document.querySelector(`[data-cert="${i}"]`);
    return chk ? chk.checked : true;
  });

  cv.carta = Object.assign({}, cv.carta, {
    asunto: $('e-carta-asunto').value,
    cuerpo: $('e-carta-cuerpo').value,
  });
  return cv;
}

function cuerpoPeticion(tipo) {
  return JSON.stringify({
    cv: cvEditado(),
    oferta: ESTADO.oferta,
    plantilla: $('plantilla').value,
    idioma: ESTADO.idioma,
    tipo,
  });
}

/* -------------------------------- descargas ------------------------------- */
async function descargar(tipo, boton) {
  const txt = boton.textContent;
  boton.disabled = true;
  boton.textContent = 'Generando…';
  $('msg-descarga').textContent = '';
  try {
    const r = await fetch('/api/pdf', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: cuerpoPeticion(tipo),
    });
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      throw new Error(d.detail || `Error ${r.status}`);
    }
    const blob = await r.blob();
    const nombre = (r.headers.get('content-disposition') || '')
      .match(/filename="?([^"]+)"?/)?.[1] || `${tipo}.pdf`;
    const url = URL.createObjectURL(blob);
    const a = Object.assign(document.createElement('a'), { href: url, download: nombre });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    $('msg-descarga').textContent = `Descargado: ${nombre}`;
  } catch (e) {
    mostrarError(e.message);
  } finally {
    boton.disabled = false;
    boton.textContent = txt;
  }
}

$('btn-pdf').onclick = (ev) => descargar('cv', ev.target);
$('btn-carta').onclick = (ev) => descargar('carta', ev.target);

$('btn-texto').onclick = async (ev) => {
  const b = ev.target;
  try {
    const r = await fetch('/api/texto', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: cuerpoPeticion('cv'),
    });
    const d = await r.json();
    await navigator.clipboard.writeText(d.texto);
    b.textContent = 'Copiado';
    setTimeout(() => { b.textContent = 'Copiar como texto'; }, 2000);
  } catch (e) {
    mostrarError('No se pudo copiar: ' + e.message);
  }
};

$('btn-otra').onclick = () => {
  $('resultado').hidden = true;
  $('vacio').hidden = false;
  $('oferta').value = '';
  $('url').value = '';
  $('oferta').focus();
};

/* --------------------------------- errores -------------------------------- */
function mostrarError(msg) {
  $('error-texto').textContent = msg;
  $('error').hidden = false;
  $('error').scrollIntoView({ behavior: 'smooth', block: 'center' });
}
function ocultarError() { $('error').hidden = true; }
window.ocultarError = ocultarError;

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
