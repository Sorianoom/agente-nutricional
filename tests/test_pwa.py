import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

TEMPLATES = Path("app/templates")
# Words that, in Spanish UI text, always carry an accent.
UNACCENTED = re.compile(
    r"\b(dia|dias|Dia|Proteina|proteina|Metodo|metodo|Ultimo|ultimo|ningun|todavia|Compensacion|"
    r"Historico|Evolucion|Informacion|calorias|Aun|despues|tambien|aqui)\b"
)


def visible_text(html: str) -> str:
    html = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", html)
    html = re.sub(r"\{\{[\s\S]*?\}\}|\{%[\s\S]*?%\}|\{#[\s\S]*?#\}", " ", html)
    attrs = " ".join(re.findall(r'(?:placeholder|title|aria-label|hx-confirm|alt)="([^"]*)"', html))
    return re.sub(r"<[^>]*>", " ", html) + " " + attrs


def test_manifest_is_installable():
    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200
    data = json.loads(response.text)
    assert data["display"] == "standalone" and data["start_url"] == "/"
    sizes = {icon["sizes"] for icon in data["icons"]}
    assert {"192x192", "512x512"} <= sizes
    assert any(icon.get("purpose") == "maskable" for icon in data["icons"])
    for icon in data["icons"]:
        assert client.get(icon["src"]).status_code == 200


def test_service_worker_served_from_root():
    response = client.get("/sw.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert client.get("/static/offline.html").status_code == 200


def test_pages_link_manifest_and_touch_icon():
    html = client.get("/mas").text
    assert 'rel="manifest"' in html
    assert 'rel="apple-touch-icon"' in html


def test_profile_options_are_in_spanish():
    html = client.get("/perfil").text
    assert "Déficit" in html and "Mantenimiento" in html and "Hombre" in html


def test_no_unaccented_words_in_templates():
    found = []
    for path in sorted(TEMPLATES.glob("*.html")):
        for match in UNACCENTED.finditer(visible_text(path.read_text(encoding="utf-8"))):
            found.append(f"{path.name}: {match.group(0)}")
    assert found == []
