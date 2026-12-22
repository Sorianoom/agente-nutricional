# 🍏 Nutri: personal nutrition app with Claude agents

[![CI](https://github.com/Sorianoom/agente-nutricional/actions/workflows/ci.yml/badge.svg)](https://github.com/Sorianoom/agente-nutricional/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Claude Agent SDK](https://img.shields.io/badge/Claude-Agent%20SDK-D97757?logo=anthropic&logoColor=white)

**English** · [Español](README.es.md)

Nutri turns a nutritionist's PDF plans and your body measurements into a daily tool. It shows what you have left to eat today and what comes next, proposes dishes that make the day add up within ±5 % of your macros, compensates over the next days when you go over, and lets you talk to **Nutri**, a chat agent that reads your real data through its own tools and asks before writing anything.

It is a personal project I use every day. The interface is in Spanish; the code and docs are in English.

<p align="center">
  <img src="docs/img/desktop-hoy.png" alt="Today screen on desktop: what is left, the next meal with its recipe and the day as a timeline" width="72%">
  &nbsp;
  <img src="docs/img/mobile-hoy.png" alt="Today screen on mobile" width="21%">
</p>
<p align="center">
  <img src="docs/img/desktop-progreso.png" alt="Progress screen: weight with its trend and weekly calories against the target" width="72%">
  &nbsp;
  <img src="docs/img/mobile-comer.png" alt="Eat screen on mobile: the week of the plan with its dishes" width="21%">
</p>

<sub>All screenshots use the fictional demo data (`scripts/demo_data.py`).</sub>

### Nutri in action

You say what you ate; Nutri searches the catalogue with its tools, proposes the meal with its macros and **does not save anything until you confirm it**.

<p align="center">
  <img src="docs/img/nutri-chat.gif" alt="Nutri chat: the user logs a snack, Nutri searches the catalogue, proposes the meal with its macros and the user confirms it" width="38%">
</p>

### The weekly shop, aisle by aisle

The plan becomes a shopping list with exact supermarket products: how many packages cover the grams, what they cost and what to swap them for. In the shop you tick them off one aisle at a time, and ticks survive losing coverage.

<p align="center">
  <img src="docs/img/desktop-compra.png" alt="Shopping list on desktop: one aisle with its product cards" width="72%">
  &nbsp;
  <img src="docs/img/mobile-compra.png" alt="Shopping list on mobile: one aisle with ticked products" width="21%">
</p>

## Features

- **Today:** one sentence says what is left and what comes next. «Lo he comido» logs the planned dish as it is, and the day's timeline lets you correct the grams of each meal.
- **Macro targets:** a deterministic TDEE from real weight changes and intake (Mifflin-St Jeor until there is enough data).
- **Dish proposals:** Claude completes what is left of today, or the whole of tomorrow. Each meal is a dish of 2-6 catalogue ingredients with a quick and a full recipe, and any dish can be swapped. If the day is not within ±5 % after 5 attempts, the app says which macros are off.
- **Multi-day compensation:** closing a day above or below the target spreads the difference over the next 3 days.
- **Streak:** days in a row closed within ±5 % of that day's target, with the last 7 days at a glance. A day you forgot can still be closed the next day.
- **Cravings:** type «30 g of dark chocolate» and it goes into a dish with its exact grams while the rest adapts. One that does not fit is refused without calling Claude.
- **Food preferences:** dislikes, allergies and favourites. What you exclude is checked in code after Claude answers, and a dish that breaks a rule is sent back.
- **Live progress:** proposing dishes shows each step as it happens (dishes chosen, products matched, grams adjusted, retries and why).
- **Shopping list:** adds up the ingredients of the proposals or the plan's week, picks a real Mercadona product for each one and remembers your choices. Prices and availability are checked at most once a day; products no longer sold are replaced and flagged.
- **Nutri chat:** streamed answers, saved conversations and its own tools. You can send a photo of a meal: Nutri estimates foods and grams, and you correct them before saving. Write actions are only proposed; you confirm them with a button.
- **Progress:** weight and body fat with a 3-point moving average, and average kcal per logged day each week against the target. The last 7 days show how close each macro was, how many days were on target and the weight change per week; Claude comments on them only if you ask.
- **Data in:** the nutritionist's diet PDFs and body-composition PDFs, plus a food catalogue synced from a public Mercadona API with reviewed aliases.
- **Installable PWA** with an offline page and light and dark modes. It can also run embedded in another app (`?embed=1`).

## Architecture

```mermaid
flowchart LR
    user([Browser / installed PWA]) -->|HTMX + SSE| api[FastAPI + Jinja2]

    subgraph app [Nutri app]
        api --> core[Deterministic core<br/>TDEE · tolerance · compensation]
        api --> agents[Agent SDK calls<br/>dish proposals · recipes]
        api --> chat[Nutri chat agent]
        chat --> tools[In-process MCP tools<br/>profile · today · history · plan<br/>progress · food search<br/>propose meal or preference]
    end

    core --> db[(PostgreSQL)]
    tools --> db
    agents --> claude{{Claude}}
    chat --> claude

    pdfs[/Nutritionist and<br/>body-composition PDFs/] -->|ingest scripts| db
    catalog[/Mercadona catalogue API/] -->|sync_foods| db
    api --> shop[Shopping list<br/>packages · substitutes · aisles]
    shop --> db
    shop -->|price and stock, cached a day| store[/Mercadona website/]
```

| Layer | What it does |
|---|---|
| `app/main.py`, `app/pages/` | The app and one module per screen: today, eat, shop, progress and settings (Jinja2 + HTMX, no JS framework). |
| `app/diary.py`, `app/profile.py` | What is planned and what was eaten each day; the user's data and the target that comes out of it. |
| `app/macros.py`, `app/compensation.py` | The deterministic core: real TDEE, ±5 % tolerance and multi-day compensation. No AI involved. |
| `app/diet_generator.py`, `app/recipes.py` | One-shot Agent SDK calls with a JSON schema as output. |
| `app/chat.py`, `app/nutri_tools.py` | The Nutri chat: streaming over SSE, conversations in Postgres and tools served as an in-process MCP server. |
| `app/shopping.py`, `app/static/compra.js` | The shopping list: grams to packages, substitutes, aisles, and offline ticks on the phone. |
| `app/preferences.py` | Dislikes, allergies and favourites, and the check on what Claude proposes. |
| `scripts/` | PDF ingestion, catalogue sync, food matching and the demo data. |
| `db/migrations/` | Versioned SQL migrations, applied at startup. |

## Design decisions

- **Numbers come from code, not from the model.** Targets, totals, tolerance and compensation are computed deterministically. Claude proposes meals and explains, and the app checks the result: a proposal that misses the ±5 % tolerance is retried, never shown as valid.
- **Claude Agent SDK on a subscription, configured for low cost.** Each call loads no project settings (`setting_sources=[]`), gets no built-in tools, has a small `max_turns` and, where possible, a JSON schema as `output_format`, so it cannot wander off and its output needs no parsing.
- **Custom tools with a human in the loop.** The chat only has read tools plus two that propose (a meal or a food preference). They do not save anything: they create a pending action that you confirm or dismiss in the UI.
- **Cheap answers before the model.** Requests that can be settled by arithmetic (for example, a craving that cannot fit what is left today) never call Claude.
- **Few screens.** Twelve pages became five plus settings: logging lives in the chat and in «Lo he comido», and cravings are part of proposing dishes.
- **Tests never call Claude.** The Agent SDK is mocked in the 150 pytest tests, and CI (ruff, format check and pytest against a real Postgres) runs on every push.

## Run it locally

Requirements: [uv](https://docs.astral.sh/uv/), Docker, and Claude Code credentials for the AI features (everything else works without them).

```bash
git clone https://github.com/Sorianoom/agente-nutricional.git
cd agente-nutricional
cp .env.example .env              # set CLAUDE_CREDENTIALS_PATH (see .env.example);
                                  # /dev/null works if you skip the AI features
docker compose up -d postgres     # PostgreSQL 16 on localhost:5432
uv sync

# Create a demo database with a fictional user (nothing here calls Claude)
docker compose exec postgres createdb -U nutricion nutricion_demo
POSTGRES_DB=nutricion_demo uv run python -m scripts.demo_data

POSTGRES_DB=nutricion_demo uv run uvicorn app.main:app --reload
```

Open http://localhost:8000. To run the whole stack in Docker instead, use `docker compose up --build`.

Tests and linting:

```bash
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
```

## Project status

The core app, the chat, dishes with recipes, food preferences and the shopping list are done. Recipes in the chat and photo-to-macros work and are being tested with real meals. The plan with every milestone and its acceptance test is in [`PLAN.md`](PLAN.md).

## License

[MIT](LICENSE).

---

Built by [Mario Soriano](https://github.com/Sorianoom). Nutri gives guidance based on your data; it does not replace a health professional.
