"""Draw the food tiles (inflated icon on a porcelain cushion) as WebP files in app/static/food.

They are drawn once with Chrome because Safari renders SVG lighting filters blurry on the phone.
Run after adding a food here (and mapping its name in app/food_icons.py):

    uv run --with pillow python -m scripts.food_tiles
"""

# ruff: noqa: E501
import math
import subprocess
import tempfile
from pathlib import Path

OUT = Path("app/static/food")
CELL, SCALE, COLUMNS = 80, 3, 8

# name: (shape, colour, detail, detail colour) on a 24 × 24 grid
FOODS = {
    "tomato": (
        "M12 6c5 0 8 3 8 7s-3.5 7-8 7-8-3-8-7 3-7 8-7z",
        "#ff4a3a",
        "M12 8l-4-2 3-.4L12 3l1 2.6 3 .4z",
        "#2fb058",
    ),
    "onion": (
        "M12 5c2 3 7 4 7 9 0 3.5-3 6-7 6s-7-2.5-7-6c0-5 5-6 7-9z",
        "#e9b26a",
        "M11.3 2.5h1.4V7h-1.4z",
        "#b9772f",
    ),
    "broccoli": (
        "M6 13a3.6 3.6 0 0 1 .5-6.5A5 5 0 0 1 16 5a4 4 0 0 1 2.5 7.5c-1 1.5-3 1.5-4 1H9c-1 .6-2.3.4-3-.5z",
        "#2ec264",
        "M10 13.5h4l1 7H9z",
        "#128a40",
    ),
    "potato": (
        "M7 7c3-3 8-2 11 1s3 7 0 9-9 3-12 0-2-7 1-10z",
        "#e6aa5c",
        "M9 10h1.5v1.5H9zM14 12h1.5v1.5H14zM10.500 15H12v1.500h-1.500z",
        "#ab7230",
    ),
    "banana": (
        "M5 4.500c1 7 6 11 14 11l1 2.500c-10 2-17-4-17.500-13z",
        "#ffcd1f",
        "M2.500 3h3v2.500h-3z",
        "#8a5a12",
    ),
    "carrot": (
        "M8 9c2.500-2 7 1 6 4.500C12.500 17 8 20 4.500 20.500 4 16 5.500 11 8 9z",
        "#ff8a2b",
        "M13 9.500c0-3 2-5.500 4-6.500.2 1.800 0 3-.6 4 1.300-.6 2.600-.7 4-.3-1.400 2-3.600 3-7.400 2.800z",
        "#2fb058",
    ),
    "leaf": (
        "M4 20C3 10 9 4 20 4c1 11-5 17-14 15z",
        "#2ec264",
        "M5 20.500L15 9l.8.8L6.200 21z",
        "#128a40",
    ),
    "pepper": (
        "M7 8c2-1.500 8-1.500 10 0 2.500 3 0 12-3 12-1 0-1.500-.5-2-.5s-1 .5-2 .5c-3 0-5.500-9-3-12z",
        "#ff4a3a",
        "M11 7.500V4l2.500-1 .5 1.300-1.200.7v2.500z",
        "#2fb058",
    ),
    "apple": (
        "M12 8c2-2 8-1.500 8 4.500S15.500 21 14 21c-1 0-1-.5-2-.5s-1 .5-2 .5c-1.500 0-6-2.500-6-8.500S10 6 12 8z",
        "#ff5147",
        "M12 7c0-2.500 1.500-4 3.500-4 0 2.500-1.500 4-3.500 4z",
        "#2fb058",
    ),
    "fish": (
        "M3 12c3-5 10-6 14-1l4-3v8l-4-3c-4 5-11 4-14-1z",
        "#ff8568",
        "M7.200 10.400a1 1 0 1 1 0 2 1 1 0 0 1 0-2z",
        "#3a1712",
    ),
    "meat": (
        "M6 8c3-4 11-4 13 1s-2 10-7 10S3 12 6 8z",
        "#ff7a7a",
        "M10.500 9.500a2.800 2.200 0 1 1 0 4.400 2.800 2.200 0 0 1 0-4.400z",
        "#ffe6e1",
    ),
    "ham": (
        "M12 5c5 0 8.5 3 8.5 7s-3.5 7-8.5 7-8.5-3-8.5-7S7 5 12 5z",
        "#ff8b9b",
        "M12 7c4 0 6.5 2.2 6.5 5s-2.5 5-6.5 5-6.5-2.2-6.5-5S8 7 12 7z",
        "#ffe3e7",
    ),
    "cheese": (
        "M3 13L16 5c3 1 5 4 5 8zM3 14.500h18V19H3z",
        "#ffca38",
        "M8 15.800a1 1 0 1 1 0 2 1 1 0 0 1 0-2zM15 8.500a1.200 1.200 0 1 1 0 2.400 1.200 1.200 0 0 1 0-2.400z",
        "#e39b10",
    ),
    "egg": (
        "M12 3c4 0 7 6 7 10.500S16 21 12 21s-7-3-7-7.500S8 3 12 3z",
        "#ffe9c7",
        "M9.500 7.500c-1.200 1.500-2 3.500-2 5h1.300c0-1.500.6-3 1.600-4.300z",
        "#ffffff",
    ),
    "milk": (
        "M8 3h8v3l2 4v11H6V10l2-4z",
        "#69a9ff",
        "M6 12.500h12v5H6z",
        "#eaf3ff",
    ),
    "yogurt": (
        "M5 7h14l-2 14H7z",
        "#69a9ff",
        "M4 4.500h16V7.500H4z",
        "#2c6ce0",
    ),
    "bread": (
        "M4 9c0-3 3-4 8-4s8 1 8 4c0 1.500-1 2-1.500 2.300V19h-13v-7.700C5 11 4 10.500 4 9z",
        "#eda34a",
        "M7.500 10.500h9V17h-9z",
        "#ffe3b3",
    ),
    "grain": (
        "M6 4h12l-1 3 2 13H5L7 7z",
        "#ff9d3c",
        "M8.500 11h7v5h-7z",
        "#fff3e0",
    ),
    "rice": (
        "M6 4h12l-1 3 2 13H5L7 7z",
        "#4b8eff",
        "M8.500 11h7v5h-7z",
        "#edf4ff",
    ),
    "pasta": (
        "M6 4h12l-1 3 2 13H5L7 7z",
        "#f4bb1c",
        "M8.500 11h7v5h-7z",
        "#fff6d0",
    ),
    "bottle": (
        "M10 2h4v4c2 1.500 3 3 3 6v9H7v-9c0-3 1-4.500 3-6z",
        "#f4bb1c",
        "M7 13h10v4.500H7z",
        "#fff6d0",
    ),
    "can": (
        "M6 4.500h12v15H6z",
        "#ff6a55",
        "M6 9.500h12v5.500H6z",
        "#ffe6df",
    ),
    "jar": (
        "M7 7h10v13H7z",
        "#cf8f4e",
        "M8 3.500h8V7H8z",
        "#8a5426",
    ),
    "garlic": (
        "M12 4c1 3 7 5 7 10 0 4-3 6-7 6s-7-2-7-6c0-5 6-7 7-10z",
        "#efe3d0",
        "M11.5 9h1v11h-1zM8 12l.9.3c-.8 2.300-.6 4.700.3 6.900l-.9.2c-1.200-2.400-1.300-5-.3-7.400z",
        "#c2a987",
    ),
    "zucchini": (
        "M4 17C8 16 14 10 17 5l4 3.500C18 15 11 21 6 21c-2 0-3-3-2-4z",
        "#45b254",
        "M17 5l1.500-2.500 3.500 3L21 8.500z",
        "#1a7a34",
    ),
    "gpepper": (
        "M7 8c2-1.500 8-1.500 10 0 2.500 3 0 12-3 12-1 0-1.500-.5-2-.5s-1 .5-2 .5c-3 0-5.500-9-3-12z",
        "#35c46b",
        "M11 7.500V4l2.500-1 .5 1.300-1.200.7v2.500z",
        "#1a8f47",
    ),
    "tub": (
        "M5 8h14l-1.500 12h-11z",
        "#35c46b",
        "M4 5h16v3H4z",
        "#1a8f47",
    ),
    "choc": (
        "M5 3h14v18H5z",
        "#80492f",
        "M7 5h4v4H7zM13 5h4v4h-4zM7 10.5h4v4H7zM13 10.5h4v4h-4z",
        "#bd8059",
    ),
    "avocado": (
        "M12 1.500c3 0 4 3.500 5 6.500 1 2.600 3 4.300 3 7.500a8 7.500 0 0 1-16 0c0-3.200 2-4.900 3-7.500 1-3 2-6.500 5-6.500z",
        "#6cc04f",
        "M8.700 15.500a3.300 3.300 0 1 0 6.600 0 3.300 3.300 0 1 0-6.600 0z",
        "#8a5426",
    ),
    "kiwi": (
        "M2.500 12a9.500 8.500 0 1 0 19 0 9.500 8.500 0 1 0-19 0z",
        "#8ccf4d",
        "M9 12a3 2.300 0 1 0 6 0 3 2.300 0 1 0-6 0z",
        "#f3f8dc",
    ),
    "bowl": (
        "M3 11h18c0 4-2.500 7-6 8.300V21H9v-1.700C5.500 18 3 15 3 11z",
        "#ff9d3c",
        "M9 3.500c1.500 1.200-1 2.800.4 4.500h-1.300c-1.300-1.700 1-3-.3-4.500zM14.500 3.500c1.500 1.200-1 2.800.4 4.500h-1.300c-1.300-1.700 1-3-.3-4.500z",
        "#c3cad6",
    ),
}

