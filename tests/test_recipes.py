import json
from datetime import date

from fastapi.testclient import TestClient

from app import diary, recipes
from app.db import get_connection
from app.diet_generator import _day_totals, _resolve_meal, fine_tune, generate_day, within_tolerance
from app.main import app
from tests.helpers import food, plan, profile_and_metric
from tests.test_diet_generator import _fake_result

client = TestClient(app)

FAKE = {
    "pechuga de pollo": {"id": 1, "kcal_100g": 110, "protein_100g": 23, "carbs_100g": 0, "fat_100g": 2},
    "arroz basmati": {"id": 2, "kcal_100g": 350, "protein_100g": 8, "carbs_100g": 77, "fat_100g": 1},
    "aceite de oliva": {"id": 3, "kcal_100g": 900, "protein_100g": 0, "carbs_100g": 0, "fat_100g": 100},
}

DISH = {
    "title": "Pollo al curry con arroz",
    "minutes": 25,
    "ingredients": [
        {"food_item": "pechuga de pollo", "quantity_grams": 200},
        {"food_item": "arroz basmati", "quantity_grams": 80},
        {"food_item": "aceite de oliva", "quantity_grams": 10},
    ],
    "steps": ["Cuece el arroz 12 min.", "Dora el pollo en dados.", "Mezcla con el curry."],
}


def _patch_foods(monkeypatch, find):
    """Catalogue lookups in tests: by name, without the database or Claude picking products."""
    monkeypatch.setattr("app.diet_generator.find_matching_food", find)
    monkeypatch.setattr("app.diet_generator.resolve_names", lambda names: {n: find(n) for n in names})


def test_a_dish_adds_up_its_ingredients_from_the_catalogue(monkeypatch):
    _patch_foods(monkeypatch, lambda name: FAKE.get(name))
    meal = _resolve_meal("comida", DISH)
    assert meal["title"] == "Pollo al curry con arroz"
    assert len(meal["ingredients"]) == 3 and meal["verified"]
    assert meal["kcal"] == 220 + 280 + 90
    assert meal["protein_g"] == 46 + 6.4
    assert meal["steps"] == DISH["steps"]


def test_an_unknown_ingredient_counts_zero_and_marks_the_dish_unverified(monkeypatch):
    _patch_foods(monkeypatch, lambda name: FAKE.get(name))
    dish = {**DISH, "ingredients": DISH["ingredients"] + [{"food_item": "salsa rara", "quantity_grams": 30}]}
    meal = _resolve_meal("comida", dish)
    assert not meal["verified"]
    assert meal["kcal"] == 220 + 280 + 90


def test_generate_day_returns_dishes_with_recipe(monkeypatch):
    proposal = {name: DISH for name in ("desayuno", "comida", "merienda", "cena")}

    async def fake_query(prompt, options):
        assert "plato" in options.system_prompt
        yield _fake_result(proposal)

    monkeypatch.setattr("app.diet_generator.query", fake_query)
    _patch_foods(monkeypatch, lambda name: FAKE.get(name))
    day = generate_day({"kcal": 2360, "protein_g": 209.6, "carbs_g": 246.4, "fat_g": 59.2}, "deficit")
    assert day["within_tolerance"] and day["attempts"] == 1
    assert all(len(m["ingredients"]) == 3 and m["steps"] for m in day["meals"])


def _dish_in_the_day() -> int:
    """Put DISH in today's dinner through a proposal, eat it, and give its recipe id."""
    ids = {
        "pechuga de pollo": food("Pechuga de pollo", 110, 23, 0, 2),
        "arroz basmati": food("Arroz basmati", 350, 8, 77, 1),
        "aceite de oliva": food("Aceite de oliva", 900, 0, 0, 100),
    }
    macros = {"kcal": 100.0, "protein_g": 10.0, "carbs_g": 10.0, "fat_g": 1.0}
    ingredients = [
        {**i, **macros, "matched_food_id": ids[i["food_item"]], "verified": True, "fixed": False}
        for i in DISH["ingredients"]
    ]
    meal = {**DISH, **macros, "meal_name": "cena", "ingredients": ingredients}
    state = {"day": date.today().isoformat(), "meals": [meal]}
    assert client.post("/comer/usar", data={"state": json.dumps(state)}).status_code == 200
    assert diary.eat_planned("cena")
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT recipe_id FROM meal_recipes WHERE meal_name = 'cena'")
        return cur.fetchone()[0]


