"""Made-up LaTeX library generator for the Texloft demo server.

Generates realistic, cleanly typeset LaTeX documents (100% invented people,
places, studies, and references) under Papers/, Thesis/, Teaching/, Personal/,
and Archive/, complete with Pillow PNG figures, version chains, variants,
leftover files, and realistic modification timestamps over the last 60 days.
"""

from __future__ import annotations

import gzip
import math
import os
from pathlib import Path
import shutil
import time
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# Helpers: Pillow figures, file writing, timestamps, leftovers
# ---------------------------------------------------------------------------

_FONT_CANDIDATES_REGULAR = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
)
_FONT_CANDIDATES_BOLD = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
)


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = _FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_REGULAR
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _write_text(path: Path, text: str, days_ago: float, now: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.lstrip("\n"), encoding="utf-8")
    ts = now - days_ago * 86400.0
    os.utime(path, (ts, ts))


def _set_mtime(path: Path, days_ago: float, now: float) -> None:
    ts = now - days_ago * 86400.0
    os.utime(path, (ts, ts))


def _make_bathymetry_png(dest: Path, days_ago: float, now: float) -> None:
    """Draw a publication-grade bathymetry & station map of invented Kaldvik Harbour."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    w, h = 960, 580
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    font_title = _load_font(22, bold=True)
    font_sub = _load_font(15)
    font_lbl = _load_font(14, bold=True)
    font_sm = _load_font(13)

    # Plot area
    px0, py0, px1, py1 = 68, 66, 790, 504
    pw, ph = px1 - px0, py1 - py0

    # Render smooth depth heatmap inside plot box
    px_buf = img.load()
    for iy in range(ph):
        ny = iy / (ph - 1)  # 0=north (inner basin), 1=south (open sea)
        for ix in range(pw):
            nx = ix / (pw - 1)
            # Distance from basin centre (0.45, 0.36) and channel opening (0.58, 0.72)
            d_basin = math.hypot((nx - 0.44) * 1.15, (ny - 0.36) * 1.35)
            d_chan = math.hypot((nx - 0.56) * 2.6, (ny - 0.72) * 1.4)
            depth = 2.0 + 7.2 * max(0.0, 1.0 - d_basin * 1.35) + 4.8 * max(0.0, ny - 0.55)
            depth += 2.6 * math.exp(-d_chan * d_chan * 3.0)
            depth = max(0.4, min(12.0, depth))

            # Subtle land border on west/north/east
            land = (
                (nx < 0.08 + 0.04 * math.sin(ny * 7.0) and ny < 0.80)
                or (ny < 0.09 + 0.03 * math.cos(nx * 8.0))
                or (nx > 0.90 - 0.05 * math.sin(ny * 6.0) and ny < 0.78)
            )
            if land:
                r, g, b = 232, 227, 217
            else:
                # Quantised soft coastal blue ramp with contour rings every 2 m
                t = depth / 12.0
                r = int(224 - 165 * t)
                g = int(241 - 122 * t)
                b = int(247 - 72 * t)
                frac = (depth % 2.0) / 2.0
                if frac < 0.045 or frac > 0.955:
                    r = max(0, r - 38)
                    g = max(0, g - 38)
                    b = max(0, b - 28)
            px_buf[px0 + ix, py0 + iy] = (r, g, b)

    # Subtle coordinate grid
    for frac in (0.25, 0.5, 0.75):
        gx = int(px0 + frac * pw)
        gy = int(py0 + frac * ph)
        draw.line([(gx, py0), (gx, py1)], fill=(180, 198, 210), width=1)
        draw.line([(px0, gy), (px1, gy)], fill=(180, 198, 210), width=1)

    # Stone breakwaters framing the narrow entrance channel
    west_bw = [(px0 + 48, py0 + 292), (px0 + 340, py0 + 312), (px0 + 340, py0 + 332), (px0 + 48, py0 + 314)]
    east_bw = [(px0 + 462, py0 + 312), (px0 + 668, py0 + 290), (px0 + 668, py0 + 312), (px0 + 462, py0 + 332)]
    draw.polygon(west_bw, fill=(76, 86, 96), outline=(38, 45, 52))
    draw.polygon(east_bw, fill=(76, 86, 96), outline=(38, 45, 52))

    # Entrance flow arrow
    ex = px0 + 402
    draw.line([(ex, py0 + 365), (ex, py0 + 265)], fill=(184, 74, 39), width=3)
    draw.polygon([(ex, py0 + 252), (ex - 8, py0 + 270), (ex + 8, py0 + 270)], fill=(184, 74, 39))
    draw.rectangle((ex + 12, py0 + 344, ex + 128, py0 + 366), fill=(255, 255, 255))
    draw.text((ex + 16, py0 + 347), "Entrance (42 m)", fill=(150, 52, 24), font=font_sm)

    # Pressure gauge stations P1, P2, P3
    stations = [
        (px0 + 225, py0 + 135, "P1 Inner Basin"),
        (px0 + 402, py0 + 222, "P2 Mid-Channel"),
        (px0 + 520, py0 + 392, "P3 Outer Ref."),
    ]
    for sx, sy, label in stations:
        draw.ellipse((sx - 8, sy - 8, sx + 8, sy + 8), fill=(196, 69, 43), outline=(255, 255, 255), width=2)
        draw.rectangle((sx + 11, sy - 11, sx + 126, sy + 11), fill=(255, 255, 255))
        draw.text((sx + 15, sy - 8), label, fill=(28, 36, 43), font=font_sm)

    # Outer plot border
    draw.rectangle((px0, py0, px1, py1), outline=(45, 55, 65), width=2)

    # Axis ticks
    for i, val in enumerate(("0 m", "150 m", "300 m", "450 m", "600 m")):
        tx = int(px0 + (i / 4.0) * pw)
        draw.line([(tx, py1), (tx, py1 + 6)], fill=(45, 55, 65), width=2)
        draw.text((tx - 18, py1 + 10), val, fill=(55, 65, 75), font=font_sm)
    for i, val in enumerate(("400 m", "300 m", "200 m", "100 m", "0 m")):
        ty = int(py0 + (i / 4.0) * ph)
        draw.line([(px0 - 6, ty), (px0, ty)], fill=(45, 55, 65), width=2)
        draw.text((16, ty - 7), val, fill=(55, 65, 75), font=font_sm)

    # Depth colourbar on right
    cbx0, cbx1 = 824, 854
    for iy in range(ph):
        t = 1.0 - iy / (ph - 1)
        r = int(224 - 165 * t)
        g = int(241 - 122 * t)
        b = int(247 - 72 * t)
        draw.line([(cbx0, py0 + iy), (cbx1, py0 + iy)], fill=(r, g, b))
    draw.rectangle((cbx0, py0, cbx1, py1), outline=(45, 55, 65), width=1)
    draw.text((cbx0 - 4, py0 - 22), "Depth (m)", fill=(28, 36, 43), font=font_lbl)
    for val in (0, 3, 6, 9, 12):
        ty = int(py1 - (val / 12.0) * ph)
        draw.line([(cbx1, ty), (cbx1 + 5, ty)], fill=(45, 55, 65), width=1)
        draw.text((cbx1 + 10, ty - 7), f"{val} m", fill=(55, 65, 75), font=font_sm)

    # Scale bar & title
    draw.rectangle((px0 + 18, py1 - 34, px0 + 148, py1 - 10), fill=(255, 255, 255), outline=(90, 100, 110))
    draw.line([(px0 + 28, py1 - 18), (px0 + 98, py1 - 18)], fill=(28, 36, 43), width=3)
    draw.text((px0 + 104, py1 - 28), "100 m", fill=(28, 36, 43), font=font_sm)

    draw.text((px0, 16), "Kaldvik Harbour Bathymetry & Gauge Deployment", fill=(24, 34, 44), font=font_title)
    draw.text((px0, 42), "Contours at 2 m intervals relative to local chart datum (invented survey)", fill=(90, 102, 114), font=font_sub)

    img.save(dest, format="PNG", optimize=True)
    _set_mtime(dest, days_ago, now)


def _make_waveform_png(dest: Path, days_ago: float, now: float) -> None:
    """Draw a crisp two-panel pressure compensation & residual diagnostic plot."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    w, h = 960, 500
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    font_title = _load_font(20, bold=True)
    font_lbl = _load_font(14, bold=True)
    font_sm = _load_font(13)

    draw.text((70, 16), "Barometric Compensation & Residual Harmonic Fit (Station P1)", fill=(24, 34, 44), font=font_title)

    # Panel 1: 36-hour tidal curve
    x0, y0, x1, y1 = 76, 62, 916, 266
    draw.rectangle((x0, y0, x1, y1), fill=(250, 251, 252), outline=(60, 72, 84), width=1)
    for k in range(1, 4):
        gy = int(y0 + k * (y1 - y0) / 4.0)
        draw.line([(x0, gy), (x1, gy)], fill=(224, 230, 236), width=1)
    for k in range(1, 6):
        gx = int(x0 + k * (x1 - x0) / 6.0)
        draw.line([(gx, y0), (gx, y1)], fill=(224, 230, 236), width=1)

    pts_raw: list[tuple[int, int]] = []
    pts_comp: list[tuple[int, int]] = []
    pts_res: list[tuple[int, int]] = []
    n_pts = 240
    for i in range(n_pts):
        t_hr = 36.0 * i / (n_pts - 1)
        tide = 1.15 * math.sin(2 * math.pi * t_hr / 12.42) + 0.34 * math.sin(2 * math.pi * t_hr / 23.93 + 0.6)
        baro_drift = 0.24 * math.sin(2 * math.pi * t_hr / 42.0 - 0.5)
        raw = tide + baro_drift + 0.04 * math.sin(2 * math.pi * t_hr / 1.9)
        model = 1.14 * math.sin(2 * math.pi * t_hr / 12.42) + 0.33 * math.sin(2 * math.pi * t_hr / 23.93 + 0.6)
        residual = (tide - model) + 0.035 * math.sin(2 * math.pi * t_hr / 2.3)

        px = int(x0 + (x1 - x0) * i / (n_pts - 1))
        py_raw = int((y0 + y1) / 2 - raw * 48)
        py_comp = int((y0 + y1) / 2 - tide * 48)
        pts_raw.append((px, py_raw))
        pts_comp.append((px, py_comp))
        pts_res.append((px, int(382 - residual * 340)))

    draw.line(pts_raw, fill=(166, 178, 190), width=2)
    draw.line(pts_comp, fill=(27, 79, 114), width=3)
    draw.text((x0 + 12, y0 + 8), "A. Water Elevation (m)", fill=(28, 36, 43), font=font_lbl)
    # Legend top-right
    draw.line([(x1 - 280, y0 + 18), (x1 - 252, y0 + 18)], fill=(166, 178, 190), width=3)
    draw.text((x1 - 246, y0 + 10), "Raw gauge", fill=(70, 80, 90), font=font_sm)
    draw.line([(x1 - 155, y0 + 18), (x1 - 127, y0 + 18)], fill=(27, 79, 114), width=3)
    draw.text((x1 - 121, y0 + 10), "Compensated", fill=(27, 79, 114), font=font_sm)

    # Panel 2: Residual
    ry0, ry1 = 304, 444
    draw.rectangle((x0, ry0, x1, ry1), fill=(250, 251, 252), outline=(60, 72, 84), width=1)
    mid_r = (ry0 + ry1) // 2
    draw.line([(x0, mid_r), (x1, mid_r)], fill=(180, 190, 200), width=1)
    draw.line(pts_res, fill=(192, 86, 33), width=2)
    draw.text((x0 + 12, ry0 + 8), "B. Model Residual (cm, RMSE = 1.3 cm)", fill=(28, 36, 43), font=font_lbl)

    # X ticks
    for k, hr in enumerate((0, 6, 12, 18, 24, 30, 36)):
        gx = int(x0 + k * (x1 - x0) / 6.0)
        draw.line([(gx, ry1), (gx, ry1 + 5)], fill=(60, 72, 84), width=1)
        draw.text((gx - 12, ry1 + 9), f"{hr} h", fill=(55, 65, 75), font=font_sm)
    draw.text((430, 472), "Elapsed Deployment Time (hours)", fill=(45, 55, 65), font=font_lbl)

    # Y ticks
    for val, yy in (("+1.5", y0 + 18), ("0.0", (y0 + y1) // 2 - 7), ("-1.5", y1 - 24)):
        draw.text((28, yy), val, fill=(55, 65, 75), font=font_sm)
    for val, yy in (("+5", ry0 + 14), ("0", mid_r - 7), ("-5", ry1 - 22)):
        draw.text((38, yy), val, fill=(55, 65, 75), font=font_sm)

    img.save(dest, format="PNG", optimize=True)
    _set_mtime(dest, days_ago, now)


def _make_coast_map_png(dest: Path, days_ago: float, now: float) -> None:
    """Draw a regional study-site map of six invented harbours for the thesis."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    w, h = 920, 540
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    font_title = _load_font(21, bold=True)
    font_lbl = _load_font(14, bold=True)
    font_sm = _load_font(13)

    x0, y0, x1, y1 = 58, 60, 880, 488
    draw.rectangle((x0, y0, x1, y1), fill=(214, 234, 245), outline=(48, 60, 72), width=2)

    # Invented jagged coastal landmass on right/east half
    coast_poly = [
        (x1, y0), (x0 + 490, y0), (x0 + 465, y0 + 45), (x0 + 510, y0 + 78),
        (x0 + 440, y0 + 115), (x0 + 458, y0 + 150), (x0 + 395, y0 + 190),
        (x0 + 432, y0 + 235), (x0 + 365, y0 + 275), (x0 + 402, y0 + 322),
        (x0 + 335, y0 + 368), (x0 + 382, y0 + 412), (x0 + 345, y1), (x1, y1),
    ]
    draw.polygon(coast_poly, fill=(235, 231, 221), outline=(120, 118, 108))

    # Subtle bathymetry shelf line
    shelf_pts = [
        (x0 + 380, y0), (x0 + 350, y0 + 95), (x0 + 305, y0 + 195),
        (x0 + 275, y0 + 310), (x0 + 245, y1),
    ]
    draw.line(shelf_pts, fill=(142, 185, 212), width=2)
    draw.text((x0 + 145, y0 + 240), "Northern Shelf (40 m isobath)", fill=(65, 108, 138), font=font_sm)

    sites = [
        (x0 + 472, y0 + 55, "1. Kaldvik (42 m)"),
        (x0 + 452, y0 + 122, "2. Solheim (68 m)"),
        (x0 + 408, y0 + 196, "3. Brekk (31 m)"),
        (x0 + 382, y0 + 278, "4. Lyngfjord (54 m)"),
        (x0 + 356, y0 + 364, "5. Tangen (27 m)"),
        (x0 + 364, y0 + 422, "6. Vesterhavn (85 m)"),
    ]
    for sx, sy, name in sites:
        draw.ellipse((sx - 7, sy - 7, sx + 7, sy + 7), fill=(27, 79, 114), outline=(255, 255, 255), width=2)
        draw.rectangle((sx + 12, sy - 10, sx + 166, sy + 10), fill=(255, 255, 255))
        draw.text((sx + 16, sy - 8), name, fill=(24, 34, 44), font=font_sm)

    # Compass indicator
    cx, cy = x0 + 68, y0 + 68
    draw.ellipse((cx - 26, cy - 26, cx + 26, cy + 26), fill=(255, 255, 255), outline=(70, 82, 94), width=1)
    draw.polygon([(cx, cy - 20), (cx - 6, cy + 4), (cx + 6, cy + 4)], fill=(27, 79, 114))
    draw.text((cx - 5, cy - 40), "N", fill=(27, 79, 114), font=font_lbl)

    draw.text((x0, 18), "Six Sheltered Harbours Along the Northern Fjord Coast", fill=(24, 34, 44), font=font_title)
    draw.text((x0, 496), "Entrance widths shown in parentheses. Map schematic constructed from synthetic survey coordinates.", fill=(88, 98, 108), font=font_sm)

    img.save(dest, format="PNG", optimize=True)
    _set_mtime(dest, days_ago, now)


def _write_leftovers(
    folder: Path,
    stem: str,
    exts: Iterable[str],
    days_ago: float,
    now: float,
) -> None:
    """Create plausible TeX leftover files that never break subsequent in-place builds."""
    for ext in exts:
        p = folder / f"{stem}.{ext}"
        if ext == "synctex.gz":
            raw = (
                "SyncTeX Version:1\n"
                f"Input:1:{folder.name}/{stem}.tex\n"
                "Output:pdf\nMagnification:1000\nUnit:1\nX Offset:0\nY Offset:0\n"
                + ("h1,12:4736286,8123456:29345678,655360,0\n" * 160)
                + "Postamble:\nCount:160\n!5\nSyncTeX Version:1\n"
            ).encode("utf-8")
            p.write_bytes(gzip.compress(raw))
        elif ext == "log":
            body = (
                f"This is pdfTeX, Version 3.141592653-2.6-1.40.26 (TeX Live 2025)\n"
                f"entering extended mode\n(./{stem}.tex\n"
                + ("Package microtype Info: Character protrusion enabled.\n" * 45)
                + f"Output written on {stem}.pdf (5 pages, 148920 bytes).\n"
                "Transcript written on " + f"{stem}.log.\n"
            )
            p.write_text(body, encoding="utf-8")
        elif ext == "fls":
            body = (
                f"PWD /home/user/Papers/{folder.name}\n"
                f"INPUT ./{stem}.tex\n"
                f"OUTPUT {stem}.log\n"
                f"OUTPUT {stem}.aux\n"
                f"OUTPUT {stem}.pdf\n"
            )
            p.write_text(body, encoding="utf-8")
        elif ext == "fdb_latexmk":
            body = (
                "# Fdb version 4\n"
                f'["pdflatex"] 1700000000 "{stem}.tex" "{stem}.pdf" "{stem}" 1700000005 0\n'
                f'  "{stem}.tex" 1700000000 18420 deadbeef0123456789abcdef01234567 ""\n'
            )
            p.write_text(body, encoding="utf-8")
        elif ext == "blg":
            body = (
                f"This is BibTeX, Version 0.99d (TeX Live 2025)\n"
                f"The top-level auxiliary file: {stem}.aux\n"
                "Database file #1: refs.bib\n"
                "You've used 12 entries, 4087 wiz_defined-function locations.\n"
            )
            p.write_text(body, encoding="utf-8")
        else:
            # Valid TeX comment lines so .aux / .out / .toc / .bbl / .nav / .snm stay harmless
            pad = f"% Texloft demo leftover ({stem}.{ext}) — regenerated automatically on build\n"
            p.write_text(pad * 40, encoding="utf-8")
        _set_mtime(p, days_ago, now)


# ---------------------------------------------------------------------------
# Document 1: "Reading the Tides of Small Harbours" (+ 6 drafts, v3backup, Archive copy)
# ---------------------------------------------------------------------------

_TIDES_BIB = r"""
@article{solberg2024entrance,
  author  = {Solberg, Mira and Arden, Tomas},
  title   = {Entrance Geometry and Tidal Phase Lag in Sheltered Basins},
  journal = {Nordic Journal of Coastal Mechanics},
  year    = {2024},
  volume  = {14},
  number  = {2},
  pages   = {88--106},
  doi     = {10.5555/njcm.2024.14.088}
}

@article{solberg2024entrance_dup,
  author  = {Solberg, Mira and Arden, Tomas},
  title   = {Entrance Geometry and Tidal Phase Lag in Sheltered Basins},
  journal = {Nordic Journal of Coastal Mechanics},
  year    = {2024},
  volume  = {14},
  number  = {2},
  pages   = {88--106},
  doi     = {10.5555/njcm.2024.14.088}
}

@inproceedings{okafor2024telemetry,
  author    = {Okafor, Ines and Solberg, Mira},
  title     = {Low-Power Acoustic Telemetry for Harbour Tide Stations},
  booktitle = {Proceedings of the Symposium on Coastal Instrumentation},
  year      = {2024},
  pages     = {112--120},
  doi       = {10.5555/sci.2024.112}
}

@article{lindholm2023helmholtz,
  author  = {Lindholm, Henrik and Benali, Nadia},
  title   = {Helmholtz Resonance Modes in Granite-Walled Fishing Harbours},
  journal = {Estuarine and Harbour Dynamics},
  year    = {2023},
  volume  = {29},
  number  = {1},
  pages   = {19--37},
  doi     = {10.5555/ehd.2023.29.019}
}

@article{arden2023pressure,
  author  = {Arden, Tomas and Vester, Kasper},
  title   = {Long-Term Drift Compensation in Submersible Piezoresistive Gauges},
  journal = {Journal of Field Metrology},
  year    = {2023},
  volume  = {11},
  number  = {4},
  pages   = {245--261},
  doi     = {10.5555/jfm.2023.11.245}
}

@book{nyman2022coastal,
  author    = {Nyman, Astrid},
  title     = {Harmonic Methods in Shallow-Water Oceanography},
  publisher = {Bergvik Academic Press},
  year      = {2022},
  address   = {Bergvik}
}

@article{halvorsen2024barometric,
  author  = {Halvorsen, Oskar and Solberg, Mira},
  title   = {Inverse-Barometer Corrections During Winter Low-Pressure Passages},
  journal = {Northern Shelf Observations},
  year    = {2024},
  volume  = {8},
  number  = {3},
  pages   = {141--155},
  doi     = {10.5555/nso.2024.08.141}
}

@inproceedings{benali2024regularized,
  author    = {Benali, Nadia and Okafor, Ines},
  title     = {Tikhonov Regularization for Short Tidal Records With Closely Spaced Constituents},
  booktitle = {Proceedings of the Conference on Applied Time Series},
  year      = {2024},
  pages     = {63--71},
  doi       = {10.5555/cats.2024.063}
}

@article{vester2022breakwater,
  author  = {Vester, Kasper},
  title   = {Head Loss Coefficients Across Narrow Rubble-Mound Harbour Entrances},
  journal = {Coastal Structures Review},
  year    = {2022},
  volume  = {19},
  number  = {2},
  pages   = {52--69},
  doi     = {10.5555/csr.2022.19.052}
}

@article{korsgaard2025siltation,
  author  = {Korsgaard, Signe and Lindholm, Henrik},
  title   = {Seasonal Siltation Effects on Inner-Basin Water Exchange},
  journal = {Nordic Journal of Coastal Mechanics},
  year    = {2025},
  volume  = {15},
  number  = {1},
  pages   = {14--29},
  doi     = {10.5555/njcm.2025.15.014}
}

@misc{solberg2026preprint,
  author        = {Solberg, Mira and Arden, Tomas},
  title         = {Transferable Priors for Uninstrumented Harbour Tide Prediction},
  year          = {2026},
  eprint        = {2601.04182},
  archivePrefix = {arXiv},
  primaryClass  = {physics.ao-ph}
}

@article{okafor2026corr,
  author  = {Okafor, Ines and Benali, Nadia},
  title   = {Edge Calibration of Solar-Powered Tide Loggers},
  journal = {CoRR},
  volume  = {abs/2602.01944},
  year    = {2026}
}

@article{bjerke2021mooring,
  author  = {Bjerke, Leif},
  title   = {Corrosion Fatigue in Galvanized Mooring Chains for Subarctic Piers},
  journal = {Marine Materials Letters},
  year    = {2021},
  volume  = {7},
  pages   = {33--41}
}

@techreport{holm2020datum,
  author      = {Holm, Freja},
  title       = {Historical Tide-Staff Benchmarks Along the Solheim Coast},
  institution = {Solheim Marine Station},
  year        = {2020},
  number      = {SMS-TR-2020-03}
}
"""

_TIDES_PREAMBLE = r"""
\documentclass[conference]{IEEEtran}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{microtype}
\usepackage{amsmath,amssymb}
\usepackage{booktabs}
\usepackage{graphicx}
\usepackage{tikz}
\usetikzlibrary{arrows.meta,patterns,positioning}
\usepackage{pgfplots}
\pgfplotsset{compat=1.18}
\usepackage{cite}
\usepackage[hidelinks]{hyperref}

\definecolor{ocean}{HTML}{1B4F72}
\definecolor{rust}{HTML}{B84A27}
\definecolor{slate}{HTML}{4A5568}
\definecolor{sand}{HTML}{EFECE4}

\begin{document}

\title{Reading the Tides of Small Harbours: Compact Harmonic Models From Low-Cost Pressure Arrays}

\author{
  \IEEEauthorblockN{Mira Solberg\IEEEauthorrefmark{1}, Tomas Arden\IEEEauthorrefmark{1}, and Ines Okafor\IEEEauthorrefmark{2}}
  \IEEEauthorblockA{\IEEEauthorrefmark{1}Harbour Instrumentation Lab, Northport Technical Institute, Northport}
  \IEEEauthorblockA{\IEEEauthorrefmark{2}Bergvik Coastal Station, Bergvik University, Bergvik\\
  Email: \{m.solberg, t.arden\}@example.com, i.okafor@example.com}
}

\maketitle
"""

_TIDES_ABSTRACT = r"""
\begin{abstract}
Small working harbours rarely appear in national tide-gauge networks, yet their narrow stone entrances alter both tidal amplitude and phase relative to nearby open-coast stations. We present an eight-month field campaign across six sheltered harbours along the northern fjord coast using low-cost, barometrically compensated pressure loggers sampled at 2\,Hz. Combining a lumped Helmholtz entrance-loss balance with Tikhonov-regularized harmonic regression reduces water-level prediction error from 4.8\,cm (open-coast transfer) to 1.3\,cm across all six basins, even when trained on a single 15-day spring--neap cycle. We further quantify quadratic entrance friction during winter low-pressure surges and show that a three-parameter geometric prior predicts phase lag within 4.2 minutes at uninstrumented sites.
\end{abstract}

\begin{IEEEkeywords}
coastal instrumentation, harbour resonance, harmonic analysis, pressure transducers, tidal phase lag
\end{IEEEkeywords}
"""

_TIDES_SEC_INTRO = r"""
\section{Introduction}
Coastal vessels, floating cranes, and maintenance crews working inside small stone-walled harbours depend on accurate water-level forecasts to schedule berth entries and hull inspections. National tide tables, however, are typically anchored to a handful of deep-water reference ports spaced sixty to two hundred kilometres apart. When the open-coast tide propagates through a narrow rubble-mound entrance into a shallow basin, friction along the channel walls and inertia of the water plug introduce a measurable phase lag and attenuate high-frequency storm fluctuations~\cite{solberg2024entrance,vester2022breakwater}.

Full two-dimensional hydrodynamic meshes capture these effects faithfully, yet building and calibrating a site-specific mesh requires multibeam bathymetry surveys and specialist effort that small municipal harbours seldom have~\cite{nyman2022coastal}. Conversely, purely black-box statistical predictors degrade rapidly when a winter storm produces a barometric surge outside the training window~\cite{halvorsen2024barometric}.

In this paper we bridge the gap with a compact grey-box formulation validated on an eight-month deployment across six invented study basins---Kaldvik, Solheim, Brekk, Lyngfjord, Tangen, and Vesterhavn. Our contributions are threefold:
\begin{enumerate}
  \item A field-tested, low-cost pressure logging architecture with continuous local barometric compensation and automated drift checks~\cite{arden2023pressure,okafor2024telemetry}.
  \item A regularized harmonic-plus-surge estimator that resolves closely spaced constituents ($M_2$, $S_2$, $N_2$, $K_1$, $O_1$) from a 15-day record without overfitting~\cite{benali2024regularized}.
  \item A geometric scaling relation linking entrance aspect ratio to tidal phase lag and secondary Helmholtz oscillation~\cite{lindholm2023helmholtz,solberg2026preprint}.
\end{enumerate}
"""

_TIDES_SEC_SITES = r"""
\section{Study Sites and Instrumentation}
Six sheltered basins spanning entrance widths from 27\,m (Tangen) to 85\,m (Vesterhavn) were instrumented between October and May. Table~\ref{tab:harbours} summarizes the basin areas, entrance widths, mean depths at chart datum, and the observed semidiurnal ($M_2$) amplitude ratio and phase lag relative to the outer shelf reference gauge.

\begin{table}[htbp]
  \centering
  \caption{Geometry and Observed Semidiurnal Response Across Six Study Harbours}
  \label{tab:harbours}
  \begin{tabular}{@{}lrrrrr@{}}
    \toprule
    Harbour & Area & Width & Depth & $M_2$ Ratio & Lag \\
            & ($\text{ha}$) & (m) & (m) & (in/out) & (min) \\
    \midrule
    Kaldvik    & 4.8 & 42 & 5.2 & 0.96 & 11.4 \\
    Solheim    & 6.2 & 68 & 6.8 & 0.99 &  5.8 \\
    Brekk      & 3.5 & 31 & 4.1 & 0.93 & 15.2 \\
    Lyngfjord  & 5.4 & 54 & 5.9 & 0.98 &  8.1 \\
    Tangen     & 2.9 & 27 & 3.8 & 0.91 & 18.6 \\
    Vesterhavn & 8.1 & 85 & 7.4 & 1.00 &  3.4 \\
    \bottomrule
  \end{tabular}
\end{table}

At each site we installed three piezoresistive pressure transducers: an inner-basin unit mounted inside a perforated stilling pipe (P1), a mid-channel unit tucked behind the leeward pier head (P2), and an exposed reference sensor outside the breakwater (P3). Figure~\ref{fig:schematic} depicts the cross-sectional layout and telemetry link.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}[scale=0.84, every node/.style={font=\footnotesize}]
    % Seabed and basin
    \fill[sand] (0,0) rectangle (8.8,0.55);
    \fill[ocean!12] (0.2,0.55) rectangle (8.6,2.35);
    \draw[ocean,thick] (0.2,2.35) .. controls (1.5,2.45) and (2.8,2.25) .. (4.2,2.38)
      .. controls (5.6,2.50) and (7.2,2.28) .. (8.6,2.40);

    % Left harbour quay
    \fill[slate!70] (0,0.55) rectangle (0.65,3.05);
    \draw[slate!90!black,thick] (0,0.55) -- (0.65,0.55) -- (0.65,3.05) -- (0,3.05);

    % Breakwater separating inner basin from outer sea
    \fill[slate!80] (4.35,0.55) -- (4.70,2.95) -- (5.35,2.95) -- (5.70,0.55) -- cycle;
    \draw[slate!95!black,thick] (4.35,0.55) -- (4.70,2.95) -- (5.35,2.95) -- (5.70,0.55);
    \node[white,font=\scriptsize\bfseries] at (5.02,1.65) {Pier};

    % Telemetry mast & barometer on quay
    \draw[slate!90!black,thick] (0.35,3.05) -- (0.35,3.75);
    \fill[rust] (0.35,3.75) circle (2.4pt);
    \node[anchor=west,font=\scriptsize] at (0.50,3.62) {Barometer + UHF};

    % Gauges P1, P2, P3
    \fill[rust] (1.65,0.85) circle (3.2pt);
    \node[anchor=east,font=\scriptsize\bfseries,rust] at (1.52,1.12) {P1};
    \draw[dashed,slate] (1.65,0.85) -- (1.65,2.35);

    \fill[rust] (3.85,0.85) circle (3.2pt);
    \node[above=4pt,font=\scriptsize\bfseries,rust] at (3.85,0.85) {P2};

    \fill[rust] (7.25,0.85) circle (3.2pt);
    \node[above=4pt,font=\scriptsize\bfseries,rust] at (7.25,0.85) {P3};

    % Labels
    \node[ocean,font=\scriptsize\bfseries] at (2.35,2.80) {Inner Basin $\eta_{\text{in}}(t)$};
    \node[ocean,font=\scriptsize\bfseries] at (7.25,2.80) {Open Shelf $\eta_{\text{out}}(t)$};
    \draw[<->,>=Latex,slate] (0.75,0.28) -- (4.25,0.28) node[midway,fill=sand,font=\scriptsize] {$A_b$};
    \draw[<->,>=Latex,slate] (4.35,3.22) -- (5.70,3.22) node[midway,above,font=\scriptsize] {$L_e$};
  \end{tikzpicture}
  \caption{Cross-sectional schematic of the basin instrumentation showing inner gauge P1, channel gauge P2, outer reference P3, and quay barometer.}
  \label{fig:schematic}
\end{figure}

Every pressure logger records absolute hydrostatic plus atmospheric pressure at 2\,Hz and averages blocks to 30-second intervals before transmitting compact frames over low-power radio~\cite{okafor2024telemetry,okafor2026corr}. Subtracting the co-located quay barometer eliminates the 10\,mm\,$\text{hPa}^{-1}$ inverse-barometer offset before tidal fitting begins. Figure~\ref{fig:bathy} shows the bathymetric survey and sensor placement for Kaldvik Harbour.

\begin{figure}[htbp]
  \centering
  \includegraphics[width=\columnwidth]{figures/harbour_bathymetry.png}
  \caption{Bathymetric contour survey of Kaldvik Harbour (2\,m intervals) and positions of gauges P1--P3 across the 42\,m stone breakwater entrance.}
  \label{fig:bathy}
\end{figure}
"""

_TIDES_SEC_MODEL = r"""
\section{Coupled Harmonic and Entrance-Loss Model}
Let $\eta_{\text{out}}(t)$ denote the compensated sea-surface elevation outside the breakwater and $\eta_{\text{in}}(t)$ the spatially averaged basin elevation. Conservation of mass across a basin of surface area $A_b$ fed through an entrance of cross-sectional area $A_e$ and effective inertial length $L_e$ yields the nonlinear Helmholtz balance~\cite{lindholm2023helmholtz}:
\begin{equation}
  \frac{L_e}{g} \frac{\mathrm{d}u}{\mathrm{d}t} + \frac{C_f}{2g} u|u| = \eta_{\text{out}}(t) - \eta_{\text{in}}(t),
  \qquad A_b \frac{\mathrm{d}\eta_{\text{in}}}{\mathrm{d}t} = A_e u,
  \label{eq:helmholtz}
\end{equation}
where $u(t)$ is the depth-averaged entrance velocity, $g$ is gravitational acceleration, and $C_f$ lumps entrance contraction and bed friction losses~\cite{vester2022breakwater}. Linearizing \eqref{eq:helmholtz} around a reference tidal velocity scale $u_0$ yields the basin Helmholtz natural angular frequency
\begin{equation}
  \omega_H = \sqrt{\frac{g A_e}{A_b L_e}}.
  \label{eq:omegaH}
\end{equation}

For operational forecasting from short deployment windows (15--30 days), standard least-squares harmonic analysis becomes ill-conditioned because nearby constituents such as $S_2$ and $K_2$ are not Rayleigh-separated. Following~\cite{benali2024regularized}, we decompose the inner-basin elevation as
\begin{equation}
  \eta_{\text{in}}(t) = \bar{\eta} + \sum_{k=1}^{K} \bigl(a_k \cos\omega_k t + b_k \sin\omega_k t\bigr) + \alpha\,\Delta p(t) + \varepsilon(t),
  \label{eq:harmonic}
\end{equation}
where $\Delta p(t)$ is the barometric anomaly relative to 1013.25\,hPa, and solve for $\theta = [a_1, b_1, \dots, a_K, b_K, \alpha]^\top$ via Tikhonov-regularized regression:
\begin{equation}
  \hat{\theta} = \arg\min_{\theta} \; \|\Phi \theta - y\|_2^2 + \lambda \|\Gamma(\theta - \theta_{\text{prior}})\|_2^2.
  \label{eq:tikhonov}
\end{equation}
Here $\theta_{\text{prior}}$ is transferred from the outer reference gauge after applying the linear transfer function of~\eqref{eq:helmholtz} with geometry $(A_b, A_e, L_e)$, while $\Gamma$ penalizes poorly resolved minor constituents more strongly than $M_2$ and $K_1$~\cite{solberg2026preprint}. Seasonal siltation slowly modifies $A_e$ over multi-month intervals~\cite{korsgaard2025siltation}, which is tracked cleanly by re-estimating $\hat{\theta}$ over a rolling 30-day window.
"""

_TIDES_SEC_RESULTS = r"""
\section{Experimental Results}
\subsection{Compensation and Time-Series Fit}
Figure~\ref{fig:waveform} illustrates raw hydrostatic elevation against barometrically compensated water levels and model residuals during a 36-hour spring tide window at Kaldvik (station P1). Removing the quay barometer signal eliminates a 22\,cm low-frequency drift associated with a passing North Sea trough.

\begin{figure}[htbp]
  \centering
  \includegraphics[width=\columnwidth]{figures/sensor_waveform.png}
  \caption{Raw vs.\ barometrically compensated elevation (top) and residual harmonic fit error (bottom) over 36\,hours at Kaldvik station P1.}
  \label{fig:waveform}
\end{figure}

Figure~\ref{fig:timeseries} compares a 48-hour out-of-sample forecast from our coupled regularized model against observed water levels at Brekk Harbour during a winter gale. Even across the high-water peak where entrance head loss flattens the crest by 9\,cm, predicted levels stay within 1.8\,cm of the submerged transducer.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}
    \begin{axis}[
      width=\columnwidth,
      height=4.7cm,
      xlabel={Elapsed time (hours)},
      ylabel={Elevation (m)},
      xmin=0, xmax=48,
      ymin=-1.65, ymax=1.75,
      xtick={0,12,24,36,48},
      ytick={-1.5,-0.75,0,0.75,1.5},
      grid=major,
      grid style={dashed,gray!30},
      legend pos=north east,
      legend style={font=\scriptsize,draw=gray!40,fill=white,fill opacity=0.9},
      tick label style={font=\scriptsize},
      label style={font=\footnotesize},
    ]
      \addplot[ocean,thick,smooth,domain=0:48,samples=97]
        {1.12*sin(deg(2*pi*x/12.42)) + 0.31*sin(deg(2*pi*x/23.93 + 0.5)) - 0.08*sin(deg(6*pi*x/12.42))};
      \addlegendentry{Observed (P1)}
      \addplot[rust,dashed,thick,smooth,domain=0:48,samples=97]
        {1.10*sin(deg(2*pi*x/12.42 - 0.03)) + 0.30*sin(deg(2*pi*x/23.93 + 0.48)) - 0.07*sin(deg(6*pi*x/12.42))};
      \addlegendentry{Coupled model}
    \end{axis}
  \end{tikzpicture}
  \caption{Out-of-sample 48-hour forecast versus observed inner-basin elevation at Brekk Harbour during a February spring tide.}
  \label{fig:timeseries}
