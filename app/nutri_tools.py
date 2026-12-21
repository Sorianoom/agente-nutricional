"""What Nutri (the chat agent) can see and propose, as plain functions plus their MCP tools.

The functions read the same data the pages use and never invent numbers: every figure Nutri
gives comes from here. Writing is never direct: `propose_meal` stores a pending action that the
user confirms with a button in the chat (`confirm_action`).
"""

import json
from datetime import date, timedelta
from typing import Any

from claude_agent_sdk import McpSdkServerConfig, create_sdk_mcp_server, tool

from app.db import get_connection

MACROS = ("kcal", "protein_g", "carbs_g", "fat_g")
MEAL_NAMES = ("desayuno", "comida", "merienda", "cena", "extra")
SERVER = "nutri"


def _round(values: dict) -> dict:
    return {key: round(float(value), 1) for key, value in values.items()}


def profile_and_target() -> dict:
    """Profile, today's target (with any pending compensation) and the AI target if there is one."""
    from app import main as core

    profile = core.get_user_profile()
    if profile is None:
        return {"profile": None, "note": "El usuario aún no ha completado su perfil."}
    result: dict[str, Any] = {"profile": profile, "compensation": core.get_active_compensation()}
    try:
        formula = core.apply_pending_compensation(core.compute_formula_macro_target(profile))
        closed = core.closures.get(date.today())
        if closed:  # once closed, the day keeps the target it was compared with
            formula |= closed["target"]
        result["target_today"] = {key: formula[key] for key in MACROS} | {"method": formula["method_label"]}
    except ValueError:
        result["target_today"] = None
        result["note"] = "No hay medidas corporales: no se puede calcular el objetivo."
    agent = core.get_latest_agent_macro_target()
    if agent:
        result["ai_target"] = {key: agent[key] for key in (*MACROS, "explanation", "computed_at")}
    return result


def eaten_on(day: date) -> dict:
    """Meals logged for a day, with the macros of each item and the totals."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT dm.meal_name, dm.food_item, dm.quantity_grams,
                   dm.quantity_grams / 100.0 * f.kcal_100g, dm.quantity_grams / 100.0 * f.protein_100g,
                   dm.quantity_grams / 100.0 * f.carbs_100g, dm.quantity_grams / 100.0 * f.fat_100g
            FROM diet_versions dv
            JOIN diet_meals dm ON dm.diet_version_id = dv.id
            LEFT JOIN foods f ON f.id = dm.matched_food_id
            WHERE dv.valid_from = %s AND dv.valid_to = %s
            ORDER BY dm.id
            """,
            (day, day),
        )
        rows = cur.fetchall()
    items = [
        {
            "meal": row[0],
            "food": row[1],
            "grams": float(row[2]),
            **(
                _round(dict(zip(MACROS, row[3:], strict=True))) if row[3] is not None else {"unmatched": True}
            ),
        }
        for row in rows
    ]
    totals = {key: round(sum(item.get(key, 0) for item in items), 1) for key in MACROS}
    return {"date": day.isoformat(), "items": items, "totals": totals}


def today() -> dict:
    """What has been eaten today and what is left of the target."""
    result = eaten_on(date.today())
    target = profile_and_target().get("target_today")
    if target:
        result["target"] = {key: target[key] for key in MACROS}
        result["remaining"] = {key: round(target[key] - result["totals"][key], 1) for key in MACROS}
    return result


def history(days: int) -> list[dict]:
    """Totals of the last `days` days with something logged, most recent first."""
    days = max(1, min(days, 60))
    since = date.today() - timedelta(days=days)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT valid_from FROM diet_versions "
            "WHERE valid_from = valid_to AND valid_from >= %s ORDER BY valid_from DESC",
            (since,),
        )
        found = [row[0] for row in cur.fetchall()]
    return [{"date": day.isoformat(), "totals": eaten_on(day)["totals"]} for day in found]


def progress(weeks: int) -> list[dict]:
    """Body measurements of the last `weeks` weeks, oldest first."""
    since = date.today() - timedelta(weeks=max(1, min(weeks, 104)))
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT measured_on, weight_kg, body_fat_pct, muscle_mass_kg FROM body_metrics "
            "WHERE measured_on >= %s ORDER BY measured_on",
            (since,),
        )
        rows = cur.fetchall()
    return [
        {
            "date": row[0].isoformat(),
            "weight_kg": float(row[1]) if row[1] is not None else None,
            "body_fat_pct": float(row[2]) if row[2] is not None else None,
            "muscle_mass_kg": float(row[3]) if row[3] is not None else None,
        }
        for row in rows
    ]


