#!/usr/bin/env python3
"""VigIA 2.5.12 update film — ring limit appearance.

Renders 1920x1080 @ 60 fps with Skia, shapes type with Inter + HarfBuzz
through Cinetic Studio's lettering helper, and builds the score/mix with
FFmpeg. Picture and source stay in the project folder.
"""
from __future__ import annotations

import argparse
import math
import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import skia as sk

HERE = Path(__file__).resolve().parent
SKILL_SCRIPTS = Path.home() / ".agents" / "skills" / "cinetic-studio" / "scripts"
sys.path.insert(0, str(SKILL_SCRIPTS))
import lettering as lt  # noqa: E402

W, H = 1920, 1080
FPS = 60
BPM = 70.0
BEATS = 20
DURATION = BEATS * 60.0 / BPM          # 17.142857 s
FRAMES = round(DURATION * FPS)          # 1029

REPO = next((p for p in (HERE, *HERE.parents) if (p / "icons").is_dir()),
            Path.home() / "github.com" / "stefanoferrao" / "vigia")
ICON_DIR = REPO / "icons"
ASSET_DIR = REPO / "assets"

FONT_DIR = HERE / "fonts"
FONT_REG = str(FONT_DIR / "Inter-Regular.ttf")
FONT_MED = str(FONT_DIR / "Inter-Medium.ttf")
FONT_SEMI = str(FONT_DIR / "Inter-SemiBold.ttf")

THEME = {
    "bg": "#08080c",
    "surface": "#141418",
    "border": "#2a2a30",
    "text": "#e6e6ec",
    "secondary": "#9f9fa4",
    "dim": "#777b89",
    "divider": "#33343a",
    "ok": "#4cc38a",
    "warn": "#f2bd34",
    "crit": "#ff6b68",
    "primary": "#8b93ff",
    "menu": "#24252b",
    "menu_border": "#3a3b42",
    "hover": "#3a3b42",
    "chip": "#1b1c22",
}

PROVIDERS = {
    "claude": {"name": "Claude", "icon": "claude.svg", "tint": "#d97757",
               "five": 14, "weekly": 57},
    "codex": {"name": "Codex", "icon": "openai.svg", "tint": "#e6e6ec",
              "five": 2, "weekly": 83},
    "copilot": {"name": "GitHub Copilot", "icon": "copilot.svg", "tint": "#e6e6ec",
                "five": 0, "weekly": 0},
    "antigravity": {"name": "Antigravity", "icon": "antigravity.svg", "tint": "#4285f4",
                    "five": 0, "weekly": 92},
    "opencode": {"name": "OpenCode Go", "icon": "opencode.svg", "tint": "#e6e6ec",
                 "five": 0, "weekly": 3},
}


def beat(b: float) -> float:
    return b * 60.0 / BPM


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def smooth(x: float) -> float:
    x = clamp01(x)
    return x * x * (3.0 - 2.0 * x)


def ease_out(x: float) -> float:
    x = clamp01(x)
    return 1.0 - (1.0 - x) ** 3


def ease_in_out(x: float) -> float:
    x = clamp01(x)
    return 4 * x * x * x if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def ease_out_back(x: float, s: float = 1.25) -> float:
    x = clamp01(x)
    return 1 + (s + 1) * (x - 1) ** 3 + s * (x - 1) ** 2


def lerp(a: float, b: float, p: float) -> float:
    return a + (b - a) * p


def pulse(t: float, t0: float, attack: float = 0.04, decay: float = 0.35) -> float:
    if t < t0:
        return 0.0
    d = t - t0
    if d < attack:
        return d / attack
    return max(0.0, 1.0 - (d - attack) / decay)


def col(hex_color: str, alpha: float = 1.0) -> sk.Color:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return sk.Color(r, g, b, max(0, min(255, int(round(255 * clamp01(alpha))))))


def state_color(percent: float) -> str:
    if percent >= 80:
        return THEME["crit"]
    if percent >= 60:
        return THEME["warn"]
    return THEME["ok"]


# --------------------------------------------------------------------------- text

@lru_cache(maxsize=8)
def lockup_paths(size: float):
    line = lt.shape(FONT_SEMI, "VigIA")
    placed = line.place(size, 0.0, 0.0, align=0.0, center_ink=True)
    ia = placed.select("IA")
    bounds = placed.path.computeTightBounds()
    return placed.path, ia.path, bounds


@lru_cache(maxsize=512)
def text_path(font_file: str, text: str, size: float, align: float,
              tracking: float, features: tuple) -> sk.Path:
    line = lt.shape(font_file, text, tracking=tracking,
                    features=dict(features) or None)
    placed = line.place(size, 0.0, 0.0, align=align, center_ink=True)
    return placed.path


def text_width(font_file: str, text: str, size: float, tracking: float = 0.0) -> float:
    line = lt.shape(font_file, text, tracking=tracking)
    return line.width(size)


def draw_text(c: sk.Canvas, text: str, font_file: str, size: float, x: float, y: float,
              color: str, alpha: float = 1.0, align: float = 0.5,
              tracking: float = 0.0, features: tuple = ()) -> None:
    if alpha <= 0.002 or not text:
        return
    path = text_path(font_file, text, round(float(size), 2), align,
                     round(float(tracking), 4), tuple(features))
    paint = sk.Paint(AntiAlias=True, Color=col(color))
    if alpha < 1.0:
        paint.setAlpha(max(0, min(255, int(round(255 * clamp01(alpha))))))
    c.save()
    c.translate(x, y)
    c.drawPath(path, paint)
    c.restore()


