"""The drawing kit: the colours, the fonts, the shapes and the text of every picture, and the titles, cards,
panels and buttons of a README.

This file is the same in every repository that uses it. The pictures of a repository stand in a script of
their own next to it, and `run` draws them: a README picture as an SVG, every other one as a PNG twice its size.

The fox in this file is the logo of Furkan Reha. The licence of the code does not cover it.

The kit stops, and says why, on: a second main box, a box too close to the frame or over another
box, text under the picture's smallest size or too close to an edge, text too close to another text,
the fox, an icon or an arrow, an arrow that is not straight, comes too close to a box, crosses a text or leaves the
picture, wires that would run together, and a font or a letter that did not load.

Needs Python 3.9, PyMuPDF (`pip install pymupdf`), Edge, Chrome or Chromium, and the internet
for the fonts. GitHub loads no web fonts inside a picture, so the browser sets each text once and
the kit turns it into shapes. What a picture says stands in its title and `desc`: use the same
sentence as the alt text.

The rules:
- Red is the main thing. One main box per picture, and it is the only box filled with a colour.
  The logo, the frame, a heat map and the arrow of something to click are the only other red.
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
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable, Iterator
from xml.sax.saxutils import escape

PAGE, FRAME, PANEL = "#0b090a", "#4a2020", "#1f1c20"
RED, DEEP_RED = "#ff3b38", "#8f1518"
CYAN, YELLOW, VIOLET, SOFT_WHITE, GREY = "#25c0d8", "#ffdf2e", "#a98bff", "#d6d8dd", "#7d828e"  # groups, in this order
WHITE, LIGHT_GREY, MID_GREY = "#ffffff", "#c9ccd4", "#a4a8b3"  # words, small words, planned things
HEAT = ("#1f1a1b", "#5c1210", "#a32423", "#ff3b38", "#ffc4bd")
WIRE = 3.2
CHART = {RED: .78, CYAN: .88, YELLOW: .72, VIOLET: .8, SOFT_WHITE: .74, GREY: .72}  # how strong a chart fill is
GRID = "#3a2a2b"

TITLE, BODY, CODE = "Chakra Petch", "IBM Plex Sans", "JetBrains Mono"
WEIGHTS = {TITLE: (700,), BODY: (400, 500, 600), CODE: (400, 500, 700)}
FONTS = "https://fonts.googleapis.com/css2?" + "&".join(
    f"family={font.replace(' ', '+')}:wght@{';'.join(map(str, weights))}" for font, weights in WEIGHTS.items()) + "&display=block"
# How wide a picture is seen: a README, a README on a phone, a post and a banner on a phone.
SEEN = {900: 820, 376: 325, 540: 375, 792: 375}


def mix(color: str, share: float) -> str:
    """The colour on the page's background, as strong as `share`."""
    pairs = zip(*([int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in (PAGE, color)))
    return "#" + "".join(f"{round(a + (b - a) * share):02x}" for a, b in pairs)


def num(value: float) -> str:
    return f"{round(value, 2) + 0:.2f}".rstrip("0").rstrip(".").replace("-0.", "-.").removeprefix("0") or "0"


def both(*right: tuple[float, float]) -> list[list[tuple[float, float]]]:
    """A shape on the right half of the fox, and the same one on the left."""
    return [list(right), [(256 - x, y) for x, y in right]]


def whole(*right: tuple[float, float]) -> list[list[tuple[float, float]]]:
    """A shape around the middle of the fox, from the corners on its right half."""
    return [[*right, *((256 - x, y) for x, y in reversed(right) if x != 128)]]


# The fox on a square of 256, from back to front. Only the head is the logo, and it reaches from 15 to 241 across.
HEAD_WIDTH = 226 / 256
HEAD = (("hood", whole((128, 30), (158, 38), (224, 0), (241, 98), (225, 164), (128, 256)), RED),
        ("ears", both((188, 58), (214, 30), (224, 84), (208, 79)), DEEP_RED),
        ("rim", whole((128, 48), (185, 74), (213, 132), (195, 173), (128, 238)), DEEP_RED),
        ("dark", whole((128, 60), (177, 83), (201, 132), (185, 168), (128, 223)), PAGE),
        ("eyes", both((139.7, 141.3), (191.6, 116.6), (182, 140.8), (156.8, 151.2)), CYAN),
        ("cheeks", both((189, 151), (183, 167), (135, 213), (141, 190), (157, 166)), SOFT_WHITE))
# Under 40 high the eyes are a little larger, so they stay clear, and the cheeks a little smaller, to make room.
SMALL = {"eyes": both((138.4, 142.5), (192.9, 113.4), (182.8, 141.8), (156.3, 154)),
         "cheeks": both((190, 154), (183, 168), (136, 212), (143, 184), (158, 168))}
COAT = ((whole((128, 165.8), (170, 126.2), (190, 142), (234, 161), (249, 184), (256, 256), (128, 256)), DEEP_RED),
        (whole((128, 165.8), (165, 130.9), (128, 256)), PANEL),  # the roll neck, then its fold
        (whole((128, 180.8), (163, 147.8), (165, 150.4), (128, 185.3)), PAGE),
        (both((203, 147.6), (209, 150.2), (209, 154), (149.5, 256), (142.5, 256), (203, 152)), PAGE),
        (both((158, 137.5), (174, 122.4), (196, 104), (206, 112), (203, 152), (142.5, 256), (128, 256)), RED))


class Picture:
    def __init__(self, width: int, height: int, title: str, desc: str, smallest: float = 16,
                 filled: bool = False, edge: float = 0, inset: float = 24):
        """`smallest` is the smallest text allowed. `filled` puts the page's colour behind the cut
        corners and makes it a PNG, for places that take no SVG. `edge` is the least space inside the frame, for a
        small part such as a button, and `inset` the one from the left edge of a box to its text."""
        self.width, self.height, self.title, self.desc = width, height, title, desc
        self.parts: list[str | tuple | Picture] = []
        self.boxes: list[tuple[float, float, float, float]] = []
        self.arrows: list[tuple[float, float, float, float, bool]] = []  # the last one: it runs from left to right
        self.marks: list[tuple[str, float, float, float, float, float]] = []  # what no text may touch
        self.beside: dict[int, float] = {}
        self.has_main = False
        self.smallest, self.filled, self.edge, self.inset = smallest, filled, edge, inset
        if filled:
            self.shape(f"M0 0H{width}V{height}H0Z", PAGE)
        w, h, cut = width - .75, height - .75, 20
        self.shape(f"M.75 .75H{w - cut}L{w} {.75 + cut}V{h}H{.75 + cut}L.75 {h - cut}Z", PAGE, FRAME, 1.5)

    def shape(self, path: str, fill: str = "none", stroke: str = "", width: float = 0, dash: str = "") -> None:
        line = f' stroke="{stroke}" stroke-width="{num(width)}"' if stroke else ""
        line += f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(f'<path d="{path}" fill="{fill}"{line}/>')

    def keep_off(self, name: str, left: float, top: float, right: float, bottom: float, room: float = 3) -> None:
        """No text may stand here, or closer than `room` beside it."""
        self.marks.append((name, left, top, right, bottom, room))

    def text(self, x: float, y: float, words: str, size: float, color: str = WHITE, weight: int = 400,
             font: str = BODY, align: str = "start") -> None:
        if not words or words != " ".join(words.split()):
            sys.exit(f"'{words}' in '{self.title}' is empty or has a space too many. Set columns as separate texts.")
        if size < self.smallest:
            sys.exit(f"'{words}' has size {size}. The smallest text in '{self.title}' is {self.smallest}.")
        if weight not in WEIGHTS[font]:
            sys.exit(f"'{words}' has weight {weight}. {font} has {', '.join(map(str, WEIGHTS[font]))}.")
        self.parts.append((x, y, words, size, color, weight, font, align))

    def heading(self, words: str, note: str = "", x: float = 0, y: float = 47, below: bool | None = None) -> None:
        """A title, with a note in small words beside it, or below it on a phone."""
        phone = self.width < 500
        x = x or (24 if phone else 36)
        self.text(x, y, words, 19, weight=700, font=TITLE)
        if note and (phone if below is None else below):
            self.text(x, y + 24, note, 17, LIGHT_GREY)
        elif note:
            self.text(x, y, note, 17, LIGHT_GREY)
            self.beside[len(self.parts) - 1] = 12  # moved to the right of the title once its width is known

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
        if (x1 == x2) == (y1 == y2):
            sys.exit(f"An arrow in '{self.title}' is not straight: {x1}, {y1} to {x2}, {y2}.")
        dx, dy, s = (x2 > x1) - (x2 < x1), (y2 > y1) - (y2 < y1), 8
        self.arrows.append((min(x1, x2) - s * abs(dy), min(y1, y2) - s * abs(dx),
                            max(x1, x2) + s * abs(dy), max(y1, y2) + s * abs(dx), y1 == y2))
        end = (x2 - s * dx, y2 - s * dy)
        if dashed:
            self.dashes(x1, y1, *end)
        else:
            self.line(f"M{x1} {y1}L{num(end[0])} {num(end[1])}")
        self.shape(f"M{num(end[0] - s * dy)} {num(end[1] - s * dx)}L{x2} {y2}"
                   f"L{num(end[0] + s * dy)} {num(end[1] + s * dx)}Z", SOFT_WHITE)

    def diamond(self, x: float, y: float, color: str = SOFT_WHITE, hollow: bool = False, r: float = 8) -> None:
        self.shape(f"M{x} {y - r}L{x + r} {y}L{x} {y + r}L{x - r} {y}Z", PAGE if hollow else color,
                   color if hollow else "", WIRE)

    # Boxes

    @staticmethod
    def outline(x: float, y: float, w: float, h: float, cut: float) -> str:
        return f"M{num(x)} {num(y)}H{num(x + w)}V{num(y + h - cut)}L{num(x + w - cut)} {num(y + h)}H{num(x)}Z"

    def step(self, x: float, y: float, w: float, h: float, fill: str = PANEL, cut: float = 14) -> None:
        self.boxes.append((x, y, w, h))
        self.shape(self.outline(x, y, w, h, cut), fill)

    def group(self, x: float, y: float, w: float, h: float, color: str, plug: bool = False, fill: str = PANEL,
              cut: float = 14) -> None:
        """A step with a side bar and a cut corner in its colour. A wire ends in the plug, 9 left of the box."""
        self.step(x, y, w, h, fill, cut)
        self.shape(f"M{x} {y}h8v{h}h-8" + (f"V{num(y + h / 2 + 17)}l-9 -9v-16l9 -9Z" if plug else "Z"), color)
        self.shape(f"M{x + w} {y + h - cut}l-{cut} {cut}h-4L{x + w} {y + h - cut - 4}Z", color)

    def main(self, x: float, y: float, w: float, h: float, plug: bool = False) -> None:
        """The point of the picture, once."""
        if self.has_main:
            sys.exit(f"'{self.title}' has a second main box. One picture makes one point.")
        self.has_main = True
        self.group(x, y, w, h, RED, plug, DEEP_RED)

    def planned(self, x: float, y: float, w: float, h: float, color: str = MID_GREY, cut: float = 14) -> None:
        self.boxes.append((x, y, w, h))
        near, half = cut + 7, 1.2  # half a line further at each corner, so the corners are square
        for ends in ((x - half, y, x + w + half, y), (x, y, x, y + h), (x + w, y, x + w, y + h - near - 4),
                     (x - half, y + h, x + w - near - 4, y + h)):
            self.dashes(*ends, color, 2.4)
        self.line(f"M{x + w} {y + h - near}V{y + h - cut}L{x + w - cut} {y + h}H{x + w - near}", color, 2.4)

    # Logo and heat map

    def fox(self, x: float, y: float, height: float) -> None:
        """The logo: the head of the fox, `HEAD_WIDTH` times as wide as high. Under 40 it leaves out the dark rim,
        the eyes are a little larger and the cheeks a little smaller."""
        k = height / 256
        self.keep_off("the fox", x, y, x + HEAD_WIDTH * height, y + height, height / 4)
        for name, corners, color in HEAD:
            if name != "rim" or height >= 40:
                shape = corners if height >= 40 else SMALL.get(name, corners)
                self.polygons([[(x + (a - 15) * k, y + b * k) for a, b in side] for side in shape], color)

    def fox_in_coat(self, x: float, y: float, height: float) -> None:
        """The fox down to the chest, as wide as high. Its lower edge stands on the edge of the picture."""
        k = height / 256
        self.keep_off("the fox", x, y, x + height, y + height, 24)
        for corners, color in COAT:
            self.polygons([[(x + a * k, y + b * k) for a, b in side] for side in corners], color)
        for _, corners, color in HEAD:
            self.polygons([[(x + (128 + .6 * (a - 128)) * k, y + (80 + .6 * (b - 128)) * k) for a, b in side]
                           for side in corners], color)

    def polygons(self, shapes: list[list[tuple[float, float]]], color: str, edge: float = 0) -> None:
        """`edge` makes them larger on all sides, for a dark gap around what is drawn next."""
        self.shape("".join("M" + "L".join(f"{num(a)} {num(b)}" for a, b in points) + "Z" for points in shapes), color,
                   color if edge else "", edge)

    def heat_map(self, x: float, y: float, pitch: float, weeks: list[list[int]]) -> None:
        """One column for each week, with a level from 0 (quiet) to 4 (busy) for each day."""
        if wrong := {day for week in weeks for day in week} - set(range(len(HEAT))):
            sys.exit(f"The heat map in '{self.title}' has the levels 0 to 4, not {min(wrong)}.")
        side = num(pitch * .8)
        for level, color in enumerate(HEAT):
            cells = [f"M{num(x + i * pitch)} {num(y + j * pitch)}h{side}v{side}h-{side}Z"
                     for i, week in enumerate(weeks) for j, day in enumerate(week) if day == level]
            if cells:
                self.shape("".join(cells), color)

    def check(self, outlines: dict[tuple, Outline]) -> None:
        """Stops when a box, a text or an arrow comes too close to an edge, or two of them touch."""
        def stop(words: str, problem: str) -> None:
            sys.exit(f"'{words}' in '{self.title}' {problem}.")

        edge = self.edge or (24 if self.width < 500 else 36)  # from the frame to the content
        near, below = self.edge or 24, self.edge or 18
        for i, (x, y, w, h) in enumerate(self.boxes):
            if x < edge or x + w > self.width - edge or y < edge or y + h > self.height - near:
                stop(f"The box at {x}, {y}", f"is too close to the frame: {w} wide, {h} high")
            for ox, oy, ow, oh in self.boxes[:i]:
                if x < ox + ow and ox < x + w and y < oy + oh and oy < y + h:
                    stop(f"The box at {x}, {y}", f"stands over the box at {ox}, {oy}")
        for left, top, right, bottom, flat in self.arrows:
            name = f"The arrow between {left:.0f}, {top:.0f} and {right:.0f}, {bottom:.0f}"
            if left < near or right > self.width - near or top < near or bottom > self.height - near:
                stop(name, "is too close to the frame")
            along, across = (2.9, 0) if flat else (0, 2.9)  # the room at both of its ends
            for x, y, w, h in self.boxes:
                if left - along < x + w and right + along > x and top - across < y + h and bottom + across > y:
                    stop(name, f"is less than 3 away from the box at {x}, {y}, or runs into it")
        seen = [("an arrow", *arrow[:4], 3) for arrow in self.arrows] + self.marks
        for x, y, words, size, _, weight, font, align in (part for part in self.parts if isinstance(part, tuple)):
            width = outlines[font, weight, words].width * size
            x -= {"start": 0, "middle": .5, "end": 1}[align] * width
            left, top, right, bottom = x, y - .72 * size, x + width, y + .2 * size
            if left < edge - 1 or right > self.width - edge + 1 or top < near or bottom > self.height - below:
                stop(words, f"is too close to the frame. It takes {left:.0f} to {right:.0f} across and {top:.0f} to {bottom:.0f} "
                            f"down, and has {edge} to {self.width - edge} and {near} to {self.height - below}")
            for bx, by, bw, bh in self.boxes:
                if left < bx + bw and right > bx and top < by + bh and bottom > by and not (
                        bx + self.inset - 1 <= left and right <= bx + bw - 15 and by + 4 <= top and bottom <= by + bh - 4):
                    stop(words, f"does not fit its box. It takes {left:.0f} to {right:.0f} across and {top:.0f} to {bottom:.0f} "
                                f"down, and has {bx + self.inset:.0f} to {bx + bw - 16:.0f} and {by + 4:.0f} to {by + bh - 4:.0f}")
            for other, l, t, r, b, room in seen:
                if left < r + room and right > l - room and top < b and bottom > t:
                    space = max(left - r, l - right)
                    stop(words, f"stands over {other}" if space < 0 else f"is {space:.0f} away from {other}, and needs {room:.0f}")
            seen.append((f"'{words}'", left, top, right, bottom, 3))

    def put(self, picture: Picture, down: float) -> None:
        """Another picture without its frame, moved down."""
        self.parts += [f'<g transform="translate(0 {down})">', picture, "</g>"]

    def texts(self) -> Iterator[tuple]:
        for part in self.parts:
            if isinstance(part, Picture):
                yield from part.texts()
            elif isinstance(part, tuple):
                yield part[6], part[5], part[2]

    def body(self, outlines: dict[tuple, Outline]) -> list[str]:
        for i, gap in self.beside.items():
            x, _, words, size, _, weight, font, _ = self.parts[i - 1]
            self.parts[i] = (x + outlines[font, weight, words].width * size + gap, *self.parts[i][1:])
        self.beside = {}
        self.check(outlines)
        found = []
        for part in self.parts:
            if isinstance(part, Picture):
                found += part.body(outlines)[2 if part.filled else 1:]
            else:
                found.append(part if isinstance(part, str) else self.drawn(outlines, *part))
        return found

    def svg(self, outlines: dict[tuple, Outline]) -> str:
        return "\n".join([
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" height="{self.height}" '
            f'viewBox="0 0 {self.width} {self.height}" role="img" aria-labelledby="t d">',
            f'<title id="t">{escape(self.title)}</title>', f'<desc id="d">{escape(self.desc)}</desc>', *self.body(outlines), "</svg>", ""])

    @staticmethod
    def drawn(outlines: dict[tuple, Outline], x: float, y: float, words: str, size: float, color: str,
              weight: int, font: str, align: str) -> str:
        outline = outlines[font, weight, words]
        x -= {"start": 0, "middle": .5, "end": 1}[align] * outline.width * size
        return f'<path d="{outline.path(x, y, size)}" fill="{color}"/>'


# Wires and charts

def thick(p: Picture, x: float, y: float, to: float, color: str, above: bool, below: bool) -> None:
    """The thick last piece of several wires that meet at `x`. On a side where a slanted wire arrives, it
    starts at the wire's near edge. On a free side it goes on along the far edge, so there is no step."""
    top, bottom = (x - .94 if arrives else x + .94 for arrives in (above, below))
    p.shape(f"M{top:.2f} {y - WIRE}H{to}V{y + WIRE}H{bottom:.2f}L{x - 2.26:.2f} {y}Z", color)


def wires(p: Picture, commits: list[str], rows: list[float], x: float, trunk: float, box: float,
          middle: dict[str, float]) -> None:
    """Joins the diamonds at `x` to the boxes at `box`. `commits` has the colour of each row, and `middle` the height
    of each colour's box. The red ones meet at `trunk` and can stand anywhere. The others meet closer to the boxes, all
    at the same place, so the rows of two other groups cannot be mixed."""
    bend, center, turn = 12, middle[RED], box - 20
    if turn - 2 * bend < trunk + 4:
        sys.exit(f"wires: {box} has to be at least 48 to the right of {trunk}.")
    groups = {color: [y for c, y in zip(commits, rows) if c == color] for color in dict.fromkeys(commits)}
    red = groups.pop(RED)
    if any(0 < abs(y - center) < 2 * bend for y in red) or any(abs(y - center) < 2 * bend for y in sum(groups.values(), [])):
        sys.exit("wires: put the main box at the height of a red row, or at least 24 away from every row.")
    spans = sorted((min(*ys, middle[color]) + bend, max(*ys, middle[color]) - bend) for color, ys in groups.items())
    if any(low < high + bend for (_, high), (low, _) in zip(spans, spans[1:])):
        sys.exit("wires: two groups would touch or run over each other. Put their boxes in the order of their commits, "
                 "and the commits of one group below each other. Only red ones can stand between them.")

    for y in red:
        if y == center:
            p.line(f"M{x} {y}H{trunk + bend}", RED)
        else:
            down = bend if y < center else -bend
            p.line(f"M{x} {y}H{trunk - bend}L{trunk} {y + down}V{center - down}L{trunk + bend} {center}", RED)
    for color, ys in groups.items():
        end, crossing = middle[color], False
        for y in ys:
            if min(red + [center]) < y < max(red + [center]):
                p.shape(f"M{trunk - 6} {y - 7}h12v14h-12Z", PAGE)  # a gap where it crosses the red trunk
            rise, down, crosses = abs(end - y), bend if end > y else -bend, (y < center) != (end < center)
            if rise < 2 * bend or (len(ys) == 1 and not crosses and turn - rise >= trunk + bend):
                p.line(f"M{x} {y}H{turn - rise}L{turn} {end}H{box}", color)  # one slanted piece
            else:
                p.line(f"M{x} {y}H{turn - 2 * bend}L{turn - bend} {y + down}V{end - down}L{turn} {end}H{box}", color)
            crossing = crossing or crosses
        if len(ys) > 1:
            thick(p, turn, end, box, color, min(ys) < end, max(ys) > end)
        if crossing:
            p.shape(f"M{turn - bend - 6} {center - 9}h12v18h-12Z", PAGE)  # a gap for the main wire
    if len(red) > 1:
        thick(p, trunk + bend, center, box, RED, min(red) < center, max(red) > center)
    else:
        p.line(f"M{trunk + bend - .94} {center}H{box}", RED)
    for color, y in zip(commits, rows):
        p.diamond(x, y, color)


def grid(most: float) -> tuple[float, float, float]:
    """Three round values, and no number of the chart is above the last one."""
    step = min(n * 10 ** power if power >= 0 else round(n / 10 ** -power, 3) for power in range(-3, 9)
               for n in (1, 2, 4, 5, 25) if (power >= 0 or n < 25) and 2 * n * 10 ** power >= most)
    return 0, step, 2 * step


# The parts of a README. An icon is a function that draws at x, y: `icon(picture, x, y)`.

Icon = Callable[[Picture, float, float], None]


def go(p: Picture, x: float, y: float) -> None:
    """The red arrow of everything that can be clicked. Its tip stands at x."""
    p.keep_off("the red arrow", x - 20, y - 8, x, y + 8, 9)
    p.line(f"M{x - 20} {y}H{x - 6}", RED)
    p.shape(f"M{x - 8} {y - 8}L{x} {y}L{x - 8} {y + 8}Z", RED)


def section(title: str, icon: Icon | None = None, size: tuple[int, int] = (0, 0), color: str = "",
            mark: Callable[[Picture], None] | None = None) -> tuple[Picture, Picture]:
    """The title of a part of the README. One for a group has an icon, of this size, and a side bar in its colour.
    `mark` draws at the right end of the others, for a repository with a version of the fox of its own."""
    if bool(icon) != bool(color):
        sys.exit(f"The section '{title}' needs both an icon and a colour, or neither.")
    drawn = []
    for width, height, x, letters in ((900, 68, 36, 31), (376, 60, 24, 23)):
        p = Picture(width, height, title, f"Section: {title}", edge=16)
        if icon:
            left, top = width - x - size[0] * .84, (height - size[1] * .84) / 2
            p.keep_off("the icon", left, top, width - x, height - top)
            p.parts.append(f'<g transform="translate({num(left)} {num(top)}) scale(.84)">')
            icon(p, 0, 0)
            p.parts.append("</g>")
            p.shape(f"M.75 .75H9V{num(height - 12.5)}L.75 {num(height - 20.75)}Z", color)
        elif mark:
            mark(p)
        p.text(x, height / 2 + letters * .345, title, letters, weight=700, font=TITLE)
        drawn.append(p)
    return drawn[0], drawn[1]


def card(name: str, icon: Icon, first: str, second: str, short: str) -> tuple[Picture, Picture]:
    """The wide one stands three in a row, and the narrow one is a row of its own. The space to the next card is
    part of the picture. GitHub's text is 823 wide on a screen of 1280, so three may take no more than that.
    The narrow one has room for `short` only. An icon is about 56 wide and 46 high."""
    wide = Picture(267, 142, name, f"{first} {second}", edge=18)
    icon(wide, 22, 22)
    wide.text(92, 52, name, 21, weight=700, font=TITLE)
    wide.text(22, 96, first, 16, LIGHT_GREY)
    wide.text(22, 118, second, 16, LIGHT_GREY)
    go(wide, 245, 113)
    wide.width += 6

    narrow = Picture(376, 88, name, f"{first} {second}", edge=18)
    icon(narrow, 24, 22)
    narrow.text(96, 39, name, 20, weight=700, font=TITLE)
    narrow.text(96, 64, short, 16, LIGHT_GREY)
    go(narrow, 352, 33)
    narrow.height += 10
    return wide, narrow


def panel(title: str, pictures: tuple[Picture, Picture], words: str = "How It Works") -> tuple[Picture, Picture]:
    """A picture and its phone version, unchanged, under a row with a title and the words that say where a click leads."""
    drawn = []
    for picture, x, down, letters, small in zip(pictures, (36, 24), (60, 56), (25, 22), (17, 16)):
        p = Picture(picture.width, picture.height + down, picture.title, picture.desc, edge=20)
        p.text(x, down - 18, title, letters, weight=700, font=TITLE)
        p.text(p.width - x - 32, down - 19, words, small, weight=500, align="end")
        go(p, p.width - x, down - 24.5)
        p.line(f"M1.5 {down + 4}H{p.width - 1.5}", FRAME, 1.5)
        p.put(picture, down)
        drawn.append(p)
    return drawn[0], drawn[1]


def button(words: str, width: int) -> Picture:
    """A link. Its width leaves 10 to 12 between the words and the arrow."""
    p = Picture(width, 40, words, words, edge=10)
    right = width - .75
    p.parts = []
    p.shape(f"M.75 .75H{right - 10}L{right} 10.75V39.25H10.75L.75 29.25Z", PAGE, FRAME, 1.5)
    p.text(16, 25.5, words, 16, weight=500)
    go(p, width - 16, 20)
    return p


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


def outline(page: str, words: str) -> Outline:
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
        name = use.get("{http://www.w3.org/1999/xlink}href")[1:]
        if name not in glyphs:
            sys.exit(f"'{words}' has a letter that is a picture and not a shape, such as an emoji. Leave it out.")
        for letter, points in glyphs[name]:
            # The page is measured in points, 0.75 to a pixel.
            drawn.append((letter, [((x / .75 - START[0]) / SETTING, (y / .75 - START[1]) / SETTING)
                                   for x, y in moved(points, m)]))
    return Outline(drawn)


def printed(html: str) -> bytes:
    """The page as a PDF, printed by the browser."""
    folder = tempfile.mkdtemp()
    try:
        source, target = Path(folder, "page.html"), Path(folder, "page.pdf")
        source.write_text(html, encoding="utf-8")
        subprocess.run([browser(), "--headless=new", "--disable-gpu", f"--user-data-dir={Path(folder, 'profile')}",
                        "--no-pdf-header-footer", "--virtual-time-budget=5000", f"--print-to-pdf={target}",
                        source.as_uri()], capture_output=True, timeout=90, check=True)
        return target.read_bytes()
    finally:
        shutil.rmtree(folder, ignore_errors=True)  # the browser can still hold a file of its profile


def set_texts(texts: list[tuple]) -> dict[tuple, Outline]:
    """Lets the browser print each text on a page of its own, and reads the shapes from the PDF."""
    if not texts:
        return {}
    import pymupdf

    pages = "".join(f'<svg width="3200" height="100"><text x="{START[0]}" y="{START[1]}" font-family="{font}" '
                    f'font-weight="{weight}" font-size="{SETTING}">{escape(words)}</text></svg>'
                    for font, weight, words in texts)
    pdf = printed(f'<!DOCTYPE html><meta charset="utf-8"><link rel="stylesheet" href="{FONTS}"><style>'
                  "@page{size:3200px 100px;margin:0}body{margin:0}svg{display:block;break-after:page}"
                  f"svg:last-child{{break-after:auto}}</style>{pages}")
    with pymupdf.open(stream=pdf) as document:
        if len(document) != len(texts):
            sys.exit(f"{len(document)} pages for {len(texts)} texts: one text is wider than its page.")
        for (font, _, words), page in zip(texts, document):
            # Fonts of one weight keep their name in the PDF, the others have none. A system font has its own name.
            if other := [name for *_, name, _, _ in page.get_fonts() if name and font.replace(" ", "") not in name]:
                sys.exit(f"'{words}' came out in {other[0].split('+')[-1]} instead of {font}. Either the connection to "
                         "fonts.googleapis.com failed, or the font has no such letter.")
        return {text: outline(page.get_svg_image(text_as_path=True), text[2]) for text, page in zip(texts, document)}


# Drawing

PICTURES: dict[str, Callable] = {}


def picture(function: Callable) -> Callable:
    """A function under `@picture` is a picture, and its name with dashes is the picture's name. It returns one
    picture, or a wide and a narrow one."""
    PICTURES[function.__name__.replace("_", "-")] = function
    return function


def run(folder: Path, look: Path) -> None:
    """Draws the pictures named on the command line, or all of them."""
    names = [name.replace("_", "-") for name in sys.argv[1:]] or list(PICTURES)
    if unknown := [name for name in names if name not in PICTURES]:
        sys.exit(f"No picture is called {', '.join(unknown)}. There are: {', '.join(PICTURES)}")
    drawn = {}
    for name in names:
        result = PICTURES[name]()
        drawn.update({name: result} if isinstance(result, Picture) else zip((f"{name}-wide", f"{name}-narrow"), result))
    draw(drawn, folder, look)


def draw(pictures: dict[str, Picture], folder: Path, look: Path) -> None:
    """README pictures become SVGs in `folder`, with a PNG in `look` to check them by. The filled ones become PNGs.
    `look` also gets each one as large as people see it, with "-seen" in its name."""
    outlines = set_texts(sorted({text for picture in pictures.values() for text in picture.texts()}))
    codes = {name: picture.svg(outlines) for name, picture in pictures.items()}
    for place in (folder, look):
        place.mkdir(parents=True, exist_ok=True)
    images = {}
    for name, picture in pictures.items():
        images[(folder if picture.filled else look) / f"{name}.png"] = (picture, codes[name])
        if not picture.filled:
            (folder / f"{name}.svg").write_bytes(codes[name].encode("utf-8"))  # the same line endings on every system
    pngs(images, look)
    for image in images:
        print(image)


def pngs(images: dict[Path, tuple[Picture, str]], look: Path) -> None:
    """The browser prints each picture on a page of its own, and PyMuPDF turns the pages into PNGs of twice the size."""
    import pymupdf

    sizes = "".join(f"@page p{i}{{size:{p.width + 4}px {p.height + 4}px;margin:0}}#p{i}{{page:p{i};height:{p.height + 3}px}}"
                    for i, (p, _) in enumerate(images.values()))
    # They share one page here, so the shape that cuts off a fox needs a name of its own in each.
    pages = "".join(f'<div id="p{i}">{code}</div>'.replace('id="c"', f'id="c{i}"').replace("#c)", f"#c{i})")
                    for i, (_, code) in enumerate(images.values()))
    pdf = printed('<!DOCTYPE html><meta charset="utf-8"><style>body{margin:0}svg{display:block}'
                  f"div{{background:#0d1117;-webkit-print-color-adjust:exact}}{sizes}</style>{pages}")
    with pymupdf.open(stream=pdf) as document:
        if len(document) != len(images):
            sys.exit(f"{len(document)} pages for {len(images)} pictures.")
        for page, (target, (p, _)) in zip(document, images.items()):
            for file, scale in ((target, 2), (look / f"{target.stem}-seen.png", SEEN.get(p.width, 0) / p.width)):
                if scale:  # a page is 4 larger than its picture, and is cut to it here: 0.75 points are one pixel
                    page.get_pixmap(matrix=pymupdf.Matrix(scale / .75, scale / .75), alpha=False,
                                    clip=(0, 0, p.width * .75, p.height * .75)).save(file)
