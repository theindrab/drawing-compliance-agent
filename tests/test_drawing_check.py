import json
from pathlib import Path

import ezdxf
import pytest
from PIL import Image
from pydantic import ValidationError

from drawing_check import cards, grid
from drawing_check.check import Result, check, save
from drawing_check.drawing import Page, open_drawing
from drawing_check.law import Passage, Search, _headings, _row, find_limit, missing_quotes
from drawing_check.look import look
from drawing_check.measure import measure
from drawing_check.models import Finding, Rule, load_rules
from drawing_check.plans import Plan
from drawing_check.rooms import Door, Room
from drawing_check.shapes import read_shapes
from drawing_check.words import is_label, layer_kind, room_kind, room_name, written_size

ROOT = Path(__file__).parent.parent
RULES = load_rules(ROOT / "rules" / "delhi.yaml")
NORTH = [r for r in RULES if r.id == "NORTH"]
PAGE = Image.new("RGB", (900, 600), "white")


def status(findings, rule_id):
    return {f.status for f in findings if f.rule_id == rule_id}


def sheet(name="Page 1", image=PAGE, **plan):
    return Page(name, image, Plan(name, (0, 0, 10, 10), **plan))


def north(answer, **plan):
    return look([sheet(plot=(0, 0, 9, 9), **plan)], NORTH, answer)


def says(answer, what="An arrow and a letter."):
    return lambda prompt, image: "Here it is: " + json.dumps({"what": what, "answer": answer})


def test_the_red_box_sits_on_the_staircase():
    result = check(ROOT / "samples" / "narrow-stair.dxf", RULES)
    marked = next(iter(result.marked.values()))
    red = [x for x in range(marked.width) for y in range(0, marked.height, 5) if marked.getpixel((x, y)) == (204, 0, 0)]
    assert red and min(red) > marked.width / 2  # the stairs are right of the middle


def house(folder, plot, building, road, metres=6):
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = metres
    page = doc.modelspace()
    for layer, (x1, y1, x2, y2) in {"PLOT": plot, "BUILDING": building}.items():
        page.add_lwpolyline([(x1, y1), (x2, y1), (x2, y2), (x1, y2)], close=True, dxfattribs={"layer": layer})
    page.add_line(*road, dxfattribs={"layer": "ROAD"})
    doc.saveas(folder / "house.dxf")
    return [f for f in check(folder / "house.dxf", RULES).findings if f.rule_id == "SETBACK"]


def test_the_limit_depends_on_the_size_of_the_plot(tmp_path):
    road = ((0, -2), (10, -2))
    small = house(tmp_path, (0, 0, 10, 20), (0, 3, 10, 20), road)  # 200 m2: 3 m in front, nothing else
    assert {f.status for f in small} == {"pass"}
    large = house(tmp_path, (0, 0, 30, 20), (3, 3, 27, 17), ((0, -2), (30, -2)))  # 600 m2: 6 m in front
    assert [f.status for f in large] == ["fail", "pass", "pass", "pass"] and "needs 6.00" in large[0].note


def test_road_side_is_the_front_wherever_the_road_is(tmp_path):
    front = house(tmp_path, (0, 0, 20, 10), (4, 0, 20, 10), ((-2, 0), (-2, 10)))[0]
    assert front.status == "pass" and "4.00 m" in front.note


def test_a_picture_is_never_measured(tmp_path):
    PAGE.save(tmp_path / "plan.png")
    assert {f.status for f in check(tmp_path / "plan.png", RULES).findings} == {"cannot_tell"}


def test_a_pdf_without_words_says_so_for_every_page(tmp_path):
    PAGE.save(tmp_path / "plan.pdf", save_all=True, append_images=[PAGE])
    result = check(tmp_path / "plan.pdf", RULES)
    assert len(result.marked) == 2 and {f.status for f in result.findings} == {"cannot_tell"}


@pytest.mark.parametrize("name", ["bad.pdf", "bad.dxf", "bad.png", "notes.txt"])
def test_a_file_that_cannot_be_read_is_an_error(tmp_path, name):
    (tmp_path / name).write_text("this is not a drawing")
    with pytest.raises((ValueError, OSError)):
        check(tmp_path / name, RULES)


def test_dwg_without_a_converter_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr("drawing_check.drawing.odafc.is_installed", lambda: False)
    monkeypatch.setattr("drawing_check.drawing.shutil.which", lambda name: None)
    monkeypatch.delenv("DWG2DXF", raising=False)
    with pytest.raises(ValueError, match="free converter"):
        check(tmp_path / "plan.dwg", RULES)


