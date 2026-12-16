#!/usr/bin/env python3
"""Draws the Texloft icon: three sheets rising like steps to a loft, the top one paper-white.

    python3 brand/make-brand.py          (needs Pillow)

Writes brand/{icon.svg,icon-1024.png,icon-256.png,apple-touch-icon.png,favicon.png,favicon-16.png},
brand/android/ic_launcher_{foreground,monochrome}.xml and brand/android/ic_notification.xml.
"""
from pathlib import Path
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
INK, DEEP, BLUE, PAPER = "#0B0E11", "#4E8CA3", "#9ADCF0", "#F6F3EC"
# x, y, w, h, radius on a 1024 grid; drawn back to front
SHEETS = [(176, 424, 344, 424, 44, DEEP), (340, 300, 344, 424, 44, BLUE), (504, 176, 344, 424, 44, PAPER)]
GAP = 26                                       # ink outline that separates the sheets
LINES = [(572, 268, 208, 40), (572, 350, 208, 40), (572, 432, 124, 40)]   # text on the top sheet


def svg() -> str:
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><rect width="1024" height="1024" rx="228" fill="{INK}"/>']
    for x, y, w, h, r, c in SHEETS:
        out.append(f'<rect x="{x-GAP}" y="{y-GAP}" width="{w+2*GAP}" height="{h+2*GAP}" rx="{r+GAP}" fill="{INK}"/>'
                   f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{c}"/>')
    out += [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h/2:g}" fill="{INK}"/>' for x, y, w, h in LINES]
    return "".join(out) + "</svg>\n"


def png(size: int, rounded: bool = True, small: bool = False) -> Image.Image:
    s = 4
    im = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    im = im.resize((size * s, size * s))
    d, k = ImageDraw.Draw(im), size * s / 1024
    rr = lambda x, y, w, h, r, c: d.rounded_rectangle([x * k, y * k, (x + w) * k, (y + h) * k], r * k, fill=c)
    rr(0, 0, 1024, 1024, 228 if rounded else 0, INK)
    for x, y, w, h, r, c in SHEETS:
        g = GAP + (14 if small else 0)
        rr(x - g, y - g, w + 2 * g, h + 2 * g, r + g, INK)
        rr(x, y, w, h, r, c)
    for x, y, w, h in (LINES if not small else [(572, 290, 208, 64), (572, 420, 208, 64)]):
        rr(x, y, w, h, h / 2, INK)
    return im.resize((size, size), Image.LANCZOS)


def rrect(x, y, w, h, r) -> str:
    return (f"M{x+r:g},{y:g}h{w-2*r:g}a{r:g},{r:g} 0 0 1 {r:g},{r:g}v{h-2*r:g}a{r:g},{r:g} 0 0 1 -{r:g},{r:g}"
            f"h-{w-2*r:g}a{r:g},{r:g} 0 0 1 -{r:g},-{r:g}v-{h-2*r:g}a{r:g},{r:g} 0 0 1 {r:g},-{r:g}z")


def vector(scale: float, size: int, mono: bool, box: int) -> str:
    """Android vector on a box×box grid; the 1024 art scaled about its centre."""
    t = lambda v: (v - 512) * scale + box / 2
    q = lambda x, y, w, h, r: rrect(round(t(x), 2), round(t(y), 2), round(w * scale, 2), round(h * scale, 2), round(r * scale, 2))
    paths = []
    for i, (x, y, w, h, r, c) in enumerate(SHEETS):
        d = q(x, y, w, h, r)
        if mono:
            # cut the next sheet's outline and the text lines out of this one
            if i < 2:
                nx, ny, *_ = SHEETS[i + 1]
                ex, ey = nx - GAP, ny - GAP                       # an L shape: what stays visible
                d = (f"M{t(x+r):.2f},{t(y):.2f}H{t(ex):.2f}V{t(ny+SHEETS[i+1][3]+GAP):.2f}H{t(x+w):.2f}V{t(y+h-r):.2f}"
                     f"a{r*scale:.2f},{r*scale:.2f} 0 0 1 -{r*scale:.2f},{r*scale:.2f}H{t(x+r):.2f}a{r*scale:.2f},{r*scale:.2f} 0 0 1 -{r*scale:.2f},-{r*scale:.2f}"
                     f"V{t(y+r):.2f}a{r*scale:.2f},{r*scale:.2f} 0 0 1 {r*scale:.2f},-{r*scale:.2f}z")
            else:
                d += "".join(q(a, b, c2, e, e / 2) for a, b, c2, e in LINES)
            paths.append(f'    <path android:fillColor="#FFFFFFFF" android:fillType="evenOdd" android:pathData="{d}"/>')
        else:
            g = q(x - GAP, y - GAP, w + 2 * GAP, h + 2 * GAP, r + GAP)
            paths.append(f'    <path android:fillColor="{INK}" android:pathData="{g}"/>\n    <path android:fillColor="{c}" android:pathData="{d}"/>')
    if not mono:
        paths += [f'    <path android:fillColor="{INK}" android:pathData="{q(x, y, w, h, h/2)}"/>' for x, y, w, h in LINES]
    return (f'<vector xmlns:android="http://schemas.android.com/apk/res/android" android:width="{size}dp" android:height="{size}dp"\n'
            f'    android:viewportWidth="{box}" android:viewportHeight="{box}">\n' + "\n".join(paths) + "\n</vector>\n")


if __name__ == "__main__":
    (HERE / "icon.svg").write_text(svg())
    png(1024).save(HERE / "icon-1024.png")
    png(256).save(HERE / "icon-256.png")
    png(180, rounded=False).convert("RGB").save(HERE / "apple-touch-icon.png")
    png(32, small=True).save(HERE / "favicon.png")
    png(16, small=True).save(HERE / "favicon-16.png")
    a = HERE / "android"
    a.mkdir(exist_ok=True)
    (a / "ic_launcher_foreground.xml").write_text(vector(0.070, 108, False, 108))
    (a / "ic_launcher_monochrome.xml").write_text(vector(0.070, 108, True, 108))
    (a / "ic_notification.xml").write_text(vector(0.031, 24, True, 24))
    print("brand written")
