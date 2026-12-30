"""inputs.py: refuses a wrong input before it can reach the run's state. Standard library only.

`comment.py` hands every JSON file it is given to this one first. Each action has a shape: the
keys it takes, what each may hold, and which may be left out (`key?`). A key the shape does not
name is refused too, because a misspelled one would otherwise look like "nothing found".

A refusal names the field, never what it held: a refused text can still carry a secret.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable, NamedTuple

from layout import LEVELS, listed, numbers

TEXT_MAX = 320    # characters of one value; a longer one is no longer one short point
TITLE_MAX = 120
DIFF_MAX = 16     # lines of a suggested change
CHECKS_MAX = 12
NO_DIFF = re.compile(r"(^|/)(\.|Dockerfile|Containerfile|Makefile|Jenkinsfile)[^/]*$"
                     r"|\.(ya?ml|jsonc?|json5|toml|ini|cfg|conf|config|env|properties|tf|tfvars|tfstate|hcl|xml|plist|lock|pem|key|crt|cert)$", re.I)
COVERAGE = "Test Coverage"  # the check the script writes itself, from `behaviours`
MUST_CHECK = ("PR Description", "Other Places", "Environment", "Secrets", "Hidden Instructions")
ROWS = {  # the labels a critic may give, by kind
    "bug": ("When", "Now", "Should Be", "Impact", "Cause", "Fix", "Test"),
    "test": ("Not Tested", "Proof", "Impact", "Test", "Expected"),
    "note": ("Impact", "Cause", "Optional", "On Purpose"),
}
OPEN_WORDS = ("not fixed", "partly", "open", "dispute rejected", "came back")  # the problem is there


class Stop(Exception):
    """The input or the moment is wrong: exit 3 with a reason."""

    def __init__(self, reason: str, **extra) -> None:
        super().__init__(reason)
        self.extra = extra


# --- what one value may be ----------------------------------------------------

class Rule(NamedTuple):
    fits: Callable[[object], bool]
    say: str


def words(pattern: str, say: str) -> Rule:
    return Rule(lambda v: isinstance(v, str) and re.fullmatch(pattern, v) is not None, say)


def text(limit: int = TEXT_MAX) -> Rule:
    return Rule(lambda v: isinstance(v, str) and 0 < len(v.strip()) and len(v) <= limit, f"one short point in words, at most {limit} characters")


def whole(low: int, high: int | None = None) -> Rule:
    return Rule(lambda v: type(v) is int and v >= low and (high is None or v <= high),
                f"a whole number from {low} " + (f"to {high}" if high else "up"))


def one_of(*values: str) -> Rule:
    return Rule(lambda v: isinstance(v, str) and v in values, listed([f'"{v}"' for v in values], "or"))


def is_path(v: object) -> bool:
    return (isinstance(v, str) and v == v.strip() != "" and not re.search(r"^~?/|^[A-Za-z]:|[\\\n]", v)
            and not {".", ".."} & set(v.split("/")))


def is_lines(v: object) -> bool:
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", str(v)) if type(v) in (int, str) else None
    return bool(m) and int(m[1]) <= int(m[2] or m[1])


SHORT, NUMBER, COUNT, SCORE = text(), whole(1), whole(0), whole(1, 10)
FLAG = Rule(lambda v: isinstance(v, bool), "true or false")
SHA = words(r"[0-9a-f]{40}", "the full 40-character sha")
PATH = Rule(is_path, 'a path from the repository root, written with "/"')
LINES = Rule(is_lines, '"57" or "57-61"')
BRANCH = words(r"[A-Za-z0-9._/-]+", "a branch name of A-Z a-z 0-9 . _ / -")
LABELS = Rule(lambda v: isinstance(v, dict), "an object of row label and text")
VIA = one_of("subagent", "by hand", "codex exec", "claude -p", "gemini")
ASKED = {"model": text(80), "why": SHORT}
CI = {"passed": COUNT, "failed": COUNT, "running?": COUNT, "not_started": COUNT, "why?": SHORT}
TESTS = [{"cmd": SHORT, "ok": FLAG}]
SPOT = {"path?": PATH, "lines?": LINES, "place?": SHORT}
RULES = {  # what can decide in Severity And Score, and the level it gives; a Note names none
    "lasting harm": "Critical", "works for nobody": "Critical", "cannot do it": "Important", "not told": "Important", "possible key": "Important",
    "anything else": "Minor", "missing test": "Minor", "developer text": "Minor",
}
KEY_RULES = ("lasting harm", "possible key")  # a key or a password that works, and one that only may
JUDGED = {"who?": SHORT, "rule?": one_of(*RULES)}

# --- the shape of every input; `key?` may be left out, null or empty ----------

START = {
    "repo": words(r"[\w. -]+(/[\w.-]+)?", '"<owner>/<repo>"'), "place": one_of("pr", "issue", "file"), "number?": NUMBER,
    "branch": BRANCH, "base": BRANCH, "login?": words(r"[\w-]+(\[bot\])?", "a GitHub login"), "head": SHA,
    "pr_head?": words(r"[0-9a-f]{40}|none", 'the full 40-character sha, or "none"'), "gate": whole(2, 10), "cap?": NUMBER,
    "fix?": one_of("all", "important", "critical", "none"), "mode": one_of("auto", "manual", "review only"),
    "run_id": words(r"[\w-]{1,40}", "the run id"), "via": VIA, "secret_files": [PATH], "model?": text(80), "command?": SHORT,
    "ignored?": SHORT, "asked?": ASKED, "linked?": FLAG, "conflict?": FLAG, "ci_failed?": [text(80)],
    "earlier?": {"issue": NUMBER, "score": SCORE, "sha": words(r"[0-9a-f]{7,40}", "a commit sha")},
}
READING = {
    "sha": SHA, "secret_files": [PATH], "fixed?": [NUMBER], "not_fixed?": [{"n": NUMBER, "why?": SHORT, "author_only?": PATH}],
    "disputed?": [{"n": NUMBER, "evidence": SHORT}], "also_edited?": [{"n": NUMBER, "path": PATH}], "tests?": TESTS,
    "covers?": [{"n": NUMBER, "cases": SHORT}],
}
ANSWER = {
    "word": one_of("go", "fix", "stop", "finish"), "fix?": [NUMBER], "skips?": [{"n": NUMBER, "reason?": SHORT, "proof?": SHORT, "accepts_risk?": FLAG}],
    "where?": one_of("in chat", "on the PR comment", "with 👎 on the PR comment"),
}
ACCEPT = {"sha": SHA}
THROWN = {"got": text(80), "own": text(80)}
END = {"pushed": FLAG, "ci?": CI, "tests?": TESTS, "push_command?": SHORT, "ending?": one_of("changed"), "conflict?": FLAG}
SAME = {
    "repo": START["repo"], "number": NUMBER, "other": NUMBER, "url": words(r"https://github\.com/[\w./#-]+", "the link to the other PR's comment"),
    "score": SCORE, "gate": whole(2, 10), "head": SHA, "base": SHA, "other_head": SHA, "other_base": SHA, "files": COUNT, "added": COUNT,
    "removed": COUNT, "model": text(80), "conflict?": FLAG, "differ?": [{"path": PATH, "lines": NUMBER}], "ci": CI,
}
COMMIT = words(r"[0-9a-f]{7,40}", "a commit sha")
NOTE = {"title": text(TITLE_MAX), "rows": LABELS, "before?": FLAG, **SPOT}
PROBLEM = {
    "title?": text(TITLE_MAX), "kind": one_of("bug", "test", "other", "secret", "steering"), "rows?": LABELS,
    "diff?": text(20000), "author_only?": PATH, "key?": FLAG, "commit?": COMMIT, **JUDGED, **SPOT,
}
VERDICT = {
    "n": NUMBER, "now": one_of("fixed", "dropped", *OPEN_WORDS), "seen?": SHORT, "impact?": SHORT, "fix?": SHORT, "result?": SHORT, "why?": SHORT,
    "title?": text(TITLE_MAX), "rows?": LABELS, "diff?": text(20000), "path?": PATH, "lines?": LINES, "commit?": COMMIT, **JUDGED,
}
BEHAVIOUR = {"what": SHORT, "path": PATH, "lines?": LINES, "test?": SHORT, "reported?": SHORT}
FINDINGS = {
    "model": text(80), "score": SCORE, "about": SHORT, "summary?": SHORT, "look_here?": {"what": SHORT, "why": SHORT, "do": SHORT},
    "read": {"files": COUNT, "of": COUNT, "added": COUNT}, "not_read": [{"path": PATH, "reason": SHORT, "reviewable": FLAG}],
    "checks": [{"name": words(r"\w[\w /-]{0,39}", "a short name of letters, digits and spaces"), "state": one_of("ok", "warn", "fail", "skip"), "text": SHORT}],
    "behaviours": [BEHAVIOUR], "checked": [VERDICT], "problems": [PROBLEM], "notes": [NOTE], "notes_gone": [words(r"N\d+", 'a Note\'s number, such as "N1"')],
    "named?": one_of("flag", "inherited"), "via?": VIA, "asked?": ASKED,
}


# --- checking -----------------------------------------------------------------

def at(where: str, name: str) -> str:
    return f"{where}, {name}" if where else name


def shape(errors: list[str], where: str, value, want) -> bool:
    """Compare one value with its shape; False when it added an error."""
    was = len(errors)
    if isinstance(want, Rule):
        if not want.fits(value):
            errors.append(f"{where} is {want.say}.")
    elif isinstance(want, list):
        if not isinstance(value, list):
            errors.append(f"{where} is a list, empty when there is nothing.")
        else:
            for i, item in enumerate(value, 1):
                shape(errors, f"{where} entry {i}", item, want[0])
    elif not isinstance(value, dict):
        errors.append(f"{where or 'the file'} is an object with {listed([k.rstrip('?') for k in want])}.")
    else:
        names = [k.rstrip("?") for k in want]
        errors += [f'{at(where, "")}"{str(k)[:40]}" is not a key here; use {", ".join(names)}.' for k in value if k not in names]
        for key, inner in want.items():
            name = key.rstrip("?")
            got = value.get(name)
            if got is None or got == "" and key.endswith("?"):
                if not key.endswith("?"):
                    errors.append(f"{at(where, name)} is missing.")
            else:
                shape(errors, at(where, name), got, inner)
    return len(errors) == was


def check(name: str, d: dict, want: dict) -> dict:
    errors: list[str] = []
    if not shape(errors, "", d, want):
        raise Stop(f"The input of {name} cannot be used. Correct these lines and run it again.", errors=errors)
    return d


def read_json(path: str | Path) -> dict:
    def once(pairs: list[tuple]) -> dict:
        names = [k for k, _ in pairs]
        twice = next((k for k in names if names.count(k) > 1), None)
        if twice is not None:  # json would keep the last one and lose the rest
            raise Stop(f'{Path(path).name} has the key "{twice[:40]}" twice in one object.')
        return dict(pairs)

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=once)
    except FileNotFoundError:
        raise Stop(f"{path} does not exist.") from None
    except json.JSONDecodeError as exc:
        raise Stop(f"{Path(path).name} is not valid JSON: {exc.msg} at line {exc.lineno}, column {exc.colno}.") from None
    if not isinstance(data, dict):
        raise Stop(f"{Path(path).name} must hold one JSON object.")
    return data


# --- the critic's findings ----------------------------------------------------

MUST = {"test": ("Not Tested", "Impact", "Test"), "note": (), "secret": (), "bug": ("When", "Impact", "Cause", "Fix")}


def level(x: dict) -> str:
    """The severity that follows from the rule the critic names. The critic never names one itself."""
    return RULES[x["rule"]]


def check_answers(errors: list[str], where: str, x: dict, kind: str) -> bool:
    """Whether the problem names a rule that a problem of its kind can have."""
    was, rule = len(errors), x.get("rule")
    if not x.get("who"):
        errors.append(f"{where}, who is missing: one sentence on what someone does, and what happens to them because of this.")
    if not rule:
        errors.append(f"{where}, rule is missing: name what decided in Severity And Score, {JUDGED['rule?'].say}. "
                      "When a Note line decided, it is no problem: list it under notes.")
    elif (rule == "missing test") != (kind == "test"):
        errors.append(f'{where}: "missing test" is the rule of every problem of the kind test, and of no other. When the code is wrong today, that is a bug.')
    elif rule == "developer text" and kind != "other":
        errors.append(f'{where}: "developer text" is only for the kind other.')
    elif rule == "possible key" and not x.get("key"):
        errors.append(f'{where}: "possible key" is only for a value that may be a real key or password, with key true.')
    elif x.get("key") and rule not in KEY_RULES:
        errors.append(f"{where}: the rule of a key is {one_of(*KEY_RULES).say}.")
    return len(errors) == was


def check_rows(errors: list[str], where: str, rows: dict, kind: str) -> None:
    order = ROWS.get(kind, ROWS["bug"])
    errors += [f"{where}: the {label} row is missing." for label in MUST.get(kind, ("Impact", "Fix")) if not rows.get(label)]
    if kind == "note" and not any(rows.values()):
        errors.append(f"{where}: rows needs at least one of {listed(order)}.")
    for label, value in rows.items():
        if label not in order:
            errors.append(f'{where}: "{str(label)[:40]}" is not a row here; use {", ".join(order)}.')
        elif value is not None and value != "":
            shape(errors, f"{where}, {label}", value, SHORT)


def check_diff(errors: list[str], where: str, diff: str | None, path: str | None) -> None:
    if diff and (not path or NO_DIFF.search(path)):
        errors.append(f"{where}: a diff is only for a source file, never a config, env, YAML, JSON or TOML file. Describe the change in Fix.")
    elif diff and len(diff.strip("\n").splitlines()) > DIFF_MAX:
        errors.append(f"{where}: a diff has at most {DIFF_MAX} lines, show only the lines that matter.")


def check_verdict(errors: list[str], c: dict, p: dict, s: dict) -> None:
    """One entry of `checked` against the problem it is about."""
    where, now, state = f"checked, problem {p['n']}", c["now"], p["state"]
    if state == "dropped" and now != "dropped":
        errors.append(f"{where}: it was dropped, so list it under problems as a new one when it is there after all.")
    if now == "came back" and state != "fixed":
        errors.append(f"{where}: only a fixed problem can come back.")
    if now == "dispute rejected" and p.get("claim") != "disputed":
        errors.append(f"{where}: the agent did not dispute it.")
    judged = proved(p) and now != "fixed"
    if (judged or now in ("dropped", "dispute rejected")) and not c.get("why"):
        errors.append(f"{where}, why is missing.")
    if p.get("inside") and now in OPEN_WORDS and any(c.get(k) for k in ("path", "lines", "commit")):
        no_value(errors, where, {k: c.get(k) or p.get(k) for k in ("path", "lines")}, s)
    if now == "fixed" and p["n"] in s.get("blocked", []) and p.get("path") not in s["secret_files"]:
        errors.append(f"{where}: a commit that is not pushed yet still holds it, and a push would publish it, so it stays open. When it is no secret, drop it. When its place was wrong, drop it and list it again with the right one.")
    elif now in ("fixed", "dropped") and p["kind"] == "secret" and p.get("path") in s["secret_files"]:
        errors.append(f"{where}: the secret file is still in the diff, or in a commit that is not pushed yet, so it stays open.")
    if now == "fixed" and state != "fixed":
        errors += [f"{where}, {key} is missing." for key in ("fix", "result") if not c.get(key)]
        seen = c.get("seen") or ""
        in_file = p.get("path") and p["kind"] != "other"  # `other` can be the PR description, checked against a line
        if not seen or in_file and not re.search(r"[^\s]:\d+|\S (was |is )?(deleted|removed)$", seen):
            errors.append(f'{where}: a fixed problem needs seen, the path:line where the fix stands now, or "<path> deleted".')
    if now == "partly" and state == "open" and not c.get("rows"):
        errors.append(f"{where}: partly needs new rows, for what is left.")
    if c.get("rows"):
        check_rows(errors, where, c["rows"], p["kind"])
    check_diff(errors, where, c.get("diff"), c.get("path") or p.get("path"))
    # a problem that version 0.5.3 or an older one listed does not say whether it is a key
    is_key = p["key"] if "key" in p else p["kind"] == "bug" and c.get("rule") == "possible key"
    if moves(c, p) and check_answers(errors, where, c | {"key": is_key}, p["kind"]):
        if LEVELS.index(level(c).lower()) > LEVELS.index(p["severity"].lower()) and not c.get("why"):
            errors.append(f"{where}: a lower severity needs why, shown to the people who read the comment.")


def no_value(errors: list[str], where: str, x: dict, s: dict) -> None:
    if s.get("keys", {}).get(f"{x.get('path')}:{x.get('lines')}", x) is None:
        errors.append(f"{where}: nothing at {x['path']}:{x['lines']} could be a key or a password. Give the line its value stands on, with commit when that is an older one.")


def moves(c: dict, p: dict) -> bool:
    """A verdict that names a rule again, on a problem whose level the rule decides."""
    return bool(c.get("rule")) and c["now"] in OPEN_WORDS and p["kind"] not in ("secret", "steering")


def proved(p: dict) -> bool:
    """A Critical the person skipped with a proof."""
    return p["state"] == "skipped" and bool((p.get("skip") or {}).get("proof"))


def proof_waits(p: dict, head: str) -> bool:
    """No critic has judged the proof on this commit yet: a new commit can take away what it points at."""
    return proved(p) and (p["skip"].get("judged") or {}).get("sha") != head


def reported_by(b: dict, d: dict, s: dict) -> tuple[str, object] | None:
    """What reports a behaviour without a test: a new problem or Note by its place in the report, or an earlier one by its number."""
    name = " ".join((b.get("reported") or "").split())
    for kind in ("problems", "notes"):
        for i, x in enumerate(d[kind]):
            if name and " ".join((x.get("title") or "").split()) == name:
                return kind, i
    gone = {c["n"] for c in d["checked"] if c["now"] in ("fixed", "dropped")}
    back = {c["n"] for c in d["checked"] if c["now"] in OPEN_WORDS}
    if any(str(p["n"]) == name for p in s["problems"] if p["n"] not in gone and (p["state"] in ("open", "skipped") or p["n"] in back)):
        return "earlier", int(name)
    if any(x["n"] == name for x in s["notes"] if name not in d["notes_gone"]):
        return "notes", name
    return None


def check_behaviours(errors: list[str], d: dict, s: dict) -> None:
    """Every changed behaviour has a test, or something in the report says that it has none."""
    for i, b in enumerate(d["behaviours"], 1):
        where = f"behaviours entry {i}"
        if bool(b.get("test")) == bool(b.get("reported")):
            errors.append(f"{where}: give test, the test that would fail without it, or reported, the problem or Note that says there is none. One of the two, never both.")
        elif b.get("reported") and not reported_by(b, d, s):
            errors.append(f"{where}: reported names nothing in this report. Give the exact title of a problem or a Note in it, or the number of an earlier one that still holds. "
                          "When nothing reports the missing test yet, add the problem or the Note.")


def check_findings(d: dict, s: dict) -> list[str]:
    """Everything that would make the findings impossible to merge or show."""
    e: list[str] = []
    fine = {}
    for key, want in FINDINGS.items():
        fine[key.rstrip("?")] = shape(e, "", {k: v for k, v in d.items() if k == key.rstrip("?")}, {key: want})
    names = [key.rstrip("?") for key in FINDINGS]
    e += [f'"{str(k)[:40]}" is not a key here; use {", ".join(names)}.' for k in d if k not in names]
    if fine["checks"]:
        got = [c["name"] for c in d["checks"]]
        e += [f'checks has no "{name}" row.' for name in MUST_CHECK
              if name not in got and not (name == "PR Description" and "Commit Messages" in got)]
        if COVERAGE in got:
            e.append(f'checks: the script writes the "{COVERAGE}" row from behaviours, so leave it out.')
        if len(got) > CHECKS_MAX:
            e.append(f"checks has at most {CHECKS_MAX} rows.")
    if fine["read"] and fine["not_read"]:
        read, missed = d["read"], sum(x["reviewable"] for x in d["not_read"])
        if read["of"] - read["files"] != missed:
            e.append(f"read says {read['files']} of {read['of']} files, but not_read marks {missed} as reviewable.")
    if fine["checked"]:
        known, seen = {p["n"]: p for p in s["problems"]}, [c["n"] for c in d["checked"]]
        twice = sorted({n for n in seen if seen.count(n) > 1})
        if twice:
            e.append(f"checked names {numbers(twice)} more than once: one verdict each.")
        for c in d["checked"]:
            if c["n"] in known:
                check_verdict(e, c, known[c["n"]], s)
            else:
                e.append(f"checked: there is no problem {c['n']}.")
        silent = [p["n"] for p in s["problems"] if p["state"] == "open" and p["n"] not in seen]
        if silent:
            e.append(f"checked says nothing about {numbers(silent)}: every open problem needs a verdict on this commit.")
        unjudged = [p["n"] for p in s["problems"] if proof_waits(p, s["head"]) and p["n"] not in seen]
        if unjudged:
            e.append(f"checked says nothing about {numbers(unjudged)}: the person skipped it with a proof. Check the proof: "
                     "dropped when it holds, open when it does not, with why.")
    if fine["problems"]:
        for i, p in enumerate(d["problems"], 1):
            where = f"problems entry {i}"
            if p["kind"] != "secret" and not p.get("title"):  # the script words that one itself
                e.append(f"{where}, title is missing.")
            if p["kind"] == "secret" and p.get("lines") and p.get("path") not in s["secret_files"]:
                e.append(f"{where}: secret is for a whole file that holds secrets. A key or password written in another file is a bug, without its value: "
                         "key is true, and rule is \"lasting harm\" when it works, \"possible key\" when it only may be real.")
            if p.get("key") and not (p["kind"] == "bug" and p.get("path") and p.get("lines")):
                e.append(f"{where}: a key is a bug with path and lines.")
            elif p.get("key"):
                no_value(e, where, p, s)
            if p["kind"] not in ("secret", "steering"):
                check_answers(e, where, p, p["kind"])
            check_rows(e, where, p.get("rows") or {}, p["kind"])
            check_diff(e, where, p.get("diff"), p.get("path"))
            if not p.get("path") and (p["kind"] == "secret" or not p.get("place")):
                e.append(f"{where}: give path and lines" + ("." if p["kind"] == "secret" else ", or place when it is not in a file."))
    if fine["notes"]:
        for i, x in enumerate(d["notes"], 1):
            check_rows(e, f"notes entry {i}", x["rows"], "note")
    if all(fine[key] for key in ("behaviours", "problems", "notes", "checked", "notes_gone")):
        check_behaviours(e, d, s)
    if fine["notes_gone"]:
        e += [f"notes_gone: there is no Note {n}." for n in d["notes_gone"] if n not in {x["n"] for x in s["notes"]}]
    if fine["problems"] and fine["checked"] and not d.get("summary") and (d["problems"] or any(c["now"] in OPEN_WORDS for c in d["checked"])):
        e.append("summary is missing: say in one short phrase what is open.")
    return e
