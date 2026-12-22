"""Data every page test needs: a profile with a measurement, foods and a nutritionist's plan."""

from datetime import date

from app.db import get_connection


def food(name: str, kcal: float, protein: float = 10, carbs: float = 10, fat: float = 10) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO foods (mercadona_product_id, name, kcal_100g, protein_100g, carbs_100g, fat_100g) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (f"t-{name}", name, kcal, protein, carbs, fat),
        )
        return cur.fetchone()[0]


def profile_and_metric() -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO user_profile (id, age, sex, height_cm, activity_level, current_goal) "
            "VALUES (1, 23, 'M', 188, 'intenso', 'deficit')"
        )
        cur.execute(
            "INSERT INTO body_metrics (source_pdf_filename, measured_on, weight_kg, body_fat_pct) "
            "VALUES ('manual', CURRENT_DATE, 86, 10)"
        )


def today_label() -> str:
    return f"Dia {date.today().weekday() + 1}"


def plan(rows: list[tuple], valid_from: str = "2026-01-01") -> int:
    """rows: (day_label, meal, food, grams, food_id)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO diet_versions (source_pdf_filename, valid_from) "
            "VALUES ('plan.pdf', %s) RETURNING id",
            (valid_from,),
        )
        version = cur.fetchone()[0]
        cur.executemany(
            "INSERT INTO diet_meals (diet_version_id, day_label, meal_name, food_item, quantity_grams, "
            "matched_food_id) VALUES (%s, %s, %s, %s, %s, %s)",
            [(version, *row) for row in rows],
        )
    return version
