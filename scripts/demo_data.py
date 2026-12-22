"""Fill a LOCAL database with a fictional user, for development, screenshots and the demo.

Everything is invented: profile, measurements, the nutritionist's diets and the eaten days. Foods
are generic (no brands) with typical macros per 100 g and made-up prices. Nothing here calls Claude.

    POSTGRES_DB=nutricion_demo uv run python -m scripts.demo_data

It refuses to run against a database that is not on localhost, and it empties the tables first.
"""

import json
import os
import random
import sys
from datetime import date, timedelta

import psycopg

from app.db import get_connection
from app.migrate import migrate

# name, category, kcal, protein, carbs, fat (per 100 g)
FOODS = [
    ("Copos de avena", "Cereales", 372, 13.5, 58.7, 7.0),
    ("Pan integral", "Pan de molde y otras especialidades", 247, 10.0, 41.0, 3.4),
    ("Arroz basmati", "Arroz", 356, 8.0, 78.0, 0.9),
    ("Pasta integral", "Pasta y fideos", 348, 13.0, 64.0, 2.5),
    ("Patata", "Verdura", 77, 2.0, 17.0, 0.1),
    ("Boniato", "Verdura", 86, 1.6, 20.0, 0.1),
    ("Pechuga de pollo", "Aves y pollo", 110, 23.0, 0.0, 1.5),
    ("Pechuga de pavo", "Aves y pollo", 104, 24.0, 0.5, 0.9),
    ("Ternera magra", "Vacuno", 131, 21.0, 0.0, 5.0),
    ("Lomo de cerdo", "Cerdo", 152, 21.0, 0.0, 7.5),
    ("Salmón", "Pescado", 208, 20.0, 0.0, 13.6),
    ("Merluza", "Pescado", 71, 16.0, 0.0, 0.8),
    ("Atún al natural", "Atún y otras conservas de pescado", 103, 23.5, 0.0, 1.0),
    ("Huevo", "Huevos", 143, 12.6, 0.7, 9.5),
    ("Claras de huevo", "Huevos", 48, 11.0, 0.7, 0.2),
    ("Yogur natural proteico", "Yogures naturales y sabores", 63, 10.0, 4.0, 0.5),
    ("Queso fresco batido 0%", "Yogures desnatados", 46, 8.0, 3.5, 0.2),
    ("Leche semidesnatada", "Leche y bebidas vegetales", 46, 3.2, 4.7, 1.6),
    ("Queso curado", "Queso curado, semicurado y tierno", 402, 26.0, 0.5, 33.0),
    ("Plátano", "Fruta", 89, 1.1, 22.8, 0.3),
    ("Manzana", "Fruta", 52, 0.3, 13.8, 0.2),
    ("Fresas", "Fruta", 32, 0.7, 7.7, 0.3),
    ("Arándanos", "Fruta", 57, 0.7, 14.5, 0.3),
    ("Kiwi", "Fruta", 61, 1.1, 14.7, 0.5),
    ("Brócoli", "Verdura", 34, 2.8, 6.6, 0.4),
    ("Espinacas", "Verdura", 23, 2.9, 3.6, 0.4),
    ("Calabacín", "Verdura", 17, 1.2, 3.1, 0.3),
    ("Tomate", "Verdura", 18, 0.9, 3.9, 0.2),
    ("Lechuga", "Verdura", 15, 1.4, 2.9, 0.2),
    ("Pimiento rojo", "Verdura", 31, 1.0, 6.0, 0.3),
    ("Garbanzos cocidos", "Legumbres", 139, 7.0, 20.0, 2.6),
    ("Lentejas cocidas", "Legumbres", 116, 9.0, 20.0, 0.4),
    ("Aceite de oliva virgen extra", "Aceite, vinagre y sal", 884, 0.0, 0.0, 100.0),
    ("Aguacate", "Fruta", 160, 2.0, 8.5, 14.7),
    ("Nueces", "Frutos secos y fruta desecada", 654, 15.2, 13.7, 65.2),
    ("Almendras", "Frutos secos y fruta desecada", 579, 21.2, 21.6, 49.9),
    ("Crema de cacahuete", "Mermelada y miel", 588, 25.0, 20.0, 50.0),
    ("Chocolate negro 85%", "Chocolate", 580, 11.0, 19.0, 46.0),
    ("Tortitas de arroz", "Tortitas", 387, 8.0, 81.0, 2.8),
    ("Jamón serrano", "Jamón serrano", 241, 31.0, 0.0, 13.0),
    ("Hummus", "Gazpacho y cremas", 177, 7.9, 14.3, 9.6),
    ("Pizza margarita", "Pizzas", 266, 11.0, 33.0, 10.0),
    ("Hamburguesa de ternera", "Hamburguesas y picadas", 254, 17.0, 0.0, 20.0),
    ("Helado de vainilla", "Helados", 207, 3.5, 24.0, 11.0),
]

