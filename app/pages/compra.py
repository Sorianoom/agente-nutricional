"""«Compra»: the shopping list, one supermarket aisle at a time."""

import json

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from app import shopping
from app.web import page, render

router = APIRouter()


def _compra_render(template: str, **context) -> str:
    helpers = {name: getattr(shopping, name) for name in ("eur", "weight", "size_text", "short_name")}
    return render(template, **helpers, **context)


def _compra_body() -> str:
    return _compra_render("_compra_body.html", shop=shopping.build_list())


@router.get("/compra")
def compra_page(request: Request):
    return page(request, "compra.html", body=_compra_body())


@router.post("/compra/dia")
def compra_add_day(state: str = Form(...)):
    """«A la compra» from a proposal: its dishes as they are on screen."""
    meals = json.loads(state)["meals"]
    shopping.add_day("Día generado: " + " · ".join(m["title"] for m in meals), meals)
    return HTMLResponse('<a class="btn soft" href="/compra">Ver la compra</a>')


@router.get("/compra/dias")
def compra_days():
    """Panel «Días»: which days the list covers."""
    shop = shopping.build_list(refresh=False)
    return HTMLResponse(_compra_render("_compra_dias.html", days=shopping.day_rows(), shop=shop))


@router.post("/compra/plan")
def compra_add_plan(desde: str = Form("")):
    """The plan's week. From «Comer» it takes you to the list; from the list, it refreshes it."""
    shopping.add_plan_week()
    if desde == "comer":
        return Response(headers={"HX-Redirect": "/compra"})
    return HTMLResponse(_compra_body())


@router.post("/compra/{day_id}/activar")
def compra_day_active(day_id: int, active: bool = Form(...)):
    shopping.set_day_active(day_id, active)
    return HTMLResponse(_compra_body())


@router.post("/compra/{day_id}/quitar")
def compra_remove_day(day_id: int):
    shopping.remove_day(day_id)
    return HTMLResponse(_compra_body())


@router.post("/compra/vaciar")
def compra_clear():
    shopping.clear()
    return HTMLResponse(_compra_body())


@router.get("/compra/producto")
def compra_product(key: str):
    """Panel of one line: packages, why it was replaced and other Mercadona products to pick."""
    line = shopping.find_line(shopping.build_list(refresh=False), key)
    if line is None:
        raise HTTPException(status_code=404, detail="Ese producto ya no está en la lista")
    return HTMLResponse(
        _compra_render("_compra_producto.html", li=line, alternatives=shopping.alternatives(line))
    )


@router.post("/compra/elegir")
def compra_choose(key: str = Form(...), food_id: int = Form(...)):
    shopping.choose(key, food_id)
    return HTMLResponse(_compra_body())


@router.post("/compra/cantidad")
def compra_packages(key: str = Form(...), packages: int = Form(...)):
    shopping.set_packages(key, packages)
    return HTMLResponse(_compra_body())


@router.post("/compra/tachar", status_code=204)
def compra_check(key: str = Form(...), checked: bool = Form(...)):
    """The page is already updated on the phone: only store it."""
    shopping.set_checked(key, checked)
    return Response(status_code=204)


@router.get("/compra/buscar")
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


@router.post("/compra/anadir")
def compra_add_product(food_id: int = Form(...)):
    shopping.add_manual(food_id)
    return HTMLResponse(_compra_body())
