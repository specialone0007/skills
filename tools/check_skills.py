"""Checks that skills follow docs/skill-structure.md.

    python tools/check_skills.py [folder ...] [--skip NAME]

A folder is one skill, or a folder of skills. The default is this repository's `skills`.
Prints one line per problem. Exit 0 means no errors (warnings are allowed), 1 means errors.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SECTIONS = ["Rules", "Inputs", "Setup", "Steps", "Report Format", "Gotchas", "Read More"]
MAX_CHARS, MAX_LINES, WARN_CHARS = 16_000, 500, 14_000
LIST_FROM_LINES = 100
READ_FILES = (
    "When a step sends you to a file, read all of it, or all of the section it names, before you go on, "
    "unless you have read it since the conversation was last compacted. When it names a condition, read "
    "the file only if the condition holds. After a compaction, first read again what Setup and the "
    "current step name, on the same conditions.")
READ_FILES_NO_STEPS = (
    "Read a file in full when its condition holds. After a compaction, read it again if the condition still holds.")

# The text after the backticks holds no backtick, or it is code inside a line.
FENCE = re.compile(r"^\s*(`{3,}(?=[^`]*$)|~{3,})")
# A name with a blank or a pattern in it, such as `references/<lang>.md`, is no path.
PATH = re.compile(r"(?<![\w.\-])(references|scripts|assets)/([\w.\-/]*[\w\-/])(?![\w\-/]|\.?[<*{])")
# The folder of a set of templates, in `references/letters/<lang>.md`.
PATTERN_FOLDER = re.compile(r"(?<![\w.\-])(references/(?:[\w.\-]+/)*[\w.\-]+)/[\w.\-]*[<*{]")
# What may stand before a path: nothing, ./, a folder Claude Code fills in, or "<this skill's folder>".
BEFORE = re.compile(r"(?:(?<![\w./])\.|\$\{CLAUDE_\w+\}|skill's folder>)/$")
# "`SCRIPTS`: this skill's `scripts` folder" in Setup.
SHORT_NAME = re.compile(r"`([A-Z][A-Z_]*)`: this skill's (?:`(\w+)` )?folder")
FILLED_IN = re.compile(r"\$\{CLAUDE_\w*\}?|\$ARGUMENTS\b")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def scan(text: str) -> tuple[list[tuple[int, str, int]], bool]:
    """(level, title, line index) of each heading that is not inside a code block, and whether a
    code block is still open at the end."""
    found, fence = [], ""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        mark = FENCE.match(line)
        if fence:
            # Only a bare run of the same character, at least as long, closes a block.
            if mark and line.strip() == mark[1] and mark[1].startswith(fence):
                fence = ""
        elif mark:
            fence = mark[1]
        else:
            head = re.match(r" {0,3}(#{1,6})\s+(.*?)\s*#*$", line)
            under = re.match(r" {0,3}(={2,}|-{2,})\s*$", line)
            if head:
                found.append((len(head[1]), head[2], i))
            elif under and i and re.match(r" {0,3}(?!\d+[.)]\s)[^\s#>|\-*]", lines[i - 1]):
                found.append((1 if under[1][0] == "=" else 2, lines[i - 1].strip(), i - 1))
    return found, bool(fence)


def front_matter(text: str) -> tuple[dict[str, str], str] | None:
    """The header's top-level keys with their raw values, and the text below the header."""
    match = re.match(r"---\n(.*?)\n---(?:\n|$)", text, re.S)
    if not match:
        return None
    keys: dict[str, str] = {}
    key = ""
    for line in match[1].split("\n"):
        top = re.match(r"([\w-]+):(?:\s+(.*))?$", line)
        if top:
            key = top[1]
            keys[key] = (top[2] or "").strip()
        elif key and line.strip():
            keys[key] += "\n" + line.strip()
    return keys, text[match.end():]


NEVER_CLOSED = "a code block is never closed"


def argument_names(value: str) -> list[str]:
    """The names in `arguments:`, written as words, as [a, b] or as a list."""
    return re.findall(r"[A-Za-z_][\w-]*", re.sub(r"(^|\s)#.*", "", value))


