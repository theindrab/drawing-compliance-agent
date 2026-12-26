"""Compares each floor with the rules. Plain code, no AI, so the same drawing always gives the same answer.

When something needed is missing or not clear, the answer is "cannot tell", never "pass".
"""

import re

from .models import Box, Finding, Rule
from .plans import Plan
from .rooms import Room

WINDOW_HEIGHT = 2.75  # metres; a normal room in the bye-laws is this high, so no window in it is higher
TOLERANCE = 0.001  # 1 mm, so 2.9999 m from rounding still counts as 3 m

# Which rules a kind of room must meet. For a word such as "toilet" the drawing does not say if a bath and a W.C. share the room.
LIMITS = {
    "habitable": "room",
    "kitchen": "kitchen",
    "pantry": "pantry",
    "bath": "bath",
    "wc": "wc",
    "bath_wc": "bath_wc",
    "garage": "garage",
    "passage": "passage",
}
SMALL_DOOR = {"kitchen", "bath", "wc", "bath_wc", "toilet"}


def measure(plan: Plan, scale: float | None, rules: list[Rule], two_rooms: bool = False) -> list[Finding]:
    """two_rooms: the home has exactly two habitable rooms, so the second one may be smaller."""
    by_check = {r.check: r for r in rules}
    found = []
    if not plan.site_only:
        smallest = (
            min((r for r in plan.rooms if r.kind == "habitable"), key=lambda r: _value(r, "area") or 0, default=None) if two_rooms else None
        )
        for room in plan.rooms:
            found += _room(room, by_check, room is smallest)
        if scale:
            found += _doors(plan, by_check.get("door_width"))
            found += _stairs(plan, by_check.get("stair_width"))
            found += _openings(plan, by_check.get("openings"))
    return [f.model_copy(update={"page": plan.title}) for f in found]


def _unsure(rule: Rule, note: str, box: Box | None = None) -> Finding:
    return Finding(rule_id=rule.id, status="cannot_tell", note=note, box=box)


def _quote(rule: Rule, need: float) -> str:
    """A rule can have two limits, such as 0.9 m and 0.75 m. This is the line with the one that was used."""
    return next((q for q in rule.quotes if need in [float(n) for n in re.findall(r"\d+(?:\.\d+)?", q)]), rule.quotes[0])


def _judge(rule: Rule, value: float, what: str, box: Box | None, need: float | None = None) -> Finding:
    need = rule.min if need is None else need
    note = f"{what}: {value:.2f} {rule.unit}, needs {need:.2f} {rule.unit}."
    status = "pass" if value >= need - TOLERANCE else "fail"
    return Finding(
        rule_id=rule.id, status=status, note=note, box=box, quote=_quote(rule, need), what=what, value=value, need=need, unit=rule.unit
    )


# ---------- rooms ----------


def _value(room: Room, side: str) -> float | None:
    if room.area is not None:
        return room.area if side == "area" else room.width
    return (room.written[0] * room.written[1] if side == "area" else min(room.written)) if room.written else None


def _room(room: Room, by_check: dict[str, Rule], is_second: bool) -> list[Finding]:
    found = []
    for side in ("area", "width"):
        if room.kind == "open":  # its parts are listed one by one
            continue
        if room.kind is None:
            if rule := by_check.get(f"room_{side}"):
                why = (
                    f'"{room.name.title()}" is not a room name this tool knows, so its limit is not known.'
                    if room.name
                    else "This room has no name, so its limit is not known."
                )
                found.append(_unsure(rule, why, room.box))
        elif room.kind == "hall":  # a living room or a passage: only a big one is clear
            if rule := by_check.get(f"room_{side}"):
                result = _size(rule, room, side)
                found.append(
                    result
                    if result.status != "fail"
                    else _unsure(rule, f"{result.note} If this hall is a passage, only its width counts.", room.box)
                )
        elif room.kind in ("toilet", "bath") and room.name:
            small, big = by_check.get(f"{'wc' if room.kind == 'toilet' else 'bath'}_{side}"), by_check.get(f"bath_wc_{side}")
            if small and big:
                found.append(_toilet(small, big, room, side))
        elif rule := by_check.get(f"{LIMITS.get(room.kind)}_{side}"):
            found.append(_size(rule, room, side, rule.second if is_second and rule.second else None))
    return found