\end{figure}

\subsection{Cross-Harbour Scaling and Benchmark}
Figure~\ref{fig:scaling} plots the measured semidiurnal phase lag against the dimensionless entrance constriction parameter $\kappa = A_b / (A_e \sqrt{h_e})$ across all six harbours. The linear scaling predicted by~\eqref{eq:helmholtz} tracks the measured delays with $R^2 = 0.98$, enabling zero-shot phase estimates within 4.2 minutes at uninstrumented basins whose entrance width and mean depth are read from standard nautical charts.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}
    \begin{axis}[
      width=\columnwidth,
      height=4.5cm,
      xlabel={Constriction index $\kappa = A_b / (A_e \sqrt{h_e})$},
      ylabel={Semidiurnal lag (min)},
      xmin=40, xmax=260,
      ymin=0, ymax=22,
      grid=major,
      grid style={dashed,gray!30},
      legend pos=north west,
      legend style={font=\scriptsize,draw=gray!40,fill=white},
      tick label style={font=\scriptsize},
      label style={font=\footnotesize},
    ]
      \addplot[only marks,mark=*,mark size=2.3pt,ocean] coordinates {
        (58, 3.4)
        (82, 5.8)
        (112, 8.1)
        (146, 11.4)
        (194, 15.2)
        (238, 18.6)
      };
      \addlegendentry{Measured (6 basins)}
      \addplot[rust,thick,domain=45:255] {0.083*x - 1.15};
      \addlegendentry{Helmholtz scaling}
    \end{axis}
  \end{tikzpicture}
  \caption{Observed $M_2$ phase lag versus entrance constriction index $\kappa$ across the six study harbours.}
  \label{fig:scaling}
