"""Checks that every skill in this repository has its category and place in the README, its own page and its tests.

    python tools/check_repo.py [repository folder] [--base <commit>]

What a skill needs is listed in docs/skill-structure.md, "Adding A Skill To This Repository".
With --base, a skill that this branch changed needs a version the commit does not have.
Prints one line per problem. Exit 0 means none, 1 means some.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# Text of a skill's block in the README, without its picture. The rest belongs on its page.
BLOCK_CHARS = 1_000
# Skills of one category whose blocks may stand open in the README. More are folded away.
CATEGORY_BLOCKS = 5
# The last column of the README table, so that each row stays one line.
ROW_CHARS = 55
# docs/skill-structure.md, "When One Plugin Is Too Big"
PLUGIN_SKILLS = 12
# Tests of this folder's own scripts. Every other test_*.py belongs to a skill or to a folder in plugins/.
TOOL_TESTS = ("test_draw_pictures.py", "test_repo_check.py", "test_skill_tools.py")
# Where someone would look for a skill first. One shows in the README once it has a skill.
CATEGORIES = [
    "Git and Pull Requests",
    "Frontend",
    "Backend and Data",
    "Audits and Quality",
    "Docs",
    "Videos and Posts",
]
PICTURES = ("wide", "narrow")
# A way out of the skill's own folder. `npx skills` installs that folder alone, so the file would be missing.
OUTSIDE = re.compile(r"CLAUDE_PLUGIN_ROOT|(?:\.\./)+[\w./-]+")
HEAD = "| Category | Skill | What It Does |"
ROW = re.compile(r"\| *\[([^\]]+)\]\(#([\w-]+)\) *\| *\[`([\w-]+)`\]\(([^)\s]+)\) *\| *\S.*? *\|")
ROW_FORM = "| [Category](#category) | [`skill`](docs/skills/skill.md) | What it does |"
FENCE = re.compile(r"(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[`~]*\s*$")
PICTURE = re.compile(r"(?s)<picture>.*?</picture>")
INLINE_CODE = re.compile(r"(`+)(?!`).+?(?<!`)\1(?!`)")
LINK = re.compile(r"\]\(([^)\s]+)(?:\s+[\"'(][^)]*)?\)|(?:src|srcset|href)=\"([^\"\s]+)\"")


def read(path: Path) -> str:
    return FENCE.sub("", path.read_text(encoding="utf-8-sig").replace("\r\n", "\n"))


def anchor(title: str) -> str:
    """The name GitHub gives a heading in a link."""
    return re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")


def anchors(text: str) -> set[str]:
    """GitHub numbers a heading that is there more than once: settings, settings-1."""
    found: set[str] = set()
    for title in re.findall(r"(?m)^#{1,6} +(.+?) *#*$", text):
        name = plain = anchor(title)
        count = 0
        while name in found:
            count += 1
            name = f"{plain}-{count}"
        found.add(name)
    return found


def blocks(text: str, level: int) -> dict[str, str]:
    """The text under each heading of this level, by the heading's anchor. It ends at the next
    heading of this level or a higher one."""
    found: dict[str, str] = {}
    for part in re.split(r"(?m)^(?=#{1,%d} )" % level, text):
        head = re.match(r"(#+) +(.+?) *(?:\n|$)", part)
        if head and len(head[1]) == level:
            found[anchor(head[2])] = part[head.end():]
    return found


def check_picture(text: str, name: str, before: str) -> list[str]:
    """`before` is the way from the file to the repository's top folder."""
    found = PICTURE.search(text)
    if not found:
        return ["has no picture of the skill"]
    errors = [f"the picture does not use {name}-{kind}.svg" for kind in PICTURES
              if f'"{before}.github/assets/{name}-{kind}.svg"' not in found[0]]
    if not re.search(r'\salt="[^"]+"', found[0]):
        errors.append("the picture has no alt text")
    return errors


