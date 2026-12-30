#!/usr/bin/env python3
"""comment.py: keeps the state of a PR Critic run and writes its comment.

The critic returns its findings as JSON and the agent reports each step as JSON; this
script merges them, decides what happens next, and writes the comment to a file in the
run folder. Nobody writes the comment by hand. Standard library only.

    comment.py <run folder> start <input.json>     begin a run: writes stub-r1.md
    comment.py <run folder> round <findings.json>  merge a critic's findings, say what is next
    comment.py <run folder> reading <input.json>   the fix step is done: writes reading-r<k>.md
    comment.py <run folder> ticks                  manual: read the ticks on the live comment
    comment.py <run folder> putback                manual: undo an edit outside the boxes
    comment.py <run folder> answer <input.json>    manual: take the person's answer
    comment.py <run folder> accept <input.json>    the person says the unread files are fine
    comment.py <run folder> thrown <input.json>    note a critic round that did not count
    comment.py <run folder> end <input.json>       the run is over: writes block-last.md
    comment.py <run folder> same <input.json>      reuse another PR's result

Every action takes --format json|text (default json) and prints one object. Exit 0 = done,
3 = stopped with a reason, 1 = error. The shape of each input is in references/scripts.md, and
the critic's in references/findings.md; inputs.py checks both, layout.py draws the comment.

It writes only inside the run folder, never calls git or gh, and never opens a file of the
repository. It also reads references/leak-check.md, for the leak check, and unpushed.json, which
prepare.py wrote.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # no __pycache__ in the skill folder

import inputs  # noqa: E402
import layout  # noqa: E402
from inputs import Stop, at, check, check_findings, read_json, reported_by  # noqa: E402
from layout import LEVELS, WITHHELD, WORDS, capital, commit, escape, every, listed, mark, numbers, plain, rich, some  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

LEAK_CHECK = Path(__file__).resolve().parent.parent / "references" / "leak-check.md"
OUTPUT_CAP = 40   # list items printed for one key
WHOLE = ("fix", "can_fix")  # the agent acts on every entry of these, so they are never cut
COMMENT_MAX = 65536  # characters GitHub accepts in one comment
CAPS = {"critical": 5, "important": 7}
UNREAD_CAP = 7  # while a reviewable file is not read
FIXABLE = {"all": LEVELS, "important": LEVELS[:2], "critical": LEVELS[:1]}

# ending: icon and words in the Rounds table, words for the chat report
ENDINGS = {
    "passed": ("ok", "Passed", "passed"),
    "finished": ("ok", "Passed, finished by {login}", "passed, finished by {login}"),
    "accepted": ("ok", "Passed, unread files accepted by {login}", "passed, the unread files accepted by {login}"),
    "limit": ("warn", "Round limit reached", "finished at the round limit"),
    "five": ("warn", "5 rounds without a better score", "stopped: five rounds without a better score"),
    "level": ("warn", "Nothing left to fix at this level", "finished: nothing left to fix at this fix level"),
    "unticked": ("skip", "Nothing was ticked", "finished: nothing was ticked, so nothing was fixed"),
    "unpicked": ("skip", "Nothing else was picked", "finished: nothing else was picked to fix"),
    "unread": ("warn", "A file was not read", "finished: nothing open, a reviewable file not read"),
    "risk": ("warn", "A Critical was skipped", "finished: a skipped Critical needs a person's approval"),
    "author": ("warn", "The rest is for the author", "finished: every open problem is left for the author"),
    "stopped": ("skip", "Stopped by {login}", "stopped by {login}"),
    "review": ("skip", "Review only", "review only: nothing fixed or pushed"),
    "same": ("skip", "Same commit, not read again", "same commit, nothing re-checked"),
    "secret": ("fail", "Secret file", "stopped: nothing is pushed while a secret file is in the PR"),
    "key": ("fail", "Key in a local commit", "stopped: nothing is pushed while a key is in a commit that is not pushed yet"),
    "changed": ("warn", "The {what} changed", "stopped: the {what} changed during the run"),
    "interrupted": ("skip", "Interrupted", "interrupted"),
    "unanswered": ("skip", "No answer came", "stopped while waiting for an answer"),
}


# --- the leak check -----------------------------------------------------------

def mask_lines() -> list[str]:
    """The patterns of the mask grep, read from the one place that defines them."""
    text = LEAK_CHECK.read_text(encoding="utf-8").split("## The Mask Grep", 1)[1]
    return text.split("```", 2)[1].strip("\n").splitlines()


MASK_TEXT = mask_lines()
MASK = [re.compile(line, re.I) for line in MASK_TEXT]
REFERENCE = MASK_TEXT.index("(^|[^`])#[0-9]+")  # layout.rich() already makes these safe


def leaks(text: str, shown: str) -> bool:
    return any(m.search(shown) or (k != REFERENCE and m.search(text)) for k, m in enumerate(MASK))


# What can follow a text on the page, and what stands before a reason. The leak check reads the
# finished line, where "an empty key:" and the tag after it look like a name and its value.
AFTER = {"title": ("</td></tr>", "</summary>"), "place": ("</td></tr>", "&nbsp;&nbsp;")}
LEAD = ("why", "seen", "reason")  # these can stand after a colon


def leaks_on_page(value: str, key: str) -> bool:
    if key == "diff":
        return any(leaks(line, escape(line)) for line in value.splitlines()) or leaks("", layout.diff_box(value))
    lead = ": " if key in LEAD else ""
    return any(leaks(value, lead + draw(value) + after) for draw in (rich, escape) for after in ("", *AFTER.get(key, ("</td></tr>", ".</p>"))))


def scrub(value, held: list[str], where: str = "", key: str = ""):
    """Replace every text that looks like it carries a secret, before it reaches the state.

    `held` collects the names of the fields, never what they held."""
    if isinstance(value, dict):
        return {k: scrub(v, held, at(where, k), k) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v, held, f"{where} entry {i}", key) for i, v in enumerate(value, 1)]
    if not isinstance(value, str):
        return value
    if key == "diff":
        value = value.strip("\n")
        if leaks_on_page(value, key):
            held.append(where)
            return ""
        return value
    if leaks_on_page(value, key):
        held.append(where)
        return WITHHELD
    if key in ("path", "author_only", "secret_files"):  # compared with Git's own spelling later
        return value
    text = " ".join(value.split())
    return text[:-1] if text.endswith(".") and not text.endswith("..") else text


REWORD = ("looks like it holds a secret value: say it without the value, or in other words. "
          "A test id such as a.py::test_b is written `test_b` in `a.py`.")


def own_words(name: str, d: dict, held: list[str]) -> dict:
    """The agent's own input, safe to show. The agent can say it another way, so it is asked to; a path stays as it is."""
    found: list[str] = []
    clean = scrub(d, found)
    paths = [w for w in found if w.startswith("secret_files") or w.endswith((", path", ", author_only"))]
    if len(paths) < len(found):
        raise Stop(f"The input of {name} cannot be used. Correct these lines and run it again.", errors=[f"{w} {REWORD}" for w in found if w not in paths])
    held += paths
    return clean


SHOWN = ("problems", "notes", "last", "tests", "answers", "ci", "asked", "ignored", "command")  # parts of the state that hold free text
FIXED = ("severity", "kind", "state", "sha", "claim_sha", "path", "lines", "model", "named", "name", "by", "where")  # and what is not free in them


def hold_back(s: dict, text: str) -> bool:
    """Withhold the texts that a hit on the finished page touches, so one odd sentence never costs the whole comment."""
    hits = [(line, m.start(), m.end()) for line in text.splitlines() for mask in MASK for m in mask.finditer(line)]
    count = 0

    def touched(value: str) -> bool:
        for draw in (rich, escape):
            drawn = draw(value)
            for line, first, last in hits:
                spot = line.find(drawn)
                while spot >= 0:
                    if spot < last and spot + len(drawn) > first:
                        return True
                    spot = line.find(drawn, spot + 1)
        return False

    def walk(value, key: str):
        nonlocal count
        if isinstance(value, dict):
            return {k: v if k in FIXED else walk(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v, key) for v in value]
        if not isinstance(value, str) or not value or value == WITHHELD:
            return value
        if key == "diff":
            block = layout.diff_box(value)
            hit = any(block in line and any(m.search(block) for m in MASK) for line, _, _ in hits)
        else:
            hit = touched(value)
        count += hit
        return ("" if key == "diff" else WITHHELD) if hit else value

    if hits:
        s |= {key: walk(s[key], key) for key in SHOWN if s.get(key)}
        s["withheld"] += count
    return count > 0


def safe_lines(path: str | None, lines) -> str:
    """The lines to show after a path: `token:1112-1115` reads like a value, so it is shortened."""
    for shown in (str(lines or ""), str(lines or "").split("-")[0]):
        spot = f"{path}:{shown}"
        if not shown or not leaks(spot, f"<code>{escape(spot)}</code>"):
            return shown
    return ""


# --- files --------------------------------------------------------------------

