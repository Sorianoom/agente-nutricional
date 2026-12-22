"""The last seven days in numbers, and Nutri's short comment on them.

The numbers are plain arithmetic. Claude only comments on them, and only when the user asks.
"""

import json
from datetime import date, timedelta

from app import closures
from app.db import get_connection
from app.diary import LOGGED_SOURCES
from app.diet_generator import within_tolerance
from app.profile import GOALS, MACROS, base_target, get_body_metrics, get_user_profile
from app.recipes import ask_json

DAYS = 7
TREND_DAYS = 42  # measurements are weeks apart: a week alone says nothing about weight

COMMENT_SCHEMA = {
    "type": "object",
    "properties": {"comment": {"type": "string"}},
    "required": ["comment"],
    "additionalProperties": False,
}
COMMENT_PROMPT = (
    "Eres Nutri, el asistente de nutrición de la app. Comentas en español la semana del usuario a partir de "
    "sus cifras: 2 o 3 frases cortas, cercanas y concretas, sin tablas ni listas. Di lo que mejor ha ido, lo "
    "que más se desvía y un solo cambio práctico para la próxima semana. Desviarse hasta un 5 % es "
    "cumplir: no lo señales ni pidas corregirlo; si todo está así, anima a seguir igual. Usa solo las cifras "
    "que te dan. Si "
    "hay pocos días apuntados, dilo y no saques conclusiones. No eres médico."
)


def _logged_days(first: date, last: date) -> list[date]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT dv.valid_from FROM diet_versions dv "
            "JOIN diet_meals dm ON dm.diet_version_id = dv.id "
            "WHERE dv.source_pdf_filename = ANY(%s) AND dv.valid_from = dv.valid_to "
            "AND dv.valid_from BETWEEN %s AND %s ORDER BY 1",
            (list(LOGGED_SOURCES), first, last),
        )
        return [row[0] for row in cur.fetchall()]


def weight_trend(today: date) -> float | None:
    """Kilos per week between the first and last measurement of the last six weeks."""
    points = [
        (m["measured_on"], m["weight_kg"])
        for m in get_body_metrics()
        if m["weight_kg"] is not None and today - timedelta(days=TREND_DAYS) <= m["measured_on"] <= today
    ]
    if len(points) < 2 or (points[-1][0] - points[0][0]).days < DAYS:
        return None
    (start, before), (end, after) = points[0], points[-1]
    return (after - before) / (end - start).days * 7


def get_summary(today: date) -> dict | None:
    """Averages of the days logged in the last seven. None without days or without a target.

    Today only counts once it is closed: half a day would pull the averages down. Each day is compared
    with the target it was closed with, or with the current one if it was never closed.
    """
    profile = get_user_profile()
    base = base_target(profile) if profile else None
    if base is None:
        return None
    last = today if closures.get(today) else today - timedelta(days=1)
    days = []
    for day in _logged_days(last - timedelta(days=DAYS - 1), last):
        closed = closures.get(day)
        target = closed["target"] if closed else {key: base[key] for key in MACROS}
        totals = closures.day_totals(day)
        days.append({"totals": totals, "target": target, "within": within_tolerance(totals, target)})
    if not days:
        return None

    def mean(kind: str) -> dict:
        return {key: sum(day[kind][key] for day in days) / len(days) for key in MACROS}

    average, target = mean("totals"), mean("target")
    return {
        "logged": len(days),
        "within": sum(day["within"] for day in days),
        "macros": [
            {
                "label": closures.LABELS[key].capitalize() if key != "kcal" else "Calorías",
                "unit": "kcal" if key == "kcal" else "g",
                "value": average[key],
                "target": target[key],
                "off": round((average[key] - target[key]) / target[key] * 100) if target[key] else 0,
            }
            for key in MACROS
        ],
        "weight_per_week": weight_trend(today),
        "goal": GOALS[profile["current_goal"]],
    }


def comment(summary: dict) -> str:
    """Two or three sentences by Claude about the summary."""
    figures = {
        "objetivo": f"{summary['goal'].lower()} peso",
        "dias_apuntados_de_7": summary["logged"],
        "dias_dentro_del_5_por_ciento": summary["within"],
        "media_diaria": {
            m["label"]: f"{m['value']:.0f} de {m['target']:.0f} {m['unit']} ({m['off']:+d} %)"
            for m in summary["macros"]
        },
        "peso_kg_por_semana": None
        if summary["weight_per_week"] is None
        else round(summary["weight_per_week"], 2),
    }
    prompt = f"Cifras de los últimos 7 días:\n{json.dumps(figures, ensure_ascii=False)}"
    return ask_json(prompt, COMMENT_SCHEMA, COMMENT_PROMPT)["comment"]