def test_eating_a_proposed_dish_stores_each_ingredient_and_its_recipe():
    profile_and_metric()
    recipe_id = _dish_in_the_day()
    assert len(diary.eaten_on(date.today())["items"]) == 3
    assert recipes.get_recipe(recipe_id)["title"] == "Pollo al curry con arroz"


def _ask_full(recipe_id: int | None) -> str:
    items = [{"food": i["food_item"], "grams": i["quantity_grams"]} for i in DISH["ingredients"]]
    dish = {"title": DISH["title"], "steps": DISH["steps"], "recipe_id": recipe_id, "items": items}
    response = client.post("/receta/completa", data={"dish": json.dumps(dish)})
    assert response.status_code == 200
    return response.text


def test_full_recipe_is_written_once_and_then_reused(monkeypatch):
    recipe_id = _dish_in_the_day()
    calls = []

    def fake_full(title, ingredients, steps):
        calls.append(ingredients)
        return {"steps": ["Paso largo 1", "Paso largo 2", "b"], "tips": ["Truco"], "storage": "3 días"}

    monkeypatch.setattr("app.recipes.full_recipe", fake_full)
    assert "Paso largo 2" in _ask_full(recipe_id) and "3 días" in _ask_full(recipe_id)
    assert len(calls) == 1
    assert [i["food_item"] for i in calls[0]] == [i["food_item"] for i in DISH["ingredients"]]


def test_full_recipe_for_a_dish_not_used_yet_stores_nothing(monkeypatch):
    monkeypatch.setattr(
        "app.recipes.full_recipe",
        lambda title, ingredients, steps: {"steps": [f"Haz {title}", "b", "c"], "tips": [], "storage": ""},
    )
    assert "Haz Pollo al curry con arroz" in _ask_full(None)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM recipes")
        assert cur.fetchone()[0] == 0


def test_plan_meal_recipe_is_made_once_with_the_exact_grams(monkeypatch):
    version = plan([("Dia 1", "cena", "Merluza", 180, None), ("Dia 1", "cena", "Patata", 250, None)])
    seen = []

    def fake_quick(meal, ingredients):
        seen.append(ingredients)
        return {"title": "Merluza al horno con patatas", "minutes": 35, "steps": ["Hornea", "Sirve"]}

    monkeypatch.setattr("app.recipes.quick_recipe", fake_quick)
    form = {"version_id": version, "day_label": "Dia 1", "meal": "cena"}
    for _ in range(2):
        assert "Merluza al horno con patatas" in client.post("/receta/comida", data=form).text
    assert seen == [
        [{"food_item": "Merluza", "quantity_grams": 180.0}, {"food_item": "Patata", "quantity_grams": 250.0}]
    ]
    assert client.post("/receta/comida", data=form | {"meal": "merienda"}).status_code == 404


def test_craving_goes_inside_its_dish_with_its_exact_grams(monkeypatch):
    sloppy = {**DISH, "ingredients": [{"food_item": "Pechuga de pollo", "quantity_grams": 150}]}
    prompts = []

    async def fake_query(prompt, options):
        prompts.append(prompt)
        yield _fake_result({"comida": {**DISH, "ingredients": DISH["ingredients"][1:]}, "cena": sloppy})

    monkeypatch.setattr("app.diet_generator.query", fake_query)
    _patch_foods(monkeypatch, lambda name: FAKE.get(name.lower()))
    craving = {"food_item": "aceite de oliva", "quantity_grams": 20}
    day = generate_day(
        {"kcal": 1000, "protein_g": 80, "carbs_g": 60, "fat_g": 40},
        "deficit",
        meal_names=("comida", "cena"),
        craving=craving,
    )
    oil = day["meals"][0]["ingredients"][-1]  # where Claude already used it
    assert oil["food_item"] == "aceite de oliva" and oil["quantity_grams"] == 20 and oil["fixed"]
    assert oil["kcal"] == 180  # 20 g of oil, untouched by the fine-tuning
    assert "aceite de oliva (20 g" in prompts[0]