def draw_caption(c: sk.Canvas, text: str, t: float, t_in: float, t_out: float,
                 y: float = 290, size: float = 72, color: str = THEME["text"],
                 rise: float = 16.0) -> None:
    a_in = smooth((t - t_in) / 0.32)
    a_out = smooth((t - t_out) / 0.28)
    alpha = a_in * (1.0 - a_out)
    if alpha <= 0.002:
        return
    p_in = ease_out((t - t_in) / 0.5)
    dy = (1.0 - p_in) * rise - a_out * 10.0
    draw_text(c, text, FONT_MED, size, 960, y + dy, color, alpha, align=0.5)


# --------------------------------------------------------------------------- assets

@lru_cache(maxsize=32)
def svg_image(name: str, tint: str | None, px: int = 256) -> sk.Image:
    path = ASSET_DIR / name if (ASSET_DIR / name).is_file() else ICON_DIR / name
    data = path.read_bytes()
    dom = sk.SVGDOM.MakeFromStream(sk.MemoryStream(data))
    dom.setContainerSize(sk.Size(24, 24))
    surf = sk.Surface(px, px)
    canvas = surf.getCanvas()
    canvas.clear(0)
    canvas.scale(px / 24.0, px / 24.0)
    if tint:
        paint = sk.Paint(AntiAlias=True,
                         ColorFilter=sk.ColorFilters.Blend(col(tint), sk.BlendMode.kSrcIn))
        canvas.saveLayer(None, paint)
        dom.render(canvas)
        canvas.restore()
    else:
        dom.render(canvas)
    return surf.makeImageSnapshot()


def draw_icon_centered(c: sk.Canvas, provider: str, cx: float, cy: float,
                       size: float, alpha: float = 1.0) -> None:
    if alpha <= 0.002:
        return
    cfg = PROVIDERS[provider]
    img = svg_image(cfg["icon"], cfg["tint"])
    paint = sk.Paint(AntiAlias=True)
    if alpha < 1.0:
        paint.setAlpha(max(0, min(255, int(round(255 * clamp01(alpha))))))
    c.drawImageRect(img, sk.Rect.MakeXYWH(cx - size / 2, cy - size / 2, size, size),
                    sk.SamplingOptions(sk.FilterMode.kLinear), paint)


def draw_vigia_mark(c: sk.Canvas, cx: float, cy: float, size: float,
                    alpha: float = 1.0) -> None:
    """Official app mark from assets/vigia.svg, drawn as vectors."""
    if alpha <= 0.002:
        return
    scale = size / 24.0
    c.save()
    c.translate(cx - size / 2, cy - size / 2)
    c.scale(scale, scale)
    halo = make_paint(col(THEME["primary"], 0.22 * alpha), blur=9)
    c.drawRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(0.5, 6.0, 23.0, 12.0), 6, 6), halo)
    body = sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(1.5, 7, 21, 10), 5, 5)
    c.drawRRect(body, sk.Paint(AntiAlias=True, Color=col("#1b1b1f", alpha)))
    c.drawRRect(body, make_paint(col("#e6e6ec", 0.72 * alpha), sk.Paint.kStroke_Style, 1.0))
    for x, y, h, color, a in ((6.6, 11, 4, "#d97757", 1.0),
                              (10.9, 8.6, 6.4, "#e6e6ec", 1.0),
                              (15.2, 9.8, 5.2, "#e6e6ec", 0.75)):
        c.drawRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(x, y, 2.2, h), 1.1, 1.1),
                    sk.Paint(AntiAlias=True, Color=col(color, a * alpha)))
    c.restore()


@lru_cache(maxsize=1)
def noise_image() -> sk.Image:
    rng = np.random.default_rng(42)
    h, w = 540, 960
    arr = np.empty((h, w, 4), dtype=np.uint8)
    arr[..., 0] = 255
    arr[..., 1] = 255
    arr[..., 2] = 255
    arr[..., 3] = rng.integers(0, 14, size=(h, w), dtype=np.uint8)
    return sk.Image.fromarray(arr)


def make_paint(color: sk.Color, style: int = sk.Paint.kFill_Style,
               stroke: float = 0.0, blur: float = 0.0) -> sk.Paint:
    paint = sk.Paint(AntiAlias=True, Color=color, Style=style)
    if stroke:
        paint.setStrokeWidth(stroke)
    if blur:
        paint.setMaskFilter(sk.MaskFilter.MakeBlur(sk.kNormal_BlurStyle, blur))
    return paint


