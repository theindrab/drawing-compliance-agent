# Drawing Compliance Agent

[![CI](https://github.com/theindrab/drawing-compliance-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/theindrab/drawing-compliance-agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-1f2328)

**Checks a house drawing against the Delhi building bye-laws, floor by floor. Code measures. AI only looks at what code cannot measure.**

Give it a CAD file or a PDF with many floors. Every rule ends as **pass**, **fail** or **cannot tell**, with the exact words of the law, the page, and the place on the drawing.

It is a prototype. A qualified person must confirm every result.

## Demo

![The web page after a check. Two floors were found, with six issues. Each issue has a number on the plan and a card with the measured size, the limit, the words of the law and how it was found.](docs/page.png)

```text
$ python -m drawing_check samples/two-floors.dxf

== GROUND FLOOR PLAN
FAIL         DOOR-WIDTH     Toilet door: 0.70 m, needs 0.75 m.  [D4, D5]
                            7.1.3, Table 7.1, row 11, page 55
FAIL         SETBACK        Front setback, plot of 176 m2: 2.50 m, needs 3.00 m.  [B7, C7, D7, E7]
                            Annexure, minimum setbacks for residential plots, page 154
CANNOT TELL  WINDOW-AREA    A plan does not show how high windows are. They must be at least this high: Living 1.09 m, ...
pass         ROOM-AREA      Living: 16.40 m2, needs 9.50 m2.
...
== In the file, but not checked
SECTION A-A: not a floor plan, so it was not measured.
```

It also writes a PDF report, with one part for each floor and a picture of each issue.

## How it works

```mermaid
flowchart LR
    CAD["CAD file<br/>DXF or DWG"] --> SHAPES["Lines, doors and words"]
    PDF["PDF"] --> SCALE["Work out the scale<br/>from the written sizes"] --> SHAPES
    SHAPES --> FLOORS["Find each floor<br/>and its name"]
    FLOORS --> ROOMS["Fill each room from its name<br/>until it meets the walls"]
    ROOMS --> MEASURE["Measure rooms, doors,<br/>stairs, windows, setbacks"]
    LAW["Official bye-laws<br/>222-page PDF"] --> RULES[("21 rules<br/>page and exact words")]
    RULES --> MEASURE
    ROOMS -- "a room without a name,<br/>the north sign" --> LOOK["Local vision model<br/>yes, no or not sure"]
    MEASURE --> RESULT{"Pass, fail<br/>or cannot tell"}
    LOOK --> RESULT
    RESULT --> REPORT["Marked floors<br/>and PDF report"]
```

| File | What it does |
|---|---|
| [`shapes.py`](drawing_check/shapes.py) | reads the CAD shapes, and checks the stated units against the door swings |
| [`rooms.py`](drawing_check/rooms.py) | fills each room like paint and measures it |
| [`plans.py`](drawing_check/plans.py) | sorts rooms into floors, and leaves out sections and tables |
| [`pdf.py`](drawing_check/pdf.py) | reads a PDF and works out its scale |
| [`measure.py`](drawing_check/measure.py) | compares the sizes with the rules, no AI |
| [`look.py`](drawing_check/look.py) | asks the vision model one yes or no question at a time |
| [`cards.py`](drawing_check/cards.py) | draws the web page: numbered alerts, sizes against limits |
| [`rules/delhi.yaml`](rules/delhi.yaml) | the rules, each with its page and exact words |

## Results

| Test | Result |
|---|---|
| Planted mistakes, in 26 drawings I made | 47 of 47 found, 0 false alarms |
| Floors found in them | 24 of 24 |
| Room sizes on 16 public house plans, against the size written in the room | 103 of 116 agree, within 3% and 4 cm |
| Questions for the local vision model (Qwen 3.5, 4B) | 17 of 17 right |
| Finding a limit in the law with the same small model | 18 of 26 right. For 4 limits the law does not have, it gave a number every time |

**What these numbers do not show**

- The planted mistakes are in drawings I made, so they are tidier than real ones.
- On the public plans, 51 more rooms are open spaces with no wall between them. They were not measured, and the report says so. The plans are not in this repo, because they belong to other people.
- The last row is why no AI answer becomes a rule by itself. The model only suggests a place to read. `verify` then checks, without AI, that every quote is on its page.

## Where it failed, and what I fixed

The best test was a drawing I did not make: three floors with seven planted mistakes. **The first run found one of the seven.**

| What went wrong | What I changed |
|---|---|
| Floor names outside the plot line were not seen | The plot is no longer taken for a sheet frame |
| A wall on the wrong layer was ignored, so a bedroom measured 70 m² and not 35 | A line from wall to wall, with real space on both sides, ends a room |
| A kitchen outline with an 8 cm gap could not be measured | It is closed, measured and reported as a drawing mistake |
| No road on the drawing meant no answer about the front | When no side has enough space, it fails wherever the road is |
| Small windows were not checked | Clause 7.20.2 was added |

It now reports six of the seven. That is not a score, because I had seen the answers by then. The seventh is a 1.5 m gap at the side, which the Delhi table does not ask for on a plot of that size.

An older version, from June 2026, sent a picture of each page to a vision model and trusted the answer. It guessed sizes by eye and skipped failed pages without a word. That is why code does the measuring now.

## Quick start

```bash
git clone https://github.com/theindrab/drawing-compliance-agent && cd drawing-compliance-agent
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

python -m drawing_check samples/two-floors.dxf    # free, no key, no AI
streamlit run app.py                              # the same check as a web page
python -m drawing_check verify                    # downloads the bye-laws, and looks up every quote
python evals/run.py                               # 26 drawings with known answers
pytest -q
```

**The free local AI.** Install [Ollama](https://ollama.com), run `ollama pull qwen3.5:4b`, then add `--model local`. The drawing never leaves your computer. Without it, those questions end as "cannot tell".

**DWG files** need a converter: [LibreDWG](https://www.gnu.org/software/libredwg/) (set `DWG2DXF` to its `dwg2dxf` program) or the [ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter). I only tested LibreDWG.

## Decisions

The short version. The reasoning is in [DECISIONS.md](DECISIONS.md).

- **Never measure from a picture.** A CAD file holds the exact sizes, so code reads them.
- **"Cannot tell" is a real answer.** What was not checked is in the report too.
- **Every limit shows its source.** The page and the exact words, checked by code.
- **The stated units are not trusted.** Door swings and room spacing must agree with them.

## Known limits

- The rules are for a low rise house on its own plot in Delhi, in the bye-laws as changed up to 12 February 2020. They are 21 limits, not the whole law, and no architect has confirmed them.
- A space without any name in it is not noticed.
- Open-plan spaces are only checked when their size is written on the drawing.
- In a scan or a photo nothing is measured. Only written sizes are read.
- A PDF does not say which line is the edge of the plot, so setbacks end as "cannot tell".
- Room names must be in English.
