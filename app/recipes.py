"""Recipes for dishes: the quick one comes with each generated dish; the full one is asked for on demand.

Claude only writes the cooking part. Ingredients and grams are fixed by the caller (the generator or
the nutritionist's plan), so a recipe never changes the macros of the day.
"""

import json
from typing import Any

import anyio
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query
from psycopg.types.json import Jsonb

from app.db import get_connection
from app.diet_generator import AGENT_CWD

QUICK_RECIPE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "minutes": {"type": "integer"},
        "steps": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 6},
    },
    "required": ["title", "minutes", "steps"],
    "additionalProperties": False,
}

FULL_RECIPE_SCHEMA = {
    "type": "object",
    "properties": {
        "steps": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 12},
        "tips": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
        "storage": {"type": "string"},
    },
    "required": ["steps", "tips", "storage"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = (
    "Eres un cocinero que escribe recetas caseras en espanol de Espana, claras y realistas, "
    "para alguien que entrena y cocina en casa. Usa exactamente los ingredientes y gramos que "
    "te dan (no anadas nada que aporte calorias; sal, especias, agua y vinagre si). Pasos en "
    "imperativo, con tiempos y temperaturas cuando importen."
)


def _ingredients_text(ingredients: list[dict]) -> str:
    return "\n".join(f"- {i['food_item']}: {round(float(i['quantity_grams']))} g" for i in ingredients)


def ask_json(prompt: str, schema: dict, system_prompt: str = SYSTEM_PROMPT) -> dict:
    """One question to Claude, without tools, answered with that JSON schema."""
    AGENT_CWD.mkdir(parents=True, exist_ok=True)
    options = ClaudeAgentOptions(
        system_prompt=system_prompt,
        max_turns=3,
        cwd=str(AGENT_CWD),
        setting_sources=[],
        allowed_tools=[],
        output_format={"type": "json_schema", "schema": schema},
    )

    async def _run() -> dict:
        # Close query()'s generator inside this same loop (see diet_generator._call_agent_for_day).
        messages = query(prompt=prompt, options=options)
        try:
            async for message in messages:
                if isinstance(message, ResultMessage):
                    if message.is_error or message.structured_output is None:
                        raise RuntimeError(f"Respuesta fallida: {message.result}")
                    return message.structured_output
            raise RuntimeError("Sin respuesta del agente")
        finally:
            await messages.aclose()

    return anyio.run(_run)


def quick_recipe(meal_name: str, ingredients: list[dict]) -> dict:
    """Title, minutes and a few short steps for a meal whose ingredients are already fixed."""
    prompt = (
        f"Comida: {meal_name}\nIngredientes (gramos en crudo):\n{_ingredients_text(ingredients)}\n"
        "Propon un plato con estos ingredientes: titulo corto, minutos y 3-5 pasos breves."
    )
    return ask_json(prompt, QUICK_RECIPE_SCHEMA)


def full_recipe(title: str, ingredients: list[dict], steps: list[str]) -> dict:
    """Detailed steps, tips and how to keep it (tuppers) for a dish."""
    prompt = (
        f"Plato: {title}\nIngredientes (gramos en crudo):\n{_ingredients_text(ingredients)}\n"
        + (f"Version rapida ya dada:\n{json.dumps(steps, ensure_ascii=False)}\n" if steps else "")
        + "Escribe la receta completa: pasos detallados, 2-4 trucos y como guardarla "
        "(nevera, tupper, congelar y recalentar)."
    )
    return ask_json(prompt, FULL_RECIPE_SCHEMA)


def save_recipe(title: str, minutes: int | None, steps: list[str]) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO recipes (title, minutes, steps) VALUES (%s, %s, %s) RETURNING id",
            (title, minutes, Jsonb(steps)),
        )
        return cur.fetchone()[0]


def link_meal(diet_version_id: int, day_label: str, meal_name: str, recipe_id: int) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO meal_recipes (diet_version_id, day_label, meal_name, recipe_id)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (diet_version_id, day_label, meal_name) DO UPDATE SET recipe_id = EXCLUDED.recipe_id
            """,
            (diet_version_id, day_label, meal_name, recipe_id),
        )


def get_recipe(recipe_id: int) -> dict[str, Any] | None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, title, minutes, steps, full_recipe FROM recipes WHERE id = %s", (recipe_id,))
        row = cur.fetchone()
    if row is None:
        return None
    return {"id": row[0], "title": row[1], "minutes": row[2], "steps": row[3], "full": row[4]}


def meal_recipe_id(diet_version_id: int, day_label: str, meal_name: str) -> int | None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT recipe_id FROM meal_recipes"
            " WHERE diet_version_id = %s AND day_label = %s AND meal_name = %s",
            (diet_version_id, day_label, meal_name),
        )
        row = cur.fetchone()
    return row[0] if row else None


def save_full(recipe_id: int, full: dict) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE recipes SET full_recipe = %s WHERE id = %s", (Jsonb(full), recipe_id))


def meal_ingredients(diet_version_id: int, day_label: str, meal_name: str) -> list[dict]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT food_item, quantity_grams FROM diet_meals
            WHERE diet_version_id = %s AND day_label = %s AND meal_name = %s ORDER BY id
            """,
            (diet_version_id, day_label, meal_name),
        )
        return [{"food_item": r[0], "quantity_grams": float(r[1])} for r in cur.fetchall()]