class Run:
    """The run folder: state.json is the only memory between two calls."""

    def __init__(self, folder: str) -> None:
        self.dir = Path(folder)
        if not self.dir.is_dir():
            raise Stop(f"The run folder {folder} does not exist.")
        self.file = self.dir / "state.json"

    def load(self) -> dict:
        if not self.file.exists():
            raise Stop("This run has no state.json yet: run `start` first.")
        return {"accepted": {}} | read_json(self.file)  # a run an older version began has none

    def write(self, name: str, text: str) -> str:
        path = self.dir / name
        path.write_text(text, encoding="utf-8", newline="\n")
        return path.as_posix()

    def save(self, s: dict) -> None:
        """Written beside the old one first, so a run cut off here never leaves half a state."""
        self.write("state.new", json.dumps(s, indent=1, ensure_ascii=False) + "\n")
        os.replace(self.dir / "state.new", self.file)

    def unpushed(self, head: str, s: dict) -> dict:
        """What the commits hold that are not pushed yet, as prepare.py found it for this head: the paths, the open problems a
        push would publish, the ones that are pushed already, and for each key the critic named whether a push would publish it.
        An unread file the person accepted stays accepted only while it is as it was then."""
        file = self.dir / "unpushed.json"
        d = read_json(file) if file.exists() else {"head": head}
        if d["head"] != head:
            raise Stop(f"The secret checks ran on {d['head'][:7]}, not on {head[:7]}: run prepare.py `round` on this commit first.")
        return {"local": {"reset": d.get("reset") or "", "paths": d.get("paths") or [], "kept": d.get("kept") or []}, "blocked": d.get("blocked") or [], "public": d.get("public") or [], "keys": d.get("keys") or {},
                "left": d.get("left") or [], "change": d.get("change") or [], "accepted": {path: x for path, x in (s.get("accepted") or {}).items() if x["sha"] == head or path in (d.get("accepted") or [])}}

    def close_round(self) -> None:
        """A later step was taken, so the round can no longer be read again."""
        (self.dir / "state-before-round.json").unlink(missing_ok=True)

    def page(self, name: str, s: dict, more: dict | None = None, push: str = "") -> str:
        for _ in range(20):
            text = layout.page(s, view(s, push) | (more or {}))
            if not hold_back(s, text):
                break
        return self.body(name, text)

    def body(self, name: str, text: str) -> str:
        bad = [m.pattern for line in text.splitlines() for m in MASK if m.search(line)]
        if bad:
            raise Stop("The finished comment still matches the leak check, so nothing was written.", patterns=sorted(set(bad)))
        if len(text) > COMMENT_MAX:
            raise Stop(f"The comment has {len(text)} characters even in its shortest form, and GitHub accepts {COMMENT_MAX}. Nothing was written.")
        return self.write(name, text)


# --- small questions about the state ------------------------------------------

def problems(s: dict, *states: str) -> list[dict]:
    return [p for p in s["problems"] if p["state"] in states]


def to_fix(s: dict) -> list[dict]:
    """The open problems that count: text that gives the critic orders is listed, but caps nothing."""
    return [p for p in problems(s, "open") if p["kind"] != "steering"]


def pickable(p: dict) -> bool:
    """A problem the agent may fix."""
    return p["state"] == "open" and p["kind"] not in ("secret", "steering") and not p.get("author")


def in_scope(s: dict) -> list[dict]:
    levels = LEVELS if s["mode"] == "manual" else FIXABLE[s["fix"]]
    return [p for p in s["problems"] if pickable(p) and p["severity"].lower() in levels]


def secrets_in(s: dict) -> list[dict]:
    return [p for p in problems(s, "open", "skipped") if p["kind"] == "secret"]


def secret_files_in(s: dict) -> list[dict]:
    return [p for p in secrets_in(s) if not p.get("inside")]


def risky(s: dict) -> list[dict]:
    """Skipped Criticals that still count: the person accepted the risk, or no critic has confirmed their proof."""
    return [p for p in problems(s, "skipped") if p["skip"].get("risk", p["severity"] == "Critical")]


def rejected(s: dict) -> list[int]:
    """Skipped Criticals whose proof a critic found not to hold. The person has not answered that yet."""
    return [p["n"] for p in risky(s) if (p["skip"].get("judged") or {}).get("holds") is False]


def this_run(s: dict) -> list[dict]:
    return [r for r in s["rounds"] if r["run"] == s["run"]]


def secret_gap(s: dict) -> list[str]:
    """Secret files in the diff that no problem names yet."""
    named = {p["path"] for p in secret_files_in(s)}
    return [f for f in s["secret_files"] if f not in named]


def missed(s: dict) -> list[str]:
    """Every file the last critic should have read and did not finish."""
    return [x["path"] for x in (s.get("last") or {}).get("not_read", []) if x.get("reviewable")]


def unread(s: dict) -> list[str]:
    """The ones that still count: the person has not accepted them."""
    return [path for path in missed(s) if path not in s["accepted"]]


def passes(s: dict) -> bool:
    """The last score reaches the gate. A secret, a skipped Critical or an unread file never passes, however low the gate was typed."""
    return s["rounds"][-1]["score"] >= s["gate"] and not secrets_in(s) and not risky(s) and not unread(s)


def below_gate(s: dict, score: int) -> int:
    """What never passes, however low the gate was typed: a secret file, a skipped Critical, an unread file."""
    return min(score, max(s["gate"] - 1, 1))


def score_for(s: dict, given: int) -> tuple[int, str]:
    """The score the open problems allow. A critic can go lower only while one above Minor is open."""
    levels = [p["severity"].lower() for p in to_fix(s)] + ["critical"] * bool(secret_files_in(s))
    worst = next((v for v in CAPS if v in levels), None)
    if worst:
        score = min(given, CAPS[worst])
        why = f"a {worst.capitalize()} problem is open"
        if secrets_in(s):
            score = below_gate(s, score)
    else:
        minors = len(levels)
        score = 10 if not minors else 9 if minors < 3 else 8
        why = f"{plain(minors, 'Minor problem')} open"
    if risky(s) and not secrets_in(s):
        most = below_gate(s, CAPS["important"])
        if score > most:
            score, why = most, "a Critical problem was skipped, and no critic confirmed a proof that it is harmless"
    if unread(s) and score > below_gate(s, UNREAD_CAP):
        score, why = below_gate(s, UNREAD_CAP), f"{plain(len(unread(s)), 'reviewable file')} not read"
    return score, "" if score == given else f"The critic wrote {given}, the rules give {score}: {why}."


# --- what happens next --------------------------------------------------------

def decide(s: dict) -> tuple[str, str]:
    """After a round: ("fix" | "wait" | "end", ending)."""
    mine = this_run(s)
    k, passed = s["k"], passes(s)
    opened, scope = problems(s, "open"), in_scope(s)
    final = s.get("final")
    if secrets_in(s):
        return "end", "secret" if secret_files_in(s) else "key"
    if s["mode"] == "review only":
        return "end", "same" if s.get("carried") else "review"
    if s["mode"] == "manual":
        if final:
            by_person = final in ("stop", "finish")
            if by_person:
                return "end", "finished" if passed else "stopped"
        if rejected(s):
            return "wait", ""
        if final:
            return "end", "passed" if passed else "unpicked" if to_fix(s) else "risk" if risky(s) else "unread"
        if opened:
            return "wait", ""
        return "end", "passed" if passed else "risk" if risky(s) else "unread"
    capped = bool(s["cap"]) and k >= s["cap"]
    scores = [r["score"] for r in mine]
    stalled = len(scores) > 5 and max(scores[-5:]) <= max(scores[:-5])
    if passed:
        # What is open at the gate still gets its fix and check. A fresh critic nearly always finds something small and new,
        # so from the second round in a row at the gate only a fix that failed goes on.
        twice = len(scores) > 1 and scores[-2] >= s["gate"]
        due = [p for p in scope if p["fails"]] if twice else scope
        return ("fix", "") if due and not (capped or stalled) else ("end", "passed")
    if not scope:
        if s.get("carried"):
            return "end", "same"
        if not to_fix(s):
            return "end", "risk" if risky(s) else "unread"
        return "end", "level" if any(pickable(p) for p in opened) else "author"
    if capped:
        return "end", "limit"
    if stalled:
        return "end", "five"
    return "fix", ""


def outcome(s: dict, sign: str, text: str) -> None:
    if s["rounds"]:
        s["rounds"][-1].update(sign=sign, outcome=text)


def close(s: dict, ending: str) -> None:
    sign, text, _ = ENDINGS[ending]
    s["ending"] = ending
    s["phase"] = "ended"
    if s.get("carried"):
        sign, text, _ = ENDINGS["same"]
    if this_run(s):  # a run that ends before its first round has no row of its own
        outcome(s, sign, text.format(login=s["login"], what=s["what"]))


def said(s: dict) -> str:
    text = ENDINGS[s["ending"]][2].format(login=s["login"], what=s["what"])
    return text if s["ending"] == "same" or not s.get("carried") else f"{text}; {ENDINGS['same'][2]}"


# words that have a capital only because they start a sentence: a name, `CI` or `I` keeps its own
OPENERS = frozenset("A All An Any Both Each Every For If In It Its Most No Nobody None Nothing On Once One Only Some That The Their There These They This Those When With Without".split())


def carried_on(text: str) -> str:
    """A sentence that goes on after other words: its first word loses the capital."""
    first = re.match(r"[A-Za-z]+(?![\w.-])", text)
    return text[:1].lower() + text[1:] if first and first[0] in OPENERS else text


def fix_words(n: int, of: int) -> str:
    if of == 1:
        return "Fixed" if n else "Not fixed"
    return ("Both fixed" if of == 2 else f"All {of} fixed") if n == of else f"{n} of {of} fixed" if n else "None fixed"


# --- the page's words ---------------------------------------------------------

def reviewed(s: dict, over: bool) -> str:
    sha = s["rounds"][-1]["sha"] if s["rounds"] else s["head"]
    there, link = sha in s["known"], commit(s, sha)
    if there:
        if s["ending"] == "changed":
            return link
        return link + (", the latest commit" if sha == s["known"][-1] and sha == s["head"] or over else "")
    if over:
        return f"{link}, never pushed, it exists only on the agent's machine"
    return f"{link}, not pushed yet" + (", its links work when the run ends" if s["linked"] else "")


def ci_row(s: dict, over: bool) -> str:
    if not over and s.get("ci_failed"):
        return mark("fail", "Already failed before this review: " + some([f"<code>{escape(name)}</code>" for name in s["ci_failed"]], 3))
    if not over:
        return mark("wait", "Checked at the end" if s["head"] in s["known"] else "Not run yet")
    ci = s.get("ci")
    if ci is None:
        return mark("skip", "Not read in this run" if s["head"] in s["known"] else "Not run, the reviewed commit was never pushed")
    running = ci.get("running") or 0
    total = ci["passed"] + ci["failed"] + running + ci["not_started"]
    still = f", {running} still running" if running else ""
    why = f", {rich(ci['why'])}" if ci.get("why") else ""
    if not total:
        return mark("skip", f"No checks ran{why}")
    if ci["failed"]:
        return mark("fail", f"{ci['failed']} of {total} failed{still}{why}")
    if ci["not_started"]:
        return mark("warn", f"{ci['passed']} of {total} passed{still}{why}")
    if running:
        return mark("wait", f"{ci['passed']} of {total} passed{still}{why}")
    return mark("ok", "Passed")


