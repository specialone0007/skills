"""Tests for tools/kit.py: its path code and the room it asks for. Standard library only: no browser, fonts or PyMuPDF.

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import importlib.util
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("kit", ROOT / "tools" / "kit.py")
kit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kit)


def commands(d, transform=""):
    return kit.commands(ET.fromstring(f'<path d="{d}" transform="{transform}"/>'))


def walk(path):
    """Where each command of a path in relative steps ends, as a browser reads it."""
    ends, at, start = [], (0.0, 0.0), (0.0, 0.0)
    for letter, rest in re.findall(r"([a-z])([^a-z]*)", path):
        n = [float(v) for v in re.findall(r"-?(?:\d+\.?\d*|\.\d+)", rest)]
        if letter == "z":
            at = start
        else:
            step = {"h": lambda: (n[0], 0), "v": lambda: (0, n[0])}.get(letter, lambda: (n[-2], n[-1]))()
            at = (at[0] + step[0], at[1] + step[1])
            start = at if letter == "m" else start
        ends.append((letter, round(at[0], 2), round(at[1], 2)))
    return ends


class NumberTests(unittest.TestCase):
    def test_numbers_are_as_short_as_they_can_be(self):
        for value, text in ((0, "0"), (-0.001, "0"), (10, "10"), (-100, "-100"), (.5, ".5"), (-.5, "-.5"),
                            (1.5, "1.5"), (-10.25, "-10.25"), (2.999, "3"), (.05, ".05")):
            self.assertEqual(kit.num(value), text, value)


class CommandsTests(unittest.TestCase):
    def test_every_command_becomes_absolute_points(self):
        self.assertEqual(commands("M1 2L3 4H5V6Q7 8 9 10Z"), [
            ("M", [(1, 2)]), ("L", [(3, 4)]), ("L", [(5, 4)]), ("L", [(5, 6)]), ("Q", [(7, 8), (9, 10)]), ("Z", [])])

    def test_a_letter_can_stand_for_several_commands(self):
        self.assertEqual(commands("M0 0 1 1L2 2 3 3"), [
            ("M", [(0, 0)]), ("L", [(1, 1)]), ("L", [(2, 2)]), ("L", [(3, 3)])])
        self.assertEqual(commands("M0 5H1 2"), [("M", [(0, 5)]), ("L", [(1, 5)]), ("L", [(2, 5)])])
        self.assertEqual(commands("M5 0V3 4"), [("M", [(5, 0)]), ("L", [(5, 3)]), ("L", [(5, 4)])])
        self.assertEqual(commands("M0 0H1 2V3 4"), [
            ("M", [(0, 0)]), ("L", [(1, 0)]), ("L", [(2, 0)]), ("L", [(2, 3)]), ("L", [(2, 4)])])

    def test_a_curve_stays_unless_a_simpler_one_is_the_same(self):
        # Q 3 6 6 0 from 0 0, written with two points: each stands two thirds of the way to 3 6.
        self.assertEqual(commands("M0 0C2 4 4 4 6 0"), [("M", [(0, 0)]), ("Q", [(3, 6), (6, 0)])])
        self.assertEqual(commands("M0 0C0 6 6 6 6 0")[1], ("C", [(0, 6), (6, 6), (6, 0)]))

    def test_the_transform_moves_the_points(self):
        self.assertEqual(commands("M1 1H2", "matrix(2,0,0,-2,10,20)"), [("M", [(12, 18)]), ("L", [(14, 18)])])

    def test_an_unknown_command_stops_the_script(self):
        with self.assertRaises(SystemExit):
            commands("M0 0A1 1 0 0 1 2 2")


class OutlineTests(unittest.TestCase):
    def test_relative_steps_end_at_the_right_points(self):
        # Two shapes: after Z, the next step starts from where the first shape began.
        outline = kit.Outline(commands("M0 0H.5V-.7L.1 -.3Z M1 -1Q1.2 -1.4 1.5 -.5C1 0 2 0 1 -1Z"))
        self.assertEqual(outline.width, 2)
        self.assertEqual(walk(outline.path(100, 50, 20)), [
            ("m", 100, 50), ("h", 110, 50), ("v", 110, 36), ("l", 102, 44), ("z", 100, 50),
            ("m", 120, 30), ("q", 130, 40), ("c", 120, 30), ("z", 120, 30)])

    def test_rounding_does_not_add_up(self):
        points = [(i / 7, i / 11) for i in range(200)]
        outline = kit.Outline([("M", points[:1])] + [("L", [p]) for p in points[1:]])
        for (_, x, y), (a, b) in zip(walk(outline.path(3, 5, 10)), points):
            self.assertAlmostEqual(x, 3 + 10 * a, delta=.011)
            self.assertAlmostEqual(y, 5 + 10 * b, delta=.011)


class RoomTests(unittest.TestCase):
    """Every letter is half as wide as the text is high here, so a word of 4 letters at size 20 is 40 wide."""

    def picture(self, **options):
        return kit.Picture(900, 300, "Test", "A test.", **options)

    def drawn(self, picture):
        return picture.svg({text: kit.Outline([("M", [(0, 0)]), ("L", [(len(text[2]) / 2, 0)])]) for text in picture.texts()})

    def assert_stops(self, picture, reason):
        with self.assertRaises(SystemExit) as stop:
            self.drawn(picture)
        self.assertIn(reason, str(stop.exception))

    def test_a_text_keeps_away_from_the_fox(self):
        for draw, room in ((lambda p: p.fox(500, 100, 60), 15), (lambda p: p.fox_in_coat(500, 100, 160), 24)):
            for space, stops in ((room + 1, False), (room - 1, True)):
                p = self.picture()
                draw(p)
                p.text(500 - space, 140, "word", 20, align="end")
                with self.subTest(room=room, space=space):
                    self.assert_stops(p, "away from the fox") if stops else self.drawn(p)

    def test_an_arrow_keeps_away_from_a_box(self):
        for y1, y2 in ((152, 200), (156, 201)):  # the boxes end at 152 and start at 204
            p = self.picture()
            p.step(36, 72, 200, 80)
            p.step(36, 204, 200, 72)
            p.arrow(60, y1, 60, y2)
            with self.subTest(start=y1, end=y2):
                self.assert_stops(p, "less than 3 away") if y1 == 152 else self.drawn(p)

    def test_an_arrow_as_long_as_its_head_is_wide_still_keeps_away(self):
        for flat, box in ((False, (52, 88, 200, 80)), (True, (68, 72, 200, 80))):  # each arrow ends on the edge of its box
            p = self.picture()
            p.step(*box)
            p.arrow(52, 80, 68, 80) if flat else p.arrow(60, 72, 60, 88)
            with self.subTest(flat=flat):
                self.assert_stops(p, "less than 3 away")

    def test_a_button_has_room_before_its_arrow(self):
        self.drawn(kit.button("word", 16 + 32 + 10 + 20 + 16))  # the words, the space, the arrow, and 16 on both sides
        self.assert_stops(kit.button("word", 16 + 32 + 8 + 20 + 16), "away from the red arrow")

    def test_what_a_browser_would_change_stops_the_kit(self):
        for words in ("", " ", "two  spaces", "at the end "):
            with self.subTest(words=words), self.assertRaises(SystemExit):
                self.picture().text(40, 80, words, 17)

    def test_an_icon_needs_a_colour(self):
        with self.assertRaises(SystemExit):
            kit.section("Test", lambda p, x, y: None, (56, 46))


class ChartTests(unittest.TestCase):
    def test_a_grid_has_round_values_and_reaches_the_largest(self):
        for most, values in ((.3, (0, .2, .4)), (.8, (0, .4, .8)), (3, (0, 2, 4)), (64, (0, 40, 80)), (414, (0, 250, 500))):
            self.assertEqual(kit.grid(most), values, most)

    def test_wires_of_two_colours_that_would_touch_stop_the_kit(self):
        for cyan, stops in ((130, True), (138, False)):  # yellow ends at 150, and each needs 12 to turn
            p = kit.Picture(900, 360, "Test", "A test.")
            draw = lambda: kit.wires(p, [kit.YELLOW, kit.CYAN, kit.RED, kit.RED], [84, cyan, 186, 222], 300, 350, 420,
                                     {kit.YELLOW: 150, kit.CYAN: 294, kit.RED: 222})
            with self.subTest(cyan=cyan):
                if stops:
                    with self.assertRaises(SystemExit):
                        draw()
                else:
                    draw()

    def test_wires_that_would_run_together_stop_the_kit(self):
        p = kit.Picture(900, 300, "Test", "A test.")
        rows = [80, 120, 160, 200]
        boxes = {kit.RED: 120, kit.CYAN: 180, kit.YELLOW: 220}
        kit.wires(p, [kit.RED, kit.RED, kit.CYAN, kit.YELLOW], rows, 300, 350, 420, boxes)
        for colors, box in (([kit.RED, kit.CYAN, kit.YELLOW, kit.CYAN], 420), ([kit.RED] * 4, 370)):
            with self.subTest(colors=colors, box=box), self.assertRaises(SystemExit):
                kit.wires(p, colors, rows, 300, 350, box, boxes)


if __name__ == "__main__":
    unittest.main()