def check_links(file: Path) -> list[str]:
    """Links to a file or a heading that is not there. Links to other sites are not followed."""
    errors = []
    for match in LINK.finditer(INLINE_CODE.sub("code", read(file))):
        link = match[1] or match[2]
        if re.match(r"[a-z][a-z+.-]*:", link):
            continue
        path, _, heading = link.partition("#")
        target = file.parent / path if path else file
        if not target.exists():
            errors.append(f"links to {link}, which does not exist")
        elif heading and target.suffix == ".md" and not re.fullmatch(r"L\d+(-L\d+)?", heading) \
                and heading not in anchors(read(target)):
            errors.append(f"links to {link}, and there is no such heading")
    return errors


def check_block(block: str, name: str, before: str, page: str) -> list[str]:
    errors = check_picture(block, name, before)
    if f"]({page})" not in block:
        errors.append(f"does not link to {page}")
    size = len(re.sub(r"<[^>]*>", "", PICTURE.sub("", block)).strip())
    if size > BLOCK_CHARS:
        errors.append(f"{size:,} characters, at most {BLOCK_CHARS:,} are allowed: move the detail to {page}")
    return errors


def folded(section: str) -> bool:
    """Whether every block of the section stands inside <details>."""
    starts = [m.start() for m in re.finditer(r"(?m)^### ", section)]
    return all(section[:i].count("<details") > section[:i].count("</details>") for i in starts)


def releases(root: Path) -> dict[str, str]:
    """The changelog's text for each version, newest first."""
    file = root / "CHANGELOG.md"
    parts = re.split(r"(?m)^## \[(\d[\w.]*)\].*$", read(file)) if file.is_file() else []
    return dict(zip(parts[1::2], parts[2::2]))


def load(file: Path) -> dict:
    return json.loads(file.read_text(encoding="utf-8-sig")) if file.is_file() else {}


def git(root: Path, *args: str) -> str | None:
    """What Git prints. None without Git, or when the command fails."""
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8")
    except OSError:
        return None
    return done.stdout if done.returncode == 0 else None


def changed_since(root: Path, commit: str) -> list[str] | None:
    """The skills that differ from this commit, with files that are not added to Git yet.
    None when the commit is not there."""
    paths = git(root, "diff", "--name-only", "--no-renames", "-z", "--end-of-options", commit, "--", "skills")
    if paths is None:
        return None
    paths += git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", "skills") or ""
    return sorted({path.split("/")[1] for path in paths.split("\0") if path})


def number(version: str) -> list[int]:
    return [int(part) for part in re.findall(r"\d+", version)]


def check_version(root: Path, base: str | None) -> list[str]:
    """A plugin is served from the main branch, and people get a change only with a new version.
    So each merge that changes a skill has its own version, and the changelog names the skill there.
    A merge can still wait for its release when the next one comes, so all entries since the last release count."""
    texts = releases(root)
    versions = list(texts)
    if not versions:
        return []
    newest = versions[0]
    errors = []
    highest = max(versions, key=number)
    if number(newest) < number(highest):
        errors.append(f"CHANGELOG.md: version {newest} stands on top, and {highest} is higher: the newest version is the highest")
    changed = changed_since(root, f"refs/tags/v{newest}")
    if changed:
        errors.append(f"skills: {', '.join(changed)} changed since version {newest} was released, and people who have the "
                      "plugin only get it with a new version: raise it, and say in CHANGELOG.md what changed")
    elif changed is None:  # not released yet
        for i, version in enumerate(versions[1:], 1):
            changed = changed_since(root, f"refs/tags/v{version}")
            if changed is not None:
                since = "".join(texts[v] for v in versions[:i])
                errors += [f"CHANGELOG.md: {name} changed since version {version} was released, and no newer version names `{name}`"
                           for name in changed if f"`{name}`" not in since]
                break
    if base:
        # Only what this branch changed: the main branch can have newer skills than the branch started from.
        start = (git(root, "merge-base", "--end-of-options", base, "HEAD") or base).strip()
        changed, log = changed_since(root, start), git(root, "show", f"{base}:CHANGELOG.md")
        if changed is None:
            errors.append(f"--base {base}: there is no such commit here")
        elif not errors and changed and log and re.search(r"(?m)^## \[%s\]" % re.escape(newest), log):
            errors.append(f"skills: {', '.join(changed)} changed, and version {newest} is on the main branch already: "
                          "raise it, and say in CHANGELOG.md what changed")
        elif not errors and changed:
            errors += [f"CHANGELOG.md: {name} changed, and version {newest} does not name `{name}`"
                       for name in changed if f"`{name}`" not in texts[newest]]
    return errors


