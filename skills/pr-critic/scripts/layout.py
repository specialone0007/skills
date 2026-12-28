"""layout.py: draws the PR Critic comment from the run's state. Standard library only.

`comment.py` owns the state and every rule about it; this file only turns that state into
the Markdown and HTML GitHub shows. GitHub drops CSS from a comment, so the layout uses
tables, `<details>`, `<picture>` and spaces, nothing else.

Five GitHub habits shape the markup:
- an empty `<tr></tr>` between two rows keeps every row on the same background;
- an image does not count toward the width of a `nowrap` cell, so `room()` adds spaces for it;
- a table inside a cell, or a long line of code, makes the whole table scroll sideways, so labels
  stand above their text and `diff_box()` wraps its lines;
- a list item with a box works inside a cell when a blank line stands on both sides of it;
- `#` before a number, or `@` before a name, links an issue or notifies a person, so both
  are written inside `<code>`, the `#` as `&#x23;`.
"""

from __future__ import annotations

import html
import re
import textwrap
from urllib.parse import quote

IMAGES = "https://raw.githubusercontent.com/specialone0007/skills/main/assets/pr-critic"
GUIDE = "https://github.com/specialone0007/skills#pr-critic"
START, END = "<!-- pr-critic:start -->", "<!-- pr-critic:end -->"
WITHHELD = "(withheld by the leak check)"
LIMIT = 65000  # GitHub refuses a comment above 65,536 characters
MOST = 100     # problems of one list in the shortest form

SP = "&nbsp;"
GAP = SP * 2
SEP = "&nbsp;&nbsp;·&nbsp; "
LEVELS = ("critical", "important", "minor")
ALT = {"ok": "✓", "fail": "✗", "warn": "!", "run": "…", "wait": "Ⅱ", "skip": "–"}
RING = {"pass": "passed", "fail": "not passed", "run": "in progress", "wait": "waiting for an answer"}
WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")

# Width in pixels of each letter in GitHub's 14px text on Windows. Cells are padded to one width
# with it, so the columns of every table on the page start at the same place.
WIDTH = {
    "a": 7.12, "b": 8.23, "c": 6.47, "d": 8.24, "e": 7.32, "f": 4.38, "g": 8.24, "h": 7.92, "i": 3.39,
    "j": 3.39, "k": 6.96, "l": 3.39, "m": 12.06, "n": 7.92, "o": 8.2, "p": 8.23, "q": 8.24, "r": 4.87,
    "s": 5.94, "t": 4.74, "u": 7.92, "v": 6.71, "w": 10.12, "x": 6.43, "y": 6.77, "z": 6.33, "A": 9.03,
    "B": 8.03, "C": 8.67, "D": 9.82, "E": 7.08, "F": 6.84, "G": 9.6, "H": 9.94, "I": 3.73, "J": 5.0,
    "K": 8.12, "L": 6.59, "M": 12.57, "N": 10.47, "O": 10.55, "P": 7.84, "Q": 10.55, "R": 8.37, "S": 7.44,
    "T": 7.34, "U": 9.62, "V": 8.7, "W": 13.08, "X": 8.26, "Y": 7.74, "Z": 7.98, " ": 3.84, ":": 3.04,
    ".": 3.04, "-": 5.6, "_": 5.81, "/": 5.46, "[": 4.22, "]": 4.22, "…": 10.26,
}
DIGIT_WIDTH = 7.55
NBSP_WIDTH = 3.84


# --- text ---------------------------------------------------------------------

def plain(n: int, noun: str) -> str:
    """`1 problem`, `3 problems`; a noun of several words takes the s on the last one."""
    return f"{n} {noun}" + ("" if n == 1 else "s")


def listed(items: list, word: str = "and") -> str:
    items = [str(i) for i in items] or [""]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + f" {word} " + items[-1]


def some(items: list, most: int) -> str:
    """The list, cut after `most` items, so a long one never fills the comment."""
    return listed(items) if len(items) <= most + 1 else ", ".join(str(i) for i in items[:most]) + f" and {len(items) - most} more"


def numbers(ns: list[int]) -> str:
    return ("problem " if len(ns) == 1 else "problems ") + listed(ns)


