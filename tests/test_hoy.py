"""«Hoy» and the diary: what is left, the next meal, «Lo he comido» and correcting grams."""

from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from app import diary
from app.main import app
from tests.helpers import food, plan, profile_and_metric, today_label

client = TestClient(app)


def _at(hour: int) -> datetime:
    return datetime.combine(date.today(), datetime.min.time()).replace(hour=hour)


@pytest.fixture
def day_plan():
    profile_and_metric()
    rice, chicken = food("Arroz basmati", 350, 8, 77, 1), food("Pechuga de pollo", 110, 23, 0, 2)
    label = today_label()
    return plan(
        [
            (label, "comida", "Pechuga de pollo", 200, chicken),
            (label, "comida", "Arroz basmati", 100, rice),
            (label, "cena", "Pechuga de pollo", 150, chicken),
        ]
    )


def _slot(view: dict, name: str) -> dict:
    return next(s for s in view["slots"] if s["name"] == name)


def test_without_profile_it_asks_for_the_data():
    html = client.get("/").text
    assert "Cuéntame tus datos" in html and 'href="/ajustes"' in html


def test_the_next_meal_depends_on_the_hour_and_on_what_is_logged(day_plan):
    assert diary.get_today_view(_at(9))["next"]["name"] == "comida"  # the plan has no breakfast
    assert diary.get_today_view(_at(19))["next"]["name"] == "cena"
    diary.eat_planned("comida")
    view = diary.get_today_view(_at(9))
    assert view["next"]["name"] == "cena" and view["next"]["dish"]["title"] == "Pechuga de pollo"
    diary.eat_planned("cena")
    view = diary.get_today_view(_at(9))
    assert view["next"] is None and view["all_logged"]


def test_eating_the_planned_dish_logs_its_foods_only_once(day_plan):
    html = client.post("/hoy/comido", data={"meal": "comida"}).text
    client.post("/hoy/comido", data={"meal": "comida"})
    eaten = diary.eaten_on(date.today())
    assert [(i["food"], i["grams"]) for i in eaten["items"]] == [
        ("Pechuga de pollo", 200),
        ("Arroz basmati", 100),
    ]
    assert eaten["totals"]["kcal"] == 570 and 'id="meal-comida"' in html
    view = diary.get_today_view()
    assert view["remaining_kcal"] == round(view["target"]["kcal"] - 570)


def test_grams_can_be_corrected_and_zero_removes_the_food(day_plan):
    diary.eat_planned("comida")
    chicken, rice = diary.eaten_on(date.today())["items"]
    client.post("/hoy/gramos", data={"meal": "comida", f"g{chicken['id']}": "100", f"g{rice['id']}": "0"})
    assert [(i["food"], i["grams"]) for i in diary.eaten_on(date.today())["items"]] == [
        ("Pechuga de pollo", 100)
    ]
    bad = client.post("/hoy/gramos", data={"meal": "comida", f"g{chicken['id']}": "mucho"})
    assert bad.status_code == 400


def test_only_food_eaten_today_can_be_corrected(day_plan):
    planned_id = day_plan and 1  # first row of the nutritionist's plan
    assert not diary.set_grams(planned_id, 5)
    assert diary.get_plan_day(date.today())["meals"]["comida"]["items"][0]["grams"] == 200


def test_food_logged_outside_the_four_meals_gets_its_own_slot(day_plan):
    diary.add_food("Pechuga de pollo", 50)
    assert _slot(diary.get_today_view(), "extra")["kcal"] == 55


def test_plan_day_follows_the_weekday_of_the_plan_in_force():
    plan(
        [("Dia 1", "desayuno", "Avena", 60, None), ("Dia 2", "desayuno", "Tostadas", 80, None)], "2026-06-17"
    )
    monday, tuesday = (diary.get_plan_day(date(2026, 12, d))["meals"]["desayuno"] for d in (14, 15))
    assert monday["items"][0]["food"] == "Avena" and tuesday["items"][0]["food"] == "Tostadas"


def test_a_dish_without_recipe_is_named_after_its_two_main_foods():
    items = [
        {"food": "Pan integral", "icon": "bread", "kcal": 200},
        {"food": "Aceite de oliva", "icon": "bottle", "kcal": 400},
        {"food": "Lomo de cerdo, cinta", "icon": "meat", "kcal": 150},
    ]
    assert diary._dish("cena", items)["title"] == "Lomo de cerdo con pan integral"
