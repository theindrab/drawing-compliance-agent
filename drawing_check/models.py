"""The shapes of the data. Pydantic refuses a rule or a finding with a missing or wrong part."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, model_validator

Status = Literal["pass", "fail", "cannot_tell"]
Check = Literal[
    "setbacks",
    "room_area",
    "room_width",
    "kitchen_area",
    "kitchen_width",
    "pantry_area",
    "pantry_width",
    "bath_area",
    "bath_width",
    "wc_area",
    "wc_width",
    "bath_wc_area",
    "bath_wc_width",
    "garage_area",
    "garage_width",
    "passage_width",
    "door_width",
    "stair_width",
    "openings",
    "room_name",
    "north",
]
Box = tuple[float, float, float, float]  # left, bottom, right, top


class Setback(BaseModel):
    """One row of the setback table: the limits in metres for a plot of up to this many square metres."""

    up_to: float
    front: float
    rear: float
    side1: float
    side2: float
    quote: str


class Rule(BaseModel):
    id: str
    clause: str
    check: Check  # a spelling mistake here is refused, so no rule is dropped quietly
    text: str
    page: int  # where it is in the official PDF
    quotes: list[str]  # the exact words there
    min: float | None = None
    second: float | None = None  # a lower limit for the second room, or for a kitchen or bath door
    table: list[Setback] | None = None
    unit: str = ""
    question: str | None = None  # for the vision model: yes means pass

    @model_validator(mode="after")
    def is_complete(self):
        need = {"room_name": "question", "north": "question", "setbacks": "table"}.get(self.check, "min")
        if getattr(self, need) is None:
            raise ValueError(f"{self.id} needs a {need}.")
        return self


class Finding(BaseModel):
    rule_id: str
    status: Status
    note: str
    by: Literal["code", "ai"] = "code"
    page: str = ""  # which floor
    box: Box | None = None  # where it is, in the drawing's own units
    quote: str = ""  # the words of the document that give this limit
    cells: list[str] = []  # where it is on the grid, such as F4
    what: str = ""  # what was measured, such as "Kitchen door"
    value: float | None = None  # the measured size, and the least it may be
    need: float | None = None
    unit: str = ""
    number: int = 0  # the number of an issue on its floor. The same number is on the picture


def load_rules(path: str | Path) -> list[Rule]:
    return [Rule(**r) for r in yaml.safe_load(Path(path).read_text(encoding="utf-8"))]
