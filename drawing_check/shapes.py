"""Reads the lines, arcs and words of a CAD drawing, each with what its layer name says it is."""

import math
import re
from dataclasses import dataclass, field

from ezdxf import bbox, path, units

from .models import Box
from .words import is_label, layer_kind, tidy


class TooBig(Exception):
    """A drawing with more shapes than this tool can read in a reasonable time."""


@dataclass
class Shapes:
    """Everything in one layout, sorted by what it is."""

    lines: dict[str, list] = field(default_factory=dict)  # kind -> (x1, y1, x2, y2)
    arcs: list = field(default_factory=list)  # kind, x, y, radius, start angle, end angle
    texts: list = field(default_factory=list)  # kind, text, x, y, height
    loops: list = field(default_factory=list)  # kind, corner points of a closed shape
    open: list = field(default_factory=list)  # kind, corner points of a shape that was not closed
    twice: list = field(default_factory=list)  # layer, box of a line that lies exactly on top of the same line
    layered: bool = False  # a CAD file has layers, a PDF has none
    unread: int = 0  # shapes that are broken in the file
    layer_0: set = field(default_factory=set)  # lines on layer 0 that are not part of a block

    def add(self, kind: str, points, closed: bool = False) -> None:
        points = [(float(p[0]), float(p[1])) for p in points]
        pairs = zip(points, points[1:] + points[:1] if closed else points[1:])
        self.lines.setdefault(kind, []).extend((*a, *b) for a, b in pairs)
        if closed and len(points) >= 4:
            self.loops.append((kind, points))
        elif len(points) >= 4:
            self.open.append((kind, points))

    def join_words(self) -> None:
        """MASTER and BATH, written as two texts under each other, are one name."""
        words = [t for t in self.texts if re.fullmatch(r"[A-Za-z.&/ ]{2,14}", t[1].strip()) and t[4] > 0]
        for upper in words:
            for lower in words:
                if upper is lower or upper not in self.texts or lower not in self.texts:
                    continue
                down = upper[3] - lower[3]
                if (
                    0.8 * lower[4] < down < 2.2 * lower[4]
                    and abs(upper[2] - lower[2]) < 2 * lower[4]
                    and abs(upper[4] - lower[4]) < 0.2 * lower[4]
                ):
                    self.texts.remove(lower)
                    self.texts[self.texts.index(upper)] = (
                        upper[0],
                        f"{upper[1].strip()} {lower[1].strip()}",
                        (upper[2] + lower[2]) / 2,
                        (upper[3] + lower[3]) / 2,
                        upper[4],
                    )
                    break

    def drop_text_boxes(self) -> None:
        """A box drawn around a word is not a room."""
        boxes = set()
        for kind, points in self.loops:
            b = rectangle(points) if kind in ("plain", "wall") else None
            if b and any(b[0] < x < b[2] and b[1] < y < b[3] and b[3] - b[1] < 6 * height for _, _, x, y, height in self.texts):
                boxes.update((*p, *q) for p, q in zip(points, points[1:] + points[:1]))
        if boxes:
            self.lines = {k: [s for s in v if s not in boxes] for k, v in self.lines.items()}


def rectangle(points) -> Box | None:
    xs, ys = {round(p[0], 3) for p in points}, {round(p[1], 3) for p in points}
    return (min(xs), min(ys), max(xs), max(ys)) if len(points) == 4 and len(xs) == len(ys) == 2 else None


def read_shapes(layout) -> Shapes:
    """Every shape on one sheet, with blocks taken apart and hidden layers left out."""
    reader = _Reader(layout.doc)
    reader.walk(layout)
    reader.out.join_words()
    reader.out.drop_text_boxes()
    return reader.out


