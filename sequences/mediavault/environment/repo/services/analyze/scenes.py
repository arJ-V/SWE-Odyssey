"""Scene detection, simulated.

The payload is cut into one window per FRAME_STEP_MS of the video's duration (fewer when the sample
is too short to give every window MIN_WINDOW_BYTES). Each window stands for a frame; its "picture" is
the histogram of its bytes' high nibbles, normalised. Two neighbouring frames differ by half the L1
distance of their histograms, a number from 0 (same picture) to 1 (nothing in common). A cut is
placed where the difference reaches the threshold, unless the scene it would end is shorter than
MIN_SCENE_MS: then the stronger of the two cuts is kept.

This is the shape of histogram-difference shot detection on real video, applied to simulated media.
It is deterministic: the same original and threshold always give the same scenes.
"""

from __future__ import annotations

FRAME_STEP_MS = 500
MIN_WINDOW_BYTES = 64
MIN_SCENE_MS = 2000
MAX_SCENES = 500
DEFAULT_THRESHOLD = 0.35
THRESHOLDS = (0.05, 0.95)
BINS = 16


class BadSetting(ValueError):
    pass


def threshold(value) -> float:
    """A scene threshold from a request: a number within THRESHOLDS, or the default."""
    if value is None:
        return DEFAULT_THRESHOLD
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not THRESHOLDS[0] <= value <= THRESHOLDS[1]:
        raise BadSetting(f"scene_threshold: a number from {THRESHOLDS[0]} to {THRESHOLDS[1]}")
    return float(value)


def windows(payload: bytes, duration_ms: int) -> list[bytes]:
    wanted = max(1, duration_ms // FRAME_STEP_MS)
    count = max(1, min(wanted, len(payload) // MIN_WINDOW_BYTES))
    size = len(payload) // count if payload else 0
    return [payload[i * size:(i + 1) * size] for i in range(count)]


def histogram(window: bytes) -> list[float]:
    counts = [0] * BINS
    for byte in window:
        counts[byte >> 4] += 1
    total = len(window) or 1
    return [c / total for c in counts]


def difference(a: list[float], b: list[float]) -> float:
    return sum(abs(x - y) for x, y in zip(a, b)) / 2


def cuts(payload: bytes, duration_ms: int, limit: float) -> list[tuple[int, float]]:
    """(time in ms, strength) of each cut, in order; the start of the video is not a cut."""
    frames = windows(payload, duration_ms)
    if len(frames) < 2:
        return []
    step = duration_ms / len(frames)
    pictures = [histogram(f) for f in frames]
    found: list[tuple[int, float]] = []
    for i in range(1, len(pictures)):
        strength = difference(pictures[i - 1], pictures[i])
        if strength < limit:
            continue
        at = int(round(i * step))
        if at >= duration_ms:
            break
        if (found and at - found[-1][0] < MIN_SCENE_MS) or (not found and at < MIN_SCENE_MS):
            if found and strength > found[-1][1]:
                found[-1] = (at, strength)
            continue
        found.append((at, strength))
    if found and duration_ms - found[-1][0] < MIN_SCENE_MS:
        found.pop()     # the last scene would be too short: it belongs to the one before
    return found


def detect(payload: bytes, duration_ms: int | None, limit: float = DEFAULT_THRESHOLD) -> dict:
    """The scenes of a video: `{"count", "scenes": [{"index", "start_ms", "end_ms", "cut"}], ...}`.
    `cut` is the strength of the cut that starts the scene (absent for the first)."""
    if not duration_ms:
        return {"count": 0, "scenes": [], "note": "the container states no duration"}
    found = cuts(payload, duration_ms, limit)
    starts = [0] + [at for at, _ in found]
    ends = starts[1:] + [duration_ms]
    scenes = []
    for index, (start, end) in enumerate(zip(starts, ends)):
        scene = {"index": index, "start_ms": start, "end_ms": end}
        if index:
            scene["cut"] = round(found[index - 1][1], 3)
        scenes.append(scene)
    answer = {"count": len(scenes), "scenes": scenes[:MAX_SCENES]}
    if len(scenes) > MAX_SCENES:
        answer["truncated"] = True
    return answer
