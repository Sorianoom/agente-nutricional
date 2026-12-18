import json
from datetime import date

from fastapi.testclient import TestClient

from app import chat, nutri_tools
from app.db import get_connection
from app.main import app

client = TestClient(app)


def _seed_food(name="Copos de avena", kcal=372, protein=13.5, carbs=58.7, fat=7.0):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO foods (mercadona_product_id, name, kcal_100g, protein_100g, carbs_100g, fat_100g) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (f"t-{name}", name, kcal, protein, carbs, fat),
        )


def _seed_profile_and_metric():
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO user_profile (id, age, sex, height_cm, activity_level, current_goal) "
            "VALUES (1, 29, 'M', 178, 'moderado', 'deficit')"
        )
        cur.execute(
            "INSERT INTO body_metrics (source_pdf_filename, measured_on, weight_kg, body_fat_pct) "
            "VALUES ('t', CURRENT_DATE, 80, 18)"
        )


def _events(body: str) -> list[dict]:
    return [json.loads(line[6:]) for line in body.split("\n\n") if line.startswith("data: ")]


def _fake_agent(*events):
    async def run(session_id, prompt):
        for event in events:
            if callable(event):
                event(session_id, prompt)
                continue
            yield event

    return run


def test_profile_and_target_without_profile():
    assert nutri_tools.profile_and_target()["profile"] is None


def test_today_reports_remaining_against_target():
    _seed_profile_and_metric()
    _seed_food()
    action = nutri_tools.propose_meal(chat.create_session(), "desayuno", [{"food": "avena", "grams": 60}])
    nutri_tools.confirm_action(action["action_id"])

    result = nutri_tools.today()
    assert result["items"][0]["meal"] == "desayuno"
    assert result["totals"]["kcal"] == round(372 * 0.6, 1)
    assert result["remaining"]["kcal"] == round(result["target"]["kcal"] - result["totals"]["kcal"], 1)


def test_search_foods_finds_partial_names():
    _seed_food()
    _seed_food("Pechuga de pollo", 110, 23, 0, 1.5)
    names = [f["name"] for f in nutri_tools.search_foods("pollo")]
    assert names[0] == "Pechuga de pollo"


def test_proposed_meal_is_only_written_after_confirmation():
    _seed_food()
    session = chat.create_session()
    action = nutri_tools.propose_meal(session, "desayuno", [{"food": "avena", "grams": 60}])
    assert action["pending_confirmation"] is True
    assert action["items"][0]["food"] == "Copos de avena"
    assert nutri_tools.eaten_on(date.today())["items"] == []

    assert nutri_tools.confirm_action(action["action_id"])["meal"] == "desayuno"
    assert len(nutri_tools.eaten_on(date.today())["items"]) == 1
    assert nutri_tools.confirm_action(action["action_id"]) is None  # never twice


def test_propose_meal_rejects_unknown_meal_and_bad_grams():
    session = chat.create_session()
    assert "error" in nutri_tools.propose_meal(session, "brunch", [{"food": "x", "grams": 10}])
    assert "error" in nutri_tools.propose_meal(session, "cena", [{"food": "x", "grams": 0}])


def test_dismissed_action_cannot_be_confirmed():
    _seed_food()
    action = nutri_tools.propose_meal(chat.create_session(), "cena", [{"food": "avena", "grams": 50}])
    assert nutri_tools.dismiss_action(action["action_id"]) is True
    assert nutri_tools.confirm_action(action["action_id"]) is None


def test_chat_redirects_to_a_session_and_renders_it():
    response = client.get("/chat", follow_redirects=False)
    assert response.status_code == 303
    page = client.get(response.headers["location"])
    assert page.status_code == 200
    assert "Hola, soy Nutri" in page.text


def test_message_streams_reply_and_stores_both_sides(monkeypatch):
    _seed_food()
    session = chat.create_session()
    monkeypatch.setattr(
        chat,
        "run_agent",
        _fake_agent(
            {"type": "tool", "name": "proponer_comida"},
            lambda sid, _: nutri_tools.propose_meal(sid, "desayuno", [{"food": "avena", "grams": 60}]),
            {"type": "delta", "text": "Te lo "},
            {"type": "delta", "text": "preparo."},
            {"type": "result", "text": "Te lo preparo.", "error": False},
        ),
    )
    response = client.post(f"/chat/{session}/mensajes", data={"texto": "He desayunado avena"})
    events = _events(response.text)

    assert [e["type"] for e in events] == ["tool", "delta", "delta", "done"]
    assert events[0]["label"] == "Preparando el registro"
    assert "Confirmar" in events[-1]["html"]
    stored = chat.messages_of(session)
    assert [m["role"] for m in stored] == ["user", "assistant"]
    assert stored[1]["actions"][0]["status"] == "pending"
    assert chat.list_sessions()[0]["title"] == "He desayunado avena"


def test_agent_failure_becomes_a_visible_message(monkeypatch):
    session = chat.create_session()

    async def broken(session_id, prompt):
        raise RuntimeError("quota")
        yield  # pragma: no cover

    monkeypatch.setattr(chat, "run_agent", broken)
    events = _events(client.post(f"/chat/{session}/mensajes", data={"texto": "hola"}).text)
    assert "No he podido responder" in events[-1]["html"]


def test_follow_up_prompt_includes_the_conversation():
    history = [{"role": "user", "content": "hola"}, {"role": "assistant", "content": "¡Hola!"}]
    prompt = chat.build_prompt(history, "¿y ahora?")
    assert "Usuario: hola" in prompt and "Nutri: ¡Hola!" in prompt and prompt.endswith("¿y ahora?")
    assert chat.build_prompt([], "primera") == "primera"


def test_confirm_endpoint_logs_the_meal():
    _seed_food()
    action = nutri_tools.propose_meal(chat.create_session(), "merienda", [{"food": "avena", "grams": 40}])
    response = client.post(f"/chat/acciones/{action['action_id']}/confirmar")
    assert "Apuntado en merienda" in response.text
    again = client.post(f"/chat/acciones/{action['action_id']}/confirmar")
    assert "ya no está pendiente" in again.text


def test_empty_message_is_rejected():
    session = chat.create_session()
    assert client.post(f"/chat/{session}/mensajes", data={"texto": "   "}).status_code == 400


def test_plan_tool_gives_todays_nutritionist_meals_with_grams():
    assert nutri_tools.plan_today()["plan"] is None
    label = f"Dia {date.today().weekday() + 1}"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO diet_versions (source_pdf_filename, valid_from)"
            " VALUES ('p.pdf', '2026-01-01') RETURNING id"
        )
        version_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO diet_meals (diet_version_id, day_label, meal_name, food_item, quantity_grams) "
            "VALUES (%s, %s, 'cena', 'Merluza', 180)",
            (version_id, label),
        )
    plan = nutri_tools.plan_today()
    assert plan["comidas"] == {"cena": [{"alimento": "Merluza", "gramos": 180.0}]}
    assert "mcp__nutri__plan_de_hoy" in nutri_tools.tool_names() or any(
        n.endswith("__plan_de_hoy") for n in nutri_tools.tool_names()
    )


def test_nutri_knows_how_to_give_quick_or_full_recipes():
    assert "Recetas:" in chat.SYSTEM_PROMPT and "receta completa" in chat.SYSTEM_PROMPT