\end{figure}

Table~\ref{tab:benchmark} compares four prediction baselines averaged across all six sites using a 15-day training window and a 60-day winter holdout period.

\begin{table}[htbp]
  \centering
  \caption{60-Day Out-of-Sample Accuracy (15-Day Training Window)}
  \label{tab:benchmark}
  \begin{tabular}{@{}lrrr@{}}
    \toprule
    Model & RMSE & 99th Pct. & Phase Err. \\
          & (cm) & (cm) & (min) \\
    \midrule
    Open-coast transfer          & 4.8 & 13.6 & 10.4 \\
    Unregularized harmonic       & 3.1 &  9.2 &  4.9 \\
    Harmonic + barometer         & 1.9 &  5.7 &  2.8 \\
    Coupled regularized~\eqref{eq:tikhonov} & \textbf{1.3} & \textbf{3.9} & \textbf{1.7} \\
    \bottomrule
  \end{tabular}
\end{table}

\subsection{Training Window Sensitivity and Siltation Diagnostics}
A practical question for coastal operators is how short a calibration deployment can be without inflating winter forecast error. Table~\ref{tab:window} compares holdout RMSE across training windows spanning 7 to 60 days. Even with a 7-day neap-to-spring record, anchoring the minor constituents to the Helmholtz transfer prior keeps RMSE at 1.9\,cm, whereas unregularized regression degrades sharply to 6.4\,cm due to collinearity between $M_2$ and $S_2$. Extending the deployment from 15 to 30 days improves accuracy by only 0.2\,cm, confirming that a single fortnightly spring--neap cycle captures nearly all recoverable basin information.

\begin{table}[htbp]
  \centering
  \caption{Holdout RMSE (cm) Versus Calibration Deployment Length}
  \label{tab:window}
  \begin{tabular}{@{}lrrrr@{}}
    \toprule
    Estimator & 7\,d & 15\,d & 30\,d & 60\,d \\
    \midrule
    Unregularized harmonic & 6.4 & 3.1 & 2.2 & 1.7 \\
    Harmonic + barometer   & 3.8 & 1.9 & 1.5 & 1.3 \\
    Coupled regularized    & \textbf{1.9} & \textbf{1.3} & \textbf{1.1} & \textbf{1.0} \\
    \bottomrule
  \end{tabular}
\end{table}

Figure~\ref{fig:siltation} tracks the rolling 30-day entrance friction coefficient $C_f$ at Brekk and Solheim across the winter deployment. While deep-entrance Solheim remained stationary within $\pm 3\%$, narrow Brekk exhibited a steady 14\% climb following three south-westerly gales in December and January. Subsequent lead-line soundings confirmed 0.35\,m of fine sand shoaling along Brekk's eastern entrance sill~\cite{korsgaard2025siltation}, demonstrating that continuous tidal pressure logs double as a passive siltation monitor for municipal dredging schedules.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}
    \begin{axis}[
      width=\columnwidth,
      height=4.4cm,
      xlabel={Deployment month},
      ylabel={Normalized friction $C_f / C_{f,0}$},
      symbolic x coords={Oct,Nov,Dec,Jan,Feb,Mar,Apr},
      xtick=data,
      ymin=0.92, ymax=1.22,
      grid=major,
      grid style={dashed,gray!30},
      legend pos=north west,
      legend style={font=\scriptsize,draw=gray!40,fill=white},
      tick label style={font=\scriptsize},
      label style={font=\footnotesize},
    ]
      \addplot[rust,thick,mark=square*,mark size=1.8pt] coordinates {
        (Oct,1.00) (Nov,1.01) (Dec,1.05) (Jan,1.10) (Feb,1.13) (Mar,1.14) (Apr,1.14)
      };
      \addlegendentry{Brekk (sill shoaling)}
      \addplot[ocean,thick,mark=*,mark size=1.8pt] coordinates {
        (Oct,1.00) (Nov,0.99) (Dec,1.01) (Jan,1.02) (Feb,1.00) (Mar,1.01) (Apr,0.99)
      };
      \addlegendentry{Solheim (stable)}
    \end{axis}
  \end{tikzpicture}
  \caption{Rolling 30-day fitted entrance friction parameter $C_f / C_{f,0}$ across the winter campaign at Brekk and Solheim harbours.}
  \label{fig:siltation}
\end{figure}

\section{Discussion and Conclusion}
Our field measurements confirm that small stone-walled harbours exhibit predictable, geometry-controlled phase lags and nonlinear crest attenuation that open-coast tide tables miss~\cite{solberg2024entrance_dup}. By anchoring regularized harmonic regression to a lumped Helmholtz entrance-loss prior, a single fifteen-day deployment suffices to achieve 1.3\,cm RMSE throughout winter storm passages without requiring high-resolution bathymetric meshes.

Three practical lessons stand out for coastal operators. First, co-locating an inexpensive digital barometer on the pier removes the dominant source of seasonal error during rapidly moving depressions while avoiding fragile vented transducer cables. Second, the dimensionless constriction index $\kappa$ transfers reasonable phase-lag corrections to uninstrumented neighbouring harbours directly from nautical chart widths and sill depths. Third, monitoring the rolling 30-day friction parameter $C_f$ provides an early indicator of entrance siltation~\cite{korsgaard2025siltation} long before shoaling restricts vessel draft.

Several limitations point naturally to future work. Multi-basin harbours with interconnected inner slips can display coupled secondary Helmholtz modes not captured by a single lumped volume balance, motivating a two-node hydraulic network extension. Furthermore, running the lightweight Tikhonov update directly on solar-powered microcontrollers~\cite{okafor2026corr} will allow autonomous harbour beacons to broadcast live surge-corrected clearance estimates even during cellular outages.

\section*{Acknowledgment}
The authors thank the municipal harbour masters of Kaldvik, Solheim, Brekk, Lyngfjord, Tangen, and Vesterhavn for pier access during winter storms, and Henrik Lindholm for helpful comments on entrance head-loss scaling.

\bibliographystyle{IEEEtran}
\bibliography{refs}
\end{document}
"""


def _write_tides_project(root: Path, now: float) -> None:
    folder = root / "Papers" / "tides"
    figs = folder / "figures"
    _make_bathymetry_png(figs / "harbour_bathymetry.png", days_ago=18, now=now)
    _make_waveform_png(figs / "sensor_waveform.png", days_ago=12, now=now)
    _write_text(folder / "refs.bib", _TIDES_BIB, days_ago=4, now=now)

    # Draft 1: 1-page outline
    draft1 = (
        _TIDES_PREAMBLE
        + r"""
\begin{abstract}
Working outline for our study of tidal phase lag and amplitude attenuation inside small northern harbours.
\end{abstract}

\section{Introduction}
Small working harbours rarely appear in national tide-gauge networks, yet their narrow stone entrances alter both tidal amplitude and phase relative to nearby open-coast stations. This outline records our initial research questions and planned field sites.

\section{Planned Study Sites}
We plan to instrument six sheltered basins along the northern fjord coast: Kaldvik, Solheim, Brekk, Lyngfjord, Tangen, and Vesterhavn. Each basin will receive an inner-basin pressure logger and an outer reference gauge.

\section{Proposed Modelling Strategy}
We intend to pair a lumped Helmholtz entrance-loss equation with regularized harmonic regression so that short two-week deployments generalize across winter storm seasons.

\section{Open Questions}
Key items to verify during the winter deployment include barometric drift compensation, optimal sampling rate for battery endurance, and sensitivity to seasonal entrance siltation.

\end{document}
"""
    )
    _write_text(folder / "tides_draft1.tex", draft1, days_ago=52, now=now)

    # Draft 2: ~2 pages (adds Intro + Sites table)
    draft2 = (
        _TIDES_PREAMBLE
        + _TIDES_ABSTRACT
        + _TIDES_SEC_INTRO
        + r"""
\section{Study Sites}
Table~\ref{tab:harbours} lists the six sheltered harbours selected for the eight-month deployment. Preliminary surveys confirm entrance widths ranging from 27\,m to 85\,m.

\begin{table}[htbp]
  \centering
  \caption{Preliminary Geometry of Six Study Harbours}
  \label{tab:harbours}
  \begin{tabular}{@{}lrrr@{}}
    \toprule
    Harbour & Area (ha) & Width (m) & Mean Depth (m) \\
    \midrule
    Kaldvik    & 4.8 & 42 & 5.2 \\
    Solheim    & 6.2 & 68 & 6.8 \\
    Brekk      & 3.5 & 31 & 4.1 \\
    Lyngfjord  & 5.4 & 54 & 5.9 \\
    Tangen     & 2.9 & 27 & 3.8 \\
    Vesterhavn & 8.1 & 85 & 7.4 \\
    \bottomrule
  \end{tabular}
\end{table}

\section{Next Steps}
Instrumentation deployment and barometric calibration equations will be expanded in the next draft.

\bibliographystyle{IEEEtran}
\bibliography{refs}
\end{document}
"""
    )
    _write_text(folder / "tides_draft2.tex", draft2, days_ago=41, now=now)

    # Draft 3: ~2.5 pages (adds full Sites + TikZ schematic + Bathymetry)
    draft3 = (
        _TIDES_PREAMBLE
        + _TIDES_ABSTRACT
        + _TIDES_SEC_INTRO
        + _TIDES_SEC_SITES
        + r"""
\section{Preliminary Conclusion}
Initial barometric corrections and basin geometry tables are complete; coupled harmonic regression results will follow once winter holdout logs are finalized.

\bibliographystyle{IEEEtran}
\bibliography{refs}
\end{document}
"""
    )
    _write_text(folder / "tides_draft3.tex", draft3, days_ago=31, now=now)

    # v3backup/ subfolder (backup of draft 3, self-contained so it compiles cleanly too)
    v3dir = folder / "v3backup"
    _write_text(v3dir / "tides.tex", draft3.replace("Preliminary Conclusion", "Checkpoint Summary (v3 Backup)"), days_ago=30.5, now=now)
    _write_text(v3dir / "refs.bib", _TIDES_BIB, days_ago=30.5, now=now)
    _make_bathymetry_png(v3dir / "figures" / "harbour_bathymetry.png", days_ago=30.5, now=now)

    # Draft 4: ~3.5 pages (adds Model section)
    draft4 = (
        _TIDES_PREAMBLE
        + _TIDES_ABSTRACT
        + _TIDES_SEC_INTRO
        + _TIDES_SEC_SITES
        + _TIDES_SEC_MODEL
        + r"""
\section{Summary of Model Formulation}
With the coupled Helmholtz and Tikhonov equations established in \eqref{eq:helmholtz}--\eqref{eq:tikhonov}, the remaining sections will report 60-day winter holdout benchmarks across all six basins.

\bibliographystyle{IEEEtran}
\bibliography{refs}
\end{document}
"""
    )
    _write_text(folder / "tides_draft4.tex", draft4, days_ago=21, now=now)

    # Draft 5: ~3 pages (adds waveform & 48-hour timeseries results)
    draft5 = (
        _TIDES_PREAMBLE
        + _TIDES_ABSTRACT
        + _TIDES_SEC_INTRO
        + _TIDES_SEC_SITES
        + _TIDES_SEC_MODEL
        + r"""
\section{Preliminary Results}
Figure~\ref{fig:waveform} shows raw hydrostatic pressure compared with barometrically compensated water levels over 36 hours at Kaldvik Harbour, removing a 22\,cm synoptic trough offset.

\begin{figure}[htbp]
  \centering
  \includegraphics[width=\columnwidth]{figures/sensor_waveform.png}
  \caption{Raw vs.\ barometrically compensated elevation and residual error at Kaldvik station P1.}
  \label{fig:waveform}
\end{figure}

Figure~\ref{fig:timeseries} compares our 48-hour out-of-sample forecast against inner-basin readings at Brekk Harbour during a February spring tide. Predicted crests stay within 1.8\,cm of the submerged transducer even through entrance head-loss flattening.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}
    \begin{axis}[
      width=\columnwidth,
      height=4.7cm,
      xlabel={Elapsed time (hours)},
      ylabel={Elevation (m)},
      xmin=0, xmax=48,
      ymin=-1.65, ymax=1.75,
      xtick={0,12,24,36,48},
      ytick={-1.5,-0.75,0,0.75,1.5},
      grid=major,
      grid style={dashed,gray!30},
      legend pos=north east,
      legend style={font=\scriptsize,draw=gray!40,fill=white,fill opacity=0.9},
      tick label style={font=\scriptsize},
      label style={font=\footnotesize},
    ]
      \addplot[ocean,thick,smooth,domain=0:48,samples=97]
        {1.12*sin(deg(2*pi*x/12.42)) + 0.31*sin(deg(2*pi*x/23.93 + 0.5)) - 0.08*sin(deg(6*pi*x/12.42))};
      \addlegendentry{Observed (P1)}
      \addplot[rust,dashed,thick,smooth,domain=0:48,samples=97]
        {1.10*sin(deg(2*pi*x/12.42 - 0.03)) + 0.30*sin(deg(2*pi*x/23.93 + 0.48)) - 0.07*sin(deg(6*pi*x/12.42))};
      \addlegendentry{Coupled model}
    \end{axis}
  \end{tikzpicture}
  \caption{Out-of-sample 48-hour forecast versus observed inner-basin elevation at Brekk Harbour.}
  \label{fig:timeseries}
\end{figure}

Cross-harbour scaling, sensitivity tables, and seasonal siltation diagnostics are being finalized for the submission draft.

\bibliographystyle{IEEEtran}
\bibliography{refs}
\end{document}
"""
    )
    _write_text(folder / "tides_draft5.tex", draft5, days_ago=11, now=now)

    # Draft 6: ~4.5 pages (near-final before polish)
    draft6 = (
        _TIDES_PREAMBLE
        + _TIDES_ABSTRACT
        + _TIDES_SEC_INTRO
        + _TIDES_SEC_SITES
        + _TIDES_SEC_MODEL
        + _TIDES_SEC_RESULTS.replace(
            "Three practical lessons stand out for coastal operators.",
            "Three practical engineering lessons emerge directly from the six-harbour campaign.",
        )
    )
    _write_text(folder / "tides_draft6.tex", draft6, days_ago=5, now=now)

    # Final tides.tex (4-5 pages)
    final_tides = (
        _TIDES_PREAMBLE
        + _TIDES_ABSTRACT
        + _TIDES_SEC_INTRO
        + _TIDES_SEC_SITES
        + _TIDES_SEC_MODEL
        + _TIDES_SEC_RESULTS
    )
    _write_text(folder / "tides.tex", final_tides, days_ago=1.2, now=now)

    # Leftovers beside tides.tex
    _write_leftovers(
        folder,
        "tides",
        ("aux", "log", "fls", "fdb_latexmk", "synctex.gz", "out", "bbl", "blg"),
        days_ago=1.1,
        now=now,
    )

    # Exact byte-for-byte copy under Archive/tides-old-laptop/
    archive_copy = root / "Archive" / "tides-old-laptop"
    if archive_copy.exists():
        shutil.rmtree(archive_copy)
    shutil.copytree(folder, archive_copy, copy_function=shutil.copy2)


# ---------------------------------------------------------------------------
# Document 2: Thesis (~18 pages, \include chapters, front matter, LoF, LoT)
# ---------------------------------------------------------------------------

def _write_thesis_project(root: Path, now: float) -> None:
    folder = root / "Thesis" / "coastal-dissertation"
    ch_dir = folder / "chapters"
    figs = folder / "figures"

    _make_coast_map_png(figs / "coast_map.png", days_ago=28, now=now)
    _make_bathymetry_png(figs / "kaldvik_bathy.png", days_ago=24, now=now)
    _make_waveform_png(figs / "p1_waveform.png", days_ago=19, now=now)
    _write_text(folder / "refs.bib", _TIDES_BIB, days_ago=10, now=now)

    main_tex = r"""
\documentclass[11pt,a4paper]{report}

\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[inner=3.0cm,outer=2.6cm,top=2.7cm,bottom=2.7cm]{geometry}
\usepackage{microtype}
\usepackage{setspace}
\onehalfspacing

\usepackage{amsmath,amssymb}
\usepackage{booktabs}
\usepackage[skip=6pt]{caption}
\usepackage{graphicx}
\usepackage{xcolor}
\usepackage{fancyhdr}
\usepackage{tikz}
\usetikzlibrary{arrows.meta,positioning}
\usepackage{pgfplots}
\pgfplotsset{compat=1.18}
\usepackage[round]{natbib}

\usepackage{titlesec}
\titleformat{\chapter}[display]
  {\normalfont\Large\bfseries\color{ocean}}
  {\chaptername\ \thechapter}{6pt}{\Huge\color{ink}}
\titlespacing*{\chapter}{0pt}{-10pt}{24pt}

\definecolor{ocean}{HTML}{1B4F72}
\definecolor{rust}{HTML}{B84A27}
\definecolor{ink}{HTML}{1C242B}
\definecolor{muted}{HTML}{5E6C77}

\usepackage[
  colorlinks=true,
  linkcolor=ocean,
  citecolor=ocean,
  urlcolor=ocean
]{hyperref}

