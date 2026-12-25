"""Draws the README's pictures in the design language of this repository.

    python tools/draw_pictures.py [name ...]

Without a name it draws all of them into .github/assets/, each as <name>-wide.svg (900 wide)
and <name>-narrow.svg (376 wide, for phones). A new picture is a function at the end of this
file. Look at every picture after drawing it: the script does not notice text that is too long.

Needs PyMuPDF (`pip install pymupdf`), Edge, Chrome or Chromium, and the internet for the fonts.
GitHub loads no web fonts inside a picture, so the browser sets each text once and this script
turns it into shapes. What the picture says stands in its <title> and <desc>.

The rules:
- Red is the main thing. One main box per picture, and it is the only box filled with a colour.
  The logo, the frame and a heat map are the only other red.
- A thing keeps its colour in every picture, unless it is the main thing.
- No meaning, no colour. A side bar marks the main box or a group, and steps have none.
- Shapes are solid: filled, without an outline, and big enough to stay sharp on GitHub. A wire
  starts inside its diamond and ends in the plug of its box. Every slanted edge is at 45 degrees,
  except in the logo.
- A wire that carries several things is twice as thick as one that carries a single thing.
- Dashed means planned, for boxes and for lines.
- White is for words, and shapes use the soft white.
- Text is 16 or more, and the words to read first are 17 or more, close to the README's own text.
- No glow, no texture, no 3D, no brackets around the corners.
- The header shows this repository's own version of the logo: the fox in the red hood, with nine tails. In
  Japanese legend, a fox grows more tails as it gains wisdom. It stands in no other picture.
"""
from __future__ import annotations

import math
import random
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

ASSETS = Path(__file__).resolve().parent.parent / ".github" / "assets"

PAGE, FRAME, PANEL = "#0b090a", "#4a2020", "#1f1c20"
RED, DEEP_RED = "#ff3b38", "#8f1518"
CYAN, YELLOW, VIOLET, SOFT_WHITE, GREY = "#25c0d8", "#ffdf2e", "#a98bff", "#d6d8dd", "#7d828e"  # groups, in this order
WHITE, LIGHT_GREY, MID_GREY = "#ffffff", "#c9ccd4", "#a4a8b3"  # words, small words, planned things
HEAT = ("#1f1a1b", "#5c1210", "#a32423", "#ff3b38", "#ffc4bd")
WIRE = 3.2

TITLE, BODY, CODE = "Chakra Petch", "IBM Plex Sans", "JetBrains Mono"
FONTS = ("https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@600;700"
         "&family=IBM+Plex+Sans:wght@400;500;600&family=JetBrains+Mono:wght@400;500;700&display=block")


def num(value: float) -> str:
    return f"{round(value, 2) + 0:.2f}".rstrip("0").rstrip(".").replace("-0.", "-.").removeprefix("0") or "0"


def both(*right: tuple[float, float]) -> list[list[tuple[float, float]]]:
    """A shape on the right half of the fox, and the same one on the left."""
    return [list(right), [(256 - x, y) for x, y in right]]


def whole(*right: tuple[float, float]) -> list[list[tuple[float, float]]]:
    """A shape around the middle of the fox, from the corners on its right half."""
    return [[*right, *((256 - x, y) for x, y in reversed(right) if x != 128)]]


# The fox in its coat on a square of 256, from back to front. Its head is drawn smaller, see nine_tails().
HEAD = ((whole((128, 30), (158, 38), (224, 0), (241, 98), (225, 164), (128, 256)), RED),  # hood
        (both((188, 58), (214, 30), (224, 84), (208, 79)), DEEP_RED),  # ears
        (whole((128, 48), (185, 74), (213, 132), (195, 173), (128, 238)), DEEP_RED),  # rim
        (whole((128, 60), (177, 83), (201, 132), (185, 168), (128, 223)), PAGE),  # face, in the dark
        (both((142, 144), (191, 114), (184, 139), (160, 152)), CYAN),  # eyes
        (both((186, 151), (132, 205), (132, 184), (165, 158)), SOFT_WHITE))  # cheeks