def own_plugins(root: Path) -> list[str]:
    """The plugins that are no part of the skills, such as one with hooks."""
    return sorted(p.name for p in (root / "plugins").glob("*") if p.is_dir())


def check_plugins(root: Path, names: list[str], categories: dict[str, list[str]]) -> list[str]:
    """The version, and the skills of each plugin: all of them, or the ones in its `skills` list."""
    errors = []
    folder = ".claude-plugin"
    listed = load(root / folder / "marketplace.json").get("plugins", [])
    entries = [p for p in listed if p.get("source") == "./"]
    if (root / "hooks").exists():
        errors.append("hooks/: these would run for everyone who has the skills. Give them a plugin of their own in plugins/<name>/")
    errors += [f"{folder}/marketplace.json: there is no plugin with the source ./plugins/{name}, so nobody can install it"
               for name in own_plugins(root) if f"./plugins/{name}" not in [p.get("source") for p in listed]]
    lists = {p.get("name"): p["skills"] for p in entries if "skills" in p}
    manifest = root / folder / "plugin.json"
    if lists:
        if manifest.is_file():
            errors.append(f"{folder}/plugin.json: delete it, since plugins with a skills list do not load next to it")
        errors += [f'{folder}/marketplace.json: {p.get("name")} needs a skills list and "strict": false, like the others'
                   for p in entries if "skills" not in p or p.get("strict") is not False]
        versions = {f"{folder}/marketplace.json: {p.get('name')}": p.get("version") for p in entries}
        for category, members in categories.items():
            if category not in lists:
                errors.append(f"{folder}/marketplace.json: there is no plugin named {category} for the skills of that category")
                continue
            reached = {path.rstrip("/").split("/")[-1] for path in lists[category]}
            errors += [f"{folder}/marketplace.json: {category} does not list skills/{name}" for name in members if name not in reached]
            errors += [f"{folder}/marketplace.json: {category} lists {name}, a skill of another category"
                       for name in names if name in reached and name not in members]
        errors += [f"{folder}/marketplace.json: {plugin} lists {path}, which is no skill here" for plugin, paths in lists.items()
                   for path in paths if path.rstrip("/") not in {f"./skills/{name}" for name in names}]
        counts = {plugin: len(paths) for plugin, paths in lists.items()}
    else:
        if not manifest.is_file():
            return [f"{folder}/plugin.json is missing"]
        versions = {f"{folder}/plugin.json": load(manifest).get("version")}
        counts = {"the plugin": len(names)}
    newest = next(iter(releases(root)), None)
    errors += [f"{place}: version {version}, and the newest in CHANGELOG.md is {newest}"
               for place, version in versions.items() if version != newest]
    errors += [f"{plugin} has {count} skills, at most {PLUGIN_SKILLS} are allowed: split "
               f"{'the category in two' if plugin in categories else 'it'}, "
               'as docs/skill-structure.md says under "When One Plugin Is Too Big"'
               for plugin, count in counts.items() if count > PLUGIN_SKILLS]
    if newest and not re.search(r"(?m)^\[%s\]: \S+/v%s$" % ((re.escape(newest),) * 2), read(root / "CHANGELOG.md")):
        errors.append(f"CHANGELOG.md: the list of links at the end lacks [{newest}]")
    return errors


