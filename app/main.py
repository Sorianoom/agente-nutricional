import html
import json
import os
from contextlib import asynccontextmanager
from datetime import date, datetime

import anyio
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import assets, jobs, preferences, recipes, shopping
from app.agent_macros import compute_agent_macro_target
from app.compensation import (
    apply_pending_compensation,
    close_day_and_check_compensation,
    get_active_compensation,
    replace_or_clear_after_correction,
)
from app.db import get_connection
from app.diet_generator import (
    MEAL_NAMES,
    _day_totals,
    _resolve_meal,
    generate_day,
    generate_single_meal,
    remaining_budget,
    within_tolerance,
)
from app.food_matching import find_matching_food
from app.macros import compute_real_tdee, mifflin_st_jeor, split_macros
from app.migrate import migrate


@asynccontextmanager
async def lifespan(_: FastAPI):
    await anyio.to_thread.run_sync(migrate)
    yield


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    # Served from the root so its scope covers the whole app.
    return FileResponse(
        "app/static/sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"}
    )


@app.get("/manifest.webmanifest", include_in_schema=False)
def web_manifest():
    return FileResponse("app/static/manifest.webmanifest", media_type="application/manifest+json")


templates = Jinja2Templates(directory="app/templates")
assets.install(templates)

ACTIVITY_LEVELS = ["sedentario", "ligero", "moderado", "intenso"]
GOALS = ["deficit", "maintenance", "surplus"]
OPTION_LABELS = {
    "sedentario": "Sedentario",
    "ligero": "Ligero",
    "moderado": "Moderado",
    "intenso": "Intenso",
    "deficit": "Déficit (perder grasa)",
    "maintenance": "Mantenimiento",
    "surplus": "Superávit (ganar músculo)",
    "M": "Hombre",
    "F": "Mujer",
}
MONTHS_SHORT = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def short_date(day: date) -> str:
    return f"{day.day} {MONTHS_SHORT[day.month - 1]}"


def number_es(value: float | None, decimals: int = 1) -> str:
    """1234.5 → «1234,5» (Spanish decimal comma)."""
    return "—" if value is None else f"{value:.{decimals}f}".replace(".", ",")


templates.env.filters["num"] = number_es


def get_user_profile() -> dict | None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT age, sex, height_cm, activity_level, current_goal FROM user_profile WHERE id = 1")
        row = cur.fetchone()
    if row is None:
        return None
    return {
        "age": row[0],
        "sex": row[1],
        "height_cm": float(row[2]),
        "activity_level": row[3],
        "current_goal": row[4],
    }


def save_user_profile(age: int, sex: str, height_cm: float, activity_level: str, current_goal: str) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                INSERT INTO user_profile (id, age, sex, height_cm, activity_level, current_goal, updated_at)
                VALUES (1, %s, %s, %s, %s, %s, now())
                ON CONFLICT (id) DO UPDATE SET
                    age = EXCLUDED.age,
                    sex = EXCLUDED.sex,
                    height_cm = EXCLUDED.height_cm,
                    activity_level = EXCLUDED.activity_level,
                    current_goal = EXCLUDED.current_goal,
                    updated_at = now()
                """,
            (age, sex, height_cm, activity_level, current_goal),
        )


@app.get("/health")
def health():
    return {"status": "ok"}


def get_body_metrics_series() -> list[dict]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT measured_on, weight_kg, body_fat_pct FROM body_metrics ORDER BY measured_on")
        rows = cur.fetchall()
    return [
        {
            "date": row[0].isoformat(),
            "weight_kg": float(row[1]) if row[1] is not None else None,
            "body_fat_pct": float(row[2]) if row[2] is not None else None,
        }
        for row in rows
    ]


PLAN_SOURCES_EXCLUDED = ["manual", "generado"]  # versions that are logged days, not the nutritionist's plans


def get_diet_macros_series() -> list[dict]:
    """Each nutritionist plan as one average day: its totals divided by the number of days it has."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT
                    dv.valid_from,
                    GREATEST(COUNT(DISTINCT dm.day_label), 1),
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.kcal_100g), 0),
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.protein_100g), 0),
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.carbs_100g), 0),
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.fat_100g), 0)
                FROM diet_versions dv
                LEFT JOIN diet_meals dm ON dm.diet_version_id = dv.id
                LEFT JOIN foods f ON f.id = dm.matched_food_id
                WHERE dv.source_pdf_filename <> ALL(%s)
                GROUP BY dv.id, dv.valid_from
                ORDER BY dv.valid_from
                """,
            (PLAN_SOURCES_EXCLUDED,),
        )
        rows = cur.fetchall()
    return [
        {
            "valid_from": row[0].isoformat(),
            "label": short_date(row[0]),
            "days": int(row[1]),
            "kcal": round(float(row[2]) / row[1]),
            "protein_g": round(float(row[3]) / row[1]),
            "carbs_g": round(float(row[4]) / row[1]),
            "fat_g": round(float(row[5]) / row[1]),
        }
        for row in rows
    ]


def get_weekly_kcal(weeks: int = 12) -> list[dict]:
    """Average kcal per logged day, week by week (Monday first), over the last weeks."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT date_trunc('week', dv.valid_from)::date,
                       COUNT(DISTINCT dv.valid_from),
                       COALESCE(SUM(dm.quantity_grams / 100.0 * f.kcal_100g), 0)
                FROM diet_versions dv
                JOIN diet_meals dm ON dm.diet_version_id = dv.id
                LEFT JOIN foods f ON f.id = dm.matched_food_id
                WHERE dv.source_pdf_filename = ANY(%s) AND dv.valid_to = dv.valid_from
                  AND dv.valid_from > CURRENT_DATE - %s
                GROUP BY 1
                ORDER BY 1
                """,
            (PLAN_SOURCES_EXCLUDED, weeks * 7),
        )
        rows = cur.fetchall()
    return [
        {
            "week": row[0].isoformat(),
            "label": short_date(row[0]),
            "days": int(row[1]),
            "kcal": round(float(row[2]) / row[1]),
        }
        for row in rows
    ]


def moving_average(values: list[float | None], window: int = 3) -> list[float | None]:
    """Trailing mean of the last `window` known values; None where there is no value yet."""
    known: list[float] = []
    result: list[float | None] = []
    for value in values:
        if value is not None:
            known.append(value)
        result.append(round(sum(known[-window:]) / len(known[-window:]), 1) if value is not None else None)
    return result


def _change(series: list[dict], key: str) -> dict | None:
    points = [m for m in series if m[key] is not None]
    if not points:
        return None
    first, last = points[0], points[-1]
    return {
        "last": last[key],
        "delta": round(last[key] - first[key], 1),
        "since": first["label"],
        "on": last["label"],
    }


def get_evolution_view() -> dict:
    metrics = get_body_metrics_series()
    for metric in metrics:
        metric["label"] = short_date(date.fromisoformat(metric["date"]))
    for metric, avg in zip(metrics, moving_average([m["weight_kg"] for m in metrics]), strict=True):
        metric["weight_avg"] = avg
    weekly = get_weekly_kcal()
    profile = get_user_profile()
    target = None
    if profile:
        try:
            target = round(compute_formula_macro_target(profile)["kcal"])
        except ValueError:
            target = None
    logged = sum(w["days"] for w in weekly)
    return {
        "metrics": metrics,
        "plans": get_diet_macros_series(),
        "weekly": weekly,
        "target_kcal": target,
        "weight": _change(metrics, "weight_kg"),
        "fat": _change(metrics, "body_fat_pct"),
        "weekly_avg": round(sum(w["kcal"] * w["days"] for w in weekly) / logged) if logged else None,
        "logged_days": logged,
    }


@app.get("/perfil")
def perfil_form(request: Request):
    template = templates.get_template("perfil.html")
    return HTMLResponse(
        template.render(
            {
                "request": request,
                "profile": get_user_profile(),
                "activity_levels": ACTIVITY_LEVELS,
                "goals": GOALS,
                "option_labels": OPTION_LABELS,
            }
        )
    )


@app.post("/perfil")
def perfil_save(
    age: int = Form(...),
    sex: str = Form(...),
    height_cm: float = Form(...),
    activity_level: str = Form(...),
    current_goal: str = Form(...),
):
    save_user_profile(age, sex, height_cm, activity_level, current_goal)
    return RedirectResponse("/perfil", status_code=303)


def save_manual_body_metric(
    measured_on: str, weight_kg: float, body_fat_pct: float, muscle_mass_kg: float
) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                INSERT INTO body_metrics
                    (source_pdf_filename, measured_on, weight_kg, body_fat_pct, muscle_mass_kg)
                VALUES ('manual', %s, %s, %s, %s)
                RETURNING id
                """,
            (measured_on, weight_kg, body_fat_pct, muscle_mass_kg),
        )
        return cur.fetchone()[0]