@pytest.mark.parametrize("answer, status", [("yes", "pass"), ("no", "fail"), ("not sure", "cannot_tell"), ("probably", "cannot_tell")])
def test_code_turns_the_answer_into_a_result(answer, status):
    found = north(says(answer))[0]
    assert (found.status, found.by) == (status, "ai")


def test_a_model_that_breaks_is_reported_not_skipped():
    def broken(prompt, image):
        raise TimeoutError

    for ask in (broken, lambda *_: "I cannot help.", None):
        assert [f.status for f in north(ask)] == ["cannot_tell"]


def test_one_north_sign_is_enough_and_a_drawing_without_a_plot_cannot_fail():
    answers = iter(["no", "yes"])
    pages = [sheet("A", plot=(0, 0, 9, 9)), sheet("B", plot=(0, 0, 9, 9))]
    found = look(pages, NORTH, lambda p, i: says(next(answers))(p, i))
    assert [(f.status, f.page) for f in found] == [("pass", "B")]
    assert look([sheet()], NORTH, says("no"))[0].status == "cannot_tell"


def test_the_model_is_only_asked_about_what_code_cannot_read():
    pictures = []

    def ask(prompt, image):
        pictures.append(image)
        return says("no")(prompt, image)

    findings = check(ROOT / "samples" / "room-without-name.dxf", RULES, ask).findings
    rooms = [f for f in findings if f.rule_id == "ROOM-USE"]
    assert [(f.status, f.by) for f in rooms if f.by == "ai"] == [("fail", "ai")]
    assert len(pictures) == 2  # the room without a name, and the north sign
    assert all(max(p.size) >= 760 for p in pictures)


def test_the_model_is_never_asked_a_measured_rule():
    findings = check(ROOT / "samples" / "narrow-stair.dxf", RULES, says("yes")).findings
    assert status(findings, "STAIR-WIDTH") == {"fail"}


@pytest.mark.parametrize("rule", [{"check": "north"}, {"check": "door_width"}])
def test_a_rule_without_its_question_or_limit_is_refused(rule):
    with pytest.raises(ValidationError):
        Rule(id="X", clause="1", page=1, quotes=["x"], text="Half a rule", **rule)


def test_a_misspelled_check_is_refused():
    with pytest.raises(ValidationError):
        Rule(id="X", clause="1", page=1, quotes=["x"], check="stair_widht", text="Typo", min=1)


def test_grid_names():
    assert [grid.column_name(i) for i in (0, 25, 26, 27)] == ["A", "Z", "AA", "AB"]
    assert grid.cells_for((300, 300, 899, 599)) == ["B2", "C2"]


def test_the_report_is_written(tmp_path):
    result = check(ROOT / "samples" / "two-mistakes.dxf", RULES)
    report = save(result, tmp_path, "two-mistakes.dxf", RULES)
    assert report.read_bytes().startswith(b"%PDF") and (tmp_path / "two-mistakes-page-1.png").exists()


def rooms_of(name):
    return {p.name: {r.name: r for r in p.plan.rooms} for p in open_drawing(ROOT / "samples" / name).pages}


def test_floors_on_one_sheet_are_split_and_a_section_is_left_out():
    drawing = open_drawing(ROOT / "samples" / "two-floors.dxf")
    assert [p.name for p in drawing.pages] == ["GROUND FLOOR PLAN", "FIRST FLOOR PLAN"]
    assert any("SECTION A-A" in n for n in drawing.left_out)


def test_a_table_with_room_names_is_not_a_floor():
    drawing = open_drawing(ROOT / "samples" / "three-floors-and-a-table.dxf")
    assert [p.name for p in drawing.pages] == ["GROUND FLOOR PLAN", "FIRST FLOOR PLAN", "SECOND FLOOR PLAN"]
    assert any("no closed rooms" in n and "Living" in n for n in drawing.left_out)


@pytest.mark.parametrize(
    "name", ["two-floors.dxf", "two-floors-in-inches.dxf", "two-floors-wrong-units.dxf", "two-print-pages.dxf", "three-pages.pdf"]
)
def test_rooms_have_the_same_size_in_every_kind_of_file(name):
    ground, first = rooms_of(name).values()
    assert ground["LIVING"].area == pytest.approx(4.47 * 3.67, abs=0.03)
    assert first["STUDY"].width == pytest.approx(2.2, abs=0.01)


