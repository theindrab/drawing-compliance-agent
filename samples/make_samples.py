"""Draws the made-up plans, each with mistakes we know about. Sizes are in millimetres. Run it again to rebuild them."""

from pathlib import Path

import ezdxf

HERE = Path(__file__).parent
LAYERS = ["PLOT", "BUILDING", "ROAD", "STAIR", "DOOR", "ROOM", "NOTES"]


def plan(
    name,
    front=3500,
    side=1500,
    stair=1300,
    door=950,
    bedroom=3800,
    kitchen=2600,
    right=1500,
    rear=1600,
    units=4,
    skip=(),
    l_shape=False,
    arrow="line",
    north="arrow",
    names=("LIVING", "BEDROOM", "KITCHEN", "BATH"),
    flat_stair=False,
    folder=HERE,
):
    """arrow: line, open, word or none. north: arrow, letter, plain or none. The last kinds of each are traps for the vision model."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = units
    page = doc.modelspace()
    for layer in LAYERS:
        doc.layers.add(layer)

    def rect(layer, x, y, w, h):
        if layer not in skip:
            page.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True, dxfattribs={"layer": layer})

    def line(layer, x1, y1, x2, y2):
        if layer not in skip:
            page.add_line((x1, y1), (x2, y2), dxfattribs={"layer": layer})

    def note(words, x, y):
        if not words:
            return
        page.add_text(words, height=260, dxfattribs={"layer": "NOTES"}).set_placement((x, y))

    x, y, w, h = side, front, 12000, 9000  # the building
    rect("PLOT", 0, 0, w + side + right, h + front + rear)
    line("ROAD", 0, -1200, w + side + right, -1200)
    note("ROAD", 6200, -900)
    if l_shape:
        page.add_lwpolyline(
            [(x, y), (x + w, y), (x + w, y + 5000), (x + 10000, y + 5000), (x + 10000, y + h), (x, y + h)],
            close=True,
            dxfattribs={"layer": "BUILDING"},
        )
    else:
        rect("BUILDING", x, y, w, h)
    rect("ROOM", x + 300, y + 300, 6000, 4000)
    note(names[0], x + 2300, y + 2200)
    rect("ROOM", x + 300, y + 4700, bedroom, 3900)
    note(names[1], x + 600, y + 6500)
    # everything on the stairs is drawn along them (a) and across them (b), so the stairs can also lie flat
    at = (lambda a, b: (x + 7400 + a, y + 4700 + b)) if flat_stair else (lambda a, b: (x + 7400 + b, y + 4700 + a))
    rect("STAIR", x + 7400, y + 4700, *((3600, stair) if flat_stair else (stair, 3600)))
    for step in range(1, 12):
        line("NOTES", *at(step * 300, 0), *at(step * 300, stair))
    middle = stair / 2
    if arrow in ("line", "open"):
        line("NOTES", *at(400, middle), *at(3200, middle))
        for side in (-1, 1):
            line("NOTES", *at(3200, middle), *at(2850, middle + side * 170))
        if arrow == "line":
            line("NOTES", *at(2850, middle - 170), *at(2850, middle + 170))
    elif arrow == "word":
        note("UP", *at(1700, middle - 200))
    nx, ny = w + side - 600, -3200
    if north in ("arrow", "plain"):
        line("NOTES", nx, ny, nx, ny + 1300)
        for sx in (-1, 1):
            line("NOTES", nx, ny + 1300, nx + sx * 220, ny + 900)
    if north in ("arrow", "letter"):
        page.add_text("N", height=450, dxfattribs={"layer": "NOTES"}).set_placement((nx + 350, ny + 400))
    line("DOOR", x + 6300, y + 1500, x + 6300, y + 1500 + door)
    line("DOOR", x + 1200, y + 4700, x + 1200 + 950, y + 4700)
    rect("ROOM", x + 6800, y + 300, 3000, kitchen)
    note(names[2], x + 7300, y + 700)
    line("DOOR", x + 6800, y + 400, x + 6800, y + 400 + 800)
    rect("ROOM", x + 4600, y + 4700, 2000, 1900)
    note(names[3], x + 5000, y + 5400)
    line("DOOR", x + 4600, y + 4800, x + 4600, y + 4800 + 750)
    doc.saveas(Path(folder) / f"{name}.dxf")


def floor(
    title,
    mx=4700,
    my=3900,
    by=5900,
    front_door=1000,
    bedroom_door=950,
    bath_door=800,
    stair=1150,
    left="LIVING",
    top="BEDROOM 1",
    stated=None,
):
    """One floor as plain shapes, with walls of two lines and door swings, the way real drawings look. Returns (layer, kind, numbers or words)."""
    w, h, t, p = 9000, 8600, 230, 115  # the house, an outside wall, an inside wall
    out = []

    def box(layer, x1, y1, x2, y2):
        out.append((layer, "box", (x1, y1, x2, y2)))

    def wall(x1, y1, x2, y2, *gaps):
        """gaps: start, width and D for a door or W for a window, along the wall."""
        flat, at = x2 - x1 > y2 - y1, x1 if x2 - x1 > y2 - y1 else y1
        for start, size, kind in sorted(gaps):
            box("A-WALL", *((at, y1, start, y2) if flat else (x1, at, x2, start)))
            at = start + size
            if kind == "W":
                for part in (0, 0.5, 1):
                    a = y1 + (y2 - y1) * part if flat else x1 + (x2 - x1) * part
                    out.append(("A-GLAZ", "line", (start, a, at, a) if flat else (a, start, a, at)))
            else:
                hinge = (start, y2) if flat else (x2, start)
                open_end = (start, y2 + size) if flat else (x2 + size, start)
                out.append(("A-DOOR", "line", (*hinge, *open_end)))
                out.append(("A-DOOR", "arc", (*hinge, size, 0, 90)))
        box("A-WALL", *((at, y1, x2, y2) if flat else (x1, at, x2, y2)))

    wall(0, 0, w, t, (1500, front_door, "D"), (6000, 1500, "W"))
    wall(0, h - t, w, h, (1500, 1800, "W"))
    wall(0, t, t, h - t, (1200, 1500, "W"), (5000, 1500, "W"))
    wall(w - t, t, w, h - t, (1200, 1200, "W"))
    wall(t, my, w - t, my + p, (900, bedroom_door, "D"))
    wall(mx, t, mx + p, my, (2300, 850, "D"))
    wall(mx, my + p, mx + p, h - t, (my + p + 300, bath_door, "D"), (by + p + 300, 1000, "D"))
    wall(mx + p, by, w - t, by + p)
    for name, x1, y1, x2, y2 in (
        (left, t, t, mx, my),
        (top, t, my + p, mx, h - t),
        ("KITCHEN", mx + p, t, w - t, my),
        ("TOILET", mx + p, my + p, w - t, by),
        ("STAIRCASE", mx + p, by + p, w - t, h - t),
    ):
        x, y = (x1 + x2) / 2, (y1 + y2) / 2 if name != "STAIRCASE" else y1 + 200
        out.append(("A-ANNO-TEXT", "text", (x, y, 200, name)))
        if name != "STAIRCASE":
            wide, high = (stated or {}).get(name, (x2 - x1, y2 - y1))
            out.append(("A-ANNO-TEXT", "text", (x, y - 330, 160, f"{wide / 1000:.2f} x {high / 1000:.2f} m")))
    for step in range(9):
        x = mx + p + 1200 + step * 270
        out.append(("A-STAIR", "line", (x, h - t - stair, x, h - t)))
    out.append(("A-FURN", "box", (t + 100, my + p + 1700, t + 2000, my + p + 3300)))
    for x1, y1, x2, y2, size in (
        (0, -700, w, -700, w),
        (-700, 0, -700, h, h),
        (0, h + 700, mx, h + 700, mx),
        (mx, h + 700, w, h + 700, w - mx),
        (w + 700, 0, w + 700, my, my),
    ):
        out.append(("A-DIMS", "line", (x1, y1, x2, y2)))
        out.append(("A-DIMS", "text", ((x1 + x2) / 2 + (0 if y1 == y2 else 150), (y1 + y2) / 2 + (150 if y1 == y2 else 0), 180, str(size))))
    out.append(("A-ANNO-TTLB", "text", (w / 2, -1500, 350, title)))
    return out


def site(front=3300):
    """The plot around the ground floor, the road and a north sign."""
    x1, y1, x2, y2 = -1600, -front, 10600, 8600 + 3300
    return [
        ("A-PLOT", "box", (x1, y1, x2, y2)),
        ("C-ROAD", "line", (x1, y1 - 1500, x2, y1 - 1500)),
        ("A-ANNO-TEXT", "text", (4500, y1 - 1100, 300, "9.00 M WIDE ROAD")),
        ("A-ANNO-SYMB", "line", (11800, 9000, 11800, 10400)),
        ("A-ANNO-SYMB", "line", (11800, 10400, 11550, 9950)),
        ("A-ANNO-SYMB", "line", (11800, 10400, 12050, 9950)),
        ("A-ANNO-SYMB", "text", (12300, 9500, 400, "N")),
    ]


def section(title="SECTION A-A"):
    """Two storeys seen from the side. It has room names too, and must not be measured as a floor."""
    out = [("A-WALL", "box", (0, z, 9000, z + 150)) for z in (0, 3000, 6000)] + [
        ("A-WALL", "box", (x, 0, x + 230, 6000)) for x in (0, 8770)
    ]
    return out + [
        ("A-ANNO-TEXT", "text", (4500, 1500, 200, "LIVING")),
        ("A-ANNO-TEXT", "text", (4500, 4500, 200, "BEDROOM 2")),
        ("A-ANNO-TTLB", "text", (4500, -900, 350, title)),
    ]


def draw(page, shapes, dx=0.0, dy=0.0, k=1.0):
    """Puts shapes into a DXF page. k: drawing units in one millimetre."""
    from ezdxf.enums import TextEntityAlignment

    for layer, kind, v in shapes:
        look = {"layer": layer}
        if kind == "text":
            page.add_text(v[3], height=v[2] * k, dxfattribs=look).set_placement(
                ((v[0] + dx) * k, (v[1] + dy) * k), align=TextEntityAlignment.MIDDLE_CENTER
            )
        elif kind == "arc":
            page.add_arc(((v[0] + dx) * k, (v[1] + dy) * k), v[2] * k, v[3], v[4], dxfattribs=look)
        else:
            a, b, c, d = (v[0] + dx) * k, (v[1] + dy) * k, (v[2] + dx) * k, (v[3] + dy) * k
            if kind == "line":
                page.add_line((a, b), (c, d), dxfattribs=look)
            else:
                page.add_lwpolyline([(a, b), (c, b), (c, d), (a, d)], close=True, dxfattribs=look)


def cad(name, sheets, units=4, k=1.0, folder=HERE):
    """sheets: for each sheet, a list of (shapes, x). The first is the model, the others are print pages."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = units
    for i, (title, parts) in enumerate(sheets.items()):
        page = doc.modelspace() if title == "Model" else doc.layout("Layout1") if i == 0 else doc.layouts.new(title)
        if title != "Model" and i == 0:
            doc.layouts.rename("Layout1", title)
            page = doc.layout(title)
        for shapes, x in parts:
            draw(page, shapes, x, 0, k)
    doc.saveas(Path(folder) / f"{name}.dxf")


