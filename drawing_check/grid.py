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


def with_grid(image: Image.Image, marks: dict[int, Box] | None = None, blue: dict[int, Box] | None = None) -> Image.Image:
    """A copy of the page with the grid on it. Issues get a red box and drawing mistakes a blue one, each with its number."""
    out = image.copy()
    draw, font = ImageDraw.Draw(out), ImageFont.load_default(size=36)
    half = max(out.width // 42, 20)  # half the size of a number, so it can be read when the page is shown small
    big = ImageFont.load_default(size=half * 1.3)
    for x in range(0, out.width, CELL):
        draw.line([(x, 0), (x, out.height)], fill="#D5D5D5")
        draw.text((x + CELL // 2, 28), column_name(x // CELL), font=font, fill="#1F3864", anchor="mm")
    for y in range(0, out.height, CELL):
        draw.line([(0, y), (out.width, y)], fill="#D5D5D5")
        draw.text((28, y + CELL // 2), str(y // CELL + 1), font=font, fill="#1F3864", anchor="mm")
    badges: list[tuple[int, int, int, str]] = []
    for boxes, colour, wide, by in ((blue or {}, BLUE, 5, 20), (marks or {}, RED, 8, 12)):
        for number, box in boxes.items():
            left, top, right, bottom = _grow(box, by, out.size)
            draw.rectangle((left, top, right, bottom), outline=colour, width=wide)
            x, y = min(max(left, half), out.width - half), min(max(top, half), out.height - half)
            while any(abs(x - a) < 2 * half and abs(y - b) < 2 * half for a, b, *_ in badges) and x < out.width - half:
                x += 2 * half + 4  # two issues in one room
            badges.append((x, y, number, colour))
    for x, y, number, colour in badges:  # last, so no box is drawn over a number
        draw.ellipse((x - half, y - half, x + half, y + half), fill=colour, outline="white", width=4)
        draw.text((x, y), str(number), font=big, fill="white", anchor="mm")
    return out


def crop(image: Image.Image, box: Box, colour: str = RED) -> Image.Image:
    """One issue, cut out with some space around it and marked."""
    area = _grow(box, 120, image.size)
    out = image.crop(area)
    marked = _grow((box[0] - area[0], box[1] - area[1], box[2] - area[0], box[3] - area[1]), 10, out.size)
    ImageDraw.Draw(out).rectangle(marked, outline=colour, width=6)
    return out


def zoom(image: Image.Image, box: Box) -> Image.Image:
    """One spot without any marks, made bigger when it is small. This is what the vision model gets."""
    out = image.crop(_grow(box, 40, image.size))
    scale = max(1, 768 / max(out.size))
    return out.resize((round(out.width * scale), round(out.height * scale)), Image.LANCZOS)


def _grow(box: Box, by: int, size: tuple[int, int]) -> tuple[int, int, int, int]:
    return max(int(box[0]) - by, 0), max(int(box[1]) - by, 0), min(int(box[2]) + by, size[0] - 1), min(int(box[3]) + by, size[1] - 1)
