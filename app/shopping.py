"""Weekly shopping list: the days the user adds, ingredients summed and grouped by supermarket section.

Days come from Generar dieta («Añadir a la lista de la compra») or the nutritionist's plan week.
An ingredient is the same item when it is the same catalogue product; otherwise, the same name.
"""

import json
import unicodedata
from datetime import date

from app.db import get_connection

# Mercadona's catalogue categories, grouped in the order you walk the shop.
SECTIONS: list[tuple[str, tuple[str, ...]]] = [
    (
        "Fruta y verdura",
        ("Fruta", "Fruta variada", "Fruta y verdura", "Verdura", "Lechuga y ensalada preparada", "Naranja"),
    ),
    (
        "Carne",
        (
            "Aves y pollo",
            "Carne",
            "Cerdo",
            "Conejo y cordero",
            "Vacuno",
            "Hamburguesas y picadas",
            "Empanados y elaborados",
            "Bacón y salchichas",
        ),
    ),
    (
        "Pescado y marisco",
        ("Pescado", "Pescado fresco", "Marisco", "Berberechos y mejillones", "Salazones y ahumados"),
    ),
    (
        "Charcutería y quesos",
        (
            "Aves y jamón cocido",
            "Jamón serrano",
            "Embutido",
            "Embutido curado",
            "Chopped y mortadela",
            "Paté y sobrasada",
            "Queso curado, semicurado y tierno",
            "Queso lonchas, rallado y en porciones",
            "Queso untable, fresco y especialidades",
        ),
    ),
    (
        "Huevos, leche y yogures",
        (
            "Huevos",
            "Leche y bebidas vegetales",
            "Mantequilla y margarina",
            "Bífidus",
            "Yogures desnatados",
            "Yogures griegos",
            "Yogures líquidos",
            "Yogures naturales y sabores",
            "Yogures y postres infantiles",
            "Postres de soja",
            "Flan y natillas",
            "Gelatina y otros postres",
        ),
    ),
    (
        "Panadería",
        (
            "Pan de horno",
            "Pan de molde y otras especialidades",
            "Pan tostado y rallado",
            "Picos, rosquilletas y picatostes",
            "Tortitas",
            "Bollería de horno",
            "Bollería envasada",
        ),
    ),
    ("Arroz, legumbres y pasta", ("Arroz", "Arroz y pasta", "Legumbres", "Pasta y fideos")),
    (
        "Desayuno y cereales",
        (
            "Cereales",
            "Galletas",
            "Cacao soluble y chocolate a la taza",
            "Mermelada y miel",
            "Café cápsula y monodosis",
            "Café molido y en grano",
            "Café soluble y otras bebidas",
            "Té e infusiones",
        ),
    ),
    (
        "Conservas, aceite y salsas",
        (
            "Atún y otras conservas de pescado",
            "Conservas de verdura y frutas",
            "Melocotón y piña",
            "Tomate",
            "Tomate y otros sabores",
            "Aceite, vinagre y sal",
            "Especias",
            "Mayonesa, ketchup y mostaza",
            "Otras salsas",
            "Aceitunas y encurtidos",
            "Sopa y caldo",
            "Gazpacho y cremas",
            "Harina y preparado repostería",
            "Azúcar y edulcorante",
        ),
    ),
    (
        "Frutos secos y picoteo",
        (
            "Frutos secos y fruta desecada",
            "Patatas fritas y snacks",
            "Chocolate",
            "Chicles y caramelos",
            "Golosinas",
            "Turrones",
        ),
    ),
    ("Congelados", ("Carne congelada", "Pescado congelado", "Rebozados", "Pizzas", "Helados")),
    ("Platos preparados", ("Listo para Comer", "Platos preparados calientes", "Platos preparados fríos")),
]
SECTION_OF = {category: name for name, categories in SECTIONS for category in categories}
OTHER = "Otros"
UNKNOWN = "Sin datos del catálogo"
ORDER = [name for name, _ in SECTIONS] + [OTHER, UNKNOWN]


def add_day(label: str, meals: list[dict]) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO shopping_days (label, meals) VALUES (%s, %s) RETURNING id",
            (label, json.dumps(meals, ensure_ascii=False)),
        )
        return cur.fetchone()[0]


def days() -> list[dict]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, label, meals, created_at FROM shopping_days ORDER BY id")
        return [{"id": r[0], "label": r[1], "meals": r[2], "created_at": r[3]} for r in cur.fetchall()]


def remove_day(day_id: int) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM shopping_days WHERE id = %s", (day_id,))


def clear() -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM shopping_days")


def plan_week() -> list[dict]:
    """The current nutritionist plan as 7 days of meals (one shopping day each)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, valid_from FROM diet_versions "
            "WHERE source_pdf_filename NOT IN ('generado', 'manual') "
            "AND valid_from <= %s ORDER BY valid_from DESC LIMIT 1",
            (date.today(),),
        )
        row = cur.fetchone()
        if row is None:
            return []
        version_id, valid_from = row
        cur.execute(
            "SELECT day_label, meal_name, food_item, quantity_grams, matched_food_id FROM diet_meals "
            "WHERE diet_version_id = %s ORDER BY day_label, id",
            (version_id,),
        )
        by_day: dict[str, dict[str, list]] = {}
        for day_label, meal_name, food, grams, food_id in cur.fetchall():
            by_day.setdefault(day_label, {}).setdefault(meal_name, []).append(
                {"food_item": food, "quantity_grams": float(grams), "matched_food_id": food_id}
            )
    return [
        {
            "label": f"Plan de la nutricionista · {day_label} (desde {valid_from:%d/%m})",
            "meals": [{"meal_name": m, "ingredients": items} for m, items in meals.items()],
        }
        for day_label, meals in by_day.items()
    ]


def _key(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def build_list(day_list: list[dict] | None = None) -> list[dict]:
    """[{section, items: [{name, grams, units, count}]}] in shop order; each product appears once."""
    day_list = days() if day_list is None else day_list
    items: dict[str, dict] = {}
    for day in day_list:
        for meal in day["meals"]:
            for ing in meal.get("ingredients") or [meal]:
                grams = float(ing.get("quantity_grams") or 0)
                if grams <= 0:
                    continue
                food_id = ing.get("matched_food_id")
                key = f"id:{food_id}" if food_id else f"name:{_key(ing['food_item'])}"
                item = items.setdefault(
                    key,
                    {"food_id": food_id, "name": ing["food_item"], "grams": 0.0, "count": 0, "unit": None},
                )
                item["grams"] += grams
                item["count"] += 1
                if ing.get("unit_grams") and ing.get("unit_name") and not item["unit"]:
                    item["unit"] = {k: ing[k] for k in ("unit_name", "unit_plural", "unit_grams")}
    ids = [i["food_id"] for i in items.values() if i["food_id"]]
    catalogue: dict[int, tuple[str, str | None]] = {}
    if ids:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT id, name, category FROM foods WHERE id = ANY(%s)", (ids,))
            catalogue = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    sections: dict[str, list] = {}
    for item in items.values():
        if item["food_id"] in catalogue:
            product, category = catalogue[item["food_id"]]
            item["product"] = product
            section = SECTION_OF.get(category or "", OTHER)
        else:
            item["product"] = None
            section = UNKNOWN
        if item["unit"]:
            item["units"] = round(item["grams"] / item["unit"]["unit_grams"] * 2) / 2
        item["grams"] = round(item["grams"])
        sections.setdefault(section, []).append(item)
    return [
        {"section": name, "items": sorted(sections[name], key=lambda i: _key(i["product"] or i["name"]))}
        for name in ORDER
        if name in sections
    ]
