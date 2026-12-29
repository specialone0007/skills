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


def says(*checks: tuple[str, str]) -> str:
    """What `gh pr checks` prints when no person watches: name, state and time, with tabs between them."""
    return "; ".join(f"printf '{name}\\t{state}\\t0\\n'" for name, state in checks)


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
        shown, asked, slept = self.wait(says(("deploy", "pending")) + "; return 8")
        self.assertEqual((shown, asked, slept), (["deploy\tpending\t0"], 61, 30 * 60))

    def test_it_goes_on_until_the_last_check_is_done(self) -> None:
        shown, asked, _ = self.wait(f'if [ $asked -lt 4 ]; then {says(("test", "pending"))}; return 8; fi; {says(("test", "pass"))}')
        self.assertEqual((shown, asked), (["test\tpass\t0"], 4))

    def test_a_failed_check_does_not_end_it_while_another_one_runs(self) -> None:
        # `gh` ends with 1, not 8, as soon as one check failed.
        shown, asked, _ = self.wait(f'if [ $asked -lt 3 ]; then {says(("lint", "fail"), ("test", "pending"))}; else {says(("lint", "fail"), ("test", "fail"))}; fi; return 1')
        self.assertEqual((shown, asked), (["lint\tfail\t0", "test\tfail\t0"], 3))

    def test_a_failed_check_and_no_checks_end_it_at_once(self) -> None:
        for said in ("test\tfail\t0", "no checks reported on the 'pending' branch"):
            with self.subTest(said=said):
                self.assertEqual(self.wait(f'echo "{said}" >&2; return 1'), ([said], 1, 0))


if __name__ == "__main__":
    unittest.main()