def test_doors_know_their_room_and_stairs_their_width():
    ground, first = (p.plan for p in open_drawing(ROOT / "samples" / "two-floors.dxf").pages)
    assert {round(d.width, 2) for d in ground.doors if any(r.name == "TOILET" for r in d.rooms)} == {0.7}
    assert [round(s.width, 3) for s in first.stairs] == [0.9]


def test_each_issue_quotes_the_line_with_its_own_limit():
    issues = [f for f in check(ROOT / "samples" / "two-floors.dxf", RULES).findings if f.status == "fail"]
    quotes = {f.rule_id: f.quote for f in issues}
    assert quotes["DOOR-WIDTH"] == "Width 0.75m" and "Above 100 and up to 250 3 0 0 0" in quotes["SETBACK"]


def one_room(kind, area=None, width=None, **more):
    room = Room("X", kind, (0, 0, 1, 1), area, width, **more)
    return {f.rule_id: f.status for f in measure(Plan("P", (0, 0, 1, 1), [room]), None, RULES)}


def test_a_toilet_between_the_two_limits_is_not_guessed():
    assert one_room("toilet", 3.0, 1.5)["BATH-WC-AREA"] == "pass"
    assert one_room("toilet", 2.0, 1.5)["BATH-WC-AREA"] == "cannot_tell"
    assert one_room("toilet", 1.0, 0.8) == {"WC-AREA": "fail", "WC-WIDTH": "fail"}


def test_a_room_that_may_be_hidden_by_furniture_does_not_fail():
    assert one_room("habitable", 8.0, 2.0, sure=False) == {"ROOM-AREA": "cannot_tell", "ROOM-WIDTH": "cannot_tell"}
    assert one_room("habitable", 8.0, 2.0) == {"ROOM-AREA": "fail", "ROOM-WIDTH": "fail"}


def test_written_and_measured_sizes_must_agree():
    assert one_room("kitchen", 9.0, 3.0, written=(1.2, 3.0)) == {"KITCHEN-AREA": "cannot_tell", "KITCHEN-WIDTH": "cannot_tell"}
    assert one_room("kitchen", written=(2.0, 3.0)) == {"KITCHEN-AREA": "pass", "KITCHEN-WIDTH": "pass"}


def test_a_room_name_nobody_knows_is_reported():
    assert one_room(None, 20, 4) == {"ROOM-AREA": "cannot_tell", "ROOM-WIDTH": "cannot_tell"}


def test_the_law_gives_no_width_for_the_door_of_a_store():
    store, bedroom = Room("STORE", "other", (0, 0, 1, 1)), Room("BED", "habitable", (0, 0, 1, 1))
    doors = [Door(0.6, (0, 0, 1, 1), [store]), Door(0.8, (0, 0, 1, 1), [store, bedroom])]
    found = [f for f in measure(Plan("P", (0, 0, 1, 1), doors=doors), 1.0, RULES) if f.rule_id == "DOOR-WIDTH"]
    assert [(f.status, f.note[:8]) for f in found] == [("fail", "Bed door")]


@pytest.mark.parametrize(
    "text, size",
    [
        ("12' x 11'", (3.66, 3.35)),
        ("9'-0\" X 13'-3\"", (2.74, 4.04)),
        ("5' X 11'6", (1.52, 3.51)),
        ("3.00 x 3.60", (3.0, 3.6)),
        ("3000x3600", (3.0, 3.6)),
        ("3.6m x 4.2m", (3.6, 4.2)),
        ("10 x 12", None),
        ('1/4" = 1\'-0"', None),
    ],
)
def test_written_sizes(text, size):
    found = written_size(text)
    assert found == (size and pytest.approx(size, abs=0.01))


@pytest.mark.parametrize(
    "text, kind",
    [
        ("MASTER\nBEDROOM\n12' X 10'", "habitable"),
        ("STORE ROOM", "other"),
        ("W.C.", "wc"),
        ("TOILET & BATH", "bath_wc"),
        ("Kichen", "kitchen"),
        ("HALL", "hall"),
        ("MAJLIS", None),
    ],
)
def test_room_names(text, kind):
    assert room_kind(room_name(text)) == kind


