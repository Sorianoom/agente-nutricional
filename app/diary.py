"""The diary: what is planned for each meal, what was eaten, and everything «Hoy» shows.

The plan of a day is the nutritionist's (Día 1 = lunes) unless the user put a proposal in its place
(table day_plans). What was eaten lives in diet_versions/diet_meals, one version per day.
"""

import json
import re
from datetime import date, datetime

from app import closures, recipes
from app.compensation import get_active_compensation
from app.db import get_connection
from app.food_icons import DEFAULT, icon_for
from app.food_matching import find_matching_food
from app.profile import MACROS, get_user_profile, target_for

# meal: usual hour, and until when it is the next one to eat
SCHEDULE = {
    "desayuno": ("8:30", 12),
    "comida": ("14:30", 17),
    "merienda": ("18:00", 20),
    "cena": ("21:30", 24),
}
MEALS = tuple(SCHEDULE)
EXTRA = "extra"
LOGGED_SOURCES = ("manual", "generado")  # versions that are eaten days, not the nutritionist's plans

WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre")  # fmt: skip


def date_long(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()].capitalize()}, {day.day} de {MONTHS[day.month - 1]}"


# ---------- Dishes: the same shape for the plan, a proposal and what was eaten ----------


def _short(food: str) -> str:
    """«Pollo, pechuga, solomillo» → «Pollo»."""
    return re.split(r",|/|\(| o ", food)[0].strip()


def _main_items(items: list[dict]) -> list[dict]:
    """The two foods that name a dish: the ones with most energy, leaving oils and spices out."""
    main = [i for i in items if i["icon"] not in ("bottle", "jar")] or items
    main = sorted(main, key=lambda i: -(i.get("kcal") or 0))[:2]
    return sorted(main, key=lambda i: i["icon"] == "bread")  # «lomo con pan», not «pan con lomo»


def _dish(meal: str, items: list[dict], title: str | None = None, **extra) -> dict:
    main = _main_items(items)
    names = list(dict.fromkeys(_short(i["food"]) for i in main))
    if len(names) > 1:
        names[1:] = [names[1][:1].lower() + names[1][1:]]
    totals = {key: sum(i.get(key) or 0 for i in items) for key in MACROS}
    return {
        "meal": meal,
        "title": title or " con ".join(names),
        "icon": main[0]["icon"] if main else DEFAULT,
        "items": items,
        "minutes": None,
        "steps": [],
        "extras": [],
        "recipe_id": None,
        "full": None,
        "source": None,
        **totals,
        **extra,
    }


def _measure(item: dict) -> str:
    """Household measure of an ingredient: «≈ 2 filetes»."""
    if not item.get("unit_grams") or not item.get("unit_name"):
        return ""
    count = round(item["quantity_grams"] / item["unit_grams"] * 2) / 2
    if count < 0.5:
        return ""
    whole, half = int(count), "½" if count % 1 else ""
    return f"≈ {whole or ''}{half} {item['unit_name'] if count <= 1 else item['unit_plural']}"


def dish_from_proposal(meal: dict) -> dict:
    """A dish as Claude and the generator leave it (see diet_generator._resolve_meal)."""
    items = []
    for ing in meal["ingredients"]:
        icon = icon_for(ing["food_item"])
        items.append(
            {
                "food": ing["food_item"],
                "grams": ing["quantity_grams"],
                "food_id": ing["matched_food_id"],
                "icon": icon if icon != DEFAULT else icon_for(ing.get("product") or ""),
                "unmatched": not ing["verified"],
                "measure": _measure(ing),
                "raw": bool(ing.get("raw_weight")),
                "fixed": bool(ing.get("fixed")),
                **{key: ing[key] for key in MACROS},
            }
        )
    keep = ("minutes", "steps", "extras", "recipe_id")
    return _dish(meal["meal_name"], items, meal["title"], **{k: meal[k] for k in keep if meal.get(k)})


# ---------- Plans ----------


def _plan_version(day: date) -> tuple[int, date] | None:
    """The nutritionist's plan in force that day, or else the latest one before it."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT id, valid_from FROM diet_versions
                WHERE source_pdf_filename <> ALL(%s) AND valid_from <= %s
                ORDER BY (valid_to IS NULL OR valid_to >= %s) DESC, valid_from DESC
                LIMIT 1
                """,
            (list(LOGGED_SOURCES), day, day),
        )
        return cur.fetchone()