def search_many(args: dict, limit: int = 6) -> dict[str, list[dict]]:
    """Several searches in one tool call: one model round-trip instead of one per food."""
    texts = args.get("textos") or [args.get("texto", "")]
    if isinstance(texts, str):
        texts = [texts]
    unique = list(dict.fromkeys(str(t).strip() for t in texts if str(t).strip()))[:15]
    return {text: search_foods(text, limit) for text in unique}


def search_foods(text: str, limit: int = 8) -> list[dict]:
    """Catalog foods that look like `text`, with macros per 100 g."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT name, category, kcal_100g, protein_100g, carbs_100g, fat_100g
            FROM foods
            WHERE name ILIKE %s OR similarity(name, %s) > 0.2
            ORDER BY (name ILIKE %s) DESC, similarity(name, %s) DESC
            LIMIT %s
            """,
            (f"%{text}%", text, f"%{text}%", text, max(1, min(limit, 20))),
        )
        rows = cur.fetchall()
    return [
        {
            "name": row[0],
            "category": row[1],
            "per_100g": _round(dict(zip(MACROS, row[2:], strict=True))),
        }
        for row in rows
    ]


def propose_meal(session_id: int, meal: str, items: list[dict]) -> dict:
    """Store a pending 'log these foods' action; nothing is written until the user confirms."""
    from app.food_matching import find_matching_food

    if meal not in MEAL_NAMES:
        return {"error": f"Comida desconocida: {meal}. Usa una de {', '.join(MEAL_NAMES)}."}
    resolved = []
    for item in items:
        grams = float(item.get("grams", 0))
        if grams <= 0 or not str(item.get("food", "")).strip():
            return {"error": "Cada alimento necesita nombre y gramos mayores que 0."}
        match = find_matching_food(item["food"])
        entry: dict[str, Any] = {"food": match["name"] if match else item["food"], "grams": grams}
        if match:
            factor = grams / 100
            entry |= _round(
                {
                    "kcal": match["kcal_100g"] * factor,
                    "protein_g": match["protein_100g"] * factor,
                    "carbs_g": match["carbs_100g"] * factor,
                    "fat_g": match["fat_100g"] * factor,
                }
            )
        else:
            entry["unmatched"] = True
        resolved.append(entry)
    payload = {"meal": meal, "items": resolved}
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO chat_actions (session_id, kind, payload) VALUES (%s, 'log_meal', %s) RETURNING id",
            (session_id, json.dumps(payload, ensure_ascii=False)),
        )
        action_id = cur.fetchone()[0]
    return {"action_id": action_id, "pending_confirmation": True, **payload}


def propose_taste(session_id: int, kind: str, name: str) -> dict:
    """A pending 'save this taste' card; the user confirms it with a button."""
    from app import preferences

    if kind not in preferences.KINDS:
        return {"error": f"Tipo desconocido: {kind}. Usa dislike, allergy o like."}
    name = " ".join(str(name).split()).strip(" .,;").lower()
    if not name:
        return {"error": "Falta el alimento."}
    payload = {"type": "taste", "taste_kind": kind, "name": name, "label": preferences.KINDS[kind]}
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO chat_actions (session_id, kind, payload) VALUES (%s, 'add_taste', %s) RETURNING id",
            (session_id, json.dumps(payload, ensure_ascii=False)),
        )
        action_id = cur.fetchone()[0]
    return {"action_id": action_id, "estado": "pendiente de que el usuario lo confirme", **payload}


def confirm_action(action_id: int, grams: dict[int, float] | None = None) -> dict | None:
    """Run a pending action (the user pressed «Confirmar»). Returns it, or None if not pending.

    grams = {item index: grams} are the user's corrections from the card; 0 drops that food.
    """
    from app import main as core

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE chat_actions SET status = 'done' WHERE id = %s AND status = 'pending' "
            "RETURNING kind, payload",
            (action_id,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    kind, payload = row
    if kind == "add_taste":
        from app import preferences

        preferences.add(payload["taste_kind"], payload["name"])
    if kind == "log_meal":
        items = []
        for index, item in enumerate(payload["items"]):
            value = (grams or {}).get(index, item["grams"])
            if value > 0:
                items.append({**item, "grams": value})
        payload = {**payload, "items": items}
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE chat_actions SET payload = %s WHERE id = %s", (json.dumps(payload), action_id)
            )
        for item in items:
            core.add_ad_hoc_meal(item["food"], item["grams"], payload["meal"])
    return {"kind": kind, **payload}


