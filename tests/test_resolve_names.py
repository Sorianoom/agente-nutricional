from app import diet_generator
from app.db import get_connection
from app.diet_generator import resolve_names


def _food(name: str, kcal: float) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO foods (mercadona_product_id, name, kcal_100g, protein_100g, carbs_100g, fat_100g) "
            "VALUES (%s, %s, %s, 10, 10, 1) RETURNING id",
            (f"t-{name}", name, kcal),
        )
        return cur.fetchone()[0]


def test_claude_picks_the_right_product_among_similar_ones(monkeypatch):
    diet_generator._PICKED.clear()
    raw = _food("Arroz basmati Hacendado", 350)
    cooked = _food("Arroz cocido basmati Sabroz", 140)
    _food("Sidra natural Polían", 40)
    skyr = _food("Skyr natural Hacendado", 63)
    asked = []

    def fake_picks(candidates):
        asked.append(candidates)
        return {
            "picks": [
                {"ingredient": "Arroz basmati", "product_id": raw},
                {"ingredient": "Skyr", "product_id": skyr},
            ]
        }

    monkeypatch.setattr("app.diet_generator._call_agent_for_picks", fake_picks)
    foods = resolve_names(["Arroz basmati", "Skyr", "Arroz basmati"])
    assert foods["Arroz basmati"]["id"] == raw and foods["Skyr"]["id"] == skyr
    offered = {f["id"] for f in asked[0]["Arroz basmati"]}
    assert {raw, cooked} <= offered
    assert len(asked) == 1  # the repeated name is asked once

    # Remembered: no second call for the same names.
    resolve_names(["Arroz basmati", "skyr"])
    assert len(asked) == 1


def test_reviewed_alias_wins_and_unknown_food_stays_unmatched(monkeypatch):
    diet_generator._PICKED.clear()
    food_id = _food("Filetes pechuga de pollo", 110)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO food_aliases (alias, food_id) VALUES ('pechuga de pollo', %s)", (food_id,))

    def no_claude(candidates):
        raise AssertionError(f"Claude should not be asked: {candidates}")

    monkeypatch.setattr("app.diet_generator._call_agent_for_picks", no_claude)
    foods = resolve_names(["Pechuga de pollo", "Xyzzy"])
    assert foods["Pechuga de pollo"]["id"] == food_id
    assert foods["Xyzzy"] is None


def test_claude_can_say_no_candidate_fits(monkeypatch):
    diet_generator._PICKED.clear()
    _food("Sidra natural Polían", 40)
    monkeypatch.setattr(
        "app.diet_generator._call_agent_for_picks",
        lambda candidates: {"picks": [{"ingredient": "Skyr natural", "product_id": None}]},
    )
    assert resolve_names(["Skyr natural"])["Skyr natural"] is None
