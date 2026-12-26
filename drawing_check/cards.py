"""The look of the web page: small pieces of HTML. Every number in them comes from the check.

Words from a drawing are written by strangers, so all of them go through escape().
"""

import base64
from html import escape
from io import BytesIO

from PIL import Image

from .check import Result, Step
from .models import Finding, Rule

TITLES = {"fail": "Issue", "cannot_tell": "Could not be checked", "pass": "Passed"}

# How a size was found, for each kind of check.
HOW = {
    "setbacks": "Code measured the gap between the house and the edge of the plot, on each side.",
    "door_width": "Code measured the radius of the door swing, or the length of the door line.",
    "stair_width": "Code found the steps: lines of the same length, at the same distance. That length is the width.",
    "openings": "Code added up the window lines in the walls of this room. A plan shows no heights, so it took the normal room height.",
    "room_name": "The vision model looked at a zoomed picture and answered yes, no or not sure.",
    "north": "The vision model looked at the plan and answered yes, no or not sure.",
}
FILLED = "Code filled the room from its name until it met the walls, and measured that shape."
WRITTEN = "Code used the size written on the drawing."

FAULTS = {
    "OPEN-OUTLINE": ("Outline does not close", "Programs that add up areas skip a room that is not closed."),
    "WRONG-LAYER": ("Wall on the wrong layer", "Switch off or count the wall layer, and this wall is missed."),
    "DRAWN-TWICE": ("Line drawn twice", "Programs that add up lengths count it twice."),
}

