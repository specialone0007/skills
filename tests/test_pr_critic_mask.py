"""pr-critic's mask grep must catch values and let the comment's own lines through.

Before it posts, `pr-critic` runs five extended regexes from
`references/leak-check.md` over its comment and its commit messages, and the bundled
script holds back any text they match. A pattern that misses a value leaks it to
GitHub; a pattern that trips on the comment's own shapes blocks every comment that
carries one, such as a linked `bin/keygen:12`.

These tests read the five lines out of the reference itself and check both
sides, so a change to a pattern that breaks one fails here.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LEAK_CHECK = REPO / "skills" / "pr-critic" / "references" / "leak-check.md"
FINDINGS = REPO / "skills" / "pr-critic" / "references" / "findings.md"


def mask_patterns() -> list[re.Pattern[str]]:
    section = LEAK_CHECK.read_text(encoding="utf-8").split("## The Mask Grep", 1)[1]
    fence = re.search(r"```\n(.*?)\n```", section, re.S)
    assert fence, "references/leak-check.md has no mask grep code block"
    lines = [line for line in fence.group(1).splitlines() if line.strip()]
    assert len(lines) == 5, lines
    # `grep -inEf`: every line case-insensitive. `\b` is a word boundary in GNU grep and in Python alike.
    return [re.compile(line, re.IGNORECASE) for line in lines]


def hits(text: str) -> list[str]:
    patterns = mask_patterns()
    return [line for line in text.splitlines() if any(p.search(line) for p in patterns)]


class MaskCatchesValues(unittest.TestCase):
    def test_planted_values_are_hits(self) -> None:
        for line in (
            "api_key: abcdefgh12345678",
            "password = `hunter2hunter2`",
            "SECRET_TOKEN=`s3cr3t-value-here`",
            "api_key: `abcdef`",
            "`API_KEY=abcdefg`",
            "`token=abcdef`, then",
            "token: [`abcdefgh`]",
            "key: **`abcdef`**",
            "api_key: ``abcdef``",
            "api_key: `ab'cdefghijk`",
            "token: [`ab'cdefghijk`]",
            "clone https://user:pa55word@example.com/repo.git",
            "token ghp_" + "a" * 20,
            "value: " + "A1b2C3d4" * 4,
            "closes #12",
            "<td><code>api_key: abcdefgh12345678</code></td>",
        ):
            with self.subTest(line=line):
                self.assertEqual(hits(line), [line])

    def test_a_key_that_stands_alone_is_a_hit(self) -> None:
        # Put together here, so that no scanner takes this file for a leak.
        x = "A1b2C3d4E5"
        for key in ("ghp_" + x * 4, "gho_" + x * 4, "ghu_" + x * 4, "ghs_" + x * 4, "ghr_" + x * 4, "github_pat_" + x * 8, "glpat-" + x * 2,
                    "glrt-" + x * 2, "gldt-" + x * 2, "glptt-" + x * 2, "GOCSPX-" + x * 2, "ya29." + x * 2, "xapp-" + "1-" + x,
                    "sk-ant-" + x * 4, "sk-proj-" + x * 4, "sk_" + "live_" + x * 2, "rk_" + "test_" + x * 2, "whsec_" + x * 3, "npm_" + x * 3 + "a1b2c3",
                    "AIza" + x * 3 + "a1b2c", "AKIA" + "ABCD2345" * 2, "ASIA" + "ABCD2345" * 2, "xoxb-" + x, "xoxe-" + x,
                    "SG." + x * 2 + "." + x * 4, "eyJ" + x + ".eyJ" + x + "." + x, "-----BEGIN " + "PRIVATE KEY-----", "-----BEGIN " + "OPENSSH PRIVATE KEY-----"):
            for line in (f"The code holds {key} in a line", f"The code holds `{key}` in a line", f"{key}"):
                with self.subTest(line=line):
                    self.assertEqual(hits(line), [line])

    def test_the_keyword_line_holds_the_floors_the_reference_names(self) -> None:
        # A bare value from 8 characters; behind a backtick, quote, bracket or bold
        # mark from 6; a name and value sharing one code span at the end of a line from 7.
        keyword_line = mask_patterns()[1]
        shapes = {
            "api_key: {}": 8,
            "api_key: `{}`": 6,
            "api_key: ``{}``": 6,
            "api_key: [`{}`]": 6,
            "api_key: '`{}`'": 6,
            "api_key: **`{}`**": 6,
            "api_key: _`{}`_": 6,
            "api_key: '{}'": 6,
            'api_key: "{}"': 6,
            "`API_KEY={}`, then": 6,
            "`API_KEY={}`": 7,
        }
        for length in range(3, 14):
            value = ("x9" * 8)[:length]
            for shape, floor in shapes.items():
                line = shape.format(value)
                with self.subTest(line=line):
                    self.assertEqual(bool(keyword_line.search(line)), length >= floor)
        # Inside a code span the value may hold quotes, such as a password with an apostrophe.
        in_a_code_span = [shape for shape in shapes if "`{}`" in shape and "=" not in shape]
        for length in range(3, 14):
            value = ("ab'" + "x9" * 8)[:length]
            for shape in in_a_code_span:
                line = shape.format(value)
                with self.subTest(line=line):
                    self.assertEqual(bool(keyword_line.search(line)), length >= 6)


class MaskPassesTheCommentsShapes(unittest.TestCase):
    """The whole comment is checked in test_pr_critic.py; these are the shapes that once tripped it."""

    def test_they_are_not_hits(self) -> None:
        for line in (
            '<a href="https://github.com/example-org/example-app/blob/3f0a8b1/bin/keygen?plain=1#L12">bin/keygen:12</a>',
            "<td><code>bin/keygen:12</code></td>",
            "Problem `#7` is left for the author.",
            "<code>&#x23;12</code>",
            "   git rm --cached .env.local",
            "<b>Secrets</b></td><td>None in 4 long values and all file names</td>",
            "(withheld by the leak check)",
            "Users in Asia and Malaysia see `npm_config_cache` and `npm_package_version`",
            "`sk_live_` and `github_pat_` are only prefixes, and `glpat-` is one too",
            "-----BEGIN CERTIFICATE-----",
            "`AsiaPacificCustomerRegionList` is a name",
            "<!-- pr-critic:result v1 score 9 gate 9 head " + "3f0a8b1c" * 5 + " critic claude-opus-5 -->",
        ):
            with self.subTest(line=line):
                self.assertEqual(hits(line), [])

    def test_the_example_findings_are_clean(self) -> None:
        example = FINDINGS.read_text(encoding="utf-8").split("```json\n", 1)[1].split("\n```\n", 1)[0]
        self.assertEqual(hits(example), [])


if __name__ == "__main__":
    unittest.main()
