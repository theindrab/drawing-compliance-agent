"""Finds stairs and measures how wide they are. Plain code, no AI."""

from dataclasses import dataclass

from .models import Box
from .shapes import Shapes, rectangle


@dataclass
class Stair:
    width: float
    box: Box
    narrow: float | None = None  # the width when the line along the middle is a rail and not an arrow


def find_stairs(shapes: Shapes, scale: float) -> list[Stair]:
    """Steps are lines of the same length, at the same distance from each other. That length is the width of the stairs."""
    found = []
    lines = shapes.lines.get("stair") or [s for k in ("plain", "wall") for s in shapes.lines.get(k, [])]
    for axis in (0, 1):  # steps that lie flat, then steps that stand up
        same: dict[tuple[int, int], list[tuple[float, float, float]]] = {}  # where it is, start, end
        across = []
        for s in lines:
            a, b, c, d = s if axis == 0 else (s[1], s[0], s[3], s[2])  # now the step runs along a to c
            if abs(b - d) * scale < 0.01 and 0.6 <= abs(a - c) * scale <= 3.2:
                same.setdefault((round(min(a, c) * scale / 0.04), round(max(a, c) * scale / 0.04)), []).append(
                    ((b + d) / 2, min(a, c), max(a, c))
                )
            elif abs(a - c) * scale < 0.01 and abs(b - d) * scale >= 0.8:
                across.append(((a + c) / 2, min(b, d), max(b, d)))
        for steps in same.values():
            start, end = (sorted(s[i] for s in steps)[len(steps) // 2] for i in (1, 2))
            for run in _runs(sorted({s[0] for s in steps}), scale):
                low, high = run[0], run[-1]
                cuts = sorted(
                    {
                        c
                        for c, lo, hi in across
                        if start + 0.3 / scale < c < end - 0.3 / scale and min(hi, high) - max(lo, low) > 0.6 * (high - low)
                    }
                )
                rail = any(0.02 < (b - a) * scale < 0.6 for a, b in zip(cuts, cuts[1:]))  # a real rail or wall has two sides
                parts = [p for p in zip([start, *cuts], [*cuts, end]) if (p[1] - p[0]) * scale >= 0.6]
                narrow = min((b - a for a, b in parts), default=None) if cuts and not rail else None
                for a, b in parts if rail else [(start, end)]:
                    box = (a, low, b, high) if axis == 0 else (low, a, high, b)
                    found.append(Stair((b - a) * scale, box, narrow and narrow * scale))
    if not found:  # no steps, so take the outline of the stairs
        for box in (rectangle(p) for k, p in shapes.loops if k == "stair"):
            wide, long = sorted(((box[2] - box[0]) * scale, (box[3] - box[1]) * scale)) if box else (0, 0)
            if wide >= 0.6 and long >= 1.2:
                found.append(Stair(wide, box))
    return found


def _runs(places: list[float], scale: float) -> list[list[float]]:
    runs, run = [], places[:1]
    for before, now in zip(places, places[1:]):
        gap = (now - before) * scale
        if gap < 0.05:
            continue
        steady = len(run) < 2 or abs(gap - (run[-1] - run[-2]) * scale) < 0.03
        if 0.2 <= gap <= 0.4 and steady:
            run.append(now)
        else:
            runs.append(run)
            run = [now]
    return [r for r in runs + [run] if len(r) >= 4]
