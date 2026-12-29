"""The wait for a PR's checks must end by itself, also when one check never does.

An agent runs the loop from `references/ending.md` after its push. These tests read it out of
the reference and run it in a shell, with a stand-in for `gh` and for `sleep`.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ENDING = Path(__file__).resolve().parent.parent / "skills" / "pr-critic" / "references" / "ending.md"


@unittest.skipUnless(shutil.which("sh"), "the wait needs a POSIX sh")
class TheWaitForChecksEnds(unittest.TestCase):
    def wait(self, answers: str) -> tuple[list[str], int, int]:
        """What it prints, how often it asked `gh`, and how many seconds it would have slept."""
        loop = next(x for x in re.findall(r"```sh\n(.*?)\n```", ENDING.read_text(encoding="utf-8"), re.S) if "gh pr checks" in x)
        with tempfile.TemporaryDirectory(prefix="a folder ") as folder:
            (Path(folder) / "pr-critic").mkdir()
            script = Path(folder) / "wait.sh"
            script.write_bytes(("asked=0; slept=0\nsleep() { slept=$((slept+$1)); }\n"
                                f"gh() {{ asked=$((asked+1)); {answers}; }}\n"
                                + loop.replace("<n>", "8").replace("<git-dir>", ".") + '\necho "$asked $slept"\n').encode())
            ran = subprocess.run([shutil.which("sh"), "wait.sh"], cwd=folder, capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.stderr, "")
        *shown, counts = ran.stdout.splitlines()
        asked, slept = map(int, counts.split())
        return shown, asked, slept

    def test_a_check_that_never_ends_stops_the_wait_after_half_an_hour(self) -> None:
        shown, asked, slept = self.wait("echo 'deploy pending'; return 8")
        self.assertEqual((shown, asked, slept), (["deploy pending"], 61, 30 * 60))

    def test_it_goes_on_until_the_last_check_is_done(self) -> None:
        shown, asked, _ = self.wait('if [ $asked -lt 4 ]; then echo "test pending"; return 8; fi; echo "test pass"')
        self.assertEqual((shown, asked), (["test pass"], 4))

    def test_a_failed_check_and_no_checks_end_it_at_once(self) -> None:
        for said in ("test fail", "no checks reported on the branch"):
            with self.subTest(said=said):
                self.assertEqual(self.wait(f"echo '{said}' >&2; return 1"), ([said], 1, 0))


if __name__ == "__main__":
    unittest.main()
