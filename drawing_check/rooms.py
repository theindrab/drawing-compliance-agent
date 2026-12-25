"""Finds and measures rooms, doors and stairs. Plain code, no AI.

1. The walls are painted on a fine grid, 1 cm per cell, and door openings are closed.
2. Each room name is a drop of ink. It flows until it meets walls, and that is the room.
"""

import math
from collections import Counter
from dataclasses import dataclass, field

import cv2
import numpy as np

from .models import Box
from .shapes import Shapes, door_arcs
from .words import is_label, room_kind, room_name, written_size

CELL = 0.01  # metres
MAX_CELLS = 7000  # a bigger area gets a coarser grid, so it still fits in the memory
OPENING = 1.35  # a gap between two walls up to this wide is a door opening
CRACK = 0.4  # and up to this wide it is a wall that was not drawn to the end
WINDOW = 4.0
WALL = 0.45  # an opening is only as deep as a wall
OPEN_END = 0.3  # an outline with a gap up to this wide was meant to be closed


@dataclass
class Room:
    name: str
    kind: str | None
    box: Box
    area: float | None = None  # metres; None when it could not be measured
    width: float | None = None
    exact: bool = False  # True for a simple rectangle
    sure: bool = True  # False when furniture lines could not be told from walls, so the room may be bigger
    written: tuple[float, float] | None = None  # the size written in the room, in metres
    why: str = ""  # why it could not be measured
    parts: list[str | None] = field(default_factory=list)  # for an open space: the kinds of rooms in it
    gap: float | None = None  # metres; the outline was drawn, but it does not close
    dividers: list = field(default_factory=list)  # lines from wall to wall that are not on a wall layer, and were taken as walls
    windows: float | None = None  # metres; the width of all windows in its walls. None when it was not looked for


@dataclass
class Door:
    width: float
    box: Box
    rooms: list[Room] = field(default_factory=list)
    tip: tuple[float, float] | None = None  # where the leaf ends when it is closed


class Grid:
    """A piece of the drawing, painted cell by cell."""

    def __init__(self, box: Box, scale: float):
        self.box, self.scale = box, scale
        side = max(box[2] - box[0], box[3] - box[1]) * scale
        self.cell = max(CELL, side / MAX_CELLS)  # metres
        self.per = scale / self.cell  # cells for one drawing unit
        self.shape = int((box[3] - box[1]) * self.per) + 3, int((box[2] - box[0]) * self.per) + 3

    def at(self, x, y) -> tuple[float, float]:
        return (x - self.box[0]) * self.per + 1, (y - self.box[1]) * self.per + 1

    def back(self, col, row) -> tuple[float, float]:
        return (col - 1) / self.per + self.box[0], (row - 1) / self.per + self.box[1]

    def paint(self, image, lines, value=255):
        for x1, y1, x2, y2 in lines:
            if max(x1, x2) < self.box[0] or min(x1, x2) > self.box[2] or max(y1, y2) < self.box[1] or min(y1, y2) > self.box[3]:
                continue
            (a, b), (c, d) = self.at(x1, y1), self.at(x2, y2)
            cv2.line(image, (round(a), round(b)), (round(c), round(d)), value, 1)

    def value(self, image, x, y) -> int:
        c, r = (round(v) for v in self.at(x, y))
        return int(image[r, c]) if 0 <= r < image.shape[0] and 0 <= c < image.shape[1] else 0


def _close_openings(walls: np.ndarray, cell: float, widest: float, thin: np.ndarray) -> None:
    """Joins two wall ends that face each other. A narrow room is deeper than a wall, so it stays open.

    thin: all other lines. When they run across a gap in a wall from end to end, it is a window."""
    for turned, others in ((walls, thin), (walls.T, thin.T)):
        points = cv2.findNonZero(np.ascontiguousarray(turned))
        if points is None:
            return
        cols, rows = points.reshape(-1, 2).T
        gaps = np.diff(cols) * cell
        found = np.flatnonzero((np.diff(rows) == 0) & (gaps >= 0.03) & (gaps <= WINDOW))
        open_runs: dict[tuple[int, int], list[int]] = {}  # the two ends of a gap -> its first and last row
        done = []
        for r, a, b in zip(rows[found].tolist(), cols[found].tolist(), cols[found + 1].tolist()):
            before = next(
                (k for da in (0, -1, 1) for db in (0, -1, 1) if (k := (a + da, b + db)) in open_runs and open_runs[k][1] >= r - 1), None
            )
            top = open_runs.pop(before)[0] if before else r
            if (a, b) in open_runs:
                done.append(((a, b), open_runs[a, b]))
            open_runs[a, b] = [top, r]
        for (a, b), (top, bottom) in done + list(open_runs.items()):
            if (bottom - top) * cell > WALL:
                continue
            if (b - a) * cell <= widest or bottom - top >= 5 and others[top + 1 : bottom, a + 1 : b].any(0).mean() > 0.9:
                turned[top, a:b] = turned[bottom, a:b] = 255