def tests_row(s: dict, over: bool) -> str:
    if not s["tests"]:
        return mark("skip", "Not run") if over else mark("wait", "Not run yet")
    bad = [t["cmd"] for t in s["tests"] if not t["ok"]]
    return mark("fail", "Failed: " + listed([f"<code>{escape(c)}</code>" for c in bad])) if bad else mark("ok", "Passed")


def fixed_row(s: dict) -> str:
    kinds = [p["kind"] for p in problems(s, "fixed")]
    bugs, tests = kinds.count("bug"), kinds.count("test")
    rest = len(kinds) - bugs - tests
    parts = [plain(n, noun) for n, noun in ((bugs, "bug"), (tests, "missing test"), (rest, "other problem")) if n]
    return f"{listed(parts)}, {'each ' if len(kinds) > 1 else ''}confirmed by a fresh critic"


def problems_row(s: dict) -> str:
    done = len(problems(s, "fixed"))
    return rich(s["last"]["summary"]) + (f", {plain(done, 'problem')} fixed" if done else "")


def passed_title(s: dict) -> str:
    left = [p for p in problems(s, "open")]
    done, skipped = len(problems(s, "fixed")), len(problems(s, "skipped"))
    if left:
        minor = " Minor" if all(p["severity"] == "Minor" for p in left) else ""
        text = f"{len(left)}{minor} Problem{'s' * (len(left) != 1)} Left"
    elif skipped:
        text = (f"{done} Fixed, " if done else "") + f"{skipped} Skipped"
    elif done:
        text = "1 Problem Fixed" if done == 1 else "Both Problems Fixed" if done == 2 else f"All {done} Problems Fixed"
    else:
        text = "No Problems Found"
    ci = s.get("ci") or {}
    idle, running = ci.get("not_started") or 0, ci.get("running") or 0
    return f"Passed: {text}" + (f", {plain(idle + running, 'CI Check')} {'Left' if idle else 'Running'}" if idle or running else "")


def ci_steps(ci: dict) -> list[str]:
    """What the checks still need before a merge."""
    idle, running = ci.get("not_started") or 0, ci.get("running") or 0
    return ([f"run the missing CI check{'s' * (idle != 1)} again"] if idle else []) + (
        [f"wait until the running CI check{' passes' if running == 1 else 's pass'}"] if running else [])


def newest(old: list[dict], new: list[dict] | None) -> list[dict]:
    """Test results of one commit: a command run again replaces its own result, never another one's."""
    return list({t["cmd"]: t for t in [*old, *(new or [])]}.values())


def failed_tests(s: dict) -> bool:
    return any(not t["ok"] for t in s["tests"])


def only_here(s: dict) -> bool:
    """On a PR: the scored commit is not on it, so merging now would leave the checked fixes out."""
    return s["place"] == "pr" and s["rounds"][-1]["sha"] not in s["known"]


def scored_enough(s: dict) -> bool:
    """The gate is reached, and no Critical is open: a low gate ends the run, but never makes a Critical mergeable."""
    return passes(s) and all(p["severity"] != "Critical" for p in to_fix(s))


def last_title(s: dict) -> str:
    what = "PR" if s["what"] == "PR" else "Branch"
    n = len(to_fix(s))
    if secrets_in(s):
        return f"Do Not Merge: Secret File in This {what}" if secret_files_in(s) else "Do Not Push: Key in a Commit Not Pushed Yet"
    if s["ending"] == "changed":
        return f"Not Ready to Merge: The {what} Changed During the Run"
    if scored_enough(s):
        if (s.get("ci") or {}).get("failed"):
            return "Not Ready to Merge: CI Failed"
        if failed_tests(s):
            return "Not Ready to Merge: Tests Failed"
        if s.get("conflict"):
            return f"Not Ready to Merge: Conflict With {s['base']}"
        return "Not Ready to Merge: Commits Not Pushed" if only_here(s) else passed_title(s)
    skipped = len(risky(s))
    if not n and skipped:
        return f"Not Ready to Merge: {f'{skipped} Criticals' if skipped > 1 else 'Critical'} Skipped"
    if not n:
        return f"Not Ready to Merge: {plain(len(unread(s)), 'File')} Not Read"
    critical = sum(p["severity"] == "Critical" for p in problems(s, "open"))
    return f"Not Ready to Merge: {plain(n, 'Problem')} to Fix" + (f", {critical} Critical" if critical and critical < n else "") + (f", {skipped} Critical Skipped" if skipped else "")


def next_step(s: dict, over_push: str) -> str:
    """The one line that says who does what now, once the run is over."""
    opened = problems(s, "open")
    todo = [p for p in opened if pickable(p)]
    mine = numbers([p["n"] for p in opened if not pickable(p)]) if len(todo) < len(opened) else ""  # what only a person can fix
    other = f"so the agent fixes the other {WORDS[len(todo)] if len(todo) < len(WORDS) else len(todo)}"
    ci, ending = s.get("ci") or {}, s["ending"]
    if secrets_in(s):
        return "<b>Follow the four steps below</b>"
    if ending == "changed":
        return "<b>Run PR Critic again on the new commits.</b> Nothing was pushed"
    if scored_enough(s):
        if ci.get("failed"):
            return "<b>Look at the failed check.</b> PR Critic reports CI and never fixes it"
        if failed_tests(s):
            return "<b>Look at the failed tests.</b> PR Critic only reports them here"
        if s.get("conflict"):
            return f"<b>Solve the conflict with <code>{escape(s['base'])}</code>, then run PR Critic again.</b> It never merges a branch into another"
        if only_here(s):
            how = f" with <code>{escape(over_push)}</code>" if over_push else ""
            return f"<b>Push the checked commits</b>{how}, then merge after a human review"
        if over_push:
            return f"<b>Push the checked fixes</b> with <code>{escape(over_push)}</code>"
        steps = [rich(s["last"]["look_here"]["do"])] if s["last"].get("look_here") else []
        steps += ci_steps(ci)
        last = "merge" if s["what"] == "PR" else "open a PR"
        steps = [", ".join(steps) + f", then {last}"] if steps else ["Merge after a human review" if last == "merge" else "Open a PR"]
        return f"<b>{capital(steps[0])}</b>"
    if not to_fix(s) and risky(s):
        ns = numbers([p["n"] for p in risky(s)])
        return f"<b>A person decides about the skipped {ns}: approve the PR anyway, or fix it and run PR Critic again.</b> PR Critic does not pass a skipped Critical"
    if not to_fix(s):
        files = some([f"<code>{escape(f)}</code>" for f in unread(s)], 5)
        them = "it is" if len(unread(s)) == 1 else "they are"
        return f"<b>Look at {files} yourself and tell the agent {them} fine, or run PR Critic again.</b> Nothing else is open"
    if ending == "same":
        return "<b>Push new commits, then run PR Critic again.</b> Nothing changed since the last run"
    if not todo:
        return f"<b>Fix {mine} yourself, then run PR Critic again.</b> The agent could not"
    if passes(s):  # a low gate ended it with a Critical open
        if mine:
            return f"<b>Fix {mine} yourself, then run PR Critic again with <code>gate 9</code> {other}</b>"
        return f"<b>Run PR Critic again with <code>gate 9</code> so the agent fixes {every(len(todo))}</b>"
    if ending == "level":
        look = " and look at " + some([f"<code>{escape(f)}</code>" for f in unread(s)], 5) if unread(s) else ""
        if mine:
            return f"<b>Fix {mine} yourself{look}, then run PR Critic again with <code>fix all</code> {other}</b>"
        return f"<b>Fix {numbers([p['n'] for p in todo])} yourself{look}, or run PR Critic again with <code>fix all</code></b>"
    if ending in ("limit", "five", "stopped", "unticked", "unpicked"):
        if mine:
            return f"<b>Fix {mine} yourself, then run PR Critic again {other}</b>"
        return f"<b>Run PR Critic again so the agent fixes {every(len(todo))}, or fix {'it' if len(todo) == 1 else 'them'} yourself first</b>"
    return f"<b>Fix {every(len(opened))}, then run PR Critic again" + (f".</b> Only a person can fix {mine}" if mine else "</b>")


