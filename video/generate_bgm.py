# -*- coding: utf-8 -*-
"""Synthesize a warm, studio-clean 72.0s minimalist Google Keynote soundtrack.

Output: video/bgm.wav (48 kHz, stereo, 16-bit PCM, peak -1.5 dBFS)
"""

from __future__ import annotations

import math
import os
import wave
from pathlib import Path

import numpy as np

SR = 48_000
DURATION = 72.0
N_SAMPLES = int(SR * DURATION)
BPM = 112.0
BEAT_SEC = 60.0 / BPM
BAR_SEC = BEAT_SEC * 4.0

OUT_PATH = Path(__file__).resolve().parent / "bgm.wav"

# Scene transition markers (seconds)
TRANSITIONS = [9.0, 18.0, 31.0, 44.0, 54.0, 64.0]
KEYCAP_TIME = 49.2

# Cmaj9 -> Am9 -> Fmaj7 -> G6 (MIDI notes)
CHORDS = [
    # root, pad/rhodes voicing, arp tones (high register)
    (48, [48, 55, 59, 62, 64, 67], [71, 74, 76, 79, 83, 79, 76, 74]),  # Cmaj9
    (45, [45, 52, 55, 59, 60, 64], [72, 76, 79, 83, 79, 76, 72, 74]),  # Am9
    (41, [41, 48, 52, 57, 60, 64], [69, 72, 76, 79, 76, 72, 69, 72]),  # Fmaj7
    (43, [43, 50, 52, 59, 62, 67], [71, 74, 76, 79, 83, 79, 74, 71]),  # G6
]


def midi_to_hz(note: float) -> float:
    return 440.0 * (2.0 ** ((note - 69.0) / 12.0))


def add_stereo(buf: np.ndarray, start_idx: int, sig_l: np.ndarray, sig_r: np.ndarray) -> None:
    if start_idx >= buf.shape[0]:
        return
    if start_idx < 0:
        sig_l = sig_l[-start_idx:]
        sig_r = sig_r[-start_idx:]
        start_idx = 0
    end_idx = min(buf.shape[0], start_idx + sig_l.shape[0])
    length = end_idx - start_idx
    if length <= 0:
        return
    buf[start_idx:end_idx, 0] += sig_l[:length]
    buf[start_idx:end_idx, 1] += sig_r[:length]


def smooth_envelope(t: np.ndarray, attack: float, release_start: float, total: float) -> np.ndarray:
    env = np.ones_like(t)
    if attack > 0:
        m = t < attack
        env[m] = 0.5 * (1.0 - np.cos(np.pi * t[m] / attack))
    if release_start < total:
        m = t > release_start
        rel_len = max(1e-6, total - release_start)
        env[m] *= 0.5 * (1.0 + np.cos(np.pi * np.clip((t[m] - release_start) / rel_len, 0.0, 1.0)))
    return env


