from fastapi.testclient import TestClient

from app.main import app
from scripts.sync_vbrain_theme import build_css, build_js

client = TestClient(app)


def test_every_page_loads_vbrain_tokens_and_both_navs():
    html = client.get("/perfil").text
    assert "/static/vb-theme.css" in html and "/static/app.css" in html
    assert 'class="sidebar' in html and 'class="tabbar' in html and 'class="subnav' in html


def test_static_theme_files_are_served():
    for name in ("vb-theme.css", "vb-themes.js", "app.css", "app.js"):
        assert client.get(f"/static/{name}").status_code == 200


def test_evolucion_shows_the_charts():
    response = client.get("/evolucion")
    assert response.status_code == 200
    assert "chart-weight" in response.text


def test_mas_lists_secondary_pages_and_appearance():
    html = client.get("/mas").text
    for href in ("/generar-dieta", "/antojo", "/corregir", "/macros", "/medidas", "/perfil"):
        assert f'href="{href}"' in html
    assert 'id="apariencia"' in html


def test_sync_turns_tailwind_theme_into_plain_css_and_keeps_only_tokens():
    css = build_css(
        '@import "tailwindcss";\n@theme { --color-bg: #000; }\n:root { --app-bg: #111; }\n'
        'html[data-theme="x"] { --color-bg: #222; }\n.md { color: red; }\n'
        ".glass { background: var(--color-panel); }"
    )
    assert ":root {\n  --color-bg: #000;" in css
    assert 'html[data-theme="x"]' in css and ".glass" in css
    assert ".md" not in css and "tailwindcss" not in css


def test_sync_reads_theme_list_from_appearance():
    js = build_js(
        "export const THEMES = [\n  { id: 'noche', label: 'Noche', light: false, swatch: 'x' },\n] as const\n"
        "export const ACCENTS = [\n  { id: 'original', label: 'Del diseño', swatch: 'y' },\n] as const\n"
    )
    assert '"id": "noche"' in js and '"light": false' in js and '"label": "Del diseño"' in js
