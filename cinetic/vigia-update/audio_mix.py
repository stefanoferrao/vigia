#!/usr/bin/env python3
"""Score + sound design for the VigIA 2.5.7 update film.

Music: "Eunoia" by Nihilore (CC BY 4.0), excerpted from 10.113 s.
SFX: original synthesis, aligned to picture events at 95 BPM.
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
FRAMES = 1288
DUR = FRAMES / FPS
BPM = 95.0
FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
MUSIC = Path(os.environ.get("VIGIA_FILM_AUDIO", HERE / "audio" / "eunoia.mp3"))
MUSIC_START = 0.008 + 16 * 60.0 / BPM  # Eunoia beat zero + 16 beats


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
    music = fade(music, 0.12, 2.3)
    rms = float(np.sqrt(np.mean(music ** 2)))
    music *= 0.125 / max(rms, 1e-6)
    bus = music.astype(np.float32)

    # --- shot 1: discovery inserts + count-up ---------------------------------
    add(bus, whoosh(0.22, 600, 1700, 0.035, 3), beat(1) - 0.03)
    add(bus, pop(520, 820, 0.11, 0.085), beat(1), pan=0.08)
    add(bus, tick(1800, 0.03, 0.025), beat(1) + 0.02, pan=0.08)
    add(bus, whoosh(0.22, 500, 1900, 0.04, 4), beat(2) - 0.03)
    add(bus, pop(320, 580, 0.15, 0.095), beat(2), pan=-0.05)
    a_start = beat(2) + 0.12
    for i in range(5):
        add(bus, tick(1700 + i * 180, 0.022, 0.016), a_start + 0.07 + i * 0.105)
    add(bus, bell(880, 0.55, 0.06), beat(2) + 0.12 + 0.56)
    add(bus, bell(1320, 0.4, 0.035), beat(2) + 0.12 + 0.56 + 0.02)

    # --- shot 2: Antigravity detail card --------------------------------------
    b6 = beat(6)
    add(bus, whoosh(0.36, 500, 1400, 0.05, 5), b6 + 0.16)
    add(bus, tick(920, 0.04, 0.024), b6 + 0.42)
    for i in range(4):
        add(bus, tick(1450 + i * 140, 0.024, 0.014), b6 + 0.66 + i * 0.11)
    add(bus, bell(660, 0.5, 0.028), b6 + 0.62 + 0.04 + 0.5)

    # --- shot 3: O que vigiar menu + uncheck Copilot --------------------------
    b11 = beat(11)
    add(bus, whoosh(0.22, 700, 1500, 0.03, 6), b11 + 0.2)
    add(bus, tick(720, 0.04, 0.026), b11 + 0.4)
    add(bus, tick(1180, 0.03, 0.016), beat(12.55))
    add(bus, pop(420, 640, 0.1, 0.042), beat(13.0))
    add(bus, tick(1380, 0.03, 0.014), beat(14.35))
    add(bus, click(0.095), beat(14.8))
    add(bus, pop(180, 120, 0.12, 0.04), beat(14.8) + 0.01)
    add(bus, whoosh(0.34, 1100, 340, 0.045, 7), beat(15.08) + 0.05)
    add(bus, whoosh(0.28, 700, 320, 0.03, 8), beat(17.55))

    # --- shot 4: pill -> island -> hover expand -------------------------------
    add(bus, whoosh(0.48, 480, 1600, 0.055, 9), beat(19.25))
    add(bus, tick(1000, 0.04, 0.02), beat(19.95))
    add(bus, pop(270, 480, 0.17, 0.07), beat(20.95))
    add(bus, whoosh(0.32, 500, 1200, 0.035, 10), beat(20.95))
    add(bus, tick(1300, 0.03, 0.012), beat(21.55))
    add(bus, tick(1500, 0.03, 0.012), beat(21.68))
    add(bus, whoosh(0.38, 1300, 380, 0.04, 12), beat(24.65))

    # --- shot 5: lockup --------------------------------------------------------
    t0 = beat(26) + 0.10
    add(bus, whoosh(0.48, 340, 900, 0.035, 13), t0 - 0.02)
    add(bus, thump(0.75, 0.10), t0)
    add(bus, bell(523.25, 0.9, 0.03), t0 + 0.08)
    add(bus, bell(783.99, 0.8, 0.022), t0 + 0.24)
    add(bus, tick(900, 0.04, 0.014), t0 + 0.95)

    # soft safety limiter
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
    # pass 1: measure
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