def test_two_words_under_each_other_are_one_name_and_a_dashed_line_is_no_wall():
    doc = ezdxf.new(setup=True)
    page = doc.modelspace()
    for words, y in (("MASTER", 10), ("BATH", 8)):
        page.add_text(words, height=1.2).set_placement((5, y))
    page.add_line((0, 0), (9, 0), dxfattribs={"linetype": "DASHED"})
    page.add_line((0, 5), (9, 5))
    shapes = read_shapes(page)
    assert [t[1] for t in shapes.texts] == ["MASTER BATH"] and len(shapes.lines["plain"]) == 1


def test_titles_are_not_rooms_and_layers_are_understood():
    assert not is_label("GROUND FLOOR PLAN") and not is_label("59 sq ft") and is_label("Bedroom1")
    assert [layer_kind(n) for n in ("A-WALL-EXT", "A-WALL-HATCH", "A-GLAZ", "0", "ROOMS-GUEST")] == [
        "wall",
        "skip",
        "window",
        "plain",
        "room",
    ]


def passage(page, *lines):
    return Passage(page, "", list(lines), list(lines))


LAW = Search(
    [
        passage(5, "Parking", "A car needs 23 sq.m of open parking"),
        passage(7, "Kitchen", "Width 1.5 m", "Height 2.75 m"),
        passage(9, "Doors open outwards"),
    ]
)


def reader(**answer):
    base = {"gives": "", "found": "no", "line": "1", "value": 0, "unit": "m"}
    return lambda prompt, schema: json.dumps(base | (answer if "Width 1.5 m" in prompt else {}))


def test_a_limit_comes_with_its_page_and_the_exact_line():
    best, _ = find_limit("minimum width of a kitchen", "m", "a house", LAW, reader(found="yes", line="2", value=1.5))
    assert (best.value, best.page, best.quote) == (1.5, 7, "Width 1.5 m")


@pytest.mark.parametrize("answer", [dict(found="yes", line="2", value=1.2), dict(found="yes", line="1", value=1.5), dict(found="no")])
def test_a_number_that_is_not_in_the_line_is_refused(answer):
    assert find_limit("minimum width of a kitchen", "m", "a house", LAW, reader(**answer))[0].value is None


def test_a_table_value_carries_the_heading_of_its_column():
    heads, rows = _headings([["No", "Part", "Small home", "Large home"], ["1", "Room", "Width 2.1 m", "Width 2.4 m"]], (0, []), 54)
    assert _row(54, "", heads[1], rows[0]).lines == ["Row: Room", "Small home: Width 2.1 m", "Large home: Width 2.4 m"]
    heads, rows = _headings([["2", "Door", "Width 0.9 m", "Width 1.0 m"]], heads, 55)  # the table runs over the page
    assert _row(55, "", heads[1], rows[0]).lines[2] == "Large home: Width 1.0 m"


def test_search_puts_the_right_page_first():
    assert LAW("minimum width of a kitchen", 1)[0].page == 7


@pytest.mark.skipif(not (ROOT / "law" / "law.pdf").exists(), reason="the official PDF is not downloaded")
def test_every_rule_quotes_the_official_document():
    pdf = ROOT / "law" / "law.pdf"
    assert missing_quotes(pdf, RULES) == []
    wrong = RULES[1].model_copy(update={"min": 8.5})
    assert missing_quotes(pdf, [wrong])


# ---------- drawings with single lines for walls, no road, and mistakes in how they were drawn ----------


def test_floors_take_their_title_from_outside_the_plot():
    assert list(check(ROOT / "samples" / "three-floors-no-road.dxf", RULES).marked) == ["GROUND FLOOR", "FIRST FLOOR", "SECOND FLOOR"]


def test_without_a_road_a_front_that_is_too_small_on_every_side_is_an_issue():
    result = check(ROOT / "samples" / "three-floors-no-road.dxf", RULES)
    issue = next(f for f in result.findings if f.rule_id == "SETBACK" and f.status == "fail")
    assert issue.page == "SECOND FLOOR" and "right side this floor comes 2.50 m closer to the edge than GROUND FLOOR" in issue.note
    assert "SETBACK" not in {
        f.rule_id for f in check(ROOT / "samples" / "three-floors-no-road-clean.dxf", RULES).findings if f.status == "fail"
    }


def test_a_wall_on_the_wrong_layer_still_ends_the_room():
    result = check(ROOT / "samples" / "three-floors-no-road.dxf", RULES)
    assert any(f.note.startswith("Bedroom 1: 45.50 m2") for f in result.findings)  # 7 x 6.5, and not the whole floor
    assert [(f.page, f.rule_id) for f in result.faults] == [
        ("GROUND FLOOR", "OPEN-OUTLINE"),
        ("FIRST FLOOR", "WRONG-LAYER"),
        ("SECOND FLOOR", "DRAWN-TWICE"),
    ]


