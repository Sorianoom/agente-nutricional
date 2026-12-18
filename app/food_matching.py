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


def alias_food_with_cursor(cur, name: str) -> dict | None:
    """Only the reviewed aliases: a sure match, no guessing by similarity."""
    cur.execute(
        """
        SELECT f.id, f.name, f.kcal_100g, f.protein_100g, f.carbs_100g, f.fat_100g
        FROM food_aliases a JOIN foods f ON f.id = a.food_id
        WHERE a.alias = %s
        """,
        (normalize_alias(name),),
    )
    row = cur.fetchone()
    return None if row is None else _as_food(row)


def candidate_foods_with_cursor(cur, name: str, limit: int = 8) -> list[dict]:
    """Catalogue products that could be this ingredient, for someone (Claude) to choose from."""
    words = sorted((w for w in normalize_alias(name).split() if len(w) >= 4), key=len, reverse=True)
    key_word = f"%{words[0]}%" if words else "%"
    cur.execute(
        """
        SELECT id, name, kcal_100g, protein_100g, carbs_100g, fat_100g
        FROM foods
        WHERE similarity(name, %s) > 0.15 OR (%s <> '%%' AND name ILIKE %s)
        ORDER BY similarity(name, %s) DESC
        LIMIT %s
        """,
        (name, key_word, key_word, name, limit),
    )
    return [_as_food(row) for row in cur.fetchall()]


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
