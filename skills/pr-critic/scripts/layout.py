"""layout.py: draws the PR Critic comment from the run's state. Standard library only.

`comment.py` owns the state and every rule about it; this file only turns that state into
the Markdown and HTML GitHub shows. GitHub drops CSS from a comment, so the layout uses
tables, `<details>`, `<picture>` and spaces, nothing else.

Three GitHub habits shape the markup:
- an empty `<tr></tr>` between two rows keeps every row on the same background;
- an image does not count toward the width of a `nowrap` cell, so `room()` adds spaces for it;
- `#` before a number, or `@` before a name, links an issue or notifies a person, so both
  are written inside `<code>`, the `#` as `&#x23;`.
"""

from __future__ import annotations

import html
import re
from urllib.parse import quote

IMAGES = "https://raw.githubusercontent.com/specialone0007/skills/main/assets/pr-critic"
GUIDE = "https://github.com/specialone0007/skills#pr-critic"
START, END = "<!-- pr-critic:start -->", "<!-- pr-critic:end -->"
WITHHELD = "(withheld by the leak check)"
LIMIT = 65000  # GitHub refuses a comment above 65,536 characters
MOST = 100     # problems of one list in the shortest form

SP = "&nbsp;"
SEP = "&nbsp;&nbsp;·&nbsp; "
INDENT = SP * 8 + "&hairsp;"
LEVELS = ("critical", "important", "minor")
ALT = {"ok": "✓", "fail": "✗", "warn": "!", "run": "…", "wait": "Ⅱ", "skip": "–"}
RING = {"pass": "passed", "fail": "not passed", "run": "in progress", "wait": "waiting for an answer"}
WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")

# Width in pixels of each letter in GitHub's bold 14px text on Windows. Labels are padded to
# one width with it, so the values of every small table start at the same place.
WIDTH = {
    "a": 7.53, "b": 8.68, "c": 6.72, "d": 8.67, "e": 7.57, "f": 5.36, "g": 8.67, "h": 8.43, "i": 3.98,
    "j": 3.98, "k": 7.83, "l": 3.98, "m": 12.82, "n": 8.47, "o": 8.55, "p": 8.68, "q": 8.67, "r": 5.57,
    "s": 6.16, "t": 5.45, "u": 8.47, "v": 7.59, "w": 11.16, "x": 7.73, "y": 7.53, "z": 6.71, "A": 9.84,
    "B": 8.97, "C": 8.74, "D": 10.32, "E": 7.45, "F": 7.28, "G": 9.95, "H": 10.72, "I": 4.44, "J": 6.23,
    "K": 9.09, "L": 7.15, "M": 13.4, "N": 11.06, "O": 10.61, "P": 8.6, "Q": 10.61, "R": 9.14, "S": 7.85,
    "T": 8.2, "U": 10.12, "V": 9.34, "W": 14.07, "X": 9.17, "Y": 8.5, "Z": 8.5, " ": 3.86, "-": 5.66,
}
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


def literal(text: str) -> str:
    """The same text where GitHub also reads Markdown."""
    return signs(rich(text))


# --- pictures -----------------------------------------------------------------

def picture(name: str, alt: str, height: int, extra: str = ' align="absmiddle"', width: str = "") -> str:
    return (f'<picture><source media="(prefers-color-scheme: dark)" srcset="{IMAGES}/{name}-dark.svg">'
            f'<img src="{IMAGES}/{name}.svg" alt="{alt}"{width} height="{height}"{extra}></picture>')


def dot(level: str) -> str:
    return picture(f"dot-{level}", "", 13)


def icon(kind: str, height: int = 19, alt: str | None = None) -> str:
    return picture(f"is-{kind}", ALT[kind] if alt is None else alt, height)


def mark(kind: str, text: str, gap: str = "&nbsp; ") -> str:
    return icon(kind) + gap + text


