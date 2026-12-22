import json
from datetime import date

from fastapi.testclient import TestClient

from app import chat, nutri_tools
from app.db import get_connection
from app.diary import eaten_on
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
    assert eaten_on(date.today())["items"] == []

    assert nutri_tools.confirm_action(action["action_id"])["meal"] == "desayuno"
    assert len(eaten_on(date.today())["items"]) == 1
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
    assert "¿Qué has comido?" in page.text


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
    assert "Apuntar</button>" in events[-1]["html"]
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
    assert plan["comidas"] == {
        "cena": {"plato": "Merluza", "alimentos": [{"alimento": "Merluza", "gramos": 180.0}]}
    }
    assert "mcp__nutri__plan_de_hoy" in nutri_tools.tool_names() or any(
        n.endswith("__plan_de_hoy") for n in nutri_tools.tool_names()
    )


def test_nutri_knows_how_to_give_quick_or_full_recipes():
    assert "Recetas:" in chat.SYSTEM_PROMPT and "receta completa" in chat.SYSTEM_PROMPT


# A 1x1 JPEG is enough: the tests check the plumbing, not what Claude sees.
TINY_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f"
    "141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100"
    "ffc4001f0000010501010101010100000000000000000102030405060708090a0bffda0008010100003f00d2cf20ffd9"
)


def test_a_food_photo_reaches_the_agent_and_stays_in_the_conversation(monkeypatch):
    session = chat.create_session()
    seen = {}

    async def fake(session_id, prompt, image=None):
        seen.update(prompt=prompt, image=image)
        yield {"type": "result", "text": "Veo pollo con arroz.", "error": False}

    monkeypatch.setattr(chat, "run_agent", fake)
    response = client.post(
        f"/chat/{session}/mensajes",
        data={"texto": ""},
        files={"foto": ("plato.jpg", TINY_JPEG, "image/jpeg")},
    )
    assert response.status_code == 200
    assert seen["image"] == (TINY_JPEG, "image/jpeg")
    assert seen["prompt"] == chat.PHOTO_DEFAULT_TEXT

    stored = chat.messages_of(session)
    assert stored[0]["has_image"] and not stored[1]["has_image"]
    photo = client.get(f"/chat/fotos/{stored[0]['id']}")
    assert (
        photo.status_code == 200
        and photo.content == TINY_JPEG
        and photo.headers["content-type"] == "image/jpeg"
    )
    assert f'src="/chat/fotos/{stored[0]["id"]}"' in client.get(f"/chat/{session}").text
    assert "[foto]" in chat.build_prompt(stored, "¿y ahora?")


def test_photos_must_be_images_and_not_huge():
    session = chat.create_session()
    bad_type = client.post(f"/chat/{session}/mensajes", files={"foto": ("a.pdf", b"%PDF", "application/pdf")})
    assert bad_type.status_code == 400
    huge = b"\xff" * (chat.PHOTO_MAX_BYTES + 1)
    too_big = client.post(f"/chat/{session}/mensajes", files={"foto": ("a.jpg", huge, "image/jpeg")})
    assert too_big.status_code == 400


def test_the_photo_goes_to_claude_as_an_image_block():
    async def first():
        return [m async for m in chat._with_image("¿Qué es?", (TINY_JPEG, "image/jpeg"))]

    import anyio

    [message] = anyio.run(first)
    image, text = message["message"]["content"]
    assert image["type"] == "image" and image["source"]["media_type"] == "image/jpeg"
    assert text == {"type": "text", "text": "¿Qué es?"}


def test_grams_can_be_corrected_before_confirming():
    _seed_food()
    _seed_food(name="Arroz basmati", kcal=350, protein=8, carbs=77, fat=1)
    action = nutri_tools.propose_meal(
        chat.create_session(),
        "comida",
        [{"food": "avena", "grams": 40}, {"food": "arroz basmati", "grams": 120}],
    )
    response = client.post(f"/chat/acciones/{action['action_id']}/confirmar", data={"g0": "0", "g1": "90"})
    assert "Apuntado en comida" in response.text
    items = eaten_on(date.today())["items"]
    assert [(i["food"], i["grams"]) for i in items] == [("Arroz basmati", 90.0)]


def test_pending_card_lets_the_user_edit_grams(monkeypatch):
    _seed_food()
    session = chat.create_session()
    monkeypatch.setattr(
        chat,
        "run_agent",
        _fake_agent(
            lambda sid, _: nutri_tools.propose_meal(sid, "cena", [{"food": "avena", "grams": 60}]),
            {"type": "result", "text": "Listo.", "error": False},
        ),
    )
    html = _events(client.post(f"/chat/{session}/mensajes", data={"texto": "cena"}).text)[-1]["html"]
    assert 'name="g0"' in html and 'value="60"' in html


def test_reply_is_stored_even_if_the_client_goes_away(monkeypatch):
    import anyio

    session = chat.create_session()
    monkeypatch.setattr(chat, "KEEPALIVE_SECONDS", 0.05)

    async def slow(session_id, prompt):
        await anyio.sleep(0.2)
        yield {"type": "result", "text": "Ya está.", "error": False}

    monkeypatch.setattr(chat, "run_agent", slow)

    async def drop_after_first_chunk():
        stream = chat.reply_stream(session, "hola")
        first = await stream.__anext__()
        await stream.aclose()  # the phone lost the connection
        await anyio.sleep(0.5)  # the answer keeps going on the server
        return first

    first = anyio.run(drop_after_first_chunk)
    assert first.startswith(": ")  # keep-alive comment while Nutri thinks
    last = client.get(f"/chat/{session}/ultimo").json()
    assert last["role"] == "assistant" and "Ya está." in last["html"]


def test_food_search_takes_several_foods_in_one_call(monkeypatch):
    seen = []
    monkeypatch.setattr(
        nutri_tools, "search_foods", lambda text, limit=8: seen.append(text) or [{"name": text}]
    )
    result = nutri_tools.search_many({"textos": ["huevo", "jamón serrano", "huevo", " "]})
    assert list(result) == ["huevo", "jamón serrano"] and seen == ["huevo", "jamón serrano"]
    assert list(nutri_tools.search_many({"texto": "queso"})) == ["queso"]  # old single form still works
