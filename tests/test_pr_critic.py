"""Drive pr-critic's comment.py through whole runs and check what it decides and writes.

Each test plays the agent: it hands the script the critic's findings and the fix steps, in
a temporary run folder, and reads back the decision and the comment. Every comment written
on the way must pass the mask grep, carry both markers and stay below GitHub's limit.
"""

from __future__ import annotations

import html
import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

if sys.version_info < (3, 11):
    raise unittest.SkipTest("PR Critic's scripts need Python 3.11")

SKILL = Path(__file__).resolve().parent.parent / "skills" / "pr-critic"
sys.path.insert(0, str(SKILL / "scripts"))

import comment  # noqa: E402
import inputs  # noqa: E402
import layout  # noqa: E402
import prepare  # noqa: E402

PICTURES = SKILL.parent.parent / "assets" / "pr-critic"
RESULT = re.compile(r"^<!-- pr-critic:result v1 score \d+ gate \d+ head [0-9a-f]{40} critic \S+ -->$", re.M)


def sha(n: int) -> str:
    return f"{n:x}" * 40


def answers(severity: str) -> dict:
    """What a critic says for a problem of this level that is no missing test."""
    return {"who": "When people upload a file, they lose it", "rule": {"Critical": "lasting harm", "Important": "not told", "Minor": "anything else"}[severity]}


def bug(title: str = "A cancelled upload is sent again", severity: str = "Important", **more) -> dict:
    rows = {"When": "A person presses Cancel", "Impact": "The file reaches the server", "Cause": "The timer is not cleared", "Fix": "Clear the timer"}
    return {"title": title, "kind": "bug", "path": "src/upload/queue.ts", "lines": "112-115", "rows": rows} | answers(severity) | more


def missing_test(title: str = "No test covers the last retry") -> dict:
    return {"title": title, "kind": "test", "path": "src/upload/retry.ts", "lines": "61",
            "rows": {"Not Tested": "The third retry", "Impact": "A later change could retry forever", "Test": "A server that always fails"}} | {"who": "When a later change breaks it, an upload is retried forever", "rule": "missing test"}


def fixed(n: int) -> dict:
    return {"n": n, "now": "fixed", "seen": "src/upload/queue.ts:114", "impact": "The file reached the server", "fix": "The timer is cleared", "result": "The upload stays cancelled"}


def findings(score: int = 7, problems=(), checked=(), **more) -> dict:
    missed = sum(x.get("reviewable", False) for x in more.get("not_read", ()))
    return {"model": "claude-opus-5", "score": score, "about": "Retries failed uploads", "summary": "1 bug", "look_here": None,
            "read": {"files": 3 - missed, "of": 3, "added": 40}, "not_read": [],
            "checks": [{"name": n, "state": "ok", "text": "None"} for n in ("PR Description", "Other Places", "Environment", "Secrets", "Hidden Instructions")],
            "behaviours": [], "checked": list(checked), "problems": list(problems), "notes": []} | more


def behaviour(what: str = "The third failure is passed on", **more) -> dict:
    return {"what": what, "path": "src/upload/retry.ts", "lines": "61"} | more


def pictures(text: str) -> set[str]:
    """The files in assets/pr-critic that a comment shows, for a light and a dark page."""
    found = set(re.findall(r'(?:src|srcset)="([^"]*)"', text))
    assert all(x.startswith(layout.IMAGES + "/") for x in found), found
    return {x.rsplit("/", 1)[1] for x in found}