def ring(score, kind: str) -> str:
    name = "none" if score is None else score
    alt = ("Not scored yet, " if score is None else f"Score {score} out of 10, ") + RING[kind]
    return picture(f"score-{name}-{kind}", alt, 120, "", ' width="112"')


def small_ring(score, passed: bool) -> str:
    return picture(f"mini-{score}{'-pass' if passed else ''}", f"Score {score} out of 10", 37, "", ' width="40"')


def room(text: str) -> str:
    spaces = sum(-(-int(h) // 4) for h in re.findall(r'<img[^>]*? height="(\d+)"', text))
    return text + SP * spaces if 0 < spaces < 9 else text


# --- tables and folds ---------------------------------------------------------

def pad(label: str, to: int) -> str:
    return label + SP * max(0, round((to - sum(WIDTH.get(c, 8) for c in label)) / NBSP_WIDTH))


def flat(rows: list[tuple[str, str]], to: int = 70) -> str:
    """Label and value, one short fact a row. Values are ready HTML."""
    return "<table>" + "<tr></tr>".join(
        f'<tr><td nowrap valign="top"><b>{pad(a, to)}</b></td><td width="2000">{b}</td></tr>' for a, b in rows) + "</table>"


def head(title: str, picture_: str, gate: int, rows: list[tuple[str, str]]) -> str:
    gap = SP * 6
    out = []
    for k, (label, value) in enumerate(rows):
        left = (f'<td align="center" nowrap rowspan="{2 * len(rows) - 1}">{picture_}<br>{gap}Gate: <b>{gate}/10</b>{gap}</td>'
                if k == 0 else "")
        out.append(f'<tr>{left}<td nowrap><b>{label}</b></td><td width="2000">{value}</td></tr>')
    return f"## PR Critic · {title}\n\n<table>{'<tr></tr>'.join(out)}</table>"


def details(summary: str, body: str) -> str:
    return f"<details><summary>{summary}</summary>\n<dl><dt></dt><dd>\n\n{body}\n\n</dd></dl>\n</details>"


def fold(title: str, line: str, body: str) -> str:
    return details(f"&thinsp;<b>{title}</b><br>{SP * 4}&thinsp;{line}", body)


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


# --- one problem --------------------------------------------------------------

ROWS = {
    "bug": ("When", "Now", "Should Be", "Impact", "Cause", "Fix", "Test"),
    "test": ("Not Tested", "Proof", "Impact", "Test", "Expected"),
    "note": ("Impact", "Cause", "Optional", "On Purpose"),
}


def diff_box(text: str) -> str:
    return '<pre lang="diff">' + escape(text.strip("\n")).replace("\n", "&#xA;") + "</pre>"


def tries(p: dict) -> list[tuple[str, str]]:
    return [("Tries", f"{len(p['fails'])} of 3 failed: " + listed([rich(f) for f in p["fails"]]))] if p.get("fails") else []


def problem_box(p: dict, trim: int) -> str:
    rows = [("Status", rich(p["why"]))] if p.get("why") else []
    if p.get("lowered"):
        rows.append(("Severity", rich(p["lowered"])))
    order = ROWS["test" if p["kind"] == "test" else "bug"]
    rows += [(a, rich(p["rows"][a])) for a in order if p["rows"].get(a)]
    return flat(rows + tries(p)) + ("\n\n" + diff_box(p["diff"]) if p.get("diff") and trim < 3 else "")


def under(s: dict, p: dict) -> str:
    return SEP.join(x for x in (place(s, p), p["severity"], p.get("tag") or "") if x)


def open_problem(s: dict, p: dict, trim: int) -> str:
    title = f"&thinsp;{dot(p['severity'].lower())}&nbsp;&hairsp;<b>{p['n']}. {rich(p['title'])}</b><br>{INDENT}{under(s, p)}"
    return details(title, problem_box(p, trim))


def tick_problem(s: dict, p: dict, trim: int) -> str:
    """A problem with a box to tick. Its details sit in one HTML block, or the list would break."""
    if trim > 3:
        return f"- [{'x' if p.get('picked', True) else ' '}] **{p['n']}. {literal(p['title'])}**{SEP}{signs(under(s, p)) if trim == 4 else p['severity']}"
    box = problem_box(p, trim).replace("\n\n", "")
    return (f"- [{'x' if p.get('picked', True) else ' '}] {dot(p['severity'].lower())}&nbsp;&nbsp;**{p['n']}. {literal(p['title'])}**\n"
            f"  <details><summary>{under(s, p)}</summary><p></p>{box}</details>")


def round_name(s: dict, at: dict) -> str:
    return f"Run {at['run']}, round {at['k']}" if s["run"] > 1 else f"Round {at['k']}"


def closed_problem(s: dict, p: dict, trim: int) -> str:
    """A problem that is over: one light row, and the rest inside."""
    found = ("Found", SEP.join(x for x in (round_name(s, p["found"]), place(s, p), p["severity"]) if x))
    if p["state"] == "fixed":
        done = p["done"]
        rows = [found] + [(a, rich(done[a.lower()])) for a in ("Impact", "Fix", "Result") if done.get(a.lower())]
        seen = re.fullmatch(r"`?([^\s`]+?):(\d+(?:-\d+)?)`?", done.get("seen") or "")
        proof = place(s, {"path": seen[1], "lines": seen[2], "sha": done["sha"]}) if seen else rich(done.get("seen") or "")
        rows.append(("Confirmed", SEP.join(x for x in (round_name(s, done), commit(s, done["sha"]), proof) if x)))
        if p.get("skip"):
            rows.append(("Skipped", f"After {round_name(s, p['skip']).lower()}, {rich(p['skip']['reason'])}"))
        rows += tries(p)
        sign, alt = "ok", "Fixed"
    elif p["state"] == "skipped":
        skip = p["skip"]
        rows = [found, ("Impact", rich(p["rows"].get("Impact") or "")), ("Reason", rich(skip["reason"])),
                ("Skipped", SEP.join((f"After {round_name(s, skip).lower()}", f"<code>{escape(skip['by'])}</code> {rich(skip['where'])}")))]
        if p["severity"] == "Critical" and "risk" in skip:
            judged = skip.get("judged")
            rows.append(("Proof", (f"{'Confirmed' if judged['holds'] else 'Not confirmed'} in {round_name(s, judged).lower()}, {rich(judged['why'])}" if judged
                                   else "Not checked yet") if skip.get("proof") else "None given"))
            if skip["risk"]:
                rows.append(("Approval", "Needs a person, because a skipped Critical never passes"))
        sign, alt = "skip", "Skipped"
    else:
        rows = [found, ("Dropped", round_name(s, p["done"])), ("Reason", rich(p["done"]["why"]))]
        sign, alt = "skip", "Dropped"
    rows = [r for r in rows if r[1]]
    if p.get("also"):
        rows.append(("Also Edited", listed([f"<code>{escape(f)}</code>" for f in p["also"]])))
    if trim:
        return f"- {p['n']}. {literal(p['title'])}{SEP}{signs(rows[0][1])}"
    title = f"{p['n']}. {rich(p['title'])}"
    return details(f"&thinsp;{icon(sign, 13, alt)}&nbsp;&hairsp;{title}", flat(rows))


def note_box(s: dict, p: dict, trim: int) -> str:
    rows = [(a, rich(p["rows"][a])) for a in ROWS["note"] if p["rows"].get(a)]
    if p.get("before"):
        rows.append(("Since", "It was there before this change"))
    if trim > 1:
        return f"- **{literal(p['title'])}**{SEP}{signs(place(s, p))}"
    title = f"<b>{rich(p['title'])}</b>"
    return details(f"&thinsp;{dot('note')}&nbsp;&hairsp;{title}<br>{INDENT}{SEP.join(x for x in (place(s, p), 'Note') if x)}", flat(rows))


# --- the part about the review ------------------------------------------------

def checked(s: dict, trim: int) -> str:
    last = s["last"]
    read, skipped = last["read"], last["not_read"]
    warnings = sum(c["state"] in ("warn", "fail") for c in last["checks"])
    line = SEP.join([f"{read['files']} of {read['of']} files read", f"{read['added']:,} lines added"]
                    + ([plain(warnings, "warning")] if warnings else []))
    rows = [(c["name"], mark(c["state"], rich(c["text"]))) for c in last["checks"]]
    if s["tests"]:
        good, bad = ([f"<code>{escape(t['cmd'])}</code>" for t in s["tests"] if t["ok"] is ok] for ok in (True, False))
        text = ", ".join(filter(None, (f"{listed(bad)} failed" if bad else "", f"{listed(good)} passed" if good else "")))
        rows.insert(1, ("Tests", mark("fail" if bad else "ok", text)))
    if skipped:
        def name(x: dict) -> str:
            by = s["accepted"].get(x["path"], {}).get("by") if x.get("reviewable") else ""
            return f"<code>{escape(x['path'])}</code> ({rich(x['reason'])}{f', accepted by <code>{escape(by)}</code>' if by else ''})"

        counts = any(x.get("reviewable") and x["path"] not in s["accepted"] for x in skipped)
        rows.append(("Not Read", mark("warn" if counts else "skip", some([name(x) for x in skipped], 5 if trim else 30))))
    if s["withheld"]:
        rows.append(("Leak Check", mark("warn", f"{plain(s['withheld'], 'value')} held back, the agent's session has "
                     + ("it" if s["withheld"] == 1 else "them"))))
    return fold("What Was Checked", line, flat(rows, 124))


def rounds(s: dict, trim: int) -> str:
    widths, many = (170, 230, 680, 580, 340), s["run"] > 1

    def row(tag: str, cells: list[str]) -> str:
        return "<tr>" + "".join(f'<{tag} align="left" nowrap width="{w}">{room(c)}</{tag}>' for w, c in zip(widths, cells)) + "</tr>"

    out = [row("th", ["Round", "Score", "Found", "Outcome", "Reviewed"])]
    for r in s["rounds"][-8 if trim else 0:]:
        name = f"<b>Run {r['run']}{SEP}{r['k']}</b>" if many else f"<b>{r['k']}</b>"
        found = (SP * 5 + " ").join(f"{dot(v)}&nbsp;&nbsp;{r['found'][v]}&nbsp;{v.capitalize()}" for v in LEVELS if r["found"][v])
        out.append(row("td", [name, small_ring(r["score"], r["score"] >= r["gate"]), found or "No problems",
                              mark(r["sign"], r["outcome"], "&nbsp;&nbsp;"), commit(s, r["sha"])]))
    scores = [str(r["score"]) for r in s["rounds"]]
    line = "Score " + (" → ".join(scores) if len(scores) < 13 else " → ".join(scores[:3] + ["…"] + scores[-8:]))
    return fold("Rounds", line, "<table>" + "<tr></tr>".join(out) + "</table>")


NAMED = {"flag": ", set on the command that started it", "inherited": ", the agent's own model"}  # when the critic could not tell
SCOPE = {"all": "Every problem gets fixed automatically", "important": "Critical and Important problems get fixed automatically",
         "critical": "Only Critical problems get fixed automatically"}


def settings(s: dict, pushed: str) -> str:
    manual, only = s["mode"] == "manual", s["mode"] == "review only"
    say = "Only what you tick gets fixed" if manual else "This run only reviews" if only else SCOPE[s["fix"]]
    cells = [room(dot(k) + "&nbsp;&nbsp;" + t) for k, t in
             (("critical", "Critical"), ("important", "Important"), ("minor", "3 or More Minor"), ("minor", "1 or 2 Minor"))]
    limits = ('<table><tr><th align="left" nowrap width="400">Open Problems</th>'
              + "".join(f'<th align="left" nowrap width="400">{c}</th>' for c in cells)
              + "</tr><tr></tr><tr><td nowrap><b>Highest Score</b></td><td>5/10</td><td>7/10</td><td>8/10</td><td>9/10</td></tr></table>")
    rows = [("Gate", f"{s['gate']}/10, the score this {s['what']} needs to pass"), ("Notes", "Listed, but they never lower the score")]
    if manual:
        rows.append(("Rounds", "No limit, you decide when to stop"))
    elif not only:
        rows.append(("Rounds", f"At most {s['cap']}" if s["cap"] else "No limit, but it stops after 5 in a row without a better score"))
    if pushed:
        rows.append(("Pushed", pushed))
    model = (s.get("last") or {}).get("model") or s.get("model")
    if model:
        rows.append(("Model", f"<code>{escape(model)}</code>" + NAMED.get((s.get("last") or {}).get("named") or "", "")))
    if s.get("asked"):
        rows.append(("Asked For", f"<code>{escape(s['asked']['model'])}</code>, not used: {rich(s['asked']['why'])}"))
    for t in s["thrown"][-10:]:
        why = ("the critic could not tell its model" if "cannot tell" in t["got"].lower() else
               f"a critic on <code>{escape(t['got'])}</code> is weaker than <code>{escape(t['own'])}</code>")
        rows.append(("Thrown Away", f"Round {t['k']}, {why}"))
    if s.get("ignored"):
        rows.append(("Ignored", f"{rich(s['ignored'])}, words PR Critic does not know"))
    e = s.get("earlier")
    if e:
        rows.append(("Before", f'<a href="https://github.com/{s["repo"]}/issues/{e["issue"]}">Issue {e["issue"]}</a>, score {e["score"]} on '
                     f'{commit(s, e["sha"])}, before this PR opened'))
    rows += [("Answer", rich(a)) for a in s["answers"][-10:]]
    if s.get("command"):
        rows.append(("Command", f"<code>{escape(s['command'])}</code>"))
    rows.append(("Run ID", f"<code>{escape(s['run_id'])}</code>"))
    return fold("Score and Settings", say, limits + "\n\n" + flat(rows))


def works(s: dict) -> str:
    locked = s["sandboxed"]
    return fold("How PR Critic Works", "An AI review that never approves or blocks a PR", flat([
        ("Critic", "A fresh AI each round, " + ("it can read the code but not change it" if locked else "told to read the code and never change it")),
        ("Fixes", "Only the critic can mark a problem fixed, never the AI that fixed it"),
        ("Guide", f'<a href="{GUIDE}">PR Critic on GitHub</a>')]))


# --- the page -----------------------------------------------------------------

def secret_steps(files: list[str], keys: list[str], what: str, local: dict | None, clear: bool, maybe_out: bool) -> str:
    """What the author does. `local`: a commit that is not pushed yet holds one of them, and a push would send it."""
    one, them = len(files) + len(keys) == 1, "it" if len(files) + len(keys) == 1 else "them"
    names = some([f"<code>{signs(escape(f))}</code>" for f in files], 5)
    shown = [f for f in files if f != WITHHELD]
    commands = [f"git rm -f --cached --ignore-unmatch {from_the_top(f)}" if local else f"git rm --cached {quote_path(f)}" for f in shown[:100]]
    commands += [f"# and {len(shown) - 100} more"] * (len(shown) > 100) + ["# and the file whose name is only in your session's chat"] * (len(shown) < len(files))
    if local:
        commands = [f"git reset --soft {local['reset'][:12]}", *commands, *["git add :/.gitignore"] * bool(files), *["git add -u"] * bool(keys), "git commit"]
    # a copy button needs a fence, and a fence shows `#1`, a backquote or a tag in a name as it is
    plain_names = not any(re.search(r"#\d|[`<&]", c) for c in commands)
    block = ["   ```text", *[f"   {c}" for c in commands], "   ```"] if plain_names else [
        '   <pre lang="text">' + "&#xA;".join(signs(escape(c)) for c in commands) + "</pre>", ""]
    keep = [f"**Keep the {'file' if len(files) == 1 else 'files'} out.** Add {names} to `.gitignore`."] * bool(files)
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
        parts += ["### What to Do, in This Order", secret_steps(files, keys, s["what"], view.get("local"), view.get("clear", False), view.get("maybe_out", False))]
    state = lambda *names: [p for p in s["problems"] if p["state"] in names and not (secret and p["kind"] == "secret")]
    still = sorted(state("open"), key=lambda p: (LEVELS.index(p["severity"].lower()), p["n"]))
    if still:
        parts.append("### Open Problems")
        if view.get("boxes"):
            ticks = [p for p in still if p["pick"]]
            if ticks:
                shown = ticks[:MOST] if trim == 5 else ticks
                parts.append("\n".join(tick_problem(s, p, trim) for p in shown)
                             + (f"\n- And {plain(len(ticks) - MOST, 'problem')} only the agent's session can show" if len(shown) < len(ticks) else ""))
            still = [p for p in still if not p["pick"]]
        if trim > 3 and still:
            shown = still[:MOST] if trim == 5 else still
            parts.append("\n".join(f"- **{p['n']}. {literal(p['title'])}**{SEP}{signs(under(s, p)) if trim == 4 else p['severity']}" for p in shown)
                         + (f"\n- And {len(still) - MOST} more" if len(shown) < len(still) else ""))
        else:
            parts += [open_problem(s, p, trim) for p in still]
        if view.get("paste"):
            parts.append(fold("Fix These with a Coding Agent", "One line to paste", f"```text\n{view['paste']}\n```"))
    for title, name in (("Fixed Problems", "fixed"), ("Skipped Problems", "skipped"), ("Dropped Problems", "dropped")):
        rows = state(name)
        if rows:
            parts.append(f"### {title}")
            parts += [f"{len(rows)}, listed in the agent's session"] if trim == 5 else [("\n" if trim else "\n\n").join(closed_problem(s, p, trim) for p in rows)]
    if view.get("answer"):
        parts += ["### Your Answer", *view["answer"]]
    if s["notes"]:
        parts += ["### Good to Know", f"{plain(len(s['notes']), 'note')}, listed in the agent's session" if trim == 5 else ("\n" if trim > 1 else "\n\n").join(note_box(s, p, trim) for p in s["notes"])]
    parts.append("### About This Review")
    if s.get("last"):
        parts.append(checked(s, trim))
        if len(s["rounds"]) > 1:
            parts.append(rounds(s, trim))
    parts += [settings(s, view.get("pushed") or ""), works(s)]
    if trim:
        parts.append("<sub>This comment is shortened to fit GitHub's limit. The agent's session has the rest.</sub>")
    return f"{START}\n" + "\n\n".join(parts) + "\n" + (view.get("result") or "") + f"{END}\n"


def same_page(s: dict, r: dict, rows: list[tuple[str, str]], title: str, kind: str, result: str) -> str:
    """The comment of a run that reused another PR's result: no critic ran, so there is little to show."""
    other = f"PR {r['other']}"
    near = [("Lines Around", mark("warn", "They differ only in " + listed(
        [f"<code>{escape(d['path'])}</code> ({plain(d['lines'], 'line')})" for d in r["differ"]])))] if r.get("differ") else []
    was = fold("What Was Compared", f"This PR and {other}, line by line", flat([
        ("Changed Lines", mark("ok", f"The same in both, {plain(r['files'], 'file')}, {r['added']:,} lines added and {r['removed']:,} removed")),
        *near, ("This PR", f"{commit(s, r['base'])} to {commit(s, s['head'])}"),
        (other, f"{commit(s, r['other_base'])} to {commit(s, r['other_head'])}")], 100))
    return (f"{START}\n" + "\n\n".join([head(title, ring(r["score"], kind), s["gate"], rows), "### About This Review", was, works(s)])
            + f"\n{result}{END}\n")