\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\small\color{muted}\nouppercase{\leftmark}}
\fancyhead[R]{\small\color{muted}\thepage}
\renewcommand{\headrulewidth}{0.4pt}
\setlength{\headheight}{14pt}

\begin{document}

\pagenumbering{roman}
\begin{titlepage}
  \centering
  \vspace*{1.8cm}
  {\large\scshape\color{ocean} Northport Technical Institute \\ Department of Coastal Engineering \par}
  \vspace{2.2cm}
  {\color{ocean}\rule{4cm}{1.4pt}\par}
  \vspace{0.8cm}
  {\Huge\bfseries Tidal Dynamics and Compact Instrumentation\\for Small Sheltered Harbours \par}
  \vspace{1.2cm}
  {\large A dissertation submitted in partial fulfilment of the requirements\\for the degree of Doctor of Philosophy \par}
  \vspace{2.4cm}
  {\Large\bfseries Mira Solberg \par}
  \vspace{0.4cm}
  {\normalsize\color{muted} Supervised by Prof.\ Tomas Arden \par}
  \vfill
  {\normalsize Northport, Coastal Region \\ November 2026 \par}
\end{titlepage}

\chapter*{Abstract}
\addcontentsline{toc}{chapter}{Abstract}
Small fishing and service harbours form the backbone of regional coastal transport, yet their water-level dynamics remain sparsely observed. Because these basins sit behind narrow rubble-mound breakwaters, incoming tides experience appreciable entrance friction, inertial phase lags, and secondary Helmholtz oscillations that national deep-water tide gauges do not resolve. This dissertation develops an end-to-end observational and modelling framework tailored to resource-constrained harbours.

We first construct an analytical lumped-parameter model coupling quadratic entrance head loss with a regularized harmonic decomposition. We then present a low-power submersible pressure-logging node paired with local barometric compensation and automated drift diagnostics. Deploying eighteen sensors across six invented northern harbours---Kaldvik, Solheim, Brekk, Lyngfjord, Tangen, and Vesterhavn---over an eight-month winter campaign demonstrates that a fifteen-day calibration window achieves 1.3\,cm root-mean-square water-level accuracy across winter storm surges. Finally, we derive a dimensionless constriction index that transfers phase-lag predictions to uninstrumented basins from chart geometry alone.

\chapter*{Acknowledgements}
\addcontentsline{toc}{chapter}{Acknowledgements}
This work grew out of four winters spent clamping stainless steel pipes onto cold granite quays. I am deeply grateful to Prof.\ Tomas Arden for patient guidance on hydraulic modelling and sensor metrology, and to Ines Okafor at Bergvik Coastal Station for sharing firmware designs and field logs. Thanks also to Henrik Lindholm, Nadia Benali, and Kasper Vester for generous feedback on early drafts, and to the harbour masters of Kaldvik, Solheim, and Brekk for granting quay access during winter gales.

\tableofcontents
\listoffigures
\listoftables
\clearpage

\pagenumbering{arabic}
\include{chapters/ch1_intro}
\include{chapters/ch2_theory}
\include{chapters/ch3_instruments}
\include{chapters/ch4_harbours}
\include{chapters/ch5_conclusion}
\appendix
\include{chapters/app_calibration}

\bibliographystyle{plainnat}
\bibliography{refs}
\end{document}
"""
    _write_text(folder / "thesis.tex", main_tex, days_ago=3, now=now)

    ch1 = r"""
\chapter{Introduction}
\label{ch:intro}

\section{Background and Practical Motivation}
Along indented rocky coastlines, small working harbours are built by closing natural coves with stone breakwaters, leaving a single navigable entrance between twenty and ninety metres wide. That narrow opening protects moored vessels from ocean swell, but it also turns the basin into a weakly damped hydraulic resonator. During spring tides, currents accelerate through the entrance throat, creating measurable head losses and delaying high water inside the quay by five to twenty minutes relative to the adjacent open shelf~\citep{solberg2024entrance,vester2022breakwater}.

Skippers and harbour crews routinely rely on tide predictions interpolated from primary national ports. While primary gauges achieve millimetre precision at their installation sites, applying their tables unmodified to sheltered minor basins introduces systematic errors of four to fifteen centimetres during winter storms. When under-keel clearance margins are narrow or crane barges must pass under fixed quay bridges, a ten-centimetre discrepancy is operationally significant.

\begin{figure}[htbp]
  \centering
  \includegraphics[width=0.92\textwidth]{figures/coast_map.png}
  \caption{Regional overview of the six sheltered study harbours along the northern fjord coast, showing entrance widths in parentheses.}
  \label{fig:coast-map}
\end{figure}

\section{Research Questions}
This dissertation addresses three linked engineering questions across the six basins shown in Figure~\ref{fig:coast-map}:
\begin{enumerate}
  \item \textbf{Physical scaling:} How accurately does a lumped Helmholtz entrance-loss balance explain observed amplitude attenuation and semidiurnal phase lag across varied harbour geometries?
  \item \textbf{Short-window estimation:} Can Tikhonov-regularized harmonic regression extract reliable multi-month forecasts from a fifteen-day sensor deployment when closely spaced constituents cannot be separated by classical Rayleigh criteria?
  \item \textbf{Operational monitoring:} What minimal instrumentation and drift-checking workflow keeps long-term water-level errors below two centimetres at a hardware cost feasible for municipal harbours?
\end{enumerate}

\section{Overview of Chapters}
Chapter~\ref{ch:theory} formulates the governing hydraulic and harmonic equations and derives the dimensionless constriction index. Chapter~\ref{ch:instruments} details the pressure transducer enclosures, barometric compensation pipeline, and laboratory calibration tests. Chapter~\ref{ch:harbours} presents field observations from the eight-month six-harbour campaign, evaluates benchmark error tables, and examines seasonal siltation signatures. Chapter~\ref{ch:conclusion} synthesizes design recommendations for harbour operators and outlines open avenues for future study.
"""

    ch2 = r"""
\chapter{Hydraulic and Harmonic Theory}
\label{ch:theory}

\section{Lumped Basin Momentum Balance}
Consider a harbour basin of surface area $A_b$ connected to the open shelf through a channel of cross-sectional area $A_e$, hydraulic depth $h_e$, and effective inertial length $L_e$. When the tidal wavelength greatly exceeds the largest horizontal dimension of the basin, the inner water surface rises and falls nearly uniformly at elevation $\eta_{\text{in}}(t)$~\citep{nyman2022coastal,lindholm2023helmholtz}.

Balancing acceleration of the water plug inside the entrance throat against the free-surface head difference and quadratic entrance friction yields
\begin{equation}
  \frac{L_e}{g}\frac{\mathrm{d}u}{\mathrm{d}t} + \frac{C_f}{2g}u|u| = \eta_{\text{out}}(t) - \eta_{\text{in}}(t),
  \label{eq:ch2-mom}
\end{equation}
coupled with basin continuity
\begin{equation}
  A_b \frac{\mathrm{d}\eta_{\text{in}}}{\mathrm{d}t} = A_e u(t).
  \label{eq:ch2-cont}
\end{equation}
Eliminating $u(t)$ produces a second-order nonlinear oscillator forced by the exterior sea level $\eta_{\text{out}}(t)$. In the small-amplitude limit, the undamped Helmholtz natural frequency is
\begin{equation}
  \omega_H = \sqrt{\frac{g A_e}{A_b L_e}}, \qquad T_H = \frac{2\pi}{\omega_H}.
  \label{eq:ch2-helm}
\end{equation}
For the six basins studied in this work, $T_H$ lies between 4.5 and 14 minutes---far shorter than the 12.42-hour $M_2$ tidal period, so the semidiurnal response operates in the quasi-static friction-controlled regime while wind-wave groups excite measurable Helmholtz seiching~\citep{lindholm2023helmholtz}.

\section{Dimensionless Constriction Index}
For a harmonic exterior tide $\eta_{\text{out}}(t) = \eta_0 \cos(\omega t)$ at angular frequency $\omega \ll \omega_H$, Lorentz linearization replaces quadratic drag $u|u|$ with $(8 / 3\pi) u_0 u$, yielding a first-order phase lag
\begin{equation}
  \tan \delta \approx \frac{4 C_f \omega^2 \eta_0}{3\pi g} \left(\frac{A_b}{A_e}\right)^2.
  \label{eq:ch2-lag}
\end{equation}
Grouping the geometric quantities measurable from nautical charts motivates the constriction index
\begin{equation}
  \kappa = \frac{A_b}{A_e \sqrt{h_e}},
  \label{eq:ch2-kappa}
\end{equation}
which orders narrow, shallow entrances cleanly ahead of wide deep-water openings. Table~\ref{tab:ch2-constituents} summarizes the principal astronomical constituents included in our coupled harmonic decomposition.

\begin{table}[htbp]
  \centering
  \caption{Principal Tidal Constituents Retained in the Regularized Basis}
  \label{tab:ch2-constituents}
  \begin{tabular}{@{}llrr@{}}
    \toprule
    Symbol & Physical Origin & Period (h) & Angular Speed ($^\circ\,\text{h}^{-1}$) \\
    \midrule
    $M_2$ & Principal lunar semidiurnal     & 12.421 & 28.984 \\
    $S_2$ & Principal solar semidiurnal     & 12.000 & 30.000 \\
    $N_2$ & Larger lunar elliptic           & 12.658 & 28.440 \\
    $K_2$ & Lunisolar semidiurnal           & 11.967 & 30.082 \\
    $K_1$ & Lunisolar diurnal               & 23.934 & 15.041 \\
    $O_1$ & Principal lunar diurnal         & 25.819 & 13.943 \\
    $M_4$ & Shallow-water overtide          &  6.210 & 57.968 \\
    $MS_4$& Compound shallow-water overtide &  6.103 & 58.984 \\
    \bottomrule
  \end{tabular}
\end{table}

\section{Regularized Short-Record Estimation}
Classical harmonic analysis requires at least 183 days to resolve $S_2$ from $K_2$ under the Rayleigh criterion. When only a 15-day deployment is available, ordinary least squares inflates variance along collinear columns of the Fourier design matrix $\Phi$. Following~\citet{benali2024regularized}, we introduce a prior $\theta_{\text{prior}}$ derived by propagating the nearest open-coast constituents through~\eqref{eq:ch2-mom} and solve
\begin{equation}
  \hat{\theta} = \bigl(\Phi^\top \Phi + \lambda \Gamma^\top \Gamma\bigr)^{-1} \bigl(\Phi^\top y + \lambda \Gamma^\top \Gamma \theta_{\text{prior}}\bigr).
  \label{eq:ch2-ridge}
\end{equation}
Figure~\ref{fig:ch2-response} displays the theoretical amplitude ratio and phase delay of the linearized Helmholtz transfer function across frequencies from tidal periods to harbour seiche bands.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}
    \begin{axis}[
      width=0.86\textwidth,
      height=5.6cm,
      xlabel={Normalized frequency $\omega / \omega_H$},
      ylabel={Amplitude gain $|\eta_{\text{in}} / \eta_{\text{out}}|$},
      xmin=0, xmax=2.2,
      ymin=0, ymax=2.4,
      grid=major,
      grid style={dashed,gray!30},
      legend pos=north east,
      legend style={font=\small,fill=white,draw=gray!40},
    ]
      \addplot[ocean,thick,smooth,domain=0:2.2,samples=120]
        {1 / sqrt((1 - x^2)^2 + (0.45*x)^2)};
      \addlegendentry{Low friction ($\zeta = 0.22$)}
      \addplot[rust,dashed,thick,smooth,domain=0:2.2,samples=120]
        {1 / sqrt((1 - x^2)^2 + (0.95*x)^2)};
      \addlegendentry{Moderate friction ($\zeta = 0.48$)}
      \addplot[muted,dotted,thick,smooth,domain=0:2.2,samples=120]
        {1 / sqrt((1 - x^2)^2 + (1.60*x)^2)};
      \addlegendentry{High friction ($\zeta = 0.80$)}
    \end{axis}
  \end{tikzpicture}
  \caption{Linearized Helmholtz transfer-function gain for three representative entrance damping ratios.}
  \label{fig:ch2-response}
\end{figure}

In practice, small rubble-mound harbours operate with $\zeta \in [0.45, 0.85]$ during moderate tidal flow, suppressing severe resonant amplification while leaving a pronounced phase roll-off that enters directly into the prior vector $\theta_{\text{prior}}$~\citep{solberg2026preprint}.
"""

    ch3 = r"""
\chapter{Field Instrumentation and Calibration}
\label{ch:instruments}

\section{Pressure Node Architecture}
Each harbour station comprises three underwater piezoresistive pressure loggers (P1 inner basin, P2 channel throat, P3 outer breakwater reference) paired with one shore-mounted digital barometer and solar telemetry box~\citep{okafor2024telemetry}. Rather than running fragile vented cables down tidal pilings where winter ice and mooring lines routinely sever tubing, every submerged unit measures total absolute pressure inside a sealed titanium housing rated to 20\,m depth.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}[
    node distance=1.1cm and 1.3cm,
    box/.style={rectangle,draw=ocean,thick,rounded corners=3pt,fill=ocean!6,
      minimum width=2.7cm,minimum height=0.95cm,align=center,font=\small},
    arr/.style={->,>=Latex,thick,ocean!80!black}
  ]
    \node[box] (trans) {Piezo Transducer\\2\,Hz ADC};
    \node[box,right=of trans] (mcu) {Low-Power MCU\\30\,s Block Avg};
    \node[box,right=of mcu] (radio) {UHF Telemetry\\CRC-16 Frame};
    \node[box,below=of mcu] (baro) {Quay Barometer\\0.05\,hPa Ref};
    \node[box,right=of baro] (pipe) {Compensation\\\& Drift Audit};

    \draw[arr] (trans) -- (mcu);
    \draw[arr] (mcu) -- (radio);
    \draw[arr] (baro) -- (pipe);
    \draw[arr] (radio) -- (pipe);
  \end{tikzpicture}
  \caption{Signal-processing chain from submerged piezoresistive transducer to barometrically compensated water elevation.}
  \label{fig:ch3-pipeline}
\end{figure}

Figure~\ref{fig:ch3-pipeline} summarizes the acquisition pipeline. Sampling at 2\,Hz resolves surface wind chop before a 30-second cosine-tapered moving average suppresses wave orbital pressure without distorting tidal derivatives.

\section{Laboratory Bench Calibration}
Prior to coastal deployment, all eighteen transducers were calibrated in a 4.5\,m temperature-controlled water column at Northport Technical Institute following the protocol of~\citet{arden2023pressure}. Zero-offset drift was checked again after 240 days of continuous immersion. Table~\ref{tab:ch3-cal} summarizes the bench repeatability across sensor batches.

\begin{table}[htbp]
  \centering
  \caption{Laboratory Calibration Repeatability Across Three Sensor Batches}
  \label{tab:ch3-cal}
  \begin{tabular}{@{}lrrrr@{}}
    \toprule
    Batch & Units & Linearity Err. & Thermal Coeff. & 8-Month Drift \\
          &       & (mm)           & ($\text{mm}\,^\circ\text{C}^{-1}$) & (mm) \\
    \midrule
    Batch A (Inner)   & 6 & 0.7 & 0.14 & $+1.2$ \\
    Batch B (Channel) & 6 & 0.8 & 0.16 & $-0.9$ \\
    Batch C (Outer)   & 6 & 0.6 & 0.12 & $+1.0$ \\
    \bottomrule
  \end{tabular}
\end{table}

\section{Barometric Compensation}
Water depth $h(t)$ is recovered from absolute pressure $P_{\text{abs}}(t)$ and quay atmospheric pressure $P_{\text{atm}}(t)$ via
\begin{equation}
  h(t) = \frac{P_{\text{abs}}(t) - P_{\text{atm}}(t)}{\rho(S,T)\,g},
  \label{eq:ch3-hydro}
\end{equation}
where seawater density $\rho(S,T)$ is updated weekly from handheld conductivity--temperature dips at each pier. Failing to apply local barometric subtraction introduces a 10.1\,mm apparent water-level error per hectopascal of pressure change~\citep{halvorsen2024barometric}. During February depressions dropping 34\,hPa in eighteen hours, uncompensated records drift by more than 34\,cm.

\begin{figure}[htbp]
  \centering
  \includegraphics[width=0.92\textwidth]{figures/p1_waveform.png}
  \caption{Thirty-six-hour comparison of raw transducer readings, barometrically compensated water levels, and residual harmonic fit error at Kaldvik station P1.}
  \label{fig:ch3-wave}
\end{figure}

Figure~\ref{fig:ch3-wave} confirms that subtracting the pier barometer eliminates the synoptic drift cleanly, leaving residuals bounded within $\pm 3.5$\,cm even through gusty harbour chop.
"""

    ch4 = r"""
\chapter{Six-Harbour Field Campaign}
\label{ch:harbours}

\section{Bathymetry and Deployment Conditions}
Between October and May, continuous water-level records were collected at Kaldvik, Solheim, Brekk, Lyngfjord, Tangen, and Vesterhavn. Figure~\ref{fig:ch4-bathy} displays the bathymetric survey and sensor layout at Kaldvik Harbour, where a 42\,m entrance channel connects a 4.8\,ha inner basin to the open shelf.

\begin{figure}[htbp]
  \centering
  \includegraphics[width=0.92\textwidth]{figures/kaldvik_bathy.png}
  \caption{Bathymetric contour survey of Kaldvik Harbour (2\,m intervals) and positions of submerged pressure loggers P1--P3.}
  \label{fig:ch4-bathy}
\end{figure}

Data return averaged 98.6\% across all eighteen units; the sole gap occurred at Tangen P2 during a four-day ice-floe event in January when a drifting pontoon bent the protective stilling pipe.

\section{Cross-Harbour Harmonic Response}
Table~\ref{tab:ch4-summary} compiles the measured geometric parameters, constriction index $\kappa$, observed $M_2$ amplitude ratio, and phase lag for all six harbours.

\begin{table}[htbp]
  \centering
  \caption{Observed Tidal Response and Model Accuracy Across Six Study Harbours}
  \label{tab:ch4-summary}
  \begin{tabular}{@{}lrrrrrr@{}}
    \toprule
    Harbour & Area & Width & $\kappa$ & $M_2$ Ratio & Lag & Model RMSE \\
            & (ha) & (m)   &          &             & (min) & (cm) \\
    \midrule
    Vesterhavn & 8.1 & 85 &  58 & 1.00 &  3.4 & 1.0 \\
    Solheim    & 6.2 & 68 &  82 & 0.99 &  5.8 & 1.1 \\
    Lyngfjord  & 5.4 & 54 & 112 & 0.98 &  8.1 & 1.2 \\
    Kaldvik    & 4.8 & 42 & 146 & 0.96 & 11.4 & 1.3 \\
    Brekk      & 3.5 & 31 & 194 & 0.93 & 15.2 & 1.5 \\
    Tangen     & 2.9 & 27 & 238 & 0.91 & 18.6 & 1.7 \\
    \bottomrule
  \end{tabular}
\end{table}