@app.get("/medidas")
def medidas_form(request: Request):
    template = templates.get_template("medidas.html")
    return HTMLResponse(template.render({"request": request, "medidas": get_body_metrics_series()}))


@app.post("/medidas")
def medidas_save(
    measured_on: str = Form(...),
    weight_kg: float = Form(...),
    body_fat_pct: float = Form(...),
    muscle_mass_kg: float = Form(...),
):
    save_manual_body_metric(measured_on, weight_kg, body_fat_pct, muscle_mass_kg)
    return RedirectResponse("/medidas", status_code=303)


def get_body_metrics_for_tdee() -> list[dict]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT measured_on, weight_kg, body_fat_pct FROM body_metrics "
            "WHERE weight_kg IS NOT NULL AND body_fat_pct IS NOT NULL "
            "ORDER BY measured_on"
        )
        rows = cur.fetchall()
    return [
        {"measured_on": row[0], "weight_kg": float(row[1]), "body_fat_pct": float(row[2])} for row in rows
    ]


def get_diet_versions_daily_kcal() -> list[dict]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT
                    dv.valid_from,
                    dv.valid_to,
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.kcal_100g), 0)
                        / NULLIF(COUNT(DISTINCT dm.day_label), 0) AS daily_kcal
                FROM diet_versions dv
                LEFT JOIN diet_meals dm ON dm.diet_version_id = dv.id
                LEFT JOIN foods f ON f.id = dm.matched_food_id
                GROUP BY dv.id, dv.valid_from, dv.valid_to
                ORDER BY dv.valid_from
                """
        )
        rows = cur.fetchall()
    return [{"valid_from": row[0], "valid_to": row[1], "daily_kcal": float(row[2] or 0)} for row in rows]


def get_latest_agent_macro_target() -> dict | None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT goal, kcal, protein_g, carbs_g, fat_g, explanation, computed_at
                FROM macro_targets WHERE method = 'agent'
                ORDER BY computed_at DESC LIMIT 1
                """
        )
        row = cur.fetchone()
    if row is None:
        return None
    return {
        "goal": row[0],
        "kcal": float(row[1]),
        "protein_g": float(row[2]),
        "carbs_g": float(row[3]),
        "fat_g": float(row[4]),
        "explanation": row[5],
        "computed_at": row[6].isoformat(),
    }