def check_header(keys: dict[str, str], folder: str) -> list[str]:
    errors = []
    name = keys.get("name", "").strip("\"'")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) or len(name) > 64:
        errors.append(f"name {name!r}: use lowercase letters, numbers and single hyphens, at most 64")
    if name != folder:
        errors.append(f"name {name!r} is not the folder's name, {folder!r}")
    if "claude" in name or "anthropic" in name:
        errors.append(f"name {name!r} holds 'claude' or 'anthropic'")
    raw = keys.get("description", "")
    block = re.match(r"[|>][+-]?\d*\s*\n", raw)
    quoted = len(raw) > 1 and raw[0] in "\"'" and raw[-1] == raw[0]
    text = " ".join((raw[block.end():] if block else raw.strip("\"'") if quoted else raw).split())
    if not text:
        errors.append("the description is missing")
    if len(text) > 1024:
        errors.append(f"the description has {len(text)} characters, at most 1,024 are allowed")
    if re.search(r"</?[A-Za-z][^<>]*>", text):
        errors.append("the description holds an XML tag")
    if not block and not quoted and re.search(r":(\s|$)", text):
        errors.append("the description has a colon followed by a space: put the whole text in quotes")
    return errors


def check_sections(body: str, has_files: bool) -> list[str]:
    heads, still_open = scan(body)
    errors = [NEVER_CLOSED] if still_open else []
    lines = body.split("\n")
    if [h[0] for h in heads].count(1) != 1 or heads[0][0] != 1:
        errors.append("the text starts with one # title, and has no other")
    second = [(title, i) for level, title, i in heads if level == 2]
    titles = [t for t, _ in second]
    for title in dict.fromkeys(titles):
        if title not in SECTIONS:
            errors.append(f"'## {title}' is not one of the sections: {', '.join(SECTIONS)}")
        elif titles.count(title) > 1:
            errors.append(f"'## {title}' is there more than once")
    known = [t for t in titles if t in SECTIONS]
    if known != sorted(known, key=SECTIONS.index):
        errors.append(f"the sections are out of order: {', '.join(known)}")
    if "Steps" not in titles and "Rules" not in titles:
        errors.append("there is neither a Steps nor a Rules section")
    if heads and heads[0][0] == 1:
        end = second[0][1] if second else len(lines)
        purpose = re.sub(r"<!--.*?-->", "", "\n".join(lines[heads[0][2] + 1:end]), flags=re.S)
        if not re.sub(r"(?m)^ {0,3}#.*$|^\s*=+\s*$", "", purpose).strip():
            errors.append("the purpose is missing: say under the title what the skill does")
    if has_files:
        title, start = ("Steps", READ_FILES) if "Steps" in titles else ("Read More", READ_FILES_NO_STEPS)
        text = " ".join("\n".join(lines[dict(second)[title] + 1:]).split()) if title in titles else ""
        if not text.startswith(start):
            errors.append(f"{title} does not start with the paragraph '{start}'")
    return errors


def check_reference(text: str, arguments: list[str]) -> list[str]:
    errors = []
    if len(text) > MAX_CHARS:
        errors.append(f"{len(text):,} characters, at most {MAX_CHARS:,} are allowed: split it")
    for found in sorted(set(FILLED_IN.findall(text))):
        errors.append(f"{found} is filled in only in SKILL.md")
    for name in arguments:
        if re.search(r"\$" + re.escape(name) + r"\b", text):
            errors.append(f"${name} is filled in only in SKILL.md")
    lines = text.rstrip("\n").split("\n")
    heads, still_open = scan(text)
    if still_open:
        errors.append(NEVER_CLOSED)
    if len(lines) > LIST_FROM_LINES:
        second = [(title, i) for level, title, i in heads if level == 2]
        # The list stands above the first section, or is a section of its own.
        if second and second[0][0].lower() in ("contents", "sections", "table of contents"):
            second = second[1:]
        opening = "\n".join(lines[:second[0][1]]) if second else ""
        first = re.search(r"(?m)^\s*(?:[-*]|\d+\.)\s", opening)
        opening = " ".join(opening[first.start():].split()).lower().replace("`", "") if first else ""
        missing = [title for title, _ in second if title.lower().replace("`", "") not in opening]
        if not second:
            errors.append(f"{len(lines)} lines without a ## section")
        elif missing:
            errors.append(f"{len(lines)} lines, and the list at its start lacks: {', '.join(missing)}")
    return errors


