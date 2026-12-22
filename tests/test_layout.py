from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.food_icons import icon_for
from app.main import MOVED, app

client = TestClient(app)


@pytest.mark.parametrize("path", ["/", "/comer", "/chat", "/compra", "/progreso", "/ajustes"])
def test_every_page_has_the_same_menu(path):
    html = client.get(path).text
    for href in ("/", "/comer", "/chat", "/compra", "/progreso"):
        assert f'href="{href}"' in html
    assert "/static/app.css" in html and "/static/app.js" in html


def test_links_to_the_old_pages_still_arrive_somewhere():
    for old, new in MOVED.items():
        response = client.get(old, follow_redirects=False)
        assert response.status_code == 301 and response.headers["location"] == new
        assert client.get(old).status_code == 200


def test_every_food_has_a_drawing():
    expected = {
        "Pechuga de pollo": "meat",
        "Copos de avena": "grain",
        "Aceite de oliva virgen": "bottle",
        "Huevos grandes L": "egg",
        "Algo que no conozco": "bowl",
    }
    for name, icon in expected.items():
        assert icon_for(name) == icon, name
        for suffix in ("", "-off"):
            assert Path(f"app/static/food/{icon}{suffix}.webp").exists()