def get_plan_week(day: date) -> list[dict]:
    """The nutritionist's week: seven days with their dishes, Monday first. Empty without a plan."""
    version = _plan_version(day)
    if version is None:
        return []
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT dm.day_label, dm.meal_name, dm.food_item, dm.quantity_grams, dm.matched_food_id,
                       f.category, dm.quantity_grams / 100.0 * f.kcal_100g,
                       dm.quantity_grams / 100.0 * f.protein_100g, dm.quantity_grams / 100.0 * f.carbs_100g,
                       dm.quantity_grams / 100.0 * f.fat_100g
                FROM diet_meals dm LEFT JOIN foods f ON f.id = dm.matched_food_id
                WHERE dm.diet_version_id = %s
                ORDER BY dm.id
                """,
            (version[0],),
        )
        rows = cur.fetchall()
        cur.execute(
            "SELECT mr.day_label, mr.meal_name, r.id, r.title, r.minutes, r.steps, r.full_recipe "
            "FROM meal_recipes mr JOIN recipes r ON r.id = mr.recipe_id WHERE mr.diet_version_id = %s",
            (version[0],),
        )
        written = {(r[0], r[1]): r[2:] for r in cur.fetchall()}
    foods: dict[tuple[str, str], list[dict]] = {}
    for label, meal, food, grams, food_id, category, *macros in rows:
        foods.setdefault((label, meal), []).append(
            {
                "food": food,
                "grams": float(grams),
                "food_id": food_id,
                "icon": icon_for(food, category),
                "unmatched": macros[0] is None,
                **{key: float(value or 0) for key, value in zip(MACROS, macros, strict=True)},
            }
        )
    week = []
    for number, name in enumerate(WEEKDAYS, 1):
        label = f"Dia {number}"
        meals = {}
        for meal in MEALS:
            if (label, meal) not in foods:
                continue
            extra = {"source": {"version_id": version[0], "day_label": label}}
            if recipe := written.get((label, meal)):
                extra |= dict(zip(("recipe_id", "title", "minutes", "steps", "full"), recipe, strict=True))
            meals[meal] = _dish(meal, foods[(label, meal)], **extra)
        week.append(
            {
                "number": number,
                "name": name.capitalize(),
                "letter": closures.WEEKDAY_LETTERS[number - 1],
                "plan_from": version[1],
                "meals": meals,
                "totals": {key: sum(dish[key] for dish in meals.values()) for key in MACROS},
            }
        )
    return week


def get_plan_day(day: date) -> dict | None:
    week = get_plan_week(day)
    return week[day.weekday()] if week else None


def get_day_plan(day: date) -> dict[str, dict]:
    """The proposal the user put in place of the plan for that day, by meal (as the generator gave it)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT meals FROM day_plans WHERE day = %s", (day,))
        row = cur.fetchone()
    return {meal["meal_name"]: meal for meal in row[0]} if row else {}


def save_day_plan(day: date, meals: list[dict]) -> None:
    """Put these dishes in the day; meals of an earlier proposal that are not here stay."""
    for meal in meals:
        if meal.get("steps") and not meal.get("recipe_id"):
            meal["recipe_id"] = recipes.save_recipe(meal["title"], meal.get("minutes"), meal["steps"])
    plan = get_day_plan(day) | {meal["meal_name"]: meal for meal in meals}
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO day_plans (day, meals) VALUES (%s, %s) "
            "ON CONFLICT (day) DO UPDATE SET meals = EXCLUDED.meals, updated_at = now()",
            (day, json.dumps(list(plan.values()), ensure_ascii=False)),
        )


def clear_day_plan(day: date) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM day_plans WHERE day = %s", (day,))


def planned_dishes(day: date) -> dict[str, dict]:
    plan = get_plan_day(day)
    dishes = dict(plan["meals"]) if plan else {}
    for name, meal in get_day_plan(day).items():
        dish = dish_from_proposal(meal)
        if dish["recipe_id"]:
            dish["full"] = (recipes.get_recipe(dish["recipe_id"]) or {}).get("full")
        dishes[name] = dish
    return dishes


# ---------- What was eaten ----------


def eaten_on(day: date) -> dict:
    """Foods logged for a day, with the macros of each one and the totals."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT dm.id, dm.meal_name, dm.food_item, dm.quantity_grams, f.category,
                   dm.quantity_grams / 100.0 * f.kcal_100g, dm.quantity_grams / 100.0 * f.protein_100g,
                   dm.quantity_grams / 100.0 * f.carbs_100g, dm.quantity_grams / 100.0 * f.fat_100g
            FROM diet_versions dv
            JOIN diet_meals dm ON dm.diet_version_id = dv.id
            LEFT JOIN foods f ON f.id = dm.matched_food_id
            WHERE dv.valid_from = %s AND dv.valid_to = %s
            ORDER BY dm.id
            """,
            (day, day),
        )
        rows = cur.fetchall()
    items = []
    for item_id, meal, food, grams, category, *macros in rows:
        item = {
            "id": item_id,
            "meal": meal,
            "food": food,
            "grams": float(grams),
            "icon": icon_for(food, category),
        }
        if macros[0] is None:
            item["unmatched"] = True
        else:
            item |= {key: round(float(value or 0), 1) for key, value in zip(MACROS, macros, strict=True)}
        items.append(item)
    totals = {key: round(sum(item.get(key, 0) for item in items), 1) for key in MACROS}
    return {"date": day.isoformat(), "items": items, "totals": totals}


