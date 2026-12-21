"""Shopping list: exact Mercadona products per ingredient, packages, prices, remembered choices."""

import json

import pytest
from fastapi.testclient import TestClient

from app import shopping
from app.db import get_connection
from app.main import app

client = TestClient(app)

LIVE = {}  # mercadona id -> what the website would answer (None = no longer sold)


@pytest.fixture(autouse=True)
def fake_mercadona(monkeypatch):
    LIVE.clear()
    monkeypatch.setattr(shopping, "_fetch_live", lambda mid: LIVE.get(mid, {}))


def _food(pid, name, category, price, size, fmt):
    LIVE[pid] = {
        "price": price,
        "package_size": size,
        "size_format": fmt,
        "packaging": "Paquete",
        "thumbnail": None,
    }
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO foods (mercadona_product_id, name, category, kcal_100g, protein_100g, "
            "carbs_100g, fat_100g) VALUES (%s, %s, %s, 100, 10, 10, 1) RETURNING id",
            (pid, name, category),
        )
        return cur.fetchone()[0]


def _seed():
    return {
        "chicken": _food("p1", "Filetes de pechuga de pollo", "Aves y pollo", 4.5, 0.5, "kg"),
        "chicken2": _food("p4", "Solomillos de pechuga de pollo", "Aves y pollo", 5.2, 0.6, "kg"),
        "rice": _food("p2", "Arroz basmati Hacendado", "Arroz", 2.1, 1, "kg"),
        "egg": _food("p3", "Huevos grandes L", "Huevos", 3.05, 12, "ud"),
    }


def _day(ids, chicken, rice, eggs):
    return [
        {
            "meal_name": "comida",
            "ingredients": [
                {
                    "food_item": "Pechuga de pollo",
                    "quantity_grams": chicken,
                    "matched_food_id": ids["chicken"],
                },
                {"food_item": "Arroz basmati", "quantity_grams": rice, "matched_food_id": ids["rice"]},
            ],
        },
        {
            "meal_name": "desayuno",
            "ingredients": [
                {
                    "food_item": "Huevo",
                    "quantity_grams": eggs,
                    "matched_food_id": ids["egg"],
                    "unit_name": "huevo",
                    "unit_plural": "huevos",
                    "unit_grams": 60,
                },
                {"food_item": "Cebolla", "quantity_grams": 50},
            ],
        },
    ]


def _lines(shop):
    return {li["key"]: (s["section"], li) for s in shop["sections"] for li in s["lines"]}


def test_three_days_one_line_per_ingredient_with_packages_and_price():
    ids = _seed()
    for chicken, rice, eggs in [(200, 80, 120), (150, 70, 60), (250, 90, 180)]:
        shopping.add_day("día", _day(ids, chicken, rice, eggs))
    shop = shopping.build_list()
    lines = _lines(shop)
    section, chicken = lines["pechuga de pollo"]
    assert section == "Carne" and chicken["need"]["grams"] == 600 and chicken["packages"] == 2
    assert (
        lines["arroz basmati"][1]["packages"] == 1 and lines["arroz basmati"][0] == "Arroz, legumbres y pasta"
    )
    assert lines["huevo"][1]["packages"] == 1  # 360 g = 6 eggs, one box of 12
    assert lines["cebolla"][0] == "Sin datos del catálogo"
    assert shop["total"] == round(2 * 4.5 + 2.1 + 3.05, 2)


def test_chosen_product_is_used_and_remembered():
    ids = _seed()
    shopping.add_day("día", _day(ids, 600, 80, 120))
    client.post("/compra/elegir", data={"key": "pechuga de pollo", "food_id": ids["chicken2"]})
    shopping.clear()
    shopping.add_day("otra semana", _day(ids, 600, 80, 120))
    line = _lines(shopping.build_list())["pechuga de pollo"][1]
    assert line["product"]["name"] == "Solomillos de pechuga de pollo" and line["remembered"]
    assert line["packages"] == 1  # 600 g in a 0,6 kg tray


def test_quantity_have_it_and_tick():
    ids = _seed()
    shopping.add_day("día", _day(ids, 200, 80, 120))
    client.post("/compra/cantidad", data={"key": "arroz basmati", "packages": 0})
    client.post("/compra/tachar", data={"key": "huevo"})
    shop = shopping.build_list()
    lines = _lines(shop)
    assert lines["arroz basmati"][0] == "Ya lo tengo" and lines["huevo"][1]["checked"]
    assert shop["checked"] == 1


def test_search_and_add_by_hand():
    ids = _seed()
    html = client.get("/compra/buscar", params={"q": "huevos"}).text
    assert "Huevos grandes L" in html and "Añadir" in html
    body = client.post("/compra/anadir", data={"food_id": ids["egg"]}).text
    assert "Añadido a mano" in body and "3,05 €" in body


def test_options_and_products_no_longer_sold():
    ids = _seed()
    LIVE["p4"] = None
    html = client.get(
        "/compra/opciones",
        params={"key": "pechuga de pollo", "name": "Pechuga de pollo", "current": ids["chicken"]},
    ).text
    assert "Filetes de pechuga de pollo" in html and "Elegido" in html
    assert "Solomillos de pechuga de pollo" not in html


def test_packages_for():
    assert shopping.packages_for(1200, {"package_size": 0.5, "size_format": "kg"}) == 3
    assert shopping.packages_for(500, {"package_size": 0.5, "size_format": "kg"}) == 1
    assert shopping.packages_for(780, {"package_size": 12, "size_format": "ud"}, unit_grams=60) == 2
    assert shopping.packages_for(0, {"package_size": 1, "size_format": "kg"}) == 0


def test_add_day_from_generar_and_menu():
    ids = _seed()
    form = {f"meal_{m['meal_name']}_json": json.dumps(m) for m in _day(ids, 200, 80, 120)}
    assert "Tu lista tiene 1 día" in client.post("/compra/dia", data=form).text
    assert 'href="/compra"' in client.get("/mas").text


def test_unavailable_default_is_replaced_and_plan_not_added_twice(monkeypatch):
    ids = _seed()
    LIVE["p1"] = None  # the plan's chicken is no longer sold
    shopping.add_day("día", _day(ids, 600, 80, 120))
    line = _lines(shopping.build_list())["pechuga de pollo"][1]
    assert line["product"]["name"] == "Solomillos de pechuga de pollo"
    assert line["replaced"] == "Filetes de pechuga de pollo"
    week = [{"label": "Plan · Dia 1", "meals": _day(ids, 100, 50, 60)}]
    monkeypatch.setattr(shopping, "plan_week", lambda: week)
    client.post("/compra/plan")
    client.post("/compra/plan")
    assert [d["label"] for d in shopping.days()].count("Plan · Dia 1") == 1


def test_huge_format_is_swapped_for_a_small_one_unless_the_user_picked_it():
    whole = _food("h1", "Jamón serrano Coren", "Jamón serrano", 65, 7.5, "kg")
    _food("h2", "Jamón serrano lonchas", "Jamón serrano", 3.95, 0.24, "kg")
    ham = {"food_item": "Jamón serrano", "quantity_grams": 180, "matched_food_id": whole}
    shopping.add_day("día", [{"meal_name": "cena", "ingredients": [ham]}])
    line = _lines(shopping.build_list())["jamon serrano"][1]
    assert line["product"]["name"] == "Jamón serrano lonchas" and line["cost"] == 3.95
    shopping.choose("jamon serrano", whole)
    assert _lines(shopping.build_list())["jamon serrano"][1]["product"]["id"] == whole
