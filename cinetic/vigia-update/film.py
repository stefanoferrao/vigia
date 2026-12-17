#!/usr/bin/env python3
"""VigIA 2.5.7 update film — Cinetic Studio treatment.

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
import tempfile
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
BPM = 95.0
BEATS = 34
DURATION = BEATS * 60.0 / BPM
FRAMES = round(DURATION * FPS)

REPO = next((p for p in (HERE, *HERE.parents) if (p / "icons").is_dir()),
            Path.home() / "github.com" / "stefanoferrao" / "vigia")
ICON_DIR = REPO / "icons"
ASSET_DIR = REPO / "assets"

FONT_DIR = HERE / "fonts"
if not FONT_DIR.is_dir():
    FONT_DIR = Path("/tmp/opencode/vigia-film/fonts")
FONT_REG = str(FONT_DIR / "Inter-Regular.ttf")
FONT_MED = str(FONT_DIR / "Inter-Medium.ttf")
FONT_SEMI = str(FONT_DIR / "Inter-SemiBold.ttf")
FONT_BOLD = str(FONT_DIR / "Inter-Bold.ttf")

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
    "claude": {"name": "Claude", "icon": "claude.svg", "tint": "#d97757", "value": 57},
    "codex": {"name": "Codex", "icon": "openai.svg", "tint": "#e6e6ec", "value": 83},
    "copilot": {"name": "GitHub Copilot", "icon": "copilot.svg", "tint": "#e6e6ec", "value": 0},
    "antigravity": {"name": "Antigravity", "icon": "antigravity.svg", "tint": "#4285f4", "value": 92},
    "opencode": {"name": "OpenCode Go", "icon": "opencode.svg", "tint": "#e6e6ec", "value": 16},
}
ORDER = ["claude", "codex", "copilot", "antigravity", "opencode"]

# Pill geometry (film scale of the real pill)
PILL_H = 136
PILL_ICON = 44
PILL_VAL = 40
PILL_SEG = 152
PILL_GAP = 34
PILL_PAD = 54
PILL_BAR_W = 84
PILL_BAR_Y = 26
SYSTEM_W = 248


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


def ease_in(x: float) -> float:
    x = clamp01(x)
    return x ** 3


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


def draw_icon(c: sk.Canvas, provider: str, x: float, y: float, size: float,
              alpha: float = 1.0) -> None:
    cfg = PROVIDERS[provider]
    img = svg_image(cfg["icon"], cfg["tint"])
    paint = sk.Paint(AntiAlias=True)
    if alpha < 1.0:
        paint.setAlpha(max(0, min(255, int(round(255 * clamp01(alpha))))))
    c.drawImageRect(img, sk.Rect.MakeXYWH(x, y, size, size),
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
    # soft halo so the dark pill reads on the dark stage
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
    # deep radial stage
    sh = sk.GradientShader.MakeRadial(
        sk.Point(960, 600), 1120,
        [col("#1d2038"), col("#10111b"), col("#08080c")],
        [0.0, 0.52, 1.0])
    c.drawPaint(sk.Paint(Shader=sh))
    # breathing accent bloom behind the stage
    breath = 0.88 + 0.12 * math.sin(t * 0.9 - 0.4)
    sh2 = sk.GradientShader.MakeRadial(
        sk.Point(960, 620), 620,
        [col(THEME["primary"], 0.10 * glow * breath),
         col(THEME["primary"], 0.035 * glow * breath),
         col(THEME["primary"], 0.0)],
        [0.0, 0.55, 1.0])
    c.drawPaint(sk.Paint(Shader=sh2))
    # vignette
    sh3 = sk.GradientShader.MakeRadial(
        sk.Point(960, 540), 1080,
        [sk.Color(0, 0, 0, 0), sk.Color(0, 0, 0, 70), sk.Color(0, 0, 0, 185)],
        [0.0, 0.62, 1.0])
    c.drawPaint(sk.Paint(Shader=sh3))
    # fine grain
    grain = noise_image()
    c.drawImageRect(grain, sk.Rect.MakeXYWH(0, 0, W, H),
                    sk.SamplingOptions(sk.FilterMode.kLinear), sk.Paint())


# --------------------------------------------------------------------------- pill

def pill_layout(presences: dict, system_present: float = 0.0):
    content_w = 0.0
    slots = []
    for key in ORDER:
        p = clamp01(presences.get(key, 0.0))
        if p <= 0.0005:
            continue
        if slots:
            content_w += PILL_GAP * p
        slots.append({"key": key, "x": content_w, "w": PILL_SEG * p, "p": p})
        content_w += PILL_SEG * p
    system = None
    sp = clamp01(system_present)
    if sp > 0.0005:
        gap1 = 42 * sp
        divider_x = content_w + gap1
        items_x = divider_x + 1 * sp + 36 * sp
        content_w = items_x + SYSTEM_W * sp
        system = {"divider_x": divider_x, "items_x": items_x, "p": sp}
    return content_w, slots, system


def draw_pill_box(c: sk.Canvas, cx: float, cy: float, w: float, h: float,
                  alpha: float = 1.0, radius: float | None = None,
                  fill: str = THEME["surface"], border: str = THEME["border"],
                  glow: float = 1.0, shadow: float = 32.0) -> tuple:
    """Draw a rounded pill/panel; returns its RRect in local coords."""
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


def draw_pill(c: sk.Canvas, cx: float, cy: float, presences: dict,
              fracs: dict | None = None, alpha: float = 1.0,
              system_present: float = 0.0, h: float = PILL_H,
              w_override: float | None = None, glow: float = 1.0,
              shadow: float = 32.0) -> dict:
    fracs = fracs or {}
    content_w, slots, system = pill_layout(presences, system_present)
    width = content_w + 2 * PILL_PAD if w_override is None else w_override
    rr = draw_pill_box(c, cx, cy, width, h, alpha=alpha, radius=h / 2,
                       glow=glow, shadow=shadow)
    info = {"width": width, "cx": cx, "cy": cy, "slots": []}
    content_alpha = alpha * smooth(clamp01((h - 26.0) / 62.0))
    if content_alpha <= 0.002:
        return info
    left0 = cx - width / 2 + PILL_PAD
    c.save()
    clip = sk.RRect.MakeRectXY(
        sk.Rect.MakeXYWH(cx - width / 2 + 1, cy - h / 2 + 1,
                         max(0.0, width - 2), max(0.0, h - 2)),
        max(0.0, (h - 2) / 2), max(0.0, (h - 2) / 2))
    c.clipRRect(clip, True)
    for slot in slots:
        key = slot["key"]
        p = slot["p"]
        sp = clamp01(p)
        cfg = PROVIDERS[key]
        sx = left0 + slot["x"]
        slot_abs = {"key": key, "x": sx, "w": slot["w"], "p": p,
                    "center": sx + PILL_SEG / 2}
        info["slots"].append(slot_abs)
        item_alpha = content_alpha * smooth(clamp01(p * 1.45))
        if item_alpha <= 0.002:
            continue
        # clip the unfolding segment
        if slot["w"] < PILL_SEG - 0.5:
            c.save()
            c.clipRect(sk.Rect.MakeXYWH(sx, cy - h, max(0.0, slot["w"]) + 1, 2 * h))
        slide = (1.0 - sp) * 24.0
        ix = sx + slide
        iy = cy - PILL_ICON / 2 - 5
        draw_icon(c, key, ix, iy, PILL_ICON, item_alpha)
        value = round(cfg["value"] * clamp01(fracs.get(key, 1.0)))
        value = max(0, min(100, value))
        color = state_color(value)
        vx = ix + PILL_ICON + 14
        draw_text(c, f"{value}%", FONT_SEMI, PILL_VAL, vx, cy - 7, color,
                  item_alpha, align=0.0)
        # usage bar under the value, like the real pill
        by = cy + PILL_BAR_Y
        track = sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(vx, by, PILL_BAR_W, 4), 2, 2)
        c.drawRRect(track, sk.Paint(AntiAlias=True, Color=col(THEME["border"], item_alpha)))
        fill_w = PILL_BAR_W * value / 100.0
        if fill_w > 0.8:
            fill = sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(vx, by, fill_w, 4), 2, 2)
            c.drawRRect(fill, sk.Paint(AntiAlias=True, Color=col(color, item_alpha)))
        if slot["w"] < PILL_SEG - 0.5:
            c.restore()

    if system is not None:
        sp = system["p"]
        sys_alpha = content_alpha * smooth(clamp01((sp - 0.15) / 0.6))
        if sys_alpha > 0.002:
            dx = left0 + system["divider_x"]
            c.drawRect(sk.Rect.MakeXYWH(dx, cy - 38, 1, 76),
                       sk.Paint(AntiAlias=True, Color=col(THEME["divider"], sys_alpha)))
            items_x = left0 + system["items_x"]
            for i, (label, value, percent) in enumerate(
                    (("CPU", "8%", 8), ("RAM", "46%", 46))):
                x0 = items_x + i * 128
                draw_text(c, label, FONT_REG, 23, x0, cy - 8, THEME["secondary"],
                          sys_alpha, align=0.0)
                draw_text(c, value, FONT_SEMI, 34, x0 + 54, cy - 8, THEME["ok"],
                          sys_alpha, align=0.0)
                by = cy + PILL_BAR_Y
                track = sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(x0 + 54, by, 62, 4), 2, 2)
                c.drawRRect(track, sk.Paint(AntiAlias=True,
                                            Color=col(THEME["border"], sys_alpha)))
                if percent > 0:
                    fill = sk.RRect.MakeRectXY(
                        sk.Rect.MakeXYWH(x0 + 54, by, 62 * percent / 100.0, 4), 2, 2)
                    c.drawRRect(fill, sk.Paint(AntiAlias=True,
                                               Color=col(THEME["ok"], sys_alpha)))
    c.restore()
    return info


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


# --------------------------------------------------------------------------- menus

def draw_menu_panel(c: sk.Canvas, x: float, y: float, w: float, h: float,
                    alpha: float = 1.0) -> None:
    if alpha <= 0.002:
        return
    draw_pill_box(c, x + w / 2, y + h / 2, w, h, alpha=alpha, radius=16,
                  fill=THEME["menu"], border=THEME["menu_border"],
                  glow=0.0, shadow=28)


def draw_checkbox(c: sk.Canvas, x: float, y: float, size: float, checked: float,
                  alpha: float = 1.0, scale: float = 1.0) -> None:
    if alpha <= 0.002:
        return
    s = size * scale
    cx, cy = x + size / 2, y + size / 2
    rect = sk.Rect.MakeXYWH(cx - s / 2, cy - s / 2, s, s)
    rr = sk.RRect.MakeRectXY(rect, 6 * scale, 6 * scale)
    fill_a = clamp01(checked)
    if fill_a > 0.01:
        c.drawRRect(rr, sk.Paint(AntiAlias=True,
                                  Color=col(THEME["primary"], alpha * fill_a)))
    border_color = THEME["primary"] if fill_a > 0.05 else "#666a78"
    c.drawRRect(rr, make_paint(col(border_color, alpha), sk.Paint.kStroke_Style,
                               2.0 * scale))
    # check stroke
    cp = 0.45 + 0.55 * fill_a
    if fill_a > 0.01:
        path = sk.Path()
        path.moveTo(cx - s * 0.23, cy + s * 0.02)
        path.lineTo(cx - s * 0.05, cy + s * 0.20)
        path.lineTo(cx + s * 0.25, cy - s * 0.20)
        paint = make_paint(col("#10111a", alpha * fill_a), sk.Paint.kStroke_Style,
                           3.2 * scale)
        paint.setStrokeCap(sk.Paint.kRound_Cap)
        paint.setStrokeJoin(sk.Paint.kRound_Join)
        c.drawPath(path, paint)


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


# --------------------------------------------------------------------------- shots

def draw_shot1(c: sk.Canvas, t: float) -> None:
    b1, b2 = beat(1), beat(2)
    pres = {k: 1.0 for k in ("claude", "codex", "opencode")}
    enter_cp = ease_out((t - b1) / 0.48)
    enter_ag = ease_out((t - b2) / 0.44)
    pres["copilot"] = enter_cp
    pres["antigravity"] = enter_ag
    a_start = b2 + 0.12
    a_done = a_start + 0.56
    fracs = {"antigravity": ease_out((t - a_start) / 0.56)}
    cy = 648 + math.sin(t * 1.2) * 2.5
    info = draw_pill(c, 960, cy, pres, fracs, glow=1.0)
    # completion ring on Antigravity
    slot = next((s for s in info["slots"] if s["key"] == "antigravity"), None)
    if slot:
        p = (t - a_done) / 0.62
        if 0.0 <= p < 1.0:
            grow = ease_out(p)
            w = 164 + 40 * grow
            h = PILL_H + 26 * grow
            rr = sk.RRect.MakeRectXY(
                sk.Rect.MakeXYWH(slot["center"] - w / 2, cy - h / 2, w, h),
                h / 2, h / 2)
            c.drawRRect(rr, make_paint(col(THEME["crit"], 0.55 * (1 - p)),
                                       sk.Paint.kStroke_Style, 2.0))
        # soft warm bloom behind slot while counting / after
        glow_a = ease_out(clamp01((t - b2) / 0.5)) * 0.15
        if glow_a > 0.002:
            gp = make_paint(col(THEME["crit"], glow_a), blur=38)
            c.save()
            c.translate(slot["center"], cy - 4)
            c.drawRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(-78, -64, 156, 128), 64, 64),
                        gp)
            c.restore()
    # micro labels under the newly discovered CLIs
    if slot:
        a_ag = smooth((t - b2 - 0.28) / 0.28) * (1 - smooth((t - beat(4.35)) / 0.35))
        draw_text(c, "Antigravity", FONT_REG, 22, slot["center"], cy + 94,
                  THEME["secondary"], a_ag)
    slot_cp = next((s for s in info["slots"] if s["key"] == "copilot"), None)
    if slot_cp:
        a_cp = smooth((t - b1 - 0.28) / 0.28) * (1 - smooth((t - b1 - 0.95) / 0.3))
        draw_text(c, "GitHub Copilot", FONT_REG, 22, slot_cp["center"], cy + 94,
                  THEME["secondary"], a_cp)
    draw_caption(c, "Todas as suas cotas de IA.", t, 8 / FPS, beat(5.25), y=300, size=72)


def draw_shot2(c: sk.Canvas, t: float) -> None:
    b6 = beat(6)
    b11 = beat(11)
    pres = {k: 1.0 for k in ORDER}
    cy = 478
    info = draw_pill(c, 960, cy, pres, {}, glow=0.8)
    # spotlight on Antigravity segment
    slot = next((s for s in info["slots"] if s["key"] == "antigravity"), None)
    if slot:
        hx = slot["x"] - 8
        hw = PILL_SEG + 16
        c.drawRRect(sk.RRect.MakeRectXY(
            sk.Rect.MakeXYWH(hx, cy - PILL_H / 2 - 2, hw, PILL_H + 4),
            PILL_H / 2 + 2, PILL_H / 2 + 2),
            make_paint(col(THEME["crit"], 0.55), sk.Paint.kStroke_Style, 1.6))
    draw_caption(c, "Até a cota do Antigravity.", t, b6 + 0.12, beat(10.3), y=242, size=72)

    open_p = ease_out((t - b6 - 0.18) / 0.42) * (1 - ease_in_out((t - beat(10.55)) / 0.38))
    if open_p <= 0.002:
        return
    w, h = 884, 336
    left, top = (W - w) / 2, 600
    c.save()
    c.clipRect(sk.Rect.MakeXYWH(left, top, w, h * open_p))
    draw_pill_box(c, W / 2, top + h / 2, w, h, alpha=1.0, radius=24,
                  fill="#1b1c22", border=THEME["menu_border"], glow=0.0, shadow=30)
    header_a = smooth((t - b6 - 0.42) / 0.28)
    icon = svg_image(PROVIDERS["antigravity"]["icon"], PROVIDERS["antigravity"]["tint"])
    c.drawImageRect(icon, sk.Rect.MakeXYWH(left + 34, top + 30, 42, 42),
                    sk.SamplingOptions(sk.FilterMode.kLinear),
                    sk.Paint(AntiAlias=True, Color=sk.Color(255, 255, 255,
                                                            int(255 * header_a))))
    draw_text(c, "Antigravity", FONT_SEMI, 31, left + 90, top + 51,
              THEME["text"], header_a, align=0.0)
    # source chip on the right
    chip_text = "agy usage --json"
    chip_size = 21
    tw = text_width("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", chip_text, chip_size)
    chip_w = tw + 34
    chip_x = left + w - 34 - chip_w
    chip_y = top + 29
    c.drawRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(chip_x, chip_y, chip_w, 44), 12, 12),
                sk.Paint(AntiAlias=True, Color=col(THEME["chip"], header_a)))
    c.drawRRect(sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(chip_x, chip_y, chip_w, 44), 12, 12),
                make_paint(col(THEME["menu_border"], header_a), sk.Paint.kStroke_Style, 1.2))
    draw_text(c, chip_text, "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
              chip_size, chip_x + chip_w / 2, chip_y + 22, THEME["primary"],
              header_a, align=0.5)
    c.drawRect(sk.Rect.MakeXYWH(left + 28, top + 94, w - 56, 1),
               sk.Paint(AntiAlias=True, Color=col(THEME["menu_border"], header_a)))

    rows = [("Gemini weekly", 92), ("Gemini 5h", 0),
            ("Claude/GPT weekly", 0), ("Claude/GPT 5h", 0)]
    for i, (label, target) in enumerate(rows):
        r0 = b6 + 0.62 + i * 0.11
        ra = smooth((t - r0) / 0.24)
        if ra <= 0.002:
            continue
        ry = top + 132 + i * 50
        bp = ease_out((t - r0 - 0.04) / 0.5)
        value = round(target * bp)
        color = state_color(value) if target > 0 else THEME["ok"]
        draw_text(c, label, FONT_REG, 25, left + 36, ry - 7, THEME["text"], ra,
                  align=0.0)
        draw_text(c, f"{value}%", FONT_SEMI, 27, left + w - 36, ry - 7, color, ra,
                  align=1.0)
        by = ry + 14
        track = sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(left + 36, by, w - 72, 5), 2.5, 2.5)
        c.drawRRect(track, sk.Paint(AntiAlias=True,
                                     Color=col(THEME["border"], ra)))
        fw = (w - 72) * value / 100.0
        if fw > 0.8:
            fill = sk.RRect.MakeRectXY(sk.Rect.MakeXYWH(left + 36, by, fw, 5), 2.5, 2.5)
            c.drawRRect(fill, sk.Paint(AntiAlias=True, Color=col(color, ra)))
    # brief pulse on the 92% row once filled
    t_done = b6 + 0.62 + 0.04 + 0.5
    pp = (t - t_done) / 0.5
    if 0 <= pp < 1:
        glow = make_paint(col(THEME["crit"], 0.22 * (1 - pp)), blur=24)
        c.drawRRect(sk.RRect.MakeRectXY(
            sk.Rect.MakeXYWH(left + 24, top + 102, w - 48, 52), 14, 14), glow)
    c.restore()


def draw_shot3(c: sk.Canvas, t: float) -> None:
    b11 = beat(11)
    click_t = beat(14.8)
    uncheck_t = beat(14.86)
    collapse_t = beat(15.08)
    close_t = beat(17.55)

    # pill at the bottom
    pres = {k: 1.0 for k in ORDER}
    pres["copilot"] = 1.0 - ease_in_out((t - collapse_t) / 0.52)
    pill_info = draw_pill(c, 960, 856, pres, {}, glow=0.7, shadow=26)
    draw_caption(c, "Escolha o que vigiar.", t, b11 + 0.12, beat(18.35), y=212, size=70)

    main_p = ease_out((t - b11 - 0.22) / 0.38)
    close = ease_in_out((t - close_t) / 0.42)
    menu_alpha = main_p * (1 - close)
    if menu_alpha <= 0.002:
        draw_cursor_only(c, t, b11, click_t)
        return

    # geometry
    p1_w, p1_h, p1_l, p1_t = 520, 344, 450, 330
    p2_w, p2_h, p2_l, p2_t = 480, 292, 982, 404
    rows = ["Claude", "Codex", "GitHub Copilot", "Antigravity", "OpenCode Go"]
    row_centers = [p1_t + 88 + i * 50 for i in range(5)]
    toggle_y = p2_t + 78
    checkbox_x, checkbox_y, checkbox_s = p2_l + 24, toggle_y - 13, 26
    cop_row_y = row_centers[2]
    hover_cop = smooth((t - beat(12.55)) / 0.2)
    sub_p = ease_out((t - beat(13.0)) / 0.32)
    sub_alpha = sub_p * (1 - close)

    c.save()
    c.translate(0, (1 - main_p) * 18 + close * 12)
    # main "O que vigiar" menu
    draw_menu_panel(c, p1_l, p1_t, p1_w, p1_h, alpha=menu_alpha)
    draw_text(c, "O QUE VIGIAR", FONT_MED, 19, p1_l + 30, p1_t + 30,
              THEME["secondary"], menu_alpha, align=0.0, tracking=0.06)
    c.drawRect(sk.Rect.MakeXYWH(p1_l + 12, p1_t + 52, p1_w - 24, 1),
               sk.Paint(AntiAlias=True, Color=col(THEME["menu_border"], menu_alpha)))
    for i, label in enumerate(rows):
        ry = row_centers[i]
        if i == 2 and hover_cop > 0.002:
            c.drawRRect(sk.RRect.MakeRectXY(
                sk.Rect.MakeXYWH(p1_l + 10, ry - 23, p1_w - 20, 46), 8, 8),
                sk.Paint(AntiAlias=True,
                         Color=col(THEME["hover"], menu_alpha * hover_cop)))
        color = THEME["text"]
        if i == 2 and t > uncheck_t:
            dim = smooth((t - uncheck_t) / 0.25)
            # keep it legible while signaling the toggle
            draw_text(c, label, FONT_REG, 27, p1_l + 32, ry, THEME["secondary"],
                      menu_alpha, align=0.0)
        else:
            draw_text(c, label, FONT_REG, 27, p1_l + 32, ry, color,
                      menu_alpha, align=0.0)
        draw_text(c, "›", FONT_REG, 27, p1_l + p1_w - 34, ry - 1,
                  THEME["secondary"], menu_alpha, align=0.5)

    # provider submenu
    if sub_alpha > 0.002:
        c.save()
        c.translate(p2_l + p2_w / 2, 0)
        c.translate(-(p2_l + p2_w / 2), 22 * (1 - sub_p))
        draw_menu_panel(c, p2_l, p2_t, p2_w, p2_h, alpha=sub_alpha)
        draw_text(c, "GitHub Copilot", FONT_MED, 20, p2_l + 24, p2_t + 29,
                  THEME["secondary"], sub_alpha, align=0.0)
        checked = 1.0 - ease_in_out((t - uncheck_t) / 0.22)
        press_dip = 1.0 - 0.16 * math.sin(math.pi * clamp01((t - click_t) / 0.16))
        draw_checkbox(c, checkbox_x, checkbox_y, checkbox_s, checked, sub_alpha,
                      scale=press_dip)
        label_color = THEME["text"] if checked > 0.4 else THEME["secondary"]
        draw_text(c, "Vigiar este CLI", FONT_REG, 26, p2_l + 64, toggle_y,
                  label_color, sub_alpha, align=0.0)
        c.drawRect(sk.Rect.MakeXYWH(p2_l + 18, p2_t + 104, p2_w - 36, 1),
                   sk.Paint(AntiAlias=True, Color=col(THEME["menu_border"], sub_alpha)))
        metrics = [("Maior uso (automático)", True),
                   ("Chat — 0%", False),
                   ("Completions — 0%", False)]
        for j, (label, selected) in enumerate(metrics):
            my = p2_t + 136 + j * 42
            draw_radio(c, p2_l + 26, my - 9, 18, selected, sub_alpha)
            draw_text(c, label, FONT_REG, 24, p2_l + 58, my, THEME["text"],
                      sub_alpha, align=0.0)
        c.restore()
    c.restore()

    # click ripple on the checkbox
    rp = (t - click_t) / 0.42
    if 0 <= rp < 1:
        rr = 14 + 34 * ease_out(rp)
        c.drawCircle(checkbox_x + checkbox_s / 2, checkbox_y + checkbox_s / 2, rr,
                     make_paint(col(THEME["primary"], 0.75 * (1 - rp)),
                                sk.Paint.kStroke_Style, 2.0))
    draw_cursor_only(c, t, b11, click_t)


def draw_cursor_only(c: sk.Canvas, t: float, t0: float, click_t: float) -> None:
    p1_t = 330
    cop_y = p1_t + 88 + 2 * 50
    p2_l, p2_t = 982, 404
    cb_x, cb_y = p2_l + 24 + 13, p2_t + 78
    keys = [
        (beat(11.45), (1260, 760)),
        (beat(12.55), (812, cop_y + 4)),
        (beat(13.6), (812, cop_y + 4)),
        (beat(14.35), (cb_x + 3, cb_y + 2)),
        (beat(16.25), (cb_x + 3, cb_y + 2)),
        (beat(17.35), (1290, 770)),
    ]
    pos = keyframe(t, keys)
    alpha = smooth((t - beat(11.45)) / 0.25) * (1 - smooth((t - beat(17.35)) / 0.25))
    pressed = pulse(t, click_t, attack=0.03, decay=0.14)
    draw_cursor(c, pos[0], pos[1], alpha, pressed)


def draw_shot4(c: sk.Canvas, t: float) -> None:
    b19, b26 = beat(19), beat(26)
    dock_start, dock_end = beat(19.25), beat(19.95)
    hover_start, hover_end = beat(20.95), beat(21.45)
    collapse_start, collapse_end = beat(24.65), beat(25.15)
    dock = clamp01(ease_in_out((t - dock_start) / (dock_end - dock_start)))
    expand = ease_out_back((t - hover_start) / (hover_end - hover_start), 1.05)
    collapse_back = ease_in_out((t - collapse_start) / (collapse_end - collapse_start))
    pres = {k: 1.0 for k in ("claude", "codex", "antigravity", "opencode")}
    if t < dock_start:
        cy = 640 + math.sin(t * 1.2) * 2
        draw_pill(c, 960, cy, pres, {}, glow=0.9)
    elif t < hover_start:
        w = lerp(810, 120, dock)
        h = lerp(PILL_H, 8, dock)
        cy = lerp(640, 56, dock)
        draw_top_edge(c, smooth((t - dock_start) / 0.35))
        bob = math.sin(t * 1.8) * 0.7 * dock
        draw_pill(c, 960, cy + bob, pres, {}, alpha=1.0, h=h, w_override=w,
                  glow=0.55 + 1.15 * dock, shadow=26 * (1 - dock) + 8 * dock)
    elif t < collapse_start:
        draw_top_edge(c, 1.0)
        p = min(1.0, expand)
        p_c = clamp01(p)
        w = lerp(120, 1137, p_c)
        h = lerp(8, PILL_H, p_c)
        if p > 1.0:
            h += (p - 1.0) * 20
            w += (p - 1.0) * 18
        top = 52
        cy = top + h / 2
        sys_p = smooth((h - 40) / 80)
        draw_pill(c, 960, cy, pres, {}, alpha=1.0, system_present=sys_p,
                  h=h, w_override=w, glow=0.85, shadow=26)
        cx, cyy = keyframe(t, [
            (beat(20.35), (1200, 160)),
            (beat(20.9), (998, 62)),
            (beat(21.55), (998, 62)),
            (beat(22.35), (1460, 230)),
            (beat(23.25), (1460, 230)),
        ])
        ca = smooth((t - beat(20.35)) / 0.22) * (1 - smooth((t - beat(23.05)) / 0.25))
        draw_cursor(c, cx, cyy, ca, 0.0)
    else:
        p = clamp01(collapse_back)
        w = lerp(1137, 120, p)
        h = lerp(PILL_H, 8, p)
        top = 52
        cy = top + h / 2
        sys_p = 1 - smooth(p * 1.4)
        fade = 1 - smooth((t - beat(25.15)) / 0.42)
        if fade > 0.002:
            draw_top_edge(c, fade)
            draw_pill(c, 960, cy, pres, {}, alpha=fade, system_present=sys_p,
                      h=h, w_override=w, glow=0.8 + 0.6 * p, shadow=18)
    draw_caption(c, "Na pílula. Ou na ilha.", t, b19 + 0.14, beat(24.35), y=285, size=70)


def draw_top_edge(c: sk.Canvas, alpha: float) -> None:
    if alpha <= 0.002:
        return
    # subtle screen-top horizon
    sh = sk.GradientShader.MakeLinear(
        [sk.Point(0, 44), sk.Point(W, 44)],
        [col(THEME["border"], 0.0), col(THEME["border"], 0.75 * alpha),
         col(THEME["border"], 0.0)],
        [0.0, 0.5, 1.0])
    c.drawRect(sk.Rect.MakeXYWH(0, 43, W, 1.5), sk.Paint(Shader=sh))


def draw_shot5(c: sk.Canvas, t: float) -> None:
    t0 = beat(26) + 0.10
    end = DURATION
    fade_out = 1 - smooth((t - beat(33.1)) / max(0.1, end - beat(33.1)))
    if fade_out <= 0.002:
        return
    mark_p = ease_out((t - t0) / 0.55)
    word_p = ease_out((t - t0 - 0.2) / 0.55)
    tag_p = ease_out((t - t0 - 0.65) / 0.55)
    meta_p = ease_out((t - t0 - 0.95) / 0.55)

    # ambient glow pulse on reveal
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
        draw_text(c, "2.5.7  ·  Linux e Windows  ·  github.com/stefanoferrao/vigia",
                  FONT_REG, 25, 960, my, THEME["secondary"], meta_p * fade_out,
                  align=0.5)


def scene(t: float) -> np.ndarray:
    t = max(0.0, min(DURATION, t))
    surf = sk.Surface(W, H)
    c = surf.getCanvas()
    draw_background(c, t, glow=1.0)
    if t < beat(6):
        draw_shot1(c, t)
    elif t < beat(11):
        draw_shot2(c, t)
    elif t < beat(19):
        draw_shot3(c, t)
    elif t < beat(26):
        draw_shot4(c, t)
    else:
        draw_shot5(c, t)
    # global fade in from the very first frame (short, keeps opening in action)
    if t < 0.10:
        c.drawRect(sk.Rect.MakeXYWH(0, 0, W, H),
                   sk.Paint(Color=sk.Color(0, 0, 0, int(255 * (1 - t / 0.10)))))
    # Skia's native N32 raster is BGRA; FFmpeg expects RGB24.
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
        pipe_frames(args.frames[0], args.frames[1], Path(args.out),
                    args.ffmpeg, args.crf)
        return
    pipe_frames(0, FRAMES, Path(args.out), args.ffmpeg, args.crf)


if __name__ == "__main__":
    main()