def answer_part(s: dict) -> tuple[str, str, list[str]]:
    """Title, next step and answer boxes while a manual run waits."""
    can = [p["n"] for p in problems(s, "open") if pickable(p)]
    passed = passes(s)
    fixed_now = any(p["done"]["run"] == s["run"] for p in problems(s, "fixed"))
    end = "Finish" if passed else "Stop here"
    who = f"Only `{s['login']}` can answer."
    if s["putback"] > 1:
        return ("Waiting for You: Answer in the Agent's Session", "<b>Answer in the agent's session</b>",
                ["This comment was edited twice outside its boxes, so it no longer takes answers. React 👎 to stop."])
    keep = "end the run at this score" if passed else "end the run"
    keep += " and push only the fixes that a critic checked" if fixed_now else "" if passed else " without fixing anything"
    boxes = [f"- [ ] **{end}:** {keep}"]
    unproved, rest = rejected(s), [p["n"] for p in problems(s, "open") if not pickable(p)]
    hints = ["The agent reads your answer while its session is open. React 👎 to stop at any time."]
    if unproved:
        hints.insert(0, f'The proof for {numbers(unproved)} did not hold: tell the agent in chat "fix {unproved[0]}", or give a better proof.')
    if s["putback"]:
        hints.insert(0, f"An edit made here after round {s['k']} was put back. Only the boxes count as an answer, so tick them again.")

    def part(first: str) -> list[str]:
        return [first, "\n".join(boxes), "\n".join(f"* {x}" for x in hints)]  # `*`, or GitHub joins them to the boxes

    if not can:
        if unproved:
            return "Waiting for You: A Proof Did Not Hold", f"<b>Tell the agent in chat what to do with {numbers(unproved)}, or tick {end}</b>", part(who)
        left = [p["n"] for p in problems(s, "open") if p.get("author")]
        do = f"Fix {numbers(left)} yourself, then run PR Critic again. Tick {end} to close this run" if left else f"Tick {end} to close this run"
        return "Waiting for You: Stop, or Fix by Hand", f"<b>{do}</b>", part(who)
    boxes.insert(0, "- [ ] **Go on:** fix the ticked problems, then a fresh critic checks them")
    skip = f'To skip a problem for good, tell the agent in chat, for example "skip {can[-1]}, we test this by hand".'
    if any(p["severity"] == "Critical" for p in problems(s, "open") if pickable(p)):
        skip += ' A Critical needs a proof that a critic can check, or the words "I accept the risk".'
    hints[-1:-1] = ["What you untick stays open" + ("." if passed else ", so the score stays below the gate."),
                    *([f"{capital(numbers(rest))} {'has' if len(rest) == 1 else 'have'} no box, because the agent cannot fix {'it' if len(rest) == 1 else 'them'}."] if rest else []), skip]
    title = "Finish or Fix More" if passed else "Choose What to Fix"
    do = "Tick Finish to end here, or choose what the agent fixes and tick Go&nbsp;on" if passed else "Choose what the agent fixes, then tick Go&nbsp;on"
    return f"Waiting for You: {title}", f"<b>{do}</b>", part(f"Untick what the agent should leave alone, then tick one of these. {who}")


# why a problem below the run's level is still open
LEFT_OPEN = {"important": "This run fixes only Critical and Important problems", "critical": "This run fixes only Critical problems"}


def view(s: dict, push: str = "") -> dict:
    """Everything on the page that depends on where the run stands."""
    phase, over = s["phase"], s["phase"] == "done"
    score = s["rounds"][-1]["score"] if s["rounds"] else None
    v: dict = {"score": score, "ring": "run"}
    secret = secrets_in(s)
    levels = FIXABLE.get(s["fix"], LEVELS) if s["mode"] == "auto" else LEVELS
    for p in problems(s, "open"):
        p["pick"] = pickable(p)
        p["tag"], p["why"] = p.get("flag") or ("", "")
        if p["kind"] == "steering":
            p["tag"], p["why"] = "For a person", "This text tries to give the critic orders, so a person should remove it"
        elif p.get("author"):
            p["tag"], p["why"], p["tried"] = "For the author", p["author"], p["author"] == THREE
        elif p["severity"].lower() not in levels and phase != "stub" and not p["tag"]:
            p["tag"], p["why"] = "Outside the fix level", LEFT_OPEN[s["fix"]]
    rest = "<b>Nothing for you to do yet.</b> "
    stop = ", or react 👎 to stop after that" if s["mode"] == "manual" else ""
    if phase == "stub":
        v["title"], do = "In Progress: Reading the Change", rest + "The score and the problems appear here in a few minutes"
    elif phase == "fixing":
        n = len(s["targets"])
        v["title"], do = f"In Progress: Fixing {plain(n, 'Problem')}", rest + "A fresh critic checks the fixes next" + stop
    elif phase == "checking":
        v["title"] = "In Progress: " + {"fixes": "Checking the Fixes", "dispute": "Reading the Dispute", "again": "Scoring Again"}[s["checking"]]
        do = rest + "The new score appears here when the critic is done" + stop
    elif phase == "waiting":
        v["title"], do, v["answer"] = answer_part(s)
        v["ring"], v["boxes"] = "wait", s["putback"] < 2
    else:
        v["title"], do = last_title(s), next_step(s, push)
        v["ring"] = "pass" if v["title"].startswith("Passed") else "fail"
        if s["mode"] == "review only" and s["place"] != "file" and any(p["pick"] for p in problems(s, "open")):
            v["paste"] = (f"Fix the open problems in the PR Critic comment on {'PR' if s['place'] == 'pr' else 'issue'} {s['number']}, "
                          "then run pr-critic again.")
    what = "This PR" if s["what"] == "PR" else "This Branch"
    if secret and phase == "done":
        whole = [p["path"] for p in secret if not p.get("inside")]
        inside = list(dict.fromkeys(p["path"] + (f":{p['lines']}" if p["lines"] else "") for p in secret if p.get("inside")))
        v["secret"], v["keys"] = whole, inside
        v["kept"] = [x for x in whole if x in s["local"].get("kept", [])]
        v["maybe_out"] = any(p.get("public") for p in secret)
        v["clear"] = bool(inside or set(whole) - set(s["secret_files"]))
        v["local"] = s["local"] if inside or set(whole) & set(s["local"]["paths"]) else None
        v["rows"] = [("Next Step", do)]
        v["rows"] += [(("File" if len(whole) == 1 else "Files"), some([f"<code>{escape(f)}</code>" for f in whole], 5))] if whole else []
        v["rows"] += [(("Key" if len(inside) == 1 else "Keys"), some([f"<code>{escape(f)}</code>" for f in inside], 5))] if inside else []
        v["rows"] += [("Risk", f"Files like this often hold keys or passwords, so the critic did not open {'it' if len(whole) == 1 else 'them'}" if whole else
                       "A push sends every commit, so a fix in a new commit would still publish it"),
                      ("Review", f"Nothing was {'' if problems(s, 'fixed') else 'fixed or '}pushed, and " + ("a secret file keeps the score at 5 or below" if whole else "the score stays below the passing one"))]
        return v
    rows = [("Next Step", do)]
    if problems(s, "open") and s.get("last"):
        rows.append(("Problems", problems_row(s)))
    elif problems(s, "fixed"):
        rows.append(("Fixed", fixed_row(s)))
    if unread(s) and phase not in ("stub", "checking"):
        rows.append(("Not Read", mark("warn", some([f"<code>{escape(path)}</code>" for path in unread(s)], 3))))
    if phase != "stub":
        rows.append(("Tests", tests_row(s, over)))
    if s["place"] == "pr" and (phase != "stub" or s.get("ci_failed")):
        rows.append(("CI", ci_row(s, over)))
    if s.get("conflict"):
        rows.append(("Conflict", mark("fail", f"This {s['what']} cannot be merged into <code>{escape(s['base'])}</code> yet")))
    look = (s.get("last") or {}).get("look_here")
    if over and look:
        rows.append(("Look Here", f"{rich(look['what'])}, because {rich(carried_on(look['why'].strip()))}"))
    if s.get("last"):
        rows.append((what, rich(s["last"]["about"])))
    if phase == "stub" and s["rounds"]:
        rows.append(("Reviewed", commit(s, s["rounds"][-1]["sha"]) + ", in the last run"))
    elif phase != "stub":
        rows.append(("Reviewed", reviewed(s, over)))
    if phase in ("stub", "checking"):
        now = {"fixes": f", fixes for {numbers(s['targets'])}" if s["targets"] else "",
               "again": ", without the skipped problems"}.get(s.get("checking") or "", "")
        if phase == "checking" and s["checking"] == "dispute":
            now = f", and the agent's evidence on {numbers([p['n'] for p in s['problems'] if p.get('claim') == 'disputed'])}"
        rows.append(("Reading Now", commit(s, s["head"]) + now))
    v["rows"] = rows
    if over:
        v["pushed"] = "The fixes were pushed once, at the end." if s["pushed"] else "Nothing was pushed." if s["mode"] != "review only" else ""
    return v


# --- actions ------------------------------------------------------------------

def before(s: dict) -> dict:
    """What the next critic may know about earlier rounds, and nothing else."""
    def short(p: dict) -> dict:
        return {k: p[k] for k in ("n", "title", "severity", "path", "lines", "place") if p.get(k)}

    def skip(p: dict) -> dict:
        d = short(p) | {"reason": p["skip"]["reason"]}
        if inputs.proof_waits(p, s["head"]):
            d |= {"who": p.get("who"), "rows": p["rows"], "proof_to_check": p["skip"]["proof"]}
        return d

    opened = []
    for p in problems(s, "open"):
        d = short(p) | {"kind": p["kind"], "who": p.get("who"), "rows": p["rows"]}
        done = f" in {p['claim_sha'][:7]}" if p.get("claim_sha") else ""
        d["now"] = {"fixed": f"the agent says it is fixed{done}", "disputed": f"disputed, evidence: {p.get('evidence')}",
                    "not fixed": f"the agent could not fix it: {p.get('reason') or p.get('author')}"}.get(p.get("claim") or "", "open")
        if p.get("disputes"):
            d["rejected_disputes"] = p["disputes"]
        if p["fails"]:
            d["failed_fixes"] = p["fails"]
        if p.get("covers"):
            d["cases_the_agent_covered"] = p["covers"]
        if p.get("also"):
            d["also_edited"] = p["also"]
        opened.append(d)
    here = this_run(s)
    return {"first_commit_read": here[0]["sha"] if here else None, "last_commit_read": s["rounds"][-1]["sha"] if s["rounds"] else None, "read_first": [x for x in unread(s) if x in (s.get("change") or [x])], "accepted_unread": sorted(s["accepted"]),
            "tests_the_agent_ran": [f"{t['cmd']}: {'passed' if t['ok'] else 'failed'}" for t in s["tests"]] or "none on this commit", "open": opened,
            "fixed": [short(p) | {"fix": p["done"].get("fix")} for p in problems(s, "fixed")],
            "skipped_by_the_person": [skip(p) for p in problems(s, "skipped")],
            "dropped": [short(p) for p in problems(s, "dropped")],
            "notes": [{k: x.get(k) for k in ("n", "title", "path", "lines")} for x in s["notes"]]}