class _Reader:
    """Walks through a CAD sheet. Each kind of shape has its own small method."""

    def __init__(self, doc):
        self.doc, self.out, self.left, self.before = doc, Shapes(layered=True), MOST_SHAPES, set()
        self.hidden = {layer.dxf.name.lower() for layer in doc.layers if layer.is_off() or layer.is_frozen()}
        self.read = {
            "INSERT": self._block,
            "TEXT": self._text,
            "MTEXT": self._text,
            "LINE": self._line,
            "ARC": self._arc,
            "LWPOLYLINE": self._polyline,
            "POLYLINE": self._polyline,
            "ELLIPSE": self._curve,
            "SPLINE": self._curve,
        }

    def walk(self, entities, layer: str = "", block: str = "", depth: int = 0) -> None:
        for entity in entities:
            self.left -= 1
            if self.left < 0:
                raise TooBig("This drawing is too big for this tool.")
            own = entity.dxf.get("layer", "0")
            name = layer if own == "0" and layer else own  # layer 0 inside a block means the layer of the block
            read = self.read.get(entity.dxftype())
            if not read or name.lower() in self.hidden or entity.dxf.get("invisible", 0):
                continue
            kind = layer_kind(name, block)
            if kind in ("plain", "wall") and entity.dxftype() in CAN_BE_DASHED and DASHED.search(_linetype(entity, name, self.doc)):
                continue  # a beam above, an axis or something hidden, not a wall
            try:
                read(entity, kind, name, block, depth)
            except (AttributeError, TypeError, ValueError, ZeroDivisionError):
                self.out.unread += 1  # one broken shape must not stop the whole check, but it is reported

    def _block(self, entity, kind, name, block, depth) -> None:
        if entity.dxf.name.upper().startswith("*D"):  # the picture of a dimension
            return
        if re.search(r"north", entity.dxf.name, re.I):
            self.out.texts.append(("symbol", "N", entity.dxf.insert.x, entity.dxf.insert.y, 0))
        for a in entity.attribs:
            self.out.texts.append((kind, a.dxf.text, a.dxf.insert.x, a.dxf.insert.y, a.dxf.height))
        if depth < 5:
            named = entity.dxf.name if layer_kind("", entity.dxf.name) != "plain" else block
            self.walk(entity.virtual_entities(), name, named, depth + 1)

    def _text(self, entity, kind, name, block, depth) -> None:
        plain = entity.dxftype() == "TEXT"
        words = entity.dxf.text if plain else entity.plain_text()
        if words.strip():
            height = entity.dxf.height if plain else entity.dxf.char_height
            self.out.texts.append((kind, tidy(words), *_middle(entity), height))

    def _line(self, entity, kind, name, block, depth) -> None:
        ends = [entity.dxf.start, entity.dxf.end]
        self.out.add(kind, ends)
        if depth == 0:
            self._remember(kind, name, ends)

    def _arc(self, entity, kind, name, block, depth) -> None:
        d = entity.dxf
        self.out.arcs.append((kind, d.center.x, d.center.y, d.radius, d.start_angle, d.end_angle))

    def _polyline(self, entity, kind, name, block, depth) -> None:
        pieces = list(entity.virtual_entities())
        if not pieces or any(p.dxftype() != "LINE" for p in pieces):
            self.walk(pieces, name, block, depth + 1)
            return
        ends = [pieces[0].dxf.start] + [p.dxf.end for p in pieces]
        closed = ends[0].isclose(ends[-1], abs_tol=1e-6)
        self.out.add(kind, ends[:-1] if closed else ends, closed)
        if depth == 0:
            self._remember(kind, name, ends, closed)

    def _curve(self, entity, kind, name, block, depth) -> None:
        self.out.add(kind, list(path.make_path(entity).flattening(entity.dxf.get("radius", 1) / 50 or 0.1, 8)))

    def _remember(self, kind: str, name: str, points: list, closed: bool = False) -> None:
        """Notes the lines that are drawn directly on the sheet, to find the ones that are there twice."""
        if name == "0" and len(points) == 2:
            self.out.layer_0.add(tuple(float(v) for p in points for v in (p.x, p.y)))
        same = [(round(p.x, 4), round(p.y, 4)) for p in points]
        if kind not in ("wall", "door", "window", "stair", "room", "plot") or len(set(same)) < 2:
            return
        key = name, closed, min(tuple(same), tuple(reversed(same)))
        if key in self.before:
            xs, ys = zip(*same)
            self.out.twice.append((name, (min(xs), min(ys), max(xs), max(ys))))
        self.before.add(key)


