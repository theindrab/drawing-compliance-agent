"""Writes the PDF report: a summary, then every floor with its marked drawing, its issues and what could not be checked."""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import CondPageBreak, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.platypus import Image as Picture

from .models import Finding, Rule

TITLES = {"fail": "Issues", "cannot_tell": "Could not be checked", "pass": "Passed"}
COLOURS = {"fail": "#CC0000", "cannot_tell": "#B7791F", "pass": "#2F855A"}
FAULT = "#2B6CB0"
WIDE = 470


def write_report(path: str | Path, name: str, rules: list[Rule], result) -> None:
    from .check import grouped

    sheet, by_id = getSampleStyleSheet(), {r.id: r for r in rules}
    small = ParagraphStyle("small", parent=sheet["BodyText"], fontSize=8, leading=10)
    text = lambda s, style=sheet["BodyText"]: Paragraph(s, style)
    floors = list(result.marked)
    count = lambda floor, s: sum(f.status == s and f.page == floor for f in result.findings)

    drawn = lambda floor: [f for f in result.faults if f.page == floor]
    rows = [[text(f"<b>{t}</b>", small) for t in ("Floor", *TITLES.values(), "Drawing mistakes")]]
    rows += [
        [
            text(escape(floor), small),
            *(text(f'<font color="{COLOURS[s]}"><b>{count(floor, s)}</b></font>', small) for s in TITLES),
            text(f'<font color="{FAULT}"><b>{len(drawn(floor))}</b></font>', small),
        ]
        for floor in floors
    ]
    summary = Table(rows, colWidths=[WIDE - 320, 80, 80, 80, 80])
    summary.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey), ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke)]))
    story = [
        Paragraph("Drawing check", sheet["Title"]),
        text(f"<b>Drawing:</b> {escape(name)}"),
        Spacer(1, 6),
        summary,
        Spacer(1, 6),
        text(
            "Rules: Unified Building Bye-Laws for Delhi 2016, compendium up to 12 February 2020, for a low rise house on its own plot with a home above 50 sq.m. "
            "This is a demo. Later changes are not included, and a qualified person must confirm every result.",
            small,
        ),
    ]
    issues = [f for f in result.findings if f.status == "fail"]
    if issues:
        story += [Paragraph(f"All issues ({len(issues)})", sheet["Heading2"])]
        rows = [
            [text(escape(floor), small), text(f"<b>{ids}</b>", small), text(escape(f.note), small)]
            for floor in floors
            for ids, f in grouped([f for f in issues if f.page == floor])
        ]
        every = Table(rows, colWidths=[140, 80, WIDE - 220])
        every.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story += [every, Spacer(1, 6)]
    if result.left_out:
        story += [text("<b>In the file, but not checked:</b>", small), *(text("&bull; " + escape(n), small) for n in result.left_out[:25])]
        if len(result.left_out) > 25:
            story.append(text(f"and {len(result.left_out) - 25} more.", small))

    for floor in floors:
        mine = [(i, f) for i, f in enumerate(result.findings) if f.page == floor]
        story += [PageBreak(), Paragraph(escape(floor), sheet["Heading1"])]
        if floor in result.notes:
            story.append(text(f"<i>{escape(result.notes[floor])}</i>", small))
        story += [_picture(result.marked[floor], WIDE, 400, 1600), Spacer(1, 8)]
        for status in ("fail", "cannot_tell", "pass"):
            chosen = [(i, f) for i, f in mine if f.status == status]
            if not chosen:
                continue
            story += [
                CondPageBreak(120),
                Paragraph(f'<font color="{COLOURS[status]}">{TITLES[status]} ({len(chosen)})</font>', sheet["Heading2"]),
            ]
            if status == "fail":
                for i, f in chosen:
                    story += [KeepTogether(_issue(f, by_id[f.rule_id], result.crops.get(i), text)), Spacer(1, 8)]
            else:
                story.append(_lines(grouped([f for _, f in chosen]), COLOURS[status], text, small))
        if mistakes := drawn(floor):
            story += [
                CondPageBreak(120),
                Paragraph(f'<font color="{FAULT}">Drawing mistakes ({len(mistakes)})</font>', sheet["Heading2"]),
                text("These break no law. They are mistakes in how the file was drawn, marked in blue.", small),
                _lines(grouped(mistakes), FAULT, text, small),
            ]

    used = [r for r in rules if any(f.rule_id == r.id for f in result.findings)]
    story += [PageBreak(), Paragraph("The rules, in the words of the document", sheet["Heading1"])]
    story += [
        text(f'<b>{r.id}</b> {escape(r.text)} <i>"{escape("; ".join(r.quotes))}"</i> ({escape(r.clause)}; page {r.page} of the PDF)', small)
        for r in used
    ]
    SimpleDocTemplate(str(path), pagesize=A4, title="Drawing check", leftMargin=60, rightMargin=60, topMargin=50, bottomMargin=50).build(
        story
    )


def _issue(f: Finding, rule: Rule, crop: Image.Image | None, text) -> Table:
    left = [
        text(f'<font color="{COLOURS["fail"]}"><b>{f.number}. {rule.id}</b></font> ({escape(rule.clause)})'),
        text(escape(rule.text)),
        text(f'<i>"{escape(f.quote or rule.quotes[0])}"</i> (page {rule.page} of the PDF)'),
        text(f"<b>{'Found by code' if f.by == 'code' else 'AI check'}:</b> {escape(f.note)}"),
    ]
    if f.cells:
        left.append(text(f"<b>Where:</b> {', '.join(f.cells[:6])}"))
    table = Table([[left, _picture(crop, 180, 130) if crop else ""]], colWidths=[WIDE - 190, 190])
    table.setStyle(TableStyle([("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor(COLOURS["fail"])), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return table


def _lines(items: list[tuple[str, Finding]], colour: str, text, small) -> Table:
    rows = [
        [
            text(f"<b>{f'{f.number}. ' if f.number else ''}{ids}</b>", small),
            text(escape(f.note) + (" (AI check)" if f.by == "ai" else ""), small),
            text(", ".join(f.cells[:3]), small),
        ]
        for ids, f in items
    ]
    table = Table(rows, colWidths=[95, WIDE - 160, 65])
    table.setStyle(
        TableStyle(
            [
                ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor(colour)),
                ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.lightgrey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return table


def _picture(image: Image.Image, wide: float, high: float, pixels: int = 900) -> Picture:
    small = image.copy()
    small.thumbnail((pixels, pixels), Image.LANCZOS)
    buffer = BytesIO()
    small.save(buffer, "PNG")
    buffer.seek(0)
    scale = min(wide / small.width, high / small.height)
    return Picture(buffer, small.width * scale, small.height * scale)
