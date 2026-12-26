"""Opens a drawing and finds the floors in it. Every floor becomes its own picture, and remembers where each point landed."""

import logging
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import ezdxf
import matplotlib
import pypdfium2

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from ezdxf import bbox, recover
from ezdxf.addons import odafc
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from PIL import Image

from . import pdf
from .models import Box
from .plans import Plan, find_plans
from .rooms import Room
from .shapes import TooBig, find_scale, read_shapes
from .words import NOT_A_FLOOR, is_label, room_kind, room_name, written_size

MAX_SIDE = 2400  # pixels, so a huge sheet does not fill the memory
logging.getLogger("ezdxf").setLevel(logging.ERROR)


@dataclass
class Page:
    """One floor, or a whole sheet when no floor was found on it."""

    name: str
    image: Image.Image
    plan: Plan | None = None
    scale: float | None = None  # metres in one drawing unit; None when nothing can be measured here
    why: str = ""  # why nothing can be measured
    note: str = ""  # something a person must know about the sizes
    to_pixels: Callable[[Box], Box] | None = None
    draw: Callable[[Box], Image.Image] | None = None  # draws any other part of the sheet


@dataclass
class Drawing:
    pages: list[Page]
    left_out: list[str] = field(default_factory=list)
    lines: int = 0  # how much was read
    words: int = 0

    def count(self, shapes) -> None:
        self.lines += sum(len(s) for s in shapes.lines.values()) + len(shapes.arcs)
        self.words += len(shapes.texts)


def open_drawing(path: str | Path) -> Drawing:
    path = Path(path)
    kind = path.suffix.lower()
    if kind == ".dxf":
        return _from_cad(_read_dxf(path))
    if kind == ".dwg":
        return _from_cad(_read_dwg(path))
    if kind == ".pdf":
        return _from_pdf(path)
    if kind in {".png", ".jpg", ".jpeg"}:
        return Drawing([_from_picture(Image.open(path).convert("RGB"), path.stem)])
    raise ValueError(f"Cannot open {kind or 'this file'}. Use DXF, DWG, PDF, PNG or JPG.")


# ---------- CAD ----------


def _read_dxf(path: Path):
    try:
        return ezdxf.readfile(path)
    except (ezdxf.DXFStructureError, UnicodeDecodeError):
        try:
            return recover.readfile(path)[0]  # repairs a damaged file when it can
        except ezdxf.DXFError:
            raise ValueError("This DXF file is too damaged to read.") from None


def _read_dwg(path: Path):
    """DWG is a closed format, so another program turns it into DXF first. It is not part of this project."""
    converter = os.environ.get("DWG2DXF") or shutil.which("dwg2dxf")
    if not converter:
        if odafc.is_installed():
            return odafc.readfile(str(path))
        # Never check some other drawing instead: if it cannot be opened, say so.
        raise ValueError(
            "DWG needs a free converter: LibreDWG (set DWG2DXF to its dwg2dxf program) or the ODA File Converter. Or save the drawing as DXF."
        )
    with tempfile.TemporaryDirectory() as folder:
        source, out = Path(folder) / "in.dwg", Path(folder) / "out.dxf"
        shutil.copyfile(path, source)
        try:
            subprocess.run([converter, "-y", "-o", str(out), str(source)], capture_output=True, timeout=120, check=False)
        except subprocess.TimeoutExpired:
            raise ValueError("This DWG file took too long to convert.") from None
        if not out.exists() or out.stat().st_size < 500:
            raise ValueError("This DWG file could not be converted. Save it as DXF and try again.")
        # The converter writes one kind of record, the drawing order, in a way ezdxf refuses. It is not needed.
        tags, keep, skip = out.read_text(encoding="utf-8", errors="surrogateescape").split("\n"), [], False
        for code, value in zip(tags[::2], tags[1::2]):
            if code.strip() == "0":
                skip = value.strip() == "SORTENTSTABLE"
            if not skip:
                keep += [code, value]
        out.write_text("\n".join(keep) + "\n", encoding="utf-8", errors="surrogateescape")
        doc = _read_dxf(out)
    for layer in doc.layers:
        layer.on()  # the converter marks every layer as switched off, and then the picture would be empty
    for layout in doc.layouts:
        layout.block_record.discard_extension_dict()  # it still points to the removed record
    return doc