def table_rows(readme: str) -> tuple[list[tuple[str, ...]], list[str]]:
    """The rows of the skills table, and what is wrong with its form."""
    lines = [line.rstrip() for line in readme.split("\n")]
    if lines.count(HEAD) != 1:
        return [], [f"README.md: the table of skills starts with one line {HEAD}"]
    start = lines.index(HEAD) + 2
    end = next((i for i in range(start, len(lines)) if not lines[i].startswith("|")), len(lines))
    rows, errors = [], []
    for line in lines[start:end]:
        match = ROW.fullmatch(line)
        if match and line.count("|") == 4:
            rows.append(match.groups())
            size = len(line.split("|")[3].strip())
            if size > ROW_CHARS:
                errors.append(f"README.md: {match[3]}: the last column of the table has {size} characters, "
                              f"at most {ROW_CHARS} are allowed")
        else:
            errors.append(f"README.md: the row {line[:70]!r} does not have the form {ROW_FORM}")
    if any(re.match(r"\s*\|.*\]\(docs/skills/", line) for line in lines[end:]):
        errors.append("README.md: a row stands below the end of the table: take out the empty line before it")
    return rows, errors


def check_catalogue(root: Path, names: list[str], readme: str) -> list[str]:
    """The table, the categories and the block of every skill."""
    rows, errors = table_rows(readme)
    sections = blocks(readme, 2)
    known = {anchor(title): title for title in CATEGORIES}
    listed: dict[str, list[str]] = {}
    order, seen = [], set()
    for title, category, name, link in rows:
        if name not in names:
            errors.append(f"README.md: the table lists {name}, which is no skill here")
            continue
        if name in seen:
            errors.append(f"README.md: the table lists {name} more than once")
            continue
        seen.add(name)
        if link != f"docs/skills/{name}.md":
            errors.append(f"README.md: {name}: the table links to {link}, not to docs/skills/{name}.md")
        if known.get(category) != title:
            errors.append(f"README.md: {name}: the category [{title}](#{category}) is not one of: {', '.join(CATEGORIES)}")
            continue
        order.append(category)
        listed.setdefault(category, []).append(name)
    errors += [f"README.md: the table has no row for {name}" for name in names if name not in seen]
    history = "".join(releases(root).values())
    errors += [f"CHANGELOG.md: no version names `{name}`" for name in names if history and f"`{name}`" not in history]
    if any(category in order[:i] and order[i - 1] != category for i, category in enumerate(order)):
        errors.append("README.md: the rows of one category do not stand together in the table")

    twice = [anchor(h) for h in re.findall(r"(?m)^## +(.+?) *$", readme)]
    errors += [f"README.md: there is more than one ## section for {known[c]}" for c in known if twice.count(c) > 1]
    if re.search(r"[^\n]\n### ", readme):
        errors.append("README.md: a ### heading needs an empty line before it, or GitHub shows it as plain text")
    for category, members in listed.items():
        title = known[category]
        if category not in sections:
            errors.append(f"README.md: there is no ## section for {title}")
            continue
        found = blocks(sections[category], 3)
        for name in members:
            if name not in found:
                errors.append(f"README.md: there is no section for {name} under {title}")
            else:
                errors += [f"README.md: {name}: {e}"
                           for e in check_block(found[name], name, "", f"docs/skills/{name}.md")]
        errors += [f"README.md: {title}: the section {name} is no skill of this category"
                   for name in found if name not in members]
        if len(members) > CATEGORY_BLOCKS and not folded(sections[category]):
            errors.append(f"README.md: {title}: {len(members)} skills, and more than {CATEGORY_BLOCKS} "
                          "are folded into one <details> block")
    errors += [f"README.md: {known[c]} has a section but no skill" for c in sections if c in known and c not in listed]
    return errors


