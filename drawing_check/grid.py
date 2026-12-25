"""The A1, B2 grid: gives every issue a place a person can find on the page."""

from PIL import Image, ImageDraw, ImageFont

from .models import Box

CELL = 300
RED, BLUE = "#CC0000", "#2B6CB0"


def column_name(i: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    name = ""
    i += 1
    while i:
        i, rest = divmod(i - 1, 26)
        name = chr(65 + rest) + name
    return name


def cells_for(box: Box) -> list[str]:
    left, top, right, bottom = (int(v // CELL) for v in box)
    return [f"{column_name(c)}{r + 1}" for r in range(max(top, 0), bottom + 1) for c in range(max(left, 0), right + 1)]


def with_grid(image: Image.Image, marks: list[Box] = (), blue: list[Box] = ()) -> Image.Image:
    """A copy of the page with the grid on it, a red box around each issue and a blue one around each drawing mistake."""
    out = image.copy()
    draw, font = ImageDraw.Draw(out), ImageFont.load_default(size=36)
    for x in range(0, out.width, CELL):
        draw.line([(x, 0), (x, out.height)], fill="#D5D5D5")
        draw.text((x + CELL // 2, 28), column_name(x // CELL), font=font, fill="#1F3864", anchor="mm")
    for y in range(0, out.height, CELL):
        draw.line([(0, y), (out.width, y)], fill="#D5D5D5")
        draw.text((28, y + CELL // 2), str(y // CELL + 1), font=font, fill="#1F3864", anchor="mm")
    for box in blue:
        draw.rectangle(_grow(box, 20, out.size), outline=BLUE, width=5)
    for box in marks:
        draw.rectangle(_grow(box, 12, out.size), outline=RED, width=8)
    return out


def crop(image: Image.Image, box: Box) -> Image.Image:
    """One issue, cut out with some space around it and marked in red."""
    area = _grow(box, 120, image.size)
    out = image.crop(area)
    marked = _grow((box[0] - area[0], box[1] - area[1], box[2] - area[0], box[3] - area[1]), 10, out.size)
    ImageDraw.Draw(out).rectangle(marked, outline=RED, width=6)
    return out


def zoom(image: Image.Image, box: Box) -> Image.Image:
    """One spot without any marks, made bigger when it is small. This is what the vision model gets."""
    out = image.crop(_grow(box, 40, image.size))
    scale = max(1, 768 / max(out.size))
    return out.resize((round(out.width * scale), round(out.height * scale)), Image.LANCZOS)


def _grow(box: Box, by: int, size: tuple[int, int]) -> tuple[int, int, int, int]:
    return max(int(box[0]) - by, 0), max(int(box[1]) - by, 0), min(int(box[2]) + by, size[0] - 1), min(int(box[3]) + by, size[1] - 1)
