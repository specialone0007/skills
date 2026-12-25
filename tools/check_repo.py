"""Checks that every skill in this repository has its category and place in the README, its own page and its tests.

    python tools/check_repo.py [repository folder] [--base <commit>]

What a skill needs is listed in docs/adding-a-skill.md.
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

# Text of a skill's section in the README, without its picture. The rest belongs on its page.
BLOCK_CHARS = 1_000
# Skills of one category whose sections may stand open in the README. More are folded away.
CATEGORY_BLOCKS = 5
# docs/adding-a-skill.md, "When One Plugin Is Too Big"
PLUGIN_SKILLS = 12
# Tests of this folder's own scripts. Every other test_*.py belongs to a skill or to a folder in plugins/.
TOOL_TESTS = ("test_kit.py", "test_repo_check.py", "test_skill_tools.py")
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
# The README's titles are pictures, so a section starts with a paragraph that has a name instead of a heading.
START = re.compile(r'(?m)^<p id="([\w-]+)">')
CARD = re.compile(r'(?s)<a href="#([\w-]+)">(?:(?!</a>).)*?-card-(?:(?!</a>).)*</a>')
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
    """The headings and the other places with a name. GitHub numbers a heading that is there more than once:
    settings, settings-1."""
    found: set[str] = set(re.findall(r'<\w+ id="([\w-]+)"', text))
    for title in re.findall(r"(?m)^#{1,6} +(.+?) *#*$", text):
        name = plain = anchor(title)
        count = 0
        while name in found:
            count += 1
            name = f"{plain}-{count}"
        found.add(name)
    return found


def sections(readme: str) -> list[tuple[str, str, bool]]:
    """The name and the text of each section, and whether it stands inside <details>."""
    starts = list(START.finditer(readme))
    ends = [m.start() for m in starts[1:]] + [len(readme)]
    return [(m[1], readme[m.start():end], readme[:m.start()].count("<details") > readme[:m.start()].count("</details>"))
            for m, end in zip(starts, ends)]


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


def check_section(section: str, name: str) -> list[str]:
    page = f"docs/skills/{name}.md"
    errors = check_picture(section, f"{name}-panel", "")
    if not re.search(r'(?s)<a href="%s">\s*<picture>' % re.escape(page), section):
        errors.append(f"the picture does not link to {page}")
    size = len(re.sub(r"<[^>]*>", "", PICTURE.sub("", section)).strip())
    if size > BLOCK_CHARS:
        errors.append(f"{size:,} characters, at most {BLOCK_CHARS:,} are allowed: move the detail to {page}")
    return errors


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
               'as docs/adding-a-skill.md says under "When One Plugin Is Too Big"'
               for plugin, count in counts.items() if count > PLUGIN_SKILLS]
    if newest and not re.search(r"(?m)^\[%s\]: \S+/v%s$" % ((re.escape(newest),) * 2), read(root / "CHANGELOG.md")):
        errors.append(f"CHANGELOG.md: the list of links at the end lacks [{newest}]")
    return errors


def by_category(names: list[str], readme: str) -> dict[str, list[str]]:
    """The skills whose section stands under each category, by the category's name in a link."""
    known, found, category = set(map(anchor, CATEGORIES)), {}, ""
    for name, _, _ in sections(readme):
        if name in names:
            found.setdefault(category, []).append(name)
        else:
            category = name if name in known else ""
            if category:
                found.setdefault(category, [])
    return found


def check_catalogue(root: Path, names: list[str], readme: str) -> list[str]:
    """The card and the section of every skill, and the title of every category. What a plugin of its own shows is free."""
    errors, plugins = [], own_plugins(root)
    cards = [m[1] for m in CARD.finditer(readme)]
    for match in CARD.finditer(readme):
        if match[1] in names:
            errors += [f"README.md: the card of {match[1]}: {e}" for e in check_picture(match[0], f"{match[1]}-card", "")]
        elif match[1] not in plugins:
            errors.append(f"README.md: there is a card for {match[1]}, which is no skill or plugin here")
    parts = sections(readme)
    listed = [name for name, _, _ in parts]
    known = {anchor(title): title for title in CATEGORIES}
    for name in names:
        for what, count in (("card", cards.count(name)), ("section", listed.count(name))):
            if count != 1:
                errors.append(f"README.md: {name} has {count or 'no'} {what}{'s' if count > 1 else ''}")
    history = "".join(releases(root).values())
    errors += [f"CHANGELOG.md: no version names `{name}`" for name in names if history and f"`{name}`" not in history]
    for name, text, _ in parts:
        if name in names:
            errors += [f"README.md: {name}: {e}" for e in check_section(text, name)]
        elif f"{name}-panel-" in text and name not in plugins:
            errors.append(f"README.md: there is a section for {name}, which is no skill or plugin here")
        elif name in known:
            errors += [f"README.md: {known[name]}: {e}" for e in check_picture(text, f"section-{name}", "")]
    errors += [f"README.md: {known[c]} is there more than once" for c in known if listed.count(c) > 1]
    for category, members in by_category(names, readme).items():
        if not category:
            errors.append(f"README.md: {', '.join(members)}: under no category. There are: {', '.join(CATEGORIES)}")
        elif not members:
            errors.append(f"README.md: {known[category]} has a title but no skill")
        elif len(members) > CATEGORY_BLOCKS and not all(inside for name, _, inside in parts if name in members):
            errors.append(f"README.md: {known[category]}: {len(members)} skills, and more than {CATEGORY_BLOCKS} "
                          "are folded into one <details> block")
    in_order, cards = ([name for name in found if name in names] for found in (listed, cards))
    if sorted(cards) == sorted(in_order) and cards != in_order:
        errors.append("README.md: the cards do not stand in the order of the sections")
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
    readme = read(root / "README.md")
    for file in sorted((root / ".github" / "assets").glob("*.svg")):
        if file.stem.startswith(("section-", "button-")):
            if file.name not in readme:
                errors.append(f".github/assets/{file.name}: the README does not show it")
        elif file.stem not in shared and not any(file.stem.startswith(f"{name}-") for name in [*names, *plugins]):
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
    errors += check_plugins(root, names, by_category(names, readme))
    errors += check_version(root, base)
    for file in [root / "README.md", *sorted((root / "docs").rglob("*.md"))]:
        errors += [f"{file.relative_to(root).as_posix()}: {e}" for e in check_links(file)]
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Checks that every skill has its README card and section, page and tests.")
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--base", metavar="COMMIT", help="the main branch before this change")
    options = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    errors = check(options.root, options.base)
    for line in errors:
        print(f"error: {line}")
    if not errors:
        print("ok: every skill has its card and section in the README, its page and its tests")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
