"""Long tasks (Generar dieta, Antojo, Cambiar comida) run in a thread and report their steps.

The page starts a job and listens to /trabajos/{id} (server-sent events): each step Claude or the
app takes shows up live, and the result HTML arrives at the end. Jobs live in memory; they are
short and per-user, so nothing needs to survive a restart.
"""

import asyncio
import json
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

router = APIRouter()

KEEP_SECONDS = 15 * 60
POLL_SECONDS = 0.25
KEEPALIVE_SECONDS = 10

Progress = Callable[..., None]


def no_progress(*_args, **_kwargs) -> None:
    """Default for code that runs without a page watching (tests, scripts)."""


class Job:
    def __init__(self) -> None:
        self.id = uuid.uuid4().hex
        self.events: list[dict] = []
        self.done = False
        self.started = time.monotonic()

    def step(self, text: str, detail: str = "", level: str = "info") -> None:
        """A new step: the previous one is finished. level: info | warn | ok."""
        self.events.append({"type": "step", "text": text, "detail": detail, "level": level})

    def finish(self, html: str) -> None:
        self.events.append({"type": "done", "html": html})
        self.done = True


_JOBS: dict[str, Job] = {}


def start(work: Callable[[Job], str]) -> Job:
    """Run work(job) -> html in a thread. Errors become a readable message, never a dead spinner."""
    _forget_old()
    job = Job()
    _JOBS[job.id] = job

    def run() -> None:
        try:
            html = work(job)
        except Exception as error:  # noqa: BLE001 - the page must always get an ending
            job.step("Algo ha fallado", str(error)[:300], level="warn")
            html = (
                '<div class="card"><p><span class="badge bad">No se pudo terminar</span> '
                "Claude no respondió a tiempo o hubo un error. Prueba otra vez en un rato.</p></div>"
            )
        job.finish(html)

    threading.Thread(target=run, daemon=True).start()
    return job


def _forget_old() -> None:
    now = time.monotonic()
    for job_id in [k for k, j in _JOBS.items() if j.done and now - j.started > KEEP_SECONDS]:
        _JOBS.pop(job_id, None)


async def _stream(job: Job) -> AsyncIterator[str]:
    sent, quiet = 0, 0.0
    while True:
        while sent < len(job.events):
            event = job.events[sent]
            sent += 1
            quiet = 0.0
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            if event["type"] == "done":
                return
        await asyncio.sleep(POLL_SECONDS)
        quiet += POLL_SECONDS
        if quiet >= KEEPALIVE_SECONDS:
            quiet = 0.0
            yield ": sigo\n\n"


@router.get("/trabajos/{job_id}")
async def job_events(job_id: str):
    """Every step from the start (so a reconnect catches up), then the result."""
    job = _JOBS.get(job_id)
    if job is None:
        gone = {
            "type": "done",
            "html": '<div class="card"><p>Ese cálculo ya no está. Vuelve a lanzarlo.</p></div>',
        }
        return StreamingResponse(
            iter([f"data: {json.dumps(gone, ensure_ascii=False)}\n\n"]), media_type="text/event-stream"
        )
    return StreamingResponse(
        _stream(job),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
