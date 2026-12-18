"""Chat with Nutri: conversations stored in Postgres, replies streamed to the browser (SSE).

Each message runs one Agent SDK `query()` with the conversation so far, the in-process tools of
`app.nutri_tools` and nothing else (no Claude Code tools, no project settings). Pending actions
the agent proposes are shown as cards the user confirms or dismisses.
"""

import json
import tempfile
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    StreamEvent,
    ToolUseBlock,
    query,
)
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from markdown_it import MarkdownIt

from app import nutri_tools
from app.db import get_connection

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
markdown = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable("table")

AGENT_CWD = Path(tempfile.gettempdir()) / "agentenutricional_chat"
HISTORY_MESSAGES = 12
SYSTEM_PROMPT = """Eres Nutri, el asistente de nutrición personal de la app. Hablas en español, \
cercano y breve (2-6 frases salvo que pidan detalle), con listas o tablas cortas cuando ayuden.

Reglas:
- Cualquier número sobre el usuario (objetivo, lo comido, lo que queda, su evolución) sale de tus \
herramientas. Si una herramienta no tiene el dato, dilo; no lo inventes.
- Para macros de alimentos usa buscar_alimentos (valores por 100 g) y calcula con los gramos.
- Si el usuario cuenta lo que ha comido o quiere apuntarlo, usa proponer_comida. Eso NO guarda nada: \
dile que lo confirme con el botón de la tarjeta.
- Recetas: si piden una receta o qué cocinar, da un plato real con gramos de cada ingrediente \
que encaje en lo que le queda hoy (hoy + buscar_alimentos para cuadrar los macros). Por defecto, la \
versión rápida: título, minutos, ingredientes con gramos, 3-5 pasos cortos y kcal y macros del plato; \
al final ofrece la receta completa. Si la piden completa o detallada, da pasos detallados, trucos y \
cómo guardarla (nevera, tupper, congelar). Si es una comida del plan de la nutricionista \
(plan_de_hoy), usa exactamente sus alimentos y gramos. Si quiere apuntar el plato, usa proponer_comida.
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
            "SELECT id, role, content, tools_used FROM chat_messages WHERE session_id = %s ORDER BY id",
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
        }
        for r in rows
    ]


def add_message(session_id: int, role: str, content: str, tools: list[str] | None = None) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO chat_messages (session_id, role, content, tools_used) VALUES (%s, %s, %s, %s) "
            "RETURNING id",
            (session_id, role, content, tools or []),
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
    lines = [f"{'Usuario' if m['role'] == 'user' else 'Nutri'}: {m['content']}" for m in history]
    return CONVERSATION_PROMPT.format(history="\n".join(lines[-HISTORY_MESSAGES:]), message=message)


# --- agent ---------------------------------------------------------------------------------------


async def run_agent(session_id: int, prompt: str) -> AsyncIterator[dict]:
    """Stream one reply: {"type": "delta", "text"}, {"type": "tool", "name"} and a final
    {"type": "result", "text", "error"}. Tests replace this function."""
    AGENT_CWD.mkdir(parents=True, exist_ok=True)
    options = ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT.format(today=date.today().strftime("%A %d/%m/%Y")),
        mcp_servers={nutri_tools.SERVER: nutri_tools.build_server(session_id)},
        tools=[],
        allowed_tools=nutri_tools.tool_names(),
        setting_sources=[],
        cwd=str(AGENT_CWD),
        include_partial_messages=True,
        max_turns=8,
    )
    messages = query(prompt=prompt, options=options)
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


async def reply_stream(session_id: int, text: str) -> AsyncIterator[str]:
    history = messages_of(session_id)
    add_message(session_id, "user", text)
    streamed, tools, final, failed = "", [], None, False
    try:
        async for event in run_agent(session_id, build_prompt(history, text)):
            if event["type"] == "delta":
                streamed += event["text"]
                yield _sse(event)
            elif event["type"] == "tool":
                tools.append(event["name"])
                yield _sse(
                    {"type": "tool", "label": nutri_tools.TOOL_LABELS.get(event["name"], event["name"])}
                )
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
    yield _sse({"type": "done", "html": html})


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
async def chat_send(session_id: int, texto: str = Form(...)):
    text = texto.strip()
    if not text or len(text) > 2000:
        raise HTTPException(status_code=400, detail="Escribe un mensaje (máximo 2000 caracteres)")
    if not session_exists(session_id):
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    return StreamingResponse(
        reply_stream(session_id, text),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/chat/acciones/{action_id}/confirmar")
def action_confirm(action_id: int):
    done = nutri_tools.confirm_action(action_id)
    if done is None:
        return HTMLResponse('<p class="action-status">Esta propuesta ya no está pendiente.</p>')
    return HTMLResponse(f'<p class="action-status good">Apuntado en {done["meal"]} ✓</p>')


@router.post("/chat/acciones/{action_id}/descartar")
def action_dismiss(action_id: int):
    nutri_tools.dismiss_action(action_id)
    return HTMLResponse('<p class="action-status">Descartado.</p>')
