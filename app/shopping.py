"""Weekly shopping list: the days the user adds, ingredients summed and grouped by supermarket section.

Days come from Generar dieta («Añadir a la lista de la compra») or the nutritionist's plan week.
For each ingredient the user picks the exact Mercadona product (remembered for next time) and the
app works out how many packages cover the grams. Products can also be added by hand from a search.
Price, size and availability are checked on Mercadona's public website when needed (cached a day).
"""

import json
import math
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import requests

from app.db import get_connection
from app.food_matching import candidate_foods_with_cursor

# Mercadona's catalogue categories, grouped in the order you walk the shop.
SECTIONS: list[tuple[str, tuple[str, ...]]] = [
    (
        "Fruta y verdura",
        ("Fruta", "Fruta variada", "Fruta y verdura", "Verdura", "Lechuga y ensalada preparada", "Naranja"),
    ),
    (
        "Carne",
        (
            "Aves y pollo",
            "Carne",
            "Cerdo",
            "Conejo y cordero",
            "Vacuno",
            "Hamburguesas y picadas",
            "Empanados y elaborados",
            "Bacón y salchichas",
        ),
    ),
    (
        "Pescado y marisco",
        ("Pescado", "Pescado fresco", "Marisco", "Berberechos y mejillones", "Salazones y ahumados"),
    ),
    (
        "Charcutería y quesos",
        (
            "Aves y jamón cocido",
            "Jamón serrano",
            "Embutido",
            "Embutido curado",
            "Chopped y mortadela",
            "Paté y sobrasada",
            "Queso curado, semicurado y tierno",
            "Queso lonchas, rallado y en porciones",
            "Queso untable, fresco y especialidades",
        ),
    ),
    (
        "Huevos, leche y yogures",
        (
            "Huevos",
            "Leche y bebidas vegetales",
            "Mantequilla y margarina",
            "Bífidus",
            "Yogures desnatados",
            "Yogures griegos",
            "Yogures líquidos",
            "Yogures naturales y sabores",
            "Yogures y postres infantiles",
            "Postres de soja",
            "Flan y natillas",
            "Gelatina y otros postres",
        ),
    ),
    (
        "Panadería",
        (
            "Pan de horno",
            "Pan de molde y otras especialidades",
            "Pan tostado y rallado",
            "Picos, rosquilletas y picatostes",
            "Tortitas",
            "Bollería de horno",
            "Bollería envasada",
        ),
    ),
    ("Arroz, legumbres y pasta", ("Arroz", "Arroz y pasta", "Legumbres", "Pasta y fideos")),
    (
        "Desayuno y cereales",
        (
            "Cereales",
            "Galletas",
            "Cacao soluble y chocolate a la taza",
            "Mermelada y miel",
            "Café cápsula y monodosis",
            "Café molido y en grano",
            "Café soluble y otras bebidas",
            "Té e infusiones",
        ),
    ),
    (
        "Conservas, aceite y salsas",
        (
            "Atún y otras conservas de pescado",
            "Conservas de verdura y frutas",
            "Melocotón y piña",
            "Tomate",
            "Tomate y otros sabores",
            "Aceite, vinagre y sal",
            "Especias",
            "Mayonesa, ketchup y mostaza",
            "Otras salsas",
            "Aceitunas y encurtidos",
            "Sopa y caldo",
            "Gazpacho y cremas",
            "Harina y preparado repostería",
            "Azúcar y edulcorante",
        ),
    ),
    (
        "Frutos secos y picoteo",
        (
            "Frutos secos y fruta desecada",
            "Patatas fritas y snacks",
            "Chocolate",
            "Chicles y caramelos",
            "Golosinas",
            "Turrones",
        ),
    ),
    ("Congelados", ("Carne congelada", "Pescado congelado", "Rebozados", "Pizzas", "Helados")),
    ("Platos preparados", ("Listo para Comer", "Platos preparados calientes", "Platos preparados fríos")),
]
SECTION_OF = {category: name for name, categories in SECTIONS for category in categories}
OTHER = "Otros"
UNKNOWN = "Por elegir"  # ingredients without a catalogue product: the user picks one
ORDER = [name for name, _ in SECTIONS] + [OTHER, UNKNOWN]