FILTERS = """<filter id="b5" x="-40%" y="-40%" width="180%" height="180%">
<feGaussianBlur stdDeviation="7">
</feGaussianBlur>
</filter>
<filter id="b2" x="-60%" y="-150%" width="220%" height="400%">
<feGaussianBlur stdDeviation="2.4">
</feGaussianBlur>
</filter>
<filter id="b1" x="-40%" y="-40%" width="180%" height="180%">
<feGaussianBlur stdDeviation="1.3">
</feGaussianBlur>
</filter>
<filter id="puff" x="-20%" y="-20%" width="140%" height="140%" color-interpolation-filters="sRGB">
<feGaussianBlur in="SourceAlpha" stdDeviation="1.5" result="b">
</feGaussianBlur>
<feDiffuseLighting in="b" surfaceScale="4.5" diffuseConstant="1.15" lighting-color="#ffffff" result="d">
<feDistantLight azimuth="250" elevation="58">
</feDistantLight>
</feDiffuseLighting>
<feComposite in="SourceGraphic" in2="d" operator="arithmetic" k1="0.62" k2="0.44" k3="0" k4="0" result="l">
</feComposite>
<feSpecularLighting in="b" surfaceScale="4.5" specularConstant="0.7" specularExponent="34" lighting-color="#ffffff" result="s">
<feDistantLight azimuth="250" elevation="52">
</feDistantLight>
</feSpecularLighting>
<feGaussianBlur in="s" stdDeviation="0.25" result="sb">
</feGaussianBlur>
<feComposite in="l" in2="SourceAlpha" operator="in" result="l2">
</feComposite>
<feComposite in="sb" in2="SourceAlpha" operator="in" result="s2">
</feComposite>
<feMerge>
<feMergeNode in="l2">
</feMergeNode>
<feMergeNode in="s2">
</feMergeNode>
</feMerge>
</filter>"""


