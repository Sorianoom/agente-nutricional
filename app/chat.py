"""Chat with Nutri: conversations stored in Postgres, replies streamed to the browser (SSE).

Each message runs one Agent SDK `query()` with the conversation so far, the in-process tools of
`app.nutri_tools` and nothing else (no Claude Code tools, no project settings). Pending actions
the agent proposes are shown as cards the user confirms or dismisses.
"""

import asyncio
import base64
import json
import tempfile
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import Annotated

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    StreamEvent,
    ToolUseBlock,
    query,
)
from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from markdown_it import MarkdownIt

from app import nutri_tools, preferences
from app.db import get_connection
from app.web import templates

router = APIRouter()
markdown = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable("table")

AGENT_CWD = Path(tempfile.gettempdir()) / "agentenutricional_chat"
HISTORY_MESSAGES = 12
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
PHOTO_MAX_BYTES = 5 * 1024 * 1024
PHOTO_DEFAULT_TEXT = "¿Qué hay en esta foto? Calcula lo que me he comido."
SYSTEM_PROMPT = """Eres Nutri, el asistente de nutrición personal de la app. Hablas en español, \
cercano y breve (1-4 frases salvo que pidan detalle), con listas cortas cuando ayuden. Nunca uses tablas: \
no caben en el móvil.

Reglas:
- Cualquier número sobre el usuario (objetivo, lo comido, lo que queda, su evolución) sale de tus \
herramientas. Si una herramienta no tiene el dato, dilo; no lo inventes.
- Para macros de alimentos usa buscar_alimentos (valores por 100 g) y calcula con los gramos. Busca \
todos los alimentos que necesites en UNA sola llamada (lista textos), nunca uno por llamada.
- Si el usuario cuenta lo que ha comido o quiere apuntarlo, usa proponer_comida. Eso NO guarda nada: \
dile que lo confirme con el botón de la tarjeta. No repitas en el texto los alimentos, gramos ni macros \
que ya salen en la tarjeta: di solo el total y lo que no tengas claro.
- Recetas: si piden una receta o qué cocinar, da un plato real con gramos de cada ingrediente \
que encaje en lo que le queda hoy (hoy + buscar_alimentos para cuadrar los macros). Por defecto, la \
versión rápida: título, minutos, ingredientes con gramos, 3-5 pasos cortos y kcal y macros del plato; \
al final ofrece la receta completa. Si la piden completa o detallada, da pasos detallados, trucos y \
cómo guardarla (nevera, tupper, congelar). Si es una comida del plan de la nutricionista \
(plan_de_hoy), usa exactamente sus alimentos y gramos. Si quiere apuntar el plato, usa proponer_comida.
- Fotos de comida: identifica cada alimento y estima sus gramos tal como se ven en el plato \
(di en una frase lo que no ves claro). Búscalos todos juntos con buscar_alimentos para usar el nombre del \
producto del catálogo en el estado en que está (cocido, crudo, frito…), calcula sus macros y usa \
proponer_comida con la comida que toca por la hora si el usuario no la dice. El usuario puede \
corregir los gramos en la tarjeta antes de confirmar; nada se apunta sin su confirmación.
- Gustos: si el usuario dice que algo no le gusta, que le sienta mal o que le encanta, usa \
proponer_gusto para guardarlo (lo confirma con un botón). Nunca propongas lo que no le gusta ni sus alergias.
- No eres médico: ante síntomas, patologías, embarazo o medicación, recomienda consultar a un \
profesional sanitario.
- Hoy es {today}."""

CONVERSATION_PROMPT = """Conversación hasta ahora:
{history}

Nuevo mensaje del usuario:
{message}"""


# --- storage -------------------------------------------------------------------------------------


def list_sessions() -> list[dict]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, title, updated_at FROM chat_sessions ORDER BY updated_at DESC LIMIT 30")
        return [{"id": r[0], "title": r[1], "updated_at": r[2]} for r in cur.fetchall()]


def create_session() -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO chat_sessions DEFAULT VALUES RETURNING id")
        return cur.fetchone()[0]


def session_exists(session_id: int) -> bool:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM chat_sessions WHERE id = %s", (session_id,))
        return cur.fetchone() is not None


def messages_of(session_id: int) -> list[dict]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, role, content, tools_used, image IS NOT NULL FROM chat_messages"
            " WHERE session_id = %s ORDER BY id",
            (session_id,),
        )
        rows = cur.fetchall()
        cur.execute(
            "SELECT id, message_id, payload, status FROM chat_actions WHERE session_id = %s ORDER BY id",
            (session_id,),
        )
        actions: dict[int, list[dict]] = {}
        for action_id, message_id, payload, status in cur.fetchall():
            actions.setdefault(message_id, []).append({"id": action_id, "status": status, **payload})
    return [
        {
            "id": r[0],
            "role": r[1],
            "content": r[2],
            "html": markdown.render(r[2]) if r[1] == "assistant" else None,
            "tools": [nutri_tools.TOOL_LABELS.get(t, t) for t in r[3]],
            "actions": actions.get(r[0], []),
            "has_image": r[4],
        }
        for r in rows
    ]


