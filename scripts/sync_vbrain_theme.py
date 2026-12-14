"""Copy VBrain's design tokens into this app, so both look the same (one UI, two entry points).

VBrain's dashboard (React + Tailwind) defines its look only with CSS variables: four designs (data-theme),
seven accent colours (data-accent) and the glass material. This script reads its index.css and appearance.tsx
and writes:

- app/static/vb-theme.css: the token rules, as plain CSS (no Tailwind needed here);
- app/static/vb-themes.js: the list of designs and colours for the appearance picker.

When VBrain's look changes, run it again and commit the result:

    uv run python -m scripts.sync_vbrain_theme [--dashboard ~/proyectos/VBrain/engine/dashboard]

Our own components (app/static/app.css) use only the variable names, never the colours themselves.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

DEFAULT_DASHBOARD = Path(os.environ.get("VBRAIN_DASHBOARD", "~/proyectos/VBrain/engine/dashboard"))
HEADER = "/* GENERADO por scripts/sync_vbrain_theme.py desde el dashboard de VBrain. No editar a mano. */\n"
STATIC = Path(__file__).resolve().parent.parent / "app" / "static"

# Rules copied as they are: tokens, designs, accents, background and the glass material.
KEEP = re.compile(
    r"^(:root|html\[data-theme|html\[data-accent|\.app-bg|\.glass|\.display|\.brand-text|\.wordmark"
    r"|@media \(prefers-reduced-transparency)"
)


def top_level_rules(css: str) -> list[tuple[str, str]]:
    """Split a stylesheet into (selector or at-rule prelude, body) pairs, keeping nested blocks whole."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    rules, depth, start, prelude_start = [], 0, 0, 0
    for i, ch in enumerate(css):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                prelude = css[prelude_start:start].strip()
                prelude = prelude.rsplit(";", 1)[-1].strip()  # drop @import / @custom-variant lines before it
                rules.append((prelude, css[start + 1 : i].strip()))
                prelude_start = i + 1
    return rules


def build_css(index_css: str) -> str:
    out = []
    for prelude, body in top_level_rules(index_css):
        if prelude == "@theme":
            out.append(f":root {{\n  {body}\n}}")  # Tailwind's @theme tokens are plain custom properties
        elif KEEP.match(prelude):
            out.append(f"{prelude} {{\n  {body}\n}}")
    if not any(p == "@theme" for p, _ in top_level_rules(index_css)):
        raise SystemExit("index.css sin bloque @theme: ¿ha cambiado la estructura del dashboard?")
    return HEADER + "\n\n".join(out) + "\n"


def build_js(appearance_tsx: str) -> str:
    def items(name: str) -> list[dict]:
        block = re.search(rf"export const {name} = \[(.*?)\] as const", appearance_tsx, re.S)
        if not block:
            raise SystemExit(f"appearance.tsx sin {name}")
        found = []
        for obj in re.findall(r"\{([^{}]*)\}", block.group(1)):
            fields = {k: v or b for k, v, b in re.findall(r"(\w+): (?:'([^']*)'|(true|false))", obj)}
            if "light" in fields:
                fields["light"] = fields["light"] == "true"
            found.append(fields)
        return found

    data = {"themes": items("THEMES"), "accents": items("ACCENTS")}
    return HEADER + f"window.VB_APPEARANCE = {json.dumps(data, ensure_ascii=False, indent=2)};\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dashboard", type=Path, default=DEFAULT_DASHBOARD)
    args = parser.parse_args()
    src = args.dashboard.expanduser() / "src"
    STATIC.mkdir(parents=True, exist_ok=True)
    (STATIC / "vb-theme.css").write_text(build_css((src / "index.css").read_text()))
    (STATIC / "vb-themes.js").write_text(build_js((src / "appearance.tsx").read_text()))
    print(f"Tokens de VBrain copiados desde {src}")


if __name__ == "__main__":
    main()
