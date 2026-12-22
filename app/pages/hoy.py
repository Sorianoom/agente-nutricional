"""«Hoy»: what is left, the next meal, the day's timeline, the streak and closing the day."""

from datetime import date, timedelta

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse

from app import closures, diary
from app.profile import base_target, get_user_profile
from app.web import page, render

router = APIRouter()


def _refreshed(**focus) -> HTMLResponse:
    """The day again after a change. quiet: only what changed moves."""
    return HTMLResponse(render("_hoy.html", quiet=True, **diary.get_today_view(**focus)))


@router.get("/")
def hoy(request: Request):
    return page(request, "hoy.html", **diary.get_today_view())


@router.get("/api/hoy")
def api_hoy():
    """Today in numbers, for VBrain's «Hoy» card (module nutricion). Read-only."""
    view = diary.get_today_view()
    return {
        "date": date.today().isoformat(),
        "profile": view["has_profile"],
        "target": view["target"],
        "eaten": {key: round(value) for key, value in view["totals"].items()},
        "remaining_kcal": view["remaining_kcal"],
        "meals_logged": [slot["name"] for slot in view["slots"] if slot["items"]],
    }


@router.post("/hoy/comido")
def eat(meal: str = Form(...)):
    diary.eat_planned(meal)
    return _refreshed(just_logged=meal)


@router.post("/hoy/gramos")
async def grams(request: Request):
    """Grams of one logged meal (g<id>=grams for each food; 0 removes it)."""
    form = await request.form()
    for key, value in form.items():
        if key[:1] == "g" and key[1:].isdigit():
            try:
                diary.set_grams(int(key[1:]), float(str(value) or 0))
            except ValueError as error:
                raise HTTPException(status_code=400, detail="Los gramos tienen que ser un número") from error
    return _refreshed(open_meal=str(form.get("meal", "")))


def _close(day: date) -> None:
    profile = get_user_profile()
    if profile is None:
        raise HTTPException(status_code=400, detail="Falta completar tus datos en Ajustes")
    target = base_target(profile)
    if target is None:
        raise HTTPException(status_code=400, detail="Falta añadir una medida en Progreso")
    if not closures.has_meals(day):
        raise HTTPException(status_code=400, detail="Ese día no tiene ninguna comida apuntada")
    closures.close_day(day, target)


@router.post("/hoy/cerrar")
def close(day: str = Form("hoy")):
    """Close today, or yesterday when it was forgotten (only while today is still open)."""
    today = date.today()
    if day == "ayer":
        if closures.get(today):
            raise HTTPException(status_code=400, detail="Ya has cerrado hoy: ayer no se puede cerrar")
        _close(today - timedelta(days=1))
    else:
        _close(today)
    return _refreshed()