def _from_cad(doc) -> Drawing:
    layouts = [doc.layouts.get(name) for name in doc.layouts.names()]
    layouts = [l for l in layouts if any(e.dxftype() != "VIEWPORT" for e in l)]  # a print page often shows only the model again
    if not layouts:
        raise ValueError("This drawing is empty.")
    drawing, empty, names = Drawing([]), [], set()
    for layout in layouts:
        model = layout.name == "Model"
        pen = _Pen(doc, layout)
        try:
            shapes = read_shapes(layout)
        except TooBig as error:
            raise ValueError(str(error)) from None
        drawing.count(shapes)
        if shapes.unread:
            drawing.left_out.append(f"{shapes.unread} shapes on the sheet {layout.name} are broken in the file and could not be read.")
        try:
            scale, note = find_scale(doc, shapes)
            plans, left_out = find_plans(shapes, scale, "" if model else layout.name)
            drawing.left_out += left_out
            why = "No floor plan with room names was found here."
        except ValueError as error:
            plans, why = [], str(error)
        for plan in plans:
            while plan.title in names:
                plan.title += " (again)"
            names.add(plan.title)
            image, to_pixels = pen.draw(_around(plan, 2 / scale))
            drawing.pages.append(Page(plan.title, image, plan, scale, "", note, to_pixels, lambda box, pen=pen: pen.draw(box, 800)[0]))
        if not plans:
            empty.append((layout.name, pen, why))
    if not drawing.pages:
        drawing.pages = [Page(name, pen.draw()[0], why=why) for name, pen, why in empty]
    else:
        drawing.left_out += [f"{name}: {why}" for name, _, why in empty]
    drawing.left_out = list(dict.fromkeys(drawing.left_out))
    return drawing


def _around(plan: Plan, margin: float) -> Box:
    boxes = [plan.box] + ([plan.plot] if plan.plot else [])
    return (
        min(b[0] for b in boxes) - margin,
        min(b[1] for b in boxes) - margin,
        max(b[2] for b in boxes) + margin,
        max(b[3] for b in boxes) + margin,
    )


class _Pen:
    """Draws a part of one CAD sheet, black on white. Only what is near that part is drawn, which is much faster."""

    def __init__(self, doc, layout):
        self.doc, self.layout = doc, layout
        self.boxes = {}

    def _near(self, entity, area: Box) -> bool:
        key = id(entity)
        if key not in self.boxes:
            try:
                found = bbox.extents([entity], fast=True)
                self.boxes[key] = (*found.extmin.vec2, *found.extmax.vec2) if found.has_data else None
            except Exception:  # a broken entity is still given to the drawing program, which skips it
                self.boxes[key] = None
        b = self.boxes[key]
        return b is None or not (b[0] > area[2] or b[2] < area[0] or b[1] > area[3] or b[3] < area[1])

    def draw(self, area: Box | None = None, longest: int = MAX_SIDE) -> tuple[Image.Image, Callable[[Box], Box]]:
        if area:
            wide, high = area[2] - area[0], area[3] - area[1]
            size = max(longest * wide / max(wide, high), 300) / 300, max(longest * high / max(wide, high), 300) / 300
        else:
            size = longest / 300, longest / 300
        fig = plt.figure(figsize=size, dpi=300)
        try:
            ax = fig.add_axes([0, 0, 1, 1])
            config = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK, min_lineweight=0.18)
            only = (lambda e: self._near(e, area)) if area else None
            Frontend(RenderContext(self.doc), MatplotlibBackend(ax), config=config).draw_layout(
                self.layout, finalize=True, filter_func=only
            )
            if area:
                ax.set_xlim(area[0], area[2])
                ax.set_ylim(area[1], area[3])
            else:
                ax.margins(0.06)
            fig.set_size_inches(*size)  # the drawing program may have changed it
            fig.canvas.draw()
            image = Image.frombuffer("RGBA", fig.canvas.get_width_height(), fig.canvas.buffer_rgba()).convert("RGB")
            to_screen = ax.transData.frozen()
        finally:
            plt.close(fig)

        def to_pixels(box: Box) -> Box:
            (x1, y1), (x2, y2) = to_screen.transform([(box[0], box[1]), (box[2], box[3])])
            return x1, image.height - y2, x2, image.height - y1  # images count down from the top

        return image, to_pixels


# ---------- PDF and pictures ----------