def draw_background(c: sk.Canvas, t: float, glow: float = 1.0) -> None:
    c.clear(col(THEME["bg"]))
    sh = sk.GradientShader.MakeRadial(
        sk.Point(960, 600), 1120,
        [col("#1d2038"), col("#10111b"), col("#08080c")],
        [0.0, 0.52, 1.0])
    c.drawPaint(sk.Paint(Shader=sh))
    breath = 0.88 + 0.12 * math.sin(t * 0.9 - 0.4)
    sh2 = sk.GradientShader.MakeRadial(
        sk.Point(960, 620), 640,
        [col(THEME["primary"], 0.10 * glow * breath),
         col(THEME["primary"], 0.035 * glow * breath),
         col(THEME["primary"], 0.0)],
        [0.0, 0.55, 1.0])
    c.drawPaint(sk.Paint(Shader=sh2))
    sh3 = sk.GradientShader.MakeRadial(
        sk.Point(960, 540), 1080,
        [sk.Color(0, 0, 0, 0), sk.Color(0, 0, 0, 70), sk.Color(0, 0, 0, 185)],
        [0.0, 0.62, 1.0])
    c.drawPaint(sk.Paint(Shader=sh3))
    grain = noise_image()
    c.drawImageRect(grain, sk.Rect.MakeXYWH(0, 0, W, H),
                    sk.SamplingOptions(sk.FilterMode.kLinear), sk.Paint())


# --------------------------------------------------------------------------- shapes

def draw_pill_box(c: sk.Canvas, cx: float, cy: float, w: float, h: float,
                  alpha: float = 1.0, radius: float | None = None,
                  fill: str = THEME["surface"], border: str = THEME["border"],
                  glow: float = 1.0, shadow: float = 32.0):
    if alpha <= 0.002 or w <= 0.5 or h <= 0.5:
        return None
    r = min(h / 2 if radius is None else radius, w / 2, h / 2)
    rect = sk.Rect.MakeXYWH(cx - w / 2, cy - h / 2, w, h)
    rr = sk.RRect.MakeRectXY(rect, r, r)
    if glow > 0.01 and h > 18:
        gp = make_paint(col(THEME["primary"], 0.085 * glow * alpha), blur=64)
        c.drawRRect(rr, gp)
    if shadow > 0.1 and h > 18:
        sp = make_paint(sk.Color(0, 0, 0, int(160 * alpha)), blur=shadow)
        c.save()
        c.translate(0, 16 if h > 60 else 4)
        c.drawRRect(rr, sp)
        c.restore()
    c.drawRRect(rr, sk.Paint(AntiAlias=True, Color=col(fill, alpha)))
    c.drawRRect(rr, make_paint(col(border, alpha), sk.Paint.kStroke_Style, 1.5))
    return rr


def draw_menu_panel(c: sk.Canvas, x: float, y: float, w: float, h: float,
                    alpha: float = 1.0) -> None:
    if alpha <= 0.002:
        return
    draw_pill_box(c, x + w / 2, y + h / 2, w, h, alpha=alpha, radius=16,
                  fill=THEME["menu"], border=THEME["menu_border"],
                  glow=0.0, shadow=28)


def draw_radio(c: sk.Canvas, x: float, y: float, size: float, selected: bool,
               alpha: float = 1.0) -> None:
    if alpha <= 0.002:
        return
    cx, cy = x + size / 2, y + size / 2
    r = size / 2
    c.drawCircle(cx, cy, r, make_paint(col(THEME["secondary"], alpha * 0.8),
                                       sk.Paint.kStroke_Style, 1.8))
    if selected:
        c.drawCircle(cx, cy, r * 0.46, sk.Paint(AntiAlias=True,
                                                Color=col(THEME["primary"], alpha)))


def cursor_path(scale: float = 1.0) -> sk.Path:
    pts = [(0, 0), (0, 27), (6.7, 21.0), (11.8, 32.5), (16.0, 30.6),
           (10.9, 19.4), (19.8, 19.4)]
    path = sk.Path()
    path.moveTo(pts[0][0] * scale, pts[0][1] * scale)
    for x, y in pts[1:]:
        path.lineTo(x * scale, y * scale)
    path.close()
    return path


def draw_cursor(c: sk.Canvas, x: float, y: float, alpha: float = 1.0,
                pressed: float = 0.0) -> None:
    if alpha <= 0.002:
        return
    scale = 1.25 * (1.0 - 0.12 * pressed)
    path = cursor_path(scale)
    c.save()
    c.translate(x, y)
    shadow = sk.Paint(AntiAlias=True, Color=sk.Color(0, 0, 0, int(140 * alpha)),
                      MaskFilter=sk.MaskFilter.MakeBlur(sk.kNormal_BlurStyle, 5))
    c.save()
    c.translate(2, 4)
    c.drawPath(path, shadow)
    c.restore()
    c.drawPath(path, sk.Paint(AntiAlias=True, Color=col("#f4f4f7", alpha)))
    outline = make_paint(col("#10111a", alpha), sk.Paint.kStroke_Style, 2.2)
    outline.setStrokeJoin(sk.Paint.kRound_Join)
    c.drawPath(path, outline)
    c.restore()


def keyframe(t: float, keys: list) -> tuple:
    if t <= keys[0][0]:
        return keys[0][1]
    for (t0, p0), (t1, p1) in zip(keys, keys[1:]):
        if t <= t1:
            u = ease_in_out((t - t0) / max(1e-6, t1 - t0))
            return (lerp(p0[0], p1[0], u), lerp(p0[1], p1[1], u))
    return keys[-1][1]


# --------------------------------------------------------------------------- rings

def _arc_track(c: sk.Canvas, cx: float, cy: float, radius: float,
               start: float, sweep: float, width: float, alpha: float) -> None:
    paint = make_paint(col(THEME["border"], alpha), sk.Paint.kStroke_Style, width)
    paint.setStrokeCap(sk.Paint.kRound_Cap)
    if abs(sweep) >= 359.9:
        c.drawCircle(cx, cy, radius, paint)
    else:
        oval = sk.Rect.MakeXYWH(cx - radius, cy - radius, radius * 2, radius * 2)
        c.drawArc(oval, start, sweep, False, paint)


