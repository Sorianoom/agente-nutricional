"""Versioned schema migrations: plain SQL files in db/migrations, applied once each, in order.

Run on app startup and by the tests. A migration and the row that records it share one
transaction, so a failed file leaves nothing half applied.
"""

from pathlib import Path

from app.db import get_connection

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "db" / "migrations"


def pending(applied: set[str]) -> list[Path]:
    return [path for path in sorted(MIGRATIONS_DIR.glob("*.sql")) if path.stem not in applied]


def migrate() -> list[str]:
    """Apply every migration not applied yet. Returns the names applied now."""
    done: list[str] = []
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "CREATE TABLE IF NOT EXISTS schema_version ("
                "name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )
            cur.execute("SELECT name FROM schema_version")
            applied = {row[0] for row in cur.fetchall()}
        conn.commit()
        for path in pending(applied):
            with conn.transaction(), conn.cursor() as cur:
                cur.execute(path.read_text(encoding="utf-8"))
                cur.execute("INSERT INTO schema_version (name) VALUES (%s)", (path.stem,))
            done.append(path.stem)
    return done


if __name__ == "__main__":
    names = migrate()
    print("Migraciones aplicadas:", ", ".join(names) if names else "ninguna (al día)")