STYLE = """<style>
:root { --gold: #d4af37; --pale: #f3e5ab; --edge: rgba(255,255,255,.11); --card: #0d0d10; --red: #ff6b5e; --blue: #7db4f0; --green: #6fce97; --amber: #e9b949; --soft: #a9a49a; }
.stApp { background: radial-gradient(1100px 420px at 78% -120px, rgba(212,175,55,.13), transparent 70%), #060607; }
@media (min-width: 641px) { [data-testid="stColumn"]:has(.dc-legend) { position: sticky; top: 4rem; align-self: flex-start; } }
.stDownloadButton button, .stDownloadButton button p { color: #141006 !important; font-weight: 600; }
.block-container { max-width: 1320px; padding-top: 2.2rem; }
.dc { font-size: .95rem; line-height: 1.5; color: #ddd8cc; }
.dc * { box-sizing: border-box; }
.dc-hero { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(340px, 100%), 1fr)); gap: 1.4rem 3rem; align-items: center; position: relative; overflow: hidden; padding: 1.8rem 2rem; border: 1px solid var(--edge); border-radius: 20px;
  background: linear-gradient(rgba(212,175,55,.055) 1px, transparent 1px) 0 0 / 28px 28px, linear-gradient(90deg, rgba(212,175,55,.055) 1px, transparent 1px) 0 0 / 28px 28px, #0b0b0d; }
.dc-hero::after { content: ""; position: absolute; inset: 0 auto 0 -30%; width: 30%; background: linear-gradient(90deg, transparent, rgba(243,229,171,.10)); border-right: 1px solid rgba(243,229,171,.4); animation: dc-scan 5s ease-in-out 2 both; }
@keyframes dc-scan { from { left: -30%; } to { left: 105%; } }
.dc-hero h1 { margin: 0; padding: 0; font: 400 2.45rem/1.1 'Cormorant Garamond', Georgia, serif; color: #fff; }
.dc-hero p { max-width: 74ch; margin: .6rem 0 0; color: var(--soft); }
.dc ul.dc-facts { margin: 0 !important; padding: 0 !important; list-style: none; }
.dc-facts li { display: flex; align-items: baseline; gap: .9rem; margin: 0; padding: .45rem 0; border-top: 1px solid var(--edge); }
.dc-facts li:first-child { border-top: 0; }
.dc-facts b { min-width: 2.4rem; text-align: right; font-size: 1.6rem; line-height: 1.2; font-weight: 600; color: var(--gold, #d4af37); font-variant-numeric: tabular-nums; }
.dc-facts span { color: var(--soft); }
.dc-file { display: flex; flex-wrap: wrap; align-items: baseline; gap: .3rem .8rem; margin: .4rem 0 1rem; }
.dc-file b { font: 400 1.7rem/1.2 'Cormorant Garamond', Georgia, serif; color: #fff; overflow-wrap: anywhere; }
.dc-nums { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }
.dc-num { padding: .9rem 1.1rem; border: 1px solid var(--edge); border-top: 3px solid var(--c); border-radius: 14px; background: var(--card); }
.dc-num b { display: block; font-size: 2.1rem; line-height: 1.15; font-weight: 600; color: var(--c); font-variant-numeric: tabular-nums; }
.dc-num span { color: var(--soft); font-size: .88rem; }
.dc-bar { display: flex; gap: 3px; height: 9px; margin-top: 12px; }
.dc-bar i { background: var(--c); border-radius: 4px; min-width: 4px; }
.dc ol.dc-steps, .dc dl, .dc dd { padding: 0 !important; margin-left: 0 !important; }
.dc-steps { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; margin: 0; padding: 0; list-style: none; }
.dc-steps li { margin: 0; padding: .9rem 1.1rem; border: 1px solid var(--edge); border-radius: 14px; background: var(--card); }
.dc-steps b { display: flex; justify-content: space-between; color: var(--pale); font-weight: 600; }
.dc-steps em { font-style: normal; font-weight: 400; color: var(--soft); font-variant-numeric: tabular-nums; }
.dc-steps span { display: block; margin-top: .25rem; font-size: .87rem; color: var(--soft); }
.dc-h { margin: 1.1rem 0 .6rem; color: var(--pale); font-weight: 600; }
.dc-alert { margin: 0 0 14px; border: 1px solid var(--edge); border-left: 4px solid var(--c); border-radius: 14px; background: var(--card); overflow: hidden; }
.dc-top { display: flex; align-items: flex-start; gap: .8rem; padding: 1rem 1.1rem .7rem; }
.dc-no { flex: none; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 50%; background: var(--fill); color: #fff; font-weight: 700; }
.dc-top h3 { margin: 0; padding: 0; font-size: 1.1rem; line-height: 1.3; font-weight: 600; color: #fff; overflow-wrap: anywhere; }
.dc-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: .45rem; }
.dc-chips span { padding: 1px 9px; border: 1px solid var(--edge); border-radius: 99px; font-size: .78rem; color: var(--soft); }
.dc-chips .on { border-color: var(--c); color: var(--c); }
.dc-body { padding: 0 1.1rem 1.1rem; }
.dc-gauge { margin: .3rem 0 1rem; }
.dc-gauge .big { display: flex; flex-wrap: wrap; align-items: baseline; gap: .2rem 1.1rem; font-variant-numeric: tabular-nums; }
.dc-gauge .big b { font-size: 1.65rem; font-weight: 600; color: var(--c); }
.dc-gauge .big span { color: var(--soft); }
.dc-gauge .big strong { margin-left: auto; color: var(--c); font-weight: 600; }
.dc-track { position: relative; height: 10px; margin-top: .5rem; border-radius: 5px; background: rgba(255,255,255,.09); }
.dc-track i { position: absolute; inset: 0 auto 0 0; border-radius: 5px; background: var(--c); transform-origin: left; animation: dc-grow .9s ease-out both; }
.dc-track u { position: absolute; top: -5px; bottom: -5px; width: 3px; border-radius: 2px; background: var(--pale); }
@keyframes dc-grow { from { transform: scaleX(0); } }
.dc-pair { display: grid; grid-template-columns: 170px minmax(0, 1fr); gap: 1rem; align-items: start; }
.dc-pair img { display: block; width: 100%; max-height: 210px; object-fit: contain; border-radius: 9px; background: #fff; }
.dc dl { margin: 0; } .dc dt { margin: 0; color: var(--pale); font-size: .8rem; font-weight: 600; } .dc dd { margin: 0 0 .6rem; font-size: .9rem; overflow-wrap: anywhere; }
.dc blockquote { margin: .2rem 0 0; padding: .1rem 0 .1rem .75rem; border-left: 2px solid var(--gold); color: #fff; font-family: Georgia, serif; }
.dc-scroll { overflow-x: auto; } .dc table { width: 100%; border-collapse: collapse; font-size: .88rem; }
.dc th, .dc td { padding: .42rem .7rem; border-bottom: 1px solid var(--edge); text-align: left; vertical-align: top; } .dc th { color: var(--pale); font-weight: 600; }
.dc-dot { display: inline-flex; align-items: center; gap: .4rem; color: var(--c); white-space: nowrap; }
.dc-legend { display: flex; flex-wrap: wrap; gap: .3rem 1.2rem; margin: .4rem 0; font-size: .85rem; color: var(--soft); }
.dc-legend i { display: inline-block; width: 11px; height: 11px; margin-right: .4rem; border: 3px solid var(--c); border-radius: 3px; }
.is-fail { --c: var(--red); --fill: #cc0000; } .is-cannot_tell { --c: var(--amber); } .is-pass { --c: var(--green); } .is-fault { --c: var(--blue); --fill: #2b6cb0; } .is-floor { --c: var(--pale); }
@media (max-width: 1100px) { .dc-pair { grid-template-columns: 1fr; } }
@media (prefers-reduced-motion: reduce) { .dc-hero::after, .dc-track i { animation: none; } }
</style>"""


