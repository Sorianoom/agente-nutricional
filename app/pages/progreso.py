"""«Progreso»: weight and body fat over time, the last seven days and the calories of each week."""

from datetime import date, timedelta

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app import weekly as week_summary
from app.db import get_connection
from app.diary import LOGGED_SOURCES
from app.profile import base_target, get_body_metrics, get_user_profile, save_body_metric
from app.web import number_es, page, render, short_date

router = APIRouter()

WIDTH, HEIGHT, PAD_X, PAD_Y = 318, 150, 8, 12
WEEKS = 8


def moving_average(values: list[float], window: int = 3) -> list[float]:
    """Trailing mean of the last `window` values: the trend without each day's ups and downs."""
    result = []
    for end in range(1, len(values) + 1):
        recent = values[max(0, end - window) : end]
        result.append(sum(recent) / len(recent))
    return result


def build_chart(points: list[tuple[date, float]], unit: str, change_unit: str) -> dict | None:
    """Coordinates of a line chart: one dot per measurement and the trend as a line."""
    if not points:
        return None
    days, values = [p[0] for p in points], [p[1] for p in points]
    low, high = min(values) - 0.6, max(values) + 0.6
    span = (days[-1] - days[0]).days

    def x(day: date) -> float:
        return PAD_X + ((day - days[0]).days / span if span else 0.5) * (WIDTH - 2 * PAD_X)

    def y(value: float) -> float:
        return PAD_Y + (high - value) / (high - low) * (HEIGHT - 2 * PAD_Y)

    xs = [x(day) for day in days]
    edges = [0.0, *[(a + b) / 2 for a, b in zip(xs, xs[1:], strict=False)], float(WIDTH)]
    delta = values[-1] - values[0]
    sign = "−" if delta < 0 else "+"
    return {
        "last": number_es(values[-1]),
        "unit": unit,
        "change": f"{sign}{number_es(abs(delta))} {change_unit} desde el {short_date(days[0])}"
        if len(points) > 1
        else "Primera medida",
        "line": "M"
        + "L".join(f"{a:.1f} {y(v):.1f}" for a, v in zip(xs, moving_average(values), strict=True)),
        "first_label": short_date(days[0]) if len(points) > 1 else "",
        "points": [
            {
                "x": round(xs[n], 1),
                "y": round(y(value), 1),
                "left": round(edges[n] / WIDTH * 100, 2),
                "width": round((edges[n + 1] - edges[n]) / WIDTH * 100, 2),
                "text": f"{short_date(day)} · {number_es(value)} {unit}",
            }
            for n, (day, value) in enumerate(points)
        ],
    }


def get_weekly_kcal(today: date, weeks: int = WEEKS) -> list[dict]:
    """Average kcal per logged day in each of the last weeks (Monday first); None without days."""
    monday = today - timedelta(days=today.weekday())
    starts = [monday - timedelta(weeks=back) for back in range(weeks - 1, -1, -1)]
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT date_trunc('week', dv.valid_from)::date, COUNT(DISTINCT dv.valid_from),
                       COALESCE(SUM(dm.quantity_grams / 100.0 * f.kcal_100g), 0)
                FROM diet_versions dv
                JOIN diet_meals dm ON dm.diet_version_id = dv.id
                LEFT JOIN foods f ON f.id = dm.matched_food_id
                WHERE dv.source_pdf_filename = ANY(%s) AND dv.valid_to = dv.valid_from AND dv.valid_from >= %s
                GROUP BY 1
                """,
            (list(LOGGED_SOURCES), starts[0]),
        )
        found = {row[0]: (row[1], round(float(row[2]) / row[1])) for row in cur.fetchall()}
    result = []
    for back, start in zip(range(weeks - 1, -1, -1), starts, strict=True):
        days, kcal = found.get(start, (0, None))
        when = (
            "Esta semana"
            if back == 0
            else "La semana pasada"
            if back == 1
            else f"Semana del {short_date(start)}"
        )
        result.append({"when": when, "days": days, "kcal": kcal})
    return result


def get_progress_view(today: date) -> dict:
    metrics = get_body_metrics()
    profile = get_user_profile()
    target = base_target(profile) if profile else None
    weekly = get_weekly_kcal(today)
    top = max([w["kcal"] or 0 for w in weekly] + [target["kcal"] * 1.15 if target else 1])
    for week in weekly:
        week["height"] = round((week["kcal"] or 0) / top * 100)
    return {
        "charts": [
            (
                "Peso",
                build_chart(
                    [(m["measured_on"], m["weight_kg"]) for m in metrics if m["weight_kg"]], "kg", "kg"
                ),
            ),
            (
                "Grasa",
                build_chart(
                    [(m["measured_on"], m["body_fat_pct"]) for m in metrics if m["body_fat_pct"]],
                    "%",
                    "puntos",
                ),
            ),
        ],
        "weekly": weekly,
        "any_week": any(w["days"] for w in weekly),
        "target_kcal": target["kcal"] if target else None,
        "target_height": round(target["kcal"] / top * 100) if target else None,
        "today": today.isoformat(),
        "summary": week_summary.get_summary(today),
    }


@router.get("/progreso")
def progreso(request: Request):
    return page(request, "progreso.html", **get_progress_view(date.today()))


def _number(text: str, low: float, high: float) -> float:
    try:
        value = float(text.strip().replace(",", "."))
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Escribe un número, por ejemplo 79,1") from error
    if not low <= value <= high:
        raise HTTPException(status_code=400, detail=f"Tiene que estar entre {low:.0f} y {high:.0f}")
    return value


@router.post("/progreso/comentario")
def week_comment():
    """Nutri's comment on the last seven days: the only part of the page that calls Claude."""
    summary = week_summary.get_summary(date.today())
    if summary is None:
        raise HTTPException(status_code=400, detail="Todavía no hay días apuntados esta semana")
    return HTMLResponse(render("_comentario.html", text=week_summary.comment(summary)))


@router.post("/progreso/medida")
def add_measurement(weight_kg: str = Form(...), body_fat_pct: str = Form(...), measured_on: date = Form(...)):  # noqa: B008
    save_body_metric(measured_on, _number(weight_kg, 30, 300), _number(body_fat_pct, 2, 70))
    return RedirectResponse("/progreso", status_code=303)
