"""What the words on a drawing mean: layer names, room names, floor titles and written sizes. Plain patterns, no AI."""

import re

# The first match wins, so the order matters: "A-WALL-HATCH" is a hatch, not a wall.
LAYERS = [
    ("furniture", r"furn|meuble|blocs|applian|fixt|sanit|plumb|equip"),
    (
        "skip",
        r"hatch|patt|dim|cota|text|anno|note|iden|title|ttlb|sheet|border|frame|logo|table|sched|symb|north|grid|axis|axes|cent[er]{2}|defpoint|setback|foot|ftg|beam|ovhd|elev|sect|elec|light|tree|plant|palm|veg|landsc|vehicle|\bcars?\b|people|vport|viewport|fill",
    ),
    ("door", r"door|porte|puerta|porta\b|\bt[uü]r"),
    ("window", r"wind|glaz|glass|\bwnd|fen[eê]t|fenst|ventan"),
    ("stair", r"stair|strs|tread|escal"),
    ("plot", r"plot|site|property|prop-|bound|compound"),
    ("building", r"building|bldg|footprint"),
    ("road", r"road|street"),
    ("room", r"room|space|\bzone"),
    ("balcony", r"balc|porch|chajja|parapet|para\b"),
    ("wall", r"wall|\bmur|parede|\bwand|column|\bcol\b|-col-|partition"),
]

# The first match wins here too: a "store room" is not a habitable room. Only the bye-laws' own kinds have limits.
ROOMS = [
    ("garage", r"garage"),
    ("bath_wc", r"bath.*(w\.?\s?c\b|toilet)|(w\.?\s?c\b|toilet).*bath"),
    ("wc", r"\bw\.?\s?c\b"),
    ("toilet", r"toilet|\btoi\b|wash\s?room|powder|lavator|en\s?-?suite|rest\s?room|shower"),
    ("bath", r"bath"),
    ("open", r"kitch.*(living|dining|family|lounge)|(living|dining|family|lounge).*kitch"),
    ("kitchen", r"kit?ch"),
    ("pantry", r"pantry"),
    ("passage", r"passage|corridor|hall\s?way"),
    (
        "other",
        r"reception|waiting|server|pump|store|storage|utility|lobby|foyer|entry|entrance|vestib|veranda|balcon|terrace|patio|deck|porch|sit\s?-?out|park|stair|\blift|elevator|shaft|duct|vent\b|wardrobe|closet|\bw\.?i\.?c|dress|po+ja|puja|prayer|altar|laundry|wash|court|garden|void|double height|open to|opening|landing|mud\s?room|cupboard|mech|electric|\broof|\bplay\s?ground",
    ),
    ("hall", r"\bhall\b"),  # a living room in some drawings, a passage in others
    (
        "habitable",
        r"bed|\bbr\b|living|dining|drawing\s?r|family(?!\s?,|\s\w+$(?<!room)(?<!living)(?<!lounge)(?<!area))|guest\s?-?(room|suite|\d|$)|master(\s?suite|$)|suite|study|office|loung|sitting|librar|nurser|\bkid|child|media|great room|play\s?room|maid|servant|\bden\b|flex|loft",
    ),
]

FLOOR = r"(basement|cellar|stilt|plinth|ground|first|second|third|fourth|fifth|sixth|seventh|typical|upper|lower|main|mezzanine|terrace|attic|roof|\d+\s?(st|nd|rd|th))[\s\-&]*(and\s)?(\w+\s)?(floor|level|storey|story|plan)"
TITLE = re.compile(rf"{FLOOR}|\bplan\b|\blay-?outs?\b|elevation|section|\bdetails?\b|schedule", re.I)
FLOOR_NAME = re.compile(FLOOR, re.I)
NOT_A_FLOOR = re.compile(
    r"elevation|\bsections?\b|foundation|footing|structur|column|beam|slab|electric|plumb|drain|ceiling|schedule|details?\b|\broof plan",
    re.I,
)
SITE = re.compile(r"\bsite\b|\bplot plan|key plan|location plan", re.I)

FEET = r"(\d+(?:\.\d+)?)\s*'\s*-?\s*(?:(\d+(?:\.\d+)?)(?:\s+(\d)/(\d+))?\s*(?:\"|'')?)?"
METRIC = r"(\d+(?:\.\d+)?)\s*(mm|cm|m)?(?![a-wyz0-9])\.?"
CROSS = r"\s*(?:wide|w|l|d)?\s*[x×*]\s*"
AREA = r"\d[\d,.]*\s*(sq\.?\s*\.?\s*(ft|m|mt|feet)\w*\.?|s\.?f\.?\b|m2|m²|sqm|sft)"