def after_round(run: Run, s: dict, warnings: list[str]) -> dict:
    """Shared end of `round` and of a `start` that carries the last round over."""
    step, ending = decide(s)
    r = s["rounds"][-1]
    out = {"ok": True, "round": s["k"], "score": r["score"], "gate": s["gate"], "next": step}
    if step == "fix":
        s["targets"] = [p["n"] for p in in_scope(s)]
        s["phase"] = "fixing"
        outcome(s, "run", f"{len(s['targets'])} being fixed")
        out |= {"fix": s["targets"], "post": run.page(f"post-r{s['k'] + 1}.md", s)}
    elif step == "wait":
        for p in s["problems"]:
            p.pop("picked", None)  # an earlier answer never shows as the boxes of this wait
        s["phase"], s["putback"], s["targets"], s["final"] = "waiting", 0, [], ""
        outcome(s, "wait", "Waiting for you")
        out |= {"can_fix": [p["n"] for p in in_scope(s)], "post": run.page(f"wait-r{s['k']}.md", s)}
        if rejected(s):
            out["proof_rejected"] = rejected(s)
    else:
        close(s, ending)
        out |= {"ending": said(s)}
    out["open"] = [f"{p['n']} {p['severity']}: {p['title']}" + (" (for the author)" if p.get("author") else "") for p in problems(s, "open")]
    out["withheld"] = s["withheld"]
    if warnings:
        out["warnings"] = warnings
    run.save(s)
    return out


def start(run: Run, d: dict) -> dict:
    check("start", d, inputs.START)
    if d["place"] == "file":
        d["login"] = d.get("login") or "you"  # no gh, so no account posts anything
    elif not d.get("number") or not d.get("login"):
        raise Stop("start needs the number of the PR or the issue, and the login you post as.")
    old = run.load() if run.file.exists() else None
    if old and old.get("reused"):
        old = None
    s = old or {"run": 0, "rounds": [], "problems": [], "notes": [], "last": None, "phase": "done", "known": [], "accepted": {}, "next_n": 1, "next_note": 1}
    if s["phase"] not in ("ended", "done"):
        sign, text, _ = ENDINGS["unanswered" if s["phase"] == "waiting" else "interrupted"]
        if this_run(s):  # a run that never got a round has no row to mark
            outcome(s, sign, text)
    held: list[str] = []
    pr_head = d.get("pr_head") if d.get("pr_head") not in (None, "", "none") else None
    if not pr_head and d["place"] != "pr" and d.get("linked"):
        pr_head = d["head"]  # no upstream, yet its links open: another branch on GitHub holds this commit
    s |= {k: d.get(k) for k in ("repo", "place", "number", "branch", "base", "login", "head", "gate", "run_id")}
    mode = "review only" if d.get("fix") == "none" and d["mode"] == "auto" else d["mode"]  # in manual mode the ticks are the level
    s |= {
        "run": s["run"] + 1, "k": 0, "phase": "stub", "mode": mode, "fix": (d.get("fix") or "all") if mode == "auto" else "all",
        "what": "PR" if d["place"] == "pr" else "branch", "linked": d["place"] == "pr" if d.get("linked") is None else d["linked"],
        "secret_files": scrub(d["secret_files"], held, "secret_files", "secret_files"), "cap": d.get("cap") or None, "via": d["via"], "sandboxed": sandboxed(d["via"]),
        "command": scrub(d.get("command") or "", held),
        "known": s["known"] + ([pr_head] if pr_head else []), "ignored": scrub(d.get("ignored") or "", held),
        "earlier": d.get("earlier") or None, "model": d.get("model"), "asked": scrub(d.get("asked") or None, held), "tests": [], "thrown": [],
        "answers": [], "withheld": len(held), "targets": [], "checking": None, "pushed": False, "ci": None, "ending": "", "final": "",
        "putback": 0, "carried": False, "conflict": bool(d.get("conflict")), "ci_failed": scrub(d.get("ci_failed") or [], held),
    }
    s |= run.unpushed(s["head"], s)
    for p in s["problems"]:
        if p.get("claim") == "disputed":
            p["flag"] = None  # the round that was to read the dispute never came
        for key in ("claim", "claim_sha", "evidence", "reason", "covers"):
            p.pop(key, None)
        p.pop("picked", None)
        p.pop("flag", None) if p["state"] != "open" else None
    run.write("mask.ere", "\n".join(MASK_TEXT) + "\n")
    (run.dir / "asked.json").unlink(missing_ok=True)
    last = s["rounds"][-1] if s["rounds"] else None
    # a key gets a critic each time: only a critic can say that it is none
    secrets_same = {p["path"] for p in secret_files_in(s)} == set(s["secret_files"]) and not any(p.get("inside") for p in secrets_in(s))
    outside = s["place"] == "pr" and any(not p.get("path") for p in problems(s, "open"))  # a PR description can change without a commit
    scored = last and last["open"] == [p["n"] for p in problems(s, "open")] and not any(inputs.proof_waits(p, s["head"]) for p in s["problems"])  # a skip or a proof that no round read yet needs one
    if scored and last["sha"] == s["head"] and last["base"] == s["base"] and secrets_same and not outside and not unread(s):
        # nothing changed since a critic read this commit, so its result stands and no critic starts
        s["k"], s["carried"], s["sandboxed"], s["tests"] = 1, True, sandboxed(last.get("via") or s["via"]), last.get("tests") or []
        score = below_gate(s, last["score"]) if secrets_in(s) or risky(s) else last["score"]
        s["rounds"].append({"run": s["run"], "k": 1, "sha": s["head"], "score": score, "gate": s["gate"], "found": dict(last["found"]),
                            "open": [p["n"] for p in problems(s, "open")], "sign": "skip", "outcome": ENDINGS["same"][1], "via": last.get("via") or s["via"], "tests": s["tests"], "base": s["base"]})
        return after_round(run, s, []) | {"same_commit": True, "run": s["run"]}
    out = {"ok": True, "run": s["run"], "next": "critic", "post": run.page("stub-r1.md", s)}
    if s["run"] > 1:
        out["before"] = run.write("before-r1.json", json.dumps(before(s), indent=1, ensure_ascii=False) + "\n")
    run.save(s)
    return out


def sandboxed(via: str) -> bool:
    return via not in ("subagent", "by hand")


THREE = "Three tries failed, so this one needs a person"
UNREAD = ("Fix not checked", "Disputed")  # marks of a run that ended before a critic looked


def settle(s: dict, c: dict, k: int, head: str) -> None:
    """One verdict of the critic on a problem that was already listed."""
    p = next(x for x in s["problems"] if x["n"] == c["n"])
    p.pop("reason", None)
    p.pop("covers", None)
    if inputs.proved(p) and c["now"] != "fixed":
        holds = c["now"] == "dropped"
        p["skip"] |= {"judged": {"run": s["run"], "k": k, "sha": head, "holds": holds, "why": c["why"]}, "risk": not holds}
        return
    now, claim, sha, evidence = c["now"], p.pop("claim", None), p.pop("claim_sha", None) or "", p.pop("evidence", None)
    if p["state"] == "fixed" and now in ("not fixed", "open", "partly"):
        now = "came back"  # whatever the critic calls it, a fixed problem that is there again is open again
    elif claim == "disputed" and now in ("open", "not fixed"):
        now = "dispute rejected"
    elif claim == "fixed" and now == "open":
        now = "not fixed"
    if now == p["state"] != "open" or p["state"] == "skipped" and now != "fixed":
        return  # nothing new, or the person decided it
    why, tried = c.get("why") or "", f"`{sha[:7]}`" if sha else f"an edit after round {k - 1}"
    for key in ("path", "diff", "title", "rows"):
        if c.get(key) and (p["kind"] != "secret" or key == "path"):
            p[key] = c[key]
    if c.get("rows") and not c.get("diff"):
        p["diff"] = ""  # it was a suggestion for the text that is gone
    if c.get("lines") or c.get("path"):
        p |= {"sha": head, "lines": safe_lines(p.get("path"), c.get("lines"))}  # old lines mean nothing in a new file
    if inputs.moves(c, p):
        new = inputs.level(c)
        p["who"] = c["who"]
        if c["rule"] == "possible key":
            p["key"] = True  # one that version 0.5.3 listed had no mark; any other rule leaves it open
        if new != p["severity"]:
            lower = LEVELS.index(new.lower()) > LEVELS.index(p["severity"].lower())
            p |= {"severity": new, "lowered": f"Was {p['severity']}, now {new}: {why}" if lower else ""}
    if now == "fixed":
        p |= {"state": "fixed", "flag": None, "author": None,
              "done": {"run": s["run"], "k": k, "sha": sha or head, **{x: c.get(x) for x in ("impact", "fix", "result", "seen")}}}
    elif now == "dropped":
        p |= {"state": "dropped", "flag": None, "author": None, "done": {"run": s["run"], "k": k, "why": why}}
    elif now == "came back":
        was = p["done"]["sha"][:7]
        p["fails"].append(f"`{was}`")
        text = f"It was fixed in `{was}` but came back" + (f" in `{head[:7]}`" if head[:7] != was else "") + (f": {why}" if why else "")
        p |= {"state": "open", "sha": head, "flag": ["Came back", text]}
    elif now == "partly":
        if claim == "fixed":
            p["fails"].append(tried)
        p["flag"] = ["Partly fixed", f"{capital(tried) if claim == 'fixed' else 'The change'} fixed a part of it, and this is what is left"]
    elif now == "dispute rejected":
        p["fails"].append(f"a dispute in round {k - 1}")
        p.setdefault("disputes", []).append({"round": k - 1, "evidence": evidence, "why": why})
        p["flag"] = ["Dispute rejected", f"The agent disputed this, but round {k} was not convinced" + (f": {why}" if why else "")]
    elif now == "not fixed" and claim == "fixed":
        p["fails"].append(tried)
        p["flag"] = ["Fix did not work", f"The problem is still there after {'the fix in ' if sha else ''}{tried}" + (f": {why}" if why else "")]
    elif now in ("open", "not fixed") and (p.get("flag") or [""])[0] in UNREAD:
        p["flag"] = None  # a critic has looked now
    if p["state"] == "open" and p.get("inside"):
        at = key_at(s, {x: c.get(x) or p.get(x) for x in ("path", "lines")})
        if at.get("sent") and at["seen"] not in p["seen"]:
            p["seen"].append(at["seen"])  # the old place stays: an older commit can still hold what stood there
        elif p["n"] in s["public"]:
            p |= PUSHED_KEY  # it was pushed since, so a fix in a new commit is right, and so is a new key
    if p["state"] == "open" and len(p["fails"]) >= 3 and not p.get("author"):
        p["author"] = THREE