MOST_SHAPES = 400_000
CAN_BE_DASHED = ("LINE", "LWPOLYLINE", "POLYLINE", "ARC")
DASHED = re.compile(r"dash|hidden|cent|dot|phantom|divide|border", re.I)


def _linetype(entity, layer: str, doc) -> str:
    own = entity.dxf.get("linetype", "BYLAYER")
    if own.upper() not in ("BYLAYER", "BYBLOCK"):
        return own
    return doc.layers.get(layer).dxf.linetype if doc.layers.has_entry(layer) else ""


def _middle(text) -> tuple[float, float]:
    if text.dxftype() == "MTEXT":  # a box of text often has empty lines and a lot of empty space, so only the words count
        lines = text.plain_text(split=True)
        full = [i for i, line in enumerate(lines) if line.strip()]
        height, across, down = text.dxf.char_height, (text.dxf.attachment_point - 1) % 3, (text.dxf.attachment_point - 1) // 3
        width = max(len(lines[i].strip()) for i in full) * height * 0.7
        first, last = full[0], full[-1] + 1
        x = {0: width / 2, 1: 0, 2: -width / 2}[across]
        y = (len(lines) * down / 2 - (first + last) / 2) * height * 1.6
        turn = math.radians(text.get_rotation())
        return text.dxf.insert.x + x * math.cos(turn) - y * math.sin(turn), text.dxf.insert.y + x * math.sin(turn) + y * math.cos(turn)
    box = bbox.extents([text], fast=True)
    return (box.center.x, box.center.y) if box.has_data else (text.dxf.insert.x, text.dxf.insert.y)


def door_arcs(shapes: Shapes) -> list:
    turns = [a for a in shapes.arcs if 40 <= (a[5] - a[4]) % 360 <= 110]
    on_doors = [a for a in turns if a[0] == "door"]
    return on_doors or [a for a in turns if a[0] in ("plain", "wall")]


def find_scale(doc, shapes: Shapes) -> tuple[float, str]:
    """How many metres one drawing unit is. The unit in the file is often wrong, so the door swings must agree with it."""
    radii = [a[3] for a in door_arcs(shapes)]
    spots = [(t[2], t[3]) for t in shapes.texts if is_label(t[1])]
    nearest = sorted(min(math.dist(a, b) for b in spots if b is not a) for a in spots) if len(spots) >= 3 else []
    apart = nearest[len(nearest) // 2] if nearest else None  # how far a room name is from the next one
    likely = lambda s: not apart or 0.8 <= apart * s <= 12
    fit = lambda s: sum(0.55 <= r * s <= 1.35 for r in radii) if likely(s) else 0  # the other curves are furniture
    stated = units.conversion_factor(doc.units, units.M) if doc.header.get("$INSUNITS", 0) else None
    if stated and likely(stated) and (len(radii) < 2 or fit(stated) >= 2):
        return stated, ""
    names = {0.001: "millimetres", 0.01: "centimetres", 0.0254: "inches", 0.3048: "feet", 1.0: "metres"}
    best, second = sorted(names, key=fit, reverse=True)[:2]
    if fit(best) >= 2 and fit(best) >= 2 * fit(second):
        why = "The file does not state its units" if not stated else "The units stated in the file do not fit the drawing"
        return best, f"{why}. The door swings only make sense in {names[best]}, so that was used."
    if stated:
        return stated, ""
    raise ValueError("The drawing does not say which units it uses.")
