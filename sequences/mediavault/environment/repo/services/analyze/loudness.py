"""Loudness, simulated: programme loudness, loudness range and sample peak, measured the way
ITU-R BS.1770 and EBU Tech 3342 measure them, on a simulated signal.

The signal is the payload read as signed 8-bit samples (`byte - 128`, scaled to -1..1) spread evenly
over the duration. There is one channel and no K-weighting filter: the simulated signal has no
frequencies to weight. Everything else follows the standards:

- **Integrated loudness** (LUFS): 400 ms blocks overlapping by 75 %; blocks below -70 LUFS are
  dropped (absolute gate); of the rest, blocks more than 10 LU below their mean loudness are dropped
  (relative gate); the loudness of the mean power of what remains.
- **Loudness range** (LU): 3 s blocks every second, gated at -70 LUFS and then 20 LU below their mean;
  the spread between the 10th and the 95th percentile of what remains.
- **Sample peak** (dBFS): the largest sample.

A signal with no block above the absolute gate is silent: it has no integrated loudness and no range.
`gain_db` is what brings the integrated loudness to the reference level (EBU R 128's -23 LUFS unless
the request names another).
"""

from __future__ import annotations

import math

STEP_MS = 100               # blocks start every 100 ms
MOMENTARY_STEPS = 4         # 400 ms
SHORT_TERM_STEPS = 30       # 3 s
SHORT_TERM_EVERY = 10       # every second
ABSOLUTE_GATE = -70.0
RELATIVE_GATE = -10.0
RANGE_GATE = -20.0
REFERENCE = -23.0
REFERENCES = (-36.0, -5.0)


class BadSetting(ValueError):
    pass


def reference(value) -> float:
    if value is None:
        return REFERENCE
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not REFERENCES[0] <= value <= REFERENCES[1]:
        raise BadSetting(f"reference_lufs: a number from {REFERENCES[0]} to {REFERENCES[1]}")
    return float(value)


def lufs(power: float) -> float:
    return -0.691 + 10 * math.log10(power) if power > 0 else float("-inf")


def step_powers(payload: bytes, duration_ms: int) -> list[float]:
    """Mean square of the samples in each 100 ms step of the duration."""
    steps = max(1, duration_ms // STEP_MS)
    powers = []
    for i in range(steps):
        start, end = (i * len(payload)) // steps, ((i + 1) * len(payload)) // steps
        chunk = payload[start:end]
        if not chunk:
            powers.append(0.0)
            continue
        powers.append(sum(((b - 128) / 128) ** 2 for b in chunk) / len(chunk))
    return powers


def blocks(powers: list[float], length: int, every: int) -> list[float]:
    """Mean power of each block of `length` steps, one starting every `every` steps."""
    if len(powers) < length:
        return [sum(powers) / len(powers)] if powers else []
    return [sum(powers[i:i + length]) / length for i in range(0, len(powers) - length + 1, every)]


def gated(levels: list[float], relative: float) -> list[float]:
    """Block powers that pass the absolute gate and then the relative gate."""
    loud = [p for p in levels if lufs(p) > ABSOLUTE_GATE]
    if not loud:
        return []
    threshold = lufs(sum(loud) / len(loud)) + relative
    return [p for p in loud if lufs(p) > threshold]


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = fraction * (len(ordered) - 1)
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def measure(payload: bytes, duration_ms: int | None, reference_lufs: float = REFERENCE) -> dict:
    if not duration_ms or not payload:
        return {"silent": True, "note": "no signal to measure"}
    powers = step_powers(payload, duration_ms)
    momentary = blocks(powers, MOMENTARY_STEPS, 1)
    kept = gated(momentary, RELATIVE_GATE)
    peak = max(abs(b - 128) for b in payload) / 128
    answer = {"sample_peak_dbfs": round(20 * math.log10(peak), 1) if peak else None,
              "blocks": len(momentary), "gated_blocks": len(kept), "reference_lufs": reference_lufs}
    if not kept:
        return dict(answer, silent=True)
    integrated = lufs(sum(kept) / len(kept))
    short = [lufs(p) for p in gated(blocks(powers, SHORT_TERM_STEPS, SHORT_TERM_EVERY), RANGE_GATE)]
    spread = percentile(short, 0.95) - percentile(short, 0.10) if len(short) > 1 else 0.0
    return dict(answer, silent=False, integrated_lufs=round(integrated, 1), range_lu=round(spread, 1),
                gain_db=round(reference_lufs - integrated, 1))
