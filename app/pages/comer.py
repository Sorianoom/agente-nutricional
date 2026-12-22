"""«Comer»: the nutritionist's week with its recipes, and «Proponme», where Claude completes the day."""

import json
import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from app import closures, diary, jobs, preferences, recipes
from app.diet_generator import MACRO_KEYS, _day_totals, _resolve_meal, generate_day, within_tolerance
from app.profile import get_user_profile, target_for
from app.web import number_es, page, render

router = APIRouter()

MIN_KCAL = 100  # with less than this left there is nothing sensible to propose


def _pending_meals(day: date) -> list[str]:
    """Meals still to eat: today, the ones not logged whose time has not passed; any other day, all."""
    if day != date.today():
        return list(diary.MEALS)
    logged = {item["meal"] for item in diary.eaten_on(day)["items"]}
    hour = datetime.now().hour
    return [m for m in diary.MEALS if m not in logged and hour < diary.SCHEDULE[m][1]]


@router.get("/comer")
def comer(request: Request, ver: str = "plan"):
    today = date.today()
    week = diary.get_plan_week(today)
    return page(
        request,
        "comer.html",
        week=week,
        today_number=today.weekday() + 1,
        proposing=ver == "proponme" or not week,
        replaced=bool(diary.get_day_plan(today)),
        pending=_pending_meals(today),
        ready=target_for(today) is not None,
    )


@router.post("/comer/plan")
def back_to_plan():
    """Drop today's proposal: the day follows the nutritionist's plan again."""
    diary.clear_day_plan(date.today())
    return Response(headers={"HX-Redirect": "/"})


# ---------- «Proponme» ----------


def parse_craving(text: str) -> dict | None:
    """«30 g de chocolate negro» → that food with its exact grams. None when no grams are given."""
    amount = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:gramos|gr|g)\b", text, re.IGNORECASE)
    if not amount:
        return None
    food = f"{text[: amount.start()]} {text[amount.end() :]}".strip(" ,.;-")
    food = re.sub(r"^de\s+", "", " ".join(food.split()), flags=re.IGNORECASE)
    if not food:
        return None
    return {"food_item": food, "quantity_grams": float(amount.group(1).replace(",", "."))}


def _problem(text: str) -> str:
    return render("_aviso.html", text=text)


def _proposal(state: dict) -> str:
    """The proposed dishes. `state` travels with the page: nothing is saved until the user uses it."""
    totals = _day_totals([state["eaten"], *state["meals"]])
    return render(
        "_propuesta.html",
        state=state,
        dishes=[diary.dish_from_proposal(meal) for meal in state["meals"]],
        totals=totals,
        within=within_tolerance(totals, state["target"]),
        off=closures.off_macros({"totals": totals, "target": state["target"]}),
        tomorrow=state["day"] != date.today().isoformat(),
    )


def propose(day: date, text: str, progress=None) -> str:
    profile, target = get_user_profile(), target_for(day)
    if profile is None or target is None:
        return _problem("Antes necesito tus datos (en Ajustes) y una medida (en Progreso).")
    meals = _pending_meals(day)
    if not meals:
        return _problem("Hoy ya no queda ninguna comida por proponer. Elige «Mañana».")
    eaten = diary.eaten_on(day)["totals"]
    left = target["kcal"] - eaten["kcal"]
    if left < MIN_KCAL:
        return _problem("Hoy ya no te quedan calorías para otra comida. Elige «Mañana».")
    text = " ".join(text.split())[:200]
    craving = parse_craving(text)
    if progress:
        protein = max(0, target["protein_g"] - eaten["protein_g"])
        progress(f"Quedan {number_es(left, 0)} kcal y {protein:.0f} g de proteína", level="ok")
    if craving:
        size = _resolve_meal("antojo", craving)["kcal"]
        if size > left:
            return _problem(
                f"No cabe: {craving['quantity_grams']:.0f} g de {craving['food_item']} son "
                f"{number_es(size, 0)} kcal y quedan {number_es(left, 0)}. Prueba con menos."
            )
    result = generate_day(
        {key: target[key] for key in MACRO_KEYS},
        profile["current_goal"],
        "" if craving else text,
        tuple(meals),
        craving,
        eaten,
        progress,
    )
    return _proposal(
        {
            "day": day.isoformat(),
            "goal": profile["current_goal"],
            "wish": "" if craving else text,
            "target": {key: target[key] for key in MACRO_KEYS},
            "eaten": eaten,
            "meals": result["meals"],
        }
    )