def check_leftovers(root: Path, names: list[str]) -> list[str]:
    """Files of a skill that was renamed or removed, and skills in a place where nobody finds them."""
    errors = [f"skills/{p.name}: a folder without a SKILL.md of its own. Every skill stands directly in skills/"
              for p in sorted((root / "skills").iterdir()) if p.is_dir() and not (p / "SKILL.md").is_file()]
    pages = sorted((root / "docs" / "skills").glob("*.md"))
    errors += [f"docs/skills/{p.name}: there is no skill with this name" for p in pages if p.stem not in names]
    plugins = own_plugins(root)
    # A skill can have more pictures. A category has only these, or "Docs" would claim every docs-*.svg.
    shared = {f"{name}-{kind}" for name in ["header", *map(anchor, CATEGORIES)] for kind in PICTURES}
    for file in sorted((root / ".github" / "assets").glob("*.svg")):
        if file.stem not in shared and not any(file.stem.startswith(f"{name}-") for name in [*names, *plugins]):
            errors.append(f".github/assets/{file.name}: there is no skill, category or plugin with this name")
    stems = [f"test_{name.replace('-', '_')}" for name in [*names, *plugins]]
    errors += [f"tests/{p.name}: name it test_<skill>.py or test_<skill>_<topic>.py, after a skill that is here"
               for p in sorted((root / "tests").glob("test_*.py"))
               if p.name not in TOOL_TESTS and not any(p.stem == s or p.stem.startswith(s + "_") for s in stems)]
    errors += [f"{p.relative_to(root).as_posix()}: never runs there, move it to tests/"
               for p in sorted((root / "tests").glob("*/**/test_*.py"))]
    errors += [f"tests/{p.parent.name}/: there is no skill with this name"
               for p in sorted((root / "tests").glob("*/tasks.md")) if p.parent.name not in names]
    return errors


def way_out(root: Path, skill: Path, file: Path, text: str) -> str | None:
    """The first path in the text that needs something outside the skill's folder. A `../` path counts only
    when it leads to something in this repository: others are examples, or a user's own files."""
    for found in OUTSIDE.findall(text):
        if found == "CLAUDE_PLUGIN_ROOT":
            return found
        for start in (file.parent, skill):  # a skill's files write paths from their own folder or from the skill's
            target = Path(os.path.normpath(start / found.rstrip(".")))
            if target.exists() and root in target.parents and target not in (skill, *skill.parents) \
                    and skill not in target.parents:
                return found
    return None


def check_skill(root: Path, name: str) -> list[str]:
    errors = []
    page = root / "docs" / "skills" / f"{name}.md"
    if not page.is_file():
        errors.append(f"docs/skills/{name}.md is missing")
    else:
        text = read(page)
        title = re.match(r"# +(.+?) *\n", text)
        if not title or anchor(title[1]) != name:
            errors.append(f"docs/skills/{name}.md: does not start with a # title that matches {name}")
        errors += [f"docs/skills/{name}.md: {e}" for e in check_picture(text, name, "../../")]

    if not (root / "tests" / name / "tasks.md").is_file():
        errors.append(f"tests/{name}/tasks.md is missing")
    script_tests = f"test_{name.replace('-', '_')}.py"
    if (root / "skills" / name / "scripts").is_dir() and not (root / "tests" / script_tests).is_file():
        errors.append(f"tests/{script_tests} is missing, and the skill has scripts")
    for file in sorted(p for p in (root / "skills" / name).rglob("*") if p.is_file()):
        try:
            found = way_out(root, root / "skills" / name, file, file.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            continue
        if found:
            errors.append(f"{file.relative_to(root).as_posix()}: names {found}, outside the skill's own folder. "
                          "A skill can be installed alone, so copy what it needs into it")
    return errors


def check(root: Path, base: str | None = None) -> list[str]:
    names = sorted(p.parent.name for p in (root / "skills").glob("*/SKILL.md"))
    if not names:
        return ["skills: no skill found"]
    errors = [e for name in names for e in check_skill(root, name)]
    readme = read(root / "README.md")
    errors += check_catalogue(root, names, readme)
    errors += check_leftovers(root, names)
    categories: dict[str, list[str]] = {}
    for _, category, name, *_ in table_rows(readme)[0]:
        categories.setdefault(category, []).append(name)
    errors += check_plugins(root, names, categories)
    errors += check_version(root, base)
    for file in [root / "README.md", *sorted((root / "docs").rglob("*.md"))]:
        errors += [f"{file.relative_to(root).as_posix()}: {e}" for e in check_links(file)]
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Checks that every skill has its README block, page and tests.")
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--base", metavar="COMMIT", help="the main branch before this change")
    options = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    errors = check(options.root, options.base)
    for line in errors:
        print(f"error: {line}")
    if not errors:
        print("ok: every skill has its README block, its page and its tests")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
