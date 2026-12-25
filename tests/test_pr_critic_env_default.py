"""Check 4's default grep must see the defaults a new environment read can carry.

PR Critic runs it from `references/secrets.md`: it finds a new environment read, then
greps the eight lines from it for a default. A pattern that misses a form, such as Python's `os.environ.get("X") or 0`, reports `default: none` for a read
that has one, and the critic files a problem that is not there.

These tests read the pattern out of the reference, so a change to it that drops a form fails here.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

SECRETS = Path(__file__).resolve().parent.parent / "skills" / "pr-critic" / "references" / "secrets.md"


def default_pattern() -> re.Pattern[str]:
    check4 = SECRETS.read_text(encoding="utf-8").split("## Check 4", 1)[1].split("\n## ", 1)[0]
    m = re.search(r"\| grep -oE '([^']+)'", check4)
    assert m, "no default grep in check 4"
    # The pattern is POSIX ERE; Python's re reads it the same once the one character class is translated.
    return re.compile(m.group(1).replace("[[:space:]]", r"\s"))


class DefaultsAreSeen(unittest.TestCase):
    def test_every_default_form_is_a_hit(self) -> None:
        lines = (
            'rate = float(os.environ.get("TAX_RATE") or 0)',
            'rate = os.environ.get("TAX_RATE", "0.2")',
            'rate = os.getenv("TAX_RATE", 0.2)',
            'rate = ENV.fetch("TAX_RATE", 0.2)',
            'RATE="${TAX_RATE:-0.2}"',
            "const rate = process.env.TAX_RATE ?? 0.2",
            "const rate = process.env.TAX_RATE || 0.2",
            'rate := mustEnv("TAX_RATE") // panics when unset',
        )
        pattern = default_pattern()
        for line in lines:
            with self.subTest(line=line):
                self.assertTrue(pattern.search(line))

    def test_a_bare_read_and_other_calls_are_not_hits(self) -> None:
        # Two-argument calls near the read are not defaults of the read.
        lines = (
            'rate = float(os.environ["TAX_RATE"])',
            "res = fetch(url, opts)",
            "v = cache.get(key, None)",
        )
        pattern = default_pattern()
        for line in lines:
            with self.subTest(line=line):
                self.assertIsNone(pattern.search(line))


if __name__ == "__main__":
    unittest.main()