def today_version() -> int:
    today = date.today()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM diet_versions WHERE valid_from = %s AND valid_to = %s", (today, today))
        row = cur.fetchone()
        if row is not None:
            return row[0]
        cur.execute(
            "INSERT INTO diet_versions (source_pdf_filename, valid_from, valid_to) "
            "VALUES ('manual', %s, %s) RETURNING id",
            (today, today),
        )
        return cur.fetchone()[0]


def log_items(meal: str, items: list[dict]) -> int:
    """Log foods ({food, grams, food_id}) in today's diary. Returns today's version."""
    version_id = today_version()
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(
            """
                INSERT INTO diet_meals
                    (diet_version_id, day_label, meal_name, food_item, quantity_grams, matched_food_id)
                VALUES (%s, 'dia', %s, %s, %s, %s)
                """,
            [(version_id, meal, i["food"], i["grams"], i["food_id"]) for i in items],
        )
    return version_id


def add_food(food: str, grams: float, meal: str = EXTRA) -> None:
    """Log one food by name (what Nutri does once the user confirms)."""
    match = find_matching_food(food)
    log_items(meal, [{"food": food, "grams": grams, "food_id": match["id"] if match else None}])


def eat_planned(meal: str) -> bool:
    """«Lo he comido»: log the planned dish as it is. False if there is no plan or it is already logged."""
    today = date.today()
    dish = planned_dishes(today).get(meal)
    if dish is None or any(item["meal"] == meal for item in eaten_on(today)["items"]):
        return False
    version_id = log_items(meal, dish["items"])
    if dish["recipe_id"]:
        recipes.link_meal(version_id, "dia", meal, dish["recipe_id"])
    return True


def set_grams(item_id: int, grams: float) -> bool:
    """Correct the grams of something eaten today; 0 removes it."""
    today = date.today()
    mine = "AND diet_version_id IN (SELECT id FROM diet_versions WHERE valid_from = %s AND valid_to = %s)"
    with get_connection() as conn, conn.cursor() as cur:
        if grams > 0:
            cur.execute(
                f"UPDATE diet_meals SET quantity_grams = %s WHERE id = %s {mine}",
                (grams, item_id, today, today),
            )
        else:
            cur.execute(f"DELETE FROM diet_meals WHERE id = %s {mine}", (item_id, today, today))
        return cur.rowcount == 1


# ---------- «Hoy» ----------


def _next_meal(slots: list[dict], hour: int) -> dict | None:
    """The meal to eat now: the first one planned, not logged, whose time has not passed."""
    return next(
        (
            s
            for s in slots
            if s["dish"] and not s["items"] and s["name"] in SCHEDULE and hour < SCHEDULE[s["name"]][1]
        ),
        None,
    )


def get_today_view(now: datetime | None = None, open_meal: str = "", just_logged: str = "") -> dict:
    now = now or datetime.now()
    today = now.date()
    eaten, planned, target = eaten_on(today), planned_dishes(today), target_for(today)
    names = [*MEALS, *([EXTRA] if any(i["meal"] == EXTRA for i in eaten["items"]) else [])]
    slots = []
    for name in names:
        items = [i for i in eaten["items"] if i["meal"] == name]
        dish = planned.get(name)
        shown = _dish(name, items) if items else dish
        slots.append(
            {
                "name": name,
                "hour": SCHEDULE.get(name, ("", 0))[0],
                "items": items,
                "dish": dish,
                "kcal": round(shown["kcal"]) if shown else None,
                "icon": shown["icon"] if shown else DEFAULT,
                "open": name == open_meal,
                "just_logged": name == just_logged,
            }
        )
    totals = eaten["totals"]
    macros = [
        {
            "label": label,
            "value": round(totals[key]),
            "target": round(target[key]) if target else None,
            "pct": round(min(100, totals[key] / target[key] * 100)) if target and target[key] else 0,
        }
        for key, label in (("protein_g", "Proteína"), ("carbs_g", "Hidratos"), ("fat_g", "Grasa"))
    ]
    compensation = get_active_compensation(today)
    return {
        "date_long": date_long(today),
        "has_profile": get_user_profile() is not None,
        "target": target,
        "totals": totals,
        "remaining_kcal": round(target["kcal"] - totals["kcal"]) if target else None,
        "slots": slots,
        "next": _next_meal(slots, now.hour),
        "all_logged": all(slot["items"] for slot in slots if slot["dish"]) and bool(eaten["items"]),
        "macros": macros,
        "unmatched": [i["food"] for i in eaten["items"] if i.get("unmatched")],
        "compensation": round(-compensation["kcal_delta"] / compensation["days_total"])
        if compensation
        else None,
        "closing": closures.get_view(today),
        "within": bool(target) and closures.within_tolerance(totals, target),
    }