PUSHED_KEY = {"title": "Key or password in the code", "kind": "bug", "key": True, "inside": False, "rows": {
    "When": "Anyone who can read the repository opens the file or its history", "Impact": "They can use the key",
    "Cause": "It is written in the code, and the commit that holds it is pushed",
    "Fix": "Replace the key at the service that gave it out, then read the new one from the environment"}}


def key_at(s: dict, p: dict) -> dict:
    """What prepare.py found where the critic says this key is."""
    return s["keys"].get(f"{p.get('path')}:{p.get('lines')}") or {}


def add_problem(s: dict, p: dict, k: int, head: str) -> None:
    kind, only = p["kind"], p.get("author_only")
    # a fix in a new commit would leave the key in the old one, which the push sends too: only the author can take it out
    at = key_at(s, p) if p.get("key") else {"seen": {"commit": head, "path": p.get("path"), "lines": ""}}
    inside = bool(p.get("key")) and at.get("sent", p["path"] in s["local"]["paths"])
    level = "Critical" if kind == "secret" else "Minor" if kind == "steering" else inputs.level(p)
    if inside:
        kind, p = "secret", {"title": "Key in a commit that is not pushed yet", "path": p["path"], "lines": p["lines"]}
    elif kind == "secret":  # whatever else was written about it could hold what is in it
        p = {"title": f"Secret file in the {s['what']}", "path": p["path"]}
    s["problems"].append({
        "n": s["next_n"], "title": p["title"], "severity": level, "kind": kind, "key": bool(p.get("key")), "inside": inside, "public": bool(at.get("public")), "seen": [at["seen"]] if kind == "secret" and at.get("seen") else [],
        "who": p.get("who") or "",
        "path": p.get("path") or None, "lines": safe_lines(p.get("path"), p.get("lines")), "place": p.get("place"), "sha": head,
        "rows": p.get("rows") or {}, "diff": p.get("diff") or "", "state": "open", "fails": [], "found": {"run": s["run"], "k": k},
        "author": NEEDS.format(only) if only else None})
    s["next_n"] += 1


NEEDS = "The fix needs a change in `{}`, which the agent may not edit"


def ask_again(run: Run, s: dict, d: dict) -> dict:
    """The findings, checked and safe to show, or a refusal the critic can act on."""
    d |= {key: d.get(key) or [] for key in ("checked", "not_read", "notes", "notes_gone")}  # `problems` must be there, even when empty
    errors, held = check_findings(d, s), []
    found = {} if errors else {"_gaps": [reported_by(b, d, s) if b.get("reported") else None for b in d["behaviours"]]}
    clean = scrub({k: v for k, v in d.items() if k != "behaviours"}, held)  # they are never shown, only counted
    file, this = run.dir / "asked.json", {"run": s["run"], "round": s["k"] + 1}
    asked = read_json(file) if file.exists() else {}
    if {key: asked.get(key) for key in this} != this:
        asked = this | {"about": []}

    def first(what: str) -> bool:
        """Each question is asked once per round: what the critic says the second time is taken."""
        if what in asked["about"]:
            return False
        asked["about"].append(what)
        run.write(file.name, json.dumps(asked) + "\n")
        return True

    entries = [x for x in d["not_read"] if isinstance(x, dict) and x.get("reviewable") is True] if isinstance(d["not_read"], list) else []
    paths = [x["path"] for x in entries if isinstance(x.get("path"), str)]
    strays = [path for path in paths if s.get("change") and path not in s["change"]]  # a folder never changes in Git's eyes, so accepting one would last for ever
    errors += [f"not_read, {path}: no file of this change has this path. Name each file you did not read." for path in strays]
    left = [path for path in paths if path not in s["accepted"] and path not in strays]
    if left and first("unread"):
        errors.append(f"An earlier reading left out {listed(left)}. Read {'it' if len(left) == 1 else 'them'} in full, as well as everything else, then "
                      "return the whole report. A file you really cannot finish stays under not_read, and that is accepted.")
    if held and first("wording"):  # after that the text is held back
        errors += [f"{where} {REWORD}" for where in held]
    if not errors:
        inside = {p["n"]: p for p in s["problems"] if p.get("inside")}
        keys = [x for x in d["problems"] if x.get("key")] + [
            {k: c.get(k) or inside[c["n"]][k] for k in ("path", "lines")} for c in d["checked"] if c["n"] in inside]
        unsure = [x for x in keys if key_at(s, x).get("only_text")]
        half = [c["n"] for c in d["checked"] if c["now"] == "fixed" and c["n"] in s["left"]]
        if unsure and first("place"):  # it can be a password no pattern knows, so the same place counts the second time
            errors += [f"{x['path']}:{x['lines']} does not look like a key or a password. Correct the line, or send the same place again when it is right." for x in unsure]
        if half and first("rest"):
            errors += [f"checked, problem {n}: a part of what stood on its line is still on this commit. When that is a second key or password, it is not fixed, with why. "
                       "When it is only a name or a host, send fixed again." for n in half]
    if errors:
        raise Stop("The findings cannot be used yet. Send these lines back to the same critic and ask for the whole JSON again.", errors=errors)
    s["withheld"] += len(held)
    return clean | {"_held": len(held)} | found


def coverage(gaps: list, numbered: list[int | None]) -> dict:
    """The `Test Coverage` row, from what the critic said about each changed behaviour."""
    row = {"name": inputs.COVERAGE, "state": "ok"}
    if not gaps:
        return row | {"text": "The change alters no behaviour that a test could cover"}
    open_ones = [x for x in gaps if x]
    if not open_ones:
        return row | {"text": f"{'The' if len(gaps) == 1 else f'All {len(gaps)}'} changed {'behaviour has' if len(gaps) == 1 else 'behaviours have'} a test"}
    ns = sorted({n for kind, i in open_ones if kind != "notes" for n in [numbered[i] if kind == "problems" else i] if n})
    see = listed([x for x in (numbers(ns) if ns else "", "the Notes" if any(kind == "notes" for kind, _ in open_ones) else "") if x])
    return row | {"state": "warn", "text": f"{len(gaps) - len(open_ones)} of {len(gaps)} changed behaviours have a test" + (f", see {see}" if see else "")}


def take_round(run: Run, d: dict) -> dict:
    s = run.load()
    named = re.search(r"-r(\d+)[a-z]?\.json$", d.pop("_file"))
    if not named:
        raise Stop("Name the file findings-r<k>.json after its round, so two rounds are never mixed up.")
    asked = int(named[1])
    if s["phase"] not in ("stub", "checking"):
        # the same round again, after the critic corrected its findings
        redo = run.dir / "state-before-round.json"
        if asked == s["k"] and redo.exists() and read_json(redo)["run"] == s["run"] and s["phase"] != "done":
            s = read_json(redo)
        else:
            raise Stop(f"No critic is expected now: round {s['k']} is at `{s['phase']}`" +
                       (", so run `reading` first." if s["phase"] == "fixing" else "."))
    if asked != s["k"] + 1:
        raise Stop(f"These are the findings of round {asked}, but round {s['k'] + 1} is the one being read.")
    model, via = d.get("model"), d.get("via") or s["via"]
    if isinstance(model, str) and "cannot tell" in model.lower():
        raise Stop("The critic could not tell its model. After a subagent that took the model as an argument the round is void: run `thrown`, then "
                   "start a replacement. Otherwise write the model and `named` into the file first, as references/hosts.md says.")
    s |= run.unpushed(s["head"], s)  # `take` has added where the keys are
    old = json.dumps(s, indent=1, ensure_ascii=False) + "\n"
    d = ask_again(run, s, d)
    k = s["k"] = s["k"] + 1
    s["carried"] = False
    head, last = s["head"], this_run(s)[-1:] or None
    for c in d["checked"]:
        settle(s, c, k, head)
    numbered: list[int | None] = []
    for p in d["problems"]:
        numbered.append(None)
        if p.get("path") in s["secret_files"]:
            p["kind"] = "secret"
        if p["kind"] != "secret" or p["path"] not in {x["path"] for x in secret_files_in(s)}:
            numbered[-1] = s["next_n"]
            add_problem(s, p, k, head)
    for path in secret_gap(s):
        add_problem(s, {"kind": "secret", "path": path}, k, head)
    gone = set(d["notes_gone"])
    s["notes"] = [x for x in s["notes"] if x["n"] not in gone]
    for x in d["notes"]:
        s["notes"].append({"n": f"N{s['next_note']}", "title": x["title"], "path": x.get("path") or None, "lines": safe_lines(x.get("path"), x.get("lines")),
                           "place": x.get("place"), "rows": x["rows"], "before": bool(x.get("before")), "sha": head})
        s["next_note"] += 1
    s["last"] = {"about": d["about"], "summary": d.get("summary") or (plain(len(secret_files_in(s)), "secret file") if secret_files_in(s) else ""), "look_here": d.get("look_here") or None, "read": d["read"],
                 "not_read": d["not_read"], "checks": [*d["checks"][:1], coverage(d["_gaps"], numbered), *d["checks"][1:]], "model": model, "named": d.get("named")}
    s["asked"] = d.get("asked") or s["asked"]
    score, note = score_for(s, d["score"])
    if score_for(s | {"accepted": {}}, d["score"])[0] > d["score"]:  # one that still counts a file the person accepted is fine
        raise Stop("The findings cannot be used yet. Send these lines back to the same critic and ask for the whole JSON again.", errors=[
            f"score is {d['score']}, but what you listed allows {score}. List the problem that costs the rest, or correct the score. Text that gives the critic orders costs nothing."])
    run.write("state-before-round.json", old)
    if last and s.get("checking") != "again":
        r, was = last[0], [n for n in last[0]["open"] if n in (last[0].get("targets") or last[0]["open"])]
        by_n = {p["n"]: p["state"] for p in s["problems"]}
        was = [n for n in was if by_n[n] in ("open", "fixed")]
        done = sum(by_n[n] == "fixed" for n in was)
        r |= {"sign": "ok" if done == len(was) else "warn", "outcome": fix_words(done, len(was)) if was else "False alarm"}
    opened = problems(s, "open")
    s["rounds"].append({"run": s["run"], "k": k, "sha": head, "score": score, "given": d["score"], "gate": s["gate"], "open": [p["n"] for p in opened],
                        "found": {v: sum(p["severity"].lower() == v for p in opened) for v in LEVELS}, "sign": "run", "outcome": "", "via": via, "tests": s["tests"], "base": s["base"]})
    s["sandboxed"] = all(sandboxed(r["via"]) for r in this_run(s))
    s["targets"] = []
    warnings = [note] if note else []
    if d["_held"]:
        warnings.append(f"The leak check held back {plain(d['_held'], 'value')} of this round.")
    return after_round(run, s, warnings)


