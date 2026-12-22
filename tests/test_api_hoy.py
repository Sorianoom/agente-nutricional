from fastapi.testclient import TestClient

from app.db import get_connection
from app.diary import add_food
from app.main import app

client = TestClient(app)


def test_api_hoy_without_profile_says_so():
    body = client.get("/api/hoy").json()
    assert body["profile"] is False and body["target"] is None and body["meals_logged"] == []


def test_api_hoy_gives_eaten_target_and_logged_meals():
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO user_profile (id, age, sex, height_cm, activity_level, current_goal) "
            "VALUES (1, 23, 'M', 188, 'intenso', 'deficit')"
        )
        cur.execute(
            "INSERT INTO body_metrics (source_pdf_filename, measured_on, weight_kg, body_fat_pct) "
            "VALUES ('manual', CURRENT_DATE, 86, 10)"
        )
        cur.execute(
            "INSERT INTO foods (mercadona_product_id, name, kcal_100g, protein_100g, carbs_100g, fat_100g) "
            "VALUES ('t-pan', 'Pan', 250, 9, 48, 3)"
        )
    add_food("Pan", 100, "desayuno")

    body = client.get("/api/hoy").json()
    assert body["eaten"]["kcal"] == 250 and body["meals_logged"] == ["desayuno"]
    assert body["remaining_kcal"] == round(body["target"]["kcal"] - 250)
