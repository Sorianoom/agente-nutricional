"""Tastes: dislikes and allergies are never proposed; likes are hints; three ways to add them."""

from fastapi.testclient import TestClient

from app import chat, nutri_tools, preferences
from app import diet_generator as dg
from app.main import app

client = TestClient(app)


def test_matching_handles_accents_plurals_and_extra_words():
    assert preferences.matches("judías verdes", "Judias verdes redondas")
    assert preferences.matches("calabacín", "Calabacines")
    assert preferences.matches("judías", "Judía verde plana")
    assert not preferences.matches("judías verdes", "Alubias blancas")
    assert not preferences.matches("pan", "Panceta curada")


def test_dislikes_and_allergies_are_violations_but_a_craving_is_not():
    preferences.add("dislike", "Judías verdes")
    preferences.add("allergy", "nueces")
    preferences.add("like", "salmón")
    meals = [
        {"meal_name": "cena", "title": "Merluza", "ingredients": [{"food_item": "Judías verdes redondas"}]},
        {
            "meal_name": "merienda",
            "title": "Yogur",
            "ingredients": [{"food_item": "Nueces peladas", "fixed": True}],
        },
        {"meal_name": "comida", "title": "Salmón", "ingredients": [{"food_item": "Salmón"}]},
    ]
    found = preferences.violations(meals)
    assert [(v["meal"], v["pref"], v["kind"]) for v in found] == [("cena", "judías verdes", "dislike")]
    text = preferences.prompt_text()
    assert "ALERGIAS" in text and "nueces" in text and "No le gustan" in text and "Le gustan" in text


def test_generate_day_sends_back_a_dish_with_something_disliked(monkeypatch):
    preferences.add("dislike", "judías verdes")
    food = {"id": 1, "name": "x", "kcal_100g": 100, "protein_100g": 10, "carbs_100g": 10, "fat_100g": 3}

    def dish(name):
        return {
            "title": name,
            "minutes": 10,
            "steps": ["Cocinar"],
            "extras": [],
            "ingredients": [{"food_item": name, "quantity_grams": 500}],
        }

    calls = []

    def fake_agent(target, goal, hints, note, meal_names, fixed):
        calls.append(note)
        first = "Judías verdes" if len(calls) == 1 else "Patata"
        return {m: dish(first if m == "cena" else "Arroz") for m in meal_names}

    monkeypatch.setattr(dg, "_call_agent_for_day", fake_agent)
    monkeypatch.setattr(dg, "resolve_names", lambda names, progress=None: {n: food for n in names})
    target = {"kcal": 2000, "protein_g": 200, "carbs_g": 200, "fat_g": 60}
    steps = []
    day = dg.generate_day(target, "maintenance", {}, progress=lambda t, d="", lv="info": steps.append((t, d)))
    assert len(calls) == 2 and "Judías verdes" in calls[1]
    assert all(i["food_item"] != "Judías verdes" for m in day["meals"] for i in m["ingredients"])
    assert any(t.startswith("Descarto") and "judías verdes" in d for t, d in steps)


def test_gustos_page_adds_and_removes():
    assert "Mis gustos" in client.get("/gustos").text
    html = client.post("/gustos", data={"kind": "dislike", "name": "  Judías   verdes "}).text
    assert 'chip-pref kind-dislike">judías verdes' in html
    pref_id = preferences.all_prefs()["dislike"][-1]["id"]
    assert 'chip-pref kind-dislike">judías verdes' not in client.post(f"/gustos/{pref_id}/quitar").text


def test_dislike_button_next_to_an_ingredient():
    html = client.post("/gustos/no-me-gusta", data={"name": "Judías verdes", "changeable": "1"}).text
    assert "no te lo volverá a proponer" in html and "data-change-meal" in html
    assert any(p["name"] == "judías verdes" for p in preferences.all_prefs()["dislike"])


def test_nutri_proposes_a_taste_and_it_is_saved_only_on_confirm():
    session = chat.create_session()
    action = nutri_tools.propose_taste(session, "dislike", "Judías verdes")
    assert preferences.all_prefs()["dislike"] == [] or all(
        p["name"] != "judías verdes" for p in preferences.all_prefs()["dislike"]
    )
    response = client.post(f"/chat/acciones/{action['action_id']}/confirmar")
    assert "No me gusta" in response.text
    assert any(p["name"] == "judías verdes" for p in preferences.all_prefs()["dislike"])


def test_dish_shows_household_measure_raw_weight_and_extras():
    from app.main import templates

    meal = {
        "meal_name": "merienda",
        "title": "Tostadas",
        "kcal": 300,
        "protein_g": 20,
        "carbs_g": 30,
        "fat_g": 8,
        "extras": ["sal", "orégano"],
        "steps": [],
        "ingredients": [
            {
                "food_item": "Pan integral",
                "quantity_grams": 85,
                "verified": True,
                "unit_name": "rebanada",
                "unit_plural": "rebanadas",
                "unit_grams": 30,
            },
            {"food_item": "Arroz", "quantity_grams": 80, "verified": True, "raw_weight": True},
        ],
    }
    html = templates.get_template("_dish.html").render({"meal": meal})
    assert "≈ 3 rebanadas" in html and "en crudo" in html and "Además: sal, orégano" in html
    assert 'aria-label="No me gusta: Pan integral"' in html


def test_grams_round_to_five_from_twenty():
    assert dg._round_grams(46) == 45 and dg._round_grams(21) == 20 and dg._round_grams(13) == 13
