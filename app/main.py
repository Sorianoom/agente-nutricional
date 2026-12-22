from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import chat, jobs
from app.migrate import migrate
from app.pages import ajustes, comer, compra, hoy, progreso


@asynccontextmanager
async def lifespan(_: FastAPI):
    await anyio.to_thread.run_sync(migrate)
    yield


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
for module in (hoy, comer, chat, compra, progreso, ajustes, jobs):
    app.include_router(module.router)


# Pages of earlier versions, for old links and bookmarks.
MOVED = {
    "/registrar-comida": "/chat",
    "/corregir": "/",
    "/generar-dieta": "/comer?ver=proponme",
    "/antojo": "/comer?ver=proponme",
    "/evolucion": "/progreso",
    "/medidas": "/progreso",
    "/perfil": "/ajustes",
    "/macros": "/ajustes",
    "/gustos": "/ajustes",
    "/mas": "/ajustes",
}


def _moved(request: Request):
    return RedirectResponse(MOVED[request.url.path], 301)


for old in MOVED:
    app.add_api_route(old, _moved, include_in_schema=False)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    # Served from the root so its scope covers the whole app.
    return FileResponse(
        "app/static/sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"}
    )


@app.get("/manifest.webmanifest", include_in_schema=False)
def web_manifest():
    return FileResponse("app/static/manifest.webmanifest", media_type="application/manifest+json")