def _measure(mask: np.ndarray, corner: tuple[int, int], grid: Grid, lines_x: np.ndarray, lines_y: np.ndarray):
    """The box, area and width of one room, from its cells. A simple rectangle takes its size from the wall lines, so it is exact."""
    padded = cv2.copyMakeBorder(mask, 12, 12, 12, 12, cv2.BORDER_CONSTANT)
    whole = cv2.morphologyEx(padded, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))  # an open door leaf is not a wall
    edges, tree = cv2.findContours(whole, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    for edge, level in zip(edges, tree.reshape(-1, 4)):
        if level[3] >= 0 and cv2.contourArea(edge) * grid.cell**2 < 4:  # a table in the middle of the room is part of the room
            cv2.drawContours(whole, [edge], -1, 1, cv2.FILLED)
    reach = 2 * float(cv2.distanceTransform((whole > 0).astype(np.uint8), cv2.DIST_L2, 5).max())
    side = max(int(min(1.4 / grid.cell, 0.85 * reach)), 1)
    main = cv2.morphologyEx(whole, cv2.MORPH_OPEN, np.ones((side, side), np.uint8))  # without the recess of a door or a window
    if (main > 0).sum() >= 0.96 * (whole > 0).sum():
        whole = main
    rows, cols = np.flatnonzero(whole.any(1)), np.flatnonzero(whole.any(0))
    top, bottom, left, right = rows[0], rows[-1], cols[0], cols[-1]
    full = int((whole > 0).sum())
    to_x, to_y = corner[0] - 12, corner[1] - 12
    x1, y1 = grid.back(left - 1 + to_x, top - 1 + to_y)  # the wall lines are one cell outside the room
    x2, y2 = grid.back(right + 1 + to_x, bottom + 1 + to_y)
    near = 2.5 / grid.per
    snap = lambda v, known: float(known[i]) if len(known) and abs(known[i := int(np.abs(known - v).argmin())] - v) <= near else v
    x1, x2, y1, y2 = snap(x1, lines_x), snap(x2, lines_x), snap(y1, lines_y), snap(y2, lines_y)
    wide, high = (x2 - x1) * grid.scale, (y2 - y1) * grid.scale
    exact = full >= 0.985 * (bottom - top + 1) * (right - left + 1)
    if exact:
        return (x1, y1, x2, y2), float(wide * high), float(min(wide, high)), True
    edges, _ = cv2.findContours(whole, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    edge = max(edges, key=cv2.contourArea)
    filled = cv2.drawContours(np.zeros_like(whole), [edge], -1, 1, cv2.FILLED)
    holes = int((filled > 0).sum()) - full  # another room in the middle is not part of this one
    area = (cv2.contourArea(edge) + cv2.arcLength(edge, True) - max(holes, 0)) * grid.cell**2
    width = 2 * float(cv2.distanceTransform((whole > 0).astype(np.uint8), cv2.DIST_L2, 5).max()) * grid.cell
    return (x1, y1, x2, y2), area, width, False


def _straight(lines, axis: int) -> np.ndarray:
    a, b = (0, 2) if axis == 0 else (1, 3)
    return np.array(
        sorted({(s[a] + s[b]) / 2 for s in lines if abs(s[a] - s[b]) < 1e-3 * (1 + abs(s[1 - a] - s[3 - a if axis == 0 else 2]))})
    )


def _windows(points: list[tuple[float, float]], scale: float) -> list[Box]:
    """Room names that are far from all others belong to another piece of the drawing. Each piece gets its own grid."""
    pad = 14 / scale
    return [
        (min(x for x, _ in g) - pad, min(y for _, y in g) - pad, max(x for x, _ in g) + pad, max(y for _, y in g) + pad)
        for g in _groups(points, 20 / scale)
    ]


def _groups(points: list[tuple[float, float]], near: float) -> list[list[tuple[float, float]]]:
    groups: list[list] = []
    for p in points:
        touching = [g for g in groups if any(abs(p[0] - q[0]) < near and abs(p[1] - q[1]) < near for q in g)]
        groups = [g for g in groups if g not in touching] + [[p] + [q for g in touching for q in g]]
    return groups


def _hinges(arcs) -> list:
    """Each swing as (radius, hinge, first end, second end). One of the two ends is where the door closes."""
    found = []
    for _, x, y, r, a, b in arcs:
        ends = [(x + r * math.cos(math.radians(t)), y + r * math.sin(math.radians(t))) for t in (a, b)]
        found.append((r, (x, y), *ends))
    return found


def _drawn_rooms(shapes: Shapes, scale: float) -> tuple[list[Room], set[int]]:
    """Rooms somebody drew as closed shapes on a layer for rooms. The text inside is the name."""
    rooms, used = [], set()
    gap_of = lambda p: math.dist(p[0], p[-1]) * scale
    almost = [(k, p) for k, p in shapes.open if k == "room" and gap_of(p) <= OPEN_END]
    for kind, points in shapes.loops + almost:
        if kind != "room":
            continue
        gap = gap_of(points) if any(points is p for _, p in almost) else None
        if gap and any(
            abs(points[0][i] - points[-1][i]) < 1e-6 and abs(points[0][i] - points[1 if j else -2][i]) < 1e-6
            for i in (0, 1)
            for j in (0, 1)
        ):
            points = points[:-1]  # the loose end lies on the first side, so the corner before it is the last real one
        outline = np.array(points, np.float64)
        origin = outline.min(0)
        test = ((outline - origin) * scale * 1000).astype(np.float32)
        inside = [
            i
            for i, t in enumerate(shapes.texts)
            if t[0] != "furniture"
            and cv2.pointPolygonTest(test, tuple(float(v) for v in (np.array(t[2:4]) - origin) * scale * 1000), False) >= 0
        ]
        named = [(i, room_name(shapes.texts[i][1])) for i in inside]
        named = sorted(((i, n) for i, n in named if n), key=lambda p: room_kind(p[1]) is None)
        used.update(inside)
        (x1, y1), (x2, y2) = outline.min(0), outline.max(0)
        name = named[0][1] if named else ""
        area = cv2.contourArea(test) / 1e6
        exact = len(points) == 4 and math.isclose(area, (x2 - x1) * (y2 - y1) * scale**2, rel_tol=1e-3)
        if exact:
            width = min(x2 - x1, y2 - y1) * scale
        else:
            grid = Grid((x1, y1, x2, y2), scale)
            mask = np.zeros((grid.shape[0] + 4, grid.shape[1] + 4), np.uint8)
            cv2.fillPoly(mask, [np.array([[round(v) + 1 for v in grid.at(*p)] for p in points], np.int32)], 1)
            width = 2 * float(cv2.distanceTransform(mask, cv2.DIST_L2, 5).max()) * grid.cell
        size = next((s for i in inside if (s := written_size(shapes.texts[i][1])) and room_name(shapes.texts[i][1]) in ("", name)), None)
        rooms.append(Room(name, room_kind(name) if name else None, (x1, y1, x2, y2), area, width, exact, True, size, gap=gap))
    return rooms, used


def find_rooms(shapes: Shapes, scale: float) -> tuple[list[Room], list[Door], list[Box]]:
    """Every room, every door, and the box around each group of walls."""
    drawn_rooms, used = _drawn_rooms(shapes, scale)
    rooms = list(drawn_rooms)
    labels = [t for i, t in enumerate(shapes.texts) if i not in used and t[0] != "furniture" and is_label(t[1])]
    arcs = _hinges(door_arcs(shapes))
    flat_doors = [] if arcs else shapes.lines.get("door", [])
    points = [(t[2], t[3]) for t in labels] + [((r.box[0] + r.box[2]) / 2, (r.box[1] + r.box[3]) / 2) for r in drawn_rooms]
    doors, blocks = [], []
    walls = [s for k in ("wall", "window", "building", "balcony") for s in shapes.lines.get(k, [])]
    others = shapes.lines.get("plain", [])
    leaves = [(*h, *e) for _, h, *ends in arcs for e in ends] + shapes.lines.get("door", []) + shapes.lines.get("room", [])
    for window in _windows(points, scale):
        grid = Grid(window, scale)
        inside = lambda x, y: window[0] <= x <= window[2] and window[1] <= y <= window[3]
        owner = np.zeros(grid.shape, np.int32)  # which room each cell belongs to
        here: list[Room] = []
        for room in sorted(
            (r for r in drawn_rooms if inside(r.box[0], r.box[1])), key=lambda r: -r.area
        ):  # small rooms can lie inside big ones
            here.append(room)
            (a, b), (c, d) = grid.at(room.box[0], room.box[1]), grid.at(room.box[2], room.box[3])
            owner[round(b) : round(d) + 1, round(a) : round(c) + 1] = len(here)
        pad = 13.9 / scale  # the space around the names, which can reach into the next piece
        waiting = [t for t in labels if window[0] + pad <= t[2] <= window[2] - pad and window[1] + pad <= t[3] <= window[3] - pad]
        thin = np.zeros(grid.shape, np.uint8)
        grid.paint(thin, others)
        merged = []
        # First trust the doors that are drawn. Then close every opening. Last, take every plain line as a wall too.
        for drawn, widest in ((walls, CRACK), (walls, OPENING), (walls + others, CRACK), (walls + others, OPENING)):
            if not waiting + merged or not drawn or (drawn is not walls and not others):
                continue
            paint = np.zeros(grid.shape, np.uint8)
            grid.paint(paint, drawn)
            if not paint.any():  # only text here, such as a table
                continue
            _close_openings(paint, grid.cell, widest, thin)
            dividers = _dividers(grid, paint, others) if drawn is walls and shapes.layered else []
            grid.paint(paint, dividers + leaves)
            waiting, merged = _flood(
                grid,
                paint,
                waiting + merged,
                labels,
                shapes,
                drawn + dividers,
                owner,
                here,
                last=widest == OPENING,
                sure=drawn is walls,
                dividers=dividers,
            )
        for text in waiting:  # named, but no walls around it
            size = size_near(text, shapes, labels)
            pad = max(text[4], 0.2 / scale) * 2
            here.append(
                Room(
                    room_name(text[1]),
                    room_kind(room_name(text[1])),
                    (text[2] - pad, text[3] - pad, text[2] + pad, text[3] + pad),
                    written=size,
                    why="its walls do not close around its name",
                )
            )
        rooms += [r for r in here if all(r is not old for old in rooms)]
        doors += [d for d in _place_doors(grid, arcs, flat_doors, owner, here, scale) if inside(d.box[0], d.box[1])]
        near = np.zeros(grid.shape, np.uint8)
        grid.paint(near, walls)
        near[owner > 0] = 255
        small = cv2.resize(near, None, fx=grid.cell / 0.1, fy=grid.cell / 0.1, interpolation=cv2.INTER_AREA)
        joined = cv2.dilate((small > 0).astype(np.uint8), np.ones((13, 13), np.uint8))  # 0.6 m on each side
        for x, y, w, h, _ in cv2.connectedComponentsWithStats(joined)[2][1:]:
            step = 0.1 / grid.cell
            (x1, y1), (x2, y2) = grid.back((x + 6) * step, (y + 6) * step), grid.back((x + w - 6) * step, (y + h - 6) * step)
            blocks.append(tuple(float(v) for v in (x1, y1, x2, y2)))
        lost = [
            r.box
            for r in here
            if not any(b[0] <= (r.box[0] + r.box[2]) / 2 <= b[2] and b[1] <= (r.box[1] + r.box[3]) / 2 <= b[3] for b in blocks)
        ]
        # Names without any walls we understand can still be a floor, with the sizes that are written on it.
        for group in _groups([((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in lost], 7 / scale):
            blocks.append((min(x for x, _ in group), min(y for _, y in group), max(x for x, _ in group), max(y for _, y in group)))
    return rooms, doors, blocks


def _dividers(grid: Grid, walls: np.ndarray, others: list) -> list:
    """Lines that run from wall to wall with real space on both sides. Somebody drew a wall on the wrong layer."""
    found = []
    for line in others:
        (a, b), (c, d) = grid.at(line[0], line[1]), grid.at(line[2], line[3])
        long = math.hypot(c - a, d - b)
        if long * grid.cell < 1.5:
            continue
        touches = lambda x, y: walls[max(round(y) - 5, 0) : round(y) + 6, max(round(x) - 5, 0) : round(x) + 6].any()
        if not (
            min(a, c) >= 0
            and max(a, c) < walls.shape[1]
            and min(b, d) >= 0
            and max(b, d) < walls.shape[0]
            and touches(a, b)
            and touches(c, d)
        ):
            continue
        free = lambda x, y: 0 <= round(y) < walls.shape[0] and 0 <= round(x) < walls.shape[1] and not walls[round(y), round(x)]
        along = [(a + (c - a) * t, b + (d - b) * t) for t in np.linspace(0.05, 0.95, 19)]
        if sum(free(x, y) for x, y in along) < 17:  # it lies on a wall
            continue
        across, deep = (-(d - b) / long, (c - a) / long), np.arange(0.1, 1.25, 0.1) / grid.cell
        if all(sum(all(free(x + way * across[0] * s, y + way * across[1] * s) for s in deep) for x, y in along) >= 10 for way in (1, -1)):
            found.append(line)  # a kitchen counter has no such space on one side
    return found


def _flood(grid, paint, waiting, labels, shapes, drawn, owner, here, last, sure, dividers=()) -> tuple[list, list]:
    """Fills the space around each name. Returns the names that leaked out, and unless this is the last try, those that share a space."""
    _, spaces, stats, _ = cv2.connectedComponentsWithStats((paint == 0).astype(np.uint8), connectivity=4)
    outside = set(np.unique(np.concatenate([spaces[0], spaces[-1], spaces[:, 0], spaces[:, -1]])).tolist()) | {0}
    lines_x, lines_y = _straight(drawn, 0), _straight(drawn, 1)
    groups: dict[int, list] = {}
    leaked, merged = [], []
    for text in waiting:
        space = grid.value(spaces, text[2], text[3])
        if space == 0:  # the name sits on a line
            step = 0.1 / grid.scale
            around = [grid.value(spaces, text[2] + dx * step, text[3] + dy * step) for dx in (-2, -1, 1, 2) for dy in (-2, -1, 1, 2)]
            space = Counter(s for s in around if s).most_common(1)[0][0] if any(around) else 0
        area = stats[space][4] * grid.cell**2
        if space in outside or not 0.6 <= area <= 400:
            leaked.append(text)
        else:
            groups.setdefault(space, []).append(text)
    for space, texts in groups.items():
        x, y, w, h, _ = stats[space]
        mask = (spaces[y : y + h, x : x + w] == space).astype(np.uint8)
        box, area, width, exact = _measure(mask, (x, y), grid, lines_x, lines_y)
        names = list(dict.fromkeys(room_name(t[1]) for t in texts))
        kinds = {room_kind(n) for n in names}
        sizes = [size_near(t, shapes, labels) for t in texts]
        if not last and (len(texts) > 1 or sizes[0] and abs(area - sizes[0][0] * sizes[0][1]) > 0.05 * area):
            merged += texts
            continue
        owner[y : y + h, x : x + w][mask > 0] = len(here) + 1
        if len(names) == 1 or kinds == {"habitable"}:
            beside = [
                s
                for s in dividers
                if box[0] - 0.05 / grid.scale <= (s[0] + s[2]) / 2 <= box[2] + 0.05 / grid.scale
                and box[1] - 0.05 / grid.scale <= (s[1] + s[3]) / 2 <= box[3] + 0.05 / grid.scale
            ]
            here.append(
                Room(" / ".join(names), kinds.pop(), box, area, width, exact, sure, sizes[0] if len(names) == 1 else None, dividers=beside)
            )
        else:  # no wall between them, so their own sizes cannot be measured
            here.append(Room(" / ".join(names[:3]), "open", box, parts=[room_kind(n) for n in names]))
            for t, name, size in zip(texts, (room_name(t[1]) for t in texts), sizes):
                pad = max(t[4], 0.2 / grid.scale) * 2
                here.append(
                    Room(
                        name,
                        room_kind(name),
                        (t[2] - pad, t[3] - pad, t[2] + pad, t[3] + pad),
                        written=size,
                        why="there is no wall between it and the next room",
                    )
                )
    return leaked, merged


def size_near(label, shapes: Shapes, labels) -> tuple[float, float] | None:
    """The size written in the label, or in a text close to it that is closer to this name than to any other."""
    if size := written_size(label[1]):
        return size
    reach = max(label[4], 1e-9) * 5
    best = None
    for t in shapes.texts:
        far = math.hypot(t[2] - label[2], t[3] - label[3])
        if far > reach or (best and far >= best[0]) or room_name(t[1]) or not (size := written_size(t[1])):
            continue
        if min(math.hypot(t[2] - l[2], t[3] - l[3]) for l in labels) >= far - 1e-6:
            best = far, size
    return best[1] if best else None


def window_width(room: Room, shapes: Shapes, scale: float) -> float:
    """How wide all windows in the walls of a room are together, in metres. Lines on top of each other count once."""
    x1, y1, x2, y2 = room.box
    reach, total = WALL / scale, 0.0
    for flat, wall, way in ((True, y1, -1), (True, y2, 1), (False, x1, -1), (False, x2, 1)):
        low, high = (x1, x2) if flat else (y1, y2)
        parts = []
        for a, b, c, d in shapes.lines.get("window", []):
            if not flat:
                a, b, c, d = b, a, d, c
            if abs(b - d) * scale < 0.02 and -0.1 / scale <= (b - wall) * way <= reach:
                start, end = max(min(a, c), low), min(max(a, c), high)
                if (end - start) * scale > 0.05:
                    parts.append((start, end))
        merged: list[list[float]] = []
        for start, end in sorted(parts):
            if merged and start <= merged[-1][1] + 0.1 / scale:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        total += sum(e - s for s, e in merged if (e - s) * scale >= 0.3)
    return total * scale


def _place_doors(grid, arcs, flat_doors, owner, here, scale) -> list[Door]:
    """A door stands between two rooms. The end of the swing that has different rooms on its two sides is the closed door."""

    def sides(a, b):
        middle, length = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), math.dist(a, b) or 1
        across = (-(b[1] - a[1]) / length, (b[0] - a[0]) / length)
        found = []
        for way in (1, -1):
            steps = (
                grid.value(owner, middle[0] + across[0] * way * d / scale, middle[1] + across[1] * way * d / scale)
                for d in (0.03, 0.1, 0.18, 0.26, 0.34)
            )
            found.append(next((s for s in steps if s), 0))
        return found

    doors = []
    for r, hinge, *ends in arcs:
        if not 0.4 <= r * scale <= 1.6:
            continue
        options = [(sides(hinge, e), e) for e in ends]
        clear = [o for o in options if o[0][0] != o[0][1]]
        both, end = max(clear or options, key=lambda o: sum(s > 0 for s in o[0]))
        if any(both):
            xs, ys = zip(hinge, *ends)
            ids = list(dict.fromkeys(s for s in both if s)) if clear else []
            doors.append(Door(r * scale, (min(xs), min(ys), max(xs), max(ys)), [here[i - 1] for i in ids], end))
    doors = _double_doors(doors, 0.12 / scale)
    for x1, y1, x2, y2 in flat_doors:
        if not 0.4 <= math.dist((x1, y1), (x2, y2)) * scale <= 1.6:
            continue
        both = sides((x1, y1), (x2, y2))
        doors.append(
            Door(
                math.dist((x1, y1), (x2, y2)) * scale,
                (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)),
                [here[i - 1] for i in dict.fromkeys(both) if i],
            )
        )
    return doors


def _double_doors(doors: list[Door], near: float) -> list[Door]:
    """Two leaves that meet in the middle are one door."""
    out: list[Door] = []
    for door in doors:
        other = next(
            (d for d in out if d.tip and math.dist(d.tip, door.tip) <= near and {id(r) for r in d.rooms} == {id(r) for r in door.rooms}),
            None,
        )
        if other:
            a, b = other.box, door.box
            other.width, other.tip = other.width + door.width, None
            other.box = min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])
        else:
            out.append(door)
    return out
