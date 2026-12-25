"""Sorts the rooms of a drawing into floors. One sheet can hold many floors, sections and tables next to each other.

Rooms that are close together are one floor. The nearest title gives the floor its name.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass, field

from .models import Box
from .rooms import Door, Room, find_rooms, window_width
from .shapes import Shapes, rectangle
from .stairs import Stair, find_stairs
from .words import FLOOR_NAME, NOT_A_FLOOR, SITE, TITLE, room_name


@dataclass
class Plan:
    title: str
    box: Box
    rooms: list[Room] = field(default_factory=list)
    doors: list[Door] = field(default_factory=list)
    stairs: list[Stair] = field(default_factory=list)
    plot: Box | None = None
    plot_why: str = "This plan does not show the edge of the plot."
    building: Box | None = None
    building_from_walls: bool = False
    road: str | None = None  # which side of the plot: left, right, bottom or top
    north: Box | None = None  # where the letter N is written
    site_only: bool = False  # a site plan: only the plot and the outline of the house
    faults: list[tuple[str, str, Box]] = field(default_factory=list)  # mistakes in how it was drawn: name, note, place


def _holds(outer: Box, inner: Box, slack: float = 0) -> bool:
    return outer[0] - slack <= inner[0] and outer[1] - slack <= inner[1] and outer[2] + slack >= inner[2] and outer[3] + slack >= inner[3]


def _merge(blocks: list[Box]) -> list[Box]:
    """Two boxes that cover each other for the most part are the same floor."""
    out: list[Box] = []
    size = lambda b: max(b[2] - b[0], 0) * max(b[3] - b[1], 0)
    for block in sorted(blocks, key=size, reverse=True):
        for i, other in enumerate(out):
            shared = size((max(block[0], other[0]), max(block[1], other[1]), min(block[2], other[2]), min(block[3], other[3])))
            if shared > 0.4 * size(block) > 0:
                out[i] = _join([block, other])
                break
        else:
            out.append(block)
    return out


def _join(boxes) -> Box:
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def _away(box: Box, x: float, y: float) -> float:
    return math.hypot(max(box[0] - x, 0, x - box[2]), max(box[1] - y, 0, y - box[3]))


def _apart(a: Box, b: Box) -> float:
    return math.hypot(max(a[0] - b[2], b[0] - a[2], 0), max(a[1] - b[3], b[1] - a[3], 0))


def _centre(box: Box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def find_plans(shapes: Shapes, scale: float, name: str = "") -> tuple[list[Plan], list[str]]:
    """The floors on one sheet, and a note about each drawing that was left out. scale: metres in one drawing unit."""
    rooms, doors, blocks = find_rooms(shapes, scale)
    blocks = _merge(blocks)
    plans: list[Plan] = []
    for block in blocks:
        inside = [r for r in rooms if _away(block, *_centre(r.box)) == 0]
        if inside and all(b is block or not _holds(b, block) for b in blocks):
            plans.append(Plan("", _join([block, *(r.box for r in inside)]), inside))
    plots = [
        (b, rectangle(p))
        for k, p in shapes.loops
        if k == "plot"
        for b in [_join([(*q, *q) for q in p])]
        if (b[2] - b[0]) * (b[3] - b[1]) * scale**2 > 20
    ]
    for box, _ in plots:  # a site plan has no rooms
        if not any(_holds(box, p.box, 1 / scale) or _holds(p.box, box) for p in plans):
            plans.append(Plan("", box))
    left_out, kept = [], []
    clear = [p for p in plans if any(r.area for r in p.rooms)]
    loose = []
    for plan in [p for p in plans if clear and p.rooms and p not in clear]:
        plans.remove(plan)
        home = min(clear, key=lambda p: _apart(p.box, plan.box))
        if _apart(home.box, plan.box) * scale < 2.5:  # an open space next to closed rooms belongs to that floor
            home.rooms += [r for r in plan.rooms if all(r is not old for old in home.rooms)]
            home.box = _join([home.box, plan.box])
        else:  # a table, a list or a section
            loose += [r.name.title() for r in plan.rooms]
    if loose:
        words = ", ".join(dict.fromkeys(loose))
        left_out.append(
            f"Words that look like room names but have no closed rooms around them, such as in a table or a section: {words[:400]}{'...' if len(words) > 400 else ''}"
        )
    _name(plans, shapes, scale)
    for plan in plans:
        if plan.title and NOT_A_FLOOR.search(plan.title) and not re.search(r"floor plan", plan.title, re.I):
            left_out.append(f"{plan.title}: not a floor plan, so it was not measured.")
        else:
            kept.append(plan)
    stairs = find_stairs(shapes, scale)
    for plan in kept:
        plan.site_only = not plan.rooms or bool(SITE.search(plan.title))
        plan.doors = [d for d in doors if _away(plan.box, *_centre(d.box)) == 0]
        plan.stairs = [s for s in stairs if _away(plan.box, *_centre(s.box)) == 0]
        _site(plan, plots, shapes, scale)
        for room in plan.rooms:
            if room.kind in ("habitable", "kitchen") and room.area:
                room.windows = window_width(room, shapes, scale)
        plan.faults = _faults(plan, shapes, scale)
    known = " ".join(p.title for p in plans)
    left_out += [f"{t}: not a floor plan, so it was not measured." for t in dict.fromkeys(_other_titles(shapes)) if t not in known]
    kept.sort(key=lambda p: (-round(p.box[3] * scale / 15), p.box[0]))  # top row first, then left to right
    seen = Counter()
    for i, plan in enumerate(kept, 1):
        plan.title = plan.title or name or f"Plan {i}"
        seen[plan.title] += 1
        if seen[plan.title] > 1:
            plan.title += f" ({seen[plan.title]})"
    return kept, left_out


def _other_titles(shapes: Shapes) -> list[str]:
    """Titles of sections, elevations and so on, so the report can say what nobody checked."""
    found = [
        (t[4], " ".join(t[1].split()))
        for t in shapes.texts
        if len(t[1]) <= 60 and NOT_A_FLOOR.search(t[1]) and TITLE.search(t[1]) and not t[1].strip().startswith("-")
    ]
    tall = max((h for h, _ in found), default=0)
    return [text for h, text in found if h >= 0.6 * tall]


def _name(plans: list[Plan], shapes: Shapes, scale: float) -> None:
    """Gives each plan the best title near it. A title inside the same sheet frame comes first."""
    titles = [(room_name(t[1]) or t[1].strip(), t[2], t[3], t[4]) for t in shapes.texts if len(t[1]) <= 90 and TITLE.search(t[1])]
    frames = [b for k, p in shapes.loops if k not in ("plot", "building", "wall", "room", "balcony", "road") and (b := rectangle(p))]
    for plan in plans:
        size = (plan.box[2] - plan.box[0]) * (plan.box[3] - plan.box[1])
        around = [
            f
            for f in frames
            if _holds(f, plan.box) and (f[2] - f[0]) * (f[3] - f[1]) > 1.2 * size and all(p is plan or not _holds(f, p.box) for p in plans)
        ]
        frame = max(around, key=lambda f: (f[2] - f[0]) * (f[3] - f[1]), default=None)
        near = []
        for text, x, y, height in titles:
            far = _away(plan.box, x, y) * scale
            mine = _away(frame, x, y) == 0 if frame else far < 12 and all(p is plan or _away(p.box, x, y) * scale >= far for p in plans)
            if mine:
                clear = any(p.search(text) for p in (FLOOR_NAME, NOT_A_FLOOR, SITE))
                near.append((not clear, -round(height, 6), far, text))
        plan.title = " ".join(min(near)[3].split()) if near else ""


def _faults(plan: Plan, shapes: Shapes, scale: float) -> list[tuple[str, str, Box]]:
    """Mistakes in how the file was drawn. They break no law, but other programs then read the drawing wrong."""
    found = []
    for room in plan.rooms:
        if room.gap:
            found.append(
                (
                    "OPEN-OUTLINE",
                    f"{room.name.title() or 'Room without a name'}: its outline does not close. There is a gap of {room.gap:.2f} m.",
                    room.box,
                )
            )
    for line in dict.fromkeys(s for r in plan.rooms for s in r.dividers if s in shapes.layer_0):
        box = min(line[0], line[2]), min(line[1], line[3]), max(line[0], line[2]), max(line[1], line[3])
        found.append(("WRONG-LAYER", "A wall between two rooms is on layer 0 and not on the layer for walls.", box))
    here: dict[str, list[Box]] = {}
    for layer, box in shapes.twice:
        if _away(plan.box, *_centre(box)) * scale < 1:
            here.setdefault(layer, []).append(box)
    for layer, boxes in here.items():
        many = f"{len(boxes)} lines are" if len(boxes) > 1 else "A line is"
        found.append(
            (
                "DRAWN-TWICE",
                f"{many} drawn twice, exactly on top of each other, on layer {layer}.",
                max(boxes, key=lambda b: b[2] - b[0] + b[3] - b[1]),
            )
        )
    return found


def _site(plan: Plan, plots, shapes: Shapes, scale: float) -> None:
    """The plot, the building in it, the road side and the letter N that belong to this plan."""
    mine = [(b, r) for b, r in plots if _holds(b, plan.box, 0.5 / scale)]
    reach = 12 / scale
    norths = [t for t in shapes.texts if re.fullmatch(r"n|north|true north", t[1].strip(), re.I) and _away(plan.box, t[2], t[3]) < reach]
    if norths:
        _, _, x, y, height = min(norths, key=lambda t: _away(plan.box, t[2], t[3]))
        pad = max(height * 6, 1.5 / scale)
        plan.north = (x - pad, y - pad, x + pad, y + pad)
    if not mine:
        return
    if len({tuple(round(v, 2) for v in b) for b, _ in mine}) > 1:
        plan.plot_why = "More than one shape could be the plot."
        return
    if mine[0][1] is None:
        plan.plot_why = "The plot is not a simple rectangle."
        return
    plan.plot = plot = mine[0][1]
    named = [_join([(*q, *q) for q in p]) for k, p in shapes.loops if k == "building"]
    named = [b for b in named if _holds(plot, b, 0.001 / scale)]
    # A room outside the main walls is part of the house too, but a terrace or a parking space is not.
    indoor = [r.box for r in plan.rooms if r.area and (r.kind not in ("open", "other") or re.search(r"\broom\b", r.name, re.I))]
    indoor = [b for b in indoor if _holds(plot, b, 0.001 / scale)]
    if named:
        plan.building = _join(named + indoor)
    else:
        walls = [(min(s[0], s[2]), min(s[1], s[3]), max(s[0], s[2]), max(s[1], s[3])) for s in shapes.lines.get("wall", [])]
        walls = [b for b in walls if _holds(plot, b, 0.001 / scale)]
        if walls:
            plan.building, plan.building_from_walls = _join(walls + indoor), True
    roads = [((s[0] + s[2]) / 2, (s[1] + s[3]) / 2) for s in shapes.lines.get("road", [])]
    roads += [(t[2], t[3]) for t in shapes.texts if len(t[1]) <= 70 and re.search(r"\b(road|street|lane)\b", t[1], re.I)]
    sides: dict[str, float] = {}
    for x, y in roads:
        outside = {"left": plot[0] - x, "right": x - plot[2], "bottom": plot[1] - y, "top": y - plot[3]}
        side = max(outside, key=outside.get)
        if 0 <= outside[side] <= reach:
            sides[side] = min(outside[side], sides.get(side, reach))
    near = [s for s, far in sides.items() if far <= min(sides.values()) + 3 / scale]  # a note further away may mention the road too
    plan.road = near[0] if len(near) == 1 else "many" if near else None