# What a package looks like in the shopping list: price in euros, size, unit, packaging
PACKAGES = {
    "Copos de avena": (1.35, 0.5, "kg", "Paquete"),
    "Pan integral": (1.6, 0.46, "kg", "Paquete"),
    "Arroz basmati": (2.2, 1, "kg", "Paquete"),
    "Pasta integral": (1.25, 0.5, "kg", "Paquete"),
    "Patata": (2.4, 2, "kg", "Malla"),
    "Boniato": (1.9, 1, "kg", "Malla"),
    "Pechuga de pollo": (4.3, 0.6, "kg", "Bandeja"),
    "Pechuga de pavo": (3.9, 0.4, "kg", "Bandeja"),
    "Ternera magra": (5.8, 0.35, "kg", "Bandeja"),
    "Lomo de cerdo": (3.6, 0.5, "kg", "Bandeja"),
    "Salmón": (7.9, 0.35, "kg", "Bandeja"),
    "Merluza": (5.4, 0.4, "kg", "Bandeja"),
    "Atún al natural": (2.7, 0.24, "kg", "Pack-3"),
    "Huevo": (2.6, 12, "ud", "Docena"),
    "Claras de huevo": (2.1, 0.5, "kg", "Botella"),
    "Yogur natural proteico": (1.7, 0.48, "kg", "Pack-4"),
    "Queso fresco batido 0%": (1.35, 0.5, "kg", "Tarrina"),
    "Leche semidesnatada": (0.95, 1, "l", "Brik"),
    "Queso curado": (4.2, 0.25, "kg", "Cuña"),
    "Plátano": (1.8, 1, "kg", "Bolsa"),
    "Manzana": (2.1, 1, "kg", "Bolsa"),
    "Fresas": (2.9, 0.5, "kg", "Tarrina"),
    "Arándanos": (2.3, 0.225, "kg", "Tarrina"),
    "Kiwi": (2.5, 0.6, "kg", "Bandeja"),
    "Brócoli": (1.2, 0.45, "kg", "Pieza"),
    "Espinacas": (1.3, 0.3, "kg", "Bolsa"),
    "Calabacín": (0.8, 0.4, "kg", "Pieza"),
    "Tomate": (1.7, 0.75, "kg", "Bandeja"),
    "Lechuga": (0.95, 0.3, "kg", "Pieza"),
    "Pimiento rojo": (1.4, 0.5, "kg", "Bolsa"),
    "Garbanzos cocidos": (0.85, 0.4, "kg", "Bote"),
    "Lentejas cocidas": (0.85, 0.4, "kg", "Bote"),
    "Aceite de oliva virgen extra": (4.9, 1, "l", "Botella"),
    "Aguacate": (1.2, 0.2, "kg", "Pieza"),
    "Nueces": (2.6, 0.2, "kg", "Bolsa"),
    "Almendras": (2.4, 0.2, "kg", "Bolsa"),
    "Crema de cacahuete": (2.9, 0.35, "kg", "Bote"),
    "Chocolate negro 85%": (1.5, 0.1, "kg", "Tableta"),
    "Tortitas de arroz": (1.1, 0.13, "kg", "Paquete"),
    "Jamón serrano": (2.8, 0.12, "kg", "Paquete"),
    "Hummus": (1.3, 0.24, "kg", "Tarrina"),
    "Pizza margarita": (2.7, 0.4, "kg", "Caja"),
    "Hamburguesa de ternera": (3.2, 0.36, "kg", "Bandeja"),
    "Helado de vainilla": (2.4, 1, "l", "Tarrina"),
}

