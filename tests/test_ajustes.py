from datetime import date

from fastapi.testclient import TestClient

from app import preferences
from app.compensation import create_or_merge_compensation
from app.main import app
from app.profile import base_target, get_user_profile, target_for
from tests.helpers import profile_and_metric

client = TestClient(app)
DATA = {"age": 24, "sex": "M", "height_cm": 180.5, "activity_level": "moderado", "current_goal": "surplus"}


def test_the_profile_is_saved_and_answers_with_the_new_targets():
    profile_and_metric()
    before = target_for(date.today())["kcal"]
    assert client.post("/ajustes", data=DATA).status_code == 200
    assert get_user_profile() == DATA and target_for(date.today())["kcal"] != before
    html = client.get("/ajustes").text
    assert 'value="180.5"' in html and "Ganar" in html and "Moderada" in html


def test_values_out_of_range_are_rejected():
    for wrong in ({"age": 3}, {"height_cm": 18}, {"sex": "X"}, {"current_goal": "volar"}):
        assert client.post("/ajustes", data=DATA | wrong).status_code in (400, 422)
    assert get_user_profile() is None


def test_there_is_no_target_without_a_measurement():
    client.post("/ajustes", data=DATA)
    assert base_target(get_user_profile()) is None and client.get("/ajustes").status_code == 200


def test_the_target_includes_the_pending_compensation():
    profile_and_metric()
    base = target_for(date.today())["kcal"]
    create_or_merge_compensation(
        {"kcal_delta": 300.0, "protein_g_delta": 0.0, "carbs_g_delta": 0.0, "fat_g_delta": 0.0}
    )
    assert round(base - target_for(date.today())["kcal"]) == 100  # spread over three days


def test_tastes_are_added_and_removed():
    html = client.post("/ajustes/gustos", data={"kind": "dislike", "name": "  Judías   verdes "}).text
    assert "judías verdes" in html
    pref_id = preferences.all_prefs()["dislike"][0]["id"]
    assert "judías verdes" not in client.post(f"/ajustes/gustos/{pref_id}/quitar").text