def compute_formula_macro_target(profile: dict) -> dict:
    body_metrics = get_body_metrics_for_tdee()
    latest_weight = body_metrics[-1]["weight_kg"] if body_metrics else None
    if latest_weight is None:
        raise ValueError("No hay medidas corporales para calcular macros objetivo")

    tdee = compute_real_tdee(body_metrics, get_diet_versions_daily_kcal())
    method_label = "real"
    if tdee is None:
        method_label = "mifflin"
        tdee = mifflin_st_jeor(
            age=profile["age"],
            sex=profile["sex"],
            height_cm=profile["height_cm"],
            weight_kg=latest_weight,
            activity_level=profile["activity_level"],
        )
    result = split_macros(tdee, profile["current_goal"], latest_weight)
    result["method_label"] = method_label
    return result


@app.get("/macros")
def macros_page(request: Request):
    profile = get_user_profile()
    template = templates.get_template("macros.html")
    if profile is None:
        return HTMLResponse(template.render({"request": request, "profile": None}))
    try:
        formula_result = apply_pending_compensation(compute_formula_macro_target(profile))
    except ValueError:
        return HTMLResponse(
            template.render({"request": request, "profile": profile, "missing_body_metrics": True})
        )
    agent_result = get_latest_agent_macro_target()
    return HTMLResponse(
        template.render(
            {
                "request": request,
                "profile": profile,
                "formula": formula_result,
                "agent": apply_pending_compensation(agent_result) if agent_result else None,
                "compensation": get_active_compensation(),
            }
        )
    )