def squircle() -> str:
    points = []
    for step in range(72):
        angle = step / 72 * 2 * math.pi
        x, y = math.cos(angle), math.sin(angle)
        points.append(
            f"{50 + 49.5 * math.copysign(abs(x) ** 0.5, x):.1f} {50 + 49.5 * math.copysign(abs(y) ** 0.5, y):.1f}"
        )
    return "M" + "L".join(points) + "Z"


def tile(name: str, off: bool) -> str:
    """off: the same food in glossy black, for a meal not eaten yet."""
    shape, colour, detail, detail_colour = FOODS[name]
    base, shade, shine = "#eef1f6", "#8493ad", 1
    if off:
        colour, detail_colour, base, shade, shine = "#5c5c5c", "#777777", "#2c2c2c", "#000000", 0.3
    path = squircle()
    return f"""<svg viewBox="0 0 100 100" width="{CELL}" height="{CELL}"><g clip-path="url(#sq)">
<rect width="100" height="100" fill="{base}"/>
<path d="{path}" transform="translate(7 -13)" fill="none" stroke-width="20" stroke="{shade}" stroke-opacity=".62" filter="url(#b5)"/>
<path d="{path}" fill="none" stroke-width="5" stroke="#fff" stroke-opacity="{0.5 if not off else 0.16}" filter="url(#b2)"/>
<g fill="#fff" fill-opacity="{shine}" filter="url(#b2)"><ellipse cx="64" cy="14" rx="15" ry="3"/><ellipse cx="86" cy="62" rx="2.6" ry="10" transform="rotate(20 86 62)" fill-opacity=".75"/></g>
<g transform="translate(50 52) scale(2.95) translate(-12 -12)" stroke-linejoin="round" stroke-linecap="round" stroke-width="1.5">
<path d="{shape}" fill="{shade}" stroke="{shade}" opacity=".5" filter="url(#b1)" transform="translate(-.2 1.3)"/>
<path d="{shape}" fill="{colour}" stroke="{colour}" filter="url(#puff)"/>
<path d="{detail}" fill="{detail_colour}" stroke="{detail_colour}" stroke-width=".7" filter="url(#puff)"/></g></g></svg>"""


def main() -> None:
    from PIL import Image

    names = [(name, off) for name in FOODS for off in (False, True)]
    rows = math.ceil(len(names) / COLUMNS)
    page = (
        "<!doctype html><style>body{margin:0;background:transparent;display:grid;"
        f"grid-template-columns:repeat({COLUMNS},{CELL}px)}}svg{{display:block}}</style>"
        f'<svg width="0" height="0" style="position:absolute"><defs><clipPath id="sq"><path d="{squircle()}"/>'
        f"</clipPath>{FILTERS}</defs></svg>" + "".join(tile(*n) for n in names)
    )
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        html, sheet = Path(tmp) / "sheet.html", Path(tmp) / "sheet.png"
        html.write_text(page, encoding="utf-8")
        subprocess.run(
            [
                "google-chrome",
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                f"--user-data-dir={tmp}/chrome",
                f"--force-device-scale-factor={SCALE}",
                f"--window-size={CELL * COLUMNS},{CELL * rows}",
                "--default-background-color=00000000",
                f"--screenshot={sheet}",
                html.as_uri(),
            ],
            check=True,
            timeout=90,
            capture_output=True,
        )
        image, size = Image.open(sheet).convert("RGBA"), CELL * SCALE
        for n, (name, off) in enumerate(names):
            x, y = n % COLUMNS * size, n // COLUMNS * size
            target = OUT / f"{name}{'-off' if off else ''}.webp"
            image.crop((x, y, x + size, y + size)).save(target, quality=88, method=6)
    print(f"{len(names)} dibujos en {OUT}")


if __name__ == "__main__":
    main()