def hero(rules: list[Rule]) -> str:
    seen = sum(bool(r.question) for r in rules)
    facts = [
        (len(rules), "limits, each with its page in the law"),
        (len(rules) - seen, "measured by code, without AI"),
        (seen, "looked at by a vision model"),
    ]
    side = "".join(f"<li><b>{n}</b><span>{words}</span></li>" for n, words in facts)
    return f"""<div class="dc"><div class="dc-hero"><div><h1>Drawing Compliance Agent</h1>
<p>Finds every floor in a house drawing, measures it, and compares it with limits from the Delhi building bye-laws of 2016.
Code measures. AI only looks at what code cannot measure. Later changes to the law are not included, and a qualified person must confirm every result.</p></div><ul class="dc-facts">{side}</ul></div></div>"""


def summary(name: str, own: bool, result: Result) -> str:
    count = {s: sum(f.status == s for f in result.findings) for s in TITLES}
    boxes = [
        ("floor", len(result.marked), "Floors or plans"),
        ("fail", count["fail"], "Issues"),
        ("fault", len(result.faults), "Drawing mistakes"),
        ("cannot_tell", count["cannot_tell"], "Could not be checked"),
        ("pass", count["pass"], "Passed"),
    ]
    cells = "".join(f'<div class="dc-num is-{kind}"><b>{n}</b><span>{label}</span></div>' for kind, n, label in boxes)
    bar = "".join(f'<i class="is-{kind}" style="flex:{n}"></i>' for kind, n, _ in boxes[1:] if n)
    title = f"<span>{'Your file:' if own else 'Made-up example:'}</span><b>{escape(name)}</b>"
    return f'<div class="dc"><div class="dc-file">{title}</div><div class="dc-nums">{cells}</div><div class="dc-bar" aria-hidden="true">{bar}</div></div>'


def _time(seconds: float) -> str:
    return f"{seconds:.1f} s" if seconds >= 0.1 else f"{max(seconds * 1000, 1):.0f} ms"


def steps(done: list[Step]) -> str:
    items = "".join(f"<li><b>{i}. {s.name}<em>{_time(s.seconds)}</em></b><span>{escape(s.did)}</span></li>" for i, s in enumerate(done, 1))
    return f'<div class="dc"><ol class="dc-steps">{items}</ol></div>'


def _words(text: str) -> str:
    """Safe to put in the page, with a real sign for square metres."""
    return escape(text).replace(" m2", " m²")


def _picture(image: Image.Image | None) -> str:
    if not image:
        return ""
    small, buffer = image.convert("RGB"), BytesIO()
    small.thumbnail((520, 520), Image.LANCZOS)
    small.save(buffer, "JPEG", quality=82)
    return f'<img alt="This spot on the drawing" src="data:image/jpeg;base64,{base64.b64encode(buffer.getvalue()).decode()}">'


def _gauge(f: Finding) -> str:
    """The measured size as a bar, with a mark at the least size the law allows."""
    if f.value is None or not f.need:
        return ""
    end, short = max(f.value, f.need) * 1.15, f.need - f.value
    unit = f.unit.replace("m2", "m²")
    return f"""<div class="dc-gauge"><div class="big"><b>{f.value:.2f} {unit}</b><span>needs {f.need:.2f} {unit}</span><strong>{short:.2f} {unit} short ({short / f.need:.0%})</strong></div>
<div class="dc-track" aria-hidden="true"><i style="width:{f.value / end:.1%}"></i><u style="left:{f.need / end:.1%}"></u></div></div>"""


def _how(f: Finding, rule: Rule) -> str:
    if rule.check not in HOW and "This is the size written on the drawing" in f.note:
        return WRITTEN
    return HOW.get(rule.check, FILLED)