def add_day(label: str, meals: list[dict]) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO shopping_days (label, meals) VALUES (%s, %s) RETURNING id",
            (label, json.dumps(meals, ensure_ascii=False)),
        )
        return cur.fetchone()[0]


def days() -> list[dict]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, label, meals, created_at, active FROM shopping_days ORDER BY id")
        return [
            {"id": r[0], "label": r[1], "meals": r[2], "created_at": r[3], "active": r[4]}
            for r in cur.fetchall()
        ]


def set_day_active(day_id: int, active: bool) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE shopping_days SET active = %s WHERE id = %s", (active, day_id))


def add_plan_week() -> None:
    """The plan's 7 days, once each: the ones already there are switched on again."""
    existing = {d["label"]: d["id"] for d in days()}
    for day in plan_week():
        if day["label"] in existing:
            set_day_active(existing[day["label"]], True)
        else:
            add_day(day["label"], day["meals"])


def day_rows() -> list[dict]:
    """Days as shown in the «Días» panel: short title and what they contain."""
    rows = []
    for day in days():
        plan = re.search(r"^Plan.*d[ií]a (\d+)", day["label"], re.IGNORECASE)
        count = len(_needs([day]))
        rows.append(
            {
                "id": day["id"],
                "active": day["active"],
                "plan": bool(plan),
                "title": f"Día {plan.group(1)} del plan" if plan else "Día generado",
                "detail": f"{count} ingredientes" if plan else day["label"].removeprefix("Día generado: "),
            }
        )
    return rows


def remove_day(day_id: int) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM shopping_days WHERE id = %s", (day_id,))


def clear() -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM shopping_days")
        cur.execute("DELETE FROM shopping_lines")


def plan_week() -> list[dict]:
    """The current nutritionist plan as 7 days of meals (one shopping day each)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, valid_from FROM diet_versions "
            "WHERE source_pdf_filename NOT IN ('generado', 'manual') "
            "AND valid_from <= %s ORDER BY valid_from DESC LIMIT 1",
            (date.today(),),
        )
        row = cur.fetchone()
        if row is None:
            return []
        version_id, valid_from = row
        cur.execute(
            "SELECT day_label, meal_name, food_item, quantity_grams, matched_food_id FROM diet_meals "
            "WHERE diet_version_id = %s ORDER BY day_label, id",
            (version_id,),
        )
        by_day: dict[str, dict[str, list]] = {}
        for day_label, meal_name, food, grams, food_id in cur.fetchall():
            by_day.setdefault(day_label, {}).setdefault(meal_name, []).append(
                {"food_item": food, "quantity_grams": float(grams), "matched_food_id": food_id}
            )
    return [
        {
            "label": f"Plan de la nutricionista · {day_label} (desde {valid_from:%d/%m})",
            "meals": [{"meal_name": m, "ingredients": items} for m, items in meals.items()],
        }
        for day_label, meals in by_day.items()
    ]


def _key(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


# ---------- Product data (catalogue + live check on Mercadona's website) ----------

PRODUCT_COLUMNS = (
    "id, mercadona_product_id, name, category, kcal_100g, protein_100g, price, package_size, "
    "packaging, size_format, thumbnail, available, is_variable_weight"
)
LIVE_URL = "https://tienda.mercadona.es/api/products/{}/"
LIVE_MAX_AGE = "1 day"


def _product(row) -> dict:
    keys = [c.strip() for c in PRODUCT_COLUMNS.split(",")]
    product = dict(zip(keys, row, strict=True))
    for k in ("kcal_100g", "protein_100g", "price", "package_size"):
        product[k] = float(product[k]) if product[k] is not None else None
    return product


def products(ids: list[int], refresh: bool = True) -> dict[int, dict]:
    ids = [i for i in dict.fromkeys(ids) if i]
    if not ids:
        return {}
    if refresh:
        _refresh(ids)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(f"SELECT {PRODUCT_COLUMNS} FROM foods WHERE id = ANY(%s)", (ids,))
        return {row[0]: _product(row) for row in cur.fetchall()}


def _fetch_live(mercadona_id: str) -> dict | None:
    """Price and size from Mercadona's public product page data; None when it is no longer sold."""
    try:
        response = requests.get(
            LIVE_URL.format(mercadona_id), headers={"User-Agent": "Mozilla/5.0"}, timeout=8
        )
    except requests.RequestException:
        return {}  # offline: keep what we have
    if response.status_code == 404:
        return None
    if not response.ok:
        return {}
    data = response.json()
    info = data.get("price_instructions")
    if not info:
        return None
    return {
        "price": float(info["unit_price"]),
        "package_size": float(info["unit_size"]) if info.get("unit_size") else None,
        "size_format": info.get("size_format"),
        "packaging": data.get("packaging"),
        "thumbnail": data.get("thumbnail"),
    }