def pdf(name, pages, scale=100, folder=HERE):
    """Each page is a list of (shapes, x). Text stays text, lines stay lines, as when a CAD program prints."""
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.pdfgen import canvas

    k = 72 / 25.4 / scale  # points in one millimetre of the house
    out = canvas.Canvas(str(Path(folder) / f"{name}.pdf"), pagesize=landscape(A3), invariant=1)
    for parts in pages:
        for shapes, dx in parts:
            for layer, kind, v in shapes:
                out.setLineWidth(1.4 if layer == "A-WALL" else 0.35)
                x, y = (v[0] + dx + 6000) * k, (v[1] + 7000) * k
                if kind == "text":
                    out.setFont("Helvetica", v[2] * k * 1.3)
                    out.drawCentredString(x, y - v[2] * k / 2, v[3])
                elif kind == "arc":
                    out.arc(x - v[2] * k, y - v[2] * k, x + v[2] * k, y + v[2] * k, v[3], v[4] - v[3])
                elif kind == "line":
                    out.line(x, y, (v[2] + dx + 6000) * k, (v[3] + 7000) * k)
                else:
                    out.rect(x, y, (v[2] - v[0]) * k, (v[3] - v[1]) * k)
        out.showPage()
    out.save()


def many_floors(folder=HERE):
    ground, first = "GROUND FLOOR PLAN", "FIRST FLOOR PLAN"
    small = dict(mx=2430, left="STUDY", top="BEDROOM 2")  # both rooms are 2.20 m wide
    good = [(floor(ground) + site(), 0), (floor(first, left="BEDROOM 2", top="BEDROOM 3"), 16000)]
    bad = [(floor(ground, bath_door=700) + site(front=2500), 0), (floor(first, stair=900, **small), 16000), (section(), 32000)]
    cad("two-floors-clean", {"Model": good}, folder=folder)
    cad("two-floors", {"Model": bad}, folder=folder)
    table = [
        ("A-ANNO-TEXT", "text", (4500, 6000 - 500 * i, 200, n))
        for i, n in enumerate(
            ("ROOM SCHEDULE", "LIVING 4.47 x 3.67 m", "BEDROOM 4.47 x 4.36 m", "KITCHEN 3.95 x 3.67 m", "TOILET 3.95 x 1.89 m")
        )
    ]
    cad(
        "three-floors-and-a-table",
        {
            "Model": [
                (floor(ground) + site(), 0),
                (table, 13500),
                (floor(first, stair=900), 27000),
                (table, 40500),
                (floor("SECOND FLOOR PLAN", **small), 54000),
            ]
        },
        folder=folder,
    )
    cad("two-floors-in-inches", {"Model": bad}, units=1, k=1 / 25.4, folder=folder)
    cad("two-floors-wrong-units", {"Model": bad}, units=6, folder=folder)  # says metres, but it is drawn in millimetres
    cad(
        "two-print-pages",
        {"GROUND": [(floor(ground, bath_door=700) + site(front=2500), 0)], "FIRST": [(floor(first, stair=900, **small), 0)]},
        folder=folder,
    )
    cad("size-label-is-wrong", {"Model": [(floor(ground, stated={"KITCHEN": (1400, 3000)}) + site(), 0)]}, folder=folder)
    pdf(
        "three-pages",
        [[(floor(ground, bath_door=700) + site(front=2500), 0)], [(floor(first, stair=900, **small), 0)], [(section(), 0)]],
        folder=folder,
    )
    pdf("two-floors-on-one-page", [[(floor(ground), 0), (floor(first, stair=900, **small), 14500)]], folder=folder)