COAT = ((whole((128, 165.8), (170, 126.2), (190, 142), (234, 161), (249, 184), (256, 256), (128, 256)), DEEP_RED),
        (whole((128, 165.8), (165, 130.9), (128, 256)), PANEL),  # the roll neck, then its fold
        (whole((128, 180.8), (163, 147.8), (165, 150.4), (128, 185.3)), PAGE),
        (both((203, 147.6), (209, 150.2), (209, 154), (149.5, 256), (142.5, 256), (203, 152)), PAGE),
        (both((158, 137.5), (174, 122.4), (196, 104), (206, 112), (203, 152), (142.5, 256), (128, 256)), RED))
# A tail that points up, as (across, along) from its root: all of it, its red part, which runs on a little under
# the white end, and that end.
TAIL_ROOT = (128, 239.2)
TAIL = (((-9.4, 0), (-35.1, 138.8), (-37.1, 215.9), (-15.3, 265.3), (38.8, 308.5), (60.8, 259.1), (55.7, 203.6),
         (38.6, 138.8), (9.4, 0)),
        ((-9.4, 0), (-35.1, 138.8), (-37.1, 215.9), (-10.6, 210), (13.6, 234.7), (29.6, 214.7), (57.7, 228.3),
         (55.7, 203.6), (38.6, 138.8), (9.4, 0)),
        ((-37.1, 215.9), (-15.3, 265.3), (38.8, 308.5), (60.8, 259.1), (57.7, 228.3), (29.6, 206.7), (13.6, 226.7),
         (-10.6, 202)))
MIDDLE_TAIL = whole((128, -69.2), (163.9, -26.1), (175.2, 17.1), (175.2, 54.1))  # only its end, above the head