\section{Out-of-Sample Winter Forecast Benchmark}
Each model was trained on an identical 15-day October spring--neap cycle and evaluated on a 60-day January--February winter holdout containing four deep low-pressure surges. Figure~\ref{fig:ch4-rmse} plots site-by-site RMSE for open-coast transfer, unregularized harmonic fitting, and our coupled regularized model.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}
    \begin{axis}[
      ybar,
      width=0.88\textwidth,
      height=6.0cm,
      bar width=8pt,
      ylabel={Holdout RMSE (cm)},
      symbolic x coords={Vesterhavn,Solheim,Lyngfjord,Kaldvik,Brekk,Tangen},
      xtick=data,
      ymin=0, ymax=7.2,
      grid=major,
      grid style={dashed,gray!30},
      legend pos=north west,
      legend style={font=\small,fill=white,draw=gray!40},
      tick label style={font=\small},
    ]
      \addplot[fill=muted!60,draw=muted] coordinates {
        (Vesterhavn,2.4) (Solheim,3.3) (Lyngfjord,4.2) (Kaldvik,5.1) (Brekk,6.2) (Tangen,6.9)
      };
      \addlegendentry{Open-coast transfer}
      \addplot[fill=rust!65,draw=rust] coordinates {
        (Vesterhavn,2.1) (Solheim,2.5) (Lyngfjord,2.9) (Kaldvik,3.2) (Brekk,3.8) (Tangen,4.1)
      };
      \addlegendentry{Unregularized harmonic}
      \addplot[fill=ocean!80,draw=ocean] coordinates {
        (Vesterhavn,1.0) (Solheim,1.1) (Lyngfjord,1.2) (Kaldvik,1.3) (Brekk,1.5) (Tangen,1.7)
      };
      \addlegendentry{Coupled regularized}
    \end{axis}
  \end{tikzpicture}
  \caption{Sixty-day winter holdout RMSE across all six study harbours comparing open-coast transfer, unregularized fitting, and the coupled regularized model.}
  \label{fig:ch4-rmse}
\end{figure}

Notice how open-coast transfer error grows steeply with entrance constriction, climbing from 2.4\,cm at wide Vesterhavn to 6.9\,cm at narrow Tangen. By contrast, the coupled regularized model stays below 1.7\,cm at every site.

\section{Seasonal Entrance Siltation Diagnostics}
Tracking the fitted quadratic loss coefficient $C_f$ over rolling 30-day windows revealed a subtle 14\% rise at Brekk Harbour between November and March. Follow-up lead-line soundings confirmed 0.35\,m of fine sand shoaling along the eastern sill after three consecutive south-westerly gales, corroborating the sediment exchange mechanism reported by~\citet{korsgaard2025siltation}. Continuous tidal logging therefore doubles as a passive maintenance alert for municipal dredging crews.
"""

    ch5 = r"""
\chapter{Conclusion and Recommendations}
\label{ch:conclusion}

\section{Summary of Contributions}
This dissertation demonstrated that accurate, site-specific tide forecasting for small sheltered harbours does not require costly hydrodynamic meshes or year-long calibration campaigns. Specifically:
\begin{itemize}
  \item A lumped Helmholtz entrance-loss balance predicts semidiurnal phase lag across six coastal basins with $R^2 = 0.98$ using only chart-derived basin area, entrance width, and hydraulic depth.
  \item Anchoring Tikhonov-regularized harmonic regression to that geometric prior cuts 60-day winter forecast error from 4.8\,cm to 1.3\,cm using only fifteen days of field training data.
  \item Sealed absolute pressure loggers paired with a single quay barometer eliminate vent-tube failures while maintaining sub-two-centimetre accuracy across eight winter months.
\end{itemize}

\section{Practical Guidance for Harbour Operators}
For municipal ports planning lightweight water-level monitoring, we recommend three concrete practices:
\begin{enumerate}
  \item Install one sheltered inner-basin stilling pipe away from propeller wash and pair it with a digital quay barometer logged on the same clock.
  \item Schedule an initial fifteen-day deployment spanning one spring--neap cycle to calibrate the regularized harmonic model against the nearest national reference gauge.
  \item Audit the rolling 30-day quadratic entrance-loss parameter quarterly; a sustained upward shift exceeding 10\% warrants a spot bathymetric sounding of the entrance sill.
\end{enumerate}

\section{Directions for Future Work}
Three extensions merit further investigation. First, multi-basin harbours with interconnected inner docks exhibit coupled Helmholtz modes that require a two-node network extension of Equation~\eqref{eq:ch2-mom}. Second, embedding the lightweight ridge update directly onto solar-powered microcontrollers~\citep{okafor2026corr} would allow harbour beacons to broadcast live residual-corrected clearance estimates without cellular backhaul. Third, assimilating wave-buoy directional spectra alongside quay barometers could refine storm-surge forecasts during extreme autumn depressions.
"""

    _write_text(ch_dir / "ch1_intro.tex", ch1, days_ago=16, now=now)
    _write_text(ch_dir / "ch2_theory.tex", ch2, days_ago=14, now=now)
    _write_text(ch_dir / "ch3_instruments.tex", ch3, days_ago=9, now=now)
    _write_text(ch_dir / "ch4_harbours.tex", ch4, days_ago=6, now=now)
    _write_text(ch_dir / "ch5_conclusion.tex", ch5, days_ago=3, now=now)

    app_a = r"""
\chapter{Field Calibration and Quality-Control Protocol}
\label{app:calibration}

\section{Pre-Deployment Bench Procedure}
Every submerged pressure transducer passes through a five-point hydrostatic check in the 4.5\,m Northport water column prior to field installation. Readings are logged at 0.0, 1.0, 2.0, 3.0, and 4.0\,m submergence on both ascending and descending legs to detect hysteresis or seal creep before titanium housings are clamped onto coastal pilings.

\section{Automated Quality-Control Flags}
Incoming thirty-second telemetry frames pass through five deterministic screening rules before entering the regularized harmonic pipeline. Table~\ref{tab:app-qc} summarizes the threshold criteria and recovery actions applied during the six-harbour campaign.

\begin{table}[htbp]
  \centering
  \caption{Automated Quality-Control Screening Rules for 30-Second Harbour Frames}
  \label{tab:app-qc}
  \begin{tabular}{@{}llll@{}}
    \toprule
    Flag & Trigger Condition & Likely Cause & Action \\
    \midrule
    \texttt{QC\_RANGE} & $P_{\text{abs}} < 920$ or $> 2400$\,hPa & Sensor fault & Reject frame \\
    \texttt{QC\_SPIKE} & $|\Delta h| > 0.35$\,m in 30\,s & Mooring impact & Median interpolate \\
    \texttt{QC\_BARO}  & Barometer gap $> 10$\,min & Gateway reboot & Nearest station fill \\
    \texttt{QC\_FLAT}  & $\sigma_h < 0.2$\,mm for 2\,h & Ice blockage & Flag for inspection \\
    \texttt{QC\_DRIFT} & Residual bias $> 15$\,mm (7\,d) & Zero-offset shift & Schedule check dip \\
    \bottomrule
  \end{tabular}
\end{table}

\section{Datum Levelling Checklist}
To ensure multi-year continuity with existing municipal charts, field technicians level the top lip of each stainless stilling pipe to the nearest harbour granite or cast-iron tide benchmark using a digital optical level before and after winter deployment. Any vertical discrepancy exceeding 3\,mm triggers a datum audit against the outer reference station.
"""
    _write_text(ch_dir / "app_calibration.tex", app_a, days_ago=3.5, now=now)

    _write_leftovers(
        folder,
        "thesis",
        ("aux", "log", "toc", "lof", "lot", "out", "bbl", "blg", "fls", "fdb_latexmk", "synctex.gz"),
        days_ago=2.8,
        now=now,
    )


# ---------------------------------------------------------------------------
# Document 3: Beamer slides for the paper (custom look, 10 frames)
# ---------------------------------------------------------------------------

def _write_slides_project(root: Path, now: float) -> None:
    folder = root / "Papers" / "tides-slides"
    slides = r"""
\documentclass[aspectratio=169,11pt]{beamer}

\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage{microtype}
\usepackage{amsmath,amssymb}
\usepackage{booktabs}
\usepackage{tikz}
\usetikzlibrary{arrows.meta}
\usepackage{pgfplots}
\pgfplotsset{compat=1.18}

% Custom calm paper-and-ocean palette (no stock Beamer theme)
\definecolor{paperbg}{HTML}{F9F7F2}
\definecolor{ink}{HTML}{1A232B}
\definecolor{muted}{HTML}{5A6872}
\definecolor{ocean}{HTML}{1B4F72}
\definecolor{rust}{HTML}{B84A27}
\definecolor{card}{HTML}{EFECE4}
\definecolor{rulecol}{HTML}{D5CFC3}

\setbeamercolor{background canvas}{bg=paperbg}
\setbeamercolor{normal text}{fg=ink}
\setbeamercolor{frametitle}{fg=ink}
\setbeamercolor{title}{fg=ink}
\setbeamercolor{subtitle}{fg=muted}
\setbeamercolor{author}{fg=ink}
\setbeamercolor{date}{fg=muted}
\setbeamercolor{structure}{fg=ocean}
\setbeamercolor{item}{fg=ocean}
\setbeamercolor{block title}{fg=ocean,bg=card}
\setbeamercolor{block body}{fg=ink,bg=card}

\setbeamerfont{title}{size=\LARGE,series=\bfseries}
\setbeamerfont{frametitle}{size=\Large,series=\bfseries}
\setbeamerfont{block title}{size=\normalsize,series=\bfseries}

\setbeamertemplate{navigation symbols}{}
\setbeamertemplate{itemize items}[circle]
\setbeamersize{text margin left=1.2cm,text margin right=1.2cm}

\setbeamertemplate{frametitle}{%
  \vspace*{0.5cm}%
  \insertframetitle\par%
  \vspace*{0.16cm}%
  {\color{rulecol}\hrule height 0.6pt}%
  \vspace*{0.22cm}%
}

\setbeamertemplate{footline}{%
  \leavevmode%
  \hbox{%
    \begin{beamercolorbox}[wd=0.72\paperwidth,ht=2.8ex,dp=1.6ex,leftskip=1.2cm]{author}%
      \footnotesize\color{muted}Reading the Tides of Small Harbours
    \end{beamercolorbox}%
    \begin{beamercolorbox}[wd=0.28\paperwidth,ht=2.8ex,dp=1.6ex,rightskip=1.2cm]{date}%
      \hfill\footnotesize\color{muted}\insertframenumber\,/\,\inserttotalframenumber
    \end{beamercolorbox}%
  }%
}

\setbeamertemplate{title page}{%
  \vspace*{1.3cm}
  {\color{ocean}\rule{2.2cm}{2.5pt}}\par
  \vspace{0.55cm}
  {\usebeamerfont{title}\inserttitle\par}
  \vspace{0.35cm}
  {\large\color{muted}\insertsubtitle\par}
  \vfill
  {\normalsize\insertauthor\par}
  \vspace{0.15cm}
  {\small\color{muted}\insertdate\par}
  \vspace*{0.7cm}
}

\title{Reading the Tides of Small Harbours}
\subtitle{Compact Harmonic Models From Low-Cost Pressure Arrays}
\author{Mira Solberg, Tomas Arden, and Ines Okafor}
\date{Coastal Instrumentation Symposium \textbullet\ Northport}

\begin{document}

% Frame 1
\begin{frame}[plain]
  \titlepage
\end{frame}

% Frame 2
\begin{frame}{Why Small Harbours Differ From Open-Coast Tide Tables}
  \begin{itemize}
    \setlength{\itemsep}{0.65em}
    \item National tide gauges sit in deep primary ports spaced 60--200\,km apart.
    \item Narrow rubble-mound entrances (27--85\,m) throttle tidal exchange and introduce 3--19\,min phase lags.
    \item Winter low-pressure troughs add up to 34\,cm of barometric offset missed by astronomical tables.
  \end{itemize}
  \vspace{0.5em}
  \begin{block}{Goal}
    Achieve sub-2\,cm water-level accuracy from a 15-day, low-cost pressure deployment---without a 2D hydrodynamic mesh.
  \end{block}
\end{frame}

% Frame 3
\begin{frame}{Six Sheltered Study Basins (8-Month Winter Campaign)}
  \centering
  \begin{tabular}{@{}lrrrrr@{}}
    \toprule
    Harbour & Area (ha) & Entrance (m) & Depth (m) & $M_2$ Ratio & Lag (min) \\
    \midrule
    Vesterhavn & 8.1 & 85 & 7.4 & 1.00 &  3.4 \\
    Solheim    & 6.2 & 68 & 6.8 & 0.99 &  5.8 \\
    Lyngfjord  & 5.4 & 54 & 5.9 & 0.98 &  8.1 \\
    Kaldvik    & 4.8 & 42 & 5.2 & 0.96 & 11.4 \\
    Brekk      & 3.5 & 31 & 4.1 & 0.93 & 15.2 \\
    Tangen     & 2.9 & 27 & 3.8 & 0.91 & 18.6 \\
    \bottomrule
  \end{tabular}
  \vspace{0.6em}
  \par{\small\color{muted} Eighteen submerged piezoresistive loggers + six quay barometers, 98.6\% winter data return.}
\end{frame}

% Frame 4
\begin{frame}{Harbour Basin Geometry \& Sensor Placement}
  \centering
  \begin{tikzpicture}[scale=1.1, every node/.style={font=\small}]
    \fill[card] (0,0) rectangle (10.2,0.6);
    \fill[ocean!12] (0.2,0.6) rectangle (10.0,2.7);
    \draw[ocean,very thick] (0.2,2.7) .. controls (2.0,2.85) and (3.5,2.6) .. (5.0,2.72)
      .. controls (6.8,2.84) and (8.4,2.62) .. (10.0,2.74);
    \fill[ink!75] (0,0.6) rectangle (0.7,3.5);
    \fill[ink!80] (4.9,0.6) -- (5.35,3.3) -- (6.45,3.3) -- (6.9,0.6) -- cycle;
    \node[white,font=\scriptsize\bfseries] at (5.9,1.8) {Breakwater};
    \draw[ink,thick] (0.35,3.5) -- (0.35,4.2);
    \fill[rust] (0.35,4.2) circle (3pt);
    \node[anchor=west,font=\footnotesize] at (0.55,4.05) {Quay Barometer + UHF};
    \fill[rust] (2.0,1.0) circle (4pt) node[above=5pt,rust,font=\footnotesize\bfseries] {P1 Inner};
    \fill[rust] (4.05,1.0) circle (4pt) node[above=5pt,rust,font=\footnotesize\bfseries] {P2 Throat};
    \fill[rust] (8.4,1.0) circle (4pt) node[above=5pt,rust,font=\footnotesize\bfseries] {P3 Outer Ref};
    \node[ocean,font=\small\bfseries] at (2.8,3.15) {Inner Basin $\eta_{\text{in}}(t)$};
    \node[ocean,font=\small\bfseries] at (8.4,3.15) {Open Shelf $\eta_{\text{out}}(t)$};
  \end{tikzpicture}
\end{frame}

% Frame 5
\begin{frame}{Lumped Helmholtz Balance}
  \begin{columns}[T,onlytextwidth]
    \begin{column}{0.52\textwidth}
      \textbf{Entrance Momentum \& Continuity}\par
      \vspace{0.5em}
      \[
        \frac{L_e}{g}\frac{\mathrm{d}u}{\mathrm{d}t} + \frac{C_f}{2g}u|u| = \eta_{\text{out}}(t) - \eta_{\text{in}}(t)
      \]
      \[
        A_b\frac{\mathrm{d}\eta_{\text{in}}}{\mathrm{d}t} = A_e u(t)
      \]
    \end{column}
    \begin{column}{0.44\textwidth}
      \textbf{Geometric Constriction Index}\par
      \vspace{0.5em}
      \[
        \kappa = \frac{A_b}{A_e \sqrt{h_e}}
      \]
      \vspace{0.4em}
      \noindent{\small\color{muted}Read directly from standard nautical charts; captures both entrance throttling and channel depth.}
    \end{column}
  \end{columns}
\end{frame}

% Frame 6
\begin{frame}{Regularized Short-Record Harmonic Regression}
  \begin{itemize}
    \setlength{\itemsep}{0.55em}
    \item Classical Rayleigh separation of $S_2$ and $K_2$ requires 183 days.
    \item We anchor a 15-day regression to a physics-transferred prior $\theta_{\text{prior}}$:
  \end{itemize}
  \[
    \hat{\theta} = \arg\min_{\theta}\; \|\Phi\theta - y\|_2^2 + \lambda \|\Gamma(\theta - \theta_{\text{prior}})\|_2^2
  \]
  \begin{itemize}
    \setlength{\itemsep}{0.45em}
    \item Major constituents ($M_2$, $K_1$) adapt freely to local data; minor terms shrink cleanly toward the Helmholtz transfer prior.
  \end{itemize}
\end{frame}

% Frame 7
\begin{frame}{48-Hour Winter Holdout Forecast (Brekk Harbour)}
  \centering
  \begin{tikzpicture}
    \begin{axis}[
      width=11.5cm,
      height=5.2cm,
      xlabel={Elapsed time (hours)},
      ylabel={Water elevation (m)},
      xmin=0, xmax=48,
      ymin=-1.6, ymax=1.7,
      xtick={0,12,24,36,48},
      grid=major,
      grid style={dashed,gray!35},
      legend pos=north east,
      legend style={font=\small,fill=paperbg,draw=rulecol},
    ]
      \addplot[ocean,very thick,smooth,domain=0:48,samples=97]
        {1.12*sin(deg(2*pi*x/12.42)) + 0.31*sin(deg(2*pi*x/23.93 + 0.5)) - 0.08*sin(deg(6*pi*x/12.42))};
      \addlegendentry{Observed (P1)}
      \addplot[rust,dashed,very thick,smooth,domain=0:48,samples=97]
        {1.10*sin(deg(2*pi*x/12.42 - 0.03)) + 0.30*sin(deg(2*pi*x/23.93 + 0.48)) - 0.07*sin(deg(6*pi*x/12.42))};
      \addlegendentry{Coupled regularized model}
    \end{axis}
  \end{tikzpicture}
\end{frame}

% Frame 8
\begin{frame}{Benchmark: 60-Day Winter Holdout Accuracy}
  \begin{columns}[T,onlytextwidth]
    \begin{column}{0.60\textwidth}
      \textbf{Mean Across All Six Harbours}\par
      \vspace{0.6em}
      {\small
      \begin{tabular}{@{}lrrr@{}}
        \toprule
        Model & RMSE & 99th Pct. & Phase \\
        \midrule
        Open-coast transfer & 4.8\,cm & 13.6\,cm & 10.4\,m \\
        Unregularized LS    & 3.1\,cm &  9.2\,cm &  4.9\,m \\
        Harmonic + baro     & 1.9\,cm &  5.7\,cm &  2.8\,m \\
        \textbf{Coupled reg.} & \textbf{1.3\,cm} & \textbf{3.9\,cm} & \textbf{1.7\,m} \\
        \bottomrule
      \end{tabular}
      }
    \end{column}
    \begin{column}{0.37\textwidth}
      \begin{block}{Zero-Shot Scaling}
        Phase lag scales linearly with $\kappa$ ($R^2 = 0.98$), predicting uninstrumented basins within 4.2 minutes.
      \end{block}
    \end{column}
  \end{columns}
