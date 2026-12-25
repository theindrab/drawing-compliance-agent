"""Reads one page of a PDF or a picture: the words, the lines, and how big things really are.

A PDF does not say its scale in a way a program can use, so it is worked out from the sizes written on the page.
"""

import ctypes
import math
import re
from collections import Counter
from functools import lru_cache

import numpy as np
import pypdfium2
import pypdfium2.raw as pdfium

from .rooms import find_rooms
from .shapes import Shapes, door_arcs
from .words import feet_or_metres, is_label, tidy

SHORT = 5  # points; shorter bits are letters, dashes or hatching


def read_page(page: pypdfium2.PdfPage) -> tuple[Shapes, bool]:
    """The page as shapes, in points, and True when the words had to be read from the picture."""
    shapes = Shapes()
    pieces = _paths(page)
    widths = sorted(w for w, _, _, _ in pieces if w)
    thick = max(widths[len(widths) // 2] * 1.8, 0.6) if widths else math.inf
    for width, filled, lines, arcs in pieces:
        points = np.array([p for s in lines for p in (s[:2], s[2:])] or [(0, 0)])
        if max(points.max(0) - points.min(0)) < SHORT and not arcs:
            continue
        kind = "wall" if width >= thick or filled else "plain"
        shapes.lines.setdefault(kind, []).extend(lines)
        shapes.arcs += [(kind, *a) for a in arcs]
        if len(lines) == 4:
            shapes.loops.append((kind, [s[:2] for s in lines]))
    words = page.get_textpage()
    for i in range(words.count_rects()):
        left, bottom, right, top = words.get_rect(i)
        text = words.get_text_bounded(left, bottom, right, top).strip()
        if text:
            shapes.texts.append(("text", tidy(text), (left + right) / 2, (bottom + top) / 2, min(top - bottom, right - left)))
    if from_picture := sum(is_label(t[1]) for t in shapes.texts) < 2:
        scale = min(200 / 72, 4000 / max(page.get_size()))
        high = page.get_height()
        shapes.texts = [
            (k, t, x / scale, high - y / scale, h / scale) for k, t, x, y, h in read_words(page.render(scale=scale).to_pil().convert("RGB"))
        ] or shapes.texts
    _join_lines(shapes)
    shapes.drop_text_boxes()
    return shapes, from_picture


def _paths(page) -> list:
    """Every drawn path as line width, is it a dark filled shape, its lines, and its door swings."""
    found = []
    for n, item in enumerate(page.get_objects(filter=[pdfium.FPDF_PAGEOBJ_PATH], max_depth=8)):
        if n > 150_000:
            raise ValueError("This PDF page is too big for this tool.")
        fill, stroke = ctypes.c_int(), ctypes.c_int()
        pdfium.FPDFPath_GetDrawMode(item, fill, stroke)
        colour = [ctypes.c_uint() for _ in range(4)]
        dark = False
        if fill.value and pdfium.FPDFPageObj_GetFillColor(item, *colour):
            dark = sum(c.value for c in colour[:3]) < 560 and colour[3].value > 100
        if not stroke.value and not dark:
            continue
        m = item.get_matrix()
        width = ctypes.c_float()
        pdfium.FPDFPageObj_GetStrokeWidth(item, width)
        place = lambda x, y: (m.a * x + m.c * y + m.e, m.b * x + m.d * y + m.f)
        lines, arcs, curve = [], [], []
        start = last = (0.0, 0.0)
        x, y = ctypes.c_float(), ctypes.c_float()
        for i in range(pdfium.FPDFPath_CountSegments(item)):
            segment = pdfium.FPDFPath_GetPathSegment(item, i)
            kind = pdfium.FPDFPathSegment_GetType(segment)
            pdfium.FPDFPathSegment_GetPoint(segment, x, y)
            point = place(x.value, y.value)
            if kind == pdfium.FPDF_SEGMENT_MOVETO:
                arcs += _arc(curve)
                start, curve = point, []
            elif kind == pdfium.FPDF_SEGMENT_LINETO:
                lines.append((*last, *point))
            elif kind == pdfium.FPDF_SEGMENT_BEZIERTO:
                curve = curve or [last]
                curve.append(point)
            if pdfium.FPDFPathSegment_GetClose(segment) and math.dist(point, start) > 1e-6:
                lines.append((*point, *start))
            last = point
        arcs += _arc(curve)
        if stroke.value or dark:
            found.append((width.value * math.sqrt(abs(m.a * m.d - m.b * m.c)) if stroke.value else 0, dark, lines, arcs))
    return found


def _arc(points) -> list:
    """A quarter circle, when that is what these curves are: centre, radius and the two angles."""
    if len(points) < 4 or (len(points) - 1) % 3:
        return []
    ends = points[::3]
    samples = [
        tuple((p[k] + 3 * a[k] + 3 * b[k] + q[k]) / 8 for k in (0, 1))
        for p, a, b, q in zip(points[::3], points[1::3], points[2::3], points[3::3])
    ]
    on = np.array(ends + samples)
    solved, *_ = np.linalg.lstsq(np.c_[2 * on, np.ones(len(on))], (on**2).sum(1), rcond=None)
    centre = solved[:2]
    radius = math.sqrt(max(solved[2] + centre @ centre, 0))
    if not SHORT < radius < 500 or np.abs(np.hypot(*(on - centre).T) - radius).max() > 0.02 * radius:
        return []
    first, last = (math.degrees(math.atan2(p[1] - centre[1], p[0] - centre[0])) for p in (ends[0], ends[-1]))
    middle = math.degrees(math.atan2(samples[0][1] - centre[1], samples[0][0] - centre[0]))
    if (middle - first) % 360 > (last - first) % 360:
        first, last = last, first
    return [(float(centre[0]), float(centre[1]), radius, first, last)]


def _join_lines(shapes: Shapes) -> None:
    """Door swings are often drawn as many tiny lines. Those stay out, and so do bits that are only decoration."""
    for kind, lines in shapes.lines.items():
        shapes.lines[kind] = [s for s in lines if math.dist(s[:2], s[2:]) > 0.5]


# ---------- how big is one point? ----------


def find_scale(shapes: Shapes) -> tuple[float, str]:
    """Metres in one point, and where that comes from. Two sources must agree, or many of one kind."""
    radii = [a[3] for a in door_arcs(shapes)]
    fits = lambda s: len(radii) < 2 or sum(0.55 <= r * s <= 1.35 for r in radii) >= 2  # some curves are furniture
    votes = _dimension_votes(shapes)
    if votes:
        best, count = max(((v, sum(abs(o / v - 1) < 0.01 for o in votes)) for v in votes), key=lambda p: p[1])
        close = [v for v in votes if abs(v / best - 1) < 0.01]
        if count >= 5 or count >= 3 and fits(best):
            return sum(close) / count, f"The scale was worked out from {count} dimensions written on the page."
    written = _written_scale(shapes)
    guesses = [written] if written and fits(written) else []
    common = Counter(round(r) for r in radii).most_common(3)
    guesses += [size / r for r, times in common if times >= 2 for size in (0.85, 0.75, 0.95)]
    for guess in guesses:
        rooms, *_ = find_rooms(shapes, guess)
        ratios = [
            math.sqrt(r.written[0] * r.written[1] / r.area)
            for r in rooms
            if r.area and r.written and abs(_shape(r.written) / _shape((r.box[2] - r.box[0], r.box[3] - r.box[1])) - 1) < 0.04
        ]
        for ratio in sorted(ratios):
            same = [r for r in ratios if abs(r / ratio - 1) < 0.02]
            if len(same) >= 2 and fits(guess * ratio):
                return guess * sum(same) / len(same), f"The scale was worked out from the sizes written in {len(same)} rooms."
    if written and len(radii) >= 2 and fits(written):
        return written, "The scale written on the page was used. The door swings agree with it."
    raise ValueError(
        "The scale of this page could not be worked out, so nothing was measured on it. Only sizes written in the rooms were checked."
    )


def _shape(size) -> float:
    return max(size) / max(min(size), 1e-9)


def _dimension_votes(shapes: Shapes) -> list[float]:
    """Compares each written dimension with the lines right next to it."""
    lines = [s for k in shapes.lines for s in shapes.lines[k]]
    flat = np.array([(min(a, c), max(a, c), b) for a, b, c, d in lines if abs(b - d) < 0.3 and abs(a - c) > SHORT] or [(0, 0, -1e9)])
    tall = np.array([(min(b, d), max(b, d), a) for a, b, c, d in lines if abs(a - c) < 0.3 and abs(b - d) > SHORT] or [(0, 0, -1e9)])
    votes = []
    for _, text, x, y, height in shapes.texts:
        value = feet_or_metres(text)
        if not value:
            continue
        reach = max(height, 4) * 2
        options = set()
        for group, along, across in ((flat, x, y), (tall, y, x)):
            near = group[np.abs(group[:, 2] - across) < reach]
            over = near[(near[:, 0] < along) & (near[:, 1] > along)]
            options.update((over[:, 1] - over[:, 0]).round(2).tolist())
            left, right = near[near[:, 1] <= along], near[near[:, 0] >= along]
            if len(left) and len(right):  # the line stops for the words and goes on after them
                a, b = left[left[:, 1].argmax()], right[right[:, 0].argmin()]
                if abs(a[2] - b[2]) < 0.5:
                    options.add(round(float(b[1] - a[0]), 2))
        votes += {round(value / o, 7) for o in options if o > SHORT}
    return votes


def _written_scale(shapes: Shapes) -> float | None:
    """1:100, or 1/4" = 1'-0". Only right when the page has its real paper size, so it is never used alone."""
    found = set()
    for _, text, *_ in shapes.texts:
        if m := re.search(r"\b1\s*:\s*(20|25|40|50|75|100|125|150|200|250|500)\b", text):
            found.add(int(m[1]))
        elif m := re.search(r"(\d+)/(\d+)\s*\"\s*=\s*1\s*'", text):
            found.add(12 * int(m[2]) / int(m[1]))
    return found.pop() * 0.0254 / 72 if len(found) == 1 else None


# ---------- words in a picture ----------


@lru_cache
def _reader():
    from rapidocr_onnxruntime import RapidOCR  # open source, runs on this computer

    return RapidOCR()


def read_words(image) -> list:
    """The words in a picture as kind, text, middle and height in pixels. A big picture is read in overlapping parts."""
    part, step = 1600, 1400
    found = []
    for top in range(0, max(image.height - (part - step), 1), step):
        for left in range(0, max(image.width - (part - step), 1), step):
            lines, _ = _reader()(np.array(image.crop((left, top, min(left + part, image.width), min(top + part, image.height)))))
            for corners, text, sure in lines or []:
                xs, ys = [p[0] + left for p in corners], [p[1] + top for p in corners]
                x, y, height = sum(xs) / 4, sum(ys) / 4, min(max(ys) - min(ys), max(xs) - min(xs))
                twin = next((f for f in found if abs(f[2] - x) < height * 2 and abs(f[3] - y) < height * 0.6), None)
                if float(sure) >= 0.6 and not (twin and len(twin[1]) >= len(text)):
                    if twin:
                        found.remove(twin)
                    found.append(("text", tidy(text), x, y, height))
    return found
