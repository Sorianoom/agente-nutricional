"""«Ajustes»: the goal and its targets, the user's data and their tastes."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse

from app import preferences
from app.compensation import get_active_compensation
from app.profile import ACTIVITY_LEVELS, GOALS, SEXES, get_user_profile, save_user_profile, target_for
from app.web import page, render

router = APIRouter()


def _targets() -> dict:
    return {"target": target_for(date.today()), "compensation": get_active_compensation()}


@router.get("/ajustes")
def ajustes(request: Request):
    return page(
        request,
        "ajustes.html",
        profile=get_user_profile(),
        goals=GOALS,
        activity_levels=ACTIVITY_LEVELS,
        sexes=SEXES,
        prefs=preferences.all_prefs(),
        kinds=preferences.KINDS,
        **_targets(),
    )


@router.post("/ajustes")
def save(
    age: Annotated[int, Form(ge=10, le=110)],
    sex: Annotated[str, Form()],
    height_cm: Annotated[float, Form(ge=100, le=250)],
    activity_level: Annotated[str, Form()],
    current_goal: Annotated[str, Form()],
):
    """Saved on every change; answers with the targets that come out of it."""
    if sex not in SEXES or activity_level not in ACTIVITY_LEVELS or current_goal not in GOALS:
        raise HTTPException(status_code=400, detail="Opción no válida")
    save_user_profile(age, sex, height_cm, activity_level, current_goal)
    return HTMLResponse(render("_objetivos.html", saved=True, **_targets()))


def _tastes() -> HTMLResponse:
    return HTMLResponse(render("_gustos.html", prefs=preferences.all_prefs(), kinds=preferences.KINDS))


@router.post("/ajustes/gustos")
def add_taste(kind: str = Form(...), name: str = Form(...)):
    preferences.add(kind, name)
    return _tastes()


@router.post("/ajustes/gustos/{pref_id}/quitar")
def remove_taste(pref_id: int):
    preferences.remove(pref_id)
    return _tastes()