def _toilet(small: Rule, big: Rule, room: Room, side: str) -> Finding:
    """Big enough for both is a pass, too small for either is an issue. In between it depends on what is inside."""
    low, high = _size(small, room, side), _size(big, room, side)
    if high.status == "pass" or low.status == "cannot_tell" or low.status == "fail":
        return high if high.status == "pass" else low
    if small.min == big.min:
        return low
    return _unsure(
        big, f"{high.note} That is enough only if the bath and the W.C. are in separate rooms ({small.min:.2f} {small.unit}).", room.box
    )


def _size(rule: Rule, room: Room, side: str, need: float | None = None) -> Finding:
    """Measured size first. The size written in the room is the second opinion, and when the two disagree a person must look."""
    name, need = room.name.title(), rule.min if need is None else need
    written = (room.written[0] * room.written[1] if side == "area" else min(room.written)) if room.written else None
    if room.area is None:
        if written is None:
            return _unsure(rule, f"{name}: not measured, because {room.why}.", room.box)
        result = _judge(rule, written, name, room.box, need)
        return result.model_copy(
            update={"note": f"{result.note} This is the size written on the drawing. It was not measured, because {room.why}."}
        )
    value = room.area if side == "area" else room.width
    result = _judge(rule, value, name, room.box, need)
    if written is not None and abs(written - value) > 0.05 * value:
        second = _judge(rule, written, name, room.box, need)
        if written > value and not room.sure:
            return second.model_copy(
                update={
                    "note": f"{second.note} This is the size written on the drawing. Lines inside the room, such as furniture, made it hard to measure."
                }
            )
        if abs(written - value) > 0.2 * value:  # so far apart that the lines around the name are probably not its walls
            result, second = second, result
            note = f"{result.note} This is the size written on the drawing. The lines around the name give {value:.2f} {rule.unit}."
        else:
            note = f"{result.note} The size written on the drawing gives {written:.2f} {rule.unit}."
        if second.status != result.status:
            return _unsure(rule, f"{note} The two do not agree, so measure it by hand.", room.box)
        return result.model_copy(update={"note": f"{note} The two do not agree, but both give the same result."})
    if side == "width" and room.kind == "passage" and not room.exact and result.status == "pass":
        return _unsure(rule, f"{name}: it is not a simple rectangle, so its narrowest place was not measured.", room.box)
    if not room.exact and abs(value - need) < (0.03 if side == "width" else 0.02 * need):
        return _unsure(rule, f"{result.note} That is too close to call for a room with this shape. Measure it by hand.", room.box)
    if result.status == "fail" and not room.sure and written is None:
        return _unsure(rule, f"{result.note} Furniture lines may hide a part of the room, so measure it by hand.", room.box)
    if result.status == "fail" and room.dividers:
        return _unsure(
            rule, f"{result.note} One of its walls is not on a wall layer, so it may not be a wall. Measure it by hand.", room.box
        )
    return result


# ---------- doors, stairs and windows ----------


