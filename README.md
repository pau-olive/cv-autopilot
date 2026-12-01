<p align="center"><img src="docs/cover.png" alt="cv-autopilot" width="100%"></p>

# cv-autopilot

Adapta tu CV y tu carta de presentación a cada oferta de trabajo con IA, sin inventar nada: la IA elige y ordena lo que ya está en tu CV, y un validador rechaza cualquier dato que no salga de él. Para quien envía muchas candidaturas y quiere que cada una vaya enfocada al puesto.

![Licencia MIT](https://img.shields.io/badge/licencia-MIT-blue)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-web%20y%20API-009688)
![Estado](https://img.shields.io/badge/estado-funcional-brightgreen)

## Qué hace

- **Adapta el CV a una oferta** (texto, fichero o URL): detecta puesto, empresa, idioma y tecnologías, y reordena experiencias, bullets, certificaciones y habilidades para que lo relevante salga primero. Genera también la carta de presentación.
- **Modo fiel con validador anti-invenciones**: la IA devuelve índices, no frases. El texto de cada bullet se copia literal del CV base y se comprueba carácter a carácter; empresas, fechas, cifras, tecnologías o certificaciones que no estén en el base hacen que la respuesta se rechace y se reintente.
- **PDF listos para ATS** en tres plantillas (`canva` a color con barra lateral, `clasico` y `dos-columnas`), con texto seleccionable, y en castellano, inglés o catalán con un diccionario de traducciones fijo y revisable.
- **Control de calidad obligatorio sobre el PDF real**: páginas, datos de contacto, restos de plantilla, acentos rotos, trampas anti-bot de los portales, idioma y nombre de la empresa en la carta. Si algo falla, el PDF se marca como `RECHAZADO` y no se entrega.
- **Buscador de ofertas**: consulta fuentes públicas sin login (Tecnoempleo, Remotive, Arbeitnow, RemoteOK, Jobicy, Adzuna opcional), las puntúa contra tu CV y genera la candidatura de la que elijas.
- **Web, API REST y CLI**: editor en el navegador para revisar el CV antes de descargarlo, API para automatizaciones y una CLI con registro de candidaturas en SQLite y revisión opcional de respuestas de reclutadores por correo (deja borradores, no envía nada por su cuenta).

Funciona nada más clonar en **modo demo**: sin claves ni red, con un CV ficticio (Laura Gómez Ferrer, todos los datos inventados), ofertas de ejemplo y un motor heurístico local que produce el mismo JSON que el modelo.

## Capturas

Web: pegar la oferta, ver los huecos frente al CV y revisar lo que va a salir.

![Adaptar el CV a una oferta](docs/screenshots/01-web-adaptar.png)

![Editor antes de descargar](docs/screenshots/web-editar.png)

Buscador de ofertas con puntuación contra el CV (ofertas de demo):

![Ofertas puntuadas](docs/screenshots/web-ofertas.png)

PDF generados con el CV ficticio de ejemplo:

| Plantilla `canva` | Página 2 (certificaciones) | `dos-columnas` |
|---|---|---|
| ![CV canva](docs/screenshots/02-cv-canva.png) | ![Certificaciones](docs/screenshots/cv-canva-certificaciones.png) | ![CV dos columnas](docs/screenshots/cv-dos-columnas.png) |

| `clasico` en inglés | Carta en inglés | API (OpenAPI) |
|---|---|---|
| ![CV clásico en inglés](docs/screenshots/cv-clasico-en.png) | ![Carta en inglés](docs/screenshots/carta-en.png) | ![Documentación de la API](docs/screenshots/api-docs.png) |

## Arquitectura

```mermaid
flowchart LR
    O[Oferta<br/>texto, fichero o URL] --> A[tailor.analizar_oferta]
    B[(cv_base.yaml<br/>única fuente de verdad)] --> S
    A --> S[tailor.adaptar<br/>la IA devuelve índices]
    S --> V{Validador<br/>anti-invenciones}
    V -- rechaza --> S
    V -- OK --> T[traduccion<br/>diccionario fijo]
    T --> R[render<br/>Jinja2 + WeasyPrint]
    R --> Q{control<br/>calidad del PDF}
    Q -- OK --> P[CV + carta en PDF]
    Q -- falla --> X[*.RECHAZADO.pdf + aviso]
    P --> DB[(applications.db)]
    F[Fuentes públicas<br/>de ofertas] --> OF[ofertas: buscar y puntuar] --> A
    IA[ai.py: openai / router / demo] -.-> A & S & OF
```

- `cv_autopilot/ai.py`: capa de IA con tres motores intercambiables. `openai` habla con cualquier API compatible con Chat Completions (OpenAI, Groq, OpenRouter, Ollama, LM Studio...); `router` carga un módulo propio con `ask(prompt, profile, system)`; `demo` usa el motor heurístico de `demo_ia.py`.
- `cv_autopilot/tailor.py`: análisis de la oferta, selección por índices y validador (bullets literales, empresas, fechas, cifras, tecnologías de una lista cerrada, certificaciones en curso, huecos tipo `[Tu Nombre]`).
- `cv_autopilot/render.py` y `templates/`: HTML con Jinja2 a PDF con WeasyPrint (o Chromium headless como respaldo). `canva.py` dibuja anillos, iconos y barras de idiomas de la plantilla a color.
- `cv_autopilot/control.py`: inspecciona el PDF ya generado con PyMuPDF (texto, píxeles de la barra lateral, porcentajes de idiomas).
- `cv_autopilot/ofertas.py`: fuentes de ofertas, filtro de relevancia, puntuación y puente a generar la candidatura.
- `cv_autopilot/apply.py` e `inbox.py`: registro de candidaturas en SQLite, envío por correo y lectura de respuestas (opcionales, con el CLI `gog` de Gmail).
- `web/`: FastAPI con la web de adaptar/editar, la página de ofertas y la API REST.

## Tecnologías

- Python 3.11, FastAPI, Uvicorn, Pydantic
- Jinja2 y WeasyPrint para el HTML a PDF; PyMuPDF para el control de calidad
- pdfminer.six y python-docx para importar CVs existentes
- SQLite para candidaturas y ofertas
- Cualquier LLM compatible con la API de OpenAI (opcional)
- pytest

## Puesta en marcha

Requisitos: Python 3.11 o superior y las librerías de Pango que necesita WeasyPrint (en Debian/Ubuntu: `sudo apt install libpango-1.0-0 libpangoft2-1.0-0`). Si no hay WeasyPrint, se usa Chromium/Chrome headless si está instalado.

```bash
git clone https://github.com/pau-olive/cv-autopilot.git
cd cv-autopilot
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt   # o requirements.txt sin tests
.venv/bin/python -m pytest -q                   # 16 tests, en modo demo
```

### Modo demo (sin configurar nada)

Sin `.env`, el proyecto arranca en modo demo. En el primer arranque copia `ejemplo/cv_base.yaml` y `ejemplo/traducciones.yaml` a `data/` (carpeta ignorada por git), así que se puede probar todo con el CV ficticio:

```bash
bin/cv status
bin/cv tailor ejemplo/ofertas/datavia-sistemas-linux-cloud.txt
.venv/bin/python -m uvicorn web.app:app --port 8000
# http://127.0.0.1:8000          adaptar y editar
# http://127.0.0.1:8000/ofertas  buscador (ofertas de demo)
# http://127.0.0.1:8000/docs     API
```

### Con tu CV y una IA de verdad

```bash
cp .env.example .env      # rellena CV_AI_API_KEY, CV_AI_BASE_URL y CV_AI_MODEL
bin/cv import mi_cv.pdf   # o edita data/cv_base.yaml a mano partiendo del de ejemplo
bin/cv traducir-base      # genera data/traducciones.yaml (revísalo)
```

Variables principales de `.env.example`:

| Variable | Para qué |
|---|---|
| `CV_AI_BACKEND` | `auto`, `openai`, `router` o `demo` |
| `CV_AI_BASE_URL`, `CV_AI_API_KEY`, `CV_AI_MODEL` | API compatible con OpenAI (con Ollama: `http://localhost:11434/v1`) |
| `CV_AI_ROUTER_DIR` | Carpeta con un `router.py` propio, si prefieres tu propio enrutador de modelos |
| `CV_DATA_DIR` | Dónde viven tu CV, candidaturas y PDF (por defecto `./data`) |
| `CV_OFERTAS_FUENTES`, `CV_UBICACION` | Fuentes y ubicación del buscador |
| `CV_NOTIFY_CMD` | Comando de avisos (recibe el mensaje como último argumento: ntfy, Telegram...) |
| `CV_EMAIL_CUENTA`, `CV_GOG_BIN` | Correo opcional con el CLI `gog` |

Todas las integraciones son opcionales: si una variable está vacía, esa parte se desactiva y el resto sigue funcionando.

## Uso

```bash
# Adaptar a una oferta: fichero, texto por stdin o URL
bin/cv tailor oferta.txt --plantilla canva
pbpaste | bin/cv tailor - --idioma en
bin/cv tailor https://empresa.example.com/empleo/123 --plantilla clasico

# Revisar y repetir
bin/cv list
bin/cv verify --json data/salidas/<ref>.json   # vuelve a pasar el validador
bin/cv render --id 1 --plantilla dos-columnas  # repinta sin llamar a la IA

# Seguimiento
bin/cv apply --id 1 --manual                     # marcar como enviada a mano
bin/cv inbox --dias 3                          # respuestas de reclutadores (necesita gog)

# Buscador de ofertas
bin/ofertas buscar linux cloud -u Madrid --puntuar
bin/ofertas generar-cv <id> --plantilla canva
```

API con la web arrancada (una llamada, devuelve el JSON y las rutas de los PDF):

```bash
curl -s -X POST http://127.0.0.1:8000/api/generar \
  -H 'Content-Type: application/json' \
  -d "{\"oferta\": $(python3 -c 'import json;print(json.dumps(open("ejemplo/ofertas/helix-soporte-it.txt").read()))'), \"plantilla\": \"clasico\"}"
curl -s -o cv.pdf "http://127.0.0.1:8000/api/pdf/<ref>?tipo=cv"

bin/cv-api ejemplo/ofertas/helix-soporte-it.txt clasico   # atajo que deja los PDF en /tmp
```

## Estructura del repositorio

```
cv_autopilot/        motor: ai, tailor (validador), render, control, traduccion, ofertas, apply, inbox, cli
cv_autopilot/templates/  plantillas HTML/CSS y fuentes (OFL)
web/                 FastAPI: web de adaptar/editar, ofertas y API REST
bin/                 cv (CLI), ofertas (buscador), cv-api (atajo para la API)
ejemplo/             CV ficticio, traducciones y ofertas inventadas del modo demo
scripts/             autoprueba diaria, prueba masiva y copia de la base de ofertas
tests/               pytest (motor, render y web, en modo demo)
docs/                portada y capturas
data/                (ignorada) tu CV, candidaturas, PDF y bases de datos
```

## Decisiones técnicas

- **La IA selecciona, Python escribe.** En vez de pedirle al modelo que redacte el CV, se le pasa numerado y responde con índices. El texto se monta copiando el CV base, así que parafrasear o adornar es imposible por construcción; el validador lo confirma igualmente carácter a carácter y reintenta si algo no cuadra. Solo la carta y un enfoque de 2-3 frases son texto libre, y también se validan contra una lista cerrada de tecnologías y frente a certificaciones marcadas "en curso".
- **Control de calidad sobre el PDF final, no sobre el HTML.** Lo que llega al reclutador es el PDF, así que se abre con PyMuPDF y se comprueba lo que de verdad hay: texto seleccionable, número de páginas, contacto, idioma de los títulos, que la barra lateral esté pintada (por píxeles) y que la carta nombre a la empresa. Así se cazaron, por ejemplo, las frases trampa que algunos portales esconden para detectar bots.
- **Traducciones fijas en lugar de traducir en cada candidatura.** El CV se adapta y valida siempre en castellano y solo al pintarlo se sustituye cada frase por su traducción de `traducciones.yaml`. El resultado es estable, se puede corregir a mano y el validador no tiene que razonar en tres idiomas.
- **Modo demo con el mismo contrato que el modelo.** `demo_ia.py` produce exactamente el JSON de índices que devolvería la IA, de modo que en demo se ejercitan el mismo validador, render y control de calidad que en producción. Los tests corren así, sin red.
- **Motores de IA intercambiables por configuración.** Una API compatible con OpenAI cubre casi todos los proveedores y modelos locales; para casos especiales basta con un `router.py` propio. Nada del código depende de un proveedor concreto ni guarda claves.

## Estado y siguientes pasos

Funcional y usado a diario para candidaturas reales (con un CV real que no está en este repositorio). Pendiente:

- **Envío por portales** (LinkedIn, InfoJobs, Indeed): `cv apply --portal` es un stub documentado que deja una tarea JSON con la URL, los PDF y los datos del formulario para que la complete un agente de navegador. Hoy el envío se hace a mano.
- **Ofertas desde URL**: los portales con muro de login o render por JavaScript no se pueden descargar; en ese caso hay que pegar el texto.
- **Correo**: solo Gmail a través del CLI `gog`; falta un backend IMAP/SMTP genérico.
- `cv import` necesita PDF con capa de texto (no hay OCR).

## Licencia

MIT, ver [LICENSE](LICENSE). Las fuentes de `cv_autopilot/templates/fuentes/` tienen su propia licencia (SIL Open Font License), incluida en esa carpeta.

## Autor

Pau Olivé - https://pau-olive.github.io - https://github.com/pau-olive