class Picture:
    def __init__(self, width: int, height: int, title: str, desc: str):
        self.width, self.height, self.title, self.desc = width, height, title, desc
        self.parts: list[str | tuple] = []
        w, h, cut = width - .75, height - .75, 20
        self.shape(f"M.75 .75H{w - cut}L{w} {.75 + cut}V{h}H{.75 + cut}L.75 {h - cut}Z", PAGE, FRAME, 1.5)

    def shape(self, path: str, fill: str = "none", stroke: str = "", width: float = 0, dash: str = "") -> None:
        line = f' stroke="{stroke}" stroke-width="{num(width)}"' if stroke else ""
        line += f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(f'<path d="{path}" fill="{fill}"{line}/>')

    def text(self, x: float, y: float, words: str, size: float, color: str = WHITE, weight: int = 400,
             font: str = BODY, align: str = "start") -> None:
        self.parts.append((x, y, words, size, color, weight, font, align))

    # Lines

    def line(self, path: str, color: str = SOFT_WHITE, width: float = WIRE) -> None:
        self.shape(path, "none", color, width)

    def dashes(self, x1: float, y1: float, x2: float, y2: float, color: str = SOFT_WHITE, width: float = WIRE) -> None:
        """A straight dashed line that starts and ends with a whole dash."""
        length = abs(x2 - x1) + abs(y2 - y1)
        count = max(2, round((length + 5) / 11))
        unit = length / (count * 6 + (count - 1) * 5)
        self.shape(f"M{num(x1)} {num(y1)}L{num(x2)} {num(y2)}", "none", color, width,
                   f"{num(6 * unit)} {num(5 * unit)}")

    def arrow(self, x1: float, y1: float, x2: float, y2: float, dashed: bool = False) -> None:
        """Straight, in any of the four directions. The head's tip stands at the end."""
        dx, dy, s = (x2 > x1) - (x2 < x1), (y2 > y1) - (y2 < y1), 8
        end = (x2 - s * dx, y2 - s * dy)
        if dashed:
            self.dashes(x1, y1, *end)
        else:
            self.line(f"M{x1} {y1}L{num(end[0])} {num(end[1])}")
        self.shape(f"M{num(end[0] - s * dy)} {num(end[1] - s * dx)}L{x2} {y2}"
                   f"L{num(end[0] + s * dy)} {num(end[1] + s * dx)}Z", SOFT_WHITE)

    def diamond(self, x: float, y: float, color: str = SOFT_WHITE, r: float = 8) -> None:
        self.shape(f"M{x} {y - r}L{x + r} {y}L{x} {y + r}L{x - r} {y}Z", color)

    # Boxes

    @staticmethod
    def outline(x: float, y: float, w: float, h: float, cut: float) -> str:
        return f"M{num(x)} {num(y)}H{num(x + w)}V{num(y + h - cut)}L{num(x + w - cut)} {num(y + h)}H{num(x)}Z"

    def step(self, x: float, y: float, w: float, h: float, fill: str = PANEL, cut: float = 14) -> None:
        self.shape(self.outline(x, y, w, h, cut), fill)

    def group(self, x: float, y: float, w: float, h: float, color: str, plug: bool = False, fill: str = PANEL,
              cut: float = 14) -> None:
        """A step with a side bar and a cut corner in its colour. A wire ends in the plug, 9 left of the box."""
        self.step(x, y, w, h, fill, cut)
        self.shape(f"M{x} {y}h8v{h}h-8" + (f"V{num(y + h / 2 + 17)}l-9 -9v-16l9 -9Z" if plug else "Z"), color)
        self.shape(f"M{x + w} {y + h - cut}l-{cut} {cut}h-4L{x + w} {y + h - cut - 4}Z", color)

    def main(self, x: float, y: float, w: float, h: float, plug: bool = False) -> None:
        """The point of the picture, once."""
        self.group(x, y, w, h, RED, plug, DEEP_RED)

    def planned(self, x: float, y: float, w: float, h: float, color: str = MID_GREY, cut: float = 14) -> None:
        near = cut + 7
        for ends in ((x, y, x + w, y), (x, y, x, y + h), (x + w, y, x + w, y + h - near - 4),
                     (x, y + h, x + w - near - 4, y + h)):
            self.dashes(*ends, color, 2.4)
        self.line(f"M{x + w} {y + h - near}V{y + h - cut}L{x + w - cut} {y + h}H{x + w - near}", color, 2.4)

    # Logo and heat map

    def nine_tails(self, x: float, y: float, height: float) -> None:
        """The fox in its coat, on a square, with nine tails around it: 2.5 times as wide as the square and 1.3
        times as high. It stands on the lower edge of the picture, which cuts the tails off."""
        k = height / 256

        def coat(shapes: list) -> list:
            return [[(x + a * k, y + b * k) for a, b in side] for side in shapes]

        def head(shapes: list) -> list:
            return coat([[(128 + .6 * (a - 128), 80 + .6 * (b - 128)) for a, b in side] for side in shapes])

        self.parts.append(f'<clipPath id="c"><path d="M0 0H{self.width}V{self.height - 1.5}H0Z"/></clipPath>'
                          '<g clip-path="url(#c)">')
        self.polygons(coat(MIDDLE_TAIL), SOFT_WHITE)
        for angle in (84, 63, 42, 21):
            sin, cos = math.sin(math.radians(angle)), math.cos(math.radians(angle))
            turned = [both(*((TAIL_ROOT[0] + b * sin + a * cos, TAIL_ROOT[1] - b * cos + a * sin) for a, b in part))
                      for part in TAIL]
            for tail, red, end in zip(*turned):  # on the right, then on the left
                self.gap(coat([tail]), k)
                self.polygons(coat([red]), DEEP_RED)
                self.polygons(coat([end]), SOFT_WHITE)
        self.gap([*coat(COAT[0][0]), *coat(COAT[-1][0]), *head(HEAD[0][0])], k)
        for corners, color in COAT:
            self.polygons(coat(corners), color)
        for corners, color in HEAD:
            self.polygons(head(corners), color)
        self.parts.append("</g>")

    def gap(self, shapes: list[list[tuple[float, float]]], k: float) -> None:
        """A dark edge around the shapes that are drawn next."""
        self.polygons(shapes, PAGE, 16.8 * k)

    def polygons(self, shapes: list[list[tuple[float, float]]], color: str, edge: float = 0) -> None:
        self.shape("".join("M" + "L".join(f"{num(a)} {num(b)}" for a, b in points) + "Z" for points in shapes), color,
                   color if edge else "", edge)

    def heat_map(self, x: float, y: float, pitch: float, weeks: int = 13) -> None:
        """Example weeks, busier towards the end."""
        pick = random.Random(7)
        cells: dict[int, list[str]] = {}
        side = num(pitch * .8)
        for week in range(weeks):
            for day in range(7):
                level = min(4, round(pick.choice([0, 1, 1, 2, 2, 3, 4]) * (.5 + week / 18)))
                cells.setdefault(level, []).append(
                    f"M{num(x + week * pitch)} {num(y + day * pitch)}h{side}v{side}h-{side}Z")
        for level, paths in sorted(cells.items()):
            self.shape("".join(paths), HEAT[level])

    def svg(self, outlines: dict[tuple, Outline]) -> str:
        body = [part if isinstance(part, str) else self.drawn(outlines, *part) for part in self.parts]
        return "\n".join([
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" height="{self.height}" '
            f'viewBox="0 0 {self.width} {self.height}" role="img" aria-labelledby="t d">',
            f'<title id="t">{escape(self.title)}</title>', f'<desc id="d">{escape(self.desc)}</desc>', *body, "</svg>", ""])

    @staticmethod
    def drawn(outlines: dict[tuple, Outline], x: float, y: float, words: str, size: float, color: str,
              weight: int, font: str, align: str) -> str:
        outline = outlines[font, weight, words]
        x -= {"start": 0, "middle": .5, "end": 1}[align] * outline.width * size
        return f'<path d="{outline.path(x, y, size)}" fill="{color}"/>'