def _arc_fill(c: sk.Canvas, cx: float, cy: float, radius: float,
              start: float, sweep: float, frac: float, color: str,
              width: float, alpha: float) -> None:
    frac = clamp01(frac)
    if frac <= 0.001:
        return
    paint = make_paint(col(color, alpha), sk.Paint.kStroke_Style, width)
    paint.setStrokeCap(sk.Paint.kRound_Cap)
    oval = sk.Rect.MakeXYWH(cx - radius, cy - radius, radius * 2, radius * 2)
    if abs(sweep) >= 359.9 and frac >= 0.999:
        c.drawCircle(cx, cy, radius, paint)
    else:
        c.drawArc(oval, start, sweep * frac, False, paint)


def draw_rings(c: sk.Canvas, cx: float, cy: float, size: float, style: str,
               values: list, progress: float = 1.0, icon_provider: str | None = None,
               alpha: float = 1.0, icon_alpha: float = 1.0) -> None:
    """Draw double / split / twin / single rings like the VigIA pill.

    values is [(percent, frac_of_total), ...]: two items for dual styles
    (5h first, weekly second) or one for single styles.
    """
    if alpha <= 0.002 or size <= 2:
        return
    stroke = max(2.0, size * 0.095)
    gap = max(1.5, stroke * 0.5)
    radius = size / 2 - stroke / 2
    inner = max(stroke, radius - stroke - gap)
    icon_size = size * 0.42

    if style == "double" and len(values) >= 2:
        (five, wf), (week, ww) = values[0], values[1]
        _arc_track(c, cx, cy, radius, -90, 360, stroke, alpha)
        _arc_fill(c, cx, cy, radius, -90, 360, five / 100 * progress,
                  state_color(five), stroke, alpha)
        _arc_track(c, cx, cy, inner, -90, 360, stroke, alpha)
        _arc_fill(c, cx, cy, inner, -90, 360, week / 100 * progress,
                  state_color(week), stroke, alpha)
    elif style == "split" and len(values) >= 2:
        (five, _), (week, _) = values[0], values[1]
        # One circle, two detached arcs on the same radius: weekly longer
        # (190°) and 5h shorter (146°), with 12° of air on each side.
        start_top, span_top = 270.0 - 73.0, 146.0
        start_bot, span_bot = 90.0 - 95.0, 190.0
        _arc_track(c, cx, cy, radius, start_top, span_top, stroke, alpha)
        _arc_fill(c, cx, cy, radius, start_top, span_top, five / 100 * progress,
                  state_color(five), stroke, alpha)
        _arc_track(c, cx, cy, radius, start_bot, span_bot, stroke, alpha)
        _arc_fill(c, cx, cy, radius, start_bot, span_bot, week / 100 * progress,
                  state_color(week), stroke, alpha)
    elif style == "twin" and len(values) >= 2:
        (five, _), (week, _) = values[0], values[1]
        sep = size * 0.12
        x1, x2 = cx - (size + sep) / 2, cx + (size + sep) / 2
        _arc_track(c, x1, cy, radius, -90, 360, stroke, alpha)
        _arc_fill(c, x1, cy, radius, -90, 360, five / 100 * progress,
                  state_color(five), stroke, alpha)
        _arc_track(c, x2, cy, radius, -90, 360, stroke, alpha)
        _arc_fill(c, x2, cy, radius, -90, 360, week / 100 * progress,
                  state_color(week), stroke, alpha)
        if icon_provider:
            draw_icon_centered(c, icon_provider, x1, cy, icon_size, alpha * icon_alpha)
            draw_icon_centered(c, icon_provider, x2, cy, icon_size, alpha * icon_alpha)
        return
    else:
        if not values:
            return
        pct = values[0][0]
        _arc_track(c, cx, cy, radius, -90, 360, stroke, alpha)
        _arc_fill(c, cx, cy, radius, -90, 360, pct / 100 * progress,
                  state_color(pct), stroke, alpha)

    if icon_provider:
        draw_icon_centered(c, icon_provider, cx, cy, icon_size, alpha * icon_alpha)


# --------------------------------------------------------------------------- pill

RING_D = 120
PILL_H = 164
PILL_PAD = 46
BLOCK_GAP = 30
RING_GAP = 12


def _text_metrics():
    lw = max(text_width(FONT_MED, "5h", 18), text_width(FONT_MED, "7d", 18))
    vw = text_width(FONT_SEMI, "100%", 26) + 2
    return lw, vw


def ring_pill_layout(style: str, keys: list, width: float | None = None,
                     with_text: bool = True):
    lw, vw = _text_metrics() if with_text else (0, 0)
    text_w = (lw + 10 + vw) if with_text else 0
    ring_w = RING_D if style != "twin" else 2 * RING_D + RING_D * 0.12
    gap_ring = RING_GAP if with_text else 0
    seg_w = ring_w + gap_ring + text_w
    total = len(keys) * seg_w + (len(keys) - 1) * BLOCK_GAP
    if width is None:
        width = total + 2 * PILL_PAD
    return {"width": width, "seg_w": seg_w, "ring_w": ring_w, "text_w": text_w,
            "lw": lw, "vw": vw, "content_w": total}