def save_agent_macro_target(goal: str, result: dict) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                INSERT INTO macro_targets (method, goal, kcal, protein_g, carbs_g, fat_g, explanation)
                VALUES ('agent', %s, %s, %s, %s, %s, %s)
                """,
            (
                goal,
                result["kcal"],
                result["protein_g"],
                result["carbs_g"],
                result["fat_g"],
                result["explanation"],
            ),
        )


@app.post("/macros/recalcular-ia")
def macros_recalcular_ia(request: Request):
    profile = get_user_profile()
    body_metrics = get_body_metrics_for_tdee()
    real_tdee = compute_real_tdee(body_metrics, get_diet_versions_daily_kcal())
    summary = {
        "profile": profile,
        "goal": profile["current_goal"],
        "real_tdee": real_tdee,
        "weight_history": [
            {
                "date": m["measured_on"].isoformat(),
                "weight_kg": m["weight_kg"],
                "body_fat_pct": m["body_fat_pct"],
            }
            for m in body_metrics
        ],
    }
    result = compute_agent_macro_target(summary)
    save_agent_macro_target(profile["current_goal"], result)

    template = templates.get_template("_agent_result.html")
    return HTMLResponse(template.render({"request": request, "agent": get_latest_agent_macro_target()}))


def _current_macro_target(method: str, profile: dict) -> tuple[dict, str] | None:
    if method == "formula":
        try:
            result = compute_formula_macro_target(profile)
        except ValueError:
            return None
        goal = profile["current_goal"]
    else:
        agent_result = get_latest_agent_macro_target()
        if agent_result is None:
            return None
        result = agent_result
        goal = agent_result["goal"]
    return apply_pending_compensation(result), goal


@app.get("/generar-dieta")
def generar_dieta_form(request: Request):
    profile = get_user_profile()
    template = templates.get_template("generar_dieta.html")
    return HTMLResponse(
        template.render({"request": request, "profile": profile, "meal_names": MEAL_NAMES, "day": None})
    )


def _generar_context(method: str, hints: dict, progress=None) -> dict:
    """Everything the Generar dieta result needs. progress: steps for the live panel."""
    profile = get_user_profile()
    context = {"profile": profile, "meal_names": MEAL_NAMES, "day": None, "method": method, "hints": hints}
    if profile is None:
        return context
    target = _current_macro_target(method, profile)
    if target is None:
        return context | {"no_target_available": True}
    macro_target, goal = target
    if progress:
        progress("Objetivo de hoy calculado", _target_text(macro_target), "ok")
        day = generate_day(macro_target, goal, hints, progress=progress)
    else:
        day = generate_day(macro_target, goal, hints)
    return context | {"day": day, "target": macro_target, "goal": goal}


def _target_text(target: dict) -> str:
    return (
        f"{target['kcal']:.0f} kcal · {target['protein_g']:.0f} g proteína · "
        f"{target['carbs_g']:.0f} g hidratos · {target['fat_g']:.0f} g grasa (con la compensación de hoy)"
    )


def _hints_from(form) -> dict:
    return {name: form.get(f"hint_{name}", "") or "" for name in ("desayuno", "comida", "merienda", "cena")}


@app.post("/generar-dieta")
def generar_dieta_generate(
    request: Request,
    method: str = Form(...),
    hint_desayuno: str = Form(""),
    hint_comida: str = Form(""),
    hint_merienda: str = Form(""),
    hint_cena: str = Form(""),
):
    hints = {"desayuno": hint_desayuno, "comida": hint_comida, "merienda": hint_merienda, "cena": hint_cena}
    context = _generar_context(method, hints)
    template = templates.get_template("generar_dieta.html")
    return HTMLResponse(template.render({"request": request} | context))


@app.post("/generar-dieta/empezar")
async def generar_dieta_empezar(request: Request):
    """Same as POST /generar-dieta, but in the background with live steps (see app/jobs.py)."""
    form = await request.form()
    method, hints = form.get("method", "formula"), _hints_from(form)

    def work(job: jobs.Job) -> str:
        context = _generar_context(method, hints, job.step)
        return templates.get_template("_generar_result.html").render(context)

    return {"job": jobs.start(work).id}


def _meal_from_form_fields(form: dict, meal_name: str) -> dict:
    # Dishes travel as one JSON field (ingredients, steps…); single foods as separate fields.
    if form.get(f"meal_{meal_name}_json"):
        meal = json.loads(form[f"meal_{meal_name}_json"])
        meal["meal_name"] = meal_name
        return meal
    return {
        "meal_name": meal_name,
        "food_item": form[f"meal_{meal_name}_food_item"],
        "quantity_grams": float(form[f"meal_{meal_name}_quantity_grams"]),
        "matched_food_id": int(form[f"meal_{meal_name}_matched_food_id"])
        if form[f"meal_{meal_name}_matched_food_id"]
        else None,
        "verified": bool(form[f"meal_{meal_name}_matched_food_id"]),
        "kcal": float(form[f"meal_{meal_name}_kcal"]),
        "protein_g": float(form[f"meal_{meal_name}_protein_g"]),
        "carbs_g": float(form[f"meal_{meal_name}_carbs_g"]),
        "fat_g": float(form[f"meal_{meal_name}_fat_g"]),
    }


@app.post("/generar-dieta/comida")
async def generar_dieta_comida(request: Request):
    form = dict((await request.form()).items())
    meal_name = form["meal_name"]
    target = {
        "kcal": float(form["target_kcal"]),
        "protein_g": float(form["target_protein_g"]),
        "carbs_g": float(form["target_carbs_g"]),
        "fat_g": float(form["target_fat_g"]),
    }
    goal = form["goal"]
    other_meals = [_meal_from_form_fields(form, name) for name in MEAL_NAMES if name != meal_name]
    budget = remaining_budget(target, other_meals)
    hint = form.get(f"hint_{meal_name}_new", "")

    # generate_single_meal() es sincrona y llama internamente a anyio.run()
    # (via _call_agent_for_meal) para invocar el Agent SDK. Esta ruta es
    # `async def` (necesitamos `await request.form()`), por lo que se ejecuta
    # directamente en el event loop principal de uvicorn: llamarla sin mas
    # revienta con "RuntimeError: Already running asyncio in this thread"
    # porque anyio.run() no puede arrancar un loop nuevo dentro de uno que ya
    # esta corriendo. La ruta GET/POST /generar-dieta (sync def) no tiene
    # este problema porque FastAPI ya la ejecuta en un hilo de threadpool
    # (via run_in_threadpool) sin loop propio. Aqui replicamos eso a mano
    # despachando la llamada a un hilo de threadpool con anyio.to_thread.
    # Confirmado reproduciendo el fallo real contra el servidor en marcha
    # (ver task-5-report.md) antes de aplicar este fix.
    new_meal = await anyio.to_thread.run_sync(generate_single_meal, meal_name, budget, goal, hint)
    return HTMLResponse(_changed_meal_html(new_meal, other_meals, target))


@app.post("/generar-dieta/comida/empezar")
async def generar_dieta_comida_empezar(request: Request):
    """Change one meal in the background with live steps."""
    form = dict((await request.form()).items())
    meal_name = form["meal_name"]
    target = {key: float(form[f"target_{key}"]) for key in ("kcal", "protein_g", "carbs_g", "fat_g")}
    other_meals = [_meal_from_form_fields(form, name) for name in MEAL_NAMES if name != meal_name]
    budget = remaining_budget(target, other_meals)
    hint = form.get(f"hint_{meal_name}_new", "")

    def work(job: jobs.Job) -> str:
        new_meal = generate_single_meal(meal_name, budget, form["goal"], hint, progress=job.step)
        return _changed_meal_html(new_meal, other_meals, target)

    return {"job": jobs.start(work).id}


def _changed_meal_html(new_meal: dict, other_meals: list, target: dict) -> str:
    all_meals = other_meals + [new_meal]
    day = {
        "meals": sorted(all_meals, key=lambda m: MEAL_NAMES.index(m["meal_name"])),
        "totals": _day_totals(all_meals),
        "within_tolerance": within_tolerance(_day_totals(all_meals), target),
        "attempts": new_meal["attempts"],
    }

    meal_card = templates.get_template("_meal_card.html").render({"meal": new_meal})
    guardar_section = templates.get_template("_guardar_section.html").render({"day": day})
    return meal_card + f'<div id="guardar-section" hx-swap-oob="true">{guardar_section}</div>'


def save_generated_day(meals: list) -> int:
    today = date.today().isoformat()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                INSERT INTO diet_versions (source_pdf_filename, valid_from, valid_to)
                VALUES ('generado', %s, %s)
                RETURNING id
                """,
            (today, today),
        )
        diet_version_id = cur.fetchone()[0]
        cur.executemany(
            """
                INSERT INTO diet_meals
                    (diet_version_id, day_label, meal_name, food_item, quantity_grams, matched_food_id)
                VALUES (%s, 'dia', %s, %s, %s, %s)
                """,
            [
                (
                    diet_version_id,
                    meal["meal_name"],
                    item["food_item"],
                    item["quantity_grams"],
                    item["matched_food_id"],
                )
                for meal in meals
                for item in meal.get("ingredients") or [meal]
            ],
        )
    for meal in meals:
        if meal.get("steps"):
            recipe_id = recipes.save_recipe(meal["title"], meal.get("minutes"), meal["steps"])
            recipes.link_meal(diet_version_id, "dia", meal["meal_name"], recipe_id)
    return diet_version_id


@app.post("/generar-dieta/guardar")
async def generar_dieta_guardar(request: Request):
    form = dict((await request.form()).items())
    target = {
        "kcal": float(form["target_kcal"]),
        "protein_g": float(form["target_protein_g"]),
        "carbs_g": float(form["target_carbs_g"]),
        "fat_g": float(form["target_fat_g"]),
    }
    meals = [_meal_from_form_fields(form, name) for name in MEAL_NAMES]
    totals = _day_totals(meals)
    if not within_tolerance(totals, target):
        raise HTTPException(status_code=400, detail="El día está fuera de margen, no se puede guardar")

    save_generated_day(meals)
    close_day_and_check_compensation(totals, target)
    return HTMLResponse('<div class="card"><p><span class="badge good">Guardado como comido</span></p></div>')