# Text as shapes

class Outline:
    """The shapes of one text, for a font size of 1 and with the start of its baseline at 0, 0."""

    def __init__(self, commands: list[tuple[str, list[tuple[float, float]]]]):
        self.commands = commands
        self.width = max(x for _, points in commands for x, _ in points)

    def path(self, x: float, y: float, size: float) -> str:
        """Every point is written as the distance from the last command's end, which halves the file."""
        path, at, start = "", (0.0, 0.0), (0.0, 0.0)
        for letter, points in self.commands:
            if letter == "Z":
                path, at = path + "z", start
                continue
            placed = [(round(x + a * size, 2), round(y + b * size, 2)) for a, b in points]
            steps = [num(value) for a, b in placed for value in (a - at[0], b - at[1])]
            if letter == "L" and "0" in steps:
                path += f"v{steps[1]}" if steps[0] == "0" else f"h{steps[0]}"
            else:
                path += letter.lower() + " ".join(steps).replace(" -", "-")
            at = placed[-1]
            start = at if letter == "M" else start
        return path


SETTING = 40  # font size in the browser
START = (10, 60)  # where each text starts on its page
SVG = "{http://www.w3.org/2000/svg}"


def browser() -> str:
    for name in ("msedge", "google-chrome", "chrome", "chromium", "chromium-browser", "microsoft-edge"):
        if found := shutil.which(name):
            return found
    for path in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                 "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
        if Path(path).is_file():
            return path
    sys.exit("No Edge, Chrome or Chromium found.")


def matrix(element: ET.Element) -> list[float]:
    found = re.match(r"matrix\((.+)\)", element.get("transform", ""))
    return [float(n) for n in re.split(r"[ ,]+", found[1])] if found else [1, 0, 0, 1, 0, 0]


def moved(points: list[tuple[float, float]], m: list[float]) -> list[tuple[float, float]]:
    return [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x, y in points]


def commands(path: ET.Element) -> list[tuple[str, list[tuple[float, float]]]]:
    """The path's commands with absolute points only, moved by the path's own transform."""
    found, at = [], (0.0, 0.0)
    for letter, rest in re.findall(r"([A-Za-z])([^A-Za-z]*)", path.get("d", "")):
        n = [float(v) for v in re.findall(r"-?(?:\d+\.?\d*|\.\d+)", rest)]
        if letter in "HV":
            letter, points = "L", [(v, at[1]) if letter == "H" else (at[0], v) for v in n]
        elif letter in "MLCQZ":
            points = list(zip(n[::2], n[1::2]))
        else:
            sys.exit(f"The path command {letter} is new here: add it to commands().")
        size = {"C": 3, "Q": 2}.get(letter, 1)
        for i, part in enumerate([points[i:i + size] for i in range(0, len(points), size)] or [[]]):
            kind = "L" if letter == "M" and i else letter  # points after the first one are lines
            if letter == "C":  # most are simpler curves, written with one point too many
                (ax, ay), (bx, by), (ex, ey) = part
                one, two = ((3 * ax - at[0]) / 2, (3 * ay - at[1]) / 2), ((3 * bx - ex) / 2, (3 * by - ey) / 2)
                if max(abs(one[0] - two[0]), abs(one[1] - two[1])) < .005 * (abs(ex - at[0]) + abs(ey - at[1])):
                    kind, part = "Q", [one, (ex, ey)]
            at = part[-1] if part else at
            found.append((kind, moved(part, matrix(path))))
    return found