def _state(text: str) -> dict:
    try:
        state = json.loads(text)
        date.fromisoformat(state["day"])
        assert state["meals"] and all(m["meal_name"] in diary.MEALS for m in state["meals"])
    except (ValueError, KeyError, TypeError, AssertionError) as error:
        raise HTTPException(status_code=400, detail="La propuesta no es válida") from error
    return state


@router.post("/comer/proponer")
def propose_start(dia: str = Form("hoy"), antojo: str = Form("")):
    """Runs in the background with live steps (see app/jobs.py)."""
    day = date.today() + timedelta(days=1 if dia == "manana" else 0)
    return {"job": jobs.start(lambda job: propose(day, antojo, job.step)).id}


def another_dish(state: dict, meal_name: str, progress=None) -> str:
    """A different dish for one meal; the others stay and the whole day still has to add up."""
    old = next(m for m in state["meals"] if m["meal_name"] == meal_name)
    others = [m for m in state["meals"] if m is not old]
    craving = next(
        ({k: i[k] for k in ("food_item", "quantity_grams")} for i in old["ingredients"] if i["fixed"]), None
    )
    wish = f"{state['wish']}. " if state["wish"] else ""
    result = generate_day(
        state["target"],
        state["goal"],
        f"{wish}Un plato distinto de «{old['title']}»",
        (meal_name,),
        craving,
        _day_totals([state["eaten"], *others]),
        progress,
    )
    meals = [result["meals"][0] if m is old else m for m in state["meals"]]
    return _proposal(state | {"meals": meals})


@router.post("/comer/otro")
def another_start(state: str = Form(...), meal: str = Form(...)):
    current = _state(state)
    if meal not in {m["meal_name"] for m in current["meals"]}:
        raise HTTPException(status_code=400, detail="Esa comida no está en la propuesta")
    return {"job": jobs.start(lambda job: another_dish(current, meal, job.step)).id}


@router.post("/comer/usar")
def use(state: str = Form(...)):
    current = _state(state)
    day = date.fromisoformat(current["day"])
    diary.save_day_plan(day, current["meals"])
    if day == date.today():
        return Response(headers={"HX-Redirect": "/"})
    return HTMLResponse(_problem("Guardado. Mañana lo verás en Hoy."))


@router.post("/comer/no-me-gusta")
def dislike(name: str = Form(...)):
    """The ✕ next to an ingredient of a proposed dish."""
    if preferences.add("dislike", name) is None:
        raise HTTPException(status_code=400, detail="No se pudo guardar")
    return HTMLResponse('<span class="mute">No te lo volveré a proponer</span>')


# ---------- Recipes ----------


def _ingredients(items: list[dict]) -> list[dict]:
    return [{"food_item": i["food"], "quantity_grams": i["grams"]} for i in items]


@router.post("/receta/comida")
def write_recipe(
    version_id: int = Form(...), day_label: str = Form(...), meal: str = Form(...), grande: str = Form("")
):
    """Recipe for a meal of the nutritionist's plan, with its exact foods and grams. Written once."""
    ingredients = recipes.meal_ingredients(version_id, day_label, meal)
    if not ingredients:
        raise HTTPException(status_code=404, detail="Comida no encontrada")
    recipe_id = recipes.meal_recipe_id(version_id, day_label, meal)
    if recipe_id is None:
        quick = recipes.quick_recipe(meal, ingredients)
        recipe_id = recipes.save_recipe(quick["title"], quick.get("minutes"), quick["steps"])
        recipes.link_meal(version_id, day_label, meal, recipe_id)
    recipe = recipes.get_recipe(recipe_id)
    dish = {
        "title": recipe["title"],
        "steps": recipe["steps"],
        "full": recipe["full"],
        "recipe_id": recipe_id,
        "extras": [],
        "items": [{"food": i["food_item"], "grams": i["quantity_grams"]} for i in ingredients],
    }
    return HTMLResponse(render("_receta.html", dish=dish, big=bool(grande), named=True))


@router.post("/receta/completa")
def full_recipe(dish: str = Form(...)):
    """The detailed version, on demand. Stored when the dish is saved (it has recipe_id)."""
    data = json.loads(dish)
    stored = recipes.get_recipe(data["recipe_id"]) if data.get("recipe_id") else None
    full = stored["full"] if stored else None
    if full is None:
        full = recipes.full_recipe(data["title"], _ingredients(data["items"]), data.get("steps") or [])
        if stored:
            recipes.save_full(stored["id"], full)
    return HTMLResponse(render("_receta_completa.html", full=full))
