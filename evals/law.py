"""Scores the bye-law reader on questions answered by hand. python evals/law.py --set test"""

import argparse
import time
from pathlib import Path

import yaml

from drawing_check import ollama
from drawing_check.law import Search, fetch, find_limit, passages

ROOT = Path(__file__).parent.parent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=("dev", "test", "final"), default="dev")
    parser.add_argument("--model")
    parser.add_argument("--part", type=int, choices=(1, 2), help="only half of the questions, to keep a run short")
    args = parser.parse_args()
    setup = yaml.safe_load((ROOT / "rules" / "questions.yaml").read_text(encoding="utf-8"))
    search = Search(passages(fetch(setup["document"]["url"], setup["document"]["sha256"], ROOT / "law")))
    n = dict.fromkeys(("right", "missed", "wrong", "silent", "listed", "in document", "not in document"), 0)
    started = time.time()
    questions = yaml.safe_load((ROOT / "evals" / "law.yaml").read_text(encoding="utf-8"))[args.set]
    for q in questions[(args.part or 1) - 1 :: 2 if args.part else 1]:
        got, options = find_limit(q["ask"], q["unit"], setup["building"], search, lambda p, s: ollama.ask(p, s, model=args.model))
        n["in document" if q["value"] is not None else "not in document"] += 1
        kind = (
            ("silent" if q["value"] is None else "missed")
            if got.value is None
            else "right"
            if got.value == q["value"] and got.page == q["page"]
            else "wrong"
        )
        n[kind] += 1
        n["listed"] += any(o.value == q["value"] and o.page == q["page"] for o in options)
        print(
            f'{kind:<7} {q["ask"]}: {got.value} {got.unit} p.{got.page} "{got.quote}" {got.why}'
            + (f"   [{len(options)} possible: {sorted({o.value for o in options})}]" if len(options) > 1 else "")
        )
    print(f"\n{args.model or ollama.DEFAULT}, {args.set} set, {time.time() - started:.0f} s")
    print(f"Limits found, with the right page: {n['right']} of {n['in document']} (missed {n['missed']}). Wrong limits: {n['wrong']}.")
    print(f"The right limit is among the ones shown to a person: {n['listed']} of {n['in document']}")
    print(f'Said "not in the document" when that is true: {n["silent"]} of {n["not in document"]}')


if __name__ == "__main__":
    main()
