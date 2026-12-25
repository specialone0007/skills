"""Tests for the path code of tools/draw_pictures.py. Standard library only: no browser, fonts or PyMuPDF.

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import importlib.util
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("draw_pictures", ROOT / "tools" / "draw_pictures.py")
draw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(draw)


def commands(d, transform=""):
    return draw.commands(ET.fromstring(f'<path d="{d}" transform="{transform}"/>'))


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
            self.assertEqual(draw.num(value), text, value)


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
        outline = draw.Outline(commands("M0 0H.5V-.7L.1 -.3Z M1 -1Q1.2 -1.4 1.5 -.5C1 0 2 0 1 -1Z"))
        self.assertEqual(outline.width, 2)
        self.assertEqual(walk(outline.path(100, 50, 20)), [
            ("m", 100, 50), ("h", 110, 50), ("v", 110, 36), ("l", 102, 44), ("z", 100, 50),
            ("m", 120, 30), ("q", 130, 40), ("c", 120, 30), ("z", 120, 30)])

    def test_rounding_does_not_add_up(self):
        points = [(i / 7, i / 11) for i in range(200)]
        outline = draw.Outline([("M", points[:1])] + [("L", [p]) for p in points[1:]])
        for (_, x, y), (a, b) in zip(walk(outline.path(3, 5, 10)), points):
            self.assertAlmostEqual(x, 3 + 10 * a, delta=.011)
            self.assertAlmostEqual(y, 5 + 10 * b, delta=.011)


if __name__ == "__main__":
    unittest.main()