def _refresh(ids: list[int]) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, mercadona_product_id FROM foods WHERE id = ANY(%s) "
            "AND left(mercadona_product_id, 5) <> 'demo-' "  # scripts/demo_data.py: invented products
            f"AND (price_checked_at IS NULL OR price_checked_at < now() - interval '{LIVE_MAX_AGE}')",
            (ids,),
        )
        stale = cur.fetchall()
    if not stale:
        return
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda row: (row[0], _fetch_live(row[1])), stale))
    with get_connection() as conn, conn.cursor() as cur:
        for food_id, live in results:
            if live is None:
                cur.execute(
                    "UPDATE foods SET available = false, price_checked_at = now() WHERE id = %s", (food_id,)
                )
            elif live:
                cur.execute(
                    "UPDATE foods SET price = %s, package_size = %s, size_format = %s, "
                    "packaging = COALESCE(%s, packaging), thumbnail = COALESCE(%s, thumbnail), "
                    "available = true, price_checked_at = now() WHERE id = %s",
                    (
                        live["price"],
                        live["package_size"],
                        live["size_format"],
                        live["packaging"],
                        live["thumbnail"],
                        food_id,
                    ),
                )


def size_text(product: dict) -> str:
    size, fmt = product.get("package_size"), product.get("size_format")
    if not size:
        return product.get("packaging") or ""
    if fmt == "ud":
        text = f"{size:g} ud."
    elif fmt in ("kg", "l", None) and size < 50:
        fmt = fmt or "kg"
        unit = "kg" if fmt == "kg" else "L"
        text = f"{size * 1000:g} {'g' if fmt == 'kg' else 'ml'}" if size < 1 else f"{size:g} {unit}"
    else:
        text = f"{size:g}"
    if product.get("is_variable_weight"):
        text = f"≈ {text}"
    text = text.replace(".", ",").replace("ud,", "ud.").replace(" ", "\N{NO-BREAK SPACE}")
    return f"{product.get('packaging') or ''} {text}".strip()


def packages_for(grams: float, product: dict, unit_grams: float | None = None) -> int:
    """Packages that cover the grams. «ud» sizes (eggs) need the grams of one unit."""
    size, fmt = product.get("package_size"), product.get("size_format")
    if grams <= 0:
        return 0
    if size and fmt in ("kg", "l", None) and size < 50:  # no format yet: catalogue sizes are kg/L
        return max(1, math.ceil(round(grams / (size * 1000), 3)))
    if size and fmt == "ud" and unit_grams:
        return max(1, math.ceil(round(grams / (size * unit_grams), 3)))
    return 1


# ---------- Substitutes for products the user did not pick ----------

MAX_OVERSIZE = 12  # a package over 12 times the grams needed (a whole ham for 180 g)

MIN_LIKENESS = 0.8  # name similarity to the old product plus to the ingredient (0 to 2)


def _oversize(product: dict, grams: float) -> float:
    """How many times the needed grams one package holds (0 when unknown or sold by unit)."""
    size = product.get("package_size")
    if not size or product.get("size_format") == "ud" or size >= 50 or grams <= 0:
        return 0
    return size * 1000 / grams