def synth_rhodes_note(freq: float, dur: float, vel: float, pan: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR
    # Subtle stereo chorus detune for warmth
    detune_l = 1.0 - 0.00055
    detune_r = 1.0 + 0.00055
    # Gentle amplitude decay like a vintage electric piano tine
    decay = np.exp(-t / max(1.6, dur * 0.95))
    env = smooth_envelope(t, attack=0.018, release_start=max(0.05, dur - 0.38), total=dur) * decay
    # Soft tine bell transient (very brief harmonic sparkle)
    tine_env = np.exp(-t / 0.065) * smooth_envelope(t, 0.003, dur, dur)
    # Slow warm stereo tremolo
    trem_l = 1.0 + 0.06 * np.sin(2.0 * np.pi * 0.38 * t)
    trem_r = 1.0 + 0.06 * np.sin(2.0 * np.pi * 0.38 * t + np.pi * 0.55)

    def tone(f: float) -> np.ndarray:
        return (
            1.00 * np.sin(2.0 * np.pi * f * t)
            + 0.16 * np.sin(2.0 * np.pi * 2.0 * f * t) * np.exp(-t / 1.4)
            + 0.035 * np.sin(2.0 * np.pi * 3.0 * f * t) * np.exp(-t / 0.8)
            + 0.045 * np.sin(2.0 * np.pi * 6.0 * f * t) * tine_env
        )

    gl = math.cos((pan + 1.0) * math.pi * 0.25)
    gr = math.sin((pan + 1.0) * math.pi * 0.25)
    sig_l = tone(freq * detune_l) * env * trem_l * vel * gl
    sig_r = tone(freq * detune_r) * env * trem_r * vel * gr
    return sig_l, sig_r


def synth_bass_pad(freq: float, dur: float, vel: float) -> tuple[np.ndarray, np.ndarray]:
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR
    env = smooth_envelope(t, attack=0.065, release_start=max(0.1, dur - 0.35), total=dur)
    wave_sig = (
        1.0 * np.sin(2.0 * np.pi * freq * t)
        + 0.14 * np.sin(2.0 * np.pi * 2.0 * freq * t)
    ) * env * vel
    return wave_sig, wave_sig.copy()


def synth_marimba_pluck(freq: float, vel: float, pan: float = 0.0, decay_s: float = 0.34) -> tuple[np.ndarray, np.ndarray]:
    dur = min(1.4, decay_s * 4.2)
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR
    env_main = np.exp(-t / decay_s) * smooth_envelope(t, 0.004, dur, dur)
    env_over = np.exp(-t / 0.042) * smooth_envelope(t, 0.002, dur, dur)
    sig = (
        0.92 * np.sin(2.0 * np.pi * freq * t) * env_main
        + 0.15 * np.sin(2.0 * np.pi * 2.0 * freq * t) * np.exp(-t / (decay_s * 0.55)) * smooth_envelope(t, 0.003, dur, dur)
        + 0.09 * np.sin(2.0 * np.pi * 3.98 * freq * t) * env_over
    ) * vel
    gl = math.cos((pan + 1.0) * math.pi * 0.25)
    gr = math.sin((pan + 1.0) * math.pi * 0.25)
    return sig * gl, sig * gr


def synth_soft_kick(vel: float) -> tuple[np.ndarray, np.ndarray]:
    dur = 0.28
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR
    # Smooth muted keynote pulse: 108 Hz -> 46 Hz
    freq = 46.0 + 62.0 * np.exp(-t / 0.036)
    phase = 2.0 * np.pi * np.cumsum(freq) / SR
    env = np.exp(-t / 0.088) * smooth_envelope(t, 0.004, dur, dur)
    sig = np.sin(phase) * env * vel
    return sig, sig.copy()


def fft_bandpass(x: np.ndarray, low_hz: float, high_hz: float) -> np.ndarray:
    n = x.shape[0]
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, d=1.0 / SR)
    # Smooth cosine-tapered bandpass mask (no ringing)
    mask = np.ones_like(freqs)
    if low_hz > 0:
        w = max(30.0, low_hz * 0.45)
        low_lo = max(0.0, low_hz - w)
        m = freqs < low_hz
        mask[m] *= 0.5 * (1.0 - np.cos(np.pi * np.clip((freqs[m] - low_lo) / (low_hz - low_lo + 1e-9), 0.0, 1.0)))
    if high_hz < SR * 0.5:
        w = max(80.0, high_hz * 0.35)
        high_hi = min(SR * 0.5, high_hz + w)
        m = freqs > high_hz
        mask[m] *= 0.5 * (1.0 + np.cos(np.pi * np.clip((freqs[m] - high_hz) / (high_hi - high_hz + 1e-9), 0.0, 1.0)))
    return np.fft.irfft(spec * mask, n=n)


def synth_shaker(rng: np.random.Generator, vel: float, pan: float = 0.0, open_len: float = 0.045) -> tuple[np.ndarray, np.ndarray]:
    dur = open_len * 3.0
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR
    noise = rng.standard_normal(n)
    filtered = fft_bandpass(noise, 5200.0, 11800.0)
    env = np.exp(-t / open_len) * smooth_envelope(t, 0.005, dur, dur)
    sig = filtered * env * vel
    gl = math.cos((pan + 1.0) * math.pi * 0.25)
    gr = math.sin((pan + 1.0) * math.pi * 0.25)
    return sig * gl, sig * gr