def draw_ring_pill(c: sk.Canvas, cx: float, cy: float, width: float | None,
                   style: str, keys: list, progress=1.0, alpha: float = 1.0,
                   glow: float = 0.9, percentages: float = 1.0,
                   t: float = 0.0) -> None:
    """A pill with one ring block per provider; percentages right of each ring.

    percentages fades 1 -> 0 and the pill collapses to just the rings + icons.
    """
    if alpha <= 0.002:
        return
    full = ring_pill_layout(style, keys, width, with_text=True)
    bare = ring_pill_layout(style, keys, with_text=False)
    pct = clamp01(percentages)
    k = 1.0 - pct
    width_full = width if width is not None else full["width"]
    draw_w = lerp(width_full, bare["width"], k)
    draw_pill_box(c, cx, cy, draw_w, PILL_H, alpha=alpha, radius=PILL_H / 2,
                  glow=glow, shadow=30)
    for i, key in enumerate(keys):
        cfg = PROVIDERS[key]
        left_full = cx - full["content_w"] / 2 + i * (full["seg_w"] + BLOCK_GAP)
        left_bare = cx - bare["content_w"] / 2 + i * (bare["seg_w"] + BLOCK_GAP)
        seg_left = lerp(left_full, left_bare, k)
        ring_center = seg_left + full["ring_w"] / 2
        if callable(progress):
            p = progress(t, i)
        elif isinstance(progress, (list, tuple)):
            p = progress[i]
        else:
            p = progress
        p = clamp01(p)
        draw_rings(c, ring_center, cy, RING_D, style,
                   [(cfg["five"], 1.0), (cfg["weekly"], 1.0)],
                   progress=p, icon_provider=key, alpha=alpha)
        if pct <= 0.002:
            continue
        tx = seg_left + full["ring_w"] + RING_GAP
        lw, vw = full["lw"], full["vw"]
        rows = (("5h", cfg["five"]), ("7d", cfg["weekly"]))
        for row, (label, pct_value) in enumerate(rows):
            ry = cy + (-17 if row == 0 else 19)
            draw_text(c, label, FONT_MED, 18, tx, ry, THEME["secondary"],
                      alpha * pct, align=0.0)
            shown = round(pct_value * p)
            draw_text(c, f"{shown}%", FONT_SEMI, 26, tx + lw + 10 + vw, ry,
                      state_color(pct_value), alpha * pct, align=1.0)


def draw_classic_chip(c: sk.Canvas, cx: float, cy: float, provider: str,
                      pct: float, progress: float, alpha: float) -> None:
    if alpha <= 0.002:
        return
    w, h = 260, 88
    draw_pill_box(c, cx, cy, w, h, alpha=alpha, radius=h / 2, glow=0.7, shadow=24)
    icon_size = 34
    draw_icon_centered(c, provider, cx - w / 2 + 44, cy - 4, icon_size, alpha)
    shown = round(pct * clamp01(progress))
    draw_text(c, f"{shown}%", FONT_SEMI, 34, cx - w / 2 + 72, cy - 7,
              THEME["text"], alpha, align=0.0)
    bx = cx - w / 2 + 72
    bw = 104
    by = cy + 18
    c.drawRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(bx, by, bw, 4), 2, 2),
                sk.Paint(AntiAlias=True, Color=col(THEME["divider"], alpha)))
    fw = bw * pct / 100 * clamp01(progress)
    if fw > 0.8:
        c.drawRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(bx, by, fw, 4), 2, 2),
                    sk.Paint(AntiAlias=True, Color=col(THEME["primary"], alpha)))


# --------------------------------------------------------------------------- menu

MENU_X, MENU_Y, MENU_W, MENU_H = 540, 488, 840, 430
MENU_ROW_KEYS = ("classic", "ring_5h", "ring_weekly", "double", "split", "twin")
MENU_ROW_OFFSETS = {
    "classic": 116, "ring_5h": 160, "ring_weekly": 204,
    "double": 294, "split": 338, "twin": 382,
}
MENU_LABELS = {
    "classic": "Clássico (como hoje)",
    "ring_5h": "Anel · só 5h",
    "ring_weekly": "Anel · só 7d",
    "double": "Anel duplo (concêntrico)",
    "split": "Anel dividido ao meio",
    "twin": "Dois anéis lado a lado",
}
MENU_CLICK_X = MENU_X + 420


def menu_row_y(key: str) -> float:
    return MENU_Y + MENU_ROW_OFFSETS[key]


