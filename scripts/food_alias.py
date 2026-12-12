"""Fija a mano a que producto del catalogo corresponde un ingrediente.

    uv run python -m scripts.food_alias "Aceite de oliva" 3399

Guarda la equivalencia y vuelve a enlazar las comidas de dieta con ese nombre.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db import get_connection  # noqa: E402
from app.food_matching import normalize_alias  # noqa: E402


def set_alias(alias: str, food_id: int) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO food_aliases (alias, food_id) VALUES (%s, %s)
            ON CONFLICT (alias) DO UPDATE SET food_id = EXCLUDED.food_id
            """,
            (normalize_alias(alias), food_id),
        )
        cur.execute(
            "UPDATE diet_meals SET matched_food_id = %s WHERE lower(trim(food_item)) = %s",
            (food_id, normalize_alias(alias)),
        )
        return cur.rowcount


if __name__ == "__main__":
    relinked = set_alias(sys.argv[1], int(sys.argv[2]))
    print(f"Equivalencia guardada; {relinked} comidas reenlazadas.")