def outline(page: str) -> Outline:
    """The text of one printed page, which PyMuPDF gives as an SVG: a list of glyphs, then where each one is used."""
    root = ET.fromstring(page)
    glyphs = {}
    for element in root.iter():
        if element.get("id", "").startswith("font_"):
            paths = [element] if element.tag == SVG + "path" else element.iter(SVG + "path")
            glyphs[element.get("id")] = [command for path in paths for command in commands(path)]
    drawn = []
    for use in root.iter(SVG + "use"):
        m = matrix(use)
        for letter, points in glyphs[use.get("{http://www.w3.org/1999/xlink}href")[1:]]:
            # The page is measured in points, 0.75 to a pixel.
            drawn.append((letter, [((x / .75 - START[0]) / SETTING, (y / .75 - START[1]) / SETTING)
                                   for x, y in moved(points, m)]))
    return Outline(drawn)


def set_texts(texts: list[tuple]) -> dict[tuple, Outline]:
    """Lets the browser print each text on a page of its own, and reads the shapes from the PDF."""
    import pymupdf

    pages = "".join(f'<svg width="3200" height="100"><text x="{START[0]}" y="{START[1]}" font-family="{font}" '
                    f'font-weight="{weight}" font-size="{SETTING}">{escape(words)}</text></svg>'
                    for font, weight, words in texts)
    html = (f'<!DOCTYPE html><meta charset="utf-8"><link rel="stylesheet" href="{FONTS}"><style>'
            "@page{size:3200px 100px;margin:0}body{margin:0}svg{display:block;break-after:page}"
            f"svg:last-child{{break-after:auto}}</style>{pages}")
    folder = tempfile.mkdtemp()
    try:
        source, target = Path(folder, "texts.html"), Path(folder, "texts.pdf")
        source.write_text(html, encoding="utf-8")
        subprocess.run([browser(), "--headless=new", "--disable-gpu", f"--user-data-dir={Path(folder, 'profile')}",
                        "--no-pdf-header-footer", "--virtual-time-budget=5000", f"--print-to-pdf={target}",
                        source.as_uri()], capture_output=True, timeout=90, check=True)
        with pymupdf.open(target) as document:
            if len(document) != len(texts):
                sys.exit(f"{len(document)} pages for {len(texts)} texts: one text is wider than its page.")
            if not any("ChakraPetch" in font[3] for page in document for font in page.get_fonts()):
                sys.exit("The fonts did not load. Check the connection to fonts.googleapis.com.")
            return {text: outline(page.get_svg_image(text_as_path=True)) for text, page in zip(texts, document)}
    finally:
        shutil.rmtree(folder, ignore_errors=True)  # the browser can still hold a file of its profile


# The pictures

def header() -> tuple[Picture, Picture]:
    title, desc = "Skills", "Agent skills for daily engineering work, by Furkan Reha."

    wide = Picture(900, 170, title, desc)
    wide.nine_tails(655, 48, 122)
    wide.text(40, 86, title, 50, weight=700, font=TITLE)
    wide.text(40, 123, desc, 17.5, LIGHT_GREY)

    narrow = Picture(376, 176, title, desc)
    narrow.nine_tails(206, 86, 90)
    narrow.text(24, 60, title, 44, weight=700, font=TITLE)
    for i, words in enumerate(("Agent skills for", "daily engineering", "work, by", "Furkan Reha.")):
        narrow.text(24, 90 + 22 * i, words, 16, LIGHT_GREY)
    return wide, narrow


def git_and_pull_requests() -> tuple[Picture, Picture]:
    title = "Where each skill works, from code to merge"
    steps = "code, commit, tidy-commits, push, pull request, pr-critic, merge."
    skills = (("tidy-commits", "regroups them into logical ones"), ("pr-critic", "scores it and gets it fixed"))

    wide = Picture(900, 156, title, f"Steps from left to right: {steps}")
    for start, end in ((71, 118), (145, 192), (376, 418), (445, 498), (525, 572), (756, 816)):
        wide.arrow(start, 66, end, 66)
    for x, name in ((58, "code"), (132, "commit"), (432, "push"), (512, "pull request"), (830, "merge")):
        wide.diamond(x, 66)
        wide.text(x, 101, name, 17, weight=500, align="middle")
    for x, (name, what) in zip((196, 576), skills):
        wide.group(x, 38, 176, 56, CYAN)
        wide.text(x + 92, 72, name, 19, weight=700, font=TITLE, align="middle")
        wide.text(x + 88, 122, what, 16, LIGHT_GREY, align="middle")

    narrow = Picture(376, 516, title, f"Steps from top to bottom: {steps}")
    for start, end in ((61, 84), (111, 138), (198, 236), (263, 286), (313, 340), (400, 460)):
        narrow.arrow(76, start, 76, end)
    for y, name in ((48, "code"), (98, "commit"), (250, "push"), (300, "pull request"), (474, "merge")):
        narrow.diamond(76, y)
        narrow.text(104, y + 6, name, 17, weight=500)
    for y, (name, what) in zip((142, 344), skills):
        narrow.group(48, y, 200, 52, CYAN)
        narrow.text(72, y + 32, name, 19, weight=700, font=TITLE)
        narrow.text(104, y + 75, what, 16, LIGHT_GREY)
    return wide, narrow