def every(n: int) -> str:
    """How a sentence names all of n things: `the problem`, `both`, `all three`."""
    return "the problem" if n == 1 else "both" if n == 2 else f"all {WORDS[n] if n < len(WORDS) else n}"


def escape(text: str) -> str:
    return re.sub(r"#(?=\d)", "&#x23;", html.escape(text))


# what GitHub turns into a link, a notification or a reference on its own, even inside HTML
LIVE = re.compile(r"""((?:https?://|www\.)[^\s<>()]*[^\s<>().,;:!?'"]|[\w./-]*#\d+|\bGH-\d+|(?<![\w/.])@[A-Za-z0-9][\w/-]*)""", re.I)


def rich(text: str) -> str:
    """Text from the critic or the agent as safe HTML: code spans kept, everything else literal."""
    out = []
    for k, part in enumerate(re.split(r"`([^`]+)`", " ".join(str(text).split()))):
        if k % 2:
            out.append(f"<code>{escape(part)}</code>")
        else:
            out += [f"<code>{escape(x)}</code>" if i % 2 else escape(x) for i, x in enumerate(LIVE.split(part))]
    return "".join(out)


def signs(html_text: str) -> str:
    """Markdown's special signs as entities, outside the tags."""
    return "".join(p if p.startswith("<") else re.sub(r"[*_\[\]~`|\\]", lambda m: f"&#x{ord(m[0]):x};", p)
                   for p in re.split(r"(<[^>]*>)", html_text))


def lower(text: str) -> str:
    return text[:1].lower() + text[1:]


def capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def stop(html_text: str) -> str:
    """The text as a sentence. The critic writes its values without a full stop."""
    return html_text + ("" if not html_text or html_text[-1] in ".!?" else ".")


# --- pictures -----------------------------------------------------------------

def picture(name: str, alt: str, height: int, extra: str = ' align="absmiddle"', width: str = "") -> str:
    return (f'<picture><source media="(prefers-color-scheme: dark)" srcset="{IMAGES}/{name}-dark.svg">'
            f'<img src="{IMAGES}/{name}.svg" alt="{alt}"{width} height="{height}"{extra}></picture>')


def dot(level: str, alt: str = "") -> str:
    return picture(f"dot-{level}", alt, 13)


def icon(kind: str, alt: str | None = None) -> str:
    return picture(f"is-{kind}", ALT[kind] if alt is None else alt, 13)


def mark(kind: str, text: str) -> str:
    return f"{icon(kind)}&nbsp; {text}"


def ring(score, kind: str) -> str:
    name = "none" if score is None else score
    alt = ("Not scored yet, " if score is None else f"Score {score} out of 10, ") + RING[kind]
    return picture(f"score-{name}-{kind}", alt, 120, "", ' width="112"')


