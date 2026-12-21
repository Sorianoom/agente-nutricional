"""Closing the day: compare it with its target, compensate if it was off, and count the streak.

A day counts for the streak when it was closed with every macro within ±5 % of the target shown that
day (compensation included). A day that was not closed, or closed off target, ends the streak.
"""

import json
from datetime import date, timedelta

from app import compensation
from app.db import get_connection
from app.diet_generator import within_tolerance

MACROS = ("kcal", "protein_g", "carbs_g", "fat_g")
LABELS = {"kcal": "kcal", "protein_g": "proteína", "carbs_g": "hidratos", "fat_g": "grasa"}
WEEKDAY_LETTERS = "LMXJVSD"


def day_totals(day: date) -> dict:
    """Macros of everything logged that day (generated days and loose meals together), unrounded."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.kcal_100g), 0),
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.protein_100g), 0),
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.carbs_100g), 0),
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.fat_100g), 0)
                FROM diet_versions dv
                LEFT JOIN diet_meals dm ON dm.diet_version_id = dv.id
                LEFT JOIN foods f ON f.id = dm.matched_food_id
                WHERE dv.valid_from = %s AND dv.valid_to = %s
                """,
            (day, day),
        )
        return dict(zip(MACROS, map(float, cur.fetchone()), strict=True))


def has_meals(day: date) -> bool:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT EXISTS (SELECT 1 FROM diet_versions dv JOIN diet_meals dm ON dm.diet_version_id = dv.id "
            "WHERE dv.valid_from = %s AND dv.valid_to = %s)",
            (day, day),
        )
        return cur.fetchone()[0]


def get(day: date) -> dict | None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT totals, target, within, compensation_before FROM closed_days WHERE day = %s", (day,)
        )
        row = cur.fetchone()
    if row is None:
        return None
    return {"day": day, "totals": row[0], "target": row[1], "within": row[2], "compensation_before": row[3]}


def _closed_after(day: date) -> bool:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT EXISTS (SELECT 1 FROM closed_days WHERE day > %s)", (day,))
        return cur.fetchone()[0]


def close_day(day: date, base_target: dict) -> dict:
    """Close a day, or close it again after a change: same target, and its compensation is redone."""
    previous = get(day)
    # A later day already built on this compensation: only the result of this one can change.
    frozen = _closed_after(day)
    if previous:
        target, before = previous["target"], previous["compensation_before"]
        if not frozen:
            compensation.restore(before)
    else:
        before = compensation.snapshot()
        adjusted = compensation.apply_pending_compensation(base_target, day)
        target = {key: float(adjusted[key]) for key in MACROS}
    totals = day_totals(day)
    within = within_tolerance(totals, target)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO closed_days (day, totals, target, within, compensation_before) "
            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (day) DO UPDATE SET "
            "totals = EXCLUDED.totals, within = EXCLUDED.within, closed_at = now()",
            (day, json.dumps(totals), json.dumps(target), within, json.dumps(before) if before else None),
        )
    if not within and not frozen:
        compensation.create_or_merge_compensation(compensation.compute_delta(totals, target), day)
    return get(day)


def off_macros(closure: dict) -> list[str]:
    """What was outside ±5 %, in words: «hidratos +12 %»."""
    result = []
    for key in MACROS:
        real, target = closure["totals"][key], closure["target"][key]
        if within_tolerance(dict.fromkeys(MACROS, real), dict.fromkeys(MACROS, target)):
            continue
        change = f" {(real - target) / target * 100:+.0f} %".replace("-", "−") if target else ""
        result.append(LABELS[key] + change)
    return result


def _run_until(day: date, closed: dict[date, bool]) -> int:
    count = 0
    while closed.get(day):
        count, day = count + 1, day - timedelta(days=1)
    return count


def get_streak(today: date) -> dict:
    """Current and best streak, and the last 7 days. Today does not break it until it is closed."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT day, within FROM closed_days WHERE day <= %s", (today,))
        closed = dict(cur.fetchall())
    yesterday = today - timedelta(days=1)
    week = []
    for back in range(6, -1, -1):
        day = today - timedelta(days=back)
        state = {True: "ok", False: "off", None: "open"}[closed.get(day)]
        week.append({"letter": WEEKDAY_LETTERS[day.weekday()], "state": state, "today": back == 0})
    return {
        "current": _run_until(today if today in closed else yesterday, closed),
        "best": max((_run_until(day, closed) for day in closed), default=0),
        "week": week,
    }


def get_view(today: date) -> dict:
    """Everything «Hoy» shows about closing the day and the streak."""
    closure = get(today)
    yesterday = today - timedelta(days=1)
    changed = closure is not None and any(
        abs(closure["totals"][key] - value) > 0.5 for key, value in day_totals(today).items()
    )
    return {
        "streak": get_streak(today),
        "closed": closure,
        "off": off_macros(closure) if closure else [],
        "changed": changed,
        "yesterday_open": closure is None and get(yesterday) is None and has_meals(yesterday),
    }
