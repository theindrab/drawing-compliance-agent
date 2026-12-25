"""Scores a real vision model on the look rules. python evals/look.py --set test --model qwen3.5:4b"""

import argparse
import sys
import tempfile
import time
from pathlib import Path

import yaml

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "samples"))
from make_samples import plan  # noqa: E402

from drawing_check.check import check  # noqa: E402
from drawing_check.look import claude, local  # noqa: E402
from drawing_check.models import load_rules  # noqa: E402


def truth(case: dict) -> dict[str, list[str]]:
    """Code reads the names itself. The model is only asked about the rooms without one, and there the right answer is always "fail"."""
    nameless = [n for n in case.get("names", []) if not any(c.isalpha() for c in n) or " x " in n or "sq" in n]
    return {
        "ROOM-USE": ["fail"] * len(nameless),
        "NORTH": ["pass" if case.get("north", "arrow") == "arrow" else "fail"],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=("dev", "test"), default="dev")
    parser.add_argument("--model", default="qwen3.5:4b", help="an Ollama model, or claude")
    args = parser.parse_args()
    rules = [r for r in load_rules(HERE.parent / "rules" / "delhi.yaml") if r.check in ("room_name", "north")]
    ask = claude() if args.model == "claude" else local(args.model)
    score, started = {r.id: {"right": 0, "missed": 0, "false alarm": 0, "cannot tell": 0} for r in rules}, time.time()
    for n, case in enumerate(yaml.safe_load((HERE / "look.yaml").read_text(encoding="utf-8"))[args.set]):
        with tempfile.TemporaryDirectory() as folder:
            plan("plan", folder=folder, **case | {"names": [*case.get("names", ["LIVING", "BEDROOM"]), "KITCHEN", "BATH"]})
            findings = check(Path(folder) / "plan.dxf", rules, ask).findings
        for rule_id, wants in truth(case).items():
            for want, f in zip(wants, [f for f in findings if f.rule_id == rule_id and f.by == "ai"], strict=True):
                kind = (
                    "right"
                    if f.status == want
                    else "cannot tell"
                    if f.status == "cannot_tell"
                    else "missed"
                    if want == "fail"
                    else "false alarm"
                )
                score[rule_id][kind] += 1
                if kind != "right":
                    print(f"plan {n + 1} {rule_id}: {kind}. {f.note}")
    print(f"\n{args.model}, {args.set} set, {time.time() - started:.0f} s")
    for rule_id, s in score.items():
        print(f"{rule_id:<12} " + ", ".join(f"{k}: {v}" for k, v in s.items()))
    print(f"Right: {sum(s['right'] for s in score.values())} of {sum(sum(s.values()) for s in score.values())}")


if __name__ == "__main__":
    main()
