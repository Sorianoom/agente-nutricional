"""Cache-busting for /static: links carry ?v=<version> so phones never keep an old CSS or JS."""

from pathlib import Path

STATIC = Path(__file__).parent / "static"


def asset_version() -> str:
    """Changes whenever any static file changes (newest modification time)."""
    newest = max((p.stat().st_mtime for p in STATIC.rglob("*") if p.is_file()), default=0)
    return str(int(newest))


def install(templates) -> None:
    templates.env.globals["asset_v"] = asset_version