def add_message(
    session_id: int,
    role: str,
    content: str,
    tools: list[str] | None = None,
    image: tuple[bytes, str] | None = None,
) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO chat_messages (session_id, role, content, tools_used, image, image_type)"
            " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (
                session_id,
                role,
                content,
                tools or [],
                image[0] if image else None,
                image[1] if image else None,
            ),
        )
        message_id = cur.fetchone()[0]
        if role == "user":
            cur.execute(
                "UPDATE chat_sessions SET updated_at = now(), title = CASE WHEN title = 'Nueva conversación' "
                "THEN left(%s, 60) ELSE title END WHERE id = %s",
                (content, session_id),
            )
        else:
            cur.execute(
                "UPDATE chat_actions SET message_id = %s WHERE session_id = %s AND message_id IS NULL",
                (message_id, session_id),
            )
    return message_id


def build_prompt(history: list[dict], message: str) -> str:
    if not history:
        return message
    lines = []
    for m in history:
        who = "Usuario" if m["role"] == "user" else "Nutri"
        photo = "[foto] " if m.get("has_image") else ""
        lines.append(f"{who}: {photo}{m['content']}")
    return CONVERSATION_PROMPT.format(history="\n".join(lines[-HISTORY_MESSAGES:]), message=message)


# --- agent ---------------------------------------------------------------------------------------


def _with_image(prompt: str, image: tuple[bytes, str]) -> AsyncIterator[dict]:
    """The prompt as one user message carrying the photo (streaming input of the Agent SDK)."""

    async def _messages() -> AsyncIterator[dict]:
        yield {
            "type": "user",
            "message": {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": image[1],
                            "data": base64.b64encode(image[0]).decode(),
                        },
                    },
                    {"type": "text", "text": prompt},
                ],
            },
            "parent_tool_use_id": None,
            "session_id": "default",
        }

    return _messages()


def _tastes_for_prompt() -> str:
    text = preferences.prompt_text()
    return "\n\nGustos del usuario (respetalos en recetas y sugerencias):\n" + text if text else ""


async def run_agent(
    session_id: int, prompt: str, image: tuple[bytes, str] | None = None
) -> AsyncIterator[dict]:
    """Stream one reply: {"type": "delta", "text"}, {"type": "tool", "name"} and a final
    {"type": "result", "text", "error"}. Tests replace this function."""
    AGENT_CWD.mkdir(parents=True, exist_ok=True)
    options = ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT.format(today=date.today().strftime("%A %d/%m/%Y")) + _tastes_for_prompt(),
        mcp_servers={nutri_tools.SERVER: nutri_tools.build_server(session_id)},
        tools=[],
        allowed_tools=nutri_tools.tool_names(),
        setting_sources=[],
        cwd=str(AGENT_CWD),
        include_partial_messages=True,
        max_turns=8,
    )
    messages = query(prompt=_with_image(prompt, image) if image else prompt, options=options)
    try:
        async for message in messages:
            if isinstance(message, StreamEvent):
                delta = message.event.get("delta", {})
                if message.event.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                    yield {"type": "delta", "text": delta["text"]}
            elif isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, ToolUseBlock):
                        yield {"type": "tool", "name": block.name.rsplit("__", 1)[-1]}
            elif isinstance(message, ResultMessage):
                yield {"type": "result", "text": message.result or "", "error": message.is_error}
    finally:
        await messages.aclose()


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


KEEPALIVE_SECONDS = 10


async def _answer(
    session_id: int, history: list[dict], text: str, image: tuple[bytes, str] | None, events: asyncio.Queue
) -> None:
    """Run the agent and store its reply. Runs on its own: a dropped connection (a phone on 5G,
    the screen locking) must not lose the answer. Events also go to the queue for live streaming."""
    streamed, tools, final, failed = "", [], None, False
    try:
        prompt = build_prompt(history, text)
        # Only photo messages pass the image (keeps run_agent's simple form for text).
        agent = run_agent(session_id, prompt, image) if image else run_agent(session_id, prompt)
        async for event in agent:
            if event["type"] == "delta":
                streamed += event["text"]
                events.put_nowait(event)
            elif event["type"] == "tool":
                tools.append(event["name"])
                label = nutri_tools.TOOL_LABELS.get(event["name"], event["name"])
                events.put_nowait({"type": "tool", "label": label})
            elif event["type"] == "result":
                final, failed = event["text"], event["error"]
    except Exception:  # noqa: BLE001 - any SDK/CLI failure becomes a visible message, not a 500
        failed = True
    answer = (final or streamed).strip()
    if failed or not answer:
        answer = "No he podido responder ahora mismo (puede que se haya agotado la cuota). Prueba en un rato."
    add_message(session_id, "assistant", answer, tools)
    message = messages_of(session_id)[-1]
    html = templates.get_template("_chat_message.html").render({"m": message})
    events.put_nowait({"type": "done", "html": html})