def tidy_commits() -> tuple[Picture, Picture]:
    title = "tidy-commits: before and after"
    desc = ("Eight small commits become three logical ones. One goes into a refactor, six into a feature "
            "and one into its docs.")
    before = [("a41c9e2", "add export endpoint", RED), ("9be7f10", "wip", RED), ("2c6d3aa", "fix typo", RED),
              ("f08b7d5", "parsing helper", SOFT_WHITE), ("6a1e4c9", "address review", RED),
              ("c5d92e1", "tests for export", RED), ("0b7f3a8", "fix tests", RED), ("d94a6b2", "docs", YELLOW)]
    after = [("refactor(api):", "extract request parsing", "from 1 commit", SOFT_WHITE),
             ("feat(export):", "add CSV export", "from 6 commits", RED),
             ("docs(export):", "describe the CSV columns", "from 1 commit", YELLOW)]

    wide = Picture(900, 328, title, desc)
    wide.text(36, 47, "Before", 19, weight=700, font=TITLE)
    wide.text(107, 47, "8 small commits", 17, LIGHT_GREY)
    wide.text(458, 47, "After", 19, weight=700, font=TITLE)
    wide.text(513, 47, "3 logical commits", 17, LIGHT_GREY)
    rows = [84 + 28 * i for i in range(8)]
    middle = {SOFT_WHITE: rows[4] - 72, RED: rows[4], YELLOW: rows[4] + 72}
    # The red wires meet in one trunk, which turns into the main box at the height of the fifth row.
    trunk, bend, center = 378, 12, middle[RED]
    for y in (y for (_, _, color), y in zip(before, rows) if color == RED and y != center):
        wide.line(f"M324 {y}H{trunk - bend}L{trunk} {y + (bend if y < center else -bend)}", RED)
    wide.line(f"M{trunk - bend} {rows[0]}L{trunk} {rows[0] + bend}V{center - bend}L{trunk + bend} {center}"
              f"L{trunk} {center + bend}V{rows[6] - bend}L{trunk - bend} {rows[6]}", RED)
    wide.line(f"M324 {center}H{trunk + bend}", RED)
    wide.line(f"M{trunk + bend - .94} {center}H458", RED, 2 * WIRE)  # .94 back, so its corners meet the slanted edges
    # The white one crosses the trunk, with a gap around it.
    wide.shape(f"M{trunk - 6} {rows[3] - 7}h12v14h-12Z", PAGE)
    for color, y in ((SOFT_WHITE, rows[3]), (YELLOW, rows[7])):
        wide.line(f"M324 {y}H{438 - (y - middle[color])}L438 {middle[color]}H458", color)
    for (sha, subject, color), y in zip(before, rows):
        wide.text(36, y + 5.5, sha, 16, MID_GREY, font=CODE)
        wide.text(122, y + 5.5, subject, 17.5, weight=500)
        wide.diamond(324, y, color)
    for kind, subject, origin, color in after:
        y = middle[color] - 30
        if color == RED:
            wide.main(458, y, 406, 60, plug=True)
        else:
            wide.group(458, y, 406, 60, color, plug=True)
        wide.text(482, y + 26, f"{kind} {subject}", 16, weight=700, font=CODE)
        wide.text(482, y + 47.5, origin, 16.5, WHITE if color == RED else LIGHT_GREY, 500 if color == RED else 400)

    narrow = Picture(376, 616, title, desc)
    narrow.text(24, 47, "Before", 19, weight=700, font=TITLE)
    narrow.text(95, 47, "8 small commits", 17, LIGHT_GREY)
    for i, (sha, subject, color) in enumerate(before):
        y = 80 + 27 * i
        narrow.diamond(32, y, color)
        narrow.text(52, y + 5.5, sha, 16, MID_GREY, font=CODE)
        narrow.text(132, y + 5.5, subject, 17, weight=500)
    narrow.arrow(188, 292, 188, 322)
    narrow.text(24, 354, "After", 19, weight=700, font=TITLE)
    narrow.text(79, 354, "3 logical commits", 17, LIGHT_GREY)
    for i, (kind, subject, origin, color) in enumerate(after):
        y = 374 + 74 * i
        if color == RED:
            narrow.main(24, y, 328, 64)
        else:
            narrow.group(24, y, 328, 64, color)
        narrow.text(46, y + 27, kind, 16, weight=700, font=CODE)
        narrow.text(336, y + 27, origin, 16, WHITE if color == RED else LIGHT_GREY, 500 if color == RED else 400,
                    align="end")
        narrow.text(46, y + 50, subject, 17, weight=500)
    return wide, narrow


