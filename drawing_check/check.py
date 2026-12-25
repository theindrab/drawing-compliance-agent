"""The whole check, start to finish."""

from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from .drawing import Page, open_drawing
from .grid import cells_for, crop, with_grid
from .look import Ask, look
from .measure import measure, setbacks
from .models import Finding, Rule
from .report import write_report


@dataclass
class Result:
    findings: list[Finding]
    marked: dict[str, Image.Image]  # each floor with its issues in red
    crops: dict[int, Image.Image]
    notes: dict[str, str] = field(default_factory=dict)  # for a floor: how its sizes were found
    left_out: list[str] = field(default_factory=list)  # what is in the file and was not checked
    faults: list[Finding] = field(default_factory=list)  # mistakes in how it was drawn. No law is broken, so they are counted apart


def check(path: str | Path, rules: list[Rule], ask: Ask | None = None) -> Result:
    drawing = open_drawing(path)
    pages = drawing.pages
    homes = [r for p in pages if p.plan and not p.plan.site_only for r in p.plan.rooms if r.kind == "habitable"]
    found = []
    for page in pages:
        if page.plan:
            found += measure(page.plan, page.scale, rules, len(homes) == 2)
        else:
            found += [
                Finding(rule_id=r.id, status="cannot_tell", note=page.why, page=page.name)
                for r in rules
                if r.check not in ("room_name", "north")
            ]
    found += _plot(pages, rules) + look(pages, rules, ask)
    order = {p.name: i for i, p in enumerate(pages)}
    found.sort(key=lambda f: order[f.page])
    by_name = {p.name: p for p in pages}
    marks, crops = {p.name: [] for p in pages}, {}
    for i, f in enumerate(found):
        page = by_name[f.page]
        if f.box and page.to_pixels:
            spot = page.to_pixels(f.box)
            f.cells = cells_for(spot)
            if f.status == "fail":
                marks[f.page].append(spot)
                crops[i] = crop(page.image, spot)
    faults, blue = [], {p.name: [] for p in pages}
    for page in pages:
        for name, note, box in page.plan.faults if page.plan else []:
            spot = page.to_pixels(box) if page.to_pixels else None
            faults.append(Finding(rule_id=name, status="fail", note=note, page=page.name, box=box, cells=cells_for(spot) if spot else []))
            blue[page.name] += [spot] if spot else []
    marked = {p.name: with_grid(p.image, marks[p.name], blue[p.name]) for p in pages}
    notes = {p.name: " ".join(n for n in (p.why, p.note) if n) for p in pages}
    return Result(found, marked, crops, {k: v for k, v in notes.items() if v}, drawing.left_out, faults)


def _plot(pages: list[Page], rules: list[Rule]) -> list[Finding]:
    """Every floor may show the same plot. The same result is reported once."""
    rule = next((r for r in rules if r.check == "setbacks"), None)
    plans = [p for p in pages if p.plan]
    if not rule or not plans:
        return []
    shown = [p for p in plans if p.plan.plot and p.scale]
    if not shown:
        why = next(
            (p.plan.plot_why for p in plans if p.scale and "does not show" not in p.plan.plot_why),
            None if any(p.scale for p in plans) else plans[0].why,
        )
        return [
            Finding(
                rule_id=rule.id,
                status="cannot_tell",
                note=why or "No floor shows the edge of the plot, so the free space around the house is not known.",
                page=plans[0].name,
            )
        ]
    found, seen = [], set()
    first = shown[0].plan
    for page in shown:
        size = lambda p: tuple(round((p.plot[i + 2] - p.plot[i]) * page.scale, 1) for i in (0, 1))
        below = first if page is not shown[0] and first.building and size(first) == size(page.plan) else None
        for f in setbacks(page.plan, page.scale, rule, below):
            if (f.status, f.note) not in seen:
                seen.add((f.status, f.note))
                found.append(f)
    clear = [f for f in found if f.status != "cannot_tell"]
    if any(p.plan.road for p in shown) or not clear:  # one floor with a road answers it for all
        return clear or found[:1]
    return clear + [f for f in found if f.status == "cannot_tell"][:1]


def grouped(findings: list[Finding]) -> list[tuple[str, Finding]]:
    """The same note for many rules is shown once, with all their names."""
    same: dict[tuple, list[Finding]] = {}
    for f in findings:
        same.setdefault((f.note, f.page, f.by, tuple(f.cells)), []).append(f)
    return [(", ".join(dict.fromkeys(f.rule_id for f in fs)), fs[0]) for fs in same.values()]


def save(result: Result, folder: str | Path, name: str, rules: list[Rule]) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for i, image in enumerate(result.marked.values(), 1):
        image.save(folder / f"{Path(name).stem}-page-{i}.png")
    report = folder / f"{Path(name).stem}-report.pdf"
    write_report(report, name, rules, result)
    return report
