# 🍏 Nutri: app de nutrición personal con agentes de Claude

[![CI](https://github.com/Sorianoom/agente-nutricional/actions/workflows/ci.yml/badge.svg)](https://github.com/Sorianoom/agente-nutricional/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Claude Agent SDK](https://img.shields.io/badge/Claude-Agent%20SDK-D97757?logo=anthropic&logoColor=white)

[English](README.md) · **Español**

Nutri convierte los planes en PDF de la nutricionista y tus mediciones corporales en una herramienta para el día a día. Muestra lo que te queda por comer hoy y qué toca ahora, propone platos para que el día cuadre con tus macros dentro de un ±5 %, compensa en los días siguientes cuando te pasas y te deja hablar con **Nutri**, un agente de chat que lee tus datos reales con sus propias herramientas y pregunta antes de escribir nada.

Es un proyecto personal que uso a diario.

<p align="center">
  <img src="docs/img/desktop-hoy.png" alt="Pantalla Hoy en el ordenador: lo que queda, la siguiente comida con su receta y el día por horas" width="72%">
  &nbsp;
  <img src="docs/img/mobile-hoy.png" alt="Pantalla Hoy en el móvil" width="21%">
</p>
<p align="center">
  <img src="docs/img/desktop-progreso.png" alt="Pantalla Progreso: peso con su tendencia y kcal por semana frente al objetivo" width="72%">
  &nbsp;
  <img src="docs/img/mobile-comer.png" alt="Pantalla Comer en el móvil: la semana del plan con sus platos" width="21%">
</p>

<sub>Todas las capturas usan los datos ficticios de la demo (`scripts/demo_data.py`).</sub>

### Nutri en acción

Le dices lo que has comido; Nutri busca en el catálogo con sus herramientas, te propone la comida con sus macros y **no guarda nada hasta que lo confirmas**.

<p align="center">
  <img src="docs/img/nutri-chat.gif" alt="Chat de Nutri: el usuario apunta una merienda, Nutri busca en el catálogo, propone la comida con sus macros y el usuario la confirma" width="38%">
</p>

### La compra de la semana, pasillo a pasillo

El plan se convierte en una lista con productos exactos del supermercado: cuántos paquetes cubren los gramos, cuánto cuestan y por cuáles puedes cambiarlos. En la tienda los tachas pasillo a pasillo, y lo tachado no se pierde si te quedas sin cobertura.

<p align="center">
  <img src="docs/img/desktop-compra.png" alt="Lista de la compra en el ordenador: un pasillo con sus productos" width="72%">
  &nbsp;
  <img src="docs/img/mobile-compra.png" alt="Lista de la compra en el móvil: un pasillo con productos tachados" width="21%">
</p>

## Qué hace

- **Hoy:** una frase dice cuánto te queda y qué toca ahora. «Lo he comido» apunta el plato previsto tal cual, y en el día por horas se corrigen los gramos de cada comida.
- **Macros objetivo:** un TDEE determinista a partir de los cambios reales de peso y lo comido (Mifflin-St Jeor mientras no haya datos suficientes).
- **Propuestas de platos:** Claude completa lo que falta de hoy, o el día de mañana entero. Cada comida es un plato de 2 a 6 ingredientes del catálogo con su receta rápida y completa, y cualquier plato se puede cambiar. Si tras 5 intentos el día no queda dentro del ±5 %, la app dice qué macros se desvían.
- **Compensación multi-día:** al cerrar un día por encima o por debajo del objetivo, la diferencia se reparte en los 3 días siguientes.
- **Racha:** días seguidos cerrados dentro del ±5 % del objetivo de cada día, con los últimos 7 a la vista. Si se te olvida cerrar uno, puedes hacerlo al día siguiente.
- **Antojos:** escribe «30 g de chocolate negro» y entra en un plato con sus gramos exactos mientras el resto se adapta. Uno que no cabe se rechaza sin llamar a Claude.
- **Gustos:** lo que no te gusta, alergias y favoritos. Lo que excluyes se comprueba en el código después de que responda Claude, y un plato que no lo cumple se le devuelve.
- **Progreso en directo:** al proponer platos se ve cada paso (platos elegidos, productos emparejados, ajuste de gramos, reintentos y su motivo).
- **Lista de la compra:** suma los ingredientes de las propuestas o de la semana del plan, elige un producto real de Mercadona para cada uno y recuerda los que cambias. Precio y disponibilidad se comprueban como mucho una vez al día; lo que ya no se vende se sustituye y se avisa.
- **Chat con Nutri:** respuestas en streaming, conversaciones guardadas y herramientas propias. Puedes mandar la foto de un plato: Nutri estima alimentos y gramos, y tú los corriges antes de guardar. Las acciones que escriben solo se proponen; tú las confirmas con un botón.
- **Progreso:** peso y grasa corporal con media móvil de 3 mediciones, y kcal medias por día registrado de cada semana frente al objetivo. Los últimos 7 días dicen cuánto se acercó cada macro, cuántos días cuadraron y cuánto cambia el peso por semana; Claude solo los comenta si se lo pides.
- **Datos de entrada:** los PDF de dietas de la nutricionista y los de composición corporal, y un catálogo de alimentos sincronizado desde una API pública de Mercadona, con alias revisados.
- **PWA instalable** con página sin conexión y modos claro y oscuro. También puede ir integrada dentro de otra app (`?embed=1`).

## Arquitectura

```mermaid
flowchart LR
    user([Navegador / PWA instalada]) -->|HTMX + SSE| api[FastAPI + Jinja2]

    subgraph app [App Nutri]
        api --> core[Núcleo determinista<br/>TDEE · tolerancia · compensación]
        api --> agents[Llamadas al Agent SDK<br/>propuestas de platos · recetas]
        api --> chat[Agente de chat Nutri]
        chat --> tools[Herramientas MCP en proceso<br/>perfil · hoy · historial · plan<br/>evolución · buscar alimentos<br/>proponer comida o gusto]
    end

    core --> db[(PostgreSQL)]
    tools --> db
    agents --> claude{{Claude}}
    chat --> claude

    pdfs[/PDF de la nutricionista<br/>y de composición corporal/] -->|scripts de ingesta| db
    catalog[/API del catálogo de Mercadona/] -->|sync_foods| db
    api --> shop[Lista de la compra<br/>paquetes · sustitutos · pasillos]
    shop --> db
    shop -->|precio y disponibilidad, una vez al día| store[/Web de Mercadona/]
```

| Capa | Qué hace |
|---|---|
| `app/main.py`, `app/pages/` | La app y un módulo por pantalla: hoy, comer, compra, progreso y ajustes (Jinja2 + HTMX, sin framework de JS). |
| `app/diary.py`, `app/profile.py` | Lo previsto y lo comido cada día; los datos del usuario y el objetivo que sale de ellos. |
| `app/macros.py`, `app/compensation.py` | El núcleo determinista: TDEE real, tolerancia del ±5 % y compensación multi-día. Sin IA. |
| `app/diet_generator.py`, `app/recipes.py` | Llamadas puntuales al Agent SDK con un esquema JSON como salida. |
| `app/chat.py`, `app/nutri_tools.py` | El chat de Nutri: streaming por SSE, conversaciones en Postgres y herramientas servidas como un servidor MCP en el propio proceso. |
| `app/shopping.py`, `app/static/compra.js` | La lista de la compra: de gramos a paquetes, sustitutos, pasillos y tachado sin conexión en el móvil. |
| `app/preferences.py` | Gustos, alergias y favoritos, y la comprobación de lo que propone Claude. |
| `scripts/` | Ingesta de PDF, sincronización del catálogo, emparejado de alimentos y datos de demo. |
| `db/migrations/` | Migraciones SQL versionadas que se aplican al arrancar. |

## Decisiones de diseño

- **Los números salen del código, no del modelo.** Objetivos, totales, tolerancia y compensación se calculan de forma determinista. Claude propone comidas y explica, y la app comprueba el resultado: una propuesta que no cumple el ±5 % se reintenta y nunca se muestra como válida.
- **Claude Agent SDK con la suscripción y configurado para gastar poco.** Cada llamada no carga ajustes del proyecto (`setting_sources=[]`), no tiene herramientas integradas, usa un `max_turns` bajo y, cuando se puede, un esquema JSON como `output_format`, así que no se desvía y su salida no hay que parsearla.
- **Herramientas propias con una persona en el bucle.** El chat solo tiene herramientas de lectura y dos que proponen (una comida o un gusto). No guardan nada: crean una acción pendiente que confirmas o descartas en la interfaz.
- **Lo que se resuelve con cuentas no llega al modelo.** Por ejemplo, un antojo que no cabe en lo que queda del día se rechaza sin llamar a Claude.
- **Pocas pantallas.** De doce páginas a cinco más los ajustes: apuntar vive en el chat y en «Lo he comido», y los antojos forman parte de proponer platos.
- **Los tests nunca llaman a Claude.** El Agent SDK está simulado en los 150 tests de pytest, y la CI (ruff, comprobación de formato y pytest contra un Postgres real) se ejecuta en cada push.

## Cómo arrancarlo

Necesitas [uv](https://docs.astral.sh/uv/), Docker y, para las funciones de IA, las credenciales de Claude Code (todo lo demás funciona sin ellas).

```bash
git clone https://github.com/Sorianoom/agente-nutricional.git
cd agente-nutricional
cp .env.example .env              # rellena CLAUDE_CREDENTIALS_PATH (ver .env.example);
                                  # /dev/null vale si no vas a usar la IA
docker compose up -d postgres     # PostgreSQL 16 en localhost:5432
uv sync

# Base de datos de demo con un usuario ficticio (nada de esto llama a Claude)
docker compose exec postgres createdb -U nutricion nutricion_demo
POSTGRES_DB=nutricion_demo uv run python -m scripts.demo_data

POSTGRES_DB=nutricion_demo uv run uvicorn app.main:app --reload
```

Abre http://localhost:8000. Para levantarlo todo en Docker, usa `docker compose up --build`.

Tests y lint:

```bash
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
```

## Estado

La app base, el chat, los platos con receta, los gustos y la lista de la compra están terminados. Las recetas en el chat y los macros a partir de una foto funcionan y se están probando con comidas reales. El plan con cada hito y su prueba de aceptación está en [`PLAN.md`](PLAN.md).

## Licencia

[MIT](LICENSE).

---

Hecho por [Mario Soriano](https://github.com/Sorianoom). Nutri orienta con tus datos; no sustituye a un profesional sanitario.
