"""Live progress for long tasks: steps stream to the page and the result arrives at the end."""

import json

from fastapi.testclient import TestClient

from app import jobs
from app.main import app

client = TestClient(app)


def _events(job_id: str) -> list[dict]:
    with client.stream("GET", f"/trabajos/{job_id}") as response:
        body = "".join(response.iter_text())
    return [json.loads(line[6:]) for line in body.split("\n") if line.startswith("data: ")]


def test_a_job_streams_its_steps_then_the_result():
    def work(job):
        job.step("Pensando", "detalle")
        job.step("Hecho", level="ok")
        return "<p>resultado</p>"

    job = jobs.start(work)
    events = _events(job.id)
    assert [e.get("text") for e in events[:2]] == ["Pensando", "Hecho"]
    assert events[-1] == {"type": "done", "html": "<p>resultado</p>"}


def test_a_failing_job_still_ends_with_a_readable_message():
    def work(job):
        raise RuntimeError("Claude no responde")

    job = jobs.start(work)
    events = _events(job.id)
    assert any(e.get("level") == "warn" and "Claude no responde" in e.get("detail", "") for e in events)
    assert "No se pudo terminar" in events[-1]["html"]


def test_unknown_job_says_so():
    assert "ya no está" in _events("nope")[-1]["html"]


def test_generate_day_reports_each_step(monkeypatch):
    from app import diet_generator as dg

    dish = {
        "title": "Tortilla",
        "minutes": 10,
        "steps": ["Batir"],
        "ingredients": [{"food_item": "huevo", "quantity_grams": 100}],
    }
    monkeypatch.setattr(dg, "_call_agent_for_day", lambda *a, **k: {m: dict(dish) for m in dg.MEAL_NAMES})
    food = {"id": 1, "name": "Huevo", "kcal_100g": 140, "protein_100g": 12, "carbs_100g": 1, "fat_100g": 10}
    monkeypatch.setattr(dg, "resolve_names", lambda names, progress=None: {n: food for n in names})
    steps = []
    target = {"kcal": 2000, "protein_g": 150, "carbs_g": 200, "fat_g": 60}
    dg.generate_day(
        target, "maintenance", {}, progress=lambda text, detail="", level="info": steps.append(text)
    )
    assert steps[0].startswith("Claude está pensando los platos")
    assert "Platos elegidos" in steps and "Buscando los ingredientes en el catálogo" in steps
    assert "Ajustando los gramos para cuadrar los macros" in steps


def test_pages_use_the_live_progress():
    assert "/static/jobs.js" in client.get("/").text
