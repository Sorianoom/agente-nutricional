"""The user's data and the macro target that comes out of it (formula plus pending compensation)."""

from datetime import date

from app import closures
from app.compensation import apply_pending_compensation
from app.db import get_connection
from app.macros import compute_real_tdee, mifflin_st_jeor, split_macros

MACROS = ("kcal", "protein_g", "carbs_g", "fat_g")
GOALS = {"deficit": "Perder", "maintenance": "Mantener", "surplus": "Ganar"}
ACTIVITY_LEVELS = {
    "sedentario": "Sedentaria",
    "ligero": "Ligera",
    "moderado": "Moderada",
    "intenso": "Intensa",
}
SEXES = {"M": "Hombre", "F": "Mujer"}


def get_user_profile() -> dict | None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT age, sex, height_cm, activity_level, current_goal FROM user_profile WHERE id = 1")
        row = cur.fetchone()
    if row is None:
        return None
    return {
        "age": row[0],
        "sex": row[1],
        "height_cm": float(row[2]),
        "activity_level": row[3],
        "current_goal": row[4],
    }


def save_user_profile(age: int, sex: str, height_cm: float, activity_level: str, current_goal: str) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                INSERT INTO user_profile (id, age, sex, height_cm, activity_level, current_goal, updated_at)
                VALUES (1, %s, %s, %s, %s, %s, now())
                ON CONFLICT (id) DO UPDATE SET
                    age = EXCLUDED.age,
                    sex = EXCLUDED.sex,
                    height_cm = EXCLUDED.height_cm,
                    activity_level = EXCLUDED.activity_level,
                    current_goal = EXCLUDED.current_goal,
                    updated_at = now()
                """,
            (age, sex, height_cm, activity_level, current_goal),
        )


def get_body_metrics() -> list[dict]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT measured_on, weight_kg, body_fat_pct FROM body_metrics ORDER BY measured_on, id")
        rows = cur.fetchall()
    return [
        {
            "measured_on": row[0],
            "weight_kg": float(row[1]) if row[1] is not None else None,
            "body_fat_pct": float(row[2]) if row[2] is not None else None,
        }
        for row in rows
    ]


def save_body_metric(measured_on: date, weight_kg: float, body_fat_pct: float) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO body_metrics (source_pdf_filename, measured_on, weight_kg, body_fat_pct) "
            "VALUES ('manual', %s, %s, %s)",
            (measured_on, weight_kg, body_fat_pct),
        )


def _daily_kcal_of_diets() -> list[dict]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT
                    dv.valid_from,
                    dv.valid_to,
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.kcal_100g), 0)
                        / NULLIF(COUNT(DISTINCT dm.day_label), 0) AS daily_kcal
                FROM diet_versions dv
                LEFT JOIN diet_meals dm ON dm.diet_version_id = dv.id
                LEFT JOIN foods f ON f.id = dm.matched_food_id
                GROUP BY dv.id, dv.valid_from, dv.valid_to
                ORDER BY dv.valid_from
                """
        )
        rows = cur.fetchall()
    return [{"valid_from": row[0], "valid_to": row[1], "daily_kcal": float(row[2] or 0)} for row in rows]


def base_target(profile: dict) -> dict | None:
    """Macros from the real energy balance, or from Mifflin-St Jeor while there is not enough data."""
    metrics = [m for m in get_body_metrics() if m["weight_kg"] is not None and m["body_fat_pct"] is not None]
    if not metrics:
        return None
    weight = metrics[-1]["weight_kg"]
    tdee, method = compute_real_tdee(metrics, _daily_kcal_of_diets()), "real"
    if tdee is None:
        method = "mifflin"
        tdee = mifflin_st_jeor(
            age=profile["age"],
            sex=profile["sex"],
            height_cm=profile["height_cm"],
            weight_kg=weight,
            activity_level=profile["activity_level"],
        )
    return split_macros(tdee, profile["current_goal"], weight) | {"method_label": method}


def target_for(day: date) -> dict | None:
    """The target shown for a day: with the pending compensation, or the one it was closed with."""
    profile = get_user_profile()
    base = base_target(profile) if profile else None
    if base is None:
        return None
    target = apply_pending_compensation(base, day)
    closed = closures.get(day)
    if closed:
        target |= closed["target"]
    return target