def get_or_create_today_diet_version() -> int:
    today = date.today().isoformat()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM diet_versions WHERE valid_from = %s AND valid_to = %s",
            (today, today),
        )
        row = cur.fetchone()
        if row is not None:
            return row[0]
        cur.execute(
            "INSERT INTO diet_versions (source_pdf_filename, valid_from, valid_to) "
            "VALUES ('manual', %s, %s) RETURNING id",
            (today, today),
        )
        return cur.fetchone()[0]


def add_ad_hoc_meal(food_item: str, quantity_grams: float, meal_name: str = "extra") -> None:
    diet_version_id = get_or_create_today_diet_version()
    match = find_matching_food(food_item)
    matched_food_id = match["id"] if match else None
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                INSERT INTO diet_meals
                    (diet_version_id, day_label, meal_name, food_item, quantity_grams, matched_food_id)
                VALUES (%s, 'dia', %s, %s, %s, %s)
                """,
            (diet_version_id, meal_name, food_item, quantity_grams, matched_food_id),
        )


def get_today_totals() -> dict:
    today = date.today().isoformat()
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
            (today, today),
        )
        row = cur.fetchone()  # one row summing every version of today (generated day + ad hoc meals)
    return {
        "kcal": float(row[0]),
        "protein_g": float(row[1]),
        "carbs_g": float(row[2]),
        "fat_g": float(row[3]),
    }


@app.get("/registrar-comida")
def registrar_comida_form(request: Request):
    template = templates.get_template("registrar_comida.html")
    return HTMLResponse(template.render({"request": request, "today_totals": get_today_totals()}))


@app.post("/registrar-comida")
def registrar_comida_save(
    request: Request,
    food_item: str = Form(...),
    quantity_grams: float = Form(...),
):
    add_ad_hoc_meal(food_item, quantity_grams)
    template = templates.get_template("registrar_comida.html")
    return HTMLResponse(
        template.render({"request": request, "today_totals": get_today_totals(), "saved": True})
    )


@app.post("/cerrar-dia")
def cerrar_dia(request: Request):
    profile = get_user_profile()
    if profile is None:
        raise HTTPException(status_code=400, detail="Falta completar el perfil")
    try:
        target = compute_formula_macro_target(profile)
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Falta registrar alguna medida corporal") from error
    real_totals = get_today_totals()
    close_day_and_check_compensation(real_totals, target)
    return HTMLResponse('<div class="card"><p><span class="badge good">Día cerrado</span></p></div>')


def _compra_render(template: str, **context) -> str:
    helpers = {name: getattr(shopping, name) for name in ("eur", "weight", "size_text", "short_name")}
    return templates.get_template(template).render({**helpers, **context})


def _compra_body() -> str:
    return _compra_render("_compra_body.html", shop=shopping.build_list())


@app.get("/compra")
def compra_page(request: Request):
    return HTMLResponse(
        templates.get_template("compra.html").render({"request": request, "body": _compra_body()})
    )


@app.post("/compra/dia")
async def compra_add_day(request: Request):
    """«Añadir a la lista de la compra» from Generar dieta: the day as it is on screen."""
    form = dict((await request.form()).items())
    meals = [_meal_from_form_fields(form, name) for name in MEAL_NAMES if f"meal_{name}_json" in form]
    if not meals:
        raise HTTPException(status_code=400, detail="No hay comidas que añadir")
    titles = " · ".join(m.get("title") or m.get("food_item", "") for m in meals)
    shopping.add_day(f"Día generado: {titles}", meals)
    count = len(shopping.days())
    return HTMLResponse(
        f'<p class="small taste-done">Añadido. Tu lista tiene {count} día{"s" if count != 1 else ""}. '
        '<a href="/compra">Ver la lista de la compra</a></p>'
    )


@app.get("/compra/dias")
def compra_days():
    """Panel «Días»: which days the list covers."""
    shop = shopping.build_list(refresh=False)
    return HTMLResponse(_compra_render("_compra_dias.html", days=shopping.day_rows(), shop=shop))


@app.post("/compra/plan")
def compra_add_plan():
    shopping.add_plan_week()
    return HTMLResponse(_compra_body())


@app.post("/compra/{day_id}/activar")
def compra_day_active(day_id: int, active: bool = Form(...)):
    shopping.set_day_active(day_id, active)
    return HTMLResponse(_compra_body())


@app.post("/compra/{day_id}/quitar")
def compra_remove_day(day_id: int):
    shopping.remove_day(day_id)
    return HTMLResponse(_compra_body())


@app.post("/compra/vaciar")
def compra_clear():
    shopping.clear()
    return HTMLResponse(_compra_body())


@app.get("/compra/producto")
def compra_product(key: str):
    """Panel of one line: packages, why it was replaced and other Mercadona products to pick."""
    line = shopping.find_line(shopping.build_list(refresh=False), key)
    if line is None:
        raise HTTPException(status_code=404, detail="Ese producto ya no está en la lista")
    return HTMLResponse(
        _compra_render("_compra_producto.html", li=line, alternatives=shopping.alternatives(line))
    )


@app.post("/compra/elegir")
def compra_choose(key: str = Form(...), food_id: int = Form(...)):
    shopping.choose(key, food_id)
    return HTMLResponse(_compra_body())


@app.post("/compra/cantidad")
def compra_packages(key: str = Form(...), packages: int = Form(...)):
    shopping.set_packages(key, packages)
    return HTMLResponse(_compra_body())


@app.post("/compra/tachar", status_code=204)
def compra_check(key: str = Form(...), checked: bool = Form(...)):
    """The page is already updated on the phone: only store it."""
    shopping.set_checked(key, checked)
    return Response(status_code=204)


@app.get("/compra/buscar")
def compra_search(q: str = "", key: str = ""):
    """Search the catalogue: to add a loose product, or (key) to pick one for that line."""
    shop = shopping.build_list(refresh=False)
    lines = [(s["section"], li) for s in shop["sections"] for li in s["lines"]]
    in_list = {li["product"]["id"] for _, li in lines if li["product"]}
    found = shopping.search(q)
    return HTMLResponse(
        _compra_render(
            "_compra_buscar.html",
            q=q.strip(),
            key=key,
            replacing=shopping.find_line(shop, key) if key else None,
            mine=[]
            if key
            else [
                (s, li)
                for s, li in lines
                if li["product"] and li["product"]["id"] in {p["id"] for p in found}
            ],
            found=[p for p in found if p["id"] not in in_list],
        )
    )


@app.post("/compra/anadir")
def compra_add_product(food_id: int = Form(...)):
    shopping.add_manual(food_id)
    return HTMLResponse(_compra_body())


@app.get("/gustos")
def gustos_page(request: Request):
    return HTMLResponse(
        templates.get_template("gustos.html").render(
            {"request": request, "prefs": preferences.all_prefs(), "kinds": preferences.KINDS}
        )
    )


def _gustos_lists() -> HTMLResponse:
    return HTMLResponse(
        templates.get_template("_gustos_lists.html").render(
            {"prefs": preferences.all_prefs(), "kinds": preferences.KINDS}
        )
    )


@app.post("/gustos")
def gustos_add(kind: str = Form(...), name: str = Form(...)):
    preferences.add(kind, name)
    return _gustos_lists()


@app.post("/gustos/{pref_id}/quitar")
def gustos_remove(pref_id: int):
    preferences.remove(pref_id)
    return _gustos_lists()


@app.post("/gustos/no-me-gusta")
def gustos_dislike(name: str = Form(...), changeable: str = Form("")):
    """The ✕ next to an ingredient of a proposed dish: save it as disliked, offer to change the dish."""
    added = preferences.add("dislike", name)
    if added is None:
        return HTMLResponse('<li class="disliked"><span class="muted small">No se pudo guardar.</span></li>')
    change = (
        ' · <button type="button" class="link" data-change-meal>Cambiar este plato</button>'
        if changeable
        else ""
    )
    return HTMLResponse(
        f'<li class="disliked"><s class="muted">{html.escape(name)}</s>'
        '<span class="taste-done small">Guardado en «No me gusta»: no te lo volverá a proponer'
        f"{change}</span></li>"
    )


@app.get("/antojo")
def antojo_form(request: Request):
    profile = get_user_profile()
    template = templates.get_template("antojo.html")
    return HTMLResponse(
        template.render({"request": request, "profile": profile, "meal_names": MEAL_NAMES, "result": None})
    )


def _antojo_context(method: str, meal_name: str, food: str, grams: float, progress=None) -> dict:
    profile = get_user_profile()
    context = {"profile": profile, "meal_names": MEAL_NAMES, "result": None}
    if profile is None:
        return context
    target = _current_macro_target(method, profile)
    if target is None:
        return context | {"no_target_available": True}
    macro_target, goal = target
    if progress:
        progress("Objetivo de hoy calculado", _target_text(macro_target), "ok")
        progress("Mirando cuánto ocupa el antojo", f"{grams:.0f} g de {food} en {meal_name}")
    craving_meal = _resolve_meal(meal_name, {"food_item": food, "quantity_grams": grams})
    budget = remaining_budget(macro_target, [craving_meal])
    if budget["kcal"] <= 0:
        return context | {"craving_exceeds_target": True}
    if progress:
        progress(
            "El antojo cabe",
            f"{craving_meal['kcal']:.0f} kcal; quedan {budget['kcal']:.0f} kcal para el resto del día. "
            f"Lo meto en un plato de {meal_name} con sus gramos exactos.",
            "ok",
        )
    # The craving goes inside a dish of its meal; the whole day is rebuilt around it.
    craving = {"food_item": food, "quantity_grams": grams}
    if progress:
        day = generate_day(macro_target, goal, {}, fixed={meal_name: craving}, progress=progress)
    else:
        day = generate_day(macro_target, goal, {}, fixed={meal_name: craving})
    totals = _day_totals(day["meals"])
    result = {
        "meals": day["meals"],
        "totals": totals,
        "within_tolerance": within_tolerance(totals, macro_target),
    }
    return context | {"result": result, "target": macro_target}


@app.post("/antojo")
def antojo_fit(
    request: Request,
    method: str = Form(...),
    craving_meal_name: str = Form(...),
    craving_food_item: str = Form(...),
    craving_quantity_grams: float = Form(...),
):
    context = _antojo_context(method, craving_meal_name, craving_food_item, craving_quantity_grams)
    return HTMLResponse(templates.get_template("antojo.html").render({"request": request} | context))


@app.post("/antojo/empezar")
async def antojo_empezar(request: Request):
    form = await request.form()
    args = (
        form["method"],
        form["craving_meal_name"],
        form["craving_food_item"],
        float(form["craving_quantity_grams"]),
    )

    def work(job: jobs.Job) -> str:
        return templates.get_template("_antojo_result.html").render(_antojo_context(*args, job.step))

    return {"job": jobs.start(work).id}


def get_most_recent_diet_version_meals() -> list[dict] | None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM diet_versions ORDER BY valid_from DESC, id DESC LIMIT 1")
        row = cur.fetchone()
        if row is None:
            return None
        diet_version_id = row[0]
        cur.execute(
            "SELECT id, meal_name, food_item, quantity_grams FROM diet_meals "
            "WHERE diet_version_id = %s ORDER BY id",
            (diet_version_id,),
        )
        rows = cur.fetchall()
    return [{"id": r[0], "meal_name": r[1], "food_item": r[2], "quantity_grams": float(r[3])} for r in rows]


def get_diet_version_totals(diet_version_id: int) -> dict:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.kcal_100g), 0),
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.protein_100g), 0),
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.carbs_100g), 0),
                    COALESCE(SUM(dm.quantity_grams / 100.0 * f.fat_100g), 0)
                FROM diet_meals dm
                LEFT JOIN foods f ON f.id = dm.matched_food_id
                WHERE dm.diet_version_id = %s
                """,
            (diet_version_id,),
        )
        row = cur.fetchone()
    return {
        "kcal": float(row[0]),
        "protein_g": float(row[1]),
        "carbs_g": float(row[2]),
        "fat_g": float(row[3]),
    }