# meal -> list of (food, grams) options; the plan and the eaten days pick one per meal
MEALS = {
    "desayuno": [
        [("Copos de avena", 60), ("Yogur natural proteico", 200), ("Arándanos", 80)],
        [("Pan integral", 80), ("Huevo", 120), ("Tomate", 60), ("Aceite de oliva virgen extra", 5)],
        [("Queso fresco batido 0%", 250), ("Copos de avena", 50), ("Plátano", 110)],
    ],
    "comida": [
        [
            ("Arroz basmati", 80),
            ("Pechuga de pollo", 180),
            ("Brócoli", 150),
            ("Aceite de oliva virgen extra", 10),
        ],
        [
            ("Pasta integral", 85),
            ("Atún al natural", 120),
            ("Tomate", 100),
            ("Aceite de oliva virgen extra", 10),
        ],
        [("Lentejas cocidas", 250), ("Ternera magra", 120), ("Pimiento rojo", 80)],
        [("Patata", 250), ("Lomo de cerdo", 160), ("Espinacas", 100), ("Aceite de oliva virgen extra", 10)],
    ],
    "merienda": [
        [("Yogur natural proteico", 200), ("Nueces", 20)],
        [("Tortitas de arroz", 30), ("Crema de cacahuete", 20), ("Manzana", 150)],
        [("Jamón serrano", 40), ("Pan integral", 50), ("Kiwi", 100)],
    ],
    "cena": [
        [("Salmón", 150), ("Boniato", 200), ("Calabacín", 150)],
        [("Merluza", 220), ("Patata", 200), ("Lechuga", 80), ("Aceite de oliva virgen extra", 10)],
        [("Pechuga de pavo", 160), ("Garbanzos cocidos", 150), ("Espinacas", 100), ("Aguacate", 50)],
        [("Huevo", 120), ("Claras de huevo", 150), ("Pan integral", 60), ("Tomate", 80)],
    ],
}
# first food of an option -> how the plan cooks it: title, minutes, steps
RECIPES = {
    "Jamón serrano": (
        "Tosta de jamón con kiwi",
        5,
        ["Tuesta el pan.", "Pon el jamón encima.", "De postre, el kiwi."],
    ),
    "Copos de avena": (
        "Avena con yogur y arándanos",
        5,
        ["Mezcla la avena con el yogur.", "Deja que repose 5 minutos.", "Pon los arándanos por encima."],
    ),
    "Pan integral": (
        "Tostadas con huevo y tomate",
        10,
        [
            "Tuesta el pan.",
            "Cuaja los huevos en la sartén con unas gotas de aceite.",
            "Monta la tostada con el tomate en rodajas.",
        ],
    ),
    "Queso fresco batido 0%": (
        "Bol de queso batido con plátano",
        5,
        ["Sirve el queso batido en un bol.", "Añade la avena y el plátano en rodajas."],
    ),
    "Arroz basmati": (
        "Arroz con pollo y brócoli",
        25,
        [
            "Cuece el arroz 12 minutos.",
            "Dora el pollo a tiras con el aceite.",
            "Añade el brócoli y tapa 5 minutos.",
            "Junta todo y sirve.",
        ],
    ),
    "Pasta integral": (
        "Pasta con atún y tomate",
        15,
        ["Cuece la pasta.", "Saltea el tomate con el aceite.", "Añade el atún y mezcla con la pasta."],
    ),
    "Lentejas cocidas": (
        "Lentejas con ternera y pimiento",
        20,
        ["Sofríe el pimiento.", "Dora la ternera a dados.", "Añade las lentejas y calienta 5 minutos."],
    ),
    "Patata": (
        "Lomo con patata y espinacas",
        25,
        [
            "Asa la patata a 200 °C, 20 minutos.",
            "Haz el lomo a la plancha.",
            "Saltea las espinacas con el aceite.",
        ],
    ),
    "Yogur natural proteico": ("Yogur con nueces", 2, ["Sirve el yogur.", "Pica las nueces por encima."]),
    "Tortitas de arroz": (
        "Tortitas con crema de cacahuete",
        3,
        ["Unta la crema en las tortitas.", "Acompaña con la manzana en gajos."],
    ),
    "Salmón": (
        "Salmón al horno con boniato",
        25,
        [
            "Asa el boniato y el calabacín a 200 °C, 15 minutos.",
            "Pon el salmón encima.",
            "Hornea 10 minutos más.",
        ],
    ),
    "Merluza": (
        "Merluza al horno con patata",
        30,
        [
            "Asa la patata en láminas a 200 °C, 20 minutos.",
            "Pon la merluza encima con el aceite.",
            "Hornea 10 minutos y sirve con la lechuga.",
        ],
    ),
    "Pechuga de pavo": (
        "Pavo con garbanzos y espinacas",
        15,
        ["Dora el pavo a dados.", "Añade los garbanzos y las espinacas.", "Sirve con el aguacate."],
    ),
    "Huevo": (
        "Revuelto con pan y tomate",
        10,
        ["Bate los huevos con las claras.", "Cuaja a fuego suave.", "Sirve con el pan tostado y el tomate."],
    ),
}
OFF_PLAN = [("Pizza margarita", 300), ("Hamburguesa de ternera", 200), ("Helado de vainilla", 150)]

