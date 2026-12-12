import re
import sys
import tempfile
from pathlib import Path

import anyio
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query
from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db import get_connection  # noqa: E402

PDF_DIR = Path(__file__).resolve().parent.parent / "pdfs" / "dietas"

# cwd fuera del proyecto: evita heredar hooks/skills de Claude Code de este
# repo, que si no multiplican por ~9x los tokens de cada llamada.
AGENT_CWD = Path(tempfile.gettempdir()) / "agentenutricional_pdf_extraction"

DIET_SCHEMA = {
    "type": "object",
    "properties": {
        "valid_from": {"type": "string", "format": "date"},
        "valid_to": {"anyOf": [{"type": "string", "format": "date"}, {"type": "null"}]},
        "meals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "day_label": {"type": "string"},
                    "meal_name": {"type": "string"},
                    "food_item": {"type": "string"},
                    "quantity_grams": {"type": "number"},
                },
                "required": [
                    "day_label",
                    "meal_name",
                    "food_item",
                    "quantity_grams",
                ],
                "additionalProperties": False,
            },
        },
    },
    "required": ["valid_from", "valid_to", "meals"],
    "additionalProperties": False,
}


def pdf_text(pdf_path: Path) -> str:
    # Se pasa el texto y no el PDF: con Read el agente recibe tambien las
    # imagenes, el mensaje supera 1 MB y el SDK lo rechaza. Ademas gasta menos.
    reader = PdfReader(pdf_path)
    pages = (page.extract_text(extraction_mode="layout") for page in reader.pages)
    return "\n".join(re.sub(r"[ \t]{2,}", "  ", re.sub(r"\n\s*\n+", "\n", page)) for page in pages)


def extract_diet(pdf_path: Path) -> dict:
    AGENT_CWD.mkdir(parents=True, exist_ok=True)
    options = ClaudeAgentOptions(
        system_prompt=(
            "Eres un extractor de datos de planes dieteticos. Devuelve solo los "
            "datos pedidos segun el schema, sin inventar nada."
        ),
        max_turns=3,
        cwd=str(AGENT_CWD),
        setting_sources=[],
        tools=[],
        output_format={"type": "json_schema", "schema": DIET_SCHEMA},
    )
    prompt = (
        "Este es el texto de un plan dietetico semanal. Extrae cada INGREDIENTE "
        "(no el nombre del plato) con sus gramos, para cada dia y comida. "
        "day_label: 'Dia 1'..'Dia 7'. meal_name en minusculas: desayuno, "
        "media manana, comida, merienda o cena. Omite especias sin cantidad "
        "relevante solo si no traen gramos. valid_from es la fecha del plan "
        "(YYYY-MM-DD); si no hay fecha de fin, valid_to es null.\n\n"
        f'<plan archivo="{pdf_path.name}">\n{pdf_text(pdf_path)}\n</plan>'
    )

    async def _run() -> dict:
        async for message in query(prompt=prompt, options=options):
            if isinstance(message, ResultMessage):
                if message.is_error or message.structured_output is None:
                    raise RuntimeError(f"Extraccion fallida para {pdf_path}: {message.result}")
                return message.structured_output
        raise RuntimeError(f"Sin respuesta del agente para {pdf_path}")

    return anyio.run(_run)


def save_diet(pdf_filename: str, data: dict) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                INSERT INTO diet_versions (source_pdf_filename, valid_from, valid_to)
                VALUES (%s, %s, %s)
                RETURNING id
                """,
            (pdf_filename, data["valid_from"], data["valid_to"]),
        )
        diet_version_id = cur.fetchone()[0]
        cur.executemany(
            """
                INSERT INTO diet_meals
                    (diet_version_id, day_label, meal_name, food_item, quantity_grams)
                VALUES (%s, %s, %s, %s, %s)
                """,
            [
                (
                    diet_version_id,
                    meal["day_label"],
                    meal["meal_name"],
                    meal["food_item"],
                    meal["quantity_grams"],
                )
                for meal in data["meals"]
            ],
        )
    return diet_version_id


def already_ingested() -> set[str]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT DISTINCT source_pdf_filename FROM diet_versions")
        return {row[0] for row in cur.fetchall()}


def main(pdf_dir: Path = PDF_DIR) -> None:
    done = already_ingested()
    for pdf_path in sorted(pdf_dir.glob("*.pdf")):
        if pdf_path.name in done:
            print(f"{pdf_path.name}: ya importado, se salta")
            continue
        try:
            data = extract_diet(pdf_path)
            saved = save_diet(pdf_path.name, data)
            print(f"{pdf_path.name}: version {saved}, {len(data['meals'])} comidas")
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR procesando {pdf_path.name}: {exc}")


if __name__ == "__main__":
    main()
