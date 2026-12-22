from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.db import get_connection
from app.diary import add_food
from app.main import app
from app.pages.progreso import build_chart, get_weekly_kcal, moving_average
from app.profile import get_body_metrics
from tests.helpers import food

client = TestClient(app)


def test_moving_average_follows_the_last_values():
    assert moving_average([90, 88, 86, 84]) == [90, 89, 88, 86]


def test_chart_puts_every_measurement_inside_the_drawing():
    days = [date(2026, 6, 1), date(2026, 6, 11), date(2026, 7, 1)]
    chart = build_chart(list(zip(days, (90.0, 88.0, 85.5), strict=True)), "kg", "kg")
    assert chart["last"] == "85,5" and chart["change"] == "−4,5 kg desde el 1 jun"
    assert all(0 <= p["x"] <= 318 and 0 <= p["y"] <= 150 for p in chart["points"])
    assert chart["points"][0]["y"] < chart["points"][-1]["y"]  # less weight is drawn lower
    assert build_chart([], "kg", "kg") is None
    assert build_chart([(days[0], 90.0)], "kg", "kg")["change"] == "Primera medida"


def test_weekly_kcal_averages_the_logged_days_of_each_week():
    today = date.today()
    food("Pan", 250)
    add_food("Pan", 400, "comida")  # 1000 kcal today
    weeks = get_weekly_kcal(today)
    assert len(weeks) == 8 and weeks[-1] == {"when": "Esta semana", "days": 1, "kcal": 1000}
    assert weeks[0]["days"] == 0 and weeks[0]["kcal"] is None
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE diet_versions SET valid_from = %s, valid_to = %s", (today - timedelta(days=200),) * 2
        )
    assert not any(w["days"] for w in get_weekly_kcal(today))


def test_empty_page_says_what_will_be_there():
    html = client.get("/progreso").text
    assert "Todavía no hay medidas" in html and "Cuando apuntes lo que comes" in html


def test_a_measurement_accepts_a_decimal_comma_and_rejects_nonsense():
    data = {"weight_kg": "79,1", "body_fat_pct": "15,5", "measured_on": date.today().isoformat()}
    assert client.post("/progreso/medida", data=data, follow_redirects=False).status_code == 303
    assert get_body_metrics() == [{"measured_on": date.today(), "weight_kg": 79.1, "body_fat_pct": 15.5}]
    assert client.post("/progreso/medida", data=data | {"weight_kg": "mucho"}).status_code == 400
    assert client.post("/progreso/medida", data=data | {"weight_kg": "791"}).status_code == 400