def synth_chime_whoosh(rng: np.random.Generator, scene_idx: int) -> tuple[np.ndarray, np.ndarray]:
    """Soft airy whoosh peaking at t=0.45s + delicate glassy harmonic chime."""
    dur = 2.6
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR

    # Soft filtered stereo air sweep
    noise_l = fft_bandpass(rng.standard_normal(n), 450.0, 2600.0)
    noise_r = fft_bandpass(rng.standard_normal(n), 500.0, 2800.0)
    whoosh_env = np.exp(-0.5 * ((t - 0.42) / 0.16) ** 2) * smooth_envelope(t, 0.04, 0.9, dur)
    # Subtle L->R pan movement
    pan_curve = np.clip((t - 0.12) / 0.65, 0.0, 1.0)
    wl = noise_l * whoosh_env * (0.048 * (1.0 - 0.35 * pan_curve))
    wr = noise_r * whoosh_env * (0.048 * (0.65 + 0.35 * pan_curve))

    # Glassy chime pair aligned slightly after the whoosh peak
    chime_notes = [
        (76, 83),  # E5, B5
        (79, 86),  # G5, D6
        (72, 79),  # C5, G5
        (74, 81),  # D5, A5
        (76, 84),  # E5, C6
        (79, 83),  # G5, B5
    ]
    n1, n2 = chime_notes[scene_idx % len(chime_notes)]
    f1, f2 = midi_to_hz(n1), midi_to_hz(n2)
    tc = np.maximum(0.0, t - 0.40)
    active = (t >= 0.40).astype(np.float64)
    c_env1 = active * np.exp(-tc / 0.85) * np.minimum(1.0, tc / 0.008)
    tc2 = np.maximum(0.0, t - 0.47)
    active2 = (t >= 0.47).astype(np.float64)
    c_env2 = active2 * np.exp(-tc2 / 1.05) * np.minimum(1.0, tc2 / 0.008)

    c1 = np.sin(2.0 * np.pi * f1 * tc) * c_env1 * 0.068
    c2 = np.sin(2.0 * np.pi * f2 * tc2) * c_env2 * 0.052
    return wl + c1 * 0.8 + c2 * 0.5, wr + c1 * 0.55 + c2 * 0.85