def _from_pdf(path: Path) -> Drawing:
    try:
        document = pypdfium2.PdfDocument(path)
    except pypdfium2.PdfiumError:
        raise ValueError("This PDF is damaged or locked.") from None
    drawing, empty = Drawing([]), []
    with document:
        for number, sheet in enumerate(document, 1):
            sharp, high = MAX_SIDE / max(sheet.get_size()), sheet.get_height()
            whole = sheet.render(scale=sharp).to_pil().convert("RGB")
            shapes, from_picture = pdf.read_page(sheet)
            drawing.count(shapes)
            read = "The words were read from the picture, so a number can be misread. " if from_picture else ""
            try:
                scale, note = pdf.find_scale(shapes)
                plans, left_out = find_plans(shapes, scale)
            except ValueError as error:
                scale, note, plans, left_out = None, str(error), [], []
            drawing.left_out += [f"Page {number}: {n}" for n in left_out]
            for plan in plans:
                first = plan.title if not plan.title.startswith("Plan ") or len(plans) > 1 else ""
                plan.title = f"Page {number}" + (f": {first}" if first else "")
                area = _around(plan, 2 / scale)
                image, to_pixels = _part(whole, area, sharp, high)
                draw = lambda box, w=whole, s=sharp, h=high: _part(w, box, s, h)[0]
                drawing.pages.append(Page(plan.title, image, plan, scale, "", read + note, to_pixels, draw))
            if not plans:
                page = _page_of_words(shapes, f"Page {number}", whole, sharp, high, read + (note if scale is None else ""))
                (drawing.pages if page.plan else empty).append(page)
    if not drawing.pages:
        drawing.pages = empty
    else:
        drawing.left_out += [f"{p.name}: {p.why or 'No floor plan with room names was found on it.'}" for p in empty]
    return drawing


def _part(image: Image.Image, area: Box, sharp: float, high: float) -> tuple[Image.Image, Callable[[Box], Box]]:
    left, top = max(int(area[0] * sharp), 0), max(int((high - area[3]) * sharp), 0)
    right, bottom = min(int(area[2] * sharp), image.width), min(int((high - area[1]) * sharp), image.height)
    part = image.crop((left, top, max(right, left + 10), max(bottom, top + 10)))
    grow = max(1, 1400 / max(part.size))  # a small plan on a big sheet
    part = part.resize((round(part.width * grow), round(part.height * grow)), Image.LANCZOS)
    return part, lambda b: (
        (b[0] * sharp - left) * grow,
        ((high - b[3]) * sharp - top) * grow,
        (b[2] * sharp - left) * grow,
        ((high - b[1]) * sharp - top) * grow,
    )


def _page_of_words(shapes, name: str, image: Image.Image, sharp: float, high: float, why: str) -> Page:
    """No scale, so nothing can be measured. The sizes written next to the room names are still useful."""
    from .rooms import size_near

    titles = " ".join(t[1] for t in shapes.texts if len(t[1]) <= 90)
    if NOT_A_FLOOR.search(titles) and not re.search(r"\bplan\b", titles, re.I):
        return Page(name, image, why="It shows a section, an elevation or details, not a floor.")
    labels = [t for t in shapes.texts if is_label(t[1])]
    rooms = []
    for t in labels:
        title, pad = room_name(t[1]), t[4] * 2
        rooms.append(
            Room(
                title,
                room_kind(title),
                (t[2] - pad * 2, t[3] - pad, t[2] + pad * 2, t[3] + pad),
                written=size_near(t, shapes, labels) or written_size(t[1]),
                why="this page has no usable scale",
            )
        )
    if not rooms:
        return Page(name, image, why=why or "No room names were found on this page.")
    plan = Plan(name, (0, 0, image.width / sharp, high), rooms)
    return Page(name, image, plan, None, why, "", lambda b: (b[0] * sharp, (high - b[3]) * sharp, b[2] * sharp, (high - b[1]) * sharp))


def _from_picture(image: Image.Image, name: str) -> Page:
    from .shapes import Shapes

    sharp = image.copy()
    sharp.thumbnail((4000, 4000))
    shapes = Shapes(texts=[(k, t, x, sharp.height - y, h) for k, t, x, y, h in pdf.read_words(sharp)])
    why = "This is a picture, so nothing can be measured. Only sizes written in the rooms were checked, and a number can be misread."
    return _page_of_words(shapes, name, sharp, 1.0, sharp.height, why)