def pr_critic() -> tuple[Picture, Picture]:
    title = "pr-critic: a new critic every round"
    desc = ("Every critic is a fresh agent that never saw the work. Critic 1 reviews the pull request and scores it 5 out "
            "of 10. Your agent fixes the 6 problems, and critic 2 checks the fixes: 7 out of 10. Your agent fixes 2 more, "
            "and critic 3 gives 9 out of 10, which is good enough. You get one comment on the pull request and decide "
            "whether to merge.")
    heading, note = "Every Critic Is a Fresh Agent", "it never saw the work or your chat"
    enough, height = "9 is good enough", 72

    def card(picture: Picture, x: float, y: float, w: float, name: str, what: str, score: int = 0,
             score_y: float = 33) -> None:
        last = score == 9
        (picture.main if last else picture.step)(x, y, w, height)
        picture.text(x + 24, y + 31, name, 19, weight=700, font=TITLE)
        picture.text(x + 24, y + 55, what, 17, WHITE if last else LIGHT_GREY, 500 if last else 400)
        if score:
            picture.text(x + w - 20, y + score_y, f"{score}/10", 28, weight=700, font=TITLE, align="end")

    wide = Picture(900, 388, title, desc)
    wide.text(36, 47, heading, 19, weight=700, font=TITLE)
    wide.text(304, 47, note, 17, LIGHT_GREY)
    wide.text(36, 88, enough, 17, LIGHT_GREY)
    wide.line("M36 100H446", GREY, 2)
    # The critics climb to the line of a good score. Your agent stays below them and takes part in every round.
    for i, (score, up, down) in enumerate(((5, "PR", "6 problems"), (7, "fixes", "2 problems"), (9, "fixes", ""))):
        x, y = 36 + 208 * i, 148 - 24 * i
        card(wide, x, y, 192, f"Critic {i + 1}", "fresh agent", score)
        wide.arrow(x + 32, 275, x + 32, y + height + 5)
        wide.text(x + 45, 256, up, 17, LIGHT_GREY)
        if down:
            wide.arrow(x + 98, y + height + 5, x + 98, 275)
            wide.text(x + 111, 256, down, 17, LIGHT_GREY)
    card(wide, 36, 280, 608, "Your agent", "did the work, stays for every round")
    wide.arrow(649, 136, 675, 136)
    card(wide, 680, 100, 184, "One comment", "on the pull request")
    wide.arrow(712, 177, 712, 275)
    card(wide, 680, 280, 184, "You decide", "whether to merge")

    narrow = Picture(376, 660, title, desc)
    narrow.text(24, 47, heading, 19, weight=700, font=TITLE)
    narrow.text(24, 71, note, 17, LIGHT_GREY)
    cards = [("Critic 1", "fresh agent", 5, "your agent fixes 6 problems"),
             ("Critic 2", "another fresh agent", 7, "your agent fixes 2 problems"),
             ("Critic 3", "another fresh agent", 9, enough),
             ("One comment", "on the pull request", 0, ""), ("You decide", "whether to merge", 0, "")]
    for i, (name, what, score, then) in enumerate(cards):
        y = 96 + 116 * i
        card(narrow, 24, y, 328, name, what, score, 46)
        if i < len(cards) - 1:
            narrow.arrow(56, y + height + 5, 56, y + 111)
        if then:
            narrow.text(76, y + 100, then, 17, LIGHT_GREY)
    return wide, narrow


