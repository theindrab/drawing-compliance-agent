"""python -m drawing_check samples/two-mistakes.dxf      check a drawing
python -m drawing_check verify                        are the quoted words really in the official PDF? no AI
python -m drawing_check find "minimum width of a kitchen" m      look up a limit in the official PDF, with a free local model
"""

import argparse
import sys
from pathlib import Path

import yaml

from .check import check, grouped, save
from .law import Search, fetch, find_limit, missing_quotes, passages
from .look import MODELS
from .models import load_rules

ROOT = Path(__file__).parent.parent
RULES = ROOT / "rules" / "delhi.yaml"
LABEL = {"fail": "FAIL", "cannot_tell": "CANNOT TELL", "pass": "pass"}


def main() -> int:
    parser = argparse.ArgumentParser(prog="drawing_check", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", help="a DXF, DWG, PDF, PNG or JPG file, or: verify, find")
    parser.add_argument("ask", nargs="*", help="for find: the question and the unit, m or m2")
    parser.add_argument("--rules", default=str(RULES))
    parser.add_argument("--out", default="out", help="folder for the report and the marked pages")
    parser.add_argument("--model", choices=MODELS, default="none", help="who answers the look rules: local is free, claude costs money")
    args = parser.parse_args()
    try:
        rules = load_rules(args.rules)
        if args.what in ("verify", "find"):
            setup = yaml.safe_load((ROOT / "rules" / "questions.yaml").read_text(encoding="utf-8"))
            pdf = fetch(setup["document"]["url"], setup["document"]["sha256"], ROOT / "law")
            return verify(pdf, rules) if args.what == "verify" else find(pdf, setup["building"], *args.ask)
        result = check(args.what, rules, MODELS[args.model]())
    except (ValueError, OSError, TypeError, ImportError) as error:
        print(f"Could not do this: {error}", file=sys.stderr)
        return 2
    by_id = {r.id: r for r in rules}
    for floor in result.marked:
        print(f"\n== {floor}")
        if floor in result.notes:
            print(result.notes[floor])
        for ids, f in sorted(grouped([f for f in result.findings if f.page == floor]), key=lambda p: list(LABEL).index(p[1].status)):
            place = f"  [{', '.join(f.cells[:4])}]" if f.status == "fail" and f.cells else ""
            print(f"{LABEL[f.status]:<12} {ids:<14} {f.note}{place}")
            if f.status == "fail":
                print(f"{'':<27} {by_id[f.rule_id].clause}, page {by_id[f.rule_id].page}")
        for f in result.faults:
            if f.page == floor:
                print(f"{'DRAWING':<12} {f.rule_id:<14} {f.note}")
    if result.left_out:
        print("\n== In the file, but not checked", *result.left_out, sep="\n")
    print(f"\nReport: {save(result, args.out, Path(args.what).name, rules)}")
    return 1 if any(f.status == "fail" for f in result.findings) else 0


def verify(pdf: Path, rules: list) -> int:
    lost = missing_quotes(pdf, rules)
    print(
        "\n".join(["Not found in the document:", *lost]) if lost else f"All {len(rules)} rules quote words that are really in the document."
    )
    return 1 if lost else 0


def find(pdf: Path, building: str, ask: str, unit: str = "m") -> int:
    best, options = find_limit(ask, unit, building, Search(passages(pdf)))
    print(
        f'Best answer: {best.value} {best.unit}, page {best.page}: "{best.quote}"'
        if best.value is not None
        else f"Nothing found. {best.why}"
    )
    if len(options) > 1:
        print(
            "Also possible. Read these before you approve one:",
            *(f'  {o.value} {o.unit}, page {o.page}: "{o.quote}"' for o in options if o != best),
            sep="\n",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