WEEKS = 12
EATEN_DAYS = 21


def reset(cur: psycopg.Cursor) -> None:
    cur.execute(
        "SELECT string_agg(quote_ident(tablename), ', ') FROM pg_tables "
        "WHERE schemaname = 'public' AND tablename <> 'schema_version'"
    )
    cur.execute(f"TRUNCATE {cur.fetchone()[0]} RESTART IDENTITY CASCADE")


def insert_foods(cur: psycopg.Cursor) -> dict[str, int]:
    ids = {}
    for n, (name, category, kcal, protein, carbs, fat) in enumerate(FOODS, 1):
        price, size, unit, packaging = PACKAGES[name]
        cur.execute(
            "INSERT INTO foods (mercadona_product_id, name, category, kcal_100g, protein_100g, carbs_100g, "
            "fat_100g, price, package_size, size_format, packaging) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                f"demo-{n:03d}",
                name,
                category,
                kcal,
                protein,
                carbs,
                fat,
                price,
                size,
                unit,
                packaging,
            ),
        )
        ids[name] = cur.fetchone()[0]
    return ids


def insert_body_metrics(cur: psycopg.Cursor, today: date, rng: random.Random) -> None:
    for week in range(WEEKS + 1):
        progress = week / WEEKS
        weight = 84.6 - 5.1 * progress + rng.uniform(-0.35, 0.35)
        fat = 22.4 - 3.9 * progress + rng.uniform(-0.3, 0.3)
        cur.execute(
            "INSERT INTO body_metrics (source_pdf_filename, measured_on, weight_kg, body_fat_pct, "
            "muscle_mass_kg) VALUES (%s, %s, %s, %s, %s)",
            (
                f"demo_analisis_{week + 1:02d}.pdf",
                today - timedelta(weeks=WEEKS - week),
                round(weight, 1),
                round(fat, 1),
                round(weight * (1 - fat / 100) * 0.55, 1),
            ),
        )


def insert_version(
    cur: psycopg.Cursor, source: str, start: date, end: date, days: dict[str, list], foods: dict[str, int]
) -> int:
    cur.execute(
        "INSERT INTO diet_versions (source_pdf_filename, valid_from, valid_to) "
        "VALUES (%s, %s, %s) RETURNING id",
        (source, start, end),
    )
    version = cur.fetchone()[0]
    for day_label, meals in days.items():
        for meal_name, items in meals:
            for food, grams in items:
                cur.execute(
                    "INSERT INTO diet_meals (diet_version_id, day_label, meal_name, food_item, "
                    "quantity_grams, matched_food_id) VALUES (%s, %s, %s, %s, %s, %s)",
                    (version, day_label, meal_name, food, grams, foods[food]),
                )
    return version


