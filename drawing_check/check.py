"""The whole check, start to finish."""

from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter

from PIL import Image

from .drawing import Page, open_drawing
from .grid import BLUE, cells_for, crop, with_grid
from .look import Ask, look
from .measure import measure, setbacks
from .models import Finding, Rule
from .report import write_report


@dataclass
class Step:
    """One step of the check: what it did, and how long it took."""

    name: str
    did: str
    seconds: float


@dataclass
class Result:
    findings: list[Finding]
    marked: dict[str, Image.Image]  # each floor with its issues in red
    crops: dict[int, Image.Image]
    notes: dict[str, str] = field(default_factory=dict)  # for a floor: how its sizes were found
    left_out: list[str] = field(default_factory=list)  # what is in the file and was not checked
    faults: list[Finding] = field(default_factory=list)  # mistakes in how it was drawn. No law is broken, so they are counted apart
    fault_crops: dict[int, Image.Image] = field(default_factory=dict)
    steps: list[Step] = field(default_factory=list)


def check(path: str | Path, rules: list[Rule], ask: Ask | None = None) -> Result:
    clock = [perf_counter()]
    drawing = open_drawing(path)
    clock.append(perf_counter())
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
    found += _plot(pages, rules)
    clock.append(perf_counter())
    seen = look(pages, rules, ask)
    clock.append(perf_counter())
    found += seen
    order = {p.name: i for i, p in enumerate(pages)}
    found.sort(key=lambda f: order[f.page])
    by_name = {p.name: p for p in pages}
    marks, blue = {p.name: {} for p in pages}, {p.name: {} for p in pages}
    numbers = dict.fromkeys(by_name, 0)
    crops, faults, fault_crops = {}, [], {}
    for i, f in enumerate(found):
        page = by_name[f.page]
        if f.status == "fail":
            numbers[f.page] += 1
            f.number = numbers[f.page]
        if f.box and page.to_pixels:
            spot = page.to_pixels(f.box)
            f.cells = cells_for(spot)
            if f.status == "fail":
                marks[f.page][f.number] = spot
                crops[i] = crop(page.image, spot)
    for page in pages:
        for name, note, box in page.plan.faults if page.plan else []:
            numbers[page.name] += 1
            fault = Finding(rule_id=name, status="fail", note=note, page=page.name, box=box, number=numbers[page.name])
            if page.to_pixels:
                spot = page.to_pixels(box)
                fault.cells = cells_for(spot)
                blue[page.name][fault.number] = spot
                fault_crops[len(faults)] = crop(page.image, spot, BLUE)
            faults.append(fault)
    marked = {p.name: with_grid(p.image, marks[p.name], blue[p.name]) for p in pages}
    clock.append(perf_counter())
    notes = {p.name: " ".join(n for n in (p.why, p.note) if n) for p in pages}
    steps = _steps(drawing, found, sum(f.by == "ai" for f in seen) if ask else 0, len(faults), clock)
    return Result(found, marked, crops, {k: v for k, v in notes.items() if v}, drawing.left_out, faults, fault_crops, steps)


def _steps(drawing, found: list[Finding], asked: int, faults: int, clock: list[float]) -> list[Step]:
    plans = [p.plan for p in drawing.pages if p.plan]
    rooms, doors, stairs = (sum(len(getattr(p, part)) for p in plans) for part in ("rooms", "doors", "stairs"))
    count = lambda n, word: f"{n:,} {word}{'' if n == 1 else 's'}"
    issues = sum(f.status == "fail" for f in found)
    did = {
        "Read": f"{count(drawing.lines, 'line')} and {count(drawing.words, 'text')}. {count(len(plans), 'floor')}, {count(rooms, 'room')}, {count(doors, 'door')}, {count(stairs, 'flight')} of stairs.",
        "Measure": f"{count(sum(f.by == 'code' for f in found), 'result')} from code, without AI.",
        "Look": f"{count(asked, 'question')} for the vision model." if asked else "No question for a vision model.",
        "Mark": f"{count(issues, 'issue')} and {count(faults, 'drawing mistake')} numbered on the plans.",
    }
    return [Step(name, text, end - start) for (name, text), start, end in zip(did.items(), clock, clock[1:])]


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
