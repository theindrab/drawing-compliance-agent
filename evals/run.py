"""Scores the measured rules on made-up drawings with known mistakes. Exits with an error if anything is missed or invented.

golden.json has single plans. golden-floors.json has drawings with several floors, and each mistake must be found on the right floor.
"""

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from drawing_check.check import check
from drawing_check.models import load_rules

HERE = Path(__file__).parent


def one(case: tuple[str, dict]) -> tuple[str, dict, set, set, set, set]:
    """What was found, as (floor, rule). A single plan has no floor in its answer."""
    name, want = case
    rules = [r for r in load_rules(HERE.parent / "rules" / "delhi.yaml") if r.check not in ("room_name", "north")]
    many = isinstance(want["fail"], dict)
    result = check(HERE.parent / "samples" / (name if many else f"{name}.dxf"), rules)
    pick = lambda status: {(f.page if many else "", f.rule_id) for f in result.findings if f.status == status}
    return (
        name,
        want,
        pick("fail"),
        pick("cannot_tell"),
        set(result.marked) if many else set(),
        {(f.page, f.rule_id) for f in result.faults},
    )


def score() -> dict:
    cases = [c for file in ("golden.json", "golden-floors.json") for c in json.loads((HERE / file).read_text(encoding="utf-8")).items()]
    total = dict.fromkeys(
        ["mistakes", "found", "false alarms", "unclear", "said cannot tell", "wrong cannot tell", "floors", "floors found"], 0
    )
    with ProcessPoolExecutor(4) as pool:
        for name, want, fails, unsure, floors, drawn in pool.map(one, cases):
            wanted, open_ = (
                {(floor, rule) for floor, rules in w.items() for rule in rules} if isinstance(w, dict) else {("", rule) for rule in w}
                for w in (want["fail"], want["cannot_tell"])
            )
            right_floors = set(want["fail"]) if isinstance(want["fail"], dict) else set()
            wanted_drawn = {(floor, rule) for floor, rules in want.get("drawing", {}).items() for rule in rules}
            good = drawn == wanted_drawn and fails == wanted and unsure == open_ and floors == right_floors
            print(f"{'ok ' if good else 'BAD'} {name:<28} issues: {_list(fails)}; cannot tell: {_list(unsure)}")
            total["mistakes"] += len(wanted) + len(wanted_drawn)
            total["found"] += len(fails & wanted) + len(drawn & wanted_drawn)
            total["false alarms"] += len(fails - wanted) + len(drawn - wanted_drawn) + len(floors - right_floors)
            total["unclear"] += len(open_)
            total["said cannot tell"] += len(unsure & open_)
            total["wrong cannot tell"] += len(unsure - open_)
            total["floors"] += len(right_floors)
            total["floors found"] += len(floors & right_floors)
    return total


def _list(found: set) -> str:
    return ", ".join(f"{floor}: {rule}" if floor else rule for floor, rule in sorted(found)) or "-"


if __name__ == "__main__":
    t = score()
    print(
        f"\nMistakes found: {t['found']} of {t['mistakes']}. False alarms: {t['false alarms']}. Floors found: {t['floors found']} of {t['floors']}."
    )
    print(
        f"Unclear rules marked cannot tell: {t['said cannot tell']} of {t['unclear']}. Clear rules marked cannot tell: {t['wrong cannot tell']}."
    )
    perfect = (
        t["found"] == t["mistakes"]
        and t["said cannot tell"] == t["unclear"]
        and t["floors"] == t["floors found"]
        and not t["false alarms"]
        and not t["wrong cannot tell"]
    )
    raise SystemExit(0 if perfect else 1)
