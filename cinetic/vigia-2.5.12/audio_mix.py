#!/usr/bin/env python3
"""Score + sound design for the VigIA 2.5.12 update film.

Music: "Lore" by Nihilore (CC BY 4.0), excerpted from 30.04 s.
SFX: original synthesis, aligned to picture events at 70 BPM.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
SR = 48000
FPS = 60
FRAMES = 1029
DUR = FRAMES / FPS
BPM = 70.0
FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
MUSIC = Path(os.environ.get("VIGIA_FILM_AUDIO", HERE / "audio" / "lore.mp3"))
MUSIC_START = 30.04


def beat(b: float) -> float:
    return b * 60.0 / BPM


def decode_music() -> np.ndarray:
    raw = subprocess.check_output(
        [FFMPEG, "-v", "error", "-ss", f"{MUSIC_START:.6f}", "-t", f"{DUR:.6f}",
         "-i", str(MUSIC), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"])
    x = np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).copy()
    n = int(round(DUR * SR))
    if len(x) < n:
        x = np.vstack([x, np.zeros((n - len(x), 2), np.float32)])
    return x[:n]


def fade(x: np.ndarray, attack: float, release: float) -> np.ndarray:
    n = len(x)
    env = np.ones(n, np.float32)
    a = int(attack * SR)
    r = int(release * SR)
    if a > 0:
        env[:a] = 0.5 - 0.5 * np.cos(np.linspace(0, math.pi, a))
    if r > 0:
        env[-r:] *= 0.5 + 0.5 * np.cos(np.linspace(0, math.pi, r))
    return x * env[:, None]


def peaknorm(sig: np.ndarray, peak: float) -> np.ndarray:
    m = float(np.max(np.abs(sig))) or 1.0
    return (sig / m) * peak


def add(buf: np.ndarray, sig: np.ndarray, t0: float, pan: float = 0.0) -> None:
    i0 = int(round(t0 * SR))
    if sig.ndim == 1:
        ang = (pan + 1.0) * math.pi / 4.0
        stereo = np.stack([sig * math.cos(ang), sig * math.sin(ang)], axis=1)
    else:
        stereo = sig
    if i0 < 0:
        stereo = stereo[-i0:]
        i0 = 0
    n = min(len(stereo), len(buf) - i0)
    if n > 0:
        buf[i0:i0 + n] += stereo[:n].astype(np.float32)


def pop(f0: float, f1: float, dur: float, peak: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = f0 * (f1 / f0) ** (t / dur)
    phase = 2 * np.pi * np.cumsum(f) / SR
    env = np.clip(t / 0.005, 0, 1) * np.exp(-t / (dur * 0.32))
    return peaknorm(np.sin(phase) * env, peak)


def tick(freq: float, dur: float, peak: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    env = np.clip(t / 0.001, 0, 1) * np.exp(-t / (dur * 0.26))
    noise = np.random.default_rng(int(freq)).standard_normal(n) * np.exp(-t / 0.0025)
    sig = np.sin(2 * np.pi * freq * t) + 0.25 * noise
    return peaknorm(sig * env, peak)


def bell(freq: float, dur: float, peak: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    env = np.clip(t / 0.004, 0, 1) * np.exp(-t / (dur * 0.3))
    sig = (0.62 * np.sin(2 * np.pi * freq * t) +
           0.26 * np.sin(2 * np.pi * freq * 2.01 * t) +
           0.12 * np.sin(2 * np.pi * freq * 3.03 * t))
    return peaknorm(sig * env, peak)


def click(peak: float) -> np.ndarray:
    n = int(0.06 * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(11)
    noise = rng.standard_normal(n)
    transient = noise * np.exp(-t / 0.0025) * 0.8
    body = np.sin(2 * np.pi * 1400 * t) * np.exp(-t / 0.012)
    low = np.sin(2 * np.pi * 230 * t) * np.exp(-t / 0.022) * 0.45
    return peaknorm(transient + body + low, peak)


def whoosh(dur: float, f0: float, f1: float, peak: float, seed: int = 1) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal(n)

    def bp(x, fc):
        w0 = 2 * math.pi * fc / SR
        q = 1.15
        alpha = math.sin(w0) / (2 * q)
        b0, b1, b2 = alpha, 0.0, -alpha
        a0, a1, a2 = 1 + alpha, -2 * math.cos(w0), 1 - alpha
        return signal.lfilter([b0 / a0, b1 / a0, b2 / a0], [1, a1 / a0, a2 / a0], x)

    x1, x2 = bp(noise, f0), bp(noise, f1)
    u = t / dur
    env = np.sin(np.pi * np.clip(u, 0, 1)) ** 1.6
    sig = (x1 * (1 - u) + x2 * u) * env
    return peaknorm(sig, peak)


def thump(dur: float, peak: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = 78 * (44 / 78) ** (t / dur)
    phase = 2 * np.pi * np.cumsum(f) / SR
    env = np.clip(t / 0.008, 0, 1) * np.exp(-t / (dur * 0.32))
    return peaknorm(np.sin(phase) * env, peak)


def build() -> Path:
    music = decode_music()
    music = fade(music, 0.12, 2.1)
    rms = float(np.sqrt(np.mean(music ** 2)))
    music *= 0.125 / max(rms, 1e-6)
    bus = music.astype(np.float32)

    # --- shot 1: hero ring sweep ---------------------------------------------
    add(bus, whoosh(0.40, 500, 1600, 0.045, 21), 0.08)
    add(bus, pop(320, 540, 0.16, 0.075), 0.14, pan=-0.06)
    for i in range(5):
        add(bus, tick(1500 + i * 160, 0.022, 0.014), 0.20 + i * 0.105)
    add(bus, bell(880, 0.55, 0.05), 1.16)
    add(bus, bell(1320, 0.4, 0.028), 1.19)

    # --- shot 2: appearance menu + three styles --------------------------------
    b5 = beat(5)
    add(bus, whoosh(0.32, 650, 1500, 0.045, 22), b5 + 0.10)
    add(bus, tick(920, 0.04, 0.022), b5 + 0.44)
    for i, ct in enumerate((beat(6.2), beat(7.55), beat(8.85))):
        add(bus, tick(1150 + i * 90, 0.03, 0.014), ct - 0.22)
        add(bus, click(0.08), ct)
        add(bus, pop(300 + i * 40, 520 + i * 50, 0.16, 0.06), ct + 0.02, pan=0.05)
        add(bus, whoosh(0.28, 900, 1500, 0.028, 23 + i), ct + 0.03)
    add(bus, bell(740, 0.42, 0.024), beat(8.85) + 0.40)

    # --- shot 3: single-limit triptych ----------------------------------------
    b10 = beat(10)
    add(bus, whoosh(0.30, 600, 1400, 0.035, 27), b10 + 0.05)
    for i in range(3):
        t0 = b10 + 0.10 + i * 0.11
        add(bus, pop(360 + i * 80, 620 + i * 90, 0.14, 0.048), t0, pan=(i - 1) * 0.35)
        add(bus, tick(1300 + i * 150, 0.025, 0.012), t0 + 0.08)
    add(bus, bell(660, 0.5, 0.026), b10 + 0.65)

    # --- shot 4: all providers + hide percentages -----------------------------
    b14 = beat(14)
    add(bus, whoosh(0.42, 520, 1500, 0.045, 31), b14 + 0.04)
    for i in range(4):
        add(bus, tick(1050 + i * 150, 0.024, 0.012), b14 + 0.16 + i * 0.07)
    add(bus, pop(400, 640, 0.14, 0.045), b14 + 0.10)
    hide_t = beat(15.35)
    add(bus, whoosh(0.30, 1300, 520, 0.04, 32), hide_t - 0.03)
    add(bus, pop(520, 320, 0.16, 0.055), hide_t + 0.08)
    add(bus, tick(1200, 0.03, 0.012), hide_t + 0.30)

    # --- shot 5: lockup --------------------------------------------------------
    t0 = beat(17.5) + 0.06
    add(bus, whoosh(0.48, 340, 900, 0.035, 33), t0 - 0.04)
    add(bus, thump(0.75, 0.10), t0)
    add(bus, bell(523.25, 0.9, 0.03), t0 + 0.08)
    add(bus, bell(783.99, 0.8, 0.022), t0 + 0.24)
    add(bus, tick(900, 0.04, 0.013), t0 + 0.95)

    peak = float(np.max(np.abs(bus)))
    if peak > 0.94:
        bus *= 0.94 / peak
    out = HERE / "mix.wav"
    pcm = np.clip(bus, -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype(np.int16)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm16.tobytes())
    print(f"mix: {out} ({len(pcm)/SR:.3f}s, peak {peak:.3f}, rms {np.sqrt(np.mean(bus**2)):.4f})")
    return out


def mux(picture: Path, mix: Path, out: Path) -> None:
    r = subprocess.run(
        [FFMPEG, "-hide_banner", "-i", str(mix), "-af",
         "loudnorm=I=-15:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True)
    m = re.search(r"\{[^{}]+\}", r.stderr, re.S)
    stats = json.loads(m.group(0))
    filt = ("loudnorm=I=-15:TP=-1.5:LRA=11:"
            f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
            f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}:linear=true")
    subprocess.run(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
         "-i", str(picture), "-i", str(mix), "-map", "0:v:0", "-map", "1:a:0",
         "-c:v", "copy", "-af", filt, "-ar", str(SR), "-c:a", "aac", "-b:a", "320k",
         "-movflags", "+faststart", str(out)], check=True)
    print("muxed", out, "measured", stats["input_i"], "LUFS -> -15")


if __name__ == "__main__":
    mix = build()
    if len(sys.argv) > 1:
        mux(Path(sys.argv[1]), mix, Path(sys.argv[2]))
