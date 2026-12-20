"""Rough voice pitch check, so a "female" Voice Design result that came out male (or the other way) can be redone.

VoxCPM's Voice Design follows the gender in the prompt most of the time, not always. Pitch is a good enough
tell: adult women usually speak around 165-255 Hz, men around 85-155 Hz.

Needs only numpy, so it runs inside the VoxCPM environment (voxcpm_runner.py) as well as in tests.
Usage from a shell (the VoxCPM python): python voice_pitch.py a.wav b.wav  -> prints {"a.wav": 212.4, ...}
"""

from __future__ import annotations

FEMALE_MIN_HZ = 165.0
# Excited / shouting male voices can go high, so only a clearly female pitch counts as wrong for "male"
MALE_MAX_HZ = 255.0


def median_pitch_hz(samples, sample_rate: int, fmin: float = 60.0, fmax: float = 500.0) -> float | None:
    """Median speaking pitch (Hz) of a mono or stereo waveform, or None if there is too little voiced speech."""
    import numpy as np

    x = np.asarray(samples, dtype=np.float32)
    if x.ndim > 1:
        x = x.mean(axis=1) if x.shape[0] > x.shape[1] else x.mean(axis=0)
    sr = float(sample_rate)
    step = max(1, int(sr // 16000))
    if step > 1:  # average down to ~16 kHz: plenty for speech pitch, and fast
        n = len(x) // step * step
        x = x[:n].reshape(-1, step).mean(axis=1)
        sr /= step
    peak = float(np.abs(x).max()) if len(x) else 0.0
    if peak <= 1e-6:
        return None
    x = x / peak

    frame = int(sr * 0.04)
    hop = frame // 2
    tmin, tmax = max(2, int(sr / fmax)), int(sr / fmin)
    if len(x) < frame + tmax + 1:
        return None
    nfft = 1
    while nfft < frame + tmax + 1:
        nfft *= 2
    loudness = np.sqrt(np.mean(x[: len(x) // hop * hop].reshape(-1, hop) ** 2, axis=1))
    gate = max(0.03, 0.15 * float(np.percentile(loudness, 95)))
    taus = np.arange(1, tmax + 1)
    pitches: list[float] = []
    for start in range(0, len(x) - frame - tmax, hop):
        seg = x[start : start + frame + tmax]
        head = seg[:frame]
        if np.sqrt(np.mean(head * head)) < gate:
            continue
        # YIN difference d(tau) = E(head) + E(seg[tau:tau+frame]) - 2 * correlation(tau)
        corr = np.fft.irfft(np.conj(np.fft.rfft(head, nfft)) * np.fft.rfft(seg, nfft), nfft)[: tmax + 1]
        sq = np.concatenate(([0.0], np.cumsum(seg * seg)))
        energy = sq[frame : frame + tmax + 1] - sq[: tmax + 1]
        d = energy[0] + energy - 2.0 * corr
        cum = np.cumsum(d[1:])
        cmnd = d[1:] * taus / np.maximum(cum, 1e-9)
        below = np.nonzero(cmnd[tmin - 1 :] < 0.15)[0]
        if len(below) == 0:
            continue
        t = tmin - 1 + int(below[0])
        while t + 1 < len(cmnd) and cmnd[t + 1] < cmnd[t]:
            t += 1
        pitches.append(sr / (t + 1))
    if len(pitches) < 8:
        return None
    return float(np.median(pitches))


def gender_mismatch(pitch_hz: float | None, gender: str) -> float:
    """How far (Hz) a voice's pitch is outside what `gender` sounds like. 0 means it fits (or can't tell)."""
    if pitch_hz is None:
        return 0.0
    if gender == "female":
        return max(0.0, FEMALE_MIN_HZ - pitch_hz)
    if gender == "male":
        return max(0.0, pitch_hz - MALE_MAX_HZ)
    return 0.0


def _main(paths: list[str]) -> int:
    import json

    import soundfile as sf

    out: dict[str, float | None] = {}
    for p in paths:
        try:
            data, sr = sf.read(p, dtype="float32", always_2d=False)
            out[p] = median_pitch_hz(data, sr)
        except Exception:
            out[p] = None
    print(json.dumps(out, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(_main(sys.argv[1:]))