def draw_appearance_menu(c: sk.Canvas, selected: str, alpha: float,
                         hover: str | None = None) -> None:
    if alpha <= 0.002:
        return
    draw_menu_panel(c, MENU_X, MENU_Y, MENU_W, MENU_H, alpha=alpha)
    draw_text(c, "Aparência dos limites", FONT_SEMI, 25, MENU_X + 28,
              MENU_Y + 32, THEME["text"], alpha, align=0.0)
    c.drawRect(sk.Rect.MakeXYWH(MENU_X + 16, MENU_Y + 58, MENU_W - 32, 1),
               sk.Paint(AntiAlias=True, Color=col(THEME["menu_border"], alpha)))
    draw_text(c, "Um limite", FONT_MED, 17, MENU_X + 28, MENU_Y + 84,
              THEME["secondary"], alpha, align=0.0, tracking=0.04)
    draw_text(c, "Dois limites (5h + 7d)", FONT_MED, 17, MENU_X + 28,
              MENU_Y + 260, THEME["secondary"], alpha, align=0.0, tracking=0.04)
    c.drawRect(sk.Rect.MakeXYWH(MENU_X + 16, MENU_Y + 232, MENU_W - 32, 1),
               sk.Paint(AntiAlias=True, Color=col(THEME["menu_border"], alpha)))
    for key in MENU_ROW_KEYS:
        ry = menu_row_y(key)
        if hover == key:
            c.drawRRect(sk.RRect.MakeRectXY(
                sk.Rect.MakeXYWH(MENU_X + 10, ry - 20, MENU_W - 20, 40), 8, 8),
                sk.Paint(AntiAlias=True, Color=col(THEME["hover"], alpha)))
        draw_radio(c, MENU_X + 30, ry - 10, 20, key == selected, alpha)
        draw_text(c, MENU_LABELS[key], FONT_REG if key != selected else FONT_MED,
                  24, MENU_X + 68, ry, THEME["text"], alpha, align=0.0)


# --------------------------------------------------------------------------- shots

S2_START = beat(5)
CLICK_SPLIT = beat(6.2)
CLICK_TWIN = beat(7.55)
CLICK_DOUBLE = beat(8.85)
S2_END = beat(10)
S3_END = beat(14)
S4_END = beat(17.5)


def scene2_state(t: float):
    if t < CLICK_SPLIT:
        return "double", S2_START + 0.12
    if t < CLICK_TWIN:
        return "split", CLICK_SPLIT
    if t < CLICK_DOUBLE:
        return "twin", CLICK_TWIN
    return "double", CLICK_DOUBLE


def draw_shot1(c: sk.Canvas, t: float) -> None:
    sweep = ease_out((t - 0.12) / 1.05)
    scale = 0.90 + 0.10 * clamp01(ease_out_back((t - 0.04) / 0.8))
    cx, cy = 690, 568
    size = 330 * scale

    halo = smooth((t - 0.05) / 0.5) * (1 - smooth((t - beat(4.45)) / 0.35))
    if halo > 0.002:
        c.drawCircle(cx, cy, size / 2 + 16,
                     make_paint(col(THEME["crit"], 0.10 * halo), blur=40))
    draw_rings(c, cx, cy, size, "double",
               [(PROVIDERS["codex"]["five"], 1.0),
                (PROVIDERS["codex"]["weekly"], 1.0)],
               progress=sweep, icon_provider="codex")
    a_name = smooth((t - 0.4) / 0.4) * (1 - smooth((t - beat(4.7)) / 0.3))
    draw_text(c, "Codex", FONT_MED, 28, cx, cy + size / 2 + 42,
              THEME["secondary"], a_name)

    # percentages on the right: 5h on top, 7d underneath
    a_block = smooth((t - 0.32) / 0.45)
    slide = (1.0 - ease_out((t - 0.32) / 0.55)) * 26.0
    x_label = 1000 + slide
    x_value = 1320 + slide
    rows = (("5h", PROVIDERS["codex"]["five"], cy - 92),
            ("7d", PROVIDERS["codex"]["weekly"], cy + 74))
    for label, pct, ry in rows:
        draw_text(c, label, FONT_MED, 28, x_label, ry - 32,
                  THEME["secondary"], a_block, align=0.0)
        draw_text(c, f"{round(pct * clamp01(sweep))}%", FONT_SEMI, 88,
                  x_value, ry, state_color(pct), a_block, align=1.0)
    c.drawRect(sk.Rect.MakeXYWH(x_label, cy - 10, x_value - x_label, 1.5),
               sk.Paint(AntiAlias=True, Color=col(THEME["divider"], a_block * 0.9)))

    kicker_a = smooth((t - 0.06) / 0.3) * (1 - smooth((t - beat(4.5)) / 0.3))
    draw_text(c, "2.5.12  ·  APARÊNCIA DOS LIMITES", FONT_MED, 21, 960, 164,
              THEME["secondary"], kicker_a, tracking=0.08)
    draw_caption(c, "Os dois limites, numa argola.", t, 0.10, beat(4.45),
                 y=250, size=66)