_RUNNING: set[asyncio.Task] = set()


async def reply_stream(
    session_id: int, text: str, image: tuple[bytes, str] | None = None
) -> AsyncIterator[str]:
    history = messages_of(session_id)
    add_message(session_id, "user", text, image=image)
    events: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(_answer(session_id, history, text, image, events))
    _RUNNING.add(task)  # keep a reference so it finishes even if the client goes away
    task.add_done_callback(_RUNNING.discard)
    while True:
        try:
            event = await asyncio.wait_for(events.get(), timeout=KEEPALIVE_SECONDS)
        except TimeoutError:
            yield ": sigo pensando\n\n"  # SSE comment: keeps proxies and phones from closing the stream
            continue
        yield _sse(event)
        if event["type"] == "done":
            return


# --- routes --------------------------------------------------------------------------------------


@router.get("/chat")
def chat_latest():
    sessions = list_sessions()
    session_id = sessions[0]["id"] if sessions else create_session()
    return RedirectResponse(f"/chat/{session_id}", status_code=303)


@router.post("/chat/nueva")
def chat_new():
    return RedirectResponse(f"/chat/{create_session()}", status_code=303)


@router.get("/chat/{session_id}")
def chat_page(request: Request, session_id: int):
    if not session_exists(session_id):
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    template = templates.get_template("chat.html")
    return HTMLResponse(
        template.render(
            {
                "request": request,
                "session_id": session_id,
                "sessions": list_sessions(),
                "messages": messages_of(session_id),
            }
        )
    )


@router.post("/chat/{session_id}/mensajes")
async def chat_send(
    session_id: int,
    texto: Annotated[str, Form()] = "",
    foto: Annotated[UploadFile | None, File()] = None,
):
    image = None
    if foto is not None and foto.filename:
        if foto.content_type not in PHOTO_TYPES:
            raise HTTPException(status_code=400, detail="La foto tiene que ser JPEG, PNG, WebP o GIF")
        data = await foto.read()
        if not data or len(data) > PHOTO_MAX_BYTES:
            raise HTTPException(status_code=400, detail="La foto ocupa demasiado (máximo 5 MB)")
        image = (data, foto.content_type)
    text = texto.strip() or (PHOTO_DEFAULT_TEXT if image else "")
    if not text or len(text) > 2000:
        raise HTTPException(status_code=400, detail="Escribe un mensaje (máximo 2000 caracteres)")
    if not session_exists(session_id):
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    return StreamingResponse(
        reply_stream(session_id, text, image),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/chat/{session_id}/ultimo")
def chat_last(session_id: int):
    """The newest message, so the page can pick up a reply whose stream was cut."""
    messages = messages_of(session_id)
    if not messages:
        return {"id": None, "role": None, "html": ""}
    last = messages[-1]
    html = templates.get_template("_chat_message.html").render({"m": last})
    return {"id": last["id"], "role": last["role"], "html": html}


@router.get("/chat/fotos/{message_id}")
def chat_photo(message_id: int):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT image, image_type FROM chat_messages WHERE id = %s", (message_id,))
        row = cur.fetchone()
    if row is None or row[0] is None:
        raise HTTPException(status_code=404, detail="Foto no encontrada")
    return Response(
        content=bytes(row[0]), media_type=row[1], headers={"Cache-Control": "private, max-age=86400"}
    )


@router.post("/chat/acciones/{action_id}/confirmar")
async def action_confirm(request: Request, action_id: int):
    # The card lets the user fix the grams (g0, g1…) before logging; 0 drops that food.
    form = await request.form()
    grams = {int(k[1:]): float(v) for k, v in form.items() if k[:1] == "g" and k[1:].isdigit() and v != ""}
    done = nutri_tools.confirm_action(action_id, grams)
    if done is None:
        return HTMLResponse('<p class="action-status">Esta propuesta ya no está pendiente.</p>')
    if done.get("type") == "taste":
        label = preferences.KINDS[done["taste_kind"]]
        return HTMLResponse(f'<p class="action-status good">Guardado en «{label}» ✓</p>')
    return HTMLResponse(f'<p class="action-status good">Apuntado en {done["meal"]} ✓</p>')


@router.post("/chat/acciones/{action_id}/descartar")
def action_dismiss(action_id: int):
    nutri_tools.dismiss_action(action_id)
    return HTMLResponse('<p class="action-status">Descartado.</p>')