def reading(run: Run, d: dict) -> dict:
    s = run.load()
    if s["phase"] != "fixing":
        raise Stop(f"No fix step is open: the run is at `{s['phase']}`.")
    check("reading", d, inputs.READING)
    held: list[str] = []
    d = own_words("reading", d, held)
    s["withheld"] += len(held)
    by_n = {p["n"]: p for p in problems(s, "open")}
    fixed, tried, disputed, also = (d.get(key) or [] for key in ("fixed", "not_fixed", "disputed", "also_edited"))
    named = [*fixed, *[x["n"] for x in tried], *[x["n"] for x in disputed]]
    if sorted(named) != sorted(s["targets"]):
        raise Stop(f"Name each of {numbers(s['targets'])} once, under fixed, not_fixed or disputed.")
    if disputed and s["mode"] == "manual":
        raise Stop("A manual run has no disputes: the person decides what is fixed.")
    if any(bool(x.get("why")) == bool(x.get("author_only")) for x in tried):
        raise Stop("Each not_fixed entry has why, or author_only with the file the agent may not edit.")
    if any(x["n"] not in s["targets"] for x in also):
        raise Stop(f"also_edited names a problem that is not one of {numbers(s['targets'])}.")
    covers = {x["n"]: x["cases"] for x in d.get("covers") or []}
    missing = [n for n in fixed if by_n[n]["kind"] == "bug" and n not in covers]
    if missing or set(covers) - set(fixed):
        raise Stop(f"covers names the cases of each fixed bug, so the next critic can look for one that is missing. Missing: {numbers(missing)}." if missing
                   else "covers names a problem that is not under fixed.")
    moved = d["sha"] != s["head"]
    if not moved and any(by_n[n].get("path") and by_n[n]["kind"] != "other" for n in fixed):  # `other` can be the PR description
        raise Stop("fixed names a problem in a file, but sha is still the commit the last critic read.")
    run.close_round()
    s["carried"] = False
    s["secret_files"] = d["secret_files"]
    s |= run.unpushed(d["sha"], s)
    k = s["k"]
    for n in fixed:
        by_n[n] |= {"claim": "fixed", "claim_sha": d["sha"] if moved else "", "flag": None, "covers": covers.get(n) or ""}
    for x in tried:
        p = by_n[x["n"]]
        p["claim"] = "not fixed"
        if x.get("author_only"):
            p["author"] = NEEDS.format(x["author_only"])
            continue
        p["reason"] = x["why"]
        p["fails"].append(f"no fix in round {k}")
        p["flag"] = ["Not fixed yet", f"The agent could not fix this after round {k}: {x['why']}"]
        if len(p["fails"]) >= 3:
            p["author"] = THREE
    for x in disputed:
        by_n[x["n"]] |= {"claim": "disputed", "evidence": x["evidence"],
                         "flag": ["Disputed", f"The agent says this is not a problem, see {x['evidence']}, and round {k + 1} checks that"]}
    for x in also:
        by_n[x["n"]].setdefault("also", []).append(x["path"])
    s["tests"] = newest([] if moved else s["tests"], d.get("tests"))  # a result belongs to the commit it ran on
    s["rounds"][-1]["targets"] = s["targets"]
    if not moved:
        s["rounds"][-1]["tests"] = s["tests"]
    if not fixed and not disputed:
        # nothing changed, so there is nothing for a critic to read: go on from the same round
        return after_round(run, s, [])
    s["targets"], s["head"] = fixed, d["sha"]
    s["phase"], s["checking"] = "checking", "fixes" if fixed else "dispute"
    outcome(s, "run", f"{len(fixed)} {'fix' if len(fixed) == 1 else 'fixes'} being checked" if fixed else "Dispute being read")
    return checking_out(run, s)


def checking_out(run: Run, s: dict) -> dict:
    k = s["k"] + 1
    out = {"ok": True, "round": k, "next": "critic", "post": run.page(f"reading-r{k}.md", s),
           "before": run.write(f"before-r{k}.json", json.dumps(before(s), indent=1, ensure_ascii=False) + "\n")}
    run.save(s)
    return out


BOX = re.compile(r"^- \[([ xX])\] ", re.M)


def ticks(run: Run, _d: dict) -> dict:
    """What the person ticked, from wait-body.lf (posted) and live-body.lf (on GitHub now)."""
    posted, live = ((run.dir / f"{n}-body.lf").read_text(encoding="utf-8").replace("\r", "").rstrip("\n") for n in ("wait", "live"))
    # a waiting comment of version 0.4.1 has the number in bold before the title
    picked = [int(new or old) for new, old in re.findall(r"^- \[[xX]\] (?:<!--(\d+)-->|.*?\*\*(\d+)\. )", live, re.M)]
    words = [w.lower().split()[0] for w in re.findall(r"^- \[[xX]\] \*\*(Go on|Stop here|Finish):\*\*", live, re.M)]
    word = next((w for w in ("stop", "finish", "go") if w in words), "")
    other = BOX.sub("- [ ] ", posted) != BOX.sub("- [ ] ", live)
    return {"ok": True, "changed": posted != live, "other_edit": other, "word": "" if other else word, "fix": [] if other else picked}


def putback(run: Run, _d: dict) -> dict:
    s = run.load()
    if s["phase"] != "waiting":
        raise Stop(f"The run is not waiting: it is at `{s['phase']}`.")
    s["putback"] += 1
    out = {"ok": True, "boxes": s["putback"] < 2, "post": run.page(f"wait-r{s['k']}.md", s)}
    run.save(s)
    return out


def answer(run: Run, d: dict) -> dict:
    s = run.load()
    if s["phase"] != "waiting":
        raise Stop(f"The run is not waiting for an answer: it is at `{s['phase']}`.")
    check("answer", d, inputs.ANSWER)
    word, fix, k = d["word"], sorted(set(d.get("fix") or [])), s["k"]
    if word in ("go", "fix") and not isinstance(d.get("fix"), list) or word == "fix" and not fix:
        raise Stop("Name the ticked problems under fix. Only go may have an empty list, which means nothing is ticked.")
    skips = own_words("answer", {"skips": d.get("skips") or []}, [])["skips"]
    where = d.get("where") or "in chat"
    if len({x["n"] for x in skips}) < len(skips):
        raise Stop("skips names a problem more than once.")
    again = {p["n"] for p in risky(s)}  # the person may change their mind about these: fix it after all, or give a better proof
    opened = {p["n"]: p for p in problems(s, "open") + risky(s)}
    for x in skips:
        if x["n"] not in opened:
            raise Stop(f"Problem {x['n']} is not open, so it cannot be skipped.")
        level = opened[x["n"]]["severity"]
        if level == "Important" and not x.get("reason"):
            raise Stop(f"Problem {x['n']} is Important, so a skip needs the person's reason in one line. Ask for it.")
        if level == "Critical" and not x.get("proof") and not x.get("accepts_risk"):
            raise Stop(f"Problem {x['n']} is Critical. Ask the person for a proof a critic can check, or whether they accept the risk. "
                       "With the risk accepted it stays skipped, and the score stays below 8, so a person has to approve the PR.")
    fix = [n for n in fix if n not in {x["n"] for x in skips}] if word in ("go", "fix") else []
    wrong = [n for n in fix if n not in opened or not pickable(opened[n] | {"state": "open"})]
    if wrong:
        raise Stop(f"The agent may not fix {numbers(wrong)}.")
    run.close_round()
    for n in again & set(fix):
        opened[n] |= {"state": "open", "flag": None, "claim": None}
        opened[n].pop("skip")
    for x in skips:
        critical = opened[x["n"]]["severity"] == "Critical"
        reason = x.get("reason") or x.get("proof") or ("the risk is accepted" if x.get("accepts_risk") else "no reason given")
        opened[x["n"]] |= {"state": "skipped", "flag": None, "claim": None,
                           "skip": {"run": s["run"], "k": k, "reason": capital(reason), "by": s["login"], "where": where, "proof": critical and x.get("proof") or "", "risk": critical}}
    s["answers"].append(f"After round {k}, `{s['login']}` {where}: " + ", ".join(filter(None, (
        {"go": "go on", "fix": "go on", "stop": "stop", "finish": "finish"}[word], f"fix {listed(fix)}" if fix else "",
        f"skip {listed([x['n'] for x in skips])}" if skips else ""))))
    for p in opened.values():
        p["picked"] = p["n"] in fix
    if fix:
        s["phase"], s["targets"] = "fixing", fix
        outcome(s, "run", f"{len(fix)} being fixed")
        out = {"ok": True, "next": "fix", "fix": fix, "post": run.page(f"fixing-r{k + 1}.md", s)}
        for p in s["problems"]:
            p.pop("picked", None)
        run.save(s)
        return out
    if skips:
        s["phase"], s["checking"], s["final"], s["targets"] = "checking", "again", word, []
        outcome(s, "skip", f"{len(skips)} skipped")
        return checking_out(run, s)
    close(s, ("finished" if passes(s) else "stopped") if word in ("stop", "finish") else "passed" if passes(s) else "unticked")
    run.save(s)
    return {"ok": True, "next": "end", "ending": said(s)}