def named_paths(text: str, short_names: dict[str, str]) -> set[str]:
    """Every path into the skill's own folders that the text names."""
    paths = {f"{m[1]}/{m[2]}" for m in PATH.finditer(text)
             if text[m.start() - 1:m.start()] != "/" or BEFORE.search(text[:m.start()])}
    for name, folder in short_names.items():
        inside = r"(?<![\w/])" + name + r"\}?/([\w.\-/]*[\w\-/])(?![\w\-/]|\.?[<*{])"
        paths |= {f"{folder}/{rest}" if folder else rest for rest in re.findall(inside, text)}
    return paths


def named_folders(text: str, short_names: dict[str, str]) -> set[str]:
    """Every folder in `references/` that the text names, alone or before a blank or a pattern."""
    for name, folder in short_names.items():
        text = re.sub(r"(?<![\w/])" + name + r"\}?/", f"./{folder}/" if folder else "./", text)
    blanks = {m[1] for m in PATTERN_FOLDER.finditer(text)
              if text[m.start() - 1:m.start()] != "/" or BEFORE.search(text[:m.start()])}
    return blanks | {p.rstrip("/") for p in named_paths(text, {})}


def text_of(file: Path) -> str | None:
    """None for a picture or another file that is not text."""
    try:
        return read(file)
    except UnicodeDecodeError:
        return None


def exists(folder: Path, path: str) -> bool:
    """In the skill's own folder, or in the plugin's, where several skills share files."""
    return (folder / path).exists() or (folder.resolve().parent.parent / path).exists()


def check_skill(folder: Path) -> tuple[list[str], list[str]]:
    """The errors and the warnings of one skill."""
    main = folder / "SKILL.md"
    text = read(main)
    header = front_matter(text)
    if header is None:
        return ["SKILL.md: the header between two --- lines is missing"], []
    keys, body = header
    references = sorted(p for p in (folder / "references").rglob("*")
                        if p.is_file() and not p.name.startswith("."))
    problems = check_header(keys, folder.resolve().name)
    warnings = []

    count = len(text.rstrip("\n").split("\n"))
    if len(text) > MAX_CHARS:
        problems.append(f"{len(text):,} characters, at most {MAX_CHARS:,} are allowed: split it")
    elif len(text) > WARN_CHARS:
        warnings.append(f"SKILL.md: {len(text):,} characters, split it before it reaches {MAX_CHARS:,}")
    if count > MAX_LINES:
        problems.append(f"{count} lines, at most {MAX_LINES} are allowed")
    problems += check_sections(body, bool(references))

    short_names = dict(SHORT_NAME.findall(body))
    paths = named_paths(body, short_names)
    for path in sorted(paths):
        if not exists(folder, path):
            problems.append(f"names {path}, which does not exist (in the user's repository: write <repo>/{path})")
    folders = named_folders(body, short_names)
    for file in references:
        inside = file.relative_to(folder).as_posix()
        parent = file.parent.relative_to(folder).as_posix()
        if inside not in paths and (parent == "references" or parent not in folders):
            problems.append(f"does not name {inside}")
    errors = [f"SKILL.md: {p}" for p in problems]

    arguments = argument_names(keys.get("arguments", ""))
    for file in references:
        content = text_of(file)
        if content is not None:
            inside = file.relative_to(folder).as_posix()
            errors += [f"{inside}: {p}" for p in check_reference(content, arguments)]
            errors += [f"{inside}: names {path}, which does not exist"
                       for path in sorted(named_paths(content, short_names)) if not exists(folder, path)]
    return errors, warnings


def skills_in(folder: Path) -> list[Path]:
    if (folder / "SKILL.md").is_file():
        return [folder]
    return sorted(p.parent for p in folder.glob("*/SKILL.md"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Checks that skills follow docs/skill-structure.md.")
    parser.add_argument("folders", nargs="*", type=Path, default=[Path(__file__).resolve().parent.parent / "skills"])
    parser.add_argument("--skip", action="append", default=[], metavar="NAME", help="a skill that was not moved yet")
    options = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    failed = False
    for folder in options.folders:
        skills = skills_in(folder)
        if not skills:
            print(f"{folder}: no skill found")
            failed = True
        for skill in skills:
            name = skill.resolve().name
            if name in options.skip:
                print(f"{name}: skipped")
                continue
            errors, warnings = check_skill(skill)
            for line in errors:
                print(f"{name}: error: {line}")
            for line in warnings:
                print(f"{name}: warning: {line}")
            if not errors:
                print(f"{name}: ok")
            failed = failed or bool(errors)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