def no_road(name, bad, folder=HERE):
    """Three floors in metres, with single lines for walls and no road. bad: with mistakes in the house and in how it was drawn."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    page = doc.modelspace()
    for layer in ("PLOT", "A-WALL", "A-ROOM", "A-STAIR", "A-GLAZ", "A-TEXT"):
        doc.layers.add(layer)

    def rect(layer, x, y, w, h):
        page.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True, dxfattribs={"layer": layer})

    line = lambda layer, *p: page.add_line(p[:2], p[2:], dxfattribs={"layer": layer})
    note = lambda words, x, y, size=0.3: page.add_text(words, height=size, dxfattribs={"layer": "A-TEXT"}).set_placement((x, y))
    for i, title in enumerate(("GROUND FLOOR (PLOT 12m x 16m)", "FIRST FLOOR", "SECOND FLOOR")):
        x = i * 20
        rect("PLOT", x, 0, 12, 16)
        rect("A-WALL", x + 2, 2, 7, 11.5)  # 3 m is free on the right, and nowhere else
        note(title, x, 17, 0.5)
        if i == 0:
            rect("A-ROOM", x + 2.2, 2.2, 4, 5)
            note("LIVING", x + 3.4, 4.5)
            corners = [(x + 6.4, 2.2), (x + 8.8, 2.2), (x + 8.8, 5.2), (x + 6.4, 5.2)]
            page.add_lwpolyline(corners + ([(x + 6.4, 2.3)] if bad else []), close=not bad, dxfattribs={"layer": "A-ROOM"})
            note("KITCHEN", x + 6.9, 3.5)
            wide = 0.85 if bad else 1.1
            for step in range(11):
                line("A-STAIR", x + 6.4, 7 + 0.3 * step, x + 6.4 + wide, 7 + 0.3 * step)
        elif i == 1:
            rect("A-ROOM", x + 2.2, 2.2, 5, 4)
            note("LOUNGE", x + 4, 4)
            line("A-GLAZ", x + 3, 2, x + (3.7 if bad else 4.8), 2)
            line("0" if bad else "A-WALL", x + 2, 7, x + 9, 7)
            note("BEDROOM 1", x + 4, 9)
        else:
            note("BEDROOM 2", x + 4, 7)
            if bad:
                rect("A-ROOM", x + 9, 5, 2.5, 4)  # reaches into the free space on the right
                note("STUDY", x + 9.6, 7)
                line("A-WALL", x + 2, 13.5, x + 9, 13.5)
                line("A-WALL", x + 9, 13.5, x + 2, 13.5)
    doc.saveas(folder / f"{name}.dxf")


if __name__ == "__main__":
    many_floors()
    no_road("three-floors-no-road", bad=True)
    no_road("three-floors-no-road-clean", bad=False)
    plan("clean")
    plan("exactly-on-the-limit", front=3000, side=0, stair=1000, door=900, bedroom=2400, kitchen=1500)
    plan("front-too-close", front=2500)
    plan("front-short-by-1cm", front=2990)
    plan("bigger-plot", side=5000, right=5000, rear=5000, front=5000)
    plan("bigger-plot-rear-too-close", side=5000, right=5000, rear=2500, front=5000)
    plan("narrow-stair", stair=900)
    plan("narrow-living-door", door=750)
    plan("small-bedroom", bedroom=1800)
    plan("small-kitchen", kitchen=1400)
    plan("two-mistakes", front=2500, stair=900)
    plan("no-units", units=0)
    plan("room-without-name", names=("LIVING", "", "KITCHEN", "BATH"))
    plan("stairs-not-labelled", skip=("STAIR",))
    plan("l-shaped-building", l_shape=True)