@app.get("/corregir")
def corregir_form(request: Request):
    template = templates.get_template("corregir.html")
    return HTMLResponse(template.render({"request": request, "meals": get_most_recent_diet_version_meals()}))


@app.post("/corregir/{meal_id}")
def corregir_meal(
    request: Request,
    meal_id: int,
    food_item: str = Form(...),
    quantity_grams: float = Form(...),
):
    match = find_matching_food(food_item)
    matched_food_id = match["id"] if match else None
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE diet_meals SET food_item = %s, quantity_grams = %s, matched_food_id = %s "
            "WHERE id = %s RETURNING diet_version_id",
            (food_item, quantity_grams, matched_food_id, meal_id),
        )
        diet_version_id = cur.fetchone()[0]

    profile = get_user_profile()
    target = _current_macro_target("formula", profile) if profile is not None else None
    if target is not None:
        real_totals = get_diet_version_totals(diet_version_id)
        replace_or_clear_after_correction(real_totals, target[0])

    template = templates.get_template("corregir.html")
    return HTMLResponse(template.render({"request": request, "meals": get_most_recent_diet_version_meals()}))


@app.get("/evolucion")
def dashboard(request: Request):
    view = get_evolution_view()
    context = {"request": request, **view, "chart_json": json.dumps(view)}
    return HTMLResponse(templates.get_template("dashboard.html").render(context))


WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre")  # fmt: skip
HOY_MEALS = ("desayuno", "comida", "merienda", "cena", "extra")


def get_plan_day(day: date) -> dict | None:
    """The nutritionist's plan for a day (Día 1 = lunes), from the plan in force or else the latest one."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT id, valid_from FROM diet_versions
                WHERE source_pdf_filename NOT IN ('manual', 'generado') AND valid_from <= %s
                ORDER BY (valid_to IS NULL OR valid_to >= %s) DESC, valid_from DESC
                LIMIT 1
                """,
            (day, day),
        )
        version = cur.fetchone()
        if version is None:
            return None
        label = f"Dia {day.weekday() + 1}"
        cur.execute(
            """
                SELECT dm.meal_name, dm.food_item, dm.quantity_grams, dm.quantity_grams / 100.0 * f.kcal_100g
                FROM diet_meals dm LEFT JOIN foods f ON f.id = dm.matched_food_id
                WHERE dm.diet_version_id = %s AND dm.day_label = %s
                ORDER BY dm.id
                """,
            (version[0], label),
        )
        rows = cur.fetchall()
    meals: dict[str, list] = {}
    for meal, food, grams, kcal in rows:
        meals.setdefault(meal, []).append(
            {"food": food, "grams": float(grams), "kcal": round(float(kcal)) if kcal is not None else None}
        )
    kcal = sum(item["kcal"] or 0 for items in meals.values() for item in items)
    return {
        "day_number": day.weekday() + 1,
        "plan_from": version[1],
        "meals": meals,
        "kcal": round(kcal),
        "version_id": version[0],
        "day_label": label,
    }


def _ring(value: float, target: float | None) -> dict:
    """Progress of one macro: percentage of the target (capped for drawing) and whether it went over."""
    if not target:
        return {"value": round(value), "target": None, "pct": 0, "draw": 0, "over": False}
    pct = value / target * 100
    return {
        "value": round(value),
        "target": round(target),
        "pct": round(pct),
        "draw": min(pct, 100),
        "over": pct > 105,
    }


def get_today_view(today: date | None = None) -> dict:
    from app import nutri_tools

    today = today or date.today()
    eaten = nutri_tools.today()
    target = eaten.get("target")
    meals = {name: [] for name in HOY_MEALS}
    for item in eaten["items"]:
        meals.setdefault(item["meal"], []).append(item)
    meal_kcal = {name: round(sum(i.get("kcal", 0) for i in items)) for name, items in meals.items()}
    totals = eaten["totals"]
    rings = {
        key: _ring(totals[key], target[key] if target else None)
        for key in ("kcal", "protein_g", "carbs_g", "fat_g")
    }
    remaining = eaten.get("remaining", {}).get("kcal")
    return {
        "date_long": f"{WEEKDAYS[today.weekday()]} {today.day} de {MONTHS[today.month - 1]}",
        "profile": get_user_profile(),
        "target": target,
        "rings": rings,
        "remaining_kcal": round(remaining) if remaining is not None else None,
        "meals": meals,
        "meal_kcal": meal_kcal,
        "logged": bool(eaten["items"]),
        "unmatched": [i["food"] for i in eaten["items"] if i.get("unmatched")],
        "compensation": get_active_compensation(),
        "plan": get_plan_day(today),
        "meal_names": HOY_MEALS,
        "recipes_today": get_recipes_for_day(today),
    }


def get_recipes_for_day(day: date) -> dict[str, int]:
    """Recipe of each meal of the days generated (and saved) for that date."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT mr.meal_name, mr.recipe_id FROM meal_recipes mr
                JOIN diet_versions dv ON dv.id = mr.diet_version_id
                WHERE dv.source_pdf_filename = 'generado' AND dv.valid_from = %s
                ORDER BY dv.id
                """,
            (day,),
        )
        return {meal: recipe_id for meal, recipe_id in cur.fetchall()}


