import json
import tempfile
from pathlib import Path

import anyio
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

from app import preferences
from app.db import get_connection
from app.food_matching import alias_food_with_cursor, candidate_foods_with_cursor, find_matching_food

MACRO_KEYS = ("kcal", "protein_g", "carbs_g", "fat_g")
MEAL_NAMES = ("desayuno", "comida", "merienda", "cena")

MAX_ATTEMPTS = 5

# cwd fuera del proyecto: evita heredar hooks/skills de Claude Code de este
# repo, que si no multiplican por ~9x los tokens de cada llamada.
AGENT_CWD = Path(tempfile.gettempdir()) / "agentenutricional_diet_generator"

INGREDIENT_SCHEMA = {
    "type": "object",
    "properties": {
        "food_item": {"type": "string"},
        "quantity_grams": {"type": "number"},
        # Household measure for countable things (rebanada 30 g, huevo 60 g); "" and 0 if none.
        "unit_name": {"type": "string"},
        "unit_plural": {"type": "string"},
        "unit_grams": {"type": "number"},
        # True when the weight is raw and changes when cooked (arroz, pasta, legumbres, carne, pescado).
        "raw_weight": {"type": "boolean"},
    },
    "required": ["food_item", "quantity_grams", "unit_name", "unit_plural", "unit_grams", "raw_weight"],
    "additionalProperties": False,
}

# A meal is a real dish: a few ingredients with grams plus a quick recipe.
MEAL_PROPOSAL_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "minutes": {"type": "integer"},
        "ingredients": {"type": "array", "items": INGREDIENT_SCHEMA, "minItems": 1, "maxItems": 8},
        "steps": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 6},
        "extras": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
    },
    "required": ["title", "minutes", "ingredients", "steps", "extras"],
    "additionalProperties": False,
}

DISH_RULES = (
    "Cada comida es un plato real y cocinable: titulo corto, minutos de preparacion, "
    "2-6 ingredientes (nombre de producto de supermercado espanol y gramos en crudo; "
    "aceite y salsas con gramos si aportan calorias; sal, ajo, especias y hierbas no van en la "
    "lista: van en extras y en los pasos) y 3-5 pasos breves en imperativo, sin gramos en los pasos "
    "(las cantidades se ajustan despues). Para cada ingrediente contable da su medida casera "
    "(unit_name/unit_plural/unit_grams, p. ej. rebanada/rebanadas/30, huevo/huevos/60, "
    "loncha/lonchas/15, cucharada/cucharadas/10 para el aceite; vacio y 0 si no aplica) y "
    "raw_weight=true si el peso es en crudo y cambia al cocinar (arroz, pasta, legumbres, carne, "
    "pescado, patata). Usa ingredientes que combinen y un plato que alguien cocinaria de verdad. "
    "Ajusta los gramos de los ingredientes para cuadrar los macros."
)


def _build_day_schema(meal_names: tuple) -> dict:
    return {
        "type": "object",
        "properties": {name: MEAL_PROPOSAL_SCHEMA for name in meal_names},
        "required": list(meal_names),
        "additionalProperties": False,
    }


def within_tolerance(real: dict, target: dict, pct: float = 0.05) -> bool:
    for key in MACRO_KEYS:
        target_value = target[key]
        if target_value == 0:
            if real[key] != 0:
                return False
            continue
        deviation = abs(real[key] - target_value) / target_value
        if deviation > pct:
            return False
    return True