def _doors(plan: Plan, rule: Rule | None) -> list[Finding]:
    """The door of a kitchen, a bath or a W.C. may be smaller. The law gives no width for the door of a store or a lobby."""
    if not rule:
        return []
    if not plan.doors:
        return [_unsure(rule, "No doors were found on this floor.")]
    found = []
    for i, door in enumerate(plan.doors, 1):
        called = lambda r: r.name.title().split(" / ")[0]
        kinds = [(k, r) for r in door.rooms for k in (r.parts or [r.kind])]
        small = next((r for k, r in kinds if k in SMALL_DOOR and not r.parts), None)
        living = next((r for k, r in kinds if k in ("habitable", "hall") or r.parts and k in SMALL_DOOR), None)
        nameless = next((r for k, r in kinds if k is None), None)
        if small:
            found.append(_judge(rule, door.width, f"{called(small)} door", door.box, rule.second))
        elif living and living.kind == "hall":
            result = _judge(rule, door.width, f"{called(living)} door", door.box)
            found.append(
                result
                if result.status == "pass"
                else _unsure(rule, f"{result.note} It is not clear if this hall is a living room.", door.box)
            )
        elif living and living.parts and set(living.parts) & SMALL_DOOR and rule.second <= door.width < rule.min:
            found.append(
                _unsure(
                    rule,
                    f"Door {i}: {door.width:.2f} m. It opens into a space with a kitchen and a living room in it. A kitchen needs {rule.second:.2f} m, a living room {rule.min:.2f} m.",
                    door.box,
                )
            )
        elif living:
            found.append(_judge(rule, door.width, f"{called(living)} door", door.box))
        elif nameless or not door.rooms:
            found.append(_unsure(rule, f"Door {i} does not belong to a room with a known name.", door.box))
    return found


def _stairs(plan: Plan, rule: Rule | None) -> list[Finding]:
    if not rule:
        return []
    if not plan.stairs:
        return [_unsure(rule, "No stairs were found on this floor. If there are none, this is fine.")]
    found = []
    for i, stair in enumerate(plan.stairs, 1):
        result = _judge(rule, stair.width, f"Staircase, flight {i}", stair.box)
        if stair.narrow and result.status == "pass" and stair.narrow < rule.min - TOLERANCE:
            result = _unsure(
                rule,
                f"{result.note} A line runs along the middle. If that is a rail and not an arrow, one side is only {stair.narrow:.2f} m wide.",
                stair.box,
            )
        found.append(result)
    return found


def _openings(plan: Plan, rule: Rule | None) -> list[Finding]:
    """A plan shows how wide a window is, not how high. So code works out how high it would have to be."""
    rooms = [r for r in plan.rooms if r.windows is not None]
    if not rule or not rooms:
        return []
    found, open_, none = [], [], []
    for room in rooms:
        name, need = room.name.title(), room.area / rule.min
        if not room.windows:
            none.append(name)
            continue
        high = need / room.windows
        if high > WINDOW_HEIGHT + TOLERANCE and room.exact and room.sure and not room.dividers:
            found.append(
                Finding(
                    rule_id=rule.id,
                    status="fail",
                    box=room.box,
                    what=f"{name}, largest possible window",
                    value=room.windows * WINDOW_HEIGHT,
                    need=need,
                    unit="m2",
                    note=f"{name}: {room.area:.2f} m2 needs {need:.2f} m2 of window. "
                    f"The windows are {room.windows:.2f} m wide together, so they would have to be {high:.2f} m high. A normal room is only {WINDOW_HEIGHT} m high.",
                )
            )
        else:
            open_.append(f"{name} {high:.2f} m")
    if open_:
        found.append(_unsure(rule, f"A plan does not show how high windows are. They must be at least this high: {', '.join(open_)}."))
    if none:
        found.append(
            _unsure(rule, f"No window was found in the walls of: {', '.join(none)}. It may be drawn in a way this tool does not know.")
        )
    return found


# ---------- the plot ----------

SIDES = ("left", "right", "bottom", "top")


def _gaps(plan: Plan) -> dict[str, tuple[float, Box]]:
    """The free space on each side of the house, in drawing units, and where it is."""
    p, b = plan.plot, plan.building
    return {
        "left": (b[0] - p[0], (p[0], b[1], b[0], b[3])),
        "right": (p[2] - b[2], (b[2], b[1], p[2], b[3])),
        "bottom": (b[1] - p[1], (b[0], p[1], b[2], b[1])),
        "top": (p[3] - b[3], (b[0], b[3], b[2], p[3])),
    }