\end{frame}

% Frame 9
\begin{frame}{Operational Lessons \& Passive Siltation Detection}
  \begin{enumerate}
    \setlength{\itemsep}{0.65em}
    \item \textbf{Ditch vented cables:} sealed absolute pressure nodes + one quay barometer eliminated winter moisture failures.
    \item \textbf{Watch the friction term:} a 14\% winter climb in fitted $C_f$ at Brekk flagged 0.35\,m of entrance shoaling before spring dredging.
    \item \textbf{Tiny footprint:} the ridge update runs in 1.5\,ms on a microcontroller.
  \end{enumerate}
\end{frame}

% Frame 10
\begin{frame}{Summary \& Questions}
  \begin{itemize}
    \setlength{\itemsep}{0.65em}
    \item Fifteen days of compensated pressure data + chart geometry cuts harbour forecast error by \textbf{73\%}.
    \item Open datasets, calibration notes, and Python fitting scripts are available upon request.
  \end{itemize}
  \vspace{1.0em}
  \noindent{\color{ocean}\rule{3cm}{1.2pt}}\par
  \vspace{0.4em}
  {\normalsize\bfseries Mira Solberg} \quad {\small\color{muted}\texttt{m.solberg@example.com}}
\end{frame}

\end{document}
"""
    _write_text(folder / "tides_slides.tex", slides, days_ago=2.5, now=now)
    _write_leftovers(
        folder,
        "tides_slides",
        ("aux", "log", "nav", "snm", "out", "toc", "fls", "fdb_latexmk", "synctex.gz"),
        days_ago=2.4,
        now=now,
    )


# ---------------------------------------------------------------------------
# Document 4: CV with fontawesome5 icons
# ---------------------------------------------------------------------------

def _write_cv_project(root: Path, now: float) -> None:
    folder = root / "Personal" / "cv"
    cv = r"""
\documentclass[10.5pt,a4paper]{article}

\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[margin=1.75cm]{geometry}
\usepackage{microtype}
\usepackage{xcolor}
\usepackage{fontawesome5}
\usepackage{enumitem}
\usepackage{tabularx}
\usepackage{titlesec}
\usepackage[hidelinks]{hyperref}

\pagestyle{empty}
\setlength{\parindent}{0pt}

\definecolor{ocean}{HTML}{1B4F72}
\definecolor{muted}{HTML}{55626D}

\titleformat{\section}
  {\normalsize\bfseries\scshape\color{ocean}}
  {}{0pt}{}
  [\vspace{2pt}{\color{ocean!40}\titlerule[0.6pt]}]
\titlespacing*{\section}{0pt}{10pt}{5pt}

\setlist[itemize]{leftmargin=1.25em,itemsep=2pt,topsep=2pt,parsep=0pt}

\newcommand{\cventry}[4]{%
  \textbf{#1} \hfill {\small\color{muted}#2}\\
  {\small\textit{#3}} \hfill {\small\color{muted}#4}\vspace{2pt}
}

\begin{document}

{\LARGE\bfseries Mira Solberg}\\[3pt]
{\normalsize\color{muted} Coastal Instrumentation Engineer \& Ph.D.\ Candidate}\\[6pt]
{\small\color{muted}
  \faEnvelope\ \href{mailto:m.solberg@example.com}{m.solberg@example.com} \quad
  \faGlobe\ \href{https://solberg.example.com}{solberg.example.com} \quad
  \faGithub\ \href{https://github.com/example/mira-solberg}{github.com/example/mira-solberg} \quad
  \faMapMarker*\ Northport, Coastal Region
}

\section{\faGraduationCap\ Education}
\cventry{Northport Technical Institute}{2022 -- 2026}{Ph.D.\ in Coastal \& Environmental Engineering}{Northport}
\begin{itemize}
  \item Dissertation: \textit{Tidal Dynamics and Compact Instrumentation for Small Sheltered Harbours} (Advisor: Prof.\ Tomas Arden).
\end{itemize}
\vspace{4pt}
\cventry{Bergvik University}{2018 -- 2022}{B.Sc.\ in Applied Physics (First Class Honours)}{Bergvik}
\begin{itemize}
  \item Senior thesis on barometric drift correction in shallow-water pressure gauges.
\end{itemize}

\section{\faFlask\ Research \& Engineering Experience}
\cventry{Doctoral Research Fellow, Harbour Instrumentation Lab}{2022 -- Present}{Northport Technical Institute}{Northport}
\begin{itemize}
  \item Led an eight-month, eighteen-sensor measurement campaign across six northern fishing harbours (98.6\% winter uptime).
  \item Developed regularized harmonic-plus-Helmholtz models reducing 60-day winter tide RMSE from 4.8\,cm to 1.3\,cm.
  \item Built an automated 4.5\,m calibration rig and Python QA pipeline adopted by three regional marine stations.
\end{itemize}
\vspace{4pt}
\cventry{Visiting Researcher, Coastal Telemetry Group}{Summer 2024}{Bergvik Coastal Station}{Bergvik}
\begin{itemize}
  \item Co-designed ultra-low-power UHF telemetry frames with Ines Okafor, extending solar logger autonomy to 14 months.
\end{itemize}
\vspace{4pt}
\cventry{Junior Instrumentation Engineer}{2021 -- 2022}{Fjordline Marine Instruments}{Solheim}
\begin{itemize}
  \item Authored C firmware for temperature-compensated depth loggers and cut factory calibration bench time by 38\%.
\end{itemize}

\section{\faBookOpen\ Selected Publications}
\begin{itemize}
  \item \textbf{M.~Solberg}, T.~Arden, and I.~Okafor. ``Reading the Tides of Small Harbours: Compact Harmonic Models From Low-Cost Pressure Arrays.'' \textit{Proc.\ Coastal Instrumentation Symposium}, 2026.
  \item \textbf{M.~Solberg} and T.~Arden. ``Entrance Geometry and Tidal Phase Lag in Sheltered Basins.'' \textit{Nordic Journal of Coastal Mechanics}, 14(2):88--106, 2024.
  \item O.~Halvorsen and \textbf{M.~Solberg}. ``Inverse-Barometer Corrections During Winter Low-Pressure Passages.'' \textit{Northern Shelf Observations}, 8(3):141--155, 2024.
  \item I.~Okafor and \textbf{M.~Solberg}. ``Low-Power Acoustic Telemetry for Harbour Tide Stations.'' \textit{Proc.\ Coastal Instrumentation Symposium}, pp.\ 112--120, 2024.
\end{itemize}

\section{\faChalkboardTeacher\ Teaching \& Service}
\begin{itemize}
  \item Teaching Assistant, \textit{COAST-402: Spectral Methods for Physical Time Series} (2023--2025); authored lecture notes and flume labs.
  \item Volunteer Reviewer, \textit{Nordic Journal of Coastal Mechanics} and \textit{Journal of Field Metrology}.
\end{itemize}

\section{\faCode\ Technical Skills}
\begin{tabularx}{\textwidth}{@{}lX@{}}
  \textbf{Programming} & Python (NumPy, SciPy, Matplotlib), C (ARM Cortex-M), SQL, Bash, \LaTeX\ / TikZ / PGFPlots \\
  \textbf{Hardware} & Submersible pressure transducers, barometric sensors, UHF telemetry, PCB bench testing \\
  \textbf{Languages} & English (fluent), Norwegian (fluent), German (reading)
\end{tabularx}

\end{document}
"""
    _write_text(folder / "solberg_cv.tex", cv, days_ago=7, now=now)


# ---------------------------------------------------------------------------
# Document 5: Lecture notes with theorem environments and TikZ
# ---------------------------------------------------------------------------

def _write_lecture_notes(root: Path, now: float) -> None:
    folder = root / "Teaching" / "spectral-notes"
    notes = r"""
\documentclass[11pt,a4paper]{article}

\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[margin=2.4cm]{geometry}
\usepackage{microtype}
\usepackage{amsmath,amssymb,amsthm}
\usepackage{booktabs}
\usepackage[skip=6pt]{caption}
\usepackage{xcolor}
\usepackage{fancyhdr}
\usepackage{tikz}
\usetikzlibrary{arrows.meta}
\usepackage{pgfplots}
\pgfplotsset{compat=1.18}

\definecolor{ocean}{HTML}{1B4F72}
\definecolor{rust}{HTML}{B84A27}
\definecolor{muted}{HTML}{5E6C77}

\usepackage[
  colorlinks=true,
  linkcolor=ocean,
  citecolor=ocean,
  urlcolor=ocean
]{hyperref}

\theoremstyle{plain}
\newtheorem{theorem}{Theorem}[section]
\newtheorem{lemma}[theorem]{Lemma}
\newtheorem{corollary}[theorem]{Corollary}

\theoremstyle{definition}
\newtheorem{definition}[theorem]{Definition}
\newtheorem{example}[theorem]{Example}

\theoremstyle{remark}
\newtheorem*{remark}{Remark}

\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\small\color{muted}COAST-402 \textbullet\ Lecture 4: Spectral Leakage}
\fancyhead[R]{\small\color{muted}Mira Solberg}
\fancyfoot[C]{\small\thepage}
\renewcommand{\headrulewidth}{0.4pt}
\setlength{\headheight}{14pt}

\begin{document}

\thispagestyle{plain}
\noindent
{\color{ocean}\rule{\textwidth}{1.4pt}}\\[8pt]
{\small\scshape\color{ocean} COAST-402: Applied Time-Series Analysis \hfill Lecture 4}\\[4pt]
{\LARGE\bfseries Harmonic Decomposition and Spectral Leakage}\\[4pt]
{\normalsize\color{muted} Lecturer: Mira Solberg \hfill Northport Technical Institute}\\[6pt]
{\color{ocean!35}\rule{\textwidth}{0.5pt}}
\vspace{0.5cm}

\section{Finite-Window Fourier Analysis}
In coastal oceanography we observe sea level over a finite interval $[0, T]$ sampled at uniform step $\Delta t$, producing $N$ observations $x_0, \dots, x_{N-1}$. Because lunar and solar tidal frequencies are incommensurate with $1/T$, truncating a sinusoid spreads its energy into neighbouring frequency bins.

\begin{definition}[Dirichlet Kernel]
For a positive integer $N$ and angular frequency $\theta \in (-\pi, \pi]$, the periodic Dirichlet kernel is defined by
\[
  D_N(\theta) = \sum_{n=0}^{N-1} e^{-i n \theta} = e^{-i(N-1)\theta/2}\,\frac{\sin(N\theta/2)}{\sin(\theta/2)},
\]
with $D_N(0) = N$ by continuity.
\end{definition}

\begin{lemma}[Orthogonality on the Fourier Grid]
\label{lem:ortho}
For any integers $k, m \in \{0, \dots, N-1\}$,
\[
  \sum_{n=0}^{N-1} e^{2\pi i (k - m) n / N} = N\,\delta_{km}.
\]
\end{lemma}

\begin{proof}
When $k = m$, every term equals $1$ and the sum is $N$. When $k \neq m$, let $r = e^{2\pi i (k-m)/N} \neq 1$; the geometric series sums to $(1 - r^N)/(1 - r) = 0$ since $r^N = e^{2\pi i (k-m)} = 1$.
\end{proof}

\begin{theorem}[Windowed Leakage of a Single Constituent]
\label{thm:leakage}
Let $x_n = A\cos(\omega_0 n + \phi)$ for $n = 0, \dots, N-1$, and let $X(\omega) = \sum_{n=0}^{N-1} x_n e^{-i\omega n}$ denote its discrete-time Fourier transform. Then
\[
  X(\omega) = \frac{A}{2} e^{i\phi} D_N(\omega - \omega_0) + \frac{A}{2} e^{-i\phi} D_N(\omega + \omega_0).
\]
\end{theorem}

\begin{proof}
Write $\cos(\omega_0 n + \phi) = \tfrac{1}{2}\bigl(e^{i(\omega_0 n + \phi)} + e^{-i(\omega_0 n + \phi)}\bigr)$ and apply linearity of the finite sum. Each term reduces immediately to the Dirichlet kernel evaluated at $\omega \mp \omega_0$.
\end{proof}

\begin{corollary}[Rayleigh Resolution Limit]
Two constituents separated by $\Delta f = |f_1 - f_2|$ have their first Dirichlet zeros aligned when $\Delta f \ge 1/T$. For the $M_2$ ($12.421$\,h) and $S_2$ ($12.000$\,h) tides, $1/\Delta f \approx 14.77$\,days.
\end{corollary}

\section{Phasor Geometry and Tapering}
Figure~\ref{fig:phasor} illustrates how an off-grid constituent rotates across successive sampling steps, leaving a non-zero residual projection onto adjacent Fourier bins.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}[scale=1.15]
    % Axes
    \draw[->,>=Latex,gray!70] (-2.0,0) -- (2.2,0) node[right,font=\footnotesize] {$\operatorname{Re}$};
    \draw[->,>=Latex,gray!70] (0,-1.6) -- (0,1.8) node[above,font=\footnotesize] {$\operatorname{Im}$};
    \draw[dashed,gray!45] (0,0) circle (1.35cm);

    % Phasor vectors
    \draw[->,>=Latex,very thick,ocean] (0,0) -- (34:1.35cm) node[above right,font=\footnotesize] {$a_1 e^{i\phi_1}$ ($M_2$)};
    \draw[->,>=Latex,very thick,rust] (0,0) -- (122:0.95cm) node[above left,font=\footnotesize] {$a_2 e^{i\phi_2}$ ($S_2$)};
    \draw[->,>=Latex,thick,ocean!60!black,dashed] (34:1.35cm) arc (34:78:1.35cm);
    \node[font=\scriptsize,ocean] at (56:1.68cm) {$\Delta\omega\,t$};
  \end{tikzpicture}
  \caption{Complex phasor representation of two nearby tidal constituents rotating at relative angular speed $\Delta\omega = \omega_{S_2} - \omega_{M_2}$.}
  \label{fig:phasor}
\end{figure}

Multiplying the record by a Hann taper $w_n = \tfrac{1}{2}\bigl(1 - \cos(2\pi n / (N-1))\bigr)$ widens the main lobe slightly while dropping the first sidelobe from $-13.3$\,dB to $-31.5$\,dB, as plotted in Figure~\ref{fig:window}.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}
    \begin{axis}[
      width=0.86\textwidth,
      height=5.2cm,
      xlabel={Normalized frequency offset $f\,T$ (cycles per record)},
      ylabel={Relative magnitude (dB)},
      xmin=-5, xmax=5,
      ymin=-55, ymax=3,
      grid=major,
      grid style={dashed,gray!30},
      legend pos=north east,
      legend style={font=\small,fill=white,draw=gray!40},
    ]
      \addplot[ocean,thick,domain=-5:5,samples=241]
        {20*log10(max(1e-3, abs(sin(deg(pi*x)) / (pi*x + 1e-9))))};
      \addlegendentry{Rectangular window}
      \addplot[rust,dashed,thick,domain=-5:5,samples=241]
        {20*log10(max(1e-3, abs(sin(deg(pi*x)) / (pi*x * (1 - x^2) + 1e-9))))};
      \addlegendentry{Hann taper}
    \end{axis}
  \end{tikzpicture}
  \caption{Magnitude response of rectangular versus Hann data windows, illustrating the trade-off between main-lobe width and sidelobe suppression.}
  \label{fig:window}
\end{figure}

\begin{example}
Suppose a harbour gauge operates for $T = 15$\,days. By Theorem~\ref{thm:leakage}, $M_2$ and $S_2$ are just resolved ($\Delta f \cdot T = 1.015$), whereas $S_2$ and $K_2$ have $\Delta f \cdot T = 0.082$ and therefore require either a longer deployment or regularized least-squares inference.
\end{example}

\begin{remark}
In Problem Set 2, you will verify Lemma~\ref{lem:ortho} numerically and compare rectangular, Hann, and Tikhonov-regularized estimates on synthetic Kaldvik pressure logs.
\end{remark}

\end{document}
"""
    _write_text(folder / "lecture04_harmonics.tex", notes, days_ago=15, now=now)
    _write_leftovers(
        folder,
        "lecture04_harmonics",
        ("aux", "log", "fls", "fdb_latexmk", "synctex.gz", "out"),
        days_ago=14.9,
        now=now,
    )


# ---------------------------------------------------------------------------
# Document 6: Lab report
# ---------------------------------------------------------------------------

def _write_lab_report(root: Path, now: float) -> None:
    folder = root / "Teaching" / "lab-report"
    bib = r"""
@article{vester2022breakwater,
  author  = {Vester, Kasper},
  title   = {Head Loss Coefficients Across Narrow Rubble-Mound Harbour Entrances},
  journal = {Coastal Structures Review},
  year    = {2022},
  volume  = {19},
  number  = {2},
  pages   = {52--69}
}
"""
    report = r"""
\documentclass[11pt,a4paper]{article}

\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[margin=2.4cm]{geometry}
\usepackage{microtype}
\usepackage{amsmath,amssymb}
\usepackage{booktabs}
\usepackage[skip=6pt]{caption}
\usepackage{xcolor}
\usepackage{fancyhdr}
\usepackage{tikz}
\usetikzlibrary{arrows.meta}
\usepackage{pgfplots}
\pgfplotsset{compat=1.18}
\usepackage[round]{natbib}

\definecolor{ocean}{HTML}{1B4F72}
\definecolor{rust}{HTML}{B84A27}
\definecolor{muted}{HTML}{5E6C77}

\usepackage[
  colorlinks=true,
  linkcolor=ocean,
  citecolor=ocean,
  urlcolor=ocean
]{hyperref}

\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\small\color{muted}Wave Flume Lab Report}
\fancyhead[R]{\small\color{muted}COAST-310 Hydraulics Lab}
\fancyfoot[C]{\small\thepage}
\renewcommand{\headrulewidth}{0.4pt}
\setlength{\headheight}{14pt}

\begin{document}

\thispagestyle{plain}
\noindent
{\small\scshape\color{ocean} COAST-310 Laboratory Report \hfill Experiment 03}\\[5pt]
{\raggedright\LARGE\bfseries Wave Attenuation Across Model Rubble-Mound Breakwaters\par}
\vspace{4pt}
\noindent{\large Mira Solberg \& Oskar Halvorsen \hfill Northport Hydraulics Flume}\\[8pt]
{\color{ocean}\rule{\textwidth}{1pt}}
\vspace{0.4cm}

\section*{Summary}
We measured regular-wave transmission across a 1:25 scale rubble-mound breakwater in the 18\,m Northport teaching flume over wave periods from 0.8\,s to 2.2\,s. Measured transmission coefficients $K_t = H_t / H_i$ rose monotonically from $0.14 \pm 0.02$ at short steep waves ($T = 0.8$\,s) to $0.58 \pm 0.03$ at long swells ($T = 2.2$\,s), agreeing closely with the porous-core dissipation model of~\citet{vester2022breakwater}.

\section{Apparatus and Procedure}
Figure~\ref{fig:flume} sketches the flume layout. A hinged piston wavemaker generated monochromatic trains at still-water depth $d = 0.40$\,m. Two capacitance wave probes (WG1 and WG2) stood upstream of the crushed-granite breakwater to separate incident and reflected amplitudes, while probe WG3 recorded the transmitted wave height $H_t$ in the sheltered basin ahead of a sloped gravel beach.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}[scale=0.95, every node/.style={font=\footnotesize}]
    \fill[ocean!12] (0.6,0.4) rectangle (12.2,1.65);
    \draw[thick,gray!80!black] (0,0.4) -- (12.6,0.4);
    \draw[thick,gray!80!black] (0,0.4) -- (0,2.2);
    \draw[thick,gray!80!black] (12.6,0.4) -- (12.6,2.2);
    % Wavemaker paddle
    \draw[very thick,rust] (0.6,0.4) -- (0.6,2.05);
    \node[above,rust] at (0.6,2.05) {Paddle};
    % Breakwater
    \fill[gray!65] (6.4,0.4) -- (7.0,1.95) -- (7.6,1.95) -- (8.2,0.4) -- cycle;
    \node[above] at (7.3,1.98) {Model Breakwater};
    % Absorbing beach
    \fill[gray!35] (10.6,0.4) -- (12.6,1.85) -- (12.6,0.4) -- cycle;
    \node[below,font=\scriptsize] at (11.6,0.35) {Absorbing beach};
    % Wave gauges
    \foreach \x/\lbl in {3.1/WG1, 4.3/WG2, 9.5/WG3} {
      \draw[thick,ocean] (\x,0.6) -- (\x,2.1);
      \node[above,ocean] at (\x,2.1) {\lbl};
    }
    % Water line
    \draw[ocean,thick] (0.6,1.65) -- (6.8,1.65);
    \draw[ocean,thick] (7.8,1.65) -- (12.3,1.65);
  \end{tikzpicture}
  \caption{Schematic side elevation of the 18\,m teaching flume showing wavemaker paddle, capacitance probes WG1--WG3, model breakwater, and absorbing beach.}
  \label{fig:flume}