def draw_shot2(c: sk.Canvas, t: float) -> None:
    style, t0 = scene2_state(t)
    prog = ease_out((t - t0) / 0.5)
    since = t - t0
    glow = 0.75 + 0.55 * max(0.0, 1.0 - since / 0.40)
    pill_cy = 314
    draw_ring_pill(c, 960, pill_cy, 1210, style,
                   ["claude", "codex", "antigravity"], progress=prog, glow=glow)

    draw_caption(c, "Três desenhos. 5h e 7d juntos.", t, S2_START + 0.05,
                 S2_END - 0.16, y=150, size=56)

    open_p = ease_out((t - (S2_START + 0.10)) / 0.40)
    menu_alpha = smooth(open_p)
    keys = [
        (S2_START + 0.15, (1430, 890)),
        (CLICK_SPLIT - 0.22, (MENU_CLICK_X, menu_row_y("split"))),
        (CLICK_SPLIT + 0.16, (MENU_CLICK_X, menu_row_y("split"))),
        (CLICK_TWIN - 0.22, (MENU_CLICK_X, menu_row_y("twin"))),
        (CLICK_TWIN + 0.16, (MENU_CLICK_X, menu_row_y("twin"))),
        (CLICK_DOUBLE - 0.22, (MENU_CLICK_X, menu_row_y("double"))),
        (CLICK_DOUBLE + 0.22, (MENU_CLICK_X, menu_row_y("double"))),
        (beat(9.65), (1420, 890)),
    ]
    pos = keyframe(t, keys)
    cursor_a = smooth((t - (S2_START + 0.15)) / 0.22) * (1 - smooth((t - beat(9.65)) / 0.22))
    hover = None
    if cursor_a > 0.25:
        for key in MENU_ROW_KEYS[3:]:
            if abs(pos[1] - menu_row_y(key)) < 19:
                hover = key
                break
    c.save()
    c.translate(0, (1 - open_p) * 18)
    draw_appearance_menu(c, style, menu_alpha, hover)
    c.restore()

    pressed = max(pulse(t, CLICK_SPLIT, 0.03, 0.14),
                  pulse(t, CLICK_TWIN, 0.03, 0.14),
                  pulse(t, CLICK_DOUBLE, 0.03, 0.14))
    draw_cursor(c, pos[0], pos[1], cursor_a, pressed)
    for ct, key in ((CLICK_SPLIT, "split"), (CLICK_TWIN, "twin"),
                    (CLICK_DOUBLE, "double")):
        rp = (t - ct) / 0.42
        if 0.0 <= rp < 1.0:
            rr = 12 + 28 * ease_out(rp)
            c.drawCircle(MENU_CLICK_X - 4, menu_row_y(key), rr,
                         make_paint(col(THEME["primary"], 0.7 * (1 - rp)),
                                    sk.Paint.kStroke_Style, 2.4))


def draw_shot3(c: sk.Canvas, t: float) -> None:
    draw_caption(c, "Ou só um limite.", t, S2_END + 0.05, S3_END - 0.14,
                 y=218, size=62)
    pct_five = PROVIDERS["claude"]["five"]
    pct_week = PROVIDERS["claude"]["weekly"]
    cards = [("ring_5h", pct_five, "Anel · só 5h"),
             ("ring_weekly", pct_week, "Anel · só 7d"),
             ("classic", pct_week, "Clássico (como hoje)")]
    centers = (332, 960, 1588)
    for i, (kind, pct, label) in enumerate(cards):
        t0 = S2_END + 0.10 + i * 0.11
        a = smooth((t - t0) / 0.26)
        p = ease_out((t - t0) / 0.55)
        cx = centers[i]
        cy = 560
        if kind == "classic":
            draw_classic_chip(c, cx, cy, "claude", pct, p, a)
        else:
            ring_size = 210
            ring_cx = cx - 78
            draw_rings(c, ring_cx, cy, ring_size, kind, [(pct, 1.0)],
                       progress=p, icon_provider="claude", alpha=a)
            tx = cx + 42
            short = "5h" if kind == "ring_5h" else "7d"
            draw_text(c, short, FONT_MED, 22, tx, cy - 28, THEME["secondary"], a,
                      align=0.0)
            draw_text(c, f"{round(pct * p)}%", FONT_SEMI, 54, tx, cy + 22,
                      state_color(pct), a, align=0.0)
        a_label = smooth((t - t0 - 0.08) / 0.3)
        draw_text(c, label, FONT_MED, 23, cx, 748, THEME["secondary"], a_label)


def draw_shot4(c: sk.Canvas, t: float) -> None:
    keys = ["claude", "codex", "antigravity", "opencode"]
    hide_t = beat(15.35)
    pct = 1.0 - smooth((t - hide_t) / 0.36)
    rise = (1.0 - ease_out((t - beat(14) - 0.02) / 0.45)) * 22.0

    def progress(tt, i):
        return ease_out((tt - (beat(14) + 0.12 + i * 0.07)) / 0.6)

    draw_ring_pill(c, 960, 558 + rise, None, "double", keys,
                   progress=progress, glow=0.85, percentages=pct, t=t)
    draw_caption(c, "Vale para todos os provedores.", t, beat(14) + 0.05,
                 S4_END - 0.12, y=238, size=62)
    a_old = (smooth((t - beat(14) - 0.55) / 0.35)
             * (1 - smooth((t - hide_t + 0.05) / 0.22)))
    draw_text(c, "5h em cima  ·  7d embaixo  ·  o ícone de cada IA dentro da argola",
              FONT_REG, 25, 960, 715, THEME["secondary"], a_old)
    a_new = (smooth((t - hide_t - 0.15) / 0.32)
             * (1 - smooth((t - S4_END + 0.15) / 0.25)))
    draw_text(c, "Ou esconda as porcentagens: ficam só as argolas e os ícones.",
              FONT_REG, 25, 960, 715, THEME["secondary"], a_new)