def test_fine_tune_brings_a_rough_day_into_the_margin_without_touching_the_craving(monkeypatch):
    foods = {
        **FAKE,
        "yogur": {"id": 4, "kcal_100g": 60, "protein_100g": 10, "carbs_100g": 4, "fat_100g": 0.2},
        "chocolate": {"id": 5, "kcal_100g": 550, "protein_100g": 8, "carbs_100g": 30, "fat_100g": 42},
    }
    _patch_foods(monkeypatch, lambda name: foods.get(name))
    lunch = _resolve_meal("comida", DISH)
    snack = _resolve_meal(
        "merienda",
        {
            "title": "Yogur con chocolate",
            "minutes": 2,
            "ingredients": [
                {"food_item": "chocolate", "quantity_grams": 30, "fixed": True},
                {"food_item": "yogur", "quantity_grams": 150},
            ],
            "steps": ["Mezcla."],
        },
    )
    target = {"kcal": 1050, "protein_g": 85, "carbs_g": 90, "fat_g": 35}
    assert not within_tolerance(_day_totals([lunch, snack]), target)

    tuned = fine_tune([lunch, snack], target)
    assert within_tolerance(_day_totals(tuned), target)
    chocolate = tuned[1]["ingredients"][0]
    assert chocolate["quantity_grams"] == 30 and chocolate["fixed"]
    for ing in tuned[0]["ingredients"]:
        assert ing["quantity_grams"] == round(ing["quantity_grams"])


def test_craving_named_slightly_differently_by_claude_is_not_added_twice(monkeypatch):
    from app.diet_generator import _enforce_fixed

    dish = {
        "title": "Yogur con chocolate",
        "ingredients": [
            {"food_item": "Chocolate negro 70%", "quantity_grams": 31},
            {"food_item": "Yogur", "quantity_grams": 150},
        ],
    }
    fixed = _enforce_fixed(dish, {"food_item": "Chocolate negro", "quantity_grams": 30})
    chocolates = [i for i in fixed["ingredients"] if "chocolate" in i["food_item"].lower()]
    assert len(chocolates) == 1 and chocolates[0]["quantity_grams"] == 30 and chocolates[0]["fixed"]


def test_ingredients_missing_from_the_catalogue_get_one_chance_to_be_swapped(monkeypatch):
    with_gap = {name: DISH for name in ("comida", "cena")}
    with_gap["cena"] = {
        **DISH,
        "ingredients": DISH["ingredients"] + [{"food_item": "skyr", "quantity_grams": 100}],
    }
    fixed_day = {name: DISH for name in ("comida", "cena")}
    answers = [with_gap, fixed_day]
    prompts = []

    async def fake_query(prompt, options):
        prompts.append(prompt)
        yield _fake_result(answers[len(prompts) - 1])

    monkeypatch.setattr("app.diet_generator.query", fake_query)
    _patch_foods(monkeypatch, lambda name: FAKE.get(name))
    target = {"kcal": 1180, "protein_g": 104.8, "carbs_g": 123.2, "fat_g": 29.6}
    day = generate_day(target, "deficit", meal_names=("comida", "cena"))
    assert day["attempts"] == 2 and day["within_tolerance"]
    assert "No estan en el catalogo del supermercado: skyr" in prompts[1]
    assert all(i["verified"] for m in day["meals"] for i in m["ingredients"])