def _front_unknown(plan: Plan, scale: float, rule: Rule, row, area: float, below: Plan | None) -> Finding:
    """Without a road nobody knows the front. But when no side is wide enough for the front, it is an issue wherever the road is."""
    gaps = {side: gap * scale for side, (gap, _) in _gaps(plan).items()}
    wide = [side for side in SIDES if gaps[side] >= row.front - TOLERANCE]
    sizes = ", ".join(f"{side} {gaps[side]:.2f} m" for side in SIDES)
    quote = f"Front Rear Side(1) Side(2): {row.quote}"
    if wide:
        note = f"The drawing does not show where the road is, so the front side is not known. A plot of {area:.0f} m2 needs {row.front:.2f} m at the front. Free space: {sizes}. Only the {' and the '.join(wide)} side has enough for a front."
        return Finding(rule_id=rule.id, status="cannot_tell", note=note, page=plan.title, quote=quote)
    side, extra = min(SIDES, key=gaps.get), ""
    if below:
        closer = {s: gap * scale - gaps[s] for s, (gap, _) in _gaps(below).items()}
        if max(closer.values()) > 0.05:
            side = max(SIDES, key=closer.get)
            extra = f" On the {side} side this floor comes {closer[side]:.2f} m closer to the edge than {below.title}."
    note = f"Front setback, plot of {area:.0f} m2: needs {row.front:.2f} m, and no side has that much. Free space: {sizes}.{extra}"
    widest = {"what": "Front setback, widest free side", "value": max(gaps.values()), "need": row.front, "unit": "m"}
    return Finding(rule_id=rule.id, status="fail", note=note, page=plan.title, quote=quote, box=_gaps(plan)[side][1], **widest)


def setbacks(plan: Plan, scale: float, rule: Rule, below: Plan | None = None) -> list[Finding]:
    """The limits depend on the plot, so the plot is measured first. The road side is the front. below: the lowest floor, on the same plot."""
    unsure = lambda why: [_unsure(rule, why).model_copy(update={"page": plan.title})]
    p, b = plan.plot, plan.building
    if not p:
        return unsure(plan.plot_why)
    if not b:
        return unsure("The outline of the building was not found inside the plot.")
    if plan.road == "many":
        return unsure("There is a road on more than one side, so the front side is not clear.")
    gaps = _gaps(plan)
    area = (p[2] - p[0]) * (p[3] - p[1]) * scale**2
    row = next(r for r in rule.table if area <= r.up_to)
    if not plan.road:
        if row.front == 0 or min(g for g, _ in gaps.values()) * scale < 0.3 and plan.building_from_walls:
            return unsure("The drawing does not show where the road is, so the front side is not known.")
        return [_front_unknown(plan, scale, rule, row, area, below)]
    rear = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}[plan.road]
    # Side 1 is the side with the higher limit, so it is compared with the wider gap.
    sides = sorted((s for s in gaps if s not in (plan.road, rear)), key=lambda s: -gaps[s][0])
    metres = rule.model_copy(update={"unit": "m"})
    found = []
    for name, side, need in (
        ("Front", plan.road, row.front),
        ("Rear", rear, row.rear),
        ("Side 1", sides[0], row.side1),
        ("Side 2", sides[1], row.side2),
    ):
        gap, place = gaps[side]
        result = _judge(metres, gap * scale, f"{name} setback, plot of {area:.0f} m2", place, need)
        if plan.building_from_walls and result.status == "fail" and gap * scale < 0.3:
            result = _unsure(rule, f"{result.note} The wall that touches the edge may be a boundary wall and not the house.", place)
        found.append(result.model_copy(update={"page": plan.title, "quote": f"Front Rear Side(1) Side(2): {row.quote}"}))
    return found
