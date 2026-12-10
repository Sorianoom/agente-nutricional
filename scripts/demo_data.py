"""Fill a LOCAL database with a fictional user, for development, screenshots and the demo.

Everything is invented: profile, measurements, the nutritionist's diets and the eaten days. Foods
are generic (no brands) with typical macros per 100 g. Nothing here calls Claude.

    POSTGRES_DB=nutricion_demo uv run python -m scripts.demo_data

It refuses to run against a database that is not on localhost, and it empties the tables first.
"""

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
    ("Pan integral", "Panadería", 247, 10.0, 41.0, 3.4),
    ("Arroz basmati", "Cereales", 356, 8.0, 78.0, 0.9),
    ("Pasta integral", "Cereales", 348, 13.0, 64.0, 2.5),
    ("Patata", "Verduras", 77, 2.0, 17.0, 0.1),
    ("Boniato", "Verduras", 86, 1.6, 20.0, 0.1),
    ("Pechuga de pollo", "Carne", 110, 23.0, 0.0, 1.5),
    ("Pechuga de pavo", "Carne", 104, 24.0, 0.5, 0.9),
    ("Ternera magra", "Carne", 131, 21.0, 0.0, 5.0),
    ("Lomo de cerdo", "Carne", 152, 21.0, 0.0, 7.5),
    ("Salmón", "Pescado", 208, 20.0, 0.0, 13.6),
    ("Merluza", "Pescado", 71, 16.0, 0.0, 0.8),
    ("Atún al natural", "Conservas", 103, 23.5, 0.0, 1.0),
    ("Huevo", "Huevos", 143, 12.6, 0.7, 9.5),
    ("Claras de huevo", "Huevos", 48, 11.0, 0.7, 0.2),
    ("Yogur natural proteico", "Lácteos", 63, 10.0, 4.0, 0.5),
    ("Queso fresco batido 0%", "Lácteos", 46, 8.0, 3.5, 0.2),
    ("Leche semidesnatada", "Lácteos", 46, 3.2, 4.7, 1.6),
    ("Queso curado", "Lácteos", 402, 26.0, 0.5, 33.0),
    ("Plátano", "Fruta", 89, 1.1, 22.8, 0.3),
    ("Manzana", "Fruta", 52, 0.3, 13.8, 0.2),
    ("Fresas", "Fruta", 32, 0.7, 7.7, 0.3),
    ("Arándanos", "Fruta", 57, 0.7, 14.5, 0.3),
    ("Kiwi", "Fruta", 61, 1.1, 14.7, 0.5),
    ("Brócoli", "Verduras", 34, 2.8, 6.6, 0.4),
    ("Espinacas", "Verduras", 23, 2.9, 3.6, 0.4),
    ("Calabacín", "Verduras", 17, 1.2, 3.1, 0.3),
    ("Tomate", "Verduras", 18, 0.9, 3.9, 0.2),
    ("Lechuga", "Verduras", 15, 1.4, 2.9, 0.2),
    ("Pimiento rojo", "Verduras", 31, 1.0, 6.0, 0.3),
    ("Garbanzos cocidos", "Legumbres", 139, 7.0, 20.0, 2.6),
    ("Lentejas cocidas", "Legumbres", 116, 9.0, 20.0, 0.4),
    ("Aceite de oliva virgen extra", "Aceites", 884, 0.0, 0.0, 100.0),
    ("Aguacate", "Fruta", 160, 2.0, 8.5, 14.7),
    ("Nueces", "Frutos secos", 654, 15.2, 13.7, 65.2),
    ("Almendras", "Frutos secos", 579, 21.2, 21.6, 49.9),
    ("Crema de cacahuete", "Frutos secos", 588, 25.0, 20.0, 50.0),
    ("Chocolate negro 85%", "Dulces", 580, 11.0, 19.0, 46.0),
    ("Tortitas de arroz", "Cereales", 387, 8.0, 81.0, 2.8),
    ("Jamón serrano", "Charcutería", 241, 31.0, 0.0, 13.0),
    ("Hummus", "Untables", 177, 7.9, 14.3, 9.6),
    ("Pizza margarita", "Platos preparados", 266, 11.0, 33.0, 10.0),
    ("Hamburguesa de ternera", "Carne", 254, 17.0, 0.0, 20.0),
    ("Helado de vainilla", "Dulces", 207, 3.5, 24.0, 11.0),
]

# meal -> list of (food, grams) options; the eaten days pick one per meal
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
        [("Pan integral", 50), ("Jamón serrano", 40), ("Kiwi", 100)],
    ],
    "cena": [
        [("Salmón", 150), ("Boniato", 200), ("Calabacín", 150)],
        [("Merluza", 220), ("Patata", 200), ("Lechuga", 80), ("Aceite de oliva virgen extra", 10)],
        [("Pechuga de pavo", 160), ("Garbanzos cocidos", 150), ("Espinacas", 100), ("Aguacate", 50)],
        [("Huevo", 120), ("Claras de huevo", 150), ("Pan integral", 60), ("Tomate", 80)],
    ],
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
        cur.execute(
            "INSERT INTO foods (mercadona_product_id, name, category, kcal_100g, protein_100g, carbs_100g, "
            "fat_100g) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (f"demo-{n:03d}", name, category, kcal, protein, carbs, fat),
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
) -> None:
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


def insert_diets(cur: psycopg.Cursor, today: date, foods: dict[str, int], rng: random.Random) -> None:
    start = today - timedelta(weeks=WEEKS)
    # The nutritionist's two plans: three day variants each, covering the weeks before the app.
    for n, (begin, end) in enumerate([(0, 5), (5, 9)], 1):
        days = {
            f"dia {d}": [(meal, rng.choice(options)) for meal, options in MEALS.items()] for d in range(1, 4)
        }
        insert_version(
            cur,
            f"demo_dieta_nutricionista_v{n}.pdf",
            start + timedelta(weeks=begin),
            start + timedelta(weeks=end) - timedelta(days=1),
            days,
            foods,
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
