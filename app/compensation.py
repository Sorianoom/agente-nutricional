from datetime import date, timedelta

from app.db import get_connection

DAYS_TOTAL = 3
DELTA_KEYS = ("kcal_delta", "protein_g_delta", "carbs_g_delta", "fat_g_delta")


def compute_delta(real_totals: dict, target: dict) -> dict:
    return {
        "kcal_delta": real_totals["kcal"] - target["kcal"],
        "protein_g_delta": real_totals["protein_g"] - target["protein_g"],
        "carbs_g_delta": real_totals["carbs_g"] - target["carbs_g"],
        "fat_g_delta": real_totals["fat_g"] - target["fat_g"],
    }


def get_active_compensation(today: date | None = None) -> dict | None:
    """The compensation that applies on `today`: None when it is over or starts later."""
    today = today or date.today()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, kcal_delta, protein_g_delta, carbs_g_delta, fat_g_delta, "
            "days_total, created_at FROM pending_compensation LIMIT 1"
        )
        row = cur.fetchone()
    if row is None:
        return None
    days_elapsed = (today - row[6]).days
    if days_elapsed < 0:
        return None
    if days_elapsed >= row[5]:
        _delete_compensation(row[0])
        return None
    return {
        "id": row[0],
        "kcal_delta": float(row[1]),
        "protein_g_delta": float(row[2]),
        "carbs_g_delta": float(row[3]),
        "fat_g_delta": float(row[4]),
        "days_total": row[5],
        "created_at": row[6],
        "days_elapsed": days_elapsed,
    }


def _delete_compensation(compensation_id: int) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM pending_compensation WHERE id = %s", (compensation_id,))


def _insert_compensation(delta: dict, start: date | None = None, days_total: int = DAYS_TOTAL) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM pending_compensation")  # there is only ever one
        cur.execute(
            """
                INSERT INTO pending_compensation
                    (kcal_delta, protein_g_delta, carbs_g_delta, fat_g_delta, days_total, created_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
            (
                delta["kcal_delta"],
                delta["protein_g_delta"],
                delta["carbs_g_delta"],
                delta["fat_g_delta"],
                days_total,
                start or date.today(),
            ),
        )


def create_or_merge_compensation(delta: dict, closed_on: date | None = None) -> None:
    """Spread the delta over the next days, plus what was left of the previous compensation.

    With `closed_on` (the day being closed) it starts the day after, and that day already paid its share.
    """
    active = get_active_compensation(closed_on)
    start = closed_on + timedelta(days=1) if closed_on else None
    if active is None:
        _insert_compensation(delta, start)
        return
    paid = active["days_elapsed"] + (1 if closed_on else 0)
    remaining_fraction = (active["days_total"] - paid) / active["days_total"]
    merged = {
        key: active[key] * remaining_fraction + delta[key]
        for key in ("kcal_delta", "protein_g_delta", "carbs_g_delta", "fat_g_delta")
    }
    _insert_compensation(merged, start)


def snapshot() -> dict | None:
    """The stored compensation as plain JSON, to bring it back if the day is closed again."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT kcal_delta, protein_g_delta, carbs_g_delta, fat_g_delta, days_total, created_at "
            "FROM pending_compensation LIMIT 1"
        )
        row = cur.fetchone()
    if row is None:
        return None
    deltas = dict(zip(DELTA_KEYS, map(float, row[:4]), strict=True))
    return {**deltas, "days_total": row[4], "start": row[5].isoformat()}


def restore(saved: dict | None) -> None:
    if saved is None:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM pending_compensation")
    else:
        _insert_compensation(saved, date.fromisoformat(saved["start"]), saved["days_total"])


def apply_pending_compensation(target: dict, today: date | None = None) -> dict:
    active = get_active_compensation(today)
    if active is None:
        return dict(target)
    days_total = active["days_total"]
    adjusted = dict(target)
    adjusted["kcal"] = target["kcal"] - active["kcal_delta"] / days_total
    adjusted["protein_g"] = target["protein_g"] - active["protein_g_delta"] / days_total
    adjusted["carbs_g"] = target["carbs_g"] - active["carbs_g_delta"] / days_total
    adjusted["fat_g"] = target["fat_g"] - active["fat_g_delta"] / days_total
    return adjusted