PICK_SCHEMA = {
    "type": "object",
    "properties": {
        "picks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ingredient": {"type": "string"},
                    "product_id": {"type": ["integer", "null"]},
                },
                "required": ["ingredient", "product_id"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["picks"],
    "additionalProperties": False,
}


def _call_agent_for_picks(candidates: dict[str, list[dict]]) -> dict:
    AGENT_CWD.mkdir(parents=True, exist_ok=True)
    options = ClaudeAgentOptions(
        system_prompt=(
            "Emparejas ingredientes de recetas con productos de un catalogo de supermercado. "
            "Para cada ingrediente elige el product_id que es ese mismo alimento en el estado "
            "en que se pesa (en crudo, salvo que el ingrediente diga cocido, en conserva, etc.; "
            "las kcal por 100 g ayudan a distinguirlo). Si ningun candidato es ese alimento, null."
        ),
        max_turns=2,
        cwd=str(AGENT_CWD),
        setting_sources=[],
        allowed_tools=[],
        output_format={"type": "json_schema", "schema": PICK_SCHEMA},
    )
    lines = []
    for name, foods in candidates.items():
        lines.append(f"Ingrediente: {name}")
        lines += [
            f"  - id {f['id']}: {f['name']} ({round(f['kcal_100g'])} kcal, P {f['protein_100g']:g}, "
            f"H {f['carbs_100g']:g}, G {f['fat_100g']:g} por 100 g)"
            for f in foods
        ]
    prompt = "\n".join(lines)

    async def _run() -> dict:
        messages = query(prompt=prompt, options=options)
        try:
            async for message in messages:
                if isinstance(message, ResultMessage):
                    if message.is_error or message.structured_output is None:
                        raise RuntimeError(f"Emparejado fallido: {message.result}")
                    return message.structured_output
            raise RuntimeError("Sin respuesta del agente")
        finally:
            await messages.aclose()

    return anyio.run(_run)


_PICKED: dict[str, dict | None] = {}


def resolve_names(names: list[str], progress=None) -> dict[str, dict | None]:
    """Catalogue product for each ingredient name.

    Reviewed aliases win. Otherwise Claude picks among the closest products (similarity alone
    confuses «skyr» with «sidra» or raw rice with cooked). Picks are remembered while the app runs.
    """
    result: dict[str, dict | None] = {}
    pending: dict[str, list[dict]] = {}
    with get_connection() as conn, conn.cursor() as cur:
        for name in dict.fromkeys(names):
            key = name.strip().lower()
            if key in _PICKED:
                result[name] = _PICKED[key]
                continue
            food = alias_food_with_cursor(cur, name)
            if food is not None:
                result[name] = food
                continue
            candidates = candidate_foods_with_cursor(cur, name)
            if candidates:
                pending[name] = candidates
            else:
                result[name] = None
    if pending:
        if progress:
            known = len(result)
            progress(
                "Eligiendo productos del supermercado",
                f"{known} ingredientes ya conocidos; Claude elige el producto exacto (crudo, cocido…) "
                f"de {len(pending)}: {', '.join(list(pending)[:6])}{'…' if len(pending) > 6 else ''}",
            )
        picks = {p["ingredient"]: p["product_id"] for p in _call_agent_for_picks(pending)["picks"]}
        for name, candidates in pending.items():
            by_id = {f["id"]: f for f in candidates}
            food = by_id.get(picks.get(name))
            _PICKED[name.strip().lower()] = food
            result[name] = food
    return result


def _ingredient_names(proposals: list[dict]) -> list[str]:
    return [i["food_item"] for proposal in proposals for i in proposal.get("ingredients", [proposal])]


def _resolve_ingredient(food_item: str, quantity_grams: float, foods: dict | None = None) -> dict:
    match = foods.get(food_item) if foods is not None else find_matching_food(food_item)
    if match is None:
        return {
            "food_item": food_item,
            "quantity_grams": quantity_grams,
            "matched_food_id": None,
            "verified": False,
            "kcal": 0.0,
            "protein_g": 0.0,
            "carbs_g": 0.0,
            "fat_g": 0.0,
        }
    factor = quantity_grams / 100.0
    return {
        "food_item": food_item,
        "quantity_grams": quantity_grams,
        "matched_food_id": match["id"],
        "product": match.get("name"),
        "verified": True,
        "kcal": match["kcal_100g"] * factor,
        "protein_g": match["protein_100g"] * factor,
        "carbs_g": match["carbs_100g"] * factor,
        "fat_g": match["fat_100g"] * factor,
    }


def _resolve_meal(meal_name: str, proposal: dict, foods: dict | None = None) -> dict:
    """A dish ({title, minutes, ingredients, steps}) or a single food ({food_item, quantity_grams}).

    Macros always come from the catalogue, ingredient by ingredient; the meal adds them up.
    """
    if "ingredients" in proposal:
        raw = proposal["ingredients"]
        title = proposal.get("title") or ", ".join(i["food_item"] for i in raw)
    else:
        raw = [{"food_item": proposal["food_item"], "quantity_grams": proposal["quantity_grams"]}]
        title = proposal["food_item"]
    ingredients = [
        {
            **_resolve_ingredient(i["food_item"], i["quantity_grams"], foods),
            "fixed": bool(i.get("fixed")),
            **{k: i[k] for k in ("unit_name", "unit_plural", "unit_grams", "raw_weight") if i.get(k)},
        }
        for i in raw
    ]
    meal = {
        "meal_name": meal_name,
        "title": title,
        "minutes": proposal.get("minutes"),
        "steps": list(proposal.get("steps") or []),
        "extras": list(proposal.get("extras") or []),
        "ingredients": ingredients,
        # Kept for single-food views and older callers.
        "food_item": title,
        "quantity_grams": sum(i["quantity_grams"] for i in ingredients),
        "matched_food_id": ingredients[0]["matched_food_id"] if len(ingredients) == 1 else None,
        "verified": all(i["verified"] for i in ingredients),
    }
    meal.update({key: sum(i[key] for i in ingredients) for key in MACRO_KEYS})
    return meal


def _round_grams(grams: float) -> float:
    # Round to 5 g from 20 g up (45 g, not 46 g); small amounts (oil, nuts) to the gram.
    return float(round(grams / 5) * 5) if grams >= 20 else float(round(grams))


def fine_tune(meals: list, target: dict, scale: dict | None = None, passes: int = 40) -> list:
    """Adjust the grams of the dishes' ingredients so the day hits the target macros.

    Claude picks the dishes and rough amounts; this does the arithmetic it is bad at. Each tunable
    ingredient (in the catalogue and not fixed, like a craving) moves within 50-160 % of Claude's
    amount, minimising the squared relative error of kcal, protein, carbs and fat (coordinate descent).
    scale: what the error is relative to (the whole day's target when tuning only some of its meals).
    """
    scale = scale or target
    per_gram = {}
    tunable = []
    for m, meal in enumerate(meals):
        for i, ing in enumerate(meal.get("ingredients") or []):
            if ing.get("verified") and not ing.get("fixed") and ing["quantity_grams"] > 0:
                per_gram[(m, i)] = {k: ing[k] / ing["quantity_grams"] for k in MACRO_KEYS}
                tunable.append((m, i, ing["quantity_grams"]))
    if not tunable:
        return meals
    grams = {(m, i): g for m, i, g in tunable}
    weights = {k: 1 / (scale[k] ** 2) if scale[k] else 0 for k in MACRO_KEYS}
    totals = _day_totals(meals)
    for _ in range(passes):
        for m, i, g0 in tunable:
            rate = per_gram[(m, i)]
            rest = {k: totals[k] - rate[k] * grams[(m, i)] for k in MACRO_KEYS}
            num = sum(weights[k] * (target[k] - rest[k]) * rate[k] for k in MACRO_KEYS)
            den = sum(weights[k] * rate[k] ** 2 for k in MACRO_KEYS)
            if den == 0:
                continue
            new = min(max(num / den, 0.5 * g0), 1.6 * g0)
            totals = {k: rest[k] + rate[k] * new for k in MACRO_KEYS}
            grams[(m, i)] = new
    tuned = []
    for m, meal in enumerate(meals):
        ingredients = []
        for i, ing in enumerate(meal.get("ingredients") or []):
            if (m, i) in grams:
                g = _round_grams(grams[(m, i)])
                ing = {**ing, "quantity_grams": g, **{k: per_gram[(m, i)][k] * g for k in MACRO_KEYS}}
            ingredients.append(ing)
        if meal.get("ingredients"):
            meal = {
                **meal,
                "ingredients": ingredients,
                "quantity_grams": sum(i["quantity_grams"] for i in ingredients),
                **{k: sum(i[k] for i in ingredients) for k in MACRO_KEYS},
            }
        tuned.append(meal)
    return tuned


def _unmatched(meals: list) -> list[str]:
    """Ingredients (other than a craving) with no catalogue product: they would count as 0."""
    return [
        i["food_item"]
        for m in meals
        for i in m.get("ingredients", [])
        if not i["verified"] and not i.get("fixed")
    ]


def _day_totals(meals: list) -> dict:
    return {key: sum(meal[key] for meal in meals) for key in MACRO_KEYS}


def _craving_text(craving: dict | None) -> str:
    if not craving:
        return ""
    return (
        f"Obligatorio (antojo del usuario): incluye {craving['food_item']} "
        f"({round(float(craving['quantity_grams']))} g, estos gramos no se cambian) en la comida donde "
        "mejor encaje, dentro de un plato que lo acompane bien.\n"
    )


def _same_food(a: str, b: str) -> bool:
    """«Chocolate negro» and «Chocolate negro 70%» are the same craving: never add it twice."""
    a, b = a.strip().lower(), b.strip().lower()
    return a in b or b in a


def _craving_meal(proposal: dict, craving: dict, meal_names: tuple) -> str:
    """Where Claude put the craving; if it forgot, the snack (or the last meal) takes it."""
    for name in meal_names:
        for ingredient in proposal[name].get("ingredients", []):
            if _same_food(ingredient["food_item"], craving["food_item"]):
                return name
    return "merienda" if "merienda" in meal_names else meal_names[-1]


def _enforce_fixed(proposal: dict, item: dict) -> dict:
    """Make sure the dish has the fixed item with its exact grams, whatever Claude did with it."""
    ingredients = [dict(i) for i in proposal.get("ingredients", [])]
    for ingredient in ingredients:
        if _same_food(ingredient["food_item"], item["food_item"]):
            ingredient["quantity_grams"] = item["quantity_grams"]
            ingredient["fixed"] = True
            break
    else:
        ingredients.insert(0, {**item, "fixed": True})
    return {**proposal, "ingredients": ingredients}


def _call_agent_for_day(
    target: dict,
    goal: str,
    wish: str,
    previous_attempt_note: str,
    meal_names: tuple = MEAL_NAMES,
    craving: dict | None = None,
) -> dict:
    AGENT_CWD.mkdir(parents=True, exist_ok=True)
    options = ClaudeAgentOptions(
        system_prompt=(
            "Eres un asistente de nutricion que compone dietas variadas y "
            "realistas con productos de supermercado espanol. Ajusta las "
            "cantidades en gramos para acercarte lo maximo posible a las "
            "kcal y macros objetivo indicadas. " + DISH_RULES
        ),
        max_turns=3,
        cwd=str(AGENT_CWD),
        setting_sources=[],
        allowed_tools=[],
        output_format={"type": "json_schema", "schema": _build_day_schema(meal_names)},
    )
    prompt = (
        f"Objetivo para estas comidas: {json.dumps(target, ensure_ascii=False)}\n"
        f"Objetivo del usuario: {goal}\n"
        f"{preferences.prompt_text()}"
        f"{f'Peticion del usuario: {wish}' + chr(10) if wish else ''}"
        f"{_craving_text(craving)}"
        f"{previous_attempt_note}"
        f"Propon un plato para cada comida: {', '.join(meal_names)}."
    )

    async def _run() -> dict:
        # Cerramos explicitamente el generador async de query() dentro del
        # mismo loop de eventos que lo consume, en el propio bloque `finally`
        # de esta corutina. Si lo dejamos para que Python lo cierre por GC
        # (p.ej. porque generate_day() llama a esta funcion varias veces
        # seguidas en el mismo hilo, y cada llamada crea/cierra su propio
        # event loop via anyio.run()), el intento de aclose() puede caer en
        # un event loop distinto al que lo genero y fallar con
        # "RuntimeError: aclose(): asynchronous generator is already
        # running" — lo que ademas deja el subproceso de la CLI en un estado
        # que hace fallar la llamada SIGUIENTE con
        # is_error/structured_output=None sin texto de error. Confirmado
        # reproduciendo el fallo real (ver task-5-report.md) y verificando
        # que dos llamadas reales seguidas dejan de fallar con este cierre
        # explicito.
        messages = query(prompt=prompt, options=options)
        try:
            async for message in messages:
                if isinstance(message, ResultMessage):
                    if message.is_error or message.structured_output is None:
                        raise RuntimeError(f"Generacion de dieta fallida: {message.result}")
                    return message.structured_output
            raise RuntimeError("Sin respuesta del agente")
        finally:
            await messages.aclose()

    return anyio.run(_run)


def _kcal_line(totals: dict, target: dict) -> str:
    def pct(key: str) -> str:
        if not target[key]:
            return "—"
        value = round((totals[key] - target[key]) / target[key] * 100)
        return f"{value:+d} %" if value else "0 %"

    return (
        f"{totals['kcal']:.0f} de {target['kcal']:.0f} kcal ({pct('kcal')}) · P {pct('protein_g')} · "
        f"H {pct('carbs_g')} · G {pct('fat_g')}"
    )


def _say(progress, text: str, detail: str = "", level: str = "info") -> None:
    if progress:
        progress(text, detail, level)


def generate_day(
    target: dict,
    goal: str,
    wish: str = "",
    meal_names: tuple = MEAL_NAMES,
    craving: dict | None = None,
    eaten: dict | None = None,
    progress=None,
) -> dict:
    """Dishes for the given meals so that, with what is already `eaten`, the day hits its target.

    wish: what the user feels like, in their words. craving = {food_item, quantity_grams}: goes in with
    its exact grams. The totals returned are the whole day's.
    """
    eaten = eaten or dict.fromkeys(MACRO_KEYS, 0)
    left = {key: max(0.0, target[key] - eaten[key]) for key in MACRO_KEYS}
    note = why = ""
    substitution_asked = False
    meals: list = []
    totals: dict = {}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        _say(
            progress,
            "Claude está pensando los platos" + (f" (intento {attempt})" if attempt > 1 else ""),
            f"{', '.join(meal_names).capitalize()}: {left['kcal']:.0f} kcal, "
            f"{left['protein_g']:.0f} g de proteína, "
            f"{left['carbs_g']:.0f} g de hidratos y {left['fat_g']:.0f} g de grasa"
            + (f". Le pido que corrija: {why}" if why else ""),
        )
        proposal = _call_agent_for_day(left, goal, wish, note, meal_names, craving)
        if craving:
            place = _craving_meal(proposal, craving, meal_names)
            proposal[place] = _enforce_fixed(proposal[place], craving)
        titles = ", ".join(
            proposal[name].get("title", proposal[name].get("food_item", "")) for name in meal_names
        )
        _say(progress, "Platos elegidos", titles, "ok")
        _say(progress, "Buscando los ingredientes en el catálogo")
        names = _ingredient_names([proposal[name] for name in meal_names])
        foods = resolve_names(names, progress) if progress else resolve_names(names)
        _say(progress, "Ajustando los gramos para cuadrar los macros")
        meals = fine_tune([_resolve_meal(name, proposal[name], foods) for name in meal_names], left, target)
        totals = _day_totals([eaten, *meals])
        missing = _unmatched(meals)
        bad = preferences.violations(meals)
        ok = within_tolerance(totals, target)
        if bad:
            _say(progress, "Descarto platos con algo que no te va", preferences.violation_text(bad), "warn")
        if ok:
            _say(progress, "Cuadra dentro del ±5 %", _kcal_line(totals, target), "ok")
        else:
            _say(
                progress,
                "Todavía no cuadra",
                _kcal_line(totals, target) + ". Se lo pido otra vez a Claude.",
                "warn",
            )
        if missing:
            _say(progress, "Ingredientes sin datos en el catálogo", ", ".join(missing), "warn")
        # One extra try to swap ingredients the catalogue lacks (they would add no macros).
        if ok and ((not bad and (not missing or substitution_asked)) or attempt == MAX_ATTEMPTS):
            return {"meals": meals, "totals": totals, "within_tolerance": True, "attempts": attempt}
        note, reasons = "", []
        if bad:
            note += (
                "Has usado alimentos prohibidos por sus gustos o alergias: "
                + "; ".join(f"{v['ingredient']} en {v['meal']}" for v in bad)
                + ". Cambia esos platos por otros sin ellos.\n"
            )
            reasons.append("quitar " + ", ".join(dict.fromkeys(v["pref"] for v in bad)))
        if not ok:
            reasons.append("ajustar cantidades para cuadrar los macros")
            note += (
                "Tu propuesta anterior dio como resultado real "
                f"{json.dumps(_day_totals(meals), ensure_ascii=False)}, "
                f"que no cuadra con el objetivo dentro de un 5%. Ajusta los gramos de los ingredientes "
                f"para acercarte mas.\n"
            )
        if missing:
            substitution_asked = True
            note += f"No estan en el catalogo del supermercado: {', '.join(missing)}. Cambialos por otros.\n"
            reasons.append(f"cambiar {', '.join(missing)} (no están en el catálogo)")
        why = " y ".join(reasons)
    return {"meals": meals, "totals": totals, "within_tolerance": False, "attempts": MAX_ATTEMPTS}
