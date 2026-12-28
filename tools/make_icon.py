"""Generate the app icon (a broom crossed with a sabre over a bold white "S") as PNG + multi-size Windows .ico.

    .venv/Scripts/python tools/make_icon.py

Same family as the other Sablja apps: gradient rounded tile, big white S, gold-hilted sabre. Sizes <= 48 px get a bolder, simpler drawing.
Requires Pillow (dev-only).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets"
FONT = Path(r"C:\Windows\Fonts\seguibl.ttf")  # Segoe UI Black

TOP, BOTTOM = (112, 92, 226), (48, 30, 122)      # violet -> deep indigo
GOLD, GOLD_DARK = (255, 200, 61), (214, 146, 18)
STEEL, STEEL_DARK = (250, 251, 253), (190, 197, 210)
GRIP = (34, 26, 48)
WOOD, WOOD_DARK = (214, 150, 92), (168, 106, 58)
STRAW, STRAW_DARK, STRAW_LINE = (255, 214, 110), (240, 180, 70), (196, 132, 36)
BAND = (126, 226, 180)


def _gradient(size: int) -> Image.Image:
    g = Image.linear_gradient("L").resize((size * 2, size * 2)).rotate(45, resample=Image.BICUBIC)
    g = g.crop((size // 2, size // 2, size // 2 + size, size // 2 + size))
    return Image.composite(Image.new("RGB", (size, size), BOTTOM), Image.new("RGB", (size, size), TOP), g)


def _layer(S: int):
    """A drawing lying flat (x to the right), and a function from its coordinates (0, 0 = middle) to pixels."""
    k = S / 1024
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im), lambda x, y: ((512 + x) * k, (512 + y) * k), k


def _sabre(S: int, simple: bool) -> Image.Image:
    """Hilt on the right, tip on the left, edge curving up."""
    im, d, P, k = _layer(S)
    tip, guard = (-440, 170) if simple else (-420, 180)
    half = 46 if simple else 30

    def curve(x):
        t = (guard - x) / (guard - tip)
        return -78 * t * t
    xs = list(range(tip + 80, guard + 1, 10))
    top = [P(x, curve(x) - half) for x in xs]
    bottom = [P(x, curve(x) + half) for x in reversed(xs)]
    tip_pt = P(tip, curve(tip) - half)
    d.polygon([tip_pt, *top, *bottom], fill=STEEL)
    d.polygon([tip_pt, *[P(x, curve(x) + half * 0.1) for x in xs], *bottom], fill=STEEL_DARK)
    gw, gh = (52, 118) if simple else (40, 104)
    end = guard + gw + (150 if simple else 160)
    gr = 42 if simple else 32
    p0, p1, p2 = (guard + gw / 2, gh - 8), ((guard + end) / 2 + 20, gh + 104), (end + 14, 10)
    d.line([P((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
              (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]) for t in (i / 40 for i in range(41))],
           fill=GOLD, width=int((42 if simple else 28) * k), joint="curve")
    d.rounded_rectangle([P(guard + gw - 4, -gr), P(end, gr)], radius=10 * k, fill=GRIP)
    if not simple:
        for x in range(guard + gw + 28, end - 14, 36):
            d.line([P(x - 9, -gr + 3), P(x + 9, gr - 3)], fill=GOLD_DARK, width=int(9 * k))
    d.rounded_rectangle([P(guard, -gh), P(guard + gw, gh)], radius=16 * k, fill=GOLD)
    pr = 48 if simple else 38
    d.ellipse([P(end - 14, -pr), P(end - 14 + 2 * pr, pr)], fill=GOLD)
    return im


def _broom(S: int, simple: bool) -> Image.Image:
    """Handle on the right, bristles fanning out to the left."""
    im, d, P, k = _layer(S)
    r = 34 if simple else 24
    d.rounded_rectangle([P(-190, -r), P(430, r)], radius=r * k, fill=WOOD)
    d.rounded_rectangle([P(-190, r * 0.15), P(430, r)], radius=r * 0.8 * k, fill=WOOD_DARK)
    neck, tail, wide = -170, -430, 168 if simple else 152

    def spread(x):                                     # half the width of the bristles at x
        t = (neck - x) / (neck - tail)
        return 62 + (wide - 62) * t ** 0.75
    xs = list(range(tail, neck + 1, 10))
    ragged = [] if simple else [P(tail - (22 if i % 2 else 0), -wide + i * wide * 2 / 10) for i in range(10, -1, -1)]
    d.polygon([*[P(x, -spread(x)) for x in xs], *[P(x, spread(x)) for x in reversed(xs)], *ragged], fill=STRAW)
    d.polygon([*[P(x, spread(x) * 0.3) for x in xs], *[P(x, spread(x)) for x in reversed(xs)]], fill=STRAW_DARK)
    for f in ((-0.4, 0.4) if simple else (-0.66, -0.33, 0, 0.33, 0.66)):
        d.line([P(x, spread(x) * f) for x in xs[:-3]], fill=STRAW_LINE, width=int((16 if simple else 9) * k), joint="curve")
    d.rounded_rectangle([P(neck - 34, -80), P(neck + 34, 80)], radius=16 * k, fill=BAND)
    return im


def render(size: int) -> Image.Image:
    simple = size <= 48
    S = max(size * 4, 1024)
    k = S / 1024
    margin, radius = (24, 210) if simple else (56, 230)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([margin * k, margin * k, S - margin * k, S - margin * k], radius=radius * k, fill=255)
    img.paste(_gradient(S), (0, 0), mask)
    font = ImageFont.truetype(str(FONT), int((900 if simple else 800) * k))
    pos = (S / 2, S / 2)
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((pos[0], pos[1] + 14 * k), "S", font=font, anchor="mm", fill=(20, 10, 60, 110))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(12 * k)))
    ImageDraw.Draw(img).text(pos, "S", font=font, anchor="mm", fill=(255, 255, 255, 255))
    scale = 0.92 if simple else 0.86
    for flat, angle in ((_sabre(S, simple), -45), (_broom(S, simple), 45)):     # hilt and bristles both at the bottom
        tool = flat.rotate(angle, resample=Image.BICUBIC)
        if scale != 1:
            n = int(S * scale)
            small = tool.resize((n, n), Image.LANCZOS)
            tool = Image.new("RGBA", (S, S), (0, 0, 0, 0))
            tool.alpha_composite(small, ((S - n) // 2, (S - n) // 2))
        shadow = Image.new("RGBA", (S, S), (15, 8, 50, 0))
        shadow.putalpha(tool.getchannel("A").point(lambda a: a * 0.6))
        img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(12 * k)), (int(6 * k), int(16 * k)))
        img.alpha_composite(tool)
    img.putalpha(Image.composite(img.getchannel("A"), Image.new("L", (S, S), 0), mask))
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    big = render(1024)
    big.save(OUT / "icon.png")
    sizes = [16, 24, 32, 48, 64, 128, 256]
    frames = {s: render(s) for s in sizes}
    frames[256].save(OUT / "icon.ico", sizes=[(s, s) for s in sizes], append_images=[frames[s] for s in sizes if s != 256])
    sheet = Image.new("RGBA", (1024 + 40 + 256 + 20, 1024), (255, 255, 255, 255))
    sheet.alpha_composite(big, (0, 0))
    y = 20
    for s in (256, 64, 48, 32, 24, 16):
        sheet.alpha_composite(frames[s], (1064, y))
        y += s + 20
    sheet.save(ROOT / "tools" / "icon_preview.png")
    print("wrote", ", ".join(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