\end{figure}

\section{Measurements and Analysis}
For each period we recorded 45\,s of steady waves at 50\,Hz and computed root-mean-square wave heights over twenty consecutive crests. Table~\ref{tab:flume} lists incident height $H_i$, transmitted height $H_t$, transmission coefficient $K_t$, and propagated uncertainty $\sigma_{K_t}$.

\begin{table}[htbp]
  \centering
  \caption{Measured Wave Transmission Across Six Regular Wave Periods ($d = 0.40$\,m)}
  \label{tab:flume}
  \begin{tabular}{@{}rrrrr@{}}
    \toprule
    Period $T$ (s) & $H_i$ (mm) & $H_t$ (mm) & $K_t = H_t/H_i$ & $\sigma_{K_t}$ \\
    \midrule
    0.8 & 52.4 &  7.3 & 0.14 & 0.02 \\
    1.0 & 54.1 & 11.4 & 0.21 & 0.02 \\
    1.3 & 51.8 & 17.6 & 0.34 & 0.02 \\
    1.6 & 50.6 & 22.8 & 0.45 & 0.03 \\
    1.9 & 49.2 & 26.1 & 0.53 & 0.03 \\
    2.2 & 48.5 & 28.1 & 0.58 & 0.03 \\
    \bottomrule
  \end{tabular}
\end{table}

Figure~\ref{fig:kt-curve} compares the observed transmission curve against the exponential Darcy--Forchheimer attenuation fit $K_t(T) = 1 - \exp\bigl(-(T/T_c)^2\bigr)$ with characteristic cutoff $T_c = 2.38$\,s.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}
    \begin{axis}[
      width=0.82\textwidth,
      height=5.0cm,
      xlabel={Wave period $T$ (s)},
      ylabel={Transmission coefficient $K_t$},
      xmin=0.6, xmax=2.4,
      ymin=0, ymax=0.72,
      grid=major,
      grid style={dashed,gray!30},
      legend pos=north west,
      legend style={font=\small,fill=white,draw=gray!40},
    ]
      \addplot[only marks,mark=*,ocean,error bars/.cd,y dir=both,y explicit] coordinates {
        (0.8,0.14) +- (0,0.02)
        (1.0,0.21) +- (0,0.02)
        (1.3,0.34) +- (0,0.02)
        (1.6,0.45) +- (0,0.03)
        (1.9,0.53) +- (0,0.03)
        (2.2,0.58) +- (0,0.03)
      };
      \addlegendentry{Flume observations}
      \addplot[rust,thick,domain=0.7:2.3,samples=60] {1 - exp(-(x/2.38)^2)};
      \addlegendentry{Porous-core fit ($T_c = 2.38$\,s)}
    \end{axis}
  \end{tikzpicture}
  \caption{Measured wave transmission coefficient versus period with $\pm 1\sigma$ error bars and porous-core attenuation fit.}
  \label{fig:kt-curve}
\end{figure}

\section{Uncertainty and Conclusions}
Probe calibration drift contributed less than 0.6\,mm to individual height measurements; the dominant uncertainty arose from residual reflection off the downstream gravel beach at $T \ge 1.9$\,s. Overall, the porous rubble core blocks 86\% of steep wind-chop energy while passing 58\% of long-period swell, confirming why long waves govern basin resonance inside sheltered harbours.

\bibliographystyle{plainnat}
\bibliography{refs}
\end{document}
"""
    _write_text(folder / "refs.bib", bib, days_ago=22, now=now)
    _write_text(folder / "flume_lab_report.tex", report, days_ago=20, now=now)


# ---------------------------------------------------------------------------
# Document 7: One-page cheat sheet in four styles (variants!)
# ---------------------------------------------------------------------------

_CHEATSHEET_BODY = r"""
\noindent\begin{minipage}{\linewidth}
\section*{1. Tidal Constituents}
\begin{tabular}{@{}lrr@{}}
  \toprule
  Name & Period (h) & Speed ($^\circ$/h) \\
  \midrule
  $M_2$ (Lunar semi.) & 12.421 & 28.984 \\
  $S_2$ (Solar semi.) & 12.000 & 30.000 \\
  $N_2$ (Elliptic)    & 12.658 & 28.440 \\
  $K_1$ (Lunisolar)   & 23.934 & 15.041 \\
  $O_1$ (Lunar diur.) & 25.819 & 13.943 \\
  $M_4$ (Overtide)    &  6.210 & 57.968 \\
  \bottomrule
\end{tabular}
\end{minipage}\par\vspace{5pt}

\noindent\begin{minipage}{\linewidth}
\section*{2. Rayleigh Resolution}
Two frequencies $f_1, f_2$ are resolved in a record of length $T$ when $|f_1 - f_2|\,T \ge 1$.
\begin{itemize}
  \item $M_2$ vs.\ $S_2$: $T_{\min} = 14.77$\,days (one spring--neap cycle).
  \item $S_2$ vs.\ $K_2$: $T_{\min} = 182.6$\,days (half year).
  \item $M_2$ vs.\ $N_2$: $T_{\min} = 27.55$\,days (anomalistic month).
\end{itemize}
\end{minipage}\par\vspace{5pt}

\noindent\begin{minipage}{\linewidth}
\section*{3. Basin Helmholtz Mode}
For basin area $A_b$, entrance area $A_e$, and inertial length $L_e$:
\[
  \omega_H = \sqrt{\frac{g A_e}{A_b L_e}}, \qquad T_H = 2\pi\sqrt{\frac{A_b L_e}{g A_e}}.
\]
Constriction index $\kappa = A_b / (A_e \sqrt{h_e})$ scales semidiurnal phase lag linearly in friction-controlled basins.
\end{minipage}\par\vspace{5pt}

\noindent\begin{minipage}{\linewidth}
\section*{4. Hydrostatic Conversion}
Compensated water depth from absolute transducer pressure $P_{\text{abs}}$ and quay barometer $P_{\text{atm}}$:
\[
  h(t) = \frac{P_{\text{abs}}(t) - P_{\text{atm}}(t)}{\rho g}.
\]
Rule of thumb: $1\,\text{hPa} \approx 10.1\,\text{mm}$ of seawater ($\rho = 1025\,\text{kg\,m}^{-3}$).
\end{minipage}\par\vspace{5pt}

\noindent\begin{minipage}{\linewidth}
\section*{5. Regularized Harmonic Fit}
Given design matrix $\Phi$ and prior $\theta_0$:
\[
  \hat{\theta} = \bigl(\Phi^\top \Phi + \lambda \Gamma^\top \Gamma\bigr)^{-1}\bigl(\Phi^\top y + \lambda \Gamma^\top \Gamma \theta_0\bigr).
\]
Choose $\lambda$ by blocked cross-validation over 5-day folds to avoid serial-correlation leakage.
\end{minipage}\par\vspace{5pt}

\noindent\begin{minipage}{\linewidth}
\section*{6. Shallow-Water Waves}
Dispersion relation $\omega^2 = g k \tanh(k d)$.
\begin{itemize}
  \item Deep water ($d / L > 1/2$): $c = g T / (2\pi)$.
  \item Shallow water ($d / L < 1/20$): $c = \sqrt{g d}$.
  \item Group speed: $c_g = \tfrac{1}{2} c \bigl(1 + 2kd / \sinh(2kd)\bigr)$.
\end{itemize}
\end{minipage}\par\vspace{5pt}

\noindent\begin{minipage}{\linewidth}
\section*{7. Window Sidelobes}
\begin{tabular}{@{}lrr@{}}
  \toprule
  Window & Main Lobe & 1st Sidelobe \\
  \midrule
  Rectangular & $2/T$ & $-13.3$\,dB \\
  Hann        & $4/T$ & $-31.5$\,dB \\
  Hamming     & $4/T$ & $-42.7$\,dB \\
  Blackman    & $6/T$ & $-58.1$\,dB \\
  \bottomrule
\end{tabular}
\end{minipage}\par\vspace{5pt}

\noindent\begin{minipage}{\linewidth}
\section*{8. Quick Field Checklist}
\begin{itemize}
  \item Zero-check barometer against harbour mast before submerging.
  \item Log UTC timestamps only; avoid local daylight shifts.
  \item Measure stilling-pipe datum offset to nearest fixed bolt.
\end{itemize}
\end{minipage}
"""


def _write_cheat_sheets(root: Path, now: float) -> None:
    folder = root / "Teaching" / "cheat-sheets"

    # Variant 1: Classic serif two-column
    classic = (
        r"""