def layer_kind(layer: str, block: str = "") -> str:
    for name in (block, layer):
        for kind, pattern in LAYERS:
            if name and re.search(pattern, name, re.I):
                return kind
    return "plain"


def tidy(text: str) -> str:
    text = re.sub(r"\\U\+([0-9A-Fa-f]{4})", lambda m: chr(int(m[1], 16)), text)
    for old, new in {
        "’": "'",
        "‘": "'",
        "′": "'",
        "”": '"',
        "“": '"',
        "″": '"',
        "%%c": "",
        "%%d": "",
        "%%u": "",
        "%%U": "",
        "\r": "\n",
    }.items():
        text = text.replace(old, new)
    return text


def room_name(text: str) -> str:
    """The text without sizes and areas, or nothing when no real word is left."""
    text = re.sub(AREA, " ", tidy(text), flags=re.I)
    text = re.sub(FEET + CROSS + FEET, " ", text, flags=re.I)
    text = re.sub(METRIC + CROSS + METRIC, " ", text, flags=re.I)
    text = re.sub(r"\(\s*(plot|size|area)?\s*\)", " ", text, flags=re.I)  # what is left of "(PLOT 10m x 15m)"
    text = " ".join(text.split()).strip(" -:,.=")
    return text if re.search(r"[^\W\d_]{3}|\bw\.?\s?c\b", text, re.I) else ""


def room_kind(name: str) -> str | None:
    """None when the word is not known. It is reported then, never guessed."""
    short = re.sub(r"\(.*?\)", " ", name)  # "LIVING (DOUBLE HEIGHT)" is a living room
    return next((kind for text in (short, name) for kind, pattern in ROOMS if re.search(pattern, text, re.I)), None)


def is_label(text: str) -> bool:
    """Could this text be the name of a room? Titles and long notes are not."""
    name = room_name(text)
    if (
        not name
        or len(name) > 40
        or re.search(
            rf"{FLOOR}|\bplan\b|elevation|section|schedule|scale|(carpet|built|plot|total|site|floor|covered|net|gross)[\s-]*(up)?\s*area|\d\s*wide\b",
            name,
            re.I,
        )
    ):
        return False
    return room_kind(name) is not None or re.search(r"\b(room|area|cabin|chamber|zone|majlis|salon|kamra)\b", name, re.I) is not None


def _feet(whole, inches, top, bottom) -> float:
    return (float(whole) + (float(inches or 0) + (int(top) / int(bottom) if top else 0)) / 12) * 0.3048


def written_size(text: str) -> tuple[float, float] | None:
    """12'-0" x 10'-6", 3.00 X 3.60 or 3000x3600, in metres. Without a clear unit there is no answer."""
    text = tidy(text)
    if m := re.search(FEET + CROSS + FEET, text, re.I):
        size = _feet(*m.groups()[:4]), _feet(*m.groups()[4:])
    elif m := re.search(r"(?<![\d.'])" + METRIC + CROSS + METRIC, text, re.I):
        a, unit_a, b, unit_b = m.groups()
        unit = (unit_b or unit_a or "").lower()
        values = float(a), float(b)
        if not unit and min(values) >= 600:
            unit = "mm"
        elif not unit and max(values) < 9 and re.search(r"\.\d\d", a) and re.search(r"\.\d\d", b):
            unit = "m"  # 3.00 x 3.60: feet are almost never written like this
        if not unit:
            return None
        size = tuple(v * {"mm": 0.001, "cm": 0.01, "m": 1}[unit] for v in values)
    else:
        return None
    return size if min(size) >= 0.5 and max(size) <= 60 else None


def feet_or_metres(text: str) -> float | None:
    """One written dimension, such as 15'-6", 3.35 m or 4270, in metres."""
    text = tidy(text).strip()
    if m := re.fullmatch(FEET, text):
        return _feet(*m.groups()) if 1 <= float(m[1]) <= 200 else None
    if m := re.fullmatch(r"(\d+(?:\.\d+)?)\s*(mm|cm|m)?", text, re.I):
        value, unit = float(m[1]), (m[2] or "").lower()
        if unit:
            return value * {"mm": 0.001, "cm": 0.01, "m": 1}[unit]
        if value >= 600 and value == int(value):
            return value / 1000
        if re.search(r"\.\d\d$", text) and value < 100:
            return value
    return None
