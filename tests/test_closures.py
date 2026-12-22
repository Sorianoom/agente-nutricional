"""Closing days: the target they are compared with, the compensation they leave and the streak."""

from datetime import date, timedelta

from fastapi.testclient import TestClient

from app import closures, diary, nutri_tools, profile
from app.compensation import apply_pending_compensation, get_active_compensation
from app.db import get_connection
from app.main import app
from app.pages import hoy

client = TestClient(app)
TODAY = date.today()
TARGET = {"kcal": 2000.0, "protein_g": 150.0, "carbs_g": 200.0, "fat_g": 60.0}


def _ago(days: int) -> date:
    return TODAY - timedelta(days=days)


def _eat(day: date, factor: float = 1.0) -> int:
    """One made-up food whose 100 g are exactly the target; `factor` eats more or less of it."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO foods (mercadona_product_id, name, kcal_100g, protein_100g, carbs_100g, fat_100g) "
            "VALUES ('t-day', 'Día entero', 2000, 150, 200, 60) "
            "ON CONFLICT (mercadona_product_id) DO UPDATE SET name = EXCLUDED.name RETURNING id"
        )
        food = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO diet_versions (source_pdf_filename, valid_from, valid_to) "
            "VALUES ('manual', %s, %s) RETURNING id",
            (day, day),
        )
        cur.execute(
            "INSERT INTO diet_meals (diet_version_id, day_label, meal_name, food_item, quantity_grams, "
            "matched_food_id) VALUES (%s, 'dia', 'comida', 'Día entero', %s, %s) RETURNING id",
            (cur.fetchone()[0], 100 * factor, food),
        )
        return cur.fetchone()[0]


def _close(day: date, factor: float = 1.0) -> dict:
    _eat(day, factor)
    return closures.close_day(day, TARGET)


def _use_target(monkeypatch):
    for module in (profile, diary, hoy):
        monkeypatch.setattr(module, "get_user_profile", lambda: {"current_goal": "maintenance"})
    for module in (profile, hoy):
        monkeypatch.setattr(module, "base_target", lambda profile: {**TARGET, "method_label": "real"})


def test_streak_counts_closed_days_in_a_row_and_restarts_on_a_miss():
    for back in (6, 5, 4):
        _close(_ago(back))
    assert closures.get_streak(TODAY)["current"] == 0  # 3 days ago was never closed
    # Compensation is spread after a miss, so the following days eat what the app asks for.
    _close(_ago(3), 1.10)
    for back in (2, 1):
        day = _ago(back)
        factor = apply_pending_compensation(TARGET, day)["kcal"] / 2000
        assert _close(day, factor)["within"]
    streak = closures.get_streak(TODAY)
    assert streak["current"] == 2 and streak["best"] == 3  # today is still open: it does not break it
    assert [d["state"] for d in streak["week"]] == ["ok", "ok", "ok", "off", "ok", "ok", "open"]
    _close(TODAY, 1.5)
    assert closures.get_streak(TODAY)["current"] == 0


def test_a_missed_day_is_compensated_over_the_three_days_after_it():
    _close(TODAY, 1.15)
    assert get_active_compensation() is None
    targets = [apply_pending_compensation(TARGET, TODAY + timedelta(days=n))["kcal"] for n in range(1, 5)]
    assert [round(t) for t in targets] == [1900, 1900, 1900, 2000]


def test_eating_the_compensated_target_is_a_good_day_and_keeps_the_compensation():
    _close(_ago(1), 1.15)
    closure = _close(TODAY, 0.95)
    assert closure["within"] and round(closure["target"]["kcal"]) == 1900
    assert round(apply_pending_compensation(TARGET, TODAY + timedelta(days=2))["kcal"]) == 1900


def test_closing_again_redoes_the_day_instead_of_adding_it_twice():
    _close(_ago(1), 1.15)
    _close(TODAY, 1.15)
    first = get_active_compensation(TODAY + timedelta(days=1))
    closures.close_day(TODAY, TARGET)
    again = get_active_compensation(TODAY + timedelta(days=1))
    assert round(first["kcal_delta"], 6) == round(again["kcal_delta"], 6) == 600  # 200 left + 400 of today


def test_closing_again_after_correcting_updates_the_result(monkeypatch):
    _use_target(monkeypatch)
    meal_id = _eat(TODAY, 1.5)
    assert not closures.close_day(TODAY, TARGET)["within"]
    client.post("/hoy/gramos", data={f"g{meal_id}": "100"})
    client.post("/hoy/cerrar")
    assert closures.get(TODAY)["within"]
    assert get_active_compensation(TODAY + timedelta(days=1)) is None


def test_correcting_an_open_day_does_not_compensate():
    meal_id = _eat(TODAY, 0.2)
    client.post("/hoy/gramos", data={f"g{meal_id}": "30"})
    assert get_active_compensation() is None and closures.get(TODAY) is None


def test_hoy_closes_the_day_shows_the_streak_and_notices_later_changes(monkeypatch):
    _use_target(monkeypatch)
    assert client.post("/hoy/cerrar").status_code == 400  # nothing logged yet
    _eat(TODAY)
    html = client.post("/hoy/cerrar").text
    assert "1 día seguido" in html and "Cerrar el día" not in html
    diary.add_food("Día entero", 20)
    html = client.get("/").text
    assert "Has cambiado comidas" in html and "Cerrar de nuevo" in html
    html = client.post("/hoy/cerrar").text
    assert "Sin racha todavía" in html and "kcal +20 %" in html


def test_yesterday_can_be_closed_until_today_is(monkeypatch):
    _use_target(monkeypatch)
    _eat(_ago(1))
    assert "Cerrar ayer" in client.get("/").text
    assert "1 día seguido" in client.post("/hoy/cerrar", data={"day": "ayer"}).text
    _eat(TODAY)
    client.post("/hoy/cerrar")
    assert client.post("/hoy/cerrar", data={"day": "ayer"}).status_code == 400
    assert closures.get_streak(TODAY)["current"] == 2


def test_a_closed_day_keeps_showing_the_target_it_was_compared_with(monkeypatch):
    _use_target(monkeypatch)
    _close(_ago(1), 1.15)
    _close(TODAY, 1.5)
    assert round(nutri_tools.today()["target"]["kcal"]) == 1900