def _card(kind: str, number: int, title: str, chips: list[str], gauge: str, picture: str, facts: list[tuple[str, str]]) -> str:
    """facts and gauge are finished HTML. The title and the chips are not."""
    first, *rest = chips
    tags = f'<span class="on">{escape(first)}</span>' + "".join(f"<span>{escape(c)}</span>" for c in rest)
    text = "<dl>" + "".join(f"<dt>{name}</dt><dd>{value}</dd>" for name, value in facts) + "</dl>"
    body = f'<div class="dc-pair">{picture}{text}</div>' if picture else text
    return f"""<article class="dc-alert is-{kind}"><div class="dc-top"><div class="dc-no">{number}</div><div><h3>{escape(title)}</h3><div class="dc-chips">{tags}</div></div></div>
<div class="dc-body">{gauge}{body}</div></article>"""


def _where(f: Finding) -> str:
    more = f" and {len(f.cells) - 6} more" if len(f.cells) > 6 else ""
    return f"{escape(f.page)}{', square ' + ', '.join(f.cells[:6]) + more if f.cells else ''}"


def alert(f: Finding, rule: Rule, crop: Image.Image | None) -> str:
    """One broken rule: what is wrong, by how much, where, what the law says, and how it was found."""
    names = {"north": "No north sign", "room_name": "Room without a name"}
    what = f.what.split(",")[0] if rule.check in ("setbacks", "openings") else f.what
    ending = "is too narrow" if rule.check.endswith("width") else "has too little window" if rule.check == "openings" else "is too small"
    title = names.get(rule.check) or f"{what} {ending}"
    more = f.note.removeprefix(f"{f.what}: {f.value:.2f} {f.unit}, needs {f.need:.2f} {f.unit}.").strip() if f.value is not None else f.note
    facts = [("What was found", _words(more))] if more else []  # the bar already shows the plain numbers
    facts += [
        ("What the law says", f"{escape(rule.text)}<blockquote>{escape(f.quote or rule.quotes[0])}</blockquote>"),
        ("Source", f"Unified Building Bye-Laws for Delhi 2016, {escape(rule.clause)}, page {rule.page} of the PDF"),
        ("Where", _where(f)),
        ("How it was found", _how(f, rule)),
    ]
    by = "Measured by code" if f.by == "code" else "Seen by the AI"
    return _card("fail", f.number, title, ["Breaks a rule", rule.id, by], _gauge(f), _picture(crop), facts)


def fault(f: Finding, crop: Image.Image | None) -> str:
    title, why = FAULTS.get(f.rule_id, (f.rule_id, ""))
    facts = [("What was found", _words(f.note)), ("Why it matters", why), ("Where", _where(f))]
    return _card("fault", f.number, title, ["Drawing mistake", f.rule_id, "Breaks no law"], "", _picture(crop), facts)


def lines(items: list[tuple[str, Finding]], status: str) -> str:
    """The results that need no card of their own."""
    rows = "".join(f'<tr><td class="is-{status}"><span class="dc-dot">{ids}</span></td><td>{_words(f.note)}</td></tr>' for ids, f in items)
    return f'<div class="dc dc-scroll"><table>{rows}</table></div>'


def matrix(result: Result, rules: list[Rule]) -> str:
    """Every rule on every floor. The worst result decides the colour."""
    head = "".join(f"<th>{escape(floor)}</th>" for floor in result.marked)
    signs = {"fail": ("✕", "issue"), "cannot_tell": ("?", "not checked"), "pass": ("✓", "passed")}
    rows = ""
    for rule in rules:
        cells = ""
        for floor in result.marked:
            mine = [f.status for f in result.findings if f.rule_id == rule.id and f.page == floor]
            worst = next((s for s in signs if s in mine), None)
            if worst:
                sign, word = signs[worst]
                cells += f'<td class="is-{worst}"><span class="dc-dot">{sign} {mine.count(worst)} {word}{"s" if worst == "fail" and mine.count(worst) > 1 else ""}</span></td>'
            else:
                cells += "<td>-</td>"
        if "dc-dot" in cells:
            rows += f"<tr><td><b>{rule.id}</b><br>{escape(rule.text)}</td>{cells}</tr>"
    return f'<div class="dc dc-scroll"><table><tr><th>Rule</th>{head}</tr>{rows}</table></div>'


LEGEND = """<div class="dc"><div class="dc-legend"><span class="is-fail"><i></i>Breaks a rule</span><span class="is-fault"><i></i>Drawing mistake</span>
<span>The numbers match the cards. The letters and numbers at the edge name each square.</span></div></div>"""
