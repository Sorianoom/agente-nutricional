"""«Comer»: the week of the plan, proposals for what is left of the day, and using them."""

import json
import re
from datetime import date, timedelta
from html import unescape

import pytest
from fastapi.testclient import TestClient

from app import diary, preferences
from app.main import app
from app.pages import comer
from tests.helpers import food, plan, profile_and_metric, today_label

client = TestClient(app)


def _meal(name: str, title: str = "Pollo con arroz", fixed: bool = False, food_id: int | None = None) -> dict:
    macros = {"kcal": 500.0, "protein_g": 40.0, "carbs_g": 50.0, "fat_g": 12.0}
    ingredient = {
        "food_item": "Pechuga de pollo",
        "quantity_grams": 200.0,
        "matched_food_id": food_id,
        "verified": True,
        "fixed": fixed,
        **macros,
    }
    steps = ["Cuece el arroz.", "Dora el pollo."]
    return {
        "meal_name": name,
        "title": title,
        "minutes": 20,
        "steps": steps,
        "ingredients": [ingredient],
        **macros,
    }


@pytest.fixture
def generated(monkeypatch):
    """Claude and the clock out of the way: every meal is pending and each call is recorded."""
    calls = []

    def fake(target, goal, wish="", meal_names=(), craving=None, eaten=None, progress=None):
        calls.append(
            {"target": target, "wish": wish, "meals": meal_names, "craving": craving, "eaten": eaten}
        )
        meals = [_meal(name, f"Plato {len(calls)}") for name in meal_names]
        return {"meals": meals, "totals": {}, "within_tolerance": True, "attempts": 1}

    monkeypatch.setattr(comer, "generate_day", fake)
    monkeypatch.setattr(
        comer,
        "_pending_meals",
        lambda day: [m for m in diary.MEALS if m not in {i["meal"] for i in diary.eaten_on(day)["items"]}],
    )
    profile_and_metric()
    return calls


def _state(html: str) -> dict:
    return json.loads(unescape(re.search(r'name="state" value="([^"]*)"', html).group(1)))


def test_grams_in_the_craving_are_kept_exact_and_the_rest_is_a_wish():
    assert comer.parse_craving("30 g de chocolate negro") == {
        "food_item": "chocolate negro",
        "quantity_grams": 30.0,
    }
    assert comer.parse_craving("chocolate negro, 12,5 gramos")["quantity_grams"] == 12.5
    assert comer.parse_craving("pizza") is None and comer.parse_craving("30 g") is None


def test_the_week_shows_the_plan_and_asks_for_a_recipe_only_where_it_is_missing():
    plan([(today_label(), "cena", "Merluza", 180, None)])
    html = client.get("/comer").text
    assert "Merluza" in html and "Dame la receta" in html and "El plan no tiene nada para este día" in html


def test_a_proposal_covers_only_what_is_left_of_the_day(generated):
    food("Avena", 370, 13, 60, 7)
    diary.add_food("Avena", 100, "desayuno")
    html = comer.propose(date.today(), "algo rápido")
    call = generated[0]
    assert call["meals"] == ("comida", "merienda", "cena") and call["eaten"]["kcal"] == 370
    assert call["wish"] == "algo rápido" and call["craving"] is None
    assert html.count("Plato 1") >= 3 and "Poner en mi día" in html


def test_a_craving_that_does_not_fit_is_refused_without_asking_claude(generated):
    food("Chocolate negro", 550, 8, 30, 42)
    assert "No cabe" in comer.propose(date.today(), "2000 g de chocolate negro")
    assert generated == []
    comer.propose(date.today(), "30 g de chocolate negro")
    assert generated[0]["craving"]["quantity_grams"] == 30 and generated[0]["wish"] == ""


def test_another_dish_changes_one_meal_and_counts_the_others(generated):
    state = _state(comer.propose(date.today(), ""))
    changed = _state(comer.another_dish(state, "cena"))
    assert [m["title"] for m in changed["meals"]] == ["Plato 1", "Plato 1", "Plato 1", "Plato 2"]
    assert generated[1]["meals"] == ("cena",) and generated[1]["eaten"]["kcal"] == 1500
    assert "distinto de «Plato 1»" in generated[1]["wish"]


def test_using_a_proposal_puts_it_in_the_day_and_can_be_undone(generated):
    plan([(today_label(), "cena", "Merluza", 180, None)])
    state = _state(comer.propose(date.today(), ""))
    response = client.post("/comer/usar", data={"state": json.dumps(state)})
    assert response.headers["HX-Redirect"] == "/"
    dish = diary.planned_dishes(date.today())["cena"]
    assert dish["title"] == "Plato 1" and dish["recipe_id"]
    assert "Volver al plan" in client.get("/comer").text
    diary.eat_planned("cena")
    assert diary.eaten_on(date.today())["items"][0]["food"] == "Pechuga de pollo"
    client.post("/comer/plan")
    assert diary.planned_dishes(date.today())["cena"]["items"][0]["food"] == "Merluza"


def test_a_proposal_for_tomorrow_waits_until_tomorrow(generated):
    tomorrow = date.today() + timedelta(days=1)
    state = _state(comer.propose(tomorrow, ""))
    assert "Mañana lo verás en Hoy" in client.post("/comer/usar", data={"state": json.dumps(state)}).text
    assert diary.get_day_plan(date.today()) == {} and set(diary.get_day_plan(tomorrow)) == set(diary.MEALS)


def test_a_broken_state_is_rejected():
    for state in ("nada", "{}", json.dumps({"day": "2026-01-01", "meals": []})):
        assert client.post("/comer/usar", data={"state": state}).status_code == 400


def test_dislike_button_next_to_an_ingredient():
    assert (
        "No te lo volveré a proponer"
        in client.post("/comer/no-me-gusta", data={"name": "Judías verdes"}).text
    )
    assert [p["name"] for p in preferences.all_prefs()["dislike"]] == ["judías verdes"]
