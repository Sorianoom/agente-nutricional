"""Shopping list: each product once, grams summed over the days, grouped by supermarket section."""

import json

from fastapi.testclient import TestClient

from app import shopping
from app.db import get_connection
from app.main import app

client = TestClient(app)


def _food(pid, name, category):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO foods (mercadona_product_id, name, category, kcal_100g, protein_100g, "
            "carbs_100g, fat_100g) "
            "VALUES (%s, %s, %s, 100, 10, 10, 1) RETURNING id",
            (pid, name, category),
        )
        return cur.fetchone()[0]


def _day(chicken, rice, egg_grams):
    return [
        {
            "meal_name": "comida",
            "ingredients": [
                {"food_item": "Pechuga de pollo", "quantity_grams": chicken, "matched_food_id": CHICKEN},
                {"food_item": "Arroz basmati", "quantity_grams": rice, "matched_food_id": RICE},
            ],
        },
        {
            "meal_name": "desayuno",
            "ingredients": [
                {
                    "food_item": "Huevo",
                    "quantity_grams": egg_grams,
                    "matched_food_id": EGG,
                    "unit_name": "huevo",
                    "unit_plural": "huevos",
                    "unit_grams": 60,
                },
                {"food_item": "Cebolla", "quantity_grams": 50},
            ],
        },
    ]


CHICKEN = RICE = EGG = None


def _seed():
    global CHICKEN, RICE, EGG
    CHICKEN = _food("p1", "Filetes de pechuga de pollo", "Aves y pollo")
    RICE = _food("p2", "Arroz basmati Hacendado", "Arroz")
    EGG = _food("p3", "Huevos frescos L", "Huevos")


def test_three_days_sum_each_product_once_in_its_section():
    _seed()
    for chicken, rice, eggs in [(200, 80, 120), (150, 70, 60), (250, 90, 180)]:
        shopping.add_day("día", _day(chicken, rice, eggs))
    sections = {s["section"]: s["items"] for s in shopping.build_list()}
    assert [i["grams"] for i in sections["Carne"]] == [600]
    assert [i["grams"] for i in sections["Arroz, legumbres y pasta"]] == [240]
    egg = sections["Huevos, leche y yogures"][0]
    assert egg["grams"] == 360 and egg["units"] == 6
    assert sections["Sin datos del catálogo"][0]["grams"] == 150
    names = [i["product"] or i["name"] for items in sections.values() for i in items]
    assert len(names) == len(set(names)) == 4
    order = list(sections)
    assert (
        order.index("Carne") < order.index("Huevos, leche y yogures") < order.index("Sin datos del catálogo")
    )


def test_page_add_from_generar_remove_and_clear():
    _seed()
    form = {f"meal_{m['meal_name']}_json": json.dumps(m) for m in _day(200, 80, 120)}
    response = client.post("/compra/dia", data=form)
    assert "Tu lista tiene 1 día" in response.text
    page = client.get("/compra").text
    assert "Filetes de pechuga de pollo" in page and "≈ 2 huevos" in page and "Carne" in page
    day_id = shopping.days()[0]["id"]
    assert "La lista está vacía" in client.post(f"/compra/{day_id}/quitar").text
    shopping.add_day("x", _day(1, 1, 1))
    assert "La lista está vacía" in client.post("/compra/vaciar").text


def test_menu_has_the_shopping_list():
    assert 'href="/compra"' in client.get("/mas").text