def room(text: str) -> str:
    spaces = sum(-(-int(h) // 4) for h in re.findall(r'<img[^>]*? height="(\d+)"', text))
    return text + SP * spaces


# --- tables -------------------------------------------------------------------

def wide(text: str) -> float:
    return sum(DIGIT_WIDTH if c.isdigit() else WIDTH.get(c, 8) for c in text)


def fill(px: float) -> str:
    return SP * max(0, round(px / NBSP_WIDTH))


def table(names: list[str], rows: list[str]) -> str:
    """One table of the page. The column that holds the text is kept wide enough for a phone."""
    heads = "".join(f'<th align="left" nowrap>{x}{fill(200 - wide(x)) if x in ("Problem", "Note", "Summary") else ""}</th>' for x in names)
    return "<table>" + "<tr></tr>".join([f"<tr>{heads}</tr>", *rows]) + "</table>"


def cell(text: str, main: bool = False) -> str:
    size = 'width="2000"' if main else "nowrap"
    return f'<td {size} valign="top">{text}</td>'


def opened(line: str, body: str) -> str:
    """A line that opens on a click. Nothing on the page is ever open from the start."""
    return f"<details><summary>{line}</summary><p></p>{body}</details>" if body else line


def labelled(parts: list[tuple[str, str]], after: dict | None = None) -> str:
    """What opens: each label on its own line, with its text below. Texts are ready HTML."""
    return "".join(f"<p><b>{label}</b><br>{text}</p>{(after or {}).get(label, '')}" for label, text in parts if text)


def head(title: str, picture_: str, gate: int, rows: list[tuple[str, str]]) -> str:
    gap = SP * 6
    out = []
    for k, (label, value) in enumerate(rows):
        left = (f'<td align="center" nowrap rowspan="{2 * len(rows) - 1}">{picture_}<br>{gap}Gate: <b>{gate}/10</b>{gap}</td>'
                if k == 0 else "")
        out.append(f'<tr>{left}<td nowrap><b>{label}</b></td><td width="2000">{value}</td></tr>')
    return f"## PR Critic - {title}\n\n<table>{'<tr></tr>'.join(out)}</table>"


# --- links --------------------------------------------------------------------

def opens(s: dict, sha: str) -> bool:
    """Whether a link to this commit leads anywhere: a run that ended without its push has commits only here."""
    left_here = s["phase"] == "done" and s.get("rounds") and s["rounds"][-1]["sha"] not in s["known"]
    return s["linked"] and (not left_here or sha in s["known"])


def commit(s: dict, sha: str) -> str:
    text = f"<samp>{sha[:7]}</samp>"
    return f'<a href="https://github.com/{s["repo"]}/commit/{sha}">{text}</a>' if opens(s, sha) else text


def place(s: dict, p: dict) -> str:
    """The file and line as a link to the commit it was read on, or plain when nothing can be opened."""
    if not p.get("path") or p["path"] == WITHHELD:
        return rich(p.get("place") or p.get("path") or "")
    lines = str(p.get("lines") or "")
    text = escape(p["path"] + (f":{lines}" if lines else ""))
    if not opens(s, p["sha"]) or p.get("kind") == "secret":
        return f"<code>{text}</code>"
    first, _, last = lines.partition("-")
    anchor = (f"#L{first}" + (f"-L{last}" if last else "")) if lines else ""
    return f'<a href="https://github.com/{s["repo"]}/blob/{p["sha"]}/{quote(p["path"])}?plain=1{anchor}">{text}</a>'


GENERIC = ("page", "route", "index", "layout", "main", "mod", "__init__", "types", "utils")  # names that say little without their folder


def short_name(p: dict) -> str:
    """The file's own name and line, which is all a narrow column has room for."""
    folders = p["path"].split("/")
    name = folders[-1]
    if name.split(".")[0] in GENERIC and len(folders) > 1:
        name = "/".join(folders[-2:])
    if len(name) > 28:
        name = f"{name[:14]}…{name[-13:]}"
    return name + (f":{p['lines']}" if p.get("lines") else "")


def short_place(s: dict, p: dict) -> str:
    """`place` with the short name. The whole path shows when the mouse rests on it."""
    if not p.get("path") or p["path"] == WITHHELD:
        return place(s, p)
    lines = str(p.get("lines") or "")
    whole = place(s, p).replace(">" + escape(p["path"] + (f":{lines}" if lines else "")) + "<", ">" + escape(short_name(p)) + "<")
    # `File ` keeps a long name apart from the equals sign: the two together read like a secret value
    return re.sub(r"^<(a|code)", lambda m: f'<{m[1]} title="File {escape(p["path"])}"', whole)


# --- one problem --------------------------------------------------------------

CODE_WIDTH = 62  # characters of a line of code that fit beside the other columns


def file_header(lines: list[str], k: int) -> bool:
    """A removed `-- note` and an added `++i` also start with three signs, so only the two lines of a header count."""
    first, second, third = (lines[k:] + ["", ""])[:3]
    return first.startswith("--- ") and second.startswith("+++ ") and (k == 0 or third.startswith("@@"))


def diff_box(text: str) -> str:
    out, lines = [], text.strip("\n").splitlines()
    for k, line in enumerate(lines):
        if line.startswith("@@") or file_header(lines, k) or k and file_header(lines, k - 1):
            continue
        sign, code = line[:1], line[1:]
        inset = code[:len(code) - len(code.lstrip())]
        parts = textwrap.wrap(code.strip(), max(20, CODE_WIDTH - len(inset)), break_on_hyphens=False) if len(code) > CODE_WIDTH else []
        out += [sign + inset + parts[0], *(f"{sign}{inset}    {x}" for x in parts[1:])] if parts else [line]
    return '<pre lang="diff">' + escape("\n".join(out)).replace("\n", "&#xA;") + "</pre>"


def said(p: dict, *labels: str) -> str:
    """The values of these rows, one sentence each."""
    return " ".join(stop(rich(p["rows"][a])) for a in labels if p["rows"].get(a))


def tries(p: dict) -> str:
    """The fixes that did not work. A bare commit is named as what it was: a fix."""
    return listed([rich(f"the fix in {f}" if re.fullmatch(r"`\w+`", f) else f) for f in p["fails"]])


def titled(tag: str) -> str:
    return " ".join(w if w in ("a", "of", "the") else capital(w) for w in tag.split())


def open_parts(p: dict) -> list[tuple[str, str]]:
    tag, why, fails = p.get("tag") or "", p.get("why") or "", p.get("fails") or []
    out = []
    if fails and tag == "For the author" and p.get("tried"):
        tag, failed = "", f"{rich(why)}: {tries(p)}"
    else:
        failed = f"{len(fails)} of 3 failed: {tries(p)}" if fails else ""
    if tag:
        out.append((titled(tag), stop(rich(why))))
    if p["kind"] == "test":
        out += [("Not Tested", said(p, "Not Tested", "Proof", "Impact")), ("Failed Tries", stop(failed)), ("Test to Add", said(p, "Test", "Expected"))]
    else:
        out += [("What Happens", said(p, "When", "Now", "Impact")), ("Why", said(p, "Cause")), ("Failed Tries", stop(failed)),
                ("Fix", said(p, "Fix", "Should Be")), ("Test", said(p, "Test"))]
    return out + [("Level", stop(rich(p.get("lowered") or "")))]


def open_body(p: dict, trim: int) -> str:
    if trim > 3:
        return ""
    parts = open_parts(p)
    box = diff_box(p["diff"]) if p.get("diff") and trim < 3 else ""
    if box and not dict(parts).get("Fix"):  # a missing test has no such part
        return labelled(parts) + box
    return labelled(parts, {"Fix": box})


def round_name(s: dict, at: dict) -> str:
    return f"Run {at['run']}, round {at['k']}" if s["run"] > 1 else f"Round {at['k']}"


def closed_body(s: dict, p: dict, trim: int) -> str:
    """A problem that is over: what it was, how it ended, and its history last."""
    if trim:
        return ""
    history, skip, done = [f"Found in {lower(round_name(s, p['found']))}."], p.get("skip"), p.get("done") or {}
    if p["state"] == "fixed":
        seen = re.fullmatch(r"`?([^\s`]+?):(\d+(?:-\d+)?)`?", done.get("seen") or "")
        proof = ", at " + short_place(s, {"path": seen[1], "lines": seen[2], "sha": done["sha"]}) if seen else f": {rich(done['seen'])}" if done.get("seen") else ""
        history.append(stop(f"Confirmed in {lower(round_name(s, done))}, commit {commit(s, done['sha'])}{proof}"))
        if skip:
            history.append(stop(f"Skipped after {lower(round_name(s, skip))}: {rich(skip['reason'])}"))
        parts = [("What Happened", stop(rich(done.get("impact") or ""))), ("Fix", " ".join(stop(rich(done[k])) for k in ("fix", "result") if done.get(k))),
                 ("Failed Tries", stop(capital(tries(p))) if p.get("fails") else "")]
    elif p["state"] == "skipped":
        history.append(f"Skipped after {lower(round_name(s, skip))} by <code>{escape(skip['by'])}</code> {rich(skip['where'])}.")
        parts = [("What Happens", stop(rich(p["rows"].get("Impact") or ""))), ("Why Skipped", stop(rich(skip["reason"])))]
        if p["severity"] == "Critical" and "risk" in skip:
            judged = skip.get("judged")
            parts.append(("Proof", stop(f"{'Confirmed' if judged['holds'] else 'Not confirmed'} in {lower(round_name(s, judged))}: {rich(judged['why'])}") if judged
                          else "Not checked yet." if skip.get("proof") else "None given."))
            if skip["risk"]:
                parts.append(("Approval", "Needs a person, because a skipped Critical never passes."))
    else:
        history.append(f"Taken back by the critic in {lower(round_name(s, done))}.")
        parts = [("Why It Is Not a Problem", stop(rich(done["why"])))]
    if p.get("also"):
        parts.append(("Also Edited", listed([f"<code>{escape(f)}</code>" for f in p["also"]]) + "."))
    return labelled([*parts, ("History", " ".join(history))])


def note_body(p: dict, trim: int) -> str:
    if trim > 1:
        return ""
    return labelled([("What It Means", said(p, "Impact")), ("Why", said(p, "Cause")), ("On Purpose", said(p, "On Purpose")), ("Optional", said(p, "Optional")),
                     ("Since", "It was there before this change." if p.get("before") else "")])


def by_level(problems: list[dict]) -> list[dict]:
    return sorted(problems, key=lambda p: (LEVELS.index(p["severity"].lower()), p["n"]))


def level_cell(p: dict, sign: str) -> str:
    return cell(room(sign + GAP + p["severity"]) + fill(wide("Important") - wide(p["severity"])))


def file_cell(s: dict, p: dict, to: float) -> str:
    if p.get("path") and p["path"] != WITHHELD:
        return cell(short_place(s, p) + fill(to - wide(short_name(p))))
    text = place(s, p)
    return cell(text) if len(p.get("place") or "") < 32 else cell(text).replace("nowrap ", "")


def problem_table(s: dict, problems: list[dict], sign, body, to: float, trim: int, boxes: bool = False) -> str:
    rows = []
    for p in problems:
        line = f"{p['n']}. {rich(p['title'])}"
        # the blank lines let GitHub read the box as Markdown, and the hidden number says which problem it stands for
        box = [cell(f"\n\n- [{'x' if p.get('picked', True) else ' '}] <!--{p['n']}-->&nbsp;\n\n" if p["pick"] else "")] if boxes else []
        if trim > 4:
            rows.append("<tr>" + "".join(box) + f"<td>{p['severity']}</td><td>{line}</td></tr>")
        else:
            rows.append("<tr>" + "".join(box) + level_cell(p, sign(p)) + cell(opened(line, body(p)), True) + file_cell(s, p, to) + "</tr>")
    return table(["Fix"] * boxes + ["Level", "Problem"] + ["File"] * (trim < 5), rows)


def note_table(s: dict, notes: list[dict], to: float, trim: int) -> str:
    return table(["Note", "File"], ["<tr>" + cell(opened(rich(p["title"]), note_body(p, trim)), True) + file_cell(s, p, to) + "</tr>" for p in notes])


# --- the part about the review ------------------------------------------------
# Each of these gives a row of the last table: its name, its line, and what opens.

SIGNS = ("fail", "warn", "ok", "skip")  # what needs a look comes first


def signed(rows: list[tuple[str, str, str]]) -> str:
    return "".join(f"<p>{icon(sign)}{GAP}<b>{escape(name)}</b><br>{stop(text)}</p>" for name, sign, text in rows)


def checked(s: dict, trim: int) -> tuple[str, str, str]:
    last = s["last"]
    read, skipped = last["read"], last["not_read"]
    warnings = sum(c["state"] in ("warn", "fail") for c in last["checks"])
    line = SEP.join([f"{read['files']} of {read['of']} files read", f"{read['added']:,} lines added"]
                    + ([plain(warnings, "warning")] if warnings else []))
    rows = [(c["name"], c["state"], rich(c["text"])) for c in last["checks"]]
    if s["tests"]:
        good, bad = ([f"<code>{escape(t['cmd'])}</code>" for t in s["tests"] if t["ok"] is ok] for ok in (True, False))
        text = ", ".join(filter(None, (f"{listed(bad)} failed" if bad else "", f"{listed(good)} passed" if good else "")))
        rows.insert(1, ("Tests", "fail" if bad else "ok", text))
    if skipped:
        def name(x: dict) -> str:
            by = s["accepted"].get(x["path"], {}).get("by") if x.get("reviewable") else ""
            return f"<code>{escape(x['path'])}</code> ({rich(x['reason'])}{f', accepted by <code>{escape(by)}</code>' if by else ''})"

        counts = any(x.get("reviewable") and x["path"] not in s["accepted"] for x in skipped)
        rows.append(("Not Read", "warn" if counts else "skip", some([name(x) for x in skipped], 5 if trim else 30)))
    if s["withheld"]:
        rows.append(("Leak Check", "warn", f"{plain(s['withheld'], 'value')} held back, the agent's session has "
                     + ("it" if s["withheld"] == 1 else "them")))
    return "What Was Checked", line, signed(sorted(rows, key=lambda r: SIGNS.index(r[1]) if r[1] in SIGNS else len(SIGNS)))


def rounds(s: dict, trim: int) -> tuple[str, str, str]:
    rows = []
    for r in s["rounds"][-8 if trim else 0:]:
        found = (GAP + " ").join(f"{dot(v, v.capitalize())}{GAP}{r['found'][v]}" for v in LEVELS if r["found"][v]) or "None"
        outcome = "<br>".join(escape(x) for x in textwrap.wrap(r["outcome"], 28))  # a longer line would push the last column out of view
        rows.append("<tr>" + "".join(f"<td nowrap>{c}</td>" for c in (
            round_name(s, r), f"{r['score']}/10", room(found), room(icon(r["sign"]) + GAP + outcome), commit(s, r["sha"]))) + "</tr>")
    scores = [str(r["score"]) for r in s["rounds"]]
    line = "Score " + (" → ".join(scores) if len(scores) < 13 else " → ".join(scores[:3] + ["…"] + scores[-8:]))
    return "Rounds", line, table(["Round", "Score", "Found", "Outcome", "Commit"], rows)


NAMED = {"flag": ", set on the command that started it", "inherited": ", the agent's own model"}  # when the critic could not tell
SCOPE = {"all": "Every problem gets fixed automatically", "important": "Critical and Important problems get fixed automatically",
         "critical": "Only Critical problems get fixed automatically"}
CEILING = (("critical", "A Critical problem open", 5), ("important", "An Important problem open", 7), ("minor", "3 or more Minor problems open", 8), ("minor", "1 or 2 Minor problems open", 9))


def settings(s: dict, pushed: str) -> tuple[str, str, str]:
    manual, only = s["mode"] == "manual", s["mode"] == "review only"
    say = "Only what you tick gets fixed" if manual else "This run only reviews" if only else SCOPE[s["fix"]]
    how_long = ("No limit, you decide when to stop." if manual else "" if only else f"At most {s['cap']}." if s["cap"]
                else "No limit, but it stops after 5 in a row without a better score.")
    last = s.get("last") or {}
    model = last.get("model") or s.get("model")
    models = [f"<code>{escape(model)}</code>{NAMED.get(last.get('named') or '', '')}."] if model else []
    if s.get("asked"):
        models.append(f"You asked for <code>{escape(s['asked']['model'])}</code>, not used: {stop(rich(s['asked']['why']))}")
    for x in s["thrown"][-10:]:
        why = ("the critic could not tell its model" if "cannot tell" in x["got"].lower() else
               f"a critic on <code>{escape(x['got'])}</code> is weaker than <code>{escape(x['own'])}</code>")
        models.append(f"A critic of round {x['k']} did not count: {why}.")
    e, run_id = s.get("earlier"), f"<code>{escape(s['run_id'])}</code>"
    before = (f'<a href="https://github.com/{s["repo"]}/issues/{e["issue"]}">Issue {e["issue"]}</a>, score {e["score"]} on {commit(s, e["sha"])}.' if e else "")
    return "Score and Settings", say, labelled([
        ("Score", "<br>".join(f"{dot(k)}{GAP}{x}: at most {most}/10" for k, x, most in CEILING)),
        ("Gate", f"{s['gate']}/10, the score this {s['what']} needs to pass. Notes never lower the score."),
        ("Rounds", " ".join(x for x in (how_long, pushed) if x)), ("Model", " ".join(models)),
        ("Answers", "<br>".join(stop(rich(a)) for a in s["answers"][-10:])), ("Before This PR", before),
        ("Not Understood", f"{rich(s['ignored'])}. PR Critic does not know these words." if s.get("ignored") else ""),
        *([("Command", f"<code>{escape(s['command'])}</code>, run {run_id}")] if s.get("command") else [("Run", run_id)])])


def works(s: dict) -> tuple[str, str, str]:
    return "How PR Critic Works", "An AI review that never approves or blocks a PR", labelled([
        ("Critic", "A fresh AI each round, " + ("it can read the code but not change it." if s["sandboxed"] else "told to read the code and never change it.")),
        ("Fixes", "Only the critic can mark a problem fixed, never the AI that fixed it."),
        ("Guide", f'<a href="{GUIDE}">PR Critic on GitHub</a>')])


def about(rows: list[tuple[str, str, str]]) -> list[str]:
    return ["### About This Review", table(["Part", "Summary"], ["<tr>" + cell(name) + cell(opened(line, body), True) + "</tr>" for name, line, body in rows])]


# --- the page -----------------------------------------------------------------

def secret_steps(files: list[str], keys: list[str], what: str, local: dict | None, clear: bool, maybe_out: bool, kept: list[str]) -> str:
    """What the author does. `local`: a commit that is not pushed yet holds one of them, and a push would send it. `kept`: the
    files the base branch has too, so only the key goes."""
    one, them = len(files) + len(keys) == 1, "it" if len(files) + len(keys) == 1 else "them"
    gone = [f for f in files if f not in kept]
    names, stay = (some([f"<code>{signs(escape(f))}</code>" for f in x], 5) if x else "" for x in (gone, kept))
    shown = [f for f in files if f != WITHHELD]
    commands = [f"git add {from_the_top(f)}" if f in kept else f"git rm -f --cached --ignore-unmatch {from_the_top(f)}" if local else f"git rm --cached {quote_path(f)}" for f in shown[:100]]
    commands += [f"# and {len(shown) - 100} more"] * (len(shown) > 100) + ["# and the file whose name is only in your session's chat"] * (len(shown) < len(files))
    if local:
        commands = [f"git reset --soft {local['reset'][:12]}", *commands, *["git add :/.gitignore"] * bool(gone), *["git add -u"] * bool(keys), "git commit"]
    # a copy button needs a fence, and a fence shows `#1`, a backquote or a tag in a name as it is
    plain_names = not any(re.search(r"#\d|[`<&]", c) for c in commands)
    block = ["   ```text", *[f"   {c}" for c in commands], "   ```"] if plain_names else [
        '   <pre lang="text">' + "&#xA;".join(signs(escape(c)) for c in commands) + "</pre>", ""]
    keep = [f"**Keep the {'file' if len(gone) == 1 else 'files'} out.** Add {names} to `.gitignore`."] * bool(gone)
    keep += [f"**Take the key out of {stay}**, and keep the {'file' if len(kept) == 1 else 'files'}: the base branch has {'it' if len(kept) == 1 else 'them'} too."] * bool(kept)
    keep += [f"**Take the {'key' if len(keys) == 1 else 'keys'} out of the code**, and read {'it' if len(keys) == 1 else 'them'} from the environment."] * bool(keys)
    replace = "in these files" if files and keys else f"the {'file holds' if len(files) == 1 else 'files hold'}" if files else "that is in the code"
    return "\n".join([
        f"1. **Replace every real key {replace}**, at the service that gave it out. "
        + ("A part of its line is on GitHub already, so the key can be too." if local and maybe_out else "Skip this only for a key that never left your machine." if local else
           f"The {'file stays' if one else 'files stay'} in the branch's history, so anyone who can read the repository can still open {them} there."),
        "2. " + " ".join(keep),
        *([f"3. **Take {them} out of the commits that are not pushed yet.** A commit on top is not enough, because a push sends the older ones too. "
           f"One of these commits is a merge, so no command fits every case: go back to the commit before {them} came in, then make the later commits and the merge again without {them}."]
          if local and not local["reset"] else
          [f"3. **Take {them} out of the commits that are not pushed yet.** This makes one new commit of them, without {them}. A commit on top is not enough, because a push sends the older ones too:" if local else
           f"3. **Take {them} out of the {what}**, then commit and push both changes:", "", *block]),
        "4. **Run PR Critic again.**" + (" Also when what it found is no secret: only the critic can take it off the list." if clear else "")])


def from_the_top(path: str) -> str:
    """A path that means the same file in every folder of the repository, with -f and --cached: out of Git, still on the disk."""
    if re.fullmatch(r"[\w./@+-]+", path):
        return f":/{path}"
    return quote_path((":(top,literal)" if re.search(r"[*?\[\\]", path) else ":/") + path)


def quote_path(path: str) -> str:
    return path if re.fullmatch(r"[\w./@+-]+", path) else "'" + path.replace("'", "'\\''") + "'"


def page(s: dict, view: dict) -> str:
    """The whole comment. When it is too long for GitHub, old and optional parts are cut first."""
    for trim in range(6):
        body = draw(s, view, trim)
        if len(body) <= LIMIT:
            break
    return body


def draw(s: dict, view: dict, trim: int) -> str:
    parts = [head(view["title"], ring(view["score"], view["ring"]), s["gate"], view["rows"])]
    files, keys = view.get("secret") or [], view.get("keys") or []
    secret = files + keys
    if secret:
        parts += ["### What to Do, in This Order", secret_steps(files, keys, s["what"], view.get("local"), view.get("clear", False), view.get("maybe_out", False), view.get("kept") or [])]
    state = lambda name: by_level([p for p in s["problems"] if p["state"] == name and not (secret and p["kind"] == "secret")])
    to = max([wide(short_name(p)) for p in s["problems"] + s["notes"] if p.get("path") and p["path"] != WITHHELD], default=0)
    still = state("open")
    if still:
        shown = still[:MOST] if trim == 5 else still
        parts += ["### Open Problems", problem_table(s, shown, lambda p: dot(p["severity"].lower()), lambda p: open_body(p, trim), to, trim, bool(view.get("boxes")))]
        if len(shown) < len(still):
            parts.append(f"And {plain(len(still) - MOST, 'more problem')}, listed in the agent's session.")
        if view.get("paste"):
            parts += ["To fix these with a coding agent, paste this line:", f"```text\n{view['paste']}\n```"]
    if view.get("answer"):
        parts += ["### Your Answer", *view["answer"]]
    for title, name, sign, alt in (("Fixed Problems", "fixed", "ok", "Fixed"), ("Skipped Problems", "skipped", "skip", "Skipped"), ("False Alarms", "dropped", "skip", "False alarm")):
        over = state(name)
        if over:
            parts += [f"### {title}", f"{len(over)}, listed in the agent's session" if trim == 5 else
                      problem_table(s, over, lambda p: icon(sign, alt), lambda p: closed_body(s, p, trim), to, trim)]
    if s["notes"]:
        parts += ["### Good to Know", f"{plain(len(s['notes']), 'note')}, listed in the agent's session" if trim == 5 else note_table(s, s["notes"], to, trim)]
    parts += about([*([checked(s, trim)] if s.get("last") else []), *([rounds(s, trim)] if len(s["rounds"]) > 1 else []), settings(s, view.get("pushed") or ""), works(s)])
    if trim:
        parts.append("<sub>This comment is shortened to fit GitHub's limit. The agent's session has the rest.</sub>")
    return f"{START}\n" + "\n\n".join(parts) + "\n" + (view.get("result") or "") + f"{END}\n"


def same_page(s: dict, r: dict, rows: list[tuple[str, str]], title: str, kind: str, result: str) -> str:
    """The comment of a run that reused another PR's result: no critic ran, so there is little to show."""
    other = f"PR {r['other']}"
    near = [("Lines Around", mark("warn", "They differ only in " + listed(
        [f"<code>{escape(d['path'])}</code> ({plain(d['lines'], 'line')})" for d in r["differ"]]) + "."))] if r.get("differ") else []
    was = ("What Was Compared", f"This PR and {other}, line by line", labelled([
        ("Changed Lines", f"The same in both, {plain(r['files'], 'file')}, {r['added']:,} lines added and {r['removed']:,} removed."),
        *near, ("This PR", f"{commit(s, r['base'])} to {commit(s, s['head'])}."),
        (other, f"{commit(s, r['other_base'])} to {commit(s, r['other_head'])}.")]))
    return f"{START}\n" + "\n\n".join([head(title, ring(r["score"], kind), s["gate"], rows), *about([was, works(s)])]) + f"\n{result}{END}\n"
