"""pr-critic's manual-mode watcher must print the right line for each GitHub state.

While a `manual` run waits for an answer, `references/watcher.md` has the agent
run a read-only shell script that asks GitHub about the block's comment and
prints one line when something changed. The agent acts on that line, so a
wrong one misses a stop or an answer, or hides that GitHub could not be read.

These tests read the script out of the reference itself and run it once per
case with a stub `gh` first on PATH. The stub prints what `gh api graphql
--jq` would have printed, so the shell logic is checked, not the query.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

if sys.version_info < (3, 11):
    raise unittest.SkipTest("PR Critic needs Python 3.11")

REPO = Path(__file__).resolve().parent.parent
WATCHER = REPO / "skills" / "pr-critic" / "references" / "watcher.md"

HEAD = "a" * 40
LOGIN = "octo-dev"
STARTED = "2026-01-01T10:00:00Z"
BODY = "<!-- pr-critic:start -->\n- [ ] **Go on:** the agent fixes what is ticked.\n<!-- pr-critic:end -->\n"

STUB = """#!/bin/sh
: > "$STUB_DIR/called"
[ -n "$STUB_ERR" ] && printf '%s\\n' "$STUB_ERR" >&2
[ -f "$STUB_DIR/out.txt" ] && cat "$STUB_DIR/out.txt"
exit "${STUB_EXIT:-0}"
"""


def watcher_script() -> str:
    section = WATCHER.read_text(encoding="utf-8")
    fence = re.search(r"```sh\n(.*?)\n```", section, re.S)
    assert fence, "references/watcher.md has no watcher script"
    return fence.group(1) + "\n"


def live(state: str = "OPEN", head: str = HEAD, hidden: bool = False, downs: tuple[str, ...] = (), body: str = BODY) -> str:
    lines = [f"pr {state} {head}", f"hidden {'true' if hidden else 'false'}", *downs, "body"]
    return "\n".join(lines) + "\n" + body


@unittest.skipUnless(shutil.which("sh"), "the watcher needs a POSIX sh")
class WatcherPrintsOneLinePerState(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="pr-critic-watcher-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.run_dir = self.tmp / "run"
        self.stub_dir = self.tmp / "stub"
        self.run_dir.mkdir()
        self.stub_dir.mkdir()
        (self.run_dir / "wait.sh").write_text(watcher_script(), encoding="utf-8", newline="\n")
        (self.run_dir / "wait.md").write_text(
            "state: waiting r1\n"
            "repo: example-org/example-app\n"
            "pr: 12\n"
            "comment node: IC_example\n"
            f"login: {LOGIN}\n"
            f"run started: {STARTED}\n"
            f"pr head: {HEAD}\n",
            encoding="utf-8",
            newline="\n",
        )
        (self.run_dir / "seen-body.lf").write_text(BODY, encoding="utf-8", newline="\n")
        gh = self.stub_dir / "gh"
        gh.write_text(STUB, encoding="utf-8", newline="\n")
        gh.chmod(0o755)

    def watch(self, out: str | None = None, exit_code: int = 0, err: str = "") -> str:
        if out is not None:
            (self.stub_dir / "out.txt").write_text(out, encoding="utf-8", newline="\n")
        env = dict(os.environ)
        env.update(
            PATH=str(self.stub_dir) + os.pathsep + env.get("PATH", ""),
            STUB_DIR=str(self.stub_dir),
            STUB_EXIT=str(exit_code),
            STUB_ERR=err,
        )
        proc = subprocess.run(
            ["sh", str(self.run_dir / "wait.sh"), str(self.run_dir), "1"],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertTrue((self.stub_dir / "called").exists(), "the stub gh was not the one called")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def test_nothing_changed_is_none(self) -> None:
        self.assertEqual(self.watch(live()), "pr-critic:wait none")

    def test_an_edited_body_is_edited(self) -> None:
        ticked = BODY.replace("- [ ] **Go on:**", "- [x] **Go on:**")
        self.assertEqual(self.watch(live(body=ticked)), "pr-critic:wait edited")

    def test_a_thumbs_down_from_the_login_after_the_start_is_stop(self) -> None:
        self.assertEqual(self.watch(live(downs=(f"down {LOGIN} 2026-01-01T10:05:00Z",))), "pr-critic:wait stop")

    def test_a_thumbs_down_from_before_the_run_is_not_a_stop(self) -> None:
        self.assertEqual(self.watch(live(downs=(f"down {LOGIN} 2026-01-01T09:00:00Z",))), "pr-critic:wait none")

    def test_a_thumbs_down_from_another_account_is_not_a_stop(self) -> None:
        self.assertEqual(self.watch(live(downs=("down someone-else 2026-01-01T10:05:00Z",))), "pr-critic:wait none")

    def test_a_new_head_is_pr_changed(self) -> None:
        self.assertEqual(self.watch(live(head="b" * 40)), "pr-critic:wait pr-changed")

    def test_a_merged_pr_is_pr_changed(self) -> None:
        self.assertEqual(self.watch(live(state="MERGED")), "pr-critic:wait pr-changed")

    def test_a_hidden_comment_is_hidden(self) -> None:
        self.assertEqual(self.watch(live(hidden=True)), "pr-critic:wait hidden")

    def test_a_deleted_comment_is_gone(self) -> None:
        err = "GraphQL: Could not resolve to a node with the global id of 'IC_example'"
        self.assertEqual(self.watch(exit_code=1, err=err), "pr-critic:wait gone")

    def test_no_pr_reads_the_issue_comment_alone(self) -> None:
        # A branch with no PR waits on its issue comment: wait.md says `pr: none`, and no PR state is checked.
        wait = self.run_dir / "wait.md"
        wait.write_text(wait.read_text(encoding="utf-8").replace("pr: 12", "pr: none"), encoding="utf-8", newline="\n")
        out = "pr NONE\nhidden false\nbody\n" + BODY
        self.assertEqual(self.watch(out), "pr-critic:wait none")
        ticked = BODY.replace("- [ ] **Go on:**", "- [x] **Go on:**")
        self.assertEqual(self.watch("pr NONE\nhidden false\nbody\n" + ticked), "pr-critic:wait edited")

    def test_a_failed_single_look_is_error_not_none(self) -> None:
        # A one-look run whose only query fails must not report "nothing changed".
        self.assertEqual(self.watch(exit_code=1, err="HTTP 502: Bad Gateway"), "pr-critic:wait error")


if __name__ == "__main__":
    unittest.main()
