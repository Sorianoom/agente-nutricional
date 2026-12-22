"""The last seven days: averages against each day's target, days on target, and weight per week."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import closures, weekly
from app.db import get_connection
from app.main import app
from tests.helpers import food, profile_and_metric

client = TestClient(app)
TODAY = date.today()
TARGET = {"kcal": 2000.0, "protein_g": 150.0, "carbs_g": 200.0, "fat_g": 60.0}


@pytest.fixture(autouse=True)
def base(monkeypatch):
    monkeypatch.setattr(weekly, "base_target", lambda profile: {**TARGET, "method_label": "real"})
    profile_and_metric()


@pytest.fixture
def eat():
    """eat(days_ago, factor): a food whose 100 g are exactly the target."""
    food_id = food("Día entero", 2000, 150, 200, 60)

    def log(back: int, factor: float) -> date:
        day = TODAY - timedelta(days=back)
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO diet_versions (source_pdf_filename, valid_from, valid_to) "
                "VALUES ('manual', %s, %s) RETURNING id",
                (day, day),
            )
            cur.execute(
                "INSERT INTO diet_meals (diet_version_id, day_label, meal_name, food_item, quantity_grams, "
                "matched_food_id) VALUES (%s, 'dia', 'comida', 'Día entero', %s, %s)",
                (cur.fetchone()[0], 100 * factor, food_id),
            )
        return day

    return log


def _weigh(back: int, weight: float) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO body_metrics (source_pdf_filename, measured_on, weight_kg, body_fat_pct) "
            "VALUES ('manual', %s, %s, 10)",
            (TODAY - timedelta(days=back), weight),
        )


def test_averages_only_the_logged_days_of_the_last_seven(eat):
    for back, factor in ((9, 3.0), (3, 1.0), (2, 1.2), (1, 0.8)):
        eat(back, factor)
    summary = weekly.get_summary(TODAY)
    assert summary["logged"] == 3 and summary["within"] == 1
    kcal = summary["macros"][0]
    assert round(kcal["value"]) == 2000 and kcal["target"] == 2000 and kcal["off"] == 0


def test_today_counts_only_once_it_is_closed(eat):
    eat(0, 0.5)
    assert weekly.get_summary(TODAY) is None
    closures.close_day(TODAY, TARGET)
    assert weekly.get_summary(TODAY)["macros"][0]["off"] == -50


def test_a_closed_day_is_compared_with_its_own_target(eat):
    closures.close_day(eat(1, 1.5), {key: value * 1.5 for key, value in TARGET.items()})
    summary = weekly.get_summary(TODAY)
    assert summary["within"] == 1 and round(summary["macros"][0]["target"]) == 3000


def test_weight_per_week_needs_recent_measurements_a_week_apart():
    assert weekly.weight_trend(TODAY) is None  # only today's
    _weigh(60, 95)
    assert weekly.weight_trend(TODAY) is None  # the other one is too old
    _weigh(28, 88)
    assert weekly.weight_trend(TODAY) == -0.5  # 88 → 86 in four weeks


def test_claude_is_called_only_by_the_button(eat, monkeypatch):
    asked = []
    monkeypatch.setattr(
        weekly, "ask_json", lambda prompt, *rest: asked.append(prompt) or {"comment": "Buena semana <3"}
    )
    assert client.post("/progreso/comentario").status_code == 400
    eat(1, 1.1)
    html = client.get("/progreso").text
    assert "Últimos 7 días" in html and "+10 %" in html and asked == []
    assert "Buena semana &lt;3" in client.post("/progreso/comentario").text
    assert len(asked) == 1 and "2200 de 2000 kcal (+10 %)" in asked[0]
