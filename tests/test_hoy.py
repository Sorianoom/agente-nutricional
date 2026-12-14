from datetime import date

from fastapi.testclient import TestClient

from app import main
from app.db import get_connection
from app.main import app, get_plan_day, get_today_totals, save_generated_day

client = TestClient(app)


def _food(name: str, kcal: float, protein: float, carbs: float, fat: float) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO foods (mercadona_product_id, name, kcal_100g, protein_100g, carbs_100g, fat_100g) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (f"t-{name}", name, kcal, protein, carbs, fat),
        )
        return cur.fetchone()[0]


def _profile_and_metric():
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO user_profile (id, age, sex, height_cm, activity_level, current_goal) "
            "VALUES (1, 23, 'M', 188, 'intenso', 'deficit')"
        )
        cur.execute(
            "INSERT INTO body_metrics (source_pdf_filename, measured_on, weight_kg, body_fat_pct) "
            "VALUES ('manual', CURRENT_DATE, 86, 10)"
        )


def test_hoy_without_profile_asks_for_it():
    response = client.get("/")
    assert response.status_code == 200
    assert 'href="/perfil"' in response.text


def test_hoy_shows_rings_meals_and_what_is_left():
    _profile_and_metric()
    food = _food("Arroz basmati", 350, 8, 77, 1)
    save_generated_day(
        [
            {
                "meal_name": "comida",
                "food_item": "Arroz basmati",
                "quantity_grams": 100,
                "matched_food_id": food,
            }
        ]
    )

    html = client.get("/").text
    assert "ring-fill" in html and "ring-track" in html and "Te quedan" in html
    assert "Arroz basmati" in html and "350 kcal" in html
    assert "Sin registrar" in html  # desayuno, merienda and cena are still empty


def test_registering_from_hoy_returns_the_refreshed_day():
    _profile_and_metric()
    _food("Pechuga de pollo", 110, 23, 0, 2)

    response = client.post(
        "/hoy/registrar", data={"food_item": "Pechuga de pollo", "quantity_grams": "200", "meal_name": "cena"}
    )
    assert response.status_code == 200
    assert "Apuntado: Pechuga de pollo" in response.text
    assert "220 kcal" in response.text  # the cena subtotal


def test_registering_from_hoy_rejects_unknown_meal_and_non_positive_grams():
    assert (
        client.post(
            "/hoy/registrar", data={"food_item": "x", "quantity_grams": "10", "meal_name": "brunch"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/hoy/registrar", data={"food_item": "x", "quantity_grams": "0", "meal_name": "cena"}
        ).status_code
        == 400
    )


def test_today_totals_add_up_generated_day_and_ad_hoc_meals():
    rice = _food("Arroz basmati", 350, 8, 77, 1)
    _food("Pechuga de pollo", 110, 23, 0, 2)
    save_generated_day(
        [
            {
                "meal_name": "comida",
                "food_item": "Arroz basmati",
                "quantity_grams": 100,
                "matched_food_id": rice,
            }
        ]
    )
    main.add_ad_hoc_meal("Pechuga de pollo", 100, "cena")

    assert round(get_today_totals()["kcal"]) == 460


def test_plan_day_follows_the_weekday_of_the_plan_in_force():
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO diet_versions (source_pdf_filename, valid_from) "
            "VALUES ('plan.pdf', '2026-06-17') RETURNING id"
        )
        version = cur.fetchone()[0]
        cur.executemany(
            "INSERT INTO diet_meals (diet_version_id, day_label, meal_name, food_item, quantity_grams) "
            "VALUES (%s, %s, %s, %s, %s)",
            [(version, "Dia 1", "desayuno", "Avena", 60), (version, "Dia 2", "desayuno", "Tostadas", 80)],
        )

    monday = get_plan_day(date(2026, 12, 14))
    tuesday = get_plan_day(date(2026, 12, 15))
    assert monday["day_number"] == 1 and monday["meals"]["desayuno"][0]["food"] == "Avena"
    assert tuesday["meals"]["desayuno"][0]["food"] == "Tostadas"
