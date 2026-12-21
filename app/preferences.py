"""Food tastes: dislikes and allergies are hard rules, likes are gentle hints.

Every place that proposes food (Generar dieta, Antojo, Cambiar comida, Nutri) reads them here.
Dislikes/allergies are also checked after Claude answers: a dish that still uses one is sent back.
"""

import unicodedata

from app.db import get_connection

KINDS = {
    "dislike": "No me gusta",
    "allergy": "Alergias o intolerancias",
    "like": "Me gusta",
}
HARD = ("dislike", "allergy")


def all_prefs() -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {kind: [] for kind in KINDS}
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, kind, name FROM food_preferences ORDER BY lower(name)")
        for pref_id, kind, name in cur.fetchall():
            result[kind].append({"id": pref_id, "name": name})
    return result


def add(kind: str, name: str) -> dict | None:
    """Add a taste (case-insensitive duplicates are ignored). None if the input is not valid."""
    name = " ".join(name.split()).strip(" .,;").lower()
    if kind not in KINDS or not name or len(name) > 80:
        return None
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO food_preferences (kind, name) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING id",
            (kind, name),
        )
        row = cur.fetchone()
    return {"id": row[0] if row else None, "kind": kind, "name": name}


def remove(pref_id: int) -> bool:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM food_preferences WHERE id = %s", (pref_id,))
        return cur.rowcount == 1


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _tokens(text: str) -> list[str]:
    words = "".join(c if c.isalnum() else " " for c in _norm(text)).split()
    return [w for w in words if len(w) >= 3 and w not in {"con", "sin", "del", "los", "las", "para"}]


def _stem(word: str) -> str:
    if word.endswith("es") and len(word) > 5:
        return word[:-2]
    if word.endswith("s") and len(word) > 3:
        return word[:-1]
    return word


def _same_word(a: str, b: str) -> bool:
    # Plurals and small variations: «judía»/«judías», «calabacín»/«calabacines», «verde»/«verdes».
    a, b = _stem(a), _stem(b)
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    return len(short) >= 4 and long.startswith(short)


def matches(pref: str, text: str) -> bool:
    """Every word of the taste appears in the text («judías verdes» ⊂ «Judías verdes redondas»)."""
    wanted, words = _tokens(pref), _tokens(text)
    return bool(wanted) and all(any(_same_word(w, t) for t in words) for w in wanted)


def violations(meals: list[dict], prefs: dict | None = None) -> list[dict]:
    """Ingredients that hit a dislike or an allergy. A craving (fixed) is the user's own choice."""
    prefs = prefs if prefs is not None else all_prefs()
    found = []
    for meal in meals:
        for item in meal.get("ingredients") or [meal]:
            if item.get("fixed"):
                continue
            texts = [item.get("food_item", ""), item.get("product") or ""]
            for kind in HARD:
                for pref in prefs[kind]:
                    if any(matches(pref["name"], t) for t in texts if t):
                        found.append(
                            {
                                "meal": meal.get("meal_name"),
                                "dish": meal.get("title"),
                                "ingredient": item["food_item"],
                                "pref": pref["name"],
                                "kind": kind,
                            }
                        )
    return found


def violation_text(found: list[dict]) -> str:
    return "; ".join(
        f"{v['dish'] or v['meal']} lleva {v['ingredient']} "
        f"({'alergia o intolerancia' if v['kind'] == 'allergy' else 'no te gusta'}: {v['pref']})"
        for v in found
    )


def prompt_text(prefs: dict | None = None) -> str:
    """Lines for Claude's prompt (empty when there are no tastes)."""
    prefs = prefs if prefs is not None else all_prefs()
    lines = []
    if prefs["allergy"]:
        lines.append(
            "ALERGIAS O INTOLERANCIAS (prohibido, ni como ingrediente ni en los pasos): "
            + ", ".join(p["name"] for p in prefs["allergy"])
        )
    if prefs["dislike"]:
        lines.append("No le gustan (no los uses nunca): " + ", ".join(p["name"] for p in prefs["dislike"]))
    if prefs["like"]:
        lines.append(
            "Le gustan (usalos a menudo, pero varia y no repitas siempre lo mismo): "
            + ", ".join(p["name"] for p in prefs["like"])
        )
    return "".join(line + "\n" for line in lines)