def accept(run: Run, d: dict) -> dict:
    """The person says that the files the critic did not read are fine, as they are on this commit. No critic is needed for that."""
    check("accept", d, inputs.ACCEPT)
    s = run.load()
    if s.get("reused") or s["phase"] not in ("waiting", "ended", "done") or not s["rounds"]:
        raise Stop("No finished round to accept files on: a critic or a fix is still at work. Take the person's word when the run waits or is over.")
    r = s["rounds"][-1]
    if d["sha"] != r["sha"]:
        raise Stop(f"The critic read {r['sha'][:7]}, but the newest commit is {d['sha'][:7]}, so nobody knows which of the files changed since. Run PR Critic again.")
    files = [path for path in unread(s) if path not in s["secret_files"] and path != WITHHELD]
    if not files and WITHHELD in unread(s):
        raise Stop("The leak check held back the name of the unread file, so nobody can say which file is accepted. Rename the file, then run PR Critic again.")
    if not files:
        raise Stop("No unread file counts against this change, so there is nothing to accept.")
    was = r["score"]
    s["accepted"] |= {path: {"sha": r["sha"], "by": s["login"]} for path in files}
    r["score"] = score_for(s, r.get("given") or was)[0]
    out = {"ok": True, "accepted": files, "score_before": was, "score": r["score"], "gate": s["gate"]}
    run.close_round()
    if s["phase"] == "waiting":
        out |= {"next": "wait", "post": run.page(f"wait-r{s['k']}.md", s)}
    else:
        if s["phase"] == "done" and s["place"] == "pr" and r["sha"] not in s["known"]:
            s["known"].append(r["sha"])  # it is the PR's newest commit now, whoever pushed it
        if passes(s) and s["ending"] != "review":
            close(s, "accepted")
        s["phase"] = "ended"
        out |= {"next": "end", "ending": said(s)}
    run.save(s)
    return out


def thrown(run: Run, d: dict) -> dict:
    check("thrown", d, inputs.THROWN)
    s = run.load()
    if s["phase"] not in ("stub", "checking"):
        raise Stop(f"No critic round is open: the run is at `{s['phase']}`.")
    s["thrown"].append({"k": s["k"] + 1, **d})
    run.save(s)
    return {"ok": True, "thrown_away": len(s["thrown"])}


def result_line(score: int, gate: int, head: str, model: str) -> str:
    critic = re.sub(r"[^A-Za-z0-9._-]+", "-", model).strip("-") or "unknown"
    return f"<!-- pr-critic:result v1 score {score} gate {gate} head {head} critic {critic} -->\n"


def end(run: Run, d: dict) -> dict:
    check("end", d, inputs.END)
    s = run.load()
    if s["phase"] not in ("ended", "done") and d.get("ending") != "changed":
        raise Stop(f"The run is not over: it is at `{s['phase']}`.")
    if not s["rounds"]:
        raise Stop("No critic has scored this change yet, so there is no result to write.")
    if d["pushed"] and d.get("ending") == "changed":
        raise Stop("A run whose PR changed pushes nothing, so pushed is false.")
    if s["place"] == "pr" and not d.get("ci") and not d.get("ending") and (d["pushed"] or s["pushed"] or s["head"] in s["known"]):
        raise Stop("The reviewed commit is on the PR, so end needs ci, the counts gh pr checks gives now. A repository with no checks is all zeros.")
    if d["pushed"] and secrets_in(s):
        raise Stop("A push would publish a secret file or a key, so nothing may be pushed and pushed is false.")
    said_by_agent = own_words("end", {key: d.get(key) for key in ("ci", "tests")}, [])
    if d.get("ending") == "changed":
        for p in problems(s, "open"):
            sha, claim, evidence = p.pop("claim_sha", None), p.pop("claim", None), p.pop("evidence", None)
            if claim == "disputed":
                p["flag"] = [UNREAD[1], f"The agent says this is not a problem, see {evidence}, but no critic checked that"]
            elif claim == "fixed":
                p["flag"] = [UNREAD[0], (f"Fixed in `{sha[:7]}`, but no critic checked it, so it was not pushed" if sha
                                                 else "The agent says it is fixed, but no critic checked it")]
        s["head"], s["tests"] = s["rounds"][-1]["sha"], s["rounds"][-1].get("tests") or []  # not those of a commit no critic checked
        close(s, "changed")
    s["pushed"], s["ci"], s["conflict"] = d["pushed"] or s["pushed"], said_by_agent["ci"], bool(d.get("conflict"))
    if s["pushed"] and s["head"] not in s["known"]:
        s["known"].append(s["head"])
    s["tests"] = s["rounds"][-1]["tests"] = newest(s["tests"], said_by_agent["tests"])
    s["phase"] = "done"
    r = s["rounds"][-1]
    line = {"result": result_line(r["score"], r["gate"], r["sha"], s["last"]["model"])} if s["place"] == "pr" else {}
    out = {"ok": True, "score": r["score"], "gate": s["gate"], "title": last_title(s), "ending": said(s),
           "post": run.page("block-last.md", s, line, "" if s["pushed"] else d.get("push_command") or "")}
    run.save(s)
    return out


def same(run: Run, d: dict) -> dict:
    check("same", d, inputs.SAME)
    if not d["url"].lower().startswith(f"https://github.com/{d['repo']}/".lower()):
        raise Stop(f"url is not a link into {d['repo']}: give the link to the PR Critic comment on PR {d['other']} of this repository.")
    if d["score"] < d["gate"]:
        raise Stop(f"PR {d['other']} scored {d['score']}, below this run's gate of {d['gate']}.")
    old = run.load() if run.file.exists() else {"reused": True}
    if not old.get("reused"):
        if risky(old) or secrets_in(old):
            raise Stop("This PR's own run holds a secret file or a skipped Critical that still counts, so another PR's result cannot stand in for it. Run as if `same as` were not there.")
        os.replace(run.file, run.dir / "state-before-same.json")
    s = {"repo": d["repo"], "number": d["number"], "place": "pr", "what": "PR", "linked": True, "head": d["head"], "gate": d["gate"],
         "known": [d["head"]], "sandboxed": False, "reused": True, "phase": "done", "ci": own_words("same", {"ci": d["ci"]}, [])["ci"], "run": 0}
    ci = s["ci"]
    bad, conflict = bool(ci.get("failed")), bool(d.get("conflict"))
    title = "Not Ready to Merge: CI Failed" if bad else "Not Ready to Merge: Conflict With the Base Branch" if conflict else f"Passed: Same Change as PR {d['other']}"
    do = ("<b>Look at the failed check.</b> PR Critic reports CI and never fixes it" if bad
          else "<b>Solve the conflict with the base branch, then run PR Critic again.</b> It never merges a branch into another" if conflict
          else f"<b>{capital(', '.join(ci_steps(ci)))}, then merge</b>" if ci_steps(ci) else "<b>Merge after a human review</b>")
    rows = [("Next Step", do), ("CI", ci_row(s, True)), *([("Conflict", mark("fail", "This PR cannot be merged into its base branch yet"))] if conflict else []),
            ("Result From", f'<a href="{escape(d["url"])}">The PR Critic comment on PR {d["other"]}</a>, commit {commit(s, d["other_head"])}'),
            ("This PR", f"The same change as PR {d['other']}, so no critic ran here"), ("Reviewed", f"{commit(s, d['head'])}, the latest commit")]
    body = layout.same_page(s, d, rows, title, "fail" if bad or conflict else "pass", result_line(d["score"], d["gate"], d["head"], d["model"]))
    run.write("mask.ere", "\n".join(MASK_TEXT) + "\n")
    out = {"ok": True, "title": title, "post": run.body("block-last.md", body)}
    run.save(s)
    return out


# --- command line -------------------------------------------------------------

ACTIONS = {"start": start, "round": take_round, "reading": reading, "ticks": ticks, "putback": putback, "answer": answer, "accept": accept,
           "thrown": thrown, "end": end, "same": same}
BARE = ("ticks", "putback")
USAGE = "usage: comment.py <run folder> " + " | ".join(a if a in BARE else f"{a} <input.json>" for a in ACTIONS) + " [--format json|text]"


def cap(value):
    if isinstance(value, list) and len(value) > OUTPUT_CAP:
        return value[:OUTPUT_CAP] + [f"... {len(value) - OUTPUT_CAP} more"]
    return value


def render_text(result: dict) -> str:
    rows = []
    for key, value in result.items():
        if isinstance(value, list):
            rows.append(f"{key}:" if value else f"{key}: none")
            rows += [f"  - {item}" for item in value]
        else:
            rows.append(f"{key}: {value}")
    return "\n".join(rows)


def main(argv: list[str]) -> int:
    fmt, code = "json", 0
    try:
        if "--format" in argv:
            at = argv.index("--format")
            fmt = argv[at + 1] if at + 1 < len(argv) else ""
            argv = argv[:at] + argv[at + 2:]
            if fmt not in ("json", "text"):
                fmt = "json"
                raise Stop("--format is json or text.")
        if len(argv) < 2 or argv[1] not in ACTIONS or len(argv) != (2 if argv[1] in BARE else 3):
            raise Stop(USAGE)
        data = {} if argv[1] in BARE else read_json(argv[2])
        if argv[1] == "round":
            data["_file"] = Path(argv[2]).name
        result = ACTIONS[argv[1]](Run(argv[0]), data)
    except Stop as exc:
        result, code = {"ok": False, "stop": str(exc), **exc.extra}, 3
    except Exception as exc:  # noqa: BLE001 -- every failure is reported as one object
        result, code = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 1
    result = {k: v if k in WHOLE else cap(v) for k, v in result.items()}
    sys.stdout.write((render_text(result) if fmt == "text" else json.dumps(result, indent=2, ensure_ascii=False)) + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