def draw_shot5(c: sk.Canvas, t: float) -> None:
    t0 = S4_END + 0.06
    end = DURATION
    fade_out = 1 - smooth((t - beat(19.35)) / max(0.1, end - beat(19.35)))
    if fade_out <= 0.002:
        return
    mark_p = ease_out((t - t0) / 0.55)
    word_p = ease_out((t - t0 - 0.2) / 0.55)
    tag_p = ease_out((t - t0 - 0.62) / 0.55)
    meta_p = ease_out((t - t0 - 0.92) / 0.55)

    glow_p = pulse(t, t0 + 0.1, attack=0.12, decay=1.4)
    if glow_p > 0:
        sh = sk.GradientShader.MakeRadial(
            sk.Point(960, 480), 430 + 120 * (1 - glow_p),
            [col(THEME["primary"], 0.14 * glow_p), col(THEME["primary"], 0.0)])
        c.drawPaint(sk.Paint(Shader=sh))

    word_size = 150
    mark_sz = 178
    gap = 28
    full_path, ia_path, bounds = lockup_paths(word_size)
    ink_w = bounds.width()
    total_w = mark_sz + gap + ink_w
    start_x = 960 - total_w / 2
    center_y = 486
    if mark_p > 0.002:
        scale = 0.86 + 0.14 * mark_p
        draw_vigia_mark(c, start_x + mark_sz / 2, center_y,
                        mark_sz * scale, mark_p * fade_out)
    if word_p > 0.002:
        wy = center_y + (1 - word_p) * 22
        wx = start_x + mark_sz + gap - bounds.left()
        tx = wx
        ty = wy - (bounds.top() + bounds.bottom()) / 2
        alpha = word_p * fade_out
        paint = sk.Paint(AntiAlias=True, Color=col(THEME["text"]))
        paint.setAlpha(max(0, min(255, int(round(255 * clamp01(alpha))))))
        c.save()
        c.translate(tx, ty)
        c.drawPath(full_path, paint)
        accent = sk.Paint(AntiAlias=True, Color=col(THEME["primary"]))
        accent.setAlpha(max(0, min(255, int(round(255 * clamp01(alpha))))))
        c.drawPath(ia_path, accent)
        c.restore()
    if tag_p > 0.002:
        ty = 642 + (1 - tag_p) * 14
        draw_text(c, "Todas as suas cotas de IA. Numa pílula.", FONT_REG, 46,
                  960, ty, THEME["text"], tag_p * fade_out, align=0.5)
    if meta_p > 0.002:
        my = 718 + (1 - meta_p) * 10
        draw_text(c, "2.5.12  ·  Linux e Windows  ·  github.com/stefanoferrao/vigia",
                  FONT_REG, 25, 960, my, THEME["secondary"], meta_p * fade_out,
                  align=0.5)


def scene(t: float) -> np.ndarray:
    t = max(0.0, min(DURATION, t))
    surf = sk.Surface(W, H)
    c = surf.getCanvas()
    draw_background(c, t, glow=1.0)
    if t < S2_START:
        draw_shot1(c, t)
    elif t < S2_END:
        draw_shot2(c, t)
    elif t < S3_END:
        draw_shot3(c, t)
    elif t < S4_END:
        draw_shot4(c, t)
    else:
        draw_shot5(c, t)
    if t < 0.10:
        c.drawRect(sk.Rect.MakeXYWH(0, 0, W, H),
                   sk.Paint(Color=sk.Color(0, 0, 0, int(255 * (1 - t / 0.10)))))
    return surf.makeImageSnapshot().toarray()[:, :, [2, 1, 0]].copy()


# --------------------------------------------------------------------------- render

def render_stills(times: list[str], outdir: Path) -> None:
    outdir.mkdir(parents=True, exist_ok=True)
    for raw in times:
        t = float(raw)
        frame = scene(t)
        img = sk.Image.fromarray(np.dstack([frame, np.full((H, W, 1), 255, np.uint8)]))
        path = outdir / f"still_{t:06.2f}.png"
        img.save(str(path), sk.kPNG)
        print(path)


def pipe_frames(start: int, stop: int, out_mp4: Path, ffmpeg: str, crf: int = 17) -> None:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-video_size", f"{W}x{H}",
        "-framerate", str(FPS), "-i", "pipe:0", "-an",
        "-vf", "scale=in_range=full:out_color_matrix=bt709:out_range=tv,"
               "format=yuv420p,setsar=1,setparams=range=tv:color_primaries=bt709:"
               "color_trc=bt709:colorspace=bt709",
        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709",
        "-color_trc", "bt709", "-c:v", "libx264", "-preset", "slow",
        "-threads", "0", "-crf", str(crf), "-movflags", "+faststart", str(out_mp4),
    ]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i in range(start, stop):
            frame = scene(i / FPS)
            p.stdin.write(frame.tobytes())
            if (i - start) % 120 == 0:
                print(f"frame {i}/{stop}", flush=True)
    finally:
        p.stdin.close()
        rc = p.wait()
    if rc:
        raise SystemExit(f"ffmpeg picture encode failed rc={rc}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stills", nargs="*", help="render stills at these times (s)")
    ap.add_argument("--outdir", default=str(HERE / "preview"))
    ap.add_argument("--frames", nargs=2, type=int, default=None,
                    help="render frame range to mp4")
    ap.add_argument("--out", default=str(HERE / "picture.mp4"))
    ap.add_argument("--ffmpeg", default=os.environ.get("FFMPEG", "ffmpeg"))
    ap.add_argument("--crf", type=int, default=17)
    args = ap.parse_args()
    if args.stills is not None:
        render_stills(args.stills, Path(args.outdir))
        return
    if args.frames:
        pipe_frames(args.frames[0], args.frames[1], Path(args.out), args.ffmpeg, args.crf)
        return
    pipe_frames(0, FRAMES, Path(args.out), args.ffmpeg, args.crf)


if __name__ == "__main__":
    main()