def _substitute(product: dict, need: dict, gone: bool) -> dict | None:
    """Closest product on sale in the same category, avoiding formats far bigger than needed."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, similarity(name, %s) + similarity(name, %s) AS score FROM foods "
            "WHERE category = %s AND id <> %s AND (available OR price_checked_at < now() - interval '1 day') "
            "ORDER BY score DESC, price LIMIT 12",
            (product["name"], need["name"], product["category"], product["id"]),
        )
        scores = {row[0]: float(row[1]) for row in cur.fetchall() if row[1] >= MIN_LIKENESS}
    found = [p for p in products(list(scores)).values() if p["available"]]
    fits = [p for p in found if _oversize(p, need["grams"]) <= MAX_OVERSIZE]
    if not fits and not gone:
        return None  # nothing smaller: keep the original
    if not found:
        return next(iter(options(need["name"], None, limit=8)), None)  # look in other categories
    return max(fits or found, key=lambda p: (scores[p["id"]], -(p["price"] or 0)), default=None)


# Looking for a substitute takes several queries and the list is rebuilt on every tap: remember them a while.
SUBSTITUTE_TTL = 3600
_substitutes: dict[tuple, tuple[float, int | None]] = {}


def _substitute_id(product: dict, need: dict, gone: bool) -> int | None:
    key = (product["id"], need["name"], round(need["grams"]), gone)
    found = _substitutes.get(key)
    if found is None or time.monotonic() - found[0] > SUBSTITUTE_TTL:
        better = _substitute(product, need, gone)
        found = _substitutes[key] = (time.monotonic(), better["id"] if better else None)
    return found[1]


# ---------- Choices, lines and the list ----------


def choose(ingredient_key: str, food_id: int) -> str:
    """The user picked this product for the ingredient: use it now and next time. Returns the line's key."""
    if ingredient_key.startswith("manual:"):  # a loose product: just swap it for the other one
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM shopping_lines WHERE line_key = %s", (ingredient_key,))
        add_manual(food_id)
        return f"manual:{food_id}"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO shopping_choices (ingredient_key, food_id) VALUES (%s, %s) "
            "ON CONFLICT (ingredient_key) DO UPDATE SET food_id = EXCLUDED.food_id, updated_at = now()",
            (ingredient_key, food_id),
        )
        cur.execute(
            "INSERT INTO shopping_lines (line_key, food_id) VALUES (%s, %s) "
            "ON CONFLICT (line_key) DO UPDATE SET food_id = EXCLUDED.food_id, packages = NULL",
            (ingredient_key, food_id),
        )
    return ingredient_key


def set_packages(line_key: str, packages: int) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO shopping_lines (line_key, packages) VALUES (%s, %s) "
            "ON CONFLICT (line_key) DO UPDATE SET packages = EXCLUDED.packages",
            (line_key, max(0, packages)),
        )
        if packages <= 0:
            cur.execute("DELETE FROM shopping_lines WHERE line_key = %s AND manual", (line_key,))


def set_checked(line_key: str, checked: bool) -> None:
    """In the cart or not. Explicit value (not a toggle) so the phone can safely resend it."""
    with get_connection() as conn, conn.cursor() as cur:
        if line_key.startswith("manual:"):  # never bring back a product removed meanwhile
            cur.execute("UPDATE shopping_lines SET checked = %s WHERE line_key = %s", (checked, line_key))
            return
        cur.execute(
            "INSERT INTO shopping_lines (line_key, checked) VALUES (%s, %s) "
            "ON CONFLICT (line_key) DO UPDATE SET checked = EXCLUDED.checked",
            (line_key, checked),
        )


def add_manual(food_id: int) -> None:
    key = f"manual:{food_id}"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO shopping_lines (line_key, food_id, manual, packages) VALUES (%s, %s, true, 1) "
            "ON CONFLICT (line_key) DO UPDATE SET packages = COALESCE(shopping_lines.packages, 0) + 1",
            (key, food_id),
        )