def insert_diets(cur: psycopg.Cursor, today: date, foods: dict[str, int], rng: random.Random) -> None:
    start = today - timedelta(weeks=WEEKS)
    # The nutritionist's two plans, a week each (Dia 1 = Monday). The second one is in force today.
    for n, (begin, end) in enumerate([(0, 6), (6, WEEKS + 4)], 1):
        days = {
            f"Dia {d}": [(meal, rng.choice(options)) for meal, options in MEALS.items()] for d in range(1, 8)
        }
        version = insert_version(
            cur,
            f"demo_dieta_nutricionista_v{n}.pdf",
            start + timedelta(weeks=begin),
            start + timedelta(weeks=end) - timedelta(days=1),
            days,
            foods,
        )
        for day_label, meals in days.items():
            for meal_name, items in meals:
                title, minutes, steps = RECIPES[items[0][0]]
                cur.execute(
                    "INSERT INTO recipes (title, minutes, steps) VALUES (%s, %s, %s) RETURNING id",
                    (title, minutes, json.dumps(steps)),
                )
                cur.execute(
                    "INSERT INTO meal_recipes (diet_version_id, day_label, meal_name, recipe_id) "
                    "VALUES (%s, %s, %s, %s)",
                    (version, day_label, meal_name, cur.fetchone()[0]),
                )
    # Days eaten with the app: four meals, a few off-plan extras, today only breakfast and lunch.
    for back in range(EATEN_DAYS, -1, -1):
        day = today - timedelta(days=back)
        meals = [(meal, rng.choice(options)) for meal, options in MEALS.items()]
        if back == 0:
            meals = meals[:2]
        elif rng.random() < 0.12:
            meals.append(("extra", [rng.choice(OFF_PLAN)]))
        insert_version(cur, "generado", day, day, {"dia": meals}, foods)
        if back > 0:
            close_demo_day(cur, day, meals, on_target=len(meals) == len(MEALS))


def close_demo_day(cur: psycopg.Cursor, day: date, meals: list, on_target: bool) -> None:
    """Mark the day as closed: ordinary days hit their (made-up) target, the ones with an extra miss it."""
    per_100 = {name: macros for name, _, *macros in FOODS}
    keys = ("kcal", "protein_g", "carbs_g", "fat_g")
    totals = {
        key: sum(per_100[food][n] * grams / 100 for _, items in meals for food, grams in items)
        for n, key in enumerate(keys)
    }
    target = {key: value / (1.02 if on_target else 1.25) for key, value in totals.items()}
    cur.execute(
        "INSERT INTO closed_days (day, totals, target, within) VALUES (%s, %s, %s, %s)",
        (day, json.dumps(totals), json.dumps(target), on_target),
    )


def insert_profile(cur: psycopg.Cursor) -> None:
    cur.execute(
        "INSERT INTO user_profile (id, age, sex, height_cm, activity_level, current_goal) "
        "VALUES (1, 29, 'M', 178, 'moderado', 'deficit')"
    )


def main() -> int:
    if os.environ.get("POSTGRES_HOST", "localhost") not in {"localhost", "127.0.0.1"}:
        print("Los datos de demo solo van a una base de datos local (localhost)", file=sys.stderr)
        return 1
    migrate()
    rng, today = random.Random(11), date.today()
    with get_connection() as conn, conn.cursor() as cur:
        reset(cur)
        foods = insert_foods(cur)
        insert_profile(cur)
        insert_body_metrics(cur, today, rng)
        insert_diets(cur, today, foods, rng)
    print(f"Demo: {len(FOODS)} alimentos, {WEEKS + 1} medidas, 2 dietas y {EATEN_DAYS + 1} días comidos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
