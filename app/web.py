"""Templates shared by every page, with the filters and helpers they use."""

from datetime import date

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app import assets
from app.food_icons import icon_for

MONTHS_SHORT = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def short_date(day: date) -> str:
    return f"{day.day} {MONTHS_SHORT[day.month - 1]}"


def number_es(value: float | None, decimals: int = 1) -> str:
    """1234.5 → «1.234,5» (Spanish separators)."""
    if value is None:
        return "—"
    return f"{value:,.{decimals}f}".translate(str.maketrans(",.", ".,"))


def whole(value: float | None) -> str:
    return number_es(value, 0)


templates = Jinja2Templates(directory="app/templates")
assets.install(templates)
templates.env.filters["num"] = number_es
templates.env.filters["whole"] = whole
templates.env.globals["food_icon"] = icon_for


def render(template: str, **context) -> str:
    return templates.get_template(template).render(context)


def page(request: Request, template: str, **context) -> HTMLResponse:
    return HTMLResponse(render(template, request=request, **context))