def _needs(day_list: list[dict]) -> dict[str, dict]:
    """Grams per ingredient over all days. Key: the ingredient's name (what the user chooses for)."""
    needs: dict[str, dict] = {}
    for day in day_list:
        for meal in day["meals"]:
            for ing in meal.get("ingredients") or [meal]:
                grams = float(ing.get("quantity_grams") or 0)
                if grams <= 0:
                    continue
                key = _key(ing["food_item"])
                need = needs.setdefault(
                    key,
                    {"key": key, "name": ing["food_item"], "grams": 0.0, "default_id": None, "unit": None},
                )
                need["grams"] += grams
                need["default_id"] = need["default_id"] or ing.get("matched_food_id")
                if ing.get("unit_grams") and ing.get("unit_name") and not need["unit"]:
                    need["unit"] = {k: ing[k] for k in ("unit_name", "unit_plural", "unit_grams")}
    return needs


def build_list(day_list: list[dict] | None = None, refresh: bool = True) -> dict:
    """{sections: [{section, lines}], total, count, checked}. Each line: one product to buy.

    Lines with 0 packages stay in their aisle marked «home» (the user already has it)."""
    day_list = [d for d in days() if d["active"]] if day_list is None else day_list
    needs = _needs(day_list)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT ingredient_key, food_id FROM shopping_choices")
        chosen = dict(cur.fetchall())
        cur.execute("SELECT line_key, food_id, manual, packages, checked FROM shopping_lines")
        stored = {
            r[0]: {"food_id": r[1], "manual": r[2], "packages": r[3], "checked": r[4]} for r in cur.fetchall()
        }
    lines = []
    for key, need in needs.items():
        state = stored.get(key, {})
        food_id = state.get("food_id") or chosen.get(key) or need["default_id"]
        lines.append(
            {
                "key": key,
                "need": need,
                "food_id": food_id,
                "remembered": key in chosen,
                "packages": state.get("packages"),
                "checked": state.get("checked", False),
                "manual": False,
            }
        )
    for key, state in stored.items():
        if state["manual"] and state["food_id"]:
            lines.append(
                {
                    "key": key,
                    "need": None,
                    "food_id": state["food_id"],
                    "remembered": False,
                    "packages": state["packages"],
                    "checked": state["checked"],
                    "manual": True,
                }
            )
    catalogue = products([line["food_id"] for line in lines], refresh=refresh)
    # Only for products the user did not pick: swap what is no longer sold or comes in a huge format.
    for line in lines:
        product = catalogue.get(line["food_id"])
        if not line["need"] or not product or line["key"] in chosen:
            continue
        gone = not product["available"]
        if gone or _oversize(product, line["need"]["grams"]) > MAX_OVERSIZE:
            better_id = _substitute_id(product, line["need"], gone)
            if better_id:
                line["food_id"], line["replaced"] = better_id, product["name"]
                line["replaced_why"] = "ya no se vende" if gone else "es un formato demasiado grande"
    catalogue |= products([li["food_id"] for li in lines if li["food_id"] not in catalogue], refresh=False)
    total, sections = 0.0, {}
    for line in lines:
        product = catalogue.get(line["food_id"])
        line["product"] = product
        if product and line["packages"] is None and line["need"]:
            unit = (line["need"]["unit"] or {}).get("unit_grams")
            line["packages"] = packages_for(line["need"]["grams"], product, unit)
        line["packages"] = line["packages"] if line["packages"] is not None else 1
        line["home"] = line["packages"] == 0
        line["cost"] = round(line["packages"] * product["price"], 2) if product and product["price"] else None
        if line["need"]:
            line["need"]["grams"] = round(line["need"]["grams"])
        if line["cost"] and line["packages"] > 0:
            total += line["cost"]
        section = SECTION_OF.get(product["category"] or "", OTHER) if product else UNKNOWN
        sections.setdefault(section, []).append(line)
    return {
        "sections": [
            {
                "section": name,
                "count": sum(1 for li in sections[name] if not li["home"]),
                "total": round(sum(li["cost"] or 0 for li in sections[name]), 2),
                "lines": sorted(
                    sections[name],
                    key=lambda li: _key((li["product"] or {}).get("name") or li["need"]["name"]),
                ),
            }
            for name in ORDER
            if name in sections
        ],
        "total": round(total, 2),
        "count": sum(1 for li in lines if li["packages"] > 0),
        "checked": sum(1 for li in lines if li["checked"] and li["packages"] > 0),
    }