\documentclass[9.5pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[margin=1.2cm]{geometry}
\usepackage{microtype}
\usepackage{amsmath,amssymb}
\usepackage{booktabs}
\usepackage{multicol}
\usepackage{enumitem}
\usepackage{xcolor}
\usepackage{titlesec}
\pagestyle{empty}
\definecolor{accent}{HTML}{1B4F72}
\titleformat{\section}{\normalsize\bfseries\color{accent}}{}{0pt}{}[\vspace{1pt}{\color{accent!45}\titlerule[0.5pt]}]
\titlespacing*{\section}{0pt}{7pt}{3pt}
\setlist[itemize]{leftmargin=1.1em,itemsep=1pt,topsep=2pt,parsep=0pt}
\begin{document}
\noindent{\Large\bfseries Coastal Tides \& Spectral Analysis — Quick Reference}\hfill{\small\color{accent}Classic Style}\\[3pt]
{\color{accent}\rule{\textwidth}{1pt}}\vspace{4pt}
\begin{multicols}{2}
"""
        + _CHEATSHEET_BODY
        + r"""
\end{multicols}
\end{document}
"""
    )

    # Variant 2: Compact landscape three-column
    compact = (
        r"""
\documentclass[8.5pt,a4paper,landscape]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[margin=1.0cm]{geometry}
\usepackage{microtype}
\usepackage{amsmath,amssymb}
\usepackage{booktabs}
\usepackage{multicol}
\usepackage{enumitem}
\usepackage{xcolor}
\usepackage{titlesec}
\pagestyle{empty}
\definecolor{accent}{HTML}{2F5D50}
\titleformat{\section}{\small\bfseries\scshape\color{accent}}{}{0pt}{}[\vspace{1pt}{\color{accent!50}\titlerule[0.5pt]}]
\titlespacing*{\section}{0pt}{6pt}{2pt}
\setlist[itemize]{leftmargin=1.0em,itemsep=1pt,topsep=1pt,parsep=0pt}
\begin{document}
\noindent{\large\bfseries Coastal Tides \& Spectral Analysis — Quick Reference}\hfill{\small\color{accent}Compact Landscape}\\[2pt]
{\color{accent}\rule{\textwidth}{0.9pt}}\vspace{3pt}
\begin{multicols}{3}
"""
        + _CHEATSHEET_BODY
        + r"""
\end{multicols}
\end{document}
"""
    )

    # Variant 3: Clean sans-serif slate
    slate = (
        r"""
\documentclass[9.5pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\renewcommand{\familydefault}{\sfdefault}
\usepackage[margin=1.2cm]{geometry}
\usepackage{microtype}
\usepackage{amsmath,amssymb}
\usepackage{booktabs}
\usepackage{multicol}
\usepackage{enumitem}
\usepackage{xcolor}
\usepackage[explicit]{titlesec}
\pagestyle{empty}
\definecolor{accent}{HTML}{334155}
\definecolor{barbg}{HTML}{E2E8F0}
\titleformat{\section}{\small\bfseries\color{accent}}{}{0pt}{\colorbox{barbg}{\makebox[\dimexpr\linewidth-2\fboxsep\relax][l]{\strut #1}}}
\titlespacing*{\section}{0pt}{7pt}{3pt}
\setlist[itemize]{leftmargin=1.1em,itemsep=1pt,topsep=2pt,parsep=0pt}
\begin{document}
\noindent\colorbox{accent}{\makebox[\dimexpr\textwidth-2\fboxsep\relax][l]{\strut\color{white}\large\bfseries\ Coastal Tides \& Spectral Analysis — Quick Reference \hfill \small Slate Sans\ }}\vspace{6pt}
\begin{multicols}{2}
"""
        + _CHEATSHEET_BODY
        + r"""
\end{multicols}
\end{document}
"""
    )

    # Variant 4: Blueprint technical accent
    blueprint = (
        r"""
\documentclass[9.5pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[margin=1.2cm]{geometry}
\usepackage{microtype}
\usepackage{amsmath,amssymb}
\usepackage{booktabs}
\usepackage{multicol}
\usepackage{enumitem}
\usepackage{xcolor}
\usepackage{titlesec}
\pagestyle{empty}
\definecolor{bp}{HTML}{12355B}
\definecolor{bplight}{HTML}{EDF3FA}
\pagecolor{bplight}
\color{bp}
\titleformat{\section}{\normalsize\bfseries\ttfamily\color{bp}}{}{0pt}{}[\vspace{1pt}{\color{bp!55}\titlerule[0.6pt]}]
\titlespacing*{\section}{0pt}{7pt}{3pt}
\setlist[itemize]{leftmargin=1.1em,itemsep=1pt,topsep=2pt,parsep=0pt}
\begin{document}
\noindent{\Large\bfseries\ttfamily COASTAL TIDES \& SPECTRAL ANALYSIS}\hfill{\small\ttfamily BLUEPRINT REV 1}\\[3pt]
{\color{bp}\rule{\textwidth}{1.2pt}}\vspace{4pt}
\begin{multicols}{2}
"""
        + _CHEATSHEET_BODY
        + r"""
\end{multicols}
\end{document}
"""
    )

    _write_text(folder / "cheat-sheet-classic.tex", classic, days_ago=26, now=now)
    _write_text(folder / "cheat-sheet-compact.tex", compact, days_ago=25, now=now)
    _write_text(folder / "cheat-sheet-slate.tex", slate, days_ago=24, now=now)
    _write_text(folder / "cheat-sheet-blueprint.tex", blueprint, days_ago=23, now=now)


# ---------------------------------------------------------------------------
# Document 8: Research proposal
# ---------------------------------------------------------------------------

def _write_proposal(root: Path, now: float) -> None:
    folder = root / "Personal" / "proposal"
    bib = r"""
@article{solberg2024entrance,
  author  = {Solberg, Mira and Arden, Tomas},
  title   = {Entrance Geometry and Tidal Phase Lag in Sheltered Basins},
  journal = {Nordic Journal of Coastal Mechanics},
  year    = {2024},
  volume  = {14},
  number  = {2},
  pages   = {88--106}
}

@inproceedings{okafor2024telemetry,
  author    = {Okafor, Ines and Solberg, Mira},
  title     = {Low-Power Acoustic Telemetry for Harbour Tide Stations},
  booktitle = {Proceedings of the Symposium on Coastal Instrumentation},
  year      = {2024},
  pages     = {112--120}
}
"""
    proposal = r"""
\documentclass[11pt,a4paper]{article}

\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[margin=2.4cm]{geometry}
\usepackage{microtype}
\usepackage{amsmath,amssymb}
\usepackage{booktabs}
\usepackage[skip=6pt]{caption}
\usepackage{xcolor}
\usepackage{fancyhdr}
\usepackage{tikz}
\usepackage[round]{natbib}

\definecolor{ocean}{HTML}{1B4F72}
\definecolor{rust}{HTML}{B84A27}
\definecolor{muted}{HTML}{5E6C77}

\usepackage[
  colorlinks=true,
  linkcolor=ocean,
  citecolor=ocean,
  urlcolor=ocean
]{hyperref}

\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\small\color{muted}Research Proposal: Open Coastal Sensor Network}
\fancyhead[R]{\small\color{muted}Mira Solberg}
\fancyfoot[C]{\small\thepage}
\renewcommand{\headrulewidth}{0.4pt}
\setlength{\headheight}{14pt}

\begin{document}

\thispagestyle{plain}
\noindent
{\small\scshape\color{ocean} Coastal Science Grant Proposal \hfill 24-Month Programme}\\[5pt]
{\Huge\bfseries An Open Coastal Sensor Network for Northern Small Harbours}\\[6pt]
{\large Principal Investigator: Mira Solberg \textbullet\ Co-Investigator: Ines Okafor}\\[8pt]
{\color{ocean}\rule{\textwidth}{1pt}}
\vspace{0.4cm}

\section{Executive Summary}
Over three hundred municipal fishing and ferry harbours operate along northern fjord coastlines without continuous water-level monitoring. Building on our recent six-harbour pilot~\citep{solberg2024entrance,okafor2024telemetry}, this two-year project will deploy twenty-four open-hardware pressure and barometric nodes across twelve working ports, publish live quality-controlled tide feeds, and release a zero-shot transfer library for uninstrumented basins.

\section{Work Packages and Timeline}
The project is organized into three overlapping work packages (Figure~\ref{fig:gantt}):
\begin{itemize}
  \item \textbf{WP1 — Hardware Hardening (Months 1--8):} Manufacture twenty-four sealed titanium pressure loggers and solar UHF gateways with automated bench calibration logs.
  \item \textbf{WP2 — Twelve-Harbour Deployment (Months 6--18):} Partner with municipal harbour authorities to install inner-basin and reference units across winter and spring cycles.
  \item \textbf{WP3 — Open Forecasting Toolkit (Months 12--24):} Release regularized harmonic-plus-Helmholtz models, passive siltation alerts, and public API feeds.
\end{itemize}

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}[x=0.45cm, y=0.75cm, every node/.style={font=\footnotesize}]
    % Grid
    \foreach \m in {0,6,12,18,24} {
      \draw[dashed,gray!35] (\m,0.4) -- (\m,3.6);
      \node[below,muted] at (\m,0.4) {M\m};
    }
    \draw[gray!60] (0,0.4) -- (24,0.4);
    % Bars
    \fill[ocean!80,rounded corners=2pt] (0,2.75) rectangle (8,3.25);
    \node[anchor=east] at (-0.4,3.0) {WP1 Hardware};
    \fill[ocean!55,rounded corners=2pt] (6,1.85) rectangle (18,2.35);
    \node[anchor=east] at (-0.4,2.1) {WP2 Field Network};
    \fill[rust!80,rounded corners=2pt] (12,0.95) rectangle (24,1.45);
    \node[anchor=east] at (-0.4,1.2) {WP3 Open Models};
  \end{tikzpicture}
  \caption{Twenty-four-month project schedule across the three work packages.}
  \label{fig:gantt}
\end{figure}

\section{Budget Summary}
Table~\ref{tab:budget} summarizes the requested 24-month funding allocation across hardware, field travel, and open data infrastructure.

\begin{table}[htbp]
  \centering
  \caption{Requested 24-Month Project Budget (EUR)}
  \label{tab:budget}
  \begin{tabular}{@{}lrrr@{}}
    \toprule
    Category & Year 1 & Year 2 & Total \\
    \midrule
    Sensor nodes \& enclosures (24 units) & 28,800 &  4,200 & 33,000 \\
    Quay barometers \& solar gateways     &  9,600 &  1,800 & 11,400 \\
    Coastal installation \& vessel travel &  7,500 &  6,500 & 14,000 \\
    Open archive hosting \& workshops     &  3,000 &  5,600 &  8,600 \\
    \midrule
    \textbf{Total Requested}              & \textbf{48,900} & \textbf{18,100} & \textbf{67,000} \\
    \bottomrule
  \end{tabular}
\end{table}

\section{Expected Impact}
Every hardware schematic, calibration certificate, and 30-second sea-level record will be released under permissive open licences. Municipal harbour masters gain free, resilient water-level guidance and early shoaling alerts without recurring commercial subscriptions.

\bibliographystyle{plainnat}
\bibliography{refs}
\end{document}
"""
    _write_text(folder / "refs.bib", bib, days_ago=17, now=now)
    _write_text(folder / "harbour_network_proposal.tex", proposal, days_ago=13, now=now)


# ---------------------------------------------------------------------------
# Document 9: Cover letter
# ---------------------------------------------------------------------------

def _write_cover_letter(root: Path, now: float) -> None:
    folder = root / "Personal" / "cover-letter"
    letter = r"""
\documentclass[11pt,a4paper]{article}

\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[margin=2.7cm]{geometry}
\usepackage{microtype}
\usepackage{xcolor}
\usepackage{parskip}
\usepackage[hidelinks]{hyperref}

\pagestyle{empty}

\definecolor{ocean}{HTML}{1B4F72}
\definecolor{muted}{HTML}{5E6C77}

\begin{document}

\noindent
{\Large\bfseries Mira Solberg}\\[2pt]
{\small\color{muted}
  14 Breakwater Lane, Northport \textbullet\
  \href{mailto:m.solberg@example.com}{m.solberg@example.com} \textbullet\
  \href{https://solberg.example.com}{solberg.example.com}
}\\[6pt]
{\color{ocean!60}\rule{\textwidth}{0.7pt}}

\vspace{1.0cm}

\noindent
{\color{muted}November 28, 2026}

\vspace{0.7cm}

\noindent
Search Committee, Postdoctoral Fellowships\\
Nordhavn Marine Observatory\\
42 Pierhead Walk, Nordhavn

\vspace{0.7cm}

\noindent
\textbf{Subject: Application for Postdoctoral Fellowship in Coastal Observations}

\vspace{0.35cm}

\noindent
Dear Search Committee,

I am writing to apply for the Postdoctoral Fellowship in Coastal Observations at the Nordhavn Marine Observatory. I am completing my doctorate in Coastal Engineering at Northport Technical Institute under Prof.\ Tomas Arden, where my research unites low-cost field instrumentation with compact physics-guided harmonic modelling for sheltered working harbours.

During my Ph.D.\ I led an eight-month deployment of eighteen sealed pressure loggers and six shore barometers across northern fishing harbours, maintaining 98.6\% winter data return through four severe low-pressure surges. By combining a lumped Helmholtz entrance-loss prior with Tikhonov-regularized harmonic regression, our system reduced sixty-day out-of-sample water-level error from 4.8\,cm to 1.3\,cm using only fifteen days of local calibration data. Along the way, we discovered that tracking the fitted entrance-friction parameter over rolling windows detects entrance siltation months before shoaling restricts vessel draft.

The Observatory's planned expansion into regional fjord monitoring aligns closely with my background in both field hardware and open-source time-series software. I would be delighted to bring our calibrated sensor designs and transfer-learning pipelines to your northern station network while collaborating with your hydrography and mooring teams.

Enclosed are my curriculum vitae and a brief research statement. Thank you for your time and consideration, and I look forward to the possibility of speaking with you.

\vspace{0.5cm}

\noindent
Sincerely,

\vspace{1.0cm}

\noindent
\textbf{Mira Solberg}

\end{document}
"""
    _write_text(folder / "cover_letter.tex", letter, days_ago=8, now=now)


# ---------------------------------------------------------------------------
# Document 10: XeLaTeX document using fontspec + TeX Gyre
# ---------------------------------------------------------------------------

def _write_xelatex_monograph(root: Path, now: float) -> None:
    folder = root / "Personal" / "typography-essay"
    doc = r"""
% !TEX program = xelatex
\documentclass[11pt,a4paper]{article}

\usepackage[margin=2.8cm]{geometry}
\usepackage{fontspec}
\usepackage{microtype}
\usepackage{booktabs}
\usepackage[skip=6pt]{caption}
\usepackage{xcolor}
\usepackage{setspace}
\setstretch{1.12}

% TeX Gyre OpenType fonts shipped with TeX Live
\setmainfont{texgyrepagella}[
  Extension = .otf,
  UprightFont = *-regular,
  BoldFont = *-bold,
  ItalicFont = *-italic,
  BoldItalicFont = *-bolditalic,
]
\setsansfont{texgyreheros}[
  Extension = .otf,
  UprightFont = *-regular,
  BoldFont = *-bold,
  ItalicFont = *-italic,
  BoldItalicFont = *-bolditalic,
]

\definecolor{ocean}{HTML}{1B4F72}
\definecolor{muted}{HTML}{5A6570}

\usepackage[
  colorlinks=true,
  linkcolor=ocean,
  urlcolor=ocean
]{hyperref}

\begin{document}

\noindent
{\sffamily\footnotesize\color{ocean} FIELD MONOGRAPH \textbullet\ XELATEX \& TEX GYRE PAGELLA}\\[6pt]
{\LARGE\bfseries Engraved Granite and Painted Timber:\\A Short Note on Historical Tide Staffs}\\[6pt]
{\normalsize\color{muted} Mira Solberg \hfill Solheim Coastal Archive}\\[8pt]
{\color{ocean!50}\rule{\textwidth}{0.7pt}}
\vspace{0.6cm}

\section*{Reading Water Before Electronics}
Long before sealed piezoresistive transducers transmitted thirty-second pressure averages over radio links, harbour masters along the northern fjords read water height directly off painted spruce boards and chiselled granite piers. Walking the older stone quays of Kaldvik, Solheim, and Brekk today still reveals deep Roman numerals cut into dressed gneiss blocks---a quiet typographic archive of past storm surges and mean low-water springs.

Good tide-staff lettering solved the same visual problem as good book design under harsher lighting: numerals had to stay unmistakable at twenty metres through sea spray, wet glare, and low winter sun. Carvers favoured open counters, generous horizontal stroke weights, and alternating black-and-cream decimetre bars so a skipper approaching in dusk fog could read decimetres by rhythm alone without deciphering digits.

\section*{Surviving Benchmarks Along the Study Coast}
During our eight-month sensor campaign we levelled every modern pressure logger against the nearest surviving historical tide mark. Table~\ref{tab:staffs} catalogues five intact benchmarks surveyed between Kaldvik and Vesterhavn.

\begin{table}[htbp]
  \centering
  \caption{Surveyed Historical Tide Marks Along the Northern Fjord Coast}
  \label{tab:staffs}
  \begin{tabular}{@{}llrrl@{}}
    \toprule
    Harbour & Material & Year Cut & Datum Offset & Condition \\
    \midrule
    Kaldvik    & Dressed granite & 1894 & $+0.12$\,m & Legible, slight lichen \\
    Solheim    & Cast iron plate & 1912 & $+0.08$\,m & Crisp raised numerals \\
    Brekk      & Painted spruce  & 1958 & $-0.04$\,m & Repainted every 5 years \\
    Lyngfjord  & Dressed granite & 1903 & $+0.15$\,m & Deeply cut, intact \\
    Vesterhavn & Enamel steel    & 1971 & $0.00$\,m  & Reference harbour mark \\
    \bottomrule
  \end{tabular}
\end{table}

\section*{A Typographic Footnote}
Comparing the 1894 Kaldvik granite benchmark against modern mean sea level reflects a subtle apparent offset combining local post-glacial land uplift and nineteenth-century survey convention. Preserving both the physical stone marks and careful digital logs ensures that future coastal engineers can link twentieth-century hand ledgers cleanly to twenty-first-century sensor networks.

\end{document}
"""
    _write_text(folder / "nordic_coast_monograph.tex", doc, days_ago=10, now=now)


# ---------------------------------------------------------------------------
# Document 11: Second paper whose early draft had another title (merge suggestion!)
# ---------------------------------------------------------------------------

def _write_buoy_paper_and_early_draft(root: Path, now: float) -> None:
    folder = root / "Papers" / "buoy-drift"
    bib = r"""
@inproceedings{okafor2024telemetry,
  author    = {Okafor, Ines and Solberg, Mira},
  title     = {Low-Power Acoustic Telemetry for Harbour Tide Stations},
  booktitle = {Proceedings of the Symposium on Coastal Instrumentation},
  year      = {2024},
  pages     = {112--120}
}

@article{arden2023pressure,
  author  = {Arden, Tomas and Vester, Kasper},
  title   = {Long-Term Drift Compensation in Submersible Piezoresistive Gauges},
  journal = {Journal of Field Metrology},
  year    = {2023},
  volume  = {11},
  number  = {4},
  pages   = {245--261}
}
"""
    _write_text(folder / "refs.bib", bib, days_ago=14, now=now)

    shared_section = r"""
\section{Acoustic Channel Characterization}
Shallow harbour channels present severe multipath interference because sound reflects repeatedly between the granite seabed and the moving sea surface. During our autumn trials in Solheim Harbour, impulse responses exhibited delay spreads of 18 to 42 milliseconds across a 280-metre horizontal path from the outer breakwater mooring to the quay receiver.

To maintain reliable packet delivery without exceeding a 45-milliwatt average transmit budget, each submerged node encodes 24-byte telemetry frames using narrowband binary frequency-shift keying at 120 bits per second with a rate-one-half convolutional code and sixteen-bit cyclic redundancy check. Guard intervals of 60 milliseconds between symbols prevent inter-symbol overlap even during steep harbour chop~\citep{okafor2024telemetry}.

Field tests confirmed that vertical transducer placement strongly governs link margin. Suspending the ceramic hydrophone 1.4 metres above the silt floor avoided bottom boundary absorption while staying comfortably below aerated surface wave bubbles. Over fourteen continuous days of autumn gales, packet delivery averaged 96.4 percent before retransmission and 99.8 percent with a single delayed repeat~\citep{arden2023pressure}.
"""

    early_draft = (
        r"""
\documentclass[11pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[margin=2.5cm]{geometry}
\usepackage{microtype}
\usepackage{booktabs}
\usepackage[round]{natbib}
\usepackage[hidelinks]{hyperref}

\title{Field Notes on Subsurface Acoustic Links in Small Harbours}
\author{Ines Okafor and Mira Solberg}
\date{September 2026}

\begin{document}
\maketitle

\section{Preliminary Notes}
These working notes collect initial bench and harbour observations from our September hydrophone trials at Solheim pier. Our aim was simply to check whether low-cost ceramic transducers could push hourly pressure averages across a 250-metre harbour basin without running underwater cables across the fairway.

Early tests with uncoded transmissions suffered burst dropouts whenever ferry propellers crossed the channel. Adding a slow guard interval and simple retry queue resolved almost all lost packets during calm afternoons, though heavy swells still raised the ambient noise floor by twelve decibels.
"""
        + shared_section
        + r"""
\section{Bench Power Measurements}
On the laboratory power supply, sleep current settled at 14 microamperes while active transmission drew 38 milliamperes at 3.3 volts for 1.8 seconds per hourly burst. Under those duty cycles a single lithium D-cell sustains more than two years of autonomous logging before servicing is required.

\section{Remaining Hardware Checks}
Before drafting the full manuscript we need to test winter biofouling resistance on the ceramic potting compound, compare two-hop relay routing around curved breakwaters, and verify receiver sensitivity when ambient harbour ice forms along the quay wall.

\bibliographystyle{plainnat}
\bibliography{refs}
\end{document}
"""
    )

    final_paper = (
        r"""
\documentclass[11pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage[margin=2.5cm]{geometry}
\usepackage{microtype}
\usepackage{amsmath}
\usepackage{booktabs}
\usepackage[skip=6pt]{caption}
\usepackage{tikz}
\usetikzlibrary{arrows.meta,positioning}
\usepackage[round]{natbib}
\usepackage[hidelinks]{hyperref}

\title{\textbf{Low-Power Acoustic Telemetry for Coastal Mooring Arrays}}
\author{Ines Okafor \and Mira Solberg}
\date{November 2026}

\begin{document}
\maketitle

\begin{abstract}
Autonomous coastal monitoring networks often fail at the physical cable connecting submerged sensors to shore stations. We present a low-power acoustic telemetry protocol tailored to sheltered harbour basins spanning 100 to 400 metres. Combining narrowband frequency-shift keying with adaptive guard intervals and opportunistic ferry-quiet scheduling achieves 99.8\% frame delivery at 45\,mW transmit power across a fourteen-day winter trial.
\end{abstract}

\section{Introduction}
Cabled seabed instrumentation works well inside dedicated research observatories, yet routine trawler traffic, anchor drag, and winter ice floes rapidly damage exposed cables in working municipal harbours. Wireless through-water telemetry removes the most vulnerable component of the deployment chain while allowing submerged gauges to sit quietly on weighted frames far from quay propeller wash.
"""
        + shared_section
        + r"""
\section{Protocol Frame Architecture}
Figure~\ref{fig:frame} summarizes the 24-byte telemetry frame format. Keeping payloads compact bounds transmit duration to 1.8\,s, minimizing collision probability with passing vessels.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}[font=\footnotesize]
    \draw[thick] (0,0) rectangle (1.6,0.8) node[midway] {Sync (2\,B)};
    \draw[thick] (1.6,0) rectangle (3.4,0.8) node[midway] {Node ID (2\,B)};
    \draw[thick] (3.4,0) rectangle (6.4,0.8) node[midway] {Timestamp (4\,B)};
    \draw[thick] (6.4,0) rectangle (10.6,0.8) node[midway] {Pressure + Temp (14\,B)};
    \draw[thick] (10.6,0) rectangle (12.4,0.8) node[midway] {CRC (2\,B)};
  \end{tikzpicture}
  \caption{Compact 24-byte acoustic telemetry frame transmitted every thirty minutes.}
  \label{fig:frame}
\end{figure}

\section{Winter Reliability Summary}
Table~\ref{tab:link} compares link delivery across three mooring distances during the November field trial at Solheim Harbour.

\begin{table}[htbp]
  \centering
  \caption{Acoustic Link Delivery Across Three Harbour Ranges}
  \label{tab:link}
  \begin{tabular}{@{}lrrr@{}}
    \toprule
    Range & Raw Delivery & With 1 Retry & Avg.\ Energy/Frame \\
    \midrule
    120\,m & 98.9\% & 100.0\% & 81\,mJ \\
    280\,m & 96.4\% &  99.8\% & 84\,mJ \\
    390\,m & 91.2\% &  98.7\% & 92\,mJ \\
    \bottomrule
  \end{tabular}
\end{table}

\section{Conclusion}
Simple narrowband acoustic modulation paired with conservative guard intervals provides reliable, cable-free telemetry across small harbours at negligible battery cost. Extending the scheduler to handle multi-node time-division access will allow entire coastal arrays to share one shore hydrophone.

\bibliographystyle{plainnat}
\bibliography{refs}
\end{document}
"""
    )

    _write_text(folder / "early_notes.tex", early_draft, days_ago=36, now=now)
    _write_text(folder / "buoy_telemetry.tex", final_paper, days_ago=6, now=now)


# ---------------------------------------------------------------------------
# Document 12: Small broken document (for error / check showcases)
# ---------------------------------------------------------------------------

def _write_broken_doc(root: Path, now: float) -> None:
    folder = root / "Papers" / "broken-notes"
    broken = r"""
\documentclass[11pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{graphicx}

\title{Unfinished Harbour Calibration Scratchpad}
\author{Tomas Arden}
\date{December 2026}

\begin{document}
\maketitle

\section{Draft Notes}
% TODO: fix undefined macro and add the missing harbour map before compiling
This intentionally broken scratchpad demonstrates how Texloft reports build errors and pre-flight issues.

First, an undefined control sequence appears right here: \undefinedtidalmacro{42}.

Second, a missing figure is referenced below:
\begin{figure}[htbp]
  \centering
  \includegraphics[width=0.7\textwidth]{missing_harbour_map.png}
  \caption{Map not yet exported.}
\end{figure}

Third, an undefined citation appears in text~\cite{ghost2099missing}, alongside an unresolved cross-reference to Section~\ref{sec:notyet}.

\end{document}
"""
    _write_text(folder / "broken.tex", broken, days_ago=1.8, now=now)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def write_demo(root: Path) -> None:
    """Write the complete made-up Texloft demo library under `root`."""
    root = Path(root)
    for sub in ("Papers", "Thesis", "Teaching", "Personal", "Archive"):
        (root / sub).mkdir(parents=True, exist_ok=True)

    now = time.time()

    _write_tides_project(root, now)
    _write_thesis_project(root, now)
    _write_slides_project(root, now)
    _write_cv_project(root, now)
    _write_lecture_notes(root, now)
    _write_lab_report(root, now)
    _write_cheat_sheets(root, now)
    _write_proposal(root, now)
    _write_cover_letter(root, now)
    _write_xelatex_monograph(root, now)
    _write_buoy_paper_and_early_draft(root, now)
    _write_broken_doc(root, now)
