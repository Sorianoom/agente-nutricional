from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.db import get_connection
from app.main import add_ad_hoc_meal, app, get_diet_macros_series, get_weekly_kcal, moving_average

client = TestClient(app)


def _food(name: str, kcal: float) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO foods (mercadona_product_id, name, kcal_100g, protein_100g, carbs_100g, fat_100g) "
            "VALUES (%s, %s, %s, 10, 10, 10) RETURNING id",
            (f"t-{name}", name, kcal),
        )
        return cur.fetchone()[0]


def test_moving_average_uses_the_last_known_values():
    assert moving_average([90, 88, None, 86, 84]) == [90, 89, None, 88, 86]


def test_each_plan_is_shown_as_its_average_day_not_the_sum_of_its_days():
    rice = _food("Arroz", 100)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO diet_versions (source_pdf_filename, valid_from) "
            "VALUES ('plan.pdf', '2026-06-17') RETURNING id"
        )
        version = cur.fetchone()[0]
        cur.executemany(
            "INSERT INTO diet_meals "
            "(diet_version_id, day_label, meal_name, food_item, quantity_grams, matched_food_id) "
            "VALUES (%s, %s, 'comida', 'Arroz', %s, %s)",
            [(version, f"Dia {n}", grams, rice) for n, grams in ((1, 2000), (2, 3000))],
        )
        # a logged day is not a plan and must not appear among them
        cur.execute(
            "INSERT INTO diet_versions (source_pdf_filename, valid_from, valid_to) "
            "VALUES ('manual', '2026-06-18', '2026-06-18')"
        )

    plans = get_diet_macros_series()
    assert len(plans) == 1
    assert plans[0]["kcal"] == 2500 and plans[0]["days"] == 2 and plans[0]["label"] == "17 jun"


def test_weekly_kcal_averages_the_logged_days_of_each_week():
    _food("Pan", 250)
    add_ad_hoc_meal("Pan", 400, "comida")  # 1000 kcal today
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE diet_versions SET valid_from = %s, valid_to = %s",
            (date.today() - timedelta(days=200),) * 2,
        )
    assert get_weekly_kcal() == []  # older than 12 weeks

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE diet_versions SET valid_from = CURRENT_DATE, valid_to = CURRENT_DATE")
    weeks = get_weekly_kcal()
    assert len(weeks) == 1 and weeks[0]["kcal"] == 1000 and weeks[0]["days"] == 1


def test_evolucion_without_logged_days_explains_how_to_fill_the_weekly_chart():
    html = client.get("/evolucion").text
    assert "Aún no has registrado días" in html
    assert "chart-weight" in html and "chart-bodyfat" in html