def github_recap() -> tuple[Picture, Picture]:
    title = "github-recap: how it works"
    desc = ("Three steps lead to the video: you answer five questions, the stats are read from GitHub, and every "
            "card is shown as a still to check. Then a two-minute 1080x1350 video with its own soundtrack is rendered.")
    steps = [("Five questions", "year, repos, privacy,", "music and theme"),
             ("Stats from GitHub", "read through gh,", "private repos too"),
             ("Preview sheet", "every card as a still,", "for you to check first")]

    wide = Picture(900, 296, title, desc)
    wide.text(36, 47, "You:", 19, weight=700, font=TITLE)
    wide.text(82, 47, "answer five questions, check the stills", 17, LIGHT_GREY)
    wide.text(696, 47, "You get:", 19, weight=700, font=TITLE)
    wide.text(776, 47, "a video", 17, LIGHT_GREY)
    for i, (name, first, second) in enumerate(steps):
        x = 36 + 220 * i
        wide.step(x, 68, 190, 164)
        wide.text(x + 18, 106, f"0{i + 1}", 20, weight=700, font=CODE)
        wide.text(x + 18, 147, name, 18, weight=700, font=TITLE)
        wide.text(x + 18, 176, first, 16, LIGHT_GREY)
        wide.text(x + 18, 198, second, 16, LIGHT_GREY)
        wide.arrow(x + 194, 150, x + 216, 150)
    wide.main(696, 68, 168, 164)
    wide.text(717, 95, "2026 on GitHub", 16, weight=500)
    wide.text(716, 127, "11,654", 30, weight=700, font=TITLE)
    wide.text(717, 149, "contributions", 16, weight=500)
    wide.shape("M717 160h131v59h-131Z", PAGE)
    wide.heat_map(719.3, 162.3, 8, weeks=16)
    wide.text(36, 266, "Every number comes from GitHub. The video renders in 15 to 40 minutes.", 16, LIGHT_GREY)
    wide.text(864, 266, "2 min, 1080x1350, soundtrack", 16, LIGHT_GREY, align="end")

    narrow = Picture(376, 634, title, desc)
    narrow.text(24, 47, "You:", 19, weight=700, font=TITLE)
    narrow.text(70, 47, "answer, check, then post", 17, LIGHT_GREY)
    for i, (name, first, second) in enumerate(steps):
        y = 68 + 120 * i
        narrow.step(24, y, 328, 92)
        narrow.text(42, y + 35, f"0{i + 1}", 22, weight=700, font=CODE)
        narrow.text(90, y + 33, name, 19, weight=700, font=TITLE)
        narrow.text(90, y + 57, first, 16.5, LIGHT_GREY)
        narrow.text(90, y + 78, second, 16.5, LIGHT_GREY)
        narrow.arrow(188, y + 95, 188, y + 117)
    narrow.main(24, 428, 328, 112)
    narrow.text(48, 459, "2026 on GitHub", 16, weight=500)
    narrow.text(47, 497, "11,654", 36, weight=700, font=TITLE)
    narrow.text(48, 522, "contributions", 16, weight=500)
    narrow.shape("M196 445h136v78h-136Z", PAGE)
    narrow.heat_map(200, 449.5, 10)
    narrow.text(24, 576, "2 min, 1080x1350, soundtrack", 16, LIGHT_GREY)
    narrow.text(24, 602, "Every number on screen comes from GitHub.", 16, LIGHT_GREY)
    return wide, narrow


PICTURES = {"header": header, "git-and-pull-requests": git_and_pull_requests,
            "tidy-commits": tidy_commits, "pr-critic": pr_critic, "github-recap": github_recap}


def main() -> None:
    names = sys.argv[1:] or list(PICTURES)
    if unknown := [name for name in names if name not in PICTURES]:
        sys.exit(f"No picture is called {', '.join(unknown)}. There are: {', '.join(PICTURES)}")
    drawn = {f"{name}-{kind}": picture for name in names
             for kind, picture in zip(("wide", "narrow"), PICTURES[name]())}
    texts = {(part[6], part[5], part[2]) for picture in drawn.values() for part in picture.parts
             if isinstance(part, tuple)}
    outlines = set_texts(sorted(texts))
    for name, picture in drawn.items():
        file = ASSETS / f"{name}.svg"
        file.write_bytes(picture.svg(outlines).encode("utf-8"))  # the same line endings on every system
        print(f"{file.name}  {file.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
