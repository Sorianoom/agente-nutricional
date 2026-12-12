# Por debajo de esto, un nombre generico (ej. "Yogur proteico") tiende a
# enlazar con productos equivocados (ej. "Yogur sabor coco") solo por
# parecido superficial de caracteres. Mejor dejarlo sin enlazar que enlazarlo
# mal, ya que un match erroneo contamina en silencio las macros calculadas.
SIMILARITY_THRESHOLD = 0.3


def normalize_alias(name: str) -> str:
    return " ".join(name.lower().split())


def find_matching_food_with_cursor(cur, name: str) -> dict | None:
    cur.execute(
        """
        SELECT f.id, f.name, f.kcal_100g, f.protein_100g, f.carbs_100g, f.fat_100g
        FROM food_aliases a JOIN foods f ON f.id = a.food_id
        WHERE a.alias = %s
        """,
        (normalize_alias(name),),
    )
    row = cur.fetchone()
    if row is not None:
        return _as_food(row)
    cur.execute(
        """
        SELECT id, name, kcal_100g, protein_100g, carbs_100g, fat_100g
        FROM foods
        WHERE similarity(name, %s) > %s
        ORDER BY similarity(name, %s) DESC
        LIMIT 1
        """,
        (name, SIMILARITY_THRESHOLD, name),
    )
    row = cur.fetchone()
    return None if row is None else _as_food(row)


def _as_food(row) -> dict:
    return {
        "id": row[0],
        "name": row[1],
        "kcal_100g": float(row[2] or 0),
        "protein_100g": float(row[3] or 0),
        "carbs_100g": float(row[4] or 0),
        "fat_100g": float(row[5] or 0),
    }


def find_matching_food(name: str) -> dict | None:
    from app.db import get_connection

    with get_connection() as conn, conn.cursor() as cur:
        return find_matching_food_with_cursor(cur, name)