def options(ingredient: str, current_id: int | None, limit: int = 10) -> list[dict]:
    """Products the user can pick for an ingredient: similar names first, then its category."""
    with get_connection() as conn, conn.cursor() as cur:
        ids = [f["id"] for f in candidate_foods_with_cursor(cur, ingredient, limit)]
        if current_id:
            cur.execute(
                "SELECT id FROM foods WHERE category = (SELECT category FROM foods WHERE id = %s) "
                "AND id <> ALL(%s) ORDER BY similarity(name, %s) DESC LIMIT 6",
                (current_id, ids or [0], ingredient),
            )
            ids = [current_id, *ids, *[r[0] for r in cur.fetchall()]]
    found = products(ids)
    return [found[i] for i in dict.fromkeys(ids) if i in found and found[i]["available"]]


_ACCENTS = ("áéíóúüàèòç", "aeiouuaeoc")


def _plain(text: str) -> str:
    return text.lower().translate(str.maketrans(*_ACCENTS))


def search(text: str, limit: int = 14) -> list[dict]:
    """Catalogue products with every word typed (accents do not matter), closest names first."""
    words = [w for w in _plain(text).split() if w]
    if len("".join(words)) < 2:
        return []
    plain_name = f"translate(lower(name), '{_ACCENTS[0]}', '{_ACCENTS[1]}')"
    likes = [f"%{w.replace('%', '').replace('_', '')}%" for w in words]
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"SELECT id FROM foods WHERE {plain_name} LIKE ALL(%s) "
            f"ORDER BY ({plain_name} LIKE %s) DESC, similarity(name, %s) DESC, price LIMIT %s",
            (likes, f"{words[0]}%", text, limit),
        )
        ids = [r[0] for r in cur.fetchall()]
    found = products(ids)
    return [found[i] for i in ids if i in found and found[i]["available"] and found[i]["price"]]


def find_line(shop: dict, key: str) -> dict | None:
    return next((li for s in shop["sections"] for li in s["lines"] if li["key"] == key), None)


def alternatives(line: dict, limit: int = 6) -> list[dict]:
    """Other products for this line, each with the packages and cost that cover the same grams."""
    need, current = line["need"], line["product"]
    name = need["name"] if need else current["name"]
    stems = {w[:5] for w in _key(name).split() if len(w) > 3}
    section = SECTION_OF.get(current["category"] or "") if current else None

    def related(product: dict) -> bool:
        """Same aisle or a word in common («pan de agua» is not an «aguacate»)."""
        same_aisle = section is not None and SECTION_OF.get(product["category"] or "") == section
        return same_aisle or any(w[:5] in stems for w in _key(product["name"]).split())

    found = options(name, current["id"] if current else None)
    result = []
    for product in [p for p in found if related(p)] or found:
        if (current and product["id"] == current["id"]) or not product["price"]:
            continue
        unit = ((need or {}).get("unit") or {}).get("unit_grams")
        packages = packages_for(need["grams"], product, unit) if need else 1
        result.append({**product, "packages": packages, "cost": packages * product["price"]})
    return result[:limit]


def eur(amount: float | None) -> str:
    return (
        "Sin precio"
        if amount is None
        else f"{amount:.2f} €".replace(".", ",").replace(" ", "\N{NO-BREAK SPACE}")
    )


def weight(grams: float) -> str:
    text = f"{grams / 1000:.2f} kg".replace(".", ",") if grams >= 1000 else f"{grams:g} g"
    return text.replace(" ", "\N{NO-BREAK SPACE}")


def short_name(name: str) -> str:
    """Almost everything is «Hacendado»: without it the names fit on the cards."""
    return name.replace(" Hacendado", "").strip()