def test_an_outline_that_almost_closes_is_still_measured():
    notes = [f.note for f in check(ROOT / "samples" / "three-floors-no-road.dxf", RULES).findings]
    assert any(n.startswith("Kitchen: 7.20 m2") for n in notes) and any(n.startswith("Kitchen: 2.40 m") for n in notes)


@pytest.mark.parametrize("wide, expected", [(0.5, "fail"), (0.8, "cannot_tell"), (0.0, "cannot_tell")])
def test_a_window_only_fails_when_no_normal_height_is_enough(wide, expected):
    room = Room("BEDROOM", "habitable", (0, 0, 4, 5), 20.0, 4.0, True, windows=wide)
    assert status(measure(Plan("FIRST FLOOR", (0, 0, 4, 5), [room]), 1.0, RULES), "WINDOW-AREA") == {expected}


def test_the_page_checks_nothing_until_a_file_is_chosen():
    from streamlit.testing.v1 import AppTest

    page = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert not page.metric and not page.exception and "Nothing has been checked yet" in page.info[0].value


def test_a_broken_shape_is_reported_and_does_not_stop_the_check(tmp_path, monkeypatch):
    from drawing_check import shapes

    real, seen = shapes._Reader._line, []

    def breaks_once(self, *args):
        if not seen:
            seen.append(1)
            raise ValueError("broken")
        real(self, *args)

    monkeypatch.setattr(shapes._Reader, "_line", breaks_once)
    result = check(ROOT / "samples" / "clean.dxf", RULES)
    assert result.left_out == ["1 shapes on the sheet Model are broken in the file and could not be read."] and result.findings


def test_a_changed_law_is_refused_and_not_kept(tmp_path, monkeypatch):
    from drawing_check import law

    monkeypatch.setattr(law, "_download", lambda url: b"another document")
    with pytest.raises(ValueError, match="may have changed"):
        law.fetch("https://example.org/law.pdf", "0" * 64, tmp_path)
    assert not list(tmp_path.iterdir())


# ---------- the web page ----------


def test_words_from_a_drawing_cannot_change_the_page():
    evil = "<img src=x onerror=alert(1)>"
    f = Finding(rule_id="ROOM-WIDTH", status="fail", note=evil, page=evil, what=evil, value=2.0, need=2.4, unit="m", number=1)
    rule = next(r for r in RULES if r.id == "ROOM-WIDTH")
    result = Result([f], {evil: PAGE}, {}, faults=[f.model_copy(update={"rule_id": "OPEN-OUTLINE"})])
    page = cards.alert(f, rule, None) + cards.fault(result.faults[0], None) + cards.summary(evil, True, result)
    assert "<img" not in page + cards.lines([("ROOM-WIDTH", f)], "fail") + cards.matrix(result, RULES)


def test_an_alert_shows_the_size_the_limit_and_the_words_of_the_law():
    result = check(ROOT / "samples" / "two-floors.dxf", RULES)
    i, f = next((i, f) for i, f in enumerate(result.findings) if f.rule_id == "DOOR-WIDTH" and f.status == "fail")
    card = cards.alert(f, next(r for r in RULES if r.id == f.rule_id), result.crops[i])
    for words in ("Toilet door is too narrow", "0.70 m", "needs 0.75 m", "0.05 m short (7%)", "Width 0.75m", "page 55", "data:image/jpeg"):
        assert words in card


def test_issues_and_drawing_mistakes_are_numbered_per_floor():
    result = check(ROOT / "samples" / "three-floors-no-road.dxf", RULES)
    for floor in result.marked:
        numbers = [f.number for f in result.findings + result.faults if f.page == floor and f.number]
        assert numbers == list(range(1, len(numbers) + 1))
    assert [s.name for s in result.steps] == ["Read", "Measure", "Look", "Mark"] and all(s.seconds >= 0 for s in result.steps)


def test_the_page_shows_the_results_of_an_example():
    from streamlit.testing.v1 import AppTest

    page = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    page.selectbox[0].select("two-floors-clean.dxf").run()
    assert not page.exception and not page.error and [t.label for t in page.tabs][-2:] == ["All rules", "All measurements"]