def _greeting() -> str:
    hour = datetime.now().hour
    return "Buenos días" if 6 <= hour < 14 else "Buenas tardes" if hour < 21 else "Buenas noches"


@app.get("/")
def hoy(request: Request):
    context = {
        "request": request,
        "greeting": _greeting(),
        "user_name": os.environ.get("NUTRI_NOMBRE", ""),
        **get_today_view(),
    }
    return HTMLResponse(templates.get_template("hoy.html").render(context))


@app.get("/api/hoy")
def api_hoy():
    """Today in numbers, for VBrain's «Hoy» card (module nutricion). Read-only."""
    view = get_today_view()
    return {
        "date": date.today().isoformat(),
        "profile": view["profile"] is not None,
        "target": view["target"],
        "eaten": {key: ring["value"] for key, ring in view["rings"].items()},
        "remaining_kcal": view["remaining_kcal"],
        "meals_logged": [name for name, items in view["meals"].items() if items],
    }


@app.post("/hoy/registrar")
def hoy_registrar(
    request: Request,
    food_item: str = Form(...),
    quantity_grams: float = Form(...),
    meal_name: str = Form("extra"),
):
    if meal_name not in HOY_MEALS:
        raise HTTPException(status_code=400, detail="Comida no válida")
    if quantity_grams <= 0:
        raise HTTPException(status_code=400, detail="La cantidad debe ser mayor que cero")
    add_ad_hoc_meal(food_item.strip(), quantity_grams, meal_name)
    context = {"request": request, "just_saved": food_item.strip(), **get_today_view()}
    return HTMLResponse(templates.get_template("_hoy_body.html").render(context))


@app.get("/mas")
def mas(request: Request):
    return HTMLResponse(templates.get_template("mas.html").render({"request": request}))


# Registered last: app.chat imports helpers from this module lazily.
def _recipe_page(request: Request, **context) -> HTMLResponse:
    return HTMLResponse(templates.get_template("receta.html").render({"request": request, **context}))


def _recipe_ingredients(recipe_id: int) -> list[dict]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT diet_version_id, day_label, meal_name FROM meal_recipes WHERE recipe_id = %s LIMIT 1",
            (recipe_id,),
        )
        link = cur.fetchone()
    return recipes.meal_ingredients(*link) if link else []


@app.get("/receta/{recipe_id}")
def receta(request: Request, recipe_id: int):
    recipe = recipes.get_recipe(recipe_id)
    if recipe is None:
        raise HTTPException(status_code=404, detail="Receta no encontrada")
    return _recipe_page(request, recipe=recipe, ingredients=_recipe_ingredients(recipe_id))


@app.get("/receta/comida/{diet_version_id}/{day_label}/{meal_name}")
def receta_de_comida(request: Request, diet_version_id: int, day_label: str, meal_name: str):
    """Recipe for a meal of a saved day or of the nutritionist's plan; made on first visit."""
    recipe_id = recipes.meal_recipe_id(diet_version_id, day_label, meal_name)
    if recipe_id is not None:
        return RedirectResponse(f"/receta/{recipe_id}", status_code=303)
    ingredients = recipes.meal_ingredients(diet_version_id, day_label, meal_name)
    if not ingredients:
        raise HTTPException(status_code=404, detail="Comida no encontrada")
    return _recipe_page(
        request,
        recipe=None,
        ingredients=ingredients,
        meal_name=meal_name,
        create_url=f"/receta/comida/{diet_version_id}/{day_label}/{meal_name}",
    )


@app.post("/receta/comida/{diet_version_id}/{day_label}/{meal_name}")
async def receta_de_comida_crear(request: Request, diet_version_id: int, day_label: str, meal_name: str):
    recipe_id = recipes.meal_recipe_id(diet_version_id, day_label, meal_name)
    if recipe_id is None:
        ingredients = recipes.meal_ingredients(diet_version_id, day_label, meal_name)
        if not ingredients:
            raise HTTPException(status_code=404, detail="Comida no encontrada")
        quick = await anyio.to_thread.run_sync(recipes.quick_recipe, meal_name, ingredients)
        recipe_id = recipes.save_recipe(quick["title"], quick.get("minutes"), quick["steps"])
        recipes.link_meal(diet_version_id, day_label, meal_name, recipe_id)
    response = HTMLResponse("")
    response.headers["HX-Redirect"] = f"/receta/{recipe_id}"
    return response


@app.post("/receta/{recipe_id}/completa")
async def receta_completa_guardada(request: Request, recipe_id: int):
    recipe = recipes.get_recipe(recipe_id)
    if recipe is None:
        raise HTTPException(status_code=404, detail="Receta no encontrada")
    full = recipe["full"]
    if full is None:
        ingredients = _recipe_ingredients(recipe_id)
        full = await anyio.to_thread.run_sync(
            recipes.full_recipe, recipe["title"], ingredients, recipe["steps"]
        )
        recipes.save_full(recipe_id, full)
    return HTMLResponse(templates.get_template("_recipe_full.html").render({"full": full}))


@app.post("/receta/completa")
async def receta_completa(request: Request):
    """Full recipe for a dish not saved yet (Generar dieta, Antojo): nothing is stored."""
    form = await request.form()
    dish = json.loads(form["dish"])
    full = await anyio.to_thread.run_sync(
        recipes.full_recipe, dish["title"], dish["ingredients"], dish.get("steps") or []
    )
    return HTMLResponse(templates.get_template("_recipe_full.html").render({"full": full}))


from app.chat import router as chat_router  # noqa: E402

app.include_router(chat_router)
app.include_router(jobs.router)