def synth_keycap_click(rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Crisp, subtle mechanical keycap press (Ctrl + R chord) + soft release."""
    dur = 0.28
    n = int(dur * SR)
    out = np.zeros(n, dtype=np.float64)

    def add_tap(offset_s: float, gain: float, body_hz: float, click_lo: float, click_hi: float) -> None:
        m = int(0.045 * SR)
        t = np.arange(m, dtype=np.float64) / SR
        body = np.sin(2.0 * np.pi * body_hz * t) * np.exp(-t / 0.0085) * smooth_envelope(t, 0.0006, 0.045, 0.045)
        snap = fft_bandpass(rng.standard_normal(m), click_lo, click_hi) * np.exp(-t / 0.0032) * smooth_envelope(t, 0.0004, 0.045, 0.045)
        tap = (body * 0.55 + snap * 1.15) * gain
        s0 = int(offset_s * SR)
        s1 = min(n, s0 + m)
        if s1 > s0:
            out[s0:s1] += tap[: s1 - s0]

    # Ctrl down (subtle), R down (crisp), gentle rebound release
    add_tap(0.000, 0.11, 310.0, 1400.0, 4800.0)
    add_tap(0.052, 0.16, 420.0, 1800.0, 6200.0)
    add_tap(0.145, 0.06, 540.0, 2200.0, 5800.0)

    return out * 0.94, out * 1.0


def build_stereo_reverb_ir(rng: np.random.Generator, tail_sec: float = 2.6) -> tuple[np.ndarray, np.ndarray]:
    """Lush, silky algorithmic multi-tap + velvet diffuse stereo hall IR."""
    n = int(tail_sec * SR)
    t = np.arange(n, dtype=np.float64) / SR
    ir_l = np.zeros(n, dtype=np.float64)
    ir_r = np.zeros(n, dtype=np.float64)

    # Multi-tap early reflections (ms, gain_l, gain_r)
    taps = [
        (0.017, 0.42, 0.24),
        (0.029, 0.20, 0.38),
        (0.043, 0.30, 0.19),
        (0.061, 0.18, 0.27),
        (0.089, 0.22, 0.20),
        (0.123, 0.15, 0.18),
    ]
    for delay_s, gl, gr in taps:
        idx = int(delay_s * SR)
        if idx < n:
            ir_l[idx] += gl
            ir_r[idx] += gr

    # Smooth diffuse late tail (exponential decay, gentle pre-delay ramp)
    predelay = np.clip((t - 0.018) / 0.06, 0.0, 1.0)
    decay = np.exp(-t / 0.72) * predelay
    tail_l = rng.standard_normal(n) * decay * 0.082
    tail_r = rng.standard_normal(n) * decay * 0.082

    ir_l += tail_l
    ir_r += tail_r

    # Warm hall damping (roll off harsh highs above ~4.8 kHz and mud below ~180 Hz)
    ir_l = fft_bandpass(ir_l, 180.0, 4800.0)
    ir_r = fft_bandpass(ir_r, 180.0, 4800.0)

    # Normalize energy so wet mix is predictable
    rms = math.sqrt(0.5 * (float(np.sum(ir_l**2)) + float(np.sum(ir_r**2))))
    if rms > 0:
        ir_l /= rms
        ir_r /= rms
    return ir_l, ir_r


def apply_fft_reverb(dry: np.ndarray, ir_l: np.ndarray, ir_r: np.ndarray, wet_gain: float) -> np.ndarray:
    n = dry.shape[0]
    m = ir_l.shape[0]
    fft_len = 1 << (n + m - 1).bit_length()
    wet_l = np.fft.irfft(np.fft.rfft(dry[:, 0], fft_len) * np.fft.rfft(ir_l, fft_len), fft_len)[:n]
    wet_r = np.fft.irfft(np.fft.rfft(dry[:, 1], fft_len) * np.fft.rfft(ir_r, fft_len), fft_len)[:n]
    # Subtle stereo cross-feed in wet field for cohesion
    out = np.empty_like(dry)
    out[:, 0] = dry[:, 0] + wet_gain * (0.86 * wet_l + 0.14 * wet_r)
    out[:, 1] = dry[:, 1] + wet_gain * (0.86 * wet_r + 0.14 * wet_l)
    return out


def main() -> None:
    rng = np.random.default_rng(20261219)
    print(f"Synthesizing {DURATION:.1f}s stereo keynote BGM at {SR} Hz ({BPM:.0f} BPM)...")

    music_dry = np.zeros((N_SAMPLES, 2), dtype=np.float64)
    perc_dry = np.zeros((N_SAMPLES, 2), dtype=np.float64)
    fx_dry = np.zeros((N_SAMPLES, 2), dtype=np.float64)

    # 1. Warm Rhodes chord bed + bass pad + delicate marimba arpeggio
    total_bars = int(math.ceil(66.0 / BAR_SEC))
    for bar in range(total_bars):
        t_bar = bar * BAR_SEC
        if t_bar >= 66.0:
            break
        chord_idx = bar % len(CHORDS)
        root_midi, voicing, arp_notes = CHORDS[chord_idx]
        bar_dur = min(BAR_SEC + 0.35, 67.5 - t_bar)

        # Gentle dynamic arc across the 7 scenes
        if t_bar < 9.0:
            chord_vel = 0.088
            bass_vel = 0.085
            arp_vel = 0.032
            arp_every = 2  # sparse quarter-note shimmer in Scene 1
        elif t_bar < 44.0:
            chord_vel = 0.105
            bass_vel = 0.115
            arp_vel = 0.056
            arp_every = 1  # lush eighth-note arpeggio
        elif t_bar < 50.0:
            # Breathe slightly before Ctrl+R moment
            chord_vel = 0.095
            bass_vel = 0.095
            arp_vel = 0.038
            arp_every = 2
        elif t_bar < 64.0:
            chord_vel = 0.108
            bass_vel = 0.118
            arp_vel = 0.058
            arp_every = 1
        else:
            chord_vel = 0.092
            bass_vel = 0.095
            arp_vel = 0.034
            arp_every = 2

        # Soft staggered strum for organic electric-piano feel
        for i, note in enumerate(voicing):
            offset = i * 0.016
            pan = -0.45 + 0.9 * (i / max(1, len(voicing) - 1))
            sl, sr = synth_rhodes_note(midi_to_hz(note), max(0.8, bar_dur - offset), chord_vel * (1.0 - 0.06 * i), pan)
            add_stereo(music_dry, int((t_bar + offset) * SR), sl, sr)

        # Warm rounded root bass note
        bl, br = synth_bass_pad(midi_to_hz(root_midi - 12), min(BAR_SEC, 67.5 - t_bar), bass_vel)
        add_stereo(music_dry, int(t_bar * SR), bl, br)

        # Delicate marimba/pluck arpeggio
        step_sec = BEAT_SEC * 0.5  # eighth notes
        for s_idx in range(8):
            if s_idx % arp_every != 0:
                continue
            t_note = t_bar + s_idx * step_sec
            if t_note >= 65.5:
                break
            note = arp_notes[s_idx % len(arp_notes)]
            accent = 1.15 if s_idx in (0, 4) else (0.88 if s_idx in (2, 6) else 0.72)
            pan = math.sin(s_idx * 1.15 + bar * 0.7) * 0.42
            pl, pr = synth_marimba_pluck(midi_to_hz(note), arp_vel * accent, pan=pan, decay_s=0.33)
            add_stereo(music_dry, int(t_note * SR), pl, pr)

    # Final lush resolving Cmaj9 chord ringing gently across Scene 7 (66.0s -> 72.0s)
    t_final = 65.8
    final_dur = DURATION - t_final
    final_voicing = [48, 55, 59, 62, 64, 67, 71, 74]
    for i, note in enumerate(final_voicing):
        offset = i * 0.032
        pan = -0.5 + 1.0 * (i / max(1, len(final_voicing) - 1))
        sl, sr = synth_rhodes_note(midi_to_hz(note), max(1.0, final_dur - offset), 0.095 * (0.92 ** i), pan)
        add_stereo(music_dry, int((t_final + offset) * SR), sl, sr)
    bl, br = synth_bass_pad(midi_to_hz(36), final_dur, 0.115)
    add_stereo(music_dry, int(t_final * SR), bl, br)

    # 2. Gentle Keynote momentum percussion (enters subtly at Scene 2, t=9.0s)
    t_beat = 0.0
    beat_idx = 0
    while t_beat < 64.2:
        if t_beat >= 9.0:
            # Soft pull-back right before Ctrl+R keycap click for dramatic clarity
            in_breath = 47.8 <= t_beat <= 49.35
            perc_scale = 0.0 if in_breath else (min(1.0, (t_beat - 9.0) / 1.8) * min(1.0, (64.2 - t_beat) / 2.0))
            if perc_scale > 0.01:
                # Muted pulse kick on beats 1 and 3 (every other beat) with subtle soft pulse
                if beat_idx % 2 == 0:
                    kl, kr = synth_soft_kick(0.22 * perc_scale)
                    add_stereo(perc_dry, int(t_beat * SR), kl, kr)
                # Subtle ghost kick on beat 4.5 occasionally for modern tech lightness
                elif beat_idx % 8 == 7:
                    kl, kr = synth_soft_kick(0.11 * perc_scale)
                    add_stereo(perc_dry, int((t_beat + BEAT_SEC * 0.5) * SR), kl, kr)

                # Light airy shaker on eighth offbeats + soft 16th tick
                sh_l, sh_r = synth_shaker(rng, 0.022 * perc_scale, pan=0.28 if beat_idx % 2 == 0 else -0.28, open_len=0.036)
                add_stereo(perc_dry, int((t_beat + BEAT_SEC * 0.5) * SR), sh_l, sh_r)
                tk_l, tk_r = synth_shaker(rng, 0.012 * perc_scale, pan=-0.22 if beat_idx % 2 == 0 else 0.22, open_len=0.020)
                add_stereo(perc_dry, int(t_beat * SR), tk_l, tk_r)
        beat_idx += 1
        t_beat = beat_idx * BEAT_SEC

    # 3. Subtle glassy chime/whoosh accents at exact scene transitions
    for idx, t_tr in enumerate(TRANSITIONS):
        wl, wr = synth_chime_whoosh(rng, idx)
        # Align chime peak right at t_tr
        add_stereo(fx_dry, int((t_tr - 0.42) * SR), wl, wr)

    # 4. Crisp subtle keycap click at Ctrl+R (~49.2s) + soft warm confirmation ping (49.42s)
    kl, kr = synth_keycap_click(rng)
    add_stereo(fx_dry, int(KEYCAP_TIME * SR), kl, kr)
    pl1, pr1 = synth_marimba_pluck(midi_to_hz(79), 0.055, pan=-0.12, decay_s=0.45)
    pl2, pr2 = synth_marimba_pluck(midi_to_hz(84), 0.068, pan=0.14, decay_s=0.65)
    add_stereo(fx_dry, int((KEYCAP_TIME + 0.20) * SR), pl1, pr1)
    add_stereo(fx_dry, int((KEYCAP_TIME + 0.29) * SR), pl2, pr2)

    # 5. Studio multi-tap lush stereo hall reverb via FFT convolution
    ir_l, ir_r = build_stereo_reverb_ir(rng, tail_sec=2.6)
    music_wet = apply_fft_reverb(music_dry, ir_l, ir_r, wet_gain=0.42)
    fx_wet = apply_fft_reverb(fx_dry, ir_l, ir_r, wet_gain=0.48)
    perc_wet = apply_fft_reverb(perc_dry, ir_l, ir_r, wet_gain=0.10)

    mix = music_wet + perc_wet + fx_wet

    # Gentle DC offset removal
    mix -= np.mean(mix, axis=0, keepdims=True)

    # Very gentle analog warmth (soft knee, almost completely linear)
    mix = np.tanh(mix * 1.15) / math.tanh(1.15)

    # Smooth 1.2s fade-in and 2.5s fade-out (raised cosine)
    fade_in_n = int(1.2 * SR)
    fade_out_n = int(2.5 * SR)
    fade_in = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, fade_in_n)))
    fade_out = 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, fade_out_n)))
    mix[:fade_in_n] *= fade_in[:, None]
    mix[-fade_out_n:] *= fade_out[:, None]

    # Peak normalize to -1.5 dBFS
    target_peak = 10.0 ** (-1.5 / 20.0)
    peak = float(np.max(np.abs(mix)))
    if peak < 1e-9:
        raise RuntimeError("Generated audio is silent!")
    mix *= target_peak / peak

    final_peak = float(np.max(np.abs(mix)))
    rms = float(np.sqrt(np.mean(mix**2)))
    peak_dbfs = 20.0 * math.log10(final_peak)
    rms_dbfs = 20.0 * math.log10(max(rms, 1e-12))
    crest_db = peak_dbfs - rms_dbfs

    # Write 16-bit PCM stereo WAV
    pcm = np.clip(np.round(mix * 32767.0), -32768, 32767).astype("<i2")
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT_PATH), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())

    size_mb = os.path.getsize(OUT_PATH) / (1024 * 1024)
    print(f"Saved: {OUT_PATH} ({size_mb:.2f} MB)")
    print(f"Duration: {DURATION:.2f}s | SR: {SR} Hz | 16-bit Stereo PCM")
    print(f"Peak: {peak_dbfs:.2f} dBFS | RMS: {rms_dbfs:.2f} dBFS | Crest: {crest_db:.2f} dB")


if __name__ == "__main__":
    main()