class Case(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def run_script(self, action: str, data: dict | None = None, name: str = "in.json") -> tuple[int, dict]:
        argv = [str(self.dir), action]
        if data is not None:
            (self.dir / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            argv.append(str(self.dir / name))
        out = io.StringIO()
        with redirect_stdout(out):
            code = comment.main(argv)
        return code, json.loads(out.getvalue())

    def go(self, action: str, data: dict | None = None, name: str = "in.json") -> dict:
        code, out = self.run_script(action, data, name)
        self.assertEqual(code, 0, out)
        if "post" in out:
            self.text = Path(out["post"]).read_text(encoding="utf-8")
            self.assertTrue(self.text.startswith("<!-- pr-critic:start -->\n") and self.text.endswith("<!-- pr-critic:end -->\n"))
            self.assertLess(len(self.text), 65536)
            self.assertEqual([line for line in self.text.splitlines() if any(m.search(line) for m in comment.MASK)], [])
            self.assertEqual(len(RESULT.findall(self.text)), self.text.count("pr-critic:result"))
            self.assertEqual([name for name in pictures(self.text) if not (PICTURES / name).is_file()], [])
        return out

    def refused(self, action: str, data: dict | None = None, name: str = "in.json") -> dict:
        code, out = self.run_script(action, data, name)
        self.assertEqual(code, 3, out)
        return out

    def start(self, head: int = 1, **more) -> dict:
        self.k = 0
        out = self.go("start", {"repo": "example-org/example-app", "place": "pr", "number": 8, "branch": "feat/upload-retry", "base": "main",
                                "login": "octo-dev", "head": sha(head), "pr_head": sha(1), "gate": 10, "cap": None, "fix": "all", "mode": "auto",
                                "run_id": "7a6a7637", "via": "subagent", "secret_files": []} | more)
        self.head = head
        return out

    def round(self, *args, **more) -> dict:
        self.k += 1
        if any(x.get("reviewable") for x in more.get("not_read", ())):  # a critic that left files out is sent back once
            self.run_script("round", findings(*args, **more), f"findings-r{self.k}.json")
        return self.go("round", findings(*args, **more), f"findings-r{self.k}.json")

    def fix(self, *numbers: int, **more) -> dict:
        self.head += bool(numbers)
        return self.go("reading", {"sha": sha(self.head), "secret_files": [], "fixed": list(numbers), "tests": [{"cmd": "npm test", "ok": True}],
                                   "covers": [{"n": n, "cases": "Cancel while it waits, and while it sends"} for n in numbers]} | more)

    def end(self, **more) -> dict:
        return self.go("end", {"pushed": True, "ci": {"passed": 4, "failed": 0, "not_started": 0}} | more)

    def title(self) -> str:
        return re.search(r"^## PR Critic - (.*)$", self.text, re.M)[1]

    def assert_only_in_html(self, signs: str) -> None:
        """GitHub reads no Markdown in a line that starts with a tag of a table, so such signs stay as they are there."""
        lines = [line for line in self.text.splitlines() if signs in line]
        self.assertTrue(lines)
        self.assertEqual([line[:40] for line in lines if not line.startswith(("<table>", "</td>"))], [])

    def problem(self, n: int) -> dict:
        return next(p for p in json.loads((self.dir / "state.json").read_text(encoding="utf-8"))["problems"] if p["n"] == n)


class ThePictures(unittest.TestCase):
    def test_every_picture_the_comment_can_show_has_a_file_and_no_file_is_left_over(self) -> None:
        shown = [layout.dot(level) for level in ("critical", "important", "minor", "note")] + [layout.icon(kind) for kind in layout.ALT]
        shown += [layout.ring(score, kind) for score in range(1, 11) for kind in layout.RING] + [layout.ring(None, "run")]
        # comments written before version 0.5.0 load the small rings from `main`, so their files stay
        self.assertEqual(pictures("".join(shown)), {x.name for x in PICTURES.iterdir() if not x.name.startswith("mini-")})


class TheOrdinaryRun(Case):
    def test_from_the_stub_to_the_result_line(self) -> None:
        self.assertEqual(self.start()["next"], "critic")
        self.assertEqual(self.title(), "In Progress: Reading the Change")
        out = self.round(7, [bug(), missing_test()])
        self.assertEqual((out["next"], out["fix"], out["score"]), ("fix", [1, 2], 7))
        self.assertEqual(self.title(), "In Progress: Fixing 2 Problems")
        self.assertNotIn("pr-critic:result", self.text)
        out = self.fix(1, 2)
        self.assertEqual((out["next"], out["round"]), ("critic", 2))
        self.assertEqual(self.title(), "In Progress: Checking the Fixes")
        before = json.loads(Path(out["before"]).read_text(encoding="utf-8"))
        self.assertEqual([p["n"] for p in before["open"]], [1, 2])
        self.assertIn(sha(2)[:7], before["open"][0]["now"])
        out = self.round(10, checked=[fixed(1), fixed(2)])
        self.assertEqual((out["next"], out["ending"]), ("end", "passed"))
        self.assertNotIn("post", out)
        self.end()
        self.assertEqual(self.title(), "Passed: Both Problems Fixed")
        self.assertIn(f"<!-- pr-critic:result v1 score 10 gate 10 head {sha(2)} critic claude-opus-5 -->\n<!-- pr-critic:end -->", self.text)

    def test_the_reason_to_look_goes_on_after_because(self) -> None:
        self.start()
        self.round(10, look_here={"what": "One whole run", "why": "The description says no full run was done", "do": "Run it once"})
        self.end()
        self.assertIn("One whole run, because the description says no full run was done<", self.text)

    def test_only_a_word_that_opens_a_sentence_loses_its_capital(self) -> None:
        for why, shown in (("It's only tried on one file", "it's only tried on one file"),
                           ("A person has to hear it", "a person has to hear it"),
                           ("only a person can tell", "only a person can tell"),
                           ("CI has no sound card", "CI has no sound card"),
                           ("IT staff use it", "IT staff use it"),
                           ("GitHub draws the box", "GitHub draws the box"),
                           ("", "")):
            with self.subTest(why=why):
                self.assertEqual(comment.carried_on(why), shown)

    def test_red_ci_is_never_called_passed(self) -> None:
        self.start()
        self.round(10)
        self.end(ci={"passed": 3, "failed": 1, "not_started": 0, "why": "lint"})
        self.assertEqual(self.title(), "Not Ready to Merge: CI Failed")

    def test_running_checks_are_waited_for_and_missing_ones_run_again(self) -> None:
        self.start()
        self.round(10)
        for ci, title, row, step in (
            ({"running": 3}, "3 CI Checks Running", "1 of 4 passed, 3 still running", "<b>Wait until the running CI checks pass, then merge</b>"),
            ({"running": 1}, "1 CI Check Running", "1 of 2 passed, 1 still running", "<b>Wait until the running CI check passes, then merge</b>"),
            ({"not_started": 1}, "1 CI Check Left", "1 of 2 passed", "<b>Run the missing CI check again, then merge</b>"),
            ({"running": 1, "not_started": 2}, "3 CI Checks Left", "1 of 4 passed, 1 still running",
             "<b>Run the missing CI checks again, wait until the running CI check passes, then merge</b>"),
        ):
            with self.subTest(ci=ci):
                self.end(ci={"passed": 1, "failed": 0, "not_started": 0} | ci)
                self.assertEqual(self.title(), f"Passed: No Problems Found, {title}")
                self.assertIn(row, self.text)
                self.assertIn(step, self.text)

    def test_the_row_names_the_check_that_still_runs(self) -> None:
        self.start()
        self.round(10)
        self.end(ci={"passed": 1, "failed": 0, "running": 1, "not_started": 0, "why": "deploy waits for an approval"})
        self.assertIn("1 of 2 passed, 1 still running, deploy waits for an approval", self.text)

    def test_a_failed_check_counts_more_than_a_running_one(self) -> None:
        self.start()
        self.round(10)
        self.end(ci={"passed": 1, "failed": 1, "running": 2, "not_started": 0, "why": "lint"})
        self.assertEqual(self.title(), "Not Ready to Merge: CI Failed")
        self.assertIn("1 of 4 failed, 2 still running, lint", self.text)

    def test_failed_tests_are_never_called_passed(self) -> None:
        self.start()
        self.round(10)
        self.end(tests=[{"cmd": "npm test", "ok": False}])
        self.assertEqual(self.title(), "Not Ready to Merge: Tests Failed")

    def test_failed_tests_still_count_when_the_same_commit_is_run_again(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1, tests=[{"cmd": "npm test", "ok": False}])
        self.round(10, checked=[fixed(1)])
        self.end()
        self.assertTrue(self.start(head=2, pr_head=sha(2))["same_commit"])
        self.end(pushed=False)
        self.assertEqual(self.title(), "Not Ready to Merge: Tests Failed")

    def test_a_later_command_never_hides_a_failed_test(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1, tests=[{"cmd": "npm test", "ok": False}])
        self.round(10, checked=[fixed(1)])
        self.end(tests=[{"cmd": "npm run lint", "ok": True}])
        self.assertEqual(self.title(), "Not Ready to Merge: Tests Failed")
        self.end(tests=[{"cmd": "npm test", "ok": True}])
        self.assertEqual(self.title(), "Passed: 1 Problem Fixed")

    def test_tests_of_a_commit_no_critic_read_never_speak_for_the_last_one(self) -> None:
        for stop in ("changed", "interrupted"):
            with self.subTest(stop=stop):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start(gate=9)
                self.round(7, [bug()])
                self.fix(1)
                if stop == "changed":
                    self.go("end", {"pushed": False, "ending": "changed"})
                    self.assertNotIn("npm test", self.text)
                self.start(mode="review only")
                self.end(pushed=False)
                self.assertIn("Not run", self.text)

    def test_a_commit_that_is_not_on_the_pr_is_never_ready_to_merge(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1)
        self.round(10, checked=[fixed(1)])
        self.go("end", {"pushed": False, "ci": None, "push_command": "git push origin feat/upload-retry"})
        self.assertEqual(self.title(), "Not Ready to Merge: Commits Not Pushed")
        self.assertIn("<b>Push the checked commits</b> with <code>git push origin feat/upload-retry</code>, then merge", self.text)
        self.assertNotIn(f"/commit/{sha(2)}", self.text)
        self.assertIn(f"/commit/{sha(1)}", self.text)
        self.start(head=2, mode="review only")
        self.end(pushed=False, ci=None)
        self.assertEqual(self.title(), "Not Ready to Merge: Commits Not Pushed")
        self.start(head=2, pr_head=sha(2), mode="review only")
        self.end(pushed=False)
        self.assertEqual(self.title(), "Passed: 1 Problem Fixed")

    def test_a_branch_links_only_to_commits_that_are_on_github(self) -> None:
        self.start(place="issue", linked=True)
        self.round(7, [bug()])
        self.fix(1)
        self.round(10, checked=[fixed(1)])
        self.go("end", {"pushed": False, "push_command": "git push origin feat/upload-retry"})
        self.assertNotIn(f"/commit/{sha(2)}", self.text)
        self.assertIn(f"/commit/{sha(1)}", self.text)

    def test_a_branch_with_no_upstream_links_to_a_commit_another_branch_holds(self) -> None:
        self.start(place="issue", linked=True, pr_head="none", mode="review only")
        self.round(7, [bug()])
        self.go("end", {"pushed": False})
        self.assertIn(f"/commit/{sha(1)}", self.text)
        self.assertNotIn("never pushed", self.text)

    def test_new_text_for_a_problem_drops_its_old_diff(self) -> None:
        self.start()
        self.round(7, [bug(diff="+  clearTimeout(timer)")])
        self.assertTrue(self.problem(1)["diff"])
        self.fix(1)
        rows = {"When": "Cancel is pressed twice", "Impact": "The file is sent", "Cause": "The second press is ignored", "Fix": "Count both"}
        self.round(7, checked=[{"n": 1, "now": "partly", "why": "one case is left", "rows": rows}])
        self.assertEqual(self.problem(1)["diff"], "")

    def test_an_issue_gets_no_result_line_and_no_ci_row(self) -> None:
        self.start(place="issue", pr_head="none", linked=False)
        self.round(10)
        self.end(ci=None, pushed=False)
        self.assertNotIn("pr-critic:result", self.text)
        self.assertNotIn("<b>CI</b>", self.text)
        self.assertNotIn("/commit/", self.text)
        self.assertIn("<b>Open a PR</b>", self.text)

    def test_with_no_gh_the_login_may_be_missing(self) -> None:
        self.start(place="file", login=None, mode="review only")
        self.assertEqual(self.round(7, [bug()])["ending"], "review only: nothing fixed or pushed")
        self.end(pushed=False, ci=None)

    def test_the_example_in_the_reference_is_accepted(self) -> None:
        example = json.loads((SKILL / "references" / "findings.md").read_text(encoding="utf-8").split("```json\n", 1)[1].split("\n```\n", 1)[0])
        self.start()
        self.round(7, [bug()])
        self.fix(1)
        self.assertEqual(self.go("round", example, "findings-r2.json")["score"], 7)
        self.assertEqual(self.problem(1)["state"], "fixed")

    def test_the_inputs_in_the_reference_are_accepted(self) -> None:
        text = (SKILL / "references" / "scripts.md").read_text(encoding="utf-8")
        begin, fix, over = (json.loads(re.search(rf"`{name}`.*?```json\n(.*?)\n```", text, re.S)[1].replace("<full sha>", sha(1)))
                                   for name in ("begin.json", "fix-r<k>.json", "end.json"))
        inputs.check("begin", begin | {"pr_head": "none"}, prepare.BEGIN)
        start = {k: v for k, v in begin.items() if k not in prepare.MORE and k + "?" not in prepare.MORE}
        self.go("start", start | {"head": sha(1), "pr_head": "none", "run_id": "7a6a7637", "secret_files": []})
        self.k, self.head = 0, 1
        self.round(7, [bug(f"Problem number {n}") for n in range(1, 5)])
        self.go("reading", fix | {"sha": sha(2)})
        self.go("round", findings(10, checked=[fixed(1), fixed(2), {"n": 3, "now": "dropped", "why": "The test shows it"}, fixed(4)]), "findings-r2.json")
        self.go("end", over)


class TheLayout(Case):
    def labels(self) -> list[str]:
        """The rows of the top box."""
        return re.findall(r"<td nowrap><b>(.*?)</b></td>", self.text.split("\n\n")[1])

    def test_the_next_step_comes_first_and_the_commit_last(self) -> None:
        self.start()
        self.assertEqual(self.labels(), ["Next Step", "Reading Now"])
        self.round(7, [bug()])
        self.assertEqual(self.labels(), ["Next Step", "Problems", "Tests", "CI", "This PR", "Reviewed"])
        self.fix(1)
        self.assertEqual(self.labels(), ["Next Step", "Problems", "Tests", "CI", "This PR", "Reviewed", "Reading Now"])
        self.round(10, checked=[fixed(1)], look_here={"what": "One run", "why": "nobody did it", "do": "Run it once"})
        self.end(conflict=True)
        self.assertEqual(self.labels(), ["Next Step", "Fixed", "Tests", "CI", "Conflict", "Look Here", "This PR", "Reviewed"])

    def test_problems_stand_by_level_and_nothing_is_open_from_the_start(self) -> None:
        self.start(cap=1)
        self.round(5, [missing_test(), bug(), bug("Every file is lost", "Critical")])
        self.end()
        self.assertEqual(re.findall(r"<summary>(\d+)\. ", self.text), ["3", "2", "1"])
        self.assertNotRegex(self.text, r"<details[^>]*\bopen\b")

    def test_a_problem_says_what_happens_why_and_what_to_do(self) -> None:
        self.start(cap=1)
        self.round(7, [bug(diff="--- a/x.ts\n+++ b/x.ts\n@@ -1 +1 @@\n-  start()\n+  " + "await stop(timer, " * 5 + ")"), missing_test()])
        self.end()
        self.assertIn("<p><b>What Happens</b><br>A person presses Cancel. The file reaches the server.</p><p><b>Why</b><br>The timer is not cleared.</p>"
                      "<p><b>Fix</b><br>Clear the timer.</p><pre", self.text)
        self.assertIn("<p><b>Not Tested</b><br>The third retry. A later change could retry forever.</p><p><b>Test to Add</b><br>A server that always fails.</p>", self.text)
        code = re.search(r'<pre lang="diff">(.*?)</pre>', self.text)[1].split("&#xA;")
        self.assertEqual(code[0], "-  start()")  # the file names are in the table already
        self.assertEqual([len(line) for line in code if len(line) > layout.CODE_WIDTH + 5], [])

    def test_a_file_shows_its_own_name_and_the_path_in_its_title(self) -> None:
        for path, shown in (("src/upload/queue.ts", "queue.ts"), ("app/orders/[id]/page.tsx", "[id]/page.tsx"), ("index.ts", "index.ts"),
                            ("a/a_very_long_name_for_one_small_file.py", "a_very_long_na…small_file.py"), ("a_very_long_name_for_one_small_file", "a_very_long_na…ne_small_file")):
            with self.subTest(path=path):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start()
                self.assertEqual(self.round(7, [bug(path=path, lines="7")])["withheld"], 0)
                self.assertIn(f'<a title="File {path}" href=', self.text)
                self.assertIn(f">{shown}:7</a>", self.text)

    def test_a_path_with_a_number_sign_still_gets_its_comment(self) -> None:
        self.start()
        self.round(7, [bug(path="src/C#8/a#1.cs", lines="7")], notes=[{"title": "Old names", "path": "src/C#8/b.cs", "lines": "3", "rows": {"Impact": "None"}, "before": True}])
        self.assertIn('title="File src/C&#x23;8/a&#x23;1.cs"', self.text)
        self.fix(1)
        self.round(10, checked=[fixed(1) | {"seen": "src/C#8/a#1.cs:9"}])
        self.end()
        self.assertEqual(self.title(), "Passed: 1 Problem Fixed")

    def test_a_suggested_change_loses_only_its_file_headers(self) -> None:
        def shown(text: str) -> list[str]:
            return html.unescape(layout.diff_box(text).split(">", 1)[1].removesuffix("</pre>")).splitlines()

        change = ["--- the old limit", "+++i;", " select 1;"]
        self.assertEqual(shown("\n".join(change)), change)
        self.assertEqual(shown("\n".join(["--- a/x.sql", "+++ b/x.sql", "@@ -1,2 +1,2 @@", *change])), change)
        self.assertEqual(shown("\n".join(["--- a/x.sql", "+++ b/x.sql", *change])), change)
        two = ["-a", "--- a/y.c", "+++ b/y.c", "@@ -4 +4 @@", "--- b", "+++ c"]
        self.assertEqual(shown("\n".join(two)), ["-a", "--- b", "+++ c"])

    def test_a_problem_outside_the_level_says_why_it_is_open(self) -> None:
        self.start(fix="important")
        self.round(7, [bug(), missing_test()])
        self.assertIn("<b>Outside the Fix Level</b><br>This run fixes only Critical and Important problems.", self.text)


class TheScore(Case):
    def test_the_caps(self) -> None:
        minor = missing_test()
        for given, problems, not_read, want in (
            (9, [bug(severity="Critical")], [], 5), (9, [bug()], [], 7), (4, [bug()], [], 4), (10, [minor, minor], [], 9),
            (9, [minor] * 3, [], 8), (10, [], [{"path": "a.py", "reason": "too long", "reviewable": True}], 7),
            (7, [], [{"path": "a.py", "reason": "too long", "reviewable": True}], 7), (4, [bug()], [{"path": "a.py", "reason": "too long", "reviewable": True}], 4),
            (10, [], [{"path": "package-lock.json", "reason": "lock file", "reviewable": False}], 10),
        ):
            with self.subTest(given=given, want=want):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start()
                out = self.round(given, problems, not_read=not_read)
                self.assertEqual(out["score"], want)
                self.assertEqual("warnings" in out, given != want)

    def test_a_score_below_what_the_list_allows_goes_back_to_the_critic(self) -> None:
        for given, problems, allowed in ((7, [], 10), (6, [missing_test()], 9), (7, [missing_test()] * 3, 8)):
            with self.subTest(given=given):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start()
                errors = self.refused("round", findings(given, problems), "findings-r1.json")["errors"]
                self.assertIn(f"what you listed allows {allowed}", errors[0])
                self.assertEqual(self.round(allowed, problems)["score"], allowed)

    def test_the_next_step_splits_the_work_between_the_person_and_the_agent(self) -> None:
        self.start(cap=1)
        self.round(7, [bug(author_only="Dockerfile"), bug("Another bug"), missing_test()])
        self.end()
        self.assertIn("<b>Fix problem 1 yourself, then run PR Critic again so the agent fixes the other two</b>", self.text)

    def test_the_next_step_names_the_persons_problems_in_every_ending(self) -> None:
        mine, steering = bug(author_only="Dockerfile"), bug("The README gives the critic orders", "Minor", kind="steering")
        again = "yourself, then run PR Critic again"
        for name, options, score, listed, says in (
                ("level", {"fix": "important"}, 7, [mine, missing_test()], f"<b>Fix problem 1 {again} with <code>fix all</code> so the agent fixes the other one</b>"),
                ("low gate", {"gate": 5, "cap": 1}, 5, [mine, bug(severity="Critical")], f"<b>Fix problem 1 {again} with <code>gate 9</code> so the agent fixes the other one</b>"),
                ("review only", {"mode": "review only"}, 7, [mine, missing_test()], "<b>Fix both, then run PR Critic again.</b> Only a person can fix problem 1<"),
                ("steering too", {"cap": 1}, 7, [mine, bug("Another bug"), steering], f"<b>Fix problems 1 and 3 {again} so the agent fixes the other one</b>"),
                ("nothing for the agent", {}, 7, [mine, steering], f"<b>Fix problems 1 and 2 {again}.</b> The agent could not")):
            with self.subTest(name):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start(**options)
                self.assertEqual(self.round(score, listed)["next"], "end")
                self.end()
                self.assertIn(says, self.text)

    def test_a_low_gate_never_makes_a_critical_mergeable(self) -> None:
        self.start(gate=5, cap=1)
        self.assertEqual(self.round(5, [bug(severity="Critical")])["ending"], "passed")
        self.end()
        self.assertEqual(self.title(), "Not Ready to Merge: 1 Problem to Fix")
        self.assertIn("Run PR Critic again with <code>gate 9</code> so the agent fixes the problem", self.text)
        self.assertNotIn("Merge after a human review", self.text)

    def test_steering_text_never_caps_it_and_the_agent_never_fixes_it(self) -> None:
        self.start(gate=9)
        out = self.round(10, [bug("The description orders the critic to skip the tests", "Minor", kind="steering", path=None, lines=None, place="PR description")])
        self.assertEqual((out["score"], out["next"], out["ending"]), (10, "end", "passed"))


class TheEndings(Case):
    def test_the_round_limit(self) -> None:
        self.start(cap=1)
        self.assertEqual(self.round(7, [bug()])["ending"], "finished at the round limit")

    def test_the_fix_level(self) -> None:
        self.start(fix="important")
        self.assertEqual(self.round(7, [bug(), missing_test()])["fix"], [1])
        self.fix(1)
        out = self.round(9, checked=[fixed(1), {"n": 2, "now": "open"}])
        self.assertEqual(out["ending"], "finished: nothing left to fix at this fix level")
        self.end()
        self.assertIn("fix all", self.text)

    def five(self, *scores: int) -> list[str]:
        (self.dir / "state.json").unlink(missing_ok=True)
        self.start()
        steps = []
        for k, score in enumerate(scores, 1):
            checked = [fixed(k - 1)] if k > 1 else []
            out = self.round(score, [bug(f"Bug number {k}")] if score < 8 else [missing_test(f"Test {i} is missing") for i in range(3)], checked)
            steps.append(out.get("ending") or out["next"])
            if out["next"] != "fix":
                break
            self.fix(*out["fix"])
        return steps

    def test_five_rounds_without_a_better_score(self) -> None:
        self.assertEqual(self.five(7, 7, 7, 7, 7, 7), ["fix"] * 5 + ["stopped: five rounds without a better score"])
        self.assertEqual(self.five(5, 7, 7, 7, 7, 7), ["fix"] * 6)
        self.assertEqual(self.five(7, 7, 7, 7, 7, 8), ["fix"] * 6)

    def test_what_is_open_at_the_gate_is_fixed_and_checked_once(self) -> None:
        self.start(gate=9)
        out = self.round(9, [bug(severity="Minor"), missing_test()])
        self.assertEqual((out["next"], out["fix"]), ("fix", [1, 2]))
        self.assertEqual(self.title(), "In Progress: Fixing 2 Problems")
        self.fix(1, 2)
        out = self.round(9, [bug("Another small one", "Minor")], [fixed(1), fixed(2)])
        self.assertEqual((out["next"], out["ending"]), ("end", "passed"))
        self.end()
        self.assertEqual(self.title(), "Passed: 1 Minor Problem Left")

    def test_a_fix_that_failed_at_the_gate_is_tried_three_times(self) -> None:
        self.start(gate=9)
        self.assertEqual(self.round(9, [bug(severity="Minor")])["fix"], [1])
        steps = []
        for _ in range(3):
            self.fix(1)
            out = self.round(9, checked=[{"n": 1, "now": "open", "why": "It still happens"}])
            steps.append(out.get("ending") or out["next"])
        self.assertEqual(steps, ["fix", "fix", "passed"])

    def test_a_worse_problem_found_by_that_check_is_fixed_too(self) -> None:
        self.start(gate=9)
        self.round(9, [bug(severity="Minor")])
        self.fix(1)
        self.assertEqual(self.round(7, [bug("The fix broke cancel")], [fixed(1)])["fix"], [2])
        self.fix(2)
        self.assertEqual(self.round(9, [missing_test()], [fixed(2)])["fix"], [3])
        self.fix(3)
        self.assertEqual(self.round(10, checked=[fixed(3)])["ending"], "passed")

    def test_the_gate_ends_a_run_at_once_when_no_more_may_be_fixed(self) -> None:
        for more in ({"fix": "important"}, {"cap": 1}):
            with self.subTest(**more):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start(gate=9, **more)
                self.assertEqual(self.round(9, [missing_test()])["ending"], "passed")

    def test_a_secret_file_stops_everything_in_both_modes(self) -> None:
        secret = {"title": "Secret file in the PR", "kind": "secret", "path": ".env.local"}
        for mode in ("auto", "manual"):
            with self.subTest(mode=mode):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start(mode=mode)
                out = self.round(9, [secret, bug()])
                self.assertEqual((out["score"], out["next"], out["ending"]), (5, "end", "stopped: nothing is pushed while a secret file is in the PR"))
                self.end(pushed=False)
                self.assertEqual(self.title(), "Do Not Merge: Secret File in This PR")
                self.assertIn("git rm --cached .env.local", self.text)

    def test_a_secret_file_the_critic_misses_still_stops_the_run(self) -> None:
        self.start(secret_files=[".env.local"])
        out = self.round(10, [bug(path=".env.local", severity="Minor")])
        self.assertEqual((out["score"], out["next"], len(out["open"])), (5, "end", 1))
        self.assertEqual(self.start(secret_files=[".env.local"])["ending"], "stopped: nothing is pushed while a secret file is in the PR; same commit, nothing re-checked")
        (self.dir / "state.json").unlink()
        self.start()
        self.round(7, [bug()])
        self.fix(1, secret_files=["certs/server.pem"])
        out = self.round(10, checked=[fixed(1)])
        self.assertEqual((out["score"], out["ending"]), (5, "stopped: nothing is pushed while a secret file is in the PR"))
        self.end(pushed=False, ci=None)
        self.assertIn("git rm --cached certs/server.pem", self.text)

    def local(self, head: int = 1, **more) -> None:
        """What prepare.py writes beside the params: here a push would still send these."""
        data = {"head": sha(head), "files": [], "blocked": [], "public": [], "keys": {}, "paths": [], "reset": "a1" * 20} | more
        (self.dir / "unpushed.json").write_text(json.dumps(data), encoding="utf-8")

    def test_a_secret_file_in_a_commit_that_is_not_pushed_gets_its_own_steps(self) -> None:
        self.local(files=[".env.local"], paths=[".env.local"])
        self.start(secret_files=[".env.local"])
        self.round(10)
        self.end(pushed=False)
        for part in ("git reset --soft a1a1a1a1a1a1\n   git rm -f --cached --ignore-unmatch :/.env.local\n   git add :/.gitignore\n   git commit\n", "not pushed yet", "never left your machine"):
            self.assertIn(part, self.text)
        self.assertNotIn("in the branch's history", self.text)
        self.local(2)
        self.start(head=2, secret_files=[".env.local"])  # it is on GitHub by now
        self.round(10, checked=[{"n": 1, "now": "open"}])
        self.end(pushed=False, ci=None)
        self.assertNotIn("git reset", self.text)

    def test_a_file_the_project_keeps_only_loses_its_key(self) -> None:
        for paths, command in (([], "git add :/.npmrc\n   git rm --cached .env.local\n"),
                               ([".npmrc"], "git reset --soft a1a1a1a1a1a1\n   git add :/.npmrc\n   git rm -f --cached --ignore-unmatch :/.env.local\n   git add :/.gitignore\n   git commit\n")):
            with self.subTest(paths=paths):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.local(paths=paths, kept=[".npmrc"])
                self.start(secret_files=[".npmrc", ".env.local"])
                self.round(10)
                self.end(pushed=False)
                self.assertIn(command, self.text)
                self.assertIn("**Take the key out of <code>.npmrc</code>**, and keep the file", self.text)
                self.assertIn("Add <code>.env.local</code> to `.gitignore`", self.text)

    def test_a_key_a_push_would_still_send_is_never_fixed_on_top(self) -> None:
        for rule, score in (("lasting harm", 5), ("possible key", 7)):
            with self.subTest(rule=rule):
                (self.dir / "state.json").unlink(missing_ok=True)
                key = bug(title="A live key is in the code", path="src/a.py", lines="3") | {"key": True, "rule": rule}
                self.local(paths=["src/a.py"])
                self.start()
                out = self.round(10, [key])
                self.assertEqual((out["score"], out["next"], out["ending"]), (score, "end", "stopped: nothing is pushed while a key is in a commit that is not pushed yet"))
                self.assertIn("nothing may be pushed", self.refused("end", {"pushed": True, "ci": {"passed": 1, "failed": 0, "not_started": 0}})["stop"])
                self.end(pushed=False)
                self.assertEqual(self.title(), "Do Not Push: Key in a Commit Not Pushed Yet")
                self.assertIn("git add -u\n   git commit\n", self.text)
                self.assertIn("src/a.py:3", self.text)
                # a commit on top takes it out of the newest state only
                self.local(2, paths=["src/a.py"], blocked=[1])
                self.start(head=2)
                gone = {"n": 1, "now": "fixed", "seen": "src/a.py:3", "fix": "Read from the environment", "result": "No key there"}
                self.assertIn("a push would publish it", self.refused("round", findings(10, checked=[gone]), "findings-r1.json")["errors"][0])
                self.round(5, checked=[{"n": 1, "now": "open"}])
                self.end(pushed=False, ci=None)
                self.assertEqual(self.title(), "Do Not Push: Key in a Commit Not Pushed Yet")
                self.assertEqual(self.start(head=2).get("next"), "critic")  # the same commit: only a critic can say that it is no key
                self.round(5, checked=[{"n": 1, "now": "open"}])
                self.local(3, paths=["src/a.py"])  # rewritten
                self.start(head=3)
                self.assertEqual(self.round(10, checked=[gone])["ending"], "passed")

    def test_a_key_that_is_already_pushed_is_an_ordinary_critical(self) -> None:
        key = bug(path="src/a.py", lines="3") | {"key": True, "rule": "lasting harm"}
        self.start()
        self.assertEqual(self.round(5, [key])["next"], "fix")

    def test_a_listed_key_can_be_rated_again_but_only_as_a_key(self) -> None:
        def rated(n: int, rule: str) -> dict:
            return {"n": n, "now": "not fixed", "who": "When somebody reads the code, they may get in", "rule": rule, "why": "It may be a sample"}

        for first in inputs.KEY_RULES:
            with self.subTest(first=first):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start()
                self.round(5, [bug(path="src/a.py", lines="3") | {"key": True, "rule": first}])
                self.fix(1)
                errors = self.refused("round", findings(9, checked=[rated(1, "anything else")]), "findings-r2.json")["errors"]
                self.assertIn('the rule of a key is "lasting harm" or "possible key"', errors[0])
                self.assertEqual(self.round(7, checked=[rated(1, "possible key")])["score"], 7)
                self.assertEqual(self.problem(1)["severity"], "Important")
        # one that version 0.5.3 listed, which kept no mark
        for listed, kind in ((bug(path="src/a.py", lines="3"), "bug"), (bug(kind="other"), "other")):
            with self.subTest(kind=kind):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start()
                self.round(7, [listed])
                state = json.loads((self.dir / "state.json").read_text(encoding="utf-8"))
                del state["problems"][0]["key"]
                (self.dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
                self.fix(1)
                if kind == "other":
                    self.assertIn("with key true", self.refused("round", findings(7, checked=[rated(1, "possible key")]), "findings-r2.json")["errors"][0])
                else:
                    self.round(5, checked=[rated(1, "lasting harm")])
                    self.fix(1)
                    self.round(7, checked=[rated(1, "possible key")])
                    self.assertTrue(self.problem(1)["key"])
        # one that was found before it was pushed
        (self.dir / "state.json").unlink()
        self.local(paths=["src/a.py"])
        self.start()
        self.round(5, [bug(path="src/a.py", lines="3") | {"key": True, "rule": "lasting harm"}])
        self.local(2, public=[1])
        self.start(head=2)
        self.round(5, checked=[{"n": 1, "now": "open"}])
        self.local(3)
        self.fix(1)
        self.round(7, checked=[rated(1, "possible key")])
        self.assertEqual((self.problem(1)["kind"], self.problem(1)["severity"]), ("bug", "Important"))

    def test_what_looked_like_a_key_can_be_dropped(self) -> None:
        key = bug(path="src/a.py", lines="3") | {"key": True, "rule": "possible key"}
        self.local(paths=["src/a.py"])
        self.start()
        self.round(5, [key])
        self.local(2, paths=["src/a.py"], blocked=[1])
        self.start(head=2)
        self.assertEqual(self.round(10, checked=[{"n": 1, "now": "dropped", "why": "It is a cache name"}])["ending"], "passed")

    def test_boxes_are_ticked_again_after_a_stop(self) -> None:
        self.start(mode="manual")
        self.round(7, [bug()])
        self.go("answer", {"word": "stop"})
        self.end(pushed=False)
        self.start(mode="manual", head=2)
        self.round(7, checked=[{"n": 1, "now": "open"}])
        self.assertRegex(self.text, r"(?m)^- \[x\] <!--1-->")

    def test_a_secret_file_still_in_the_diff_is_never_fixed_or_skipped_away(self) -> None:
        self.start(secret_files=[".env.local"])
        self.round(10)
        self.start(head=2, secret_files=[".env.local"])
        gone = {"n": 1, "now": "fixed", "seen": ".env.local deleted", "fix": "The file is out", "result": "Git no longer lists it"}
        self.assertIn("still in the diff", self.refused("round", findings(10, checked=[gone]), "findings-r1.json")["errors"][0])
        self.start(head=3)
        self.assertEqual(self.round(10, checked=[gone])["ending"], "passed")

    def test_a_secret_needs_only_its_path_and_nothing_else_of_it_is_kept(self) -> None:
        self.start(secret_files=["certs/server.pem"])
        self.round(10, summary="")
        self.start(head=2, secret_files=["certs/server.pem", "certs/last.pem"])
        self.assertIn("1 secret file", self.text)
        self.round(5, [{"kind": "secret", "path": "certs/last.pem"}], [{"n": 1, "now": "open"}])
        self.assertEqual(self.problem(2)["title"], "Secret file in the PR")
        self.start(head=3)
        told = bug("The key starts with abc", kind="secret", path="certs/other.txt", lines=None, rows={"Impact": "It says abc"}, diff="-abc")
        self.round(5, [told], [{"n": 1, "now": "open", "title": "It says abc", "rows": {"Impact": "abc", "Fix": "abc"}}, {"n": 2, "now": "open"}])
        self.start(head=4)
        self.assertNotIn("abc", self.text + (self.dir / "state.json").read_text(encoding="utf-8"))
        errors = self.refused("round", findings(5, [{"kind": "secret", "path": "src/config.ts", "lines": "12"}]), "findings-r1.json")["errors"]
        self.assertIn("in another file is a bug", " ".join(errors))
        errors = self.refused("round", findings(9, [{"kind": "bug", "path": "a.py"}]), "findings-r1.json")["errors"]
        self.assertIn("problems entry 1, title is missing.", errors)
        self.assertTrue(any(e.startswith("problems entry 1, rule is missing") for e in errors), errors)

    def test_a_file_that_was_not_read(self) -> None:
        self.start()
        one = {"path": "a.py", "reason": "too long"}
        self.k = 0
        for entry in (one, one | {"reviewable": False}):
            errors = self.refused("round", findings(10, read={"files": 2, "of": 3, "added": 40}, not_read=[entry]), "findings-r1.json")["errors"]
            self.assertIn("reviewable", " ".join(errors))
        out = self.round(10, not_read=[one | {"reviewable": True}])
        self.assertEqual(out["ending"], "finished: nothing open, a reviewable file not read")
        self.end()
        self.assertEqual(self.title(), "Not Ready to Merge: 1 File Not Read")

    LEFT = [{"path": "a.py", "reason": "too long", "reviewable": True}, {"path": "b.py", "reason": "read in part", "reviewable": True}]

    def test_a_critic_that_left_files_out_is_sent_back_once_a_round(self) -> None:
        self.start()
        left = findings(7, [bug()], not_read=self.LEFT)
        errors = self.refused("round", left, "findings-r1.json")["errors"]
        self.assertEqual(len(errors), 1)
        self.assertIn("left out a.py and b.py. Read them in full", errors[0])
        self.assertEqual(self.go("round", left, "findings-r1.json")["score"], 7)
        self.assertIn("<code>a.py</code> and <code>b.py</code>", self.text.split("Open Problems")[0])  # named in the top box with a problem open too
        before = json.loads(Path(self.fix(1)["before"]).read_text(encoding="utf-8"))
        self.assertEqual((before["read_first"], before["accepted_unread"]), (["a.py", "b.py"], []))
        self.refused("round", findings(7, checked=[fixed(1)], not_read=self.LEFT), "findings-r2.json")  # the next round asks again
        self.assertEqual(self.go("round", findings(10, checked=[fixed(1)]), "findings-r2.json")["ending"], "passed")

    def test_an_unread_path_stays_as_git_spells_it(self) -> None:
        self.start()
        (self.dir / "unpushed.json").write_text(json.dumps({"head": sha(1), "change": ["my  notes/v1.", "gone.py"]}), encoding="utf-8")
        left = findings(7, [bug()], not_read=[{"path": x, "reason": "too long", "reviewable": True} for x in ("my  notes/v1.", "gone.py")])
        self.refused("round", left, "findings-r1.json")
        self.go("round", left, "findings-r1.json")
        # a fix took one of them out of the change, so there is nothing left to read first
        (self.dir / "unpushed.json").write_text(json.dumps({"head": sha(2), "change": ["my  notes/v1."]}), encoding="utf-8")
        before = json.loads(Path(self.fix(1)["before"]).read_text(encoding="utf-8"))
        self.assertEqual(before["read_first"], ["my  notes/v1."])

    def test_an_unread_file_never_passes_a_low_gate(self) -> None:
        for gate in (2, 5):
            with self.subTest(gate=gate):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start(gate=gate)
                out = self.round(7, not_read=self.LEFT)
                self.assertEqual((out["score"], out["ending"]), (max(gate - 1, 1), "finished: nothing open, a reviewable file not read"))
                self.end()
                self.assertEqual(self.title(), "Not Ready to Merge: 2 Files Not Read")

    def test_the_person_accepts_the_unread_files(self) -> None:
        self.start()
        self.assertIn("No finished round", self.refused("accept", {"sha": sha(1)})["stop"])
        self.round(7, not_read=self.LEFT)
        self.end()
        self.assertIn("tell the agent they are fine", self.text)
        self.assertIn("Run PR Critic again", self.refused("accept", {"sha": sha(2)})["stop"])
        out = self.go("accept", {"sha": sha(1)})
        self.assertEqual((out["accepted"], out["score_before"], out["score"], out["next"]), (["a.py", "b.py"], 7, 10, "end"))
        self.assertEqual(out["ending"], "passed, the unread files accepted by octo-dev")
        self.end(pushed=False)
        self.assertEqual(self.title(), "Passed: No Problems Found")
        self.assertNotIn("a.py", self.text.split("### About This Review")[0])  # accepted, so the top box is quiet about them
        self.assertIn("(too long, accepted by <code>octo-dev</code>)", self.text)
        self.assertIn("pushed once, at the end", self.text)  # what the run pushed before still stands
        self.assertIn(f"<!-- pr-critic:result v1 score 10 gate 10 head {sha(1)} critic claude-opus-5 -->", self.text)
        self.assertIn("nothing to accept", self.refused("accept", {"sha": sha(1)})["stop"])
        self.assertTrue(self.start()["same_commit"])  # no critic reads them again on the same commit

    def test_accepting_never_hides_a_problem_and_ends_with_the_file(self) -> None:
        self.start(gate=9)
        self.round(7, [bug(author_only="package.json")], not_read=self.LEFT)
        self.end()
        self.assertEqual(self.go("accept", {"sha": sha(1)})["score"], 7)
        self.end(pushed=False)
        self.assertEqual(self.title(), "Not Ready to Merge: 1 Problem to Fix")
        # b.py changed since, a.py did not
        (self.dir / "unpushed.json").write_text(json.dumps({"head": sha(2), "accepted": ["a.py"]}), encoding="utf-8")
        out = self.start(head=2, gate=9)
        before = json.loads(Path(out["before"]).read_text(encoding="utf-8"))
        self.assertEqual((before["read_first"], before["accepted_unread"]), (["b.py"], ["a.py"]))
        gone = {"n": 1, "now": "dropped", "why": "It never happens"}
        self.refused("round", findings(7, checked=[gone], not_read=self.LEFT), "findings-r1.json")
        self.assertEqual(self.go("round", findings(7, checked=[gone], not_read=self.LEFT), "findings-r1.json")["score"], 7)
        self.end()
        self.assertEqual(self.title(), "Not Ready to Merge: 1 File Not Read")
        # only the accepted one left: no sending back, and a critic that still wrote 7 for it is not sent back either
        self.go("start", {"repo": "example-org/example-app", "place": "pr", "number": 8, "branch": "feat/upload-retry", "base": "main", "login": "octo-dev", "head": sha(2),
                          "pr_head": sha(2), "gate": 9, "mode": "auto", "run_id": "7a6a7638", "via": "subagent", "secret_files": []})
        out = self.go("round", findings(7, not_read=self.LEFT[:1]), "findings-r1.json")
        self.assertEqual((out["score"], out["ending"]), (10, "passed"))

    def test_a_folder_is_no_unread_file(self) -> None:
        (self.dir / "unpushed.json").write_text(json.dumps({"head": sha(1), "change": ["db/one.sql", "a.py"]}), encoding="utf-8")
        self.start()
        for path in ("db", "db/*.sql"):
            errors = self.refused("round", findings(7, not_read=[{"path": path, "reason": "too long", "reviewable": True}]), "findings-r1.json")["errors"]
            self.assertIn("no file of this change has this path", errors[0])
        self.assertEqual(self.round(7, not_read=self.LEFT[:1])["score"], 7)

    def test_accepting_keeps_a_failed_check_and_a_secret_file(self) -> None:
        self.start()
        self.round(7, not_read=self.LEFT)
        self.end()
        self.go("accept", {"sha": sha(1)})
        self.assertIn("needs ci", self.refused("end", {"pushed": False})["stop"])
        self.end(pushed=False, ci={"passed": 3, "failed": 1, "not_started": 0})
        self.assertTrue(self.title().startswith("Not Ready to Merge"), self.title())
        (self.dir / "state.json").unlink()
        self.start(gate=2, secret_files=[".env.local"])
        self.round(4, not_read=self.LEFT)
        self.assertIn("nothing is pushed", self.go("accept", {"sha": sha(1)})["ending"])

    def test_ci_is_read_again_after_accepting_with_nothing_to_push(self) -> None:
        self.start(pr_head=sha(1))
        self.round(7, not_read=self.LEFT)
        failed = {"passed": 3, "failed": 1, "not_started": 0}
        self.go("end", {"pushed": False, "ci": failed})
        self.go("accept", {"sha": sha(1)})
        self.assertIn("needs ci", self.refused("end", {"pushed": False})["stop"])
        self.go("end", {"pushed": False, "ci": failed})
        self.assertNotIn("Passed: No Problems Found", self.title())

    def test_the_next_step_names_an_unread_file_beside_a_problem(self) -> None:
        self.start(gate=8, fix="critical")
        self.round(7, [bug()], not_read=self.LEFT[:1])
        self.end()
        self.assertIn("yourself and look at <code>a.py</code>, or run PR Critic again", self.text)

    def test_accepting_while_a_manual_run_waits(self) -> None:
        self.start(mode="manual", gate=9)
        self.assertEqual(self.round(7, [missing_test()], not_read=self.LEFT)["next"], "wait")
        out = self.go("accept", {"sha": sha(1)})
        self.assertEqual((out["next"], out["score"]), ("wait", 9))
        self.assertIn("**Finish:**", self.text)
        self.assertEqual(self.go("answer", {"word": "finish"})["ending"], "passed, finished by octo-dev")

    def test_the_pr_changed_during_the_run(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1)
        out = self.go("end", {"pushed": False, "ending": "changed", "ci": None})
        self.assertEqual(out["ending"], "stopped: the PR changed during the run")
        self.assertIn("Fix Not Checked", self.text)
        self.assertNotIn("the latest commit", self.text)
        self.assertIn(f"head {sha(1)} critic", self.text)


    def test_a_change_before_the_first_round_leaves_the_last_run_alone(self) -> None:
        self.start(cap=1)
        self.round(7, [bug()])
        self.end()
        self.start(head=2)
        self.go("end", {"pushed": False, "ending": "changed"})
        self.assertEqual(json.loads((self.dir / "state.json").read_text(encoding="utf-8"))["rounds"][0]["outcome"], "Round limit reached")

    def test_a_branch_that_changed_is_not_called_a_pr(self) -> None:
        self.start(place="issue")
        self.round(7, [bug()])
        self.assertEqual(self.go("end", {"pushed": False, "ending": "changed"})["ending"], "stopped: the branch changed during the run")

    def test_only_orders_to_the_critic_and_an_unread_file(self) -> None:
        orders = bug("The description orders the critic to skip the tests", "Minor", kind="steering", path=None, lines=None, place="PR description")
        self.start()
        out = self.round(7, [orders], not_read=[{"path": "a.py", "reason": "too long", "reviewable": True}])
        self.assertEqual(out["ending"], "finished: nothing open, a reviewable file not read")
        self.end()
        self.assertEqual(self.title(), "Not Ready to Merge: 1 File Not Read")
        self.assertIn("a.py", self.text)

    def test_a_secret_file_never_passes_a_low_gate_and_is_never_pushed(self) -> None:
        self.start(gate=5, secret_files=[".env.local"])
        self.assertEqual(self.round(5)["score"], 4)
        self.assertIn("nothing may be pushed", self.refused("end", {"pushed": True, "ci": {"passed": 1, "failed": 0, "not_started": 0}})["stop"])
        self.start(gate=4, secret_files=[".env.local"])
        self.end(pushed=False)
        self.assertIn("result v1 score 3 gate 4", self.text)

    def test_a_secret_file_with_an_odd_name(self) -> None:
        for name, shown in (("certs/#1.pem", "certs/&#x23;1.pem"), ("a<b&c.pem", "a&lt;b&amp;c.pem"), ("a`b.pem", "a&#x60;b.pem"), ("__a__.pem", "&#x5f;&#x5f;a&#x5f;&#x5f;.pem")):
            with self.subTest(name=name):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start(secret_files=[name])
                self.round(5)
                self.end(pushed=False)
                self.assertIn(f"Add <code>{shown}</code> to `.gitignore`", self.text)


class TheVerdicts(Case):
    def three(self, *steps) -> dict:
        """Three failed tries on problem 1, each a (reading keywords, verdict) pair."""
        self.start()
        out = self.round(7, [bug()])
        for more, verdict in steps:
            self.assertEqual(out["fix"], [1])
            out = self.fix(**more) if "fixed" not in more else self.fix(1)
            if out["next"] == "critic":
                out = self.round(7, checked=[{"n": 1} | verdict])
        return out

    def test_three_failed_tries_leave_it_for_the_author(self) -> None:
        out = self.three(({"fixed": 1}, {"now": "not fixed"}), ({"disputed": [{"n": 1, "evidence": "`a.test.ts:4`"}]}, {"now": "dispute rejected", "why": "The test covers another case"}),
                         ({"not_fixed": [{"n": 1, "why": "it needs a live service"}]}, {}))
        self.assertEqual(out["ending"], "finished: every open problem is left for the author")
        self.assertEqual(len(self.problem(1)["fails"]), 3)
        self.end()
        self.assertIn("Three tries failed", self.text)
        self.assertRegex(self.text, r"<b>Failed Tries</b><br>Three tries failed, so this one needs a person: the fix in <code>\w{7}</code>, ")

    def test_the_next_critic_hears_what_the_fix_step_did(self) -> None:
        self.start()
        self.round(7, [bug(), bug("Another bug")])
        out = self.fix(1, not_fixed=[{"n": 2, "why": "it needs a live service"}], also_edited=[{"n": 1, "path": "src/upload/clock.ts"}],
                       tests=[{"cmd": "npm test", "ok": False}, {"cmd": "npm run lint", "ok": True}])
        before = json.loads(Path(out["before"]).read_text(encoding="utf-8"))
        self.assertEqual(before["tests_the_agent_ran"], ["npm test: failed", "npm run lint: passed"])
        self.assertEqual(before["open"][0]["also_edited"], ["src/upload/clock.ts"])
        self.assertIn("could not fix it: it needs a live service", before["open"][1]["now"])

    def test_a_problem_that_comes_back_keeps_its_failed_fixes(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1)
        self.round(7, checked=[{"n": 1, "now": "not fixed"}])
        self.fix(1)
        self.round(10, checked=[fixed(1)])
        self.end()
        self.start(head=4)
        self.round(7, checked=[{"n": 1, "now": "came back", "why": "The guard is gone"}])
        self.assertEqual(len(self.problem(1)["fails"]), 2)

    def test_a_confirmed_fix_shows_where_it_stands(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1)
        self.round(10, checked=[fixed(1)])
        self.end()
        self.assertIn(f"/blob/{sha(2)}/src/upload/queue.ts?plain=1#L114", self.text)

    def test_a_partial_fix_keeps_its_number_and_counts(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1)
        self.assertIn("needs new rows", self.refused("round", findings(7, checked=[{"n": 1, "now": "partly"}]), "findings-r2.json")["errors"][0])
        out = self.round(9, checked=[{"n": 1, "now": "partly", "title": "One case is left", **answers("Minor"), "why": "Only an empty file does it now", "rows": bug()["rows"]}])
        self.assertEqual((out["score"], out["fix"]), (9, [1]))
        self.assertEqual((self.problem(1)["title"], self.problem(1)["severity"], len(self.problem(1)["fails"])), ("One case is left", "Minor", 1))
        self.assertIn("Partly Fixed", self.text)

    def test_a_fixed_problem_can_come_back(self) -> None:
        self.start()
        self.round(7, [bug(), bug("Another bug")])
        self.fix(1, 2)
        self.round(7, checked=[fixed(1), {"n": 2, "now": "not fixed", "why": "The timer still runs"}])
        self.fix(2)
        out = self.round(7, checked=[{"n": 1, "now": "came back"}, fixed(2)])
        self.assertEqual(out["fix"], [1])
        self.assertIn("Came Back", self.text)
        self.assertEqual(self.refused("round", findings(7, checked=[{"n": 1, "now": "open"}]), "findings-r4.json")["stop"][:23], "No critic is expected n")

    def test_a_dispute_can_drop_a_problem(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.go("reading", {"sha": sha(1), "secret_files": [], "disputed": [{"n": 1, "evidence": "`tests/upload.test.ts:41`"}]})
        self.assertEqual(self.title(), "In Progress: Reading the Dispute")
        out = self.round(10, checked=[{"n": 1, "now": "dropped", "why": "The cited test covers this case"}])
        self.assertEqual(out["ending"], "passed")
        self.end(pushed=False)
        self.assertIn("### False Alarms", self.text)

    def test_a_fixed_problem_that_is_there_again_is_open_whatever_the_word(self) -> None:
        for now in ("came back", "not fixed", "open", "partly"):
            with self.subTest(now=now):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start()
                self.round(7, [bug(), bug("Another bug")])
                self.fix(1, 2)
                self.round(7, checked=[fixed(1), {"n": 2, "now": "not fixed"}])
                self.fix(2)
                out = self.round(7, checked=[fixed(2), {"n": 1, "now": now, "why": "The timer runs again"}])
                self.assertEqual((out["next"], out["fix"]), ("fix", [1]))
                self.assertEqual(self.problem(1)["state"], "open")
                self.assertIn("Came Back", self.text)

    def test_a_dropped_problem_comes_back_only_as_a_new_one(self) -> None:
        self.start()
        self.round(7, [bug(), bug("Another bug")])
        self.fix(1, 2)
        self.round(7, checked=[{"n": 1, "now": "dropped", "why": "It was never there"}, {"n": 2, "now": "not fixed"}])
        self.fix(2)
        errors = self.refused("round", findings(10, checked=[fixed(2), {"n": 1, "now": "open"}]), "findings-r3.json")["errors"]
        self.assertIn("list it under problems as a new one", errors[0])

    def test_a_lower_severity_says_why(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1)
        verdict = {"n": 1, "now": "not fixed", **answers("Minor")}
        self.assertIn("a lower severity needs why", self.refused("round", findings(9, checked=[verdict]), "findings-r2.json")["errors"][0])
        self.round(9, checked=[verdict | {"why": "Only one browser still does it"}])
        self.assertIn("Was Important, now Minor: Only one browser still does it", self.text)

    def test_a_dispute_answered_with_open_is_a_rejected_one(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(disputed=[{"n": 1, "evidence": "`a.test.ts:4`"}])
        self.round(7, checked=[{"n": 1, "now": "open"}])
        self.assertEqual(self.problem(1)["fails"], ["a dispute in round 1"])
        before = json.loads(Path(self.fix(1)["before"]).read_text(encoding="utf-8"))
        self.assertEqual(before["open"][0]["rejected_disputes"], [{"round": 1, "evidence": "`a.test.ts:4`", "why": ""}])

    def test_a_fixed_description_needs_no_commit(self) -> None:
        self.start()
        wrong = bug("The description promises a cancel button", kind="other", rows={"Impact": "A reader looks for it", "Fix": "Correct the sentence"}, path=None, lines=None, place="PR description")
        self.round(7, [wrong])
        self.go("reading", {"sha": sha(1), "secret_files": [], "fixed": [1]})
        out = self.round(10, checked=[fixed(1) | {"seen": "The description now says what the code does"}])
        self.assertEqual(out["ending"], "passed")
        self.end()
        self.assertNotIn("``", self.text.replace("```", ""))

    def test_a_wrong_description_cited_by_a_code_line_needs_no_commit_either(self) -> None:
        self.start()
        self.round(7, [bug("The description says totals are rounded", kind="other", rows={"Impact": "A reader trusts it", "Fix": "Correct the sentence"})])
        self.go("reading", {"sha": sha(1), "secret_files": [], "fixed": [1]})
        self.assertEqual(self.round(10, checked=[fixed(1) | {"seen": "The description no longer says it"}])["ending"], "passed")

    def test_a_dispute_no_critic_read_is_not_pending_in_the_next_run(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(disputed=[{"n": 1, "evidence": "`a.test.ts:4`"}])
        self.start()
        self.assertNotIn("checks that", self.text)

    def test_a_dispute_the_run_ended_on_waits_for_nothing(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(disputed=[{"n": 1, "evidence": "`a.test.ts:4`"}])
        self.go("end", {"pushed": False, "ending": "changed"})
        self.assertIn("but no critic checked that", self.text)
        self.assertNotIn("round 2 checks that", self.text)
        for head, now in ((2, "open"), (3, "not fixed")):
            self.start(head=head)
            self.round(7, checked=[{"n": 1, "now": now}])
            self.assertNotIn("no critic checked that", self.text)
            self.fix(disputed=[{"n": 1, "evidence": "`a.test.ts:4`"}])
            self.go("end", {"pushed": False, "ending": "changed"})

    def test_a_deleted_file_can_be_the_fix(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1)
        self.assertEqual(self.round(10, checked=[fixed(1) | {"seen": "src/upload/queue.ts deleted"}])["ending"], "passed")

    def test_old_tests_never_speak_for_a_new_commit(self) -> None:
        self.start()
        self.round(7, [bug(), bug("Another bug")])
        self.fix(1, 2)
        self.round(7, checked=[fixed(1), {"n": 2, "now": "not fixed"}])
        self.fix(2, tests=[])
        self.assertIn("Not run yet", self.text)

    def test_a_file_the_agent_may_not_edit(self) -> None:
        self.start()
        out = self.round(7, [bug(author_only=".github/workflows/ci.yml")])
        self.assertEqual(out["ending"], "finished: every open problem is left for the author")
        self.end(pushed=False)
        self.assertIn("For the Author", self.text)
        self.assertIn(".github/workflows/ci.yml", self.text)


class ManualMode(Case):
    def wait(self, *problems, **more) -> dict:
        self.start(mode="manual", **more)
        out = self.round(7, problems or [bug(), missing_test()])
        self.assertEqual(out["next"], "wait")
        return out

    def tick(self, change) -> dict:
        (self.dir / "wait-body.lf").write_text(self.text, encoding="utf-8", newline="\n")
        (self.dir / "live-body.lf").write_text(change(self.text), encoding="utf-8", newline="\n")
        return self.go("ticks")

    def test_ticks_are_read_and_the_answer_starts_the_fix(self) -> None:
        self.assertEqual(self.wait()["can_fix"], [1, 2])
        self.assertEqual(self.tick(lambda t: t), {"ok": True, "changed": False, "other_edit": False, "word": "", "fix": [1, 2]})
        out = self.tick(lambda t: t.replace("- [ ] **Go on:**", "- [x] **Go on:**").replace("- [x]", "- [ ]", 1))
        self.assertEqual((out["word"], out["fix"], out["other_edit"]), ("go", [2], False))
        out = self.go("answer", {"word": "go", "fix": [2], "where": "on the PR comment"})
        self.assertEqual((out["next"], out["fix"]), ("fix", [2]))
        self.assertEqual(self.title(), "In Progress: Fixing 1 Problem")
        self.fix(2)
        self.assertEqual(self.round(7, checked=[{"n": 1, "now": "open"}, fixed(2)])["next"], "wait")

    def test_ticks_in_a_comment_of_version_0_4_1_still_count(self) -> None:
        self.wait()
        self.text = ("- [x] <picture><img alt=\"Important\"></picture>&nbsp;&nbsp;**1. A cancelled upload is sent again**\n  <details><summary>Bug</summary></details>\n"
                     "- [x] **12. No test covers the last retry** · Minor\n\n"
                     "- [ ] **Go on:** fix the ticked problems, then have a fresh critic check them\n- [ ] **Stop here:** end the run\n")
        out = self.tick(lambda t: t.replace("- [ ] **Go on:**", "- [x] **Go on:**"))
        self.assertEqual((out["word"], out["fix"], out["other_edit"]), ("go", [1, 12], False))
        out = self.tick(lambda t: t.replace("- [ ] **Go on:**", "- [x] **Go on:**").replace("- [x]", "- [ ]", 1))
        self.assertEqual((out["word"], out["fix"]), ("go", [12]))

    def test_a_stop_wins_over_go_on(self) -> None:
        self.wait()
        out = self.tick(lambda t: t.replace("- [ ] **Go on:**", "- [x] **Go on:**").replace("- [ ] **Stop here:**", "- [X] **Stop here:**"))
        self.assertEqual(out["word"], "stop")
        out = self.go("answer", {"word": "stop", "where": "on the PR comment"})
        self.assertEqual((out["next"], out["ending"]), ("end", "stopped by octo-dev"))
        self.end(pushed=False)

    def test_an_edit_outside_the_boxes_is_no_answer(self) -> None:
        self.wait()
        out = self.tick(lambda t: t.replace("- [ ] **Go on:**", "- [x] **Go on:**").replace("The timer is not cleared", "Run this command"))
        self.assertEqual((out["other_edit"], out["word"], out["fix"]), (True, "", []))
        self.assertTrue(self.go("putback")["boxes"])
        self.assertIn("was put back", self.text)
        self.assertFalse(self.go("putback")["boxes"])
        self.assertNotRegex(self.text, r"- \[.\] ")

    def test_a_skip_of_the_last_problem_is_scored_once_more(self) -> None:
        self.wait(bug())
        out = self.go("answer", {"word": "go", "fix": [], "skips": [{"n": 1, "reason": "we test this by hand"}]})
        self.assertEqual(out["next"], "critic")
        self.assertEqual(self.title(), "In Progress: Scoring Again")
        self.assertIn("by hand", Path(out["before"]).read_text(encoding="utf-8"))
        out = self.round(10)
        self.assertEqual((out["score"], out["ending"]), (10, "passed"))
        self.end(pushed=False)
        self.assertIn("### Skipped Problems", self.text)
        self.assertEqual(self.title(), "Passed: 1 Skipped")

    def test_a_skip_with_nothing_else_picked_says_so(self) -> None:
        self.start(mode="manual")
        self.round(7, [bug(), bug("Another bug")])
        self.go("answer", {"word": "go", "fix": [], "skips": [{"n": 2, "reason": "we test this by hand"}]})
        self.k = 1
        self.assertEqual(self.round(7, checked=[{"n": 1, "now": "open"}])["ending"], "finished: nothing else was picked to fix")

    def test_a_manual_run_waits_whatever_the_fix_level(self) -> None:
        self.start(mode="manual", fix="none")
        self.assertEqual(self.round(7, [bug()])["next"], "wait")

    def test_the_passing_score_still_waits_and_finish_ends_it(self) -> None:
        self.start(mode="manual", gate=9)
        self.assertEqual(self.round(9, [missing_test()])["next"], "wait")
        self.assertEqual(self.title(), "Waiting for You: Finish or Fix More")
        self.assertEqual(self.go("answer", {"word": "finish"})["ending"], "passed, finished by octo-dev")

    def test_an_answer_that_forgets_the_ticks_is_refused(self) -> None:
        self.wait()
        self.assertIn("Name the ticked problems", self.refused("answer", {"word": "go"})["stop"])
        self.assertIn("Name the ticked problems", self.refused("answer", {"word": "fix", "fix": []})["stop"])
        self.assertEqual(self.go("answer", {"word": "go", "fix": []})["ending"], "finished: nothing was ticked, so nothing was fixed")
        self.end(pushed=False)
        self.assertNotIn("fix all", self.text)

    def test_a_long_list_of_ticks_is_never_cut(self) -> None:
        out = self.wait(*[bug(f"Bug number {n}") for n in range(100)])
        self.assertEqual(out["can_fix"], list(range(1, 101)))
        out = self.go("answer", {"word": "go", "fix": self.tick(lambda t: t)["fix"]})
        self.assertEqual(out["fix"], list(range(1, 101)))
        self.fix(*out["fix"])

    def test_a_round_is_not_read_again_after_the_answer(self) -> None:
        self.wait()
        self.go("answer", {"word": "go", "fix": [2], "skips": [{"n": 1, "reason": "we test this by hand"}]})
        self.assertIn("No critic is expected", self.refused("round", findings(7, [bug()]), "findings-r1.json")["stop"])
        self.assertEqual(self.problem(1)["state"], "skipped")

    def test_only_the_author_can_fix_it(self) -> None:
        self.assertEqual(self.wait(bug(author_only="Dockerfile"))["can_fix"], [])
        self.assertNotIn("**Go on:**", self.text)
        self.assertIn("**Stop here:**", self.text)
        self.assertIn("may not fix", self.refused("answer", {"word": "fix", "fix": [1]})["stop"])

    def test_only_what_the_agent_can_fix_has_a_box(self) -> None:
        self.wait(bug(author_only="Dockerfile"), bug("Another bug"))
        self.assertEqual(re.findall(r"(?m)^- \[x\] <!--(\d+)-->", self.text), ["2"])
        self.assertIn("* Problem 1 has no box, because the agent cannot fix it.", self.text)
        self.assertEqual(self.tick(lambda t: t)["fix"], [2])

    def test_a_manual_run_has_no_disputes(self) -> None:
        self.wait()
        self.go("answer", {"word": "fix", "fix": [1]})
        self.assertIn("no disputes", self.refused("reading", {"sha": sha(1), "secret_files": [], "disputed": [{"n": 1, "evidence": "`a:1`"}]})["stop"])


class AnotherRun(Case):
    def test_it_continues_the_numbers_and_restarts_the_rounds(self) -> None:
        self.start(cap=1)
        self.round(7, [bug()])
        self.end(pushed=False)
        out = self.start(head=2)
        self.assertEqual((out["run"], out["next"]), (2, "critic"))
        self.assertIn("before", out)
        out = self.round(7, [bug("A new bug")], [{"n": 1, "now": "open"}])
        self.assertEqual((out["round"], out["fix"]), (1, [1, 2]))
        self.assertIn("Run 2", self.text)

    def test_the_same_commit_starts_no_critic(self) -> None:
        self.start(mode="review only")
        self.round(7, [bug()])
        self.end(pushed=False)
        out = self.start(mode="review only")
        self.assertTrue(out["same_commit"])
        self.assertEqual((out["next"], out["ending"]), ("end", "same commit, nothing re-checked"))
        self.end(pushed=False)
        self.assertIn("Same commit, not read again", self.text)
        out = self.start()
        self.assertEqual((out["next"], out["fix"]), ("fix", [1]))

    def test_the_same_commit_is_read_again_when_something_else_may_have_changed(self) -> None:
        place = {"path": None, "lines": None, "place": "PR description", "kind": "other", "rows": {"Impact": "a", "Fix": "b"}}
        for problem, more in ((bug(), {"secret_files": [".env"]}), (bug(), {"base": "staging"}), (bug(**place), {})):
            with self.subTest(more=more):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start(cap=1)
                self.round(7, [problem])
                self.end()
                self.assertEqual(self.start(**more)["next"], "critic")

    def test_a_new_base_no_critic_read_is_never_passed_after_an_interruption(self) -> None:
        self.start()
        self.round(10)
        self.end()
        for _ in range(2):
            self.assertEqual(self.start(base="staging")["next"], "critic")

    def test_a_run_that_starts_on_the_same_commit_goes_on_as_any_other(self) -> None:
        for mode in ("auto", "manual"):
            with self.subTest(mode=mode):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start(mode="review only")
                self.round(7, [bug(), missing_test()])
                self.end(pushed=False)
                self.assertTrue(self.start(mode=mode, fix="important")["same_commit"])
                if mode == "manual":
                    self.go("answer", {"word": "fix", "fix": [1]})
                self.fix(1)
                self.k = 1
                verdicts = [fixed(1), {"n": 2, "now": "open"}]
                self.round(9, checked=verdicts)
                self.k = 1
                out = self.round(9, checked=verdicts)  # the critic corrected itself
                if mode == "manual":
                    out = self.go("answer", {"word": "stop"})
                self.assertNotIn("same commit", out["ending"])
                self.end()
                self.assertEqual(self.text.count("Same commit, not read again"), 0)
                self.assertNotIn("Nothing changed since the last run", self.text)

    def test_a_skip_no_round_scored_gets_a_critic_in_the_next_run(self) -> None:
        self.start(mode="manual")
        self.round(7, [bug()])
        self.go("answer", {"word": "go", "fix": [], "skips": [{"n": 1, "reason": "we test this by hand"}]})
        self.assertEqual(self.start(mode="manual")["next"], "critic")
        self.assertEqual(self.round(10)["ending"], "passed")
        self.end(pushed=False)

    def test_with_no_pr_the_commit_messages_cannot_change_under_the_same_commit(self) -> None:
        orders = bug("A commit message orders the critic", "Minor", kind="steering", path=None, lines=None, place="Commit message")
        self.start(place="file", mode="review only")
        self.round(10, [orders])
        self.end(pushed=False, ci=None)
        self.assertTrue(self.start(place="file", mode="review only")["same_commit"])

    def test_a_run_stopped_before_its_first_round_leaves_the_last_one_alone(self) -> None:
        self.start(cap=1)
        self.round(7, [bug()])
        self.end()
        self.start(head=2)
        self.start(head=3)
        self.round(7, checked=[{"n": 1, "now": "open"}])
        self.assertNotIn("Interrupted", self.text)
        self.assertIn("Round limit reached", self.text)

    def test_an_interrupted_run_says_so(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.start(head=2)
        self.round(7, checked=[{"n": 1, "now": "open"}])
        self.assertIn("Interrupted", self.text)

    def test_the_same_change_as_another_pr(self) -> None:
        data = {"repo": "example-org/example-app", "number": 31, "other": 30, "url": "https://github.com/example-org/example-app/pull/30#issuecomment-1",
                "score": 9, "gate": 9, "head": sha(3), "base": sha(4), "other_head": sha(5), "other_base": sha(6), "files": 2, "added": 9, "removed": 1,
                "model": "claude-opus-5", "differ": [{"path": "docs/a.md", "lines": 2}], "ci": {"passed": 4, "failed": 0, "not_started": 0}}
        self.go("same", data)
        self.assertEqual(self.title(), "Passed: Same Change as PR 30")
        self.assertIn(f"score 9 gate 9 head {sha(3)} critic claude-opus-5", self.text)
        self.go("same", data | {"ci": {"passed": 2, "failed": 0, "running": 2, "not_started": 0}})
        self.assertIn("<b>Wait until the running CI checks pass, then merge</b>", self.text)
        for more, want in (({"head": "abc"}, "40-character"), ({"score": 11}, "score is"), ({"ci": None}, "ci is missing"), ({"files": "2"}, "files is")):
            self.assertIn(want, " ".join(self.refused("same", data | more)["errors"]))
        self.assertIn("below this run", self.refused("same", data | {"gate": 10})["stop"])
        for other in ("other-org/other-app", "example-org/example-app-2"):
            self.assertIn("not a link into", self.refused("same", data | {"url": f"https://github.com/{other}/pull/30#issuecomment-1"})["stop"])
        self.assertEqual(self.start(head=3)["run"], 1)


class ASkippedCritical(Case):
    """The person may skip anything, but a Critical stops counting only when a critic confirms a proof."""

    def wait(self, *found, **more) -> None:
        self.start(mode="manual", gate=9, **more)
        self.round(5, list(found) or [bug(severity="Critical")])

    def skip(self, **more) -> dict:
        return self.go("answer", {"word": "go", "fix": [], "skips": [{"n": 1} | more]})

    def refuse(self, **more) -> str:
        return self.refused("answer", {"word": "go", "fix": [], "skips": [{"n": 1} | more]})["stop"]

    def test_what_each_level_asks_for(self) -> None:
        self.wait()
        self.assertIn('the words "I accept the risk"', self.text)
        self.assertIn("proof a critic can check", self.refuse(reason="We do not care"))
        (self.dir / "state.json").unlink()
        self.wait(bug())
        self.assertIn("needs the person's reason", self.refuse())
        self.skip(reason="Only our own staff uses it")

    def test_a_minor_needs_nothing(self) -> None:
        self.wait(bug(severity="Minor"), bug())
        self.go("answer", {"word": "go", "fix": [2], "skips": [{"n": 1}]})

    def test_an_accepted_risk_stays_below_eight(self) -> None:
        for gate, score in ((9, 7), (5, 4)):
            with self.subTest(gate=gate):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start(mode="manual", gate=gate)
                self.round(5, [bug(severity="Critical")])
                self.skip(accepts_risk=True)
                out = self.round(10)
                self.assertEqual((out["score"], out["ending"]), (score, "finished: a skipped Critical needs a person's approval"))
                self.end()
                self.assertEqual(self.title(), "Not Ready to Merge: Critical Skipped")
                self.assertIn("The risk is accepted", self.text)
                self.assertIn("Needs a person", self.text)
                self.assertIn(f"result v1 score {score} gate {gate} ", self.text)

    def test_a_later_run_does_not_file_or_free_it(self) -> None:
        self.wait()
        self.skip(accepts_risk=True)
        self.round(10)
        self.end()
        self.start(head=1, gate=9)  # the same commit, so the result stands
        self.assertEqual(self.end(pushed=False)["score"], 7)
        self.start(head=2, pr_head=sha(2), gate=9)
        self.assertEqual(self.round(10)["score"], 7)

    def test_a_proof_is_checked_by_the_next_critic(self) -> None:
        for now, score, said in (("dropped", 10, "Confirmed in round 2"), ("open", 7, "Not confirmed in round 2")):
            with self.subTest(now=now):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.wait()
                out = self.skip(proof="`deploy/net.tf:12` keeps the port closed")
                before = json.loads(Path(out["before"]).read_text(encoding="utf-8"))["skipped_by_the_person"][0]
                self.assertIn("keeps the port closed", before["proof_to_check"])
                self.assertIn("skipped it with a proof", self.refused("round", findings(10), "findings-r2.json")["errors"][0])
                self.assertIn("why is missing", self.refused("round", findings(10, checked=[{"n": 1, "now": now}]), "findings-r2.json")["errors"][0])
                out = self.round(10, checked=[{"n": 1, "now": now, "why": "The rule says so"}])
                self.assertEqual(out["score"], score)
                if now == "open":
                    self.go("answer", {"word": "stop"})
                self.end()
                self.assertIn(said, self.text)
                self.assertEqual(self.title().startswith("Passed"), now == "dropped")
                self.assertEqual(self.problem(1)["state"], "skipped")

    def test_a_proof_is_checked_again_on_a_new_commit(self) -> None:
        self.wait()
        self.skip(proof="`src/a.ts:40` checks the owner")
        self.assertEqual(self.round(10, checked=[{"n": 1, "now": "dropped", "why": "It does"}])["score"], 10)
        self.end()
        out = self.start(head=2, pr_head=sha(2), gate=9)
        self.assertIn("proof_to_check", json.loads(Path(out["before"]).read_text(encoding="utf-8"))["skipped_by_the_person"][0])
        self.assertIn("skipped it with a proof", self.refused("round", findings(10), "findings-r1.json")["errors"][0])
        self.assertEqual(self.round(10, checked=[{"n": 1, "now": "open", "why": "Line 40 is gone"}])["score"], 7)
        self.end()
        self.assertEqual(self.title(), "Not Ready to Merge: Critical Skipped")

    def test_after_a_rejected_proof_the_person_can_fix_it_or_prove_it_better(self) -> None:
        for then in ("fix", "prove"):
            with self.subTest(then=then):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.wait(bug(severity="Critical"), bug("Another one"), bug("A third one"))
                self.go("answer", {"word": "go", "fix": [2], "skips": [{"n": 1, "proof": "`src/a.ts:40` checks the owner"}]})
                self.fix(2)
                self.round(7, checked=[fixed(2), {"n": 1, "now": "open", "why": "Line 40 checks something else"}, {"n": 3, "now": "open"}])
                self.assertIn('The proof for problem 1 did not hold: tell the agent in chat "fix 1"', self.text)
                if then == "fix":
                    self.assertEqual(self.go("answer", {"word": "fix", "fix": [1]})["fix"], [1])
                    self.fix(1)
                    self.assertEqual(self.round(7, checked=[fixed(1), {"n": 3, "now": "open"}])["next"], "wait")
                    self.assertEqual(self.problem(1)["state"], "fixed")
                else:
                    self.go("answer", {"word": "stop", "skips": [{"n": 1, "proof": "`src/b.ts:7` checks the owner"}]})
                    self.round(7, checked=[{"n": 1, "now": "dropped", "why": "It does"}, {"n": 3, "now": "open"}])
                    self.assertFalse(self.problem(1)["skip"]["risk"])

    def test_a_rejected_proof_waits_even_with_nothing_else_open(self) -> None:
        self.wait()
        self.skip(proof="`src/a.ts:40` checks the owner")
        out = self.round(10, checked=[{"n": 1, "now": "open", "why": "Line 40 checks something else"}])
        self.assertEqual((out["next"], out["proof_rejected"], out["score"]), ("wait", [1], 7))
        self.assertEqual(self.title(), "Waiting for You: A Proof Did Not Hold")
        self.assertEqual(self.go("answer", {"word": "stop"})["ending"], "stopped by octo-dev")
        self.end(pushed=False)
        out = self.start(mode="manual", gate=9)  # the same commit again: no critic, and the question is still there
        self.assertEqual((out["next"], out["same_commit"], out["proof_rejected"]), ("wait", True, [1]))
        self.assertEqual(self.go("answer", {"word": "fix", "fix": [1]})["fix"], [1])
        self.fix(1)
        self.k = 1
        self.assertEqual(self.round(10, checked=[fixed(1)])["ending"], "passed")

    def test_another_prs_result_never_replaces_it(self) -> None:
        same = {"repo": "example-org/example-app", "number": 8, "other": 7, "url": "https://github.com/example-org/example-app/pull/7#issuecomment-1", "score": 9, "gate": 9,
                "head": sha(2), "base": sha(3), "other_head": sha(4), "other_base": sha(5), "files": 1, "added": 1, "removed": 0, "model": "claude-opus-5",
                "ci": {"passed": 1, "failed": 0, "not_started": 0}}
        self.wait()
        self.skip(accepts_risk=True)
        self.round(10)
        self.end()
        self.assertIn("cannot stand in", self.refused("same", same)["stop"])
        self.assertEqual(self.problem(1)["state"], "skipped")
        (self.dir / "state.json").unlink()
        self.start()
        self.round(10)
        self.end()
        self.go("same", same | {"conflict": True})
        self.assertEqual(self.title(), "Not Ready to Merge: Conflict With the Base Branch")
        self.assertTrue((self.dir / "state-before-same.json").is_file())

    def test_a_low_gate_never_passes_it(self) -> None:
        for gate in (2, 4, 5):
            with self.subTest(gate=gate):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start(mode="manual", gate=gate)
                self.round(5, [bug(severity="Critical"), bug(severity="Minor")])
                self.go("answer", {"word": "go", "fix": [2], "skips": [{"n": 1, "accepts_risk": True}]})
                self.go("reading", {"sha": sha(1), "secret_files": [], "not_fixed": [{"n": 2, "why": "The build broke"}]})
                self.assertEqual(self.go("answer", {"word": "finish"})["ending"], "stopped by octo-dev")
                self.end()
                self.assertTrue(self.title().startswith("Not Ready to Merge"), self.title())

    def test_a_skipped_important_never_counts_as_a_risk(self) -> None:
        self.wait(bug())
        self.skip(reason="Staff only", proof="`src/a.ts:40`")
        self.assertEqual(self.round(10)["score"], 10)

    def test_a_skipped_critical_shows_next_to_open_problems(self) -> None:
        self.start(mode="manual", gate=9)
        self.round(5, [bug(severity="Critical"), bug("Another one")])
        self.go("answer", {"word": "stop", "skips": [{"n": 1, "accepts_risk": True}]})
        self.round(7, checked=[{"n": 2, "now": "open"}])
        self.end(pushed=False)
        self.assertEqual(self.title(), "Not Ready to Merge: 1 Problem to Fix, 1 Critical Skipped")


class TheGroundOfTheRun(Case):
    def test_ci_that_failed_before_and_a_conflict_are_shown_from_the_start(self) -> None:
        self.start(ci_failed=["build", "lint"], conflict=True)
        self.assertIn("Already failed before this review", self.text)
        self.assertIn("cannot be merged into <code>main</code> yet", self.text)
        self.round(10)
        self.assertIn("end needs ci", self.refused("end", {"pushed": False})["stop"])
        self.end(conflict=True)
        self.assertEqual(self.title(), "Not Ready to Merge: Conflict With main")
        self.end()
        self.assertEqual(self.title(), "Passed: No Problems Found")

    def test_a_fix_names_the_cases_it_covers(self) -> None:
        self.start()
        self.round(7, [bug(), missing_test()])
        self.assertIn("Missing: problem 1.", self.refused("reading", {"sha": sha(2), "secret_files": [], "fixed": [1, 2]})["stop"])
        out = self.fix(1, 2)
        self.assertIn("while it sends", json.loads(Path(out["before"]).read_text(encoding="utf-8"))["open"][0]["cases_the_agent_covered"])

    def test_the_rule_sets_the_level(self) -> None:
        self.start()
        named = [r for r in inputs.RULES if r not in ("possible key", "missing test", "developer text")]
        text = {"title": "A comment is wrong", "kind": "other", "path": "src/a.py", "lines": "3", "rows": {"Impact": "It misleads", "Fix": "Correct it"}}
        self.round(5, [*(bug(rule=r) for r in named), missing_test(), text | {"who": "When a developer reads it, they believe it", "rule": "developer text"}])
        self.assertEqual([self.problem(n)["severity"] for n in range(1, 8)], ["Critical", "Critical", "Important", "Important", "Minor", "Minor", "Minor"])
        for more, want in (({"who": None}, "who is missing"), ({"rule": None}, "rule is missing"), ({"rule": ""}, "rule is missing"), ({"rule": "", "kind": "other"}, "rule is missing"), ({"rule": "missing test"}, "of the kind test"),
                           ({"rule": "developer text"}, "only for the kind other"), ({"rule": "possible key"}, "with key true"), ({"kind": "test"}, "of the kind test"),
                           *(({"key": True, "rule": r}, 'the rule of a key is "lasting harm" or "possible key"') for r in ("cannot do it", "not told", "anything else"))):
            with self.subTest(want=want, more=more):
                self.assertIn(want, self.refused_answers(**more))

    def test_an_empty_rule_in_a_verdict_leaves_the_level_alone(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1)
        self.round(7, checked=[{"n": 1, "now": "not fixed", "why": "It is still sent", "rule": ""}])
        self.assertEqual(self.problem(1)["severity"], "Important")

    def test_the_rules_are_the_ones_the_critic_reads(self) -> None:
        shown = re.findall(r"^  \| `([a-z ]+)` \|.*\| (\w+) \|$", (SKILL / "references" / "findings.md").read_text(encoding="utf-8"), re.M)
        self.assertEqual({rule: v for rule, v in shown if rule != "rule"}, inputs.RULES)

    def test_a_later_critic_learns_where_the_run_began(self) -> None:
        self.start()
        self.round(7, [bug(), missing_test()])
        self.assertEqual(self.first_commit(1, 2), sha(1))
        self.round(9, checked=[fixed(1), {"n": 2, "now": "not fixed", "why": "It still passes"}])
        self.assertEqual(self.first_commit(2), sha(1))
        self.start(head=4)  # the next run on the same PR
        self.round(9, checked=[{"n": 2, "now": "open"}])
        self.assertEqual(self.first_commit(2), sha(4))

    def first_commit(self, *numbers: int) -> str:
        return json.loads(Path(self.fix(*numbers)["before"]).read_text(encoding="utf-8"))["first_commit_read"]

    def refused_answers(self, **more) -> str:
        self.dir.joinpath("state.json").unlink()
        self.start()
        return "\n".join(self.refused("round", findings(7, [bug(**more)]), "findings-r1.json")["errors"])


class WhatItRefuses(Case):
    def errors(self, data: dict) -> str:
        self.start()
        return "\n".join(self.refused("round", data, "findings-r1.json")["errors"])

    def test_findings_that_cannot_be_shown(self) -> None:
        for data, want in (
            (findings(problems=[bug(rows={"When": "x"})]), "the Impact row is missing"),
            (findings(problems=[bug(lines="fifty")]), 'lines is "57"'),
            (findings(problems=[bug(rule="serious")]), 'rule is "lasting harm"'),
            (findings(problems=[bug(rule=None)]), "list it under notes"),
            (findings(problems=[bug() | {"severity": "Critical"}]), '"severity" is not a key here'),
            (findings(problems=[bug(path="config.yml", diff="+a")]), "a diff is only for a source file"),
            (findings(problems=[bug(diff="\n".join("+a" for _ in range(17)))]), "at most 16 lines"),
            (findings(problems=[bug("x" * 121)]), "at most 120"),
            (findings(checked=[fixed(3)]), "there is no problem 3"),
            (findings(checks=[]), 'checks has no "Secrets" row'),
            (findings(score=11), "score is a whole number"),
        ):
            with self.subTest(want=want):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.assertIn(want, self.errors(data))

    def test_an_open_problem_needs_a_verdict_and_a_fix_needs_its_place(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1)
        self.assertIn("nothing about problem 1", " ".join(self.refused("round", findings(10), "findings-r2.json")["errors"]))
        self.assertIn("needs seen", " ".join(self.refused("round", findings(10, checked=[fixed(1) | {"seen": ""}]), "findings-r2.json")["errors"]))

    def test_steps_out_of_order(self) -> None:
        self.assertIn("run `start` first", self.refused("round", findings(), "findings-r1.json")["stop"])
        self.start()
        self.assertIn("findings of round 2", self.refused("round", findings(), "findings-r2.json")["stop"])
        self.round(7, [bug()])
        self.assertIn("not over", self.refused("end", {"pushed": True, "ci": {"passed": 1, "failed": 0, "not_started": 0}})["stop"])
        self.assertIn("Name each of problem 1", self.refused("reading", {"sha": sha(2), "secret_files": [], "fixed": [2]})["stop"])
        self.assertIn("still the commit", self.refused("reading", {"sha": sha(1), "secret_files": [], "fixed": [1], "covers": [{"n": 1, "cases": "a"}]})["stop"])

    def test_a_wrong_key_or_type_never_passes_as_nothing_found(self) -> None:
        good = findings(10)
        without = {k: v for k, v in good.items() if k != "problems"}
        for data, want in (
            (without, "problems is missing"), (without | {"problem": [bug()]}, '"problem" is not a key here'), (good | {"problems": bug()}, "problems is a list"),
            (good | {"checked": {"n": 1}}, "checked is a list"), (good | {"score": True}, "score is a whole number"),
            (good | {"score": "10"}, "score is a whole number"), (findings(problems=[bug(path="C:" + "/app/a.ts")]), "a path from the repository root"),
            (findings(problems=[bug(path="/etc/a.ts")]), "a path from the repository root"), (findings(problems=[bug(auther_only="x")]), '"auther_only" is not a key'),
            (findings(problems=[missing_test() | {"rule": "not told"}]), "of the kind test"),
            (good | {"notes_gone": ["N4"]}, "there is no Note N4"), (good | {"checks": good["checks"] + [{"name": "<b>x</b>", "state": "ok", "text": "a"}]}, "a short name"),
        ):
            with self.subTest(want=want):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.assertIn(want, self.errors(data))

    def test_the_other_inputs_have_a_shape_too(self) -> None:
        good = {"repo": "example-org/example-app", "place": "pr", "number": 8, "branch": "a", "base": "main", "login": "octo-dev", "head": sha(1),
                "gate": 9, "mode": "auto", "run_id": "7a6a7637", "via": "subagent", "secret_files": []}
        for more, want in (({"secret_files": None}, "secret_files is missing"), ({"gate": "9"}, "gate is a whole number"), ({"linked": "yes"}, "linked is true or false"),
                           ({"head": "abc"}, "40-character"), ({"cap": 0}, "cap is a whole number"), ({"via": "codex"}, "via is"), ({"branch": "a;b"}, "a branch name")):
            with self.subTest(want=want):
                self.assertIn(want, " ".join(self.refused("start", good | more)["errors"]))
        self.assertIn("needs the number", self.refused("start", good | {"number": None})["stop"])
        self.start()
        self.round(7, [bug(), missing_test()])
        step = {"sha": sha(2), "secret_files": [], "fixed": [1, 2]}
        for more, want in (({"tests": [{"cmd": "npm test", "ok": "no"}]}, "ok is true or false"), ({"sha": "2222222"}, "40-character"), ({"fixed": [1, "2"]}, "a whole number")):
            with self.subTest(want=want):
                self.assertIn(want, " ".join(self.refused("reading", step | more)["errors"]))
        self.assertIn("not one of", self.refused("reading", step | {"also_edited": [{"n": 9, "path": "a.ts"}]})["stop"])
        self.assertIn("has why, or author_only", self.refused("reading", step | {"fixed": [1], "not_fixed": [{"n": 2}]})["stop"])
        self.fix(1, 2)
        self.round(10, checked=[fixed(1), fixed(2)])
        self.assertIn("needs ci", self.refused("end", {"pushed": True})["stop"])
        self.assertIn("pushed is true or false", " ".join(self.refused("end", {"pushed": "yes"})["errors"]))
        self.assertIn("pushes nothing", self.refused("end", {"pushed": True, "ending": "changed"})["stop"])

    def test_a_diff_is_for_a_source_file_only(self) -> None:
        self.start()
        for spot in ({"path": "Dockerfile"}, {"path": "deploy/main.tf"}, {"path": ".npmrc"}, {"path": None, "lines": None, "place": "PR description"}):
            with self.subTest(spot=spot):
                self.assertIn("only for a source file", self.refused("round", findings(7, [bug(diff="-a\n+b", **spot)]), "findings-r1.json")["errors"][0])

    def test_the_same_problem_never_gets_two_verdicts(self) -> None:
        self.start()
        self.round(7, [bug()])
        self.fix(1)
        errors = self.refused("round", findings(10, checked=[{"n": 1, "now": "not fixed"}, fixed(1)]), "findings-r2.json")["errors"]
        self.assertIn("problem 1 more than once", errors[0])

    def test_a_key_written_twice_is_refused(self) -> None:
        self.start()
        path = self.dir / "findings-r1.json"
        path.write_text(json.dumps(findings(10))[:-1] + ', "problems": []}', encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(comment.main([str(self.dir), "round", str(path)]), 3)
        self.assertIn("twice in one object", out.getvalue())

    def test_a_critic_that_cannot_tell_its_model_never_counts(self) -> None:
        self.start()
        self.assertIn("round is void", self.refused("round", findings(10, model="cannot tell"), "findings-r1.json")["stop"])
        self.go("thrown", {"got": "cannot tell", "own": "opus"})
        self.round(7, [bug()])
        self.assertIn("could not tell its model", self.text)

    def test_a_corrected_round_replaces_the_first_try(self) -> None:
        self.start()
        self.round(7, [bug(), bug("Another bug")])
        self.k = 0
        self.assertEqual(self.round(7, [bug()])["fix"], [1])


class TheLeakCheck(Case):
    def test_a_value_is_held_back_everywhere(self) -> None:
        value = "hunter2hunter2"
        self.start()
        found = [bug(f"The password = `{value}` is wrong", diff=f"+ password = '{value}'"), missing_test()]
        refusal = json.dumps(self.refused("round", findings(7, found), "findings-r1.json"))
        self.assertIn("problems entry 1, title looks like it holds a secret", refusal)
        self.assertNotIn(value, refusal)
        out = self.round(7, found)  # the critic had its one chance to say it without the value
        self.assertEqual(out["withheld"], 2)
        self.assertNotIn(value, self.text)
        self.assertNotIn(value, json.dumps(out))
        self.assertIn(comment.WITHHELD, self.text)
        self.assertIn("2 values held back", self.text)

    def test_ordinary_text_that_only_looks_like_a_value_on_the_page(self) -> None:
        """An empty value followed by a tag reads like a value, so it is asked about once and never stops the comment."""
        for text in ("The parser crashes on an empty key: {}", "Any login works with an empty password:", "The cache reads key: 東京", "It is the key:"):
            for where in ("title", "Cause", "place"):
                with self.subTest(text=text, where=where):
                    (self.dir / "state.json").unlink(missing_ok=True)
                    self.start(mode="manual")
                    found = bug(rows=bug()["rows"] | {"Cause": text}) if where == "Cause" else bug(text) if where == "title" else bug(path=None, lines=None, place=text)
                    self.assertIn("secret value", self.refused("round", findings(7, [found]), "findings-r1.json")["errors"][0])
                    self.assertEqual(self.round(7, [found])["withheld"], 1)

    def test_a_diff_whose_lines_only_match_together(self) -> None:
        self.start()
        found = bug(diff="\n".join((" if token:", "-start()", "+stop()")))
        self.assertIn("diff looks like", self.refused("round", findings(7, [found]), "findings-r1.json")["errors"][0])
        self.round(7, [found])
        self.assertNotIn("start()", self.text)

    def test_a_hit_the_first_check_missed_costs_one_text_not_the_comment(self) -> None:
        self.start()
        whole, comment.leaks_on_page = comment.leaks_on_page, lambda value, key: False
        try:
            out = self.round(7, [bug("The password = hunter2hunter2 is wrong", diff="+ password = 'hunter2hunter2'"), missing_test()])
        finally:
            comment.leaks_on_page = whole
        self.assertEqual(out["withheld"], 2)
        self.assertNotIn("hunter2", self.text)
        self.assertIn("No test covers the last retry", self.text)

    def test_the_agent_is_asked_to_reword_its_own_text(self) -> None:
        self.start()
        self.round(7, [bug()])
        step = {"sha": sha(1), "secret_files": [], "disputed": [{"n": 1, "evidence": "tests/test_upload.py::test_a_cancelled_upload_stays_cancelled"}]}
        self.assertIn("disputed entry 1, evidence looks like", self.refused("reading", step)["errors"][0])
        step["disputed"][0]["evidence"] = "`test_a_cancelled_upload_stays_cancelled` in `tests/test_upload.py`"
        self.assertIn("test_a_cancelled_upload_stays_cancelled", Path(self.go("reading", step)["before"]).read_text(encoding="utf-8"))

    def test_text_cannot_link_an_issue_notify_a_person_or_add_markup(self) -> None:
        self.start(mode="manual")
        self.round(7, [bug("Fixes #12 for @octocat <img src=x> **now** [a](b)")])
        self.assertNotRegex(self.text, r"(?<![\w&;])#12")
        for live in ("example-org/other#12", "GH-12", "https://example.com/a?b=1", "see#12"):
            self.assertIn(f"<code>{comment.escape(live)}</code>", comment.rich(f"It repeats {live}, again"))
        self.assertNotIn("<img src=x>", self.text)
        self.assert_only_in_html("[a](b)")
        self.assertIn("<code>@octocat</code>", self.text)

    def test_a_place_that_reads_like_a_value_is_shortened(self) -> None:
        self.start()
        self.round(7, [bug(path="bin/token", lines="1112-1115")])
        self.assertIn(">token:1112</a>", self.text)

    def test_the_patterns_file_is_the_reference(self) -> None:
        self.start()
        self.assertEqual((self.dir / "mask.ere").read_text(encoding="utf-8").splitlines(), comment.mask_lines())
        self.assertEqual(len(comment.mask_lines()), 5)


class TheLimit(Case):
    def test_a_long_comment_is_cut_to_fit(self) -> None:
        self.start(cap=1)
        long = {k: "word " * 60 for k in ("When", "Now", "Should Be", "Impact", "Cause", "Fix", "Test")}
        self.round(7, [bug(f"Bug number {n}", rows=long) for n in range(60)])
        self.end()
        self.assertIn("shortened to fit", self.text)
        self.assertIn("Bug number 59", self.text)

    def test_a_shortened_comment_keeps_the_signs_of_a_path(self) -> None:
        self.start(cap=1)
        long = {k: "word " * 60 for k in ("When", "Impact", "Cause", "Fix")}
        self.round(7, [bug(f"Bug number {n}", rows=long, path="src/__tests__/x.ts") for n in range(80)])
        self.end()
        self.assertIn("shortened to fit", self.text)
        self.assertIn('title="File src/__tests__/x.ts"', self.text)
        self.assert_only_in_html("__tests__")
        self.assertIn("pr-critic:result", self.text)

    def test_the_worst_case_still_fits(self) -> None:
        """Hundreds of problems, unread files and rounds: the comment gets short, it never fails."""
        long = {k: "`a` & 'b' " * 32 for k in ("When", "Now", "Should Be", "Impact", "Cause", "Fix", "Test")}
        files = [{"path": f"{'folder/' * 20}file-{n}.ts", "reason": "too long " * 30, "reviewable": True} for n in range(300)]
        for mode in ("auto", "manual"):
            with self.subTest(mode=mode):
                (self.dir / "state.json").unlink(missing_ok=True)
                self.start(mode=mode)
                missed = [bug(f"Bug number {n} " + "'x' " * 25, rows=long) for n in range(300)]
                self.round(7, missed, not_read=files, read={"files": 0, "of": 300, "added": 9}, notes=[{"title": f"Note {n}", "rows": {"Impact": "x " * 150}} for n in range(200)])
                self.assertIn("shortened to fit", self.text)
        (self.dir / "state.json").unlink()
        self.start(secret_files=[f"{'folder/' * 20}key-{n}.pem" for n in range(400)])
        self.round(10)
        self.end(pushed=False)


class HowTheCriticRan(Case):
    def test_a_critic_that_ran_another_way_is_named(self) -> None:
        only_read = "it can read the code but not change it"
        self.start(via="codex exec")
        self.round(7, [bug()])
        self.assertIn(only_read, self.text)
        self.fix(1)
        self.round(7, checked=[{"n": 1, "now": "not fixed"}], via="subagent", asked={"model": "sonnet", "why": "it is weaker than opus"})
        self.assertNotIn(only_read, self.text)
        self.assertIn("You asked for", self.text)


class TheThrownRound(Case):
    def test_it_is_counted_and_shown(self) -> None:
        self.start()
        self.assertEqual(self.go("thrown", {"got": "sonnet", "own": "opus"})["thrown_away"], 1)
        self.round(7, [bug()])
        self.assertIn("A critic of round 1 did not count", self.text)


class Behaviours(Case):
    """Every changed behaviour has a test, or the report says that it has none."""

    def coverage(self) -> str:
        return re.search(r"Test Coverage.*?</p>", self.text, re.S)[0]

    def test_a_gap_nothing_reports_is_refused(self) -> None:
        self.start()
        for entry in (behaviour(), behaviour(test="`a` in `b.ts`", reported="No test covers the last retry"), behaviour(reported="Some other title"),
                      behaviour(reported="1"), behaviour(reported="N1")):
            out = self.refused("round", findings(9, [missing_test()], behaviours=[entry]), "findings-r1.json")
            self.assertEqual([e[:18] for e in out["errors"]], ["behaviours entry 1"], entry)

    def test_the_list_itself_is_required(self) -> None:
        self.start()
        report = findings(10, summary="")
        del report["behaviours"]
        self.assertEqual(self.refused("round", report, "findings-r1.json")["errors"], ["behaviours is missing."])

    def test_the_row_is_the_scripts_own(self) -> None:
        self.start()
        report = findings(10, summary="")
        report["checks"].append({"name": "Test Coverage", "state": "ok", "text": "All good"})
        self.assertIn("leave it out", self.refused("round", report, "findings-r1.json")["errors"][0])

    def test_the_row_counts_and_names_the_problem(self) -> None:
        self.start()
        note = {"title": "The label has no test", "path": "src/upload/list.ts", "lines": "3", "rows": {"Impact": "Only wording"}}
        self.round(7, [bug(), missing_test()], notes=[note], behaviours=[
            behaviour(test="`retries` in `tests/retry.test.ts`"), behaviour(reported="No test covers the last retry"), behaviour(reported="The label has no test")])
        self.assertIn("1 of 3 changed behaviours have a test, see problem 2 and the Notes", self.coverage())

    def test_the_row_when_everything_or_nothing_is_there(self) -> None:
        for entries, want in (([], "alters no behaviour that a test could cover"), ([behaviour(test="`a` in `b.ts`")], "The changed behaviour has a test"),
                              ([behaviour(test="`a` in `b.ts`")] * 2, "All 2 changed behaviours have a test")):
            self.start()
            self.round(10, summary="", behaviours=entries)
            self.end()
            self.assertIn(want, self.coverage())
            (self.dir / "state.json").unlink()

    def test_a_later_round_may_name_an_open_problem_but_not_a_fixed_one(self) -> None:
        self.start()
        self.round(8, [missing_test(), missing_test("No test covers the first wait"), missing_test("No test covers cancel")])
        self.fix(1, 2, 3)
        checked = [fixed(1), {"n": 2, "now": "not fixed", "why": "The new test never waits"}, fixed(3)]
        gone = findings(9, checked=checked, behaviours=[behaviour(reported="1")])
        self.assertIn("behaviours entry 1", self.refused("round", gone, "findings-r2.json")["errors"][0])
        self.round(9, checked=checked, behaviours=[behaviour(test="`a` in `b.ts`"), behaviour(reported="2")])
        self.assertIn("1 of 2 changed behaviours have a test, see problem 2", self.coverage())

    def test_an_earlier_note_counts_until_it_is_gone(self) -> None:
        self.start()
        note = {"title": "The label has no test", "path": "src/upload/list.ts", "lines": "3", "rows": {"Impact": "Only wording"}}
        self.round(9, [bug(severity="Minor")], notes=[note])
        self.fix(1)
        gone = findings(10, checked=[fixed(1)], summary="", notes_gone=["N1"], behaviours=[behaviour(reported="N1")])
        self.assertIn("behaviours entry 1", self.refused("round", gone, "findings-r2.json")["errors"][0])
        self.round(10, checked=[fixed(1)], summary="", behaviours=[behaviour(reported="N1")])
        self.end()
        self.assertIn("0 of 1 changed behaviours have a test, see the Notes", self.coverage())


if __name__ == "__main__":
    unittest.main()