def dismiss_action(action_id: int) -> bool:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE chat_actions SET status = 'dismissed' WHERE id = %s AND status = 'pending'", (action_id,)
        )
        return cur.rowcount == 1


def _text(data: Any) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, default=str)}]}


# Short labels the chat shows while a tool runs.
TOOL_LABELS = {
    "perfil_y_objetivo": "Mirando tu perfil y tu objetivo",
    "hoy": "Revisando lo que llevas hoy",
    "historial": "Repasando los últimos días",
    "evolucion": "Mirando tu evolución",
    "buscar_alimentos": "Buscando en el catálogo",
    "proponer_comida": "Preparando el registro",
    "plan_de_hoy": "Mirando el plan de tu nutricionista",
    "proponer_gusto": "Preparando tus gustos",
}


def plan_today() -> dict:
    """The nutritionist's plan for today (Día 1 = lunes), meal by meal with grams."""
    from app.main import get_plan_day

    plan = get_plan_day(date.today())
    if plan is None:
        return {"plan": None, "nota": "No hay planes de la nutricionista importados."}
    return {
        "dia": plan["day_number"],
        "plan_desde": plan["plan_from"].isoformat(),
        "comidas": {
            meal: [{"alimento": i["food"], "gramos": i["grams"]} for i in items]
            for meal, items in plan["meals"].items()
        },
    }


def build_server(session_id: int) -> McpSdkServerConfig:
    """The in-process MCP server for one conversation (the session id is closed over)."""

    @tool("perfil_y_objetivo", "Perfil del usuario, objetivo de macros de hoy y compensación activa.", {})
    async def _profile(_: dict) -> dict:
        return _text(profile_and_target())

    @tool("hoy", "Lo comido hoy por comidas, totales, objetivo y lo que queda.", {})
    async def _today(_: dict) -> dict:
        return _text(today())

    @tool("historial", "Totales de macros de los últimos días registrados.", {"dias": int})
    async def _history(args: dict) -> dict:
        return _text(history(int(args.get("dias", 7))))

    @tool("evolucion", "Medidas corporales (peso, grasa, músculo) de las últimas semanas.", {"semanas": int})
    async def _progress(args: dict) -> dict:
        return _text(progress(int(args.get("semanas", 12))))

    @tool(
        "buscar_alimentos",
        "Busca en el catálogo varios alimentos de una vez (macros por 100 g). Pasa TODOS los alimentos "
        "que necesites en una sola llamada.",
        {
            "type": "object",
            "properties": {"textos": {"type": "array", "items": {"type": "string"}, "minItems": 1}},
            "required": ["textos"],
        },
    )
    async def _search(args: dict) -> dict:
        return _text(search_many(args))

    @tool(
        "proponer_comida",
        "Propone registrar alimentos en una comida de hoy. NO guarda nada: el usuario lo confirma con "
        "un botón. comida: desayuno|comida|merienda|cena|extra.",
        {
            "type": "object",
            "properties": {
                "comida": {"type": "string", "enum": list(MEAL_NAMES)},
                "alimentos": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"alimento": {"type": "string"}, "gramos": {"type": "number"}},
                        "required": ["alimento", "gramos"],
                    },
                },
            },
            "required": ["comida", "alimentos"],
        },
    )
    async def _propose(args: dict) -> dict:
        items = [
            {"food": a.get("alimento", ""), "grams": a.get("gramos", 0)} for a in args.get("alimentos", [])
        ]
        return _text(propose_meal(session_id, str(args.get("comida", "")), items))

    @tool(
        "proponer_gusto",
        "Propone guardar un gusto del usuario. NO guarda nada: lo confirma con un botón. "
        "tipo: dislike (no le gusta), allergy (alergia o intolerancia) o like (le gusta).",
        {
            "type": "object",
            "properties": {
                "tipo": {"type": "string", "enum": ["dislike", "allergy", "like"]},
                "alimento": {"type": "string"},
            },
            "required": ["tipo", "alimento"],
        },
    )
    async def _taste(args: dict) -> dict:
        return _text(propose_taste(session_id, str(args.get("tipo", "")), str(args.get("alimento", ""))))

    @tool("plan_de_hoy", "Plan de la nutricionista para hoy: alimentos y gramos de cada comida.", {})
    async def _plan(_: dict) -> dict:
        return _text(plan_today())

    return create_sdk_mcp_server(
        name=SERVER,
        version="1.0.0",
        tools=[_profile, _today, _history, _progress, _search, _propose, _plan, _taste],
    )


def tool_names() -> list[str]:
    return [f"mcp__{SERVER}__{name}" for name in TOOL_LABELS]
