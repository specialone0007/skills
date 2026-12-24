"""Tests for tools/check_repo.py.

Each test builds a small repository in a temporary folder and breaks one thing. Standard library only:

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_repo", ROOT / "tools" / "check_repo.py")
repo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repo)


def picture(before=""):
    return (f'<picture>\n<source srcset="{before}.github/assets/my-skill-narrow.svg">\n'
            f'<img src="{before}.github/assets/my-skill-wide.svg" alt="What it does.">\n</picture>\n')


ROW = "| [Docs](#docs) | [`my-skill`](docs/skills/my-skill.md) | Makes a thing |"
README = f"""# Skills

| Category | Skill | What It Does |
| --- | --- | --- |
{ROW}

## Docs

### My Skill

{picture()}
Makes a thing.

[More](docs/skills/my-skill.md)

## Tests

```bash
### My Skill
[`other`](#nowhere)
```
"""
LINK = "[0.1.0]: https://x.org/me/skills/releases/tag/v0.1.0\n"
CHANGELOG = "# Changelog\n\n## [0.1.0] - 2026-01-01\n\n- `my-skill`: new.\n\n" + LINK
PAGE = f"# My Skill\n\n{picture('../../')}\nAll about it. [Back](../../README.md#docs)\n"


class RepoCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.write("README.md", README)
        self.write("docs/skills/my-skill.md", PAGE)
        self.write("skills/my-skill/SKILL.md", "---\nname: my-skill\n---\n")
        self.write("tests/my-skill/tasks.md", "# Tasks\n")
        self.write("CHANGELOG.md", CHANGELOG)
        self.write(".claude-plugin/marketplace.json", '{"owner": {"url": "https://x.org/me"}}')
        self.write(".claude-plugin/plugin.json", '{"version": "0.1.0"}')
        for kind in repo.PICTURES:
            self.write(f".github/assets/my-skill-{kind}.svg", "<svg/>")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def one_error(self, *parts):
        errors = repo.check(self.root)
        self.assertEqual(len(errors), 1, errors)
        for part in parts:
            self.assertIn(part, errors[0])

    def test_this_repository_has_no_errors(self):
        self.assertEqual(repo.check(ROOT), [])

    def test_a_complete_skill_has_no_errors(self):
        self.assertEqual(repo.check(self.root), [])

    def test_windows_line_endings_change_nothing(self):
        self.write("README.md", README.replace("\n", "\r\n"))
        self.write("docs/skills/my-skill.md", PAGE.replace("\n", "\r\n"))
        self.assertEqual(repo.check(self.root), [])

    def test_the_table_row_is_needed(self):
        self.write("README.md", README.replace(ROW + "\n", ""))
        self.assertIn("the table has no row for my-skill", "\n".join(repo.check(self.root)))

    def test_the_readme_section_is_needed(self):
        self.write("README.md", README.replace("### My Skill\n\n", "### Another Name\n\n", 1))
        errors = "\n".join(repo.check(self.root))
        self.assertIn("there is no section for my-skill under Docs", errors)
        self.assertIn("Docs: the section another-name is no skill of this category", errors)

    def test_the_section_shows_the_picture(self):
        self.write("README.md", README.replace(picture(), ""))
        self.one_error("README.md: my-skill: has no picture")

    def test_the_picture_has_every_version(self):
        self.write("README.md", README.replace("my-skill-narrow.svg", "my-skill-wide.svg"))
        self.one_error("does not use my-skill-narrow.svg")

    def test_the_picture_file_exists(self):
        (self.root / ".github/assets/my-skill-narrow.svg").unlink()
        errors = repo.check(self.root)
        self.assertEqual(len(errors), 2, errors)  # from the README and from the page
        self.assertTrue(all("my-skill-narrow.svg, which does not exist" in e for e in errors), errors)

    def test_the_picture_has_alt_text(self):
        self.write("README.md", README.replace('alt="What it does."', 'alt=""'))
        self.one_error("the picture has no alt text")

    def test_the_section_links_to_the_page(self):
        self.write("README.md", README.replace("[More](docs/skills/my-skill.md)", ""))
        self.one_error("does not link to docs/skills/my-skill.md")

    def test_the_section_stays_short(self):
        self.write("README.md", README.replace("Makes a thing.\n", "Makes a thing.\n" + "word " * 200, 1))
        self.one_error("at most 1,000 are allowed", "docs/skills/my-skill.md")

    def test_the_page_is_needed(self):
        (self.root / "docs/skills/my-skill.md").unlink()
        errors = "\n".join(repo.check(self.root))
        self.assertIn("docs/skills/my-skill.md is missing", errors)

    def test_the_page_has_the_title_and_the_picture(self):
        self.write("docs/skills/my-skill.md", "# Something Else\n")
        errors = "\n".join(repo.check(self.root))
        self.assertIn("title that matches my-skill", errors)
        self.assertIn("docs/skills/my-skill.md: has no picture", errors)

    def test_the_tasks_are_needed(self):
        (self.root / "tests/my-skill/tasks.md").unlink()
        self.one_error("tests/my-skill/tasks.md is missing")

    def test_scripts_need_tests(self):
        self.write("skills/my-skill/scripts/run.py", "")
        self.one_error("tests/test_my_skill.py is missing")
        self.write("tests/test_my_skill.py", "")
        self.assertEqual(repo.check(self.root), [])

    def test_a_page_or_row_without_a_skill_is_an_error(self):
        self.write("docs/skills/old-skill.md", "# Old Skill\n")
        self.one_error("docs/skills/old-skill.md: there is no skill")
        (self.root / "docs/skills/old-skill.md").unlink()
        self.write("README.md", README.replace(ROW, ROW.replace("my-skill", "old-skill") + "\n" + ROW))
        self.assertIn("the table lists old-skill, which is no skill here", "\n".join(repo.check(self.root)))

    def test_the_category_is_one_of_the_list(self):
        self.write("README.md", README.replace("[Docs](#docs)", "[Misc](#misc)").replace("## Docs", "## Misc"))
        errors = "\n".join(repo.check(self.root))
        self.assertIn("the category [Misc](#misc) is not one of", errors)

    def test_the_section_stands_under_its_category(self):
        self.write("README.md", README.replace("## Docs", "## Frontend", 1))
        errors = "\n".join(repo.check(self.root))
        self.assertIn("there is no ## section for Docs", errors)
        self.assertIn("Frontend has a section but no skill", errors)

    def test_a_skill_is_listed_once(self):
        self.write("README.md", README.replace(ROW, ROW + "\n" + ROW))
        self.one_error("lists my-skill more than once")

    def add_skills(self, count, category="Docs", first="extra"):
        """More skills of one category, as (rows, sections with the README's paths)."""
        rows, sections = [], []
        for name in [f"{first}-{i}" for i in range(count)]:
            title = name.replace("-", " ").title()
            text = picture().replace("my-skill", name)
            self.write(f"skills/{name}/SKILL.md", f"---\nname: {name}\n---\n")
            self.write(f"tests/{name}/tasks.md", "# Tasks\n")
            self.write(f"docs/skills/{name}.md", f"# {title}\n\n{picture('../../').replace('my-skill', name)}")
            for kind in repo.PICTURES:
                self.write(f".github/assets/{name}-{kind}.svg", "<svg/>")
            rows.append(f"| [{category}](#{repo.anchor(category)}) | [`{name}`](docs/skills/{name}.md) | More |")
            sections.append(f"### {title}\n\n{text}\nMore.\n\n[More](docs/skills/{name}.md)\n\n")
        self.write("CHANGELOG.md", (self.root / "CHANGELOG.md").read_text(encoding="utf-8")
                   + "".join(f"- `{first}-{i}`: new.\n" for i in range(count)))
        return rows, sections

    def readme_with(self, rows, sections):
        return README.replace(ROW, "\n".join([ROW, *rows])).replace("## Tests\n", "".join(sections) + "## Tests\n")

    def test_a_big_category_is_folded(self):
        self.write("README.md", self.readme_with(*self.add_skills(repo.CATEGORY_BLOCKS - 1)))
        self.assertEqual(repo.check(self.root), [])
        rows, sections = self.add_skills(repo.CATEGORY_BLOCKS)
        readme = self.readme_with(rows, sections)
        self.write("README.md", readme)
        self.one_error("Docs: 6 skills, and more than 5 are folded")
        whole = readme.replace("## Docs\n", "## Docs\n\n<details>\n<summary>All</summary>\n").replace(
            "## Tests\n", "</details>\n\n## Tests\n")
        self.write("README.md", whole)
        self.assertEqual(repo.check(self.root), [])
        self.write("README.md", whole.replace("### Extra 2", "</details>\n\n### Extra 2"))
        self.one_error("Docs: 6 skills, and more than 5 are folded")

    def test_one_plugin_has_a_limit(self):
        groups = [self.add_skills(4, c, f) for c, f in (("Docs", "extra"), ("Frontend", "page"), ("Backend and Data", "data"))]
        rows = [r for g in groups for r in g[0]]
        sections = [*groups[0][1], "## Frontend\n\n", *groups[1][1], "## Backend and Data\n\n", *groups[2][1]]
        self.write("README.md", self.readme_with(rows, sections))
        self.one_error("the plugin has 13 skills, at most 12", "When One Plugin Is Too Big")

    def test_a_skill_in_a_category_folder_is_an_error(self):
        self.write("skills/frontend/deep-skill/SKILL.md", "---\nname: deep-skill\n---\n")
        self.one_error("skills/frontend: a folder without a SKILL.md")

    def test_the_version_is_the_newest_in_the_changelog(self):
        self.write(".claude-plugin/plugin.json", '{"version": "0.0.9"}')
        self.one_error("version 0.0.9, and the newest in CHANGELOG.md is 0.1.0")

    def test_a_skill_is_in_the_changelog(self):
        self.write("CHANGELOG.md", "# Changelog\n\n## [0.1.0] - 2026-01-01\n\n- Something.\n\n" + LINK)
        self.one_error("CHANGELOG.md: no version names `my-skill`")

    def test_the_row_has_one_form(self):
        for row in (ROW + " 0.1.0 |", ROW.replace(" Makes a thing |", ""), ROW.replace("[Docs](#docs)", "Docs"), ROW.replace("`my-skill`", "my-skill")):
            self.write("README.md", README.replace(ROW, row))
            self.assertIn("does not have the form | [Category](#category)", "\n".join(repo.check(self.root)))

    def test_the_row_stays_one_line(self):
        self.write("README.md", README.replace("Makes a thing |", "x" * 55 + " |"))
        self.assertEqual(repo.check(self.root), [])
        self.write("README.md", README.replace("Makes a thing |", "x" * 56 + " |"))
        self.one_error("my-skill: the last column of the table has 56 characters")

    def test_an_empty_line_in_the_table_is_an_error(self):
        self.write("README.md", README.replace(ROW, "\n" + ROW))
        self.assertIn("a row stands below the end of the table", "\n".join(repo.check(self.root)))

    def test_a_heading_needs_an_empty_line_before_it(self):
        self.write("README.md", README.replace("## Docs\n\n", "## Docs\n\nText.\n", 1))
        self.one_error("needs an empty line before it")

    def test_a_category_stands_there_once(self):
        self.write("README.md", README.replace("## Tests", "## Docs\n\n## Tests"))
        self.assertIn("more than one ## section for Docs", "\n".join(repo.check(self.root)))

    def test_the_changelog_links_to_its_version(self):
        text = (self.root / "CHANGELOG.md").read_text(encoding="utf-8")
        self.write("CHANGELOG.md", text.replace(LINK, ""))
        self.one_error("the list of links at the end lacks [0.1.0]")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=T", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    def test_a_change_after_a_release_needs_a_new_version(self):
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "start")
        self.write("skills/my-skill/SKILL.md", "---\nname: my-skill\n---\nChanged.\n")
        self.assertEqual(repo.check(self.root), [])  # version 0.1.0 is not released yet
        self.git("tag", "v0.1.0")
        self.one_error("my-skill changed since version 0.1.0 was released")
        self.write("CHANGELOG.md", CHANGELOG.replace("## [0.1.0]", "## [0.2.0] - 2026-02-01\n\n- Something else.\n\n## [0.1.0]")
                   + LINK.replace("0.1.0", "0.2.0"))
        self.write(".claude-plugin/plugin.json", '{"version": "0.2.0"}')
        self.one_error("my-skill changed since version 0.1.0 was released, and no newer version names `my-skill`")
        self.write("CHANGELOG.md", (self.root / "CHANGELOG.md").read_text(encoding="utf-8").replace("Something else", "`my-skill`: more"))
        self.assertEqual(repo.check(self.root), [])
        self.write("CHANGELOG.md", CHANGELOG)
        self.write(".claude-plugin/plugin.json", '{"version": "0.1.0"}')
        self.git("checkout", "-q", "--", "skills")
        self.write("docs/note.md", "# Note\n")  # no skill, so no new version
        self.assertEqual(repo.check(self.root), [])

    def test_two_merges_do_not_share_a_version(self):
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "first merge, not released yet")
        self.write("docs/note.md", "# Note\n")
        self.assertEqual(repo.check(self.root, "HEAD"), [])  # no skill changed
        self.write("skills/my-skill/SKILL.md", "---\nname: my-skill\n---\nChanged.\n")
        self.assertEqual(repo.check(self.root), [])
        errors = repo.check(self.root, "HEAD")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("my-skill changed, and version 0.1.0 is on the main branch already", errors[0])
        self.write("CHANGELOG.md", CHANGELOG.replace("## [0.1.0]", "## [0.2.0] - 2026-02-01\n\n- `my-skill`: more.\n\n## [0.1.0]")
                   + LINK.replace("0.1.0", "0.2.0"))
        self.write(".claude-plugin/plugin.json", '{"version": "0.2.0"}')
        self.assertEqual(repo.check(self.root, "HEAD"), [])
        self.assertIn("there is no such commit here", "\n".join(repo.check(self.root, "gone")))

    def test_a_branch_behind_main_answers_for_its_own_changes(self):
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "start")
        self.git("checkout", "-q", "-b", "mine")
        self.git("checkout", "-q", "main")
        self.write("skills/my-skill/SKILL.md", "---\nname: my-skill\n---\nChanged on main.\n")
        self.git("commit", "-q", "-a", "-m", "another merge")
        self.git("checkout", "-q", "mine")
        self.write("docs/note.md", "# Note\n")
        self.assertEqual(repo.check(self.root, "main"), [])
        self.write("skills/my-skill/SKILL.md", "---\nname: my-skill\n---\nChanged here.\n")
        self.assertIn("my-skill changed, and version 0.1.0 is on the main branch already",
                      "\n".join(repo.check(self.root, "main")))

    def test_a_file_that_git_does_not_know_yet_is_a_change(self):
        self.write(".gitignore", "*.log\n")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "start")
        self.git("tag", "v0.1.0")
        self.write("skills/my-skill/run.log", "ignored\n")
        self.assertEqual(repo.check(self.root, "HEAD"), [])
        self.write("skills/my-skill/references/new.md", "# New\n")
        self.one_error("my-skill changed since version 0.1.0 was released")

    def test_a_merge_can_wait_for_its_release(self):
        """my-skill 0.2.0 is merged and not released yet when the next skill comes with 0.3.0."""
        entry = "## [{}] - 2026-02-01\n\n- `{}`: changed.\n\n".format
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "start")
        self.git("tag", "v0.1.0")
        self.write("skills/my-skill/SKILL.md", "---\nname: my-skill\n---\nChanged.\n")
        self.git("commit", "-q", "-a", "-m", "0.2.0")
        self.write("README.md", self.readme_with(*self.add_skills(1)))
        self.write("CHANGELOG.md", CHANGELOG.replace("## [0.1.0]", entry("0.3.0", "extra-0") + entry("0.2.0", "my-skill")
                   + "## [0.1.0]").replace("- `my-skill`: new.", "- `my-skill` and `extra-0`: new.") + LINK.replace("0.1.0", "0.3.0"))
        self.write(".claude-plugin/plugin.json", '{"version": "0.3.0"}')
        self.git("add", ".")
        self.assertEqual(repo.check(self.root, "HEAD"), [])
        self.write("skills/my-skill/SKILL.md", "---\nname: my-skill\n---\nChanged again.\n")
        errors = repo.check(self.root, "HEAD")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("my-skill changed, and version 0.3.0 does not name `my-skill`", errors[0])

    def test_the_newest_version_is_the_highest(self):
        self.write("CHANGELOG.md", CHANGELOG.replace("## [0.1.0]", "## [0.0.9] - 2026-02-01\n\n- More.\n\n## [0.1.0]")
                   + LINK.replace("0.1.0", "0.0.9"))
        self.write(".claude-plugin/plugin.json", '{"version": "0.0.9"}')
        self.one_error("version 0.0.9 stands on top, and 0.1.0 is higher")

    def test_a_skill_holds_all_it_needs(self):
        self.write("tools/tokens.py", "")
        for text in ("Run `../../../tools/tokens.py`.\n", "Run `../../tools/tokens.py`.\n",
                     "Run `${CLAUDE_PLUGIN_ROOT}/shared/tokens.py`.\n"):
            self.write("skills/my-skill/references/more.md", text)
            self.one_error("skills/my-skill/references/more.md: names", "outside the skill's own folder")
        self.write("skills/my-skill/references/more.md", "Run `../SKILL.md`, not `../../`, and `import x from '../../components/Button'`.\n")
        (self.root / "skills/my-skill/picture.png").write_bytes(b"\x89PNG\xff")
        self.assertEqual(repo.check(self.root), [])

    def split(self, *entries):
        plugins = [{"name": n, "source": "./", "strict": False, "version": v, "skills": [f"./skills/{x}" for x in names]}
                   for n, v, names in entries]
        self.write(".claude-plugin/marketplace.json",
                   json.dumps({"owner": {"url": "https://x.org/me"}, "plugins": plugins}))

    def test_a_split_plugin(self):
        groups = [self.add_skills(4, c, f) for c, f in (("Docs", "extra"), ("Frontend", "page"), ("Backend and Data", "data"))]
        sections = [*groups[0][1], "## Frontend\n\n", *groups[1][1], "## Backend and Data\n\n", *groups[2][1]]
        self.write("README.md", self.readme_with([r for g in groups for r in g[0]], sections))
        docs = ["my-skill", *(f"extra-{i}" for i in range(4))]
        page, data = [f"page-{i}" for i in range(4)], [f"data-{i}" for i in range(4)]
        self.split(("docs", "0.1.0", docs), ("frontend", "0.1.0", page), ("backend-and-data", "0.1.0", data))
        self.one_error(".claude-plugin/plugin.json: delete it")
        (self.root / ".claude-plugin/plugin.json").unlink()
        self.assertEqual(repo.check(self.root), [])
        self.split(("docs", "0.1.0", docs), ("frontend", "0.1.0", page), ("backend-and-data", "0.0.9", data))
        self.one_error("backend-and-data: version 0.0.9")
        self.split(("docs", "0.1.0", docs), ("frontend", "0.1.0", page), ("backend-and-data", "0.1.0", data[1:]))
        self.one_error("backend-and-data does not list skills/data-0")
        self.split(("docs", "0.1.0", [*docs, "page-0"]), ("frontend", "0.1.0", page), ("backend-and-data", "0.1.0", data))
        self.one_error("docs lists page-0, a skill of another category")
        self.split(("docs", "0.1.0", docs), ("frontend", "0.1.0", page), ("everything", "0.1.0", data))
        self.one_error("there is no plugin named backend-and-data")
        whole = ("docs", "0.1.0", docs), ("frontend", "0.1.0", page), ("backend-and-data", "0.1.0", data)
        self.split(("everything", "0.1.0", docs), *whole)
        self.assertEqual(repo.check(self.root), [])
        self.split(("everything", "0.1.0", docs + page + data), *whole)
        self.one_error("everything has 13 skills, at most 12 are allowed: split it")
        self.split(("docs", "0.1.0", docs), ("frontend", "0.1.0", page), ("backend-and-data", "0.1.0", [*data, "gone"]))
        self.one_error("backend-and-data lists ./skills/gone, which is no skill here")

    def test_the_split_entries_have_one_form(self):
        (self.root / ".claude-plugin/plugin.json").unlink()
        self.split(("docs", "0.1.0", ["my-skill"]), ("everything", "0.1.0", ["my-skill"]))
        self.assertEqual(repo.check(self.root), [])
        file = self.root / ".claude-plugin/marketplace.json"
        for part in ("skills", "strict"):
            data = json.loads(file.read_text(encoding="utf-8"))
            del data["plugins"][1][part]
            self.write(".claude-plugin/marketplace.json", json.dumps(data))
            self.one_error('everything needs a skills list and "strict": false')

    def test_hooks_have_a_plugin_of_their_own(self):
        self.write("hooks/hooks.json", "{}")
        self.one_error("hooks/: these would run for everyone")
        (self.root / "hooks/hooks.json").unlink()
        (self.root / "hooks").rmdir()
        self.write("plugins/my-hook/hooks/hooks.json", "{}")
        self.write("tests/test_my_hook.py", "")
        self.write("docs/plugins/my-hook.md", "# My Hook\n")
        self.write(".github/assets/my-hook-wide.svg", "<svg/>")
        self.one_error("no plugin with the source ./plugins/my-hook")
        self.write(".claude-plugin/marketplace.json", json.dumps(
            {"owner": {"url": "https://x.org/me"}, "plugins": [{"name": "my-hook", "source": "./plugins/my-hook"}]}))
        self.assertEqual(repo.check(self.root), [])

    def test_more_test_files(self):
        self.write("tests/test_my_skill_windows.py", "")
        self.assertEqual(repo.check(self.root), [])
        self.write("tests/my-skill/test_more.py", "")
        self.one_error("tests/my-skill/test_more.py: never runs there")

    def test_right_things_pass(self):
        self.write(".github/assets/my-skill-example.svg", "<svg/>")
        self.write(".claude-plugin/plugin.json", '\ufeff{"version": "0.1.0"}')
        self.write("docs/guide.md", "# Guide\n\n## Settings\n\n## Settings\n\n[a](#settings-1) "
                   "[b](../skills/my-skill/SKILL.md#L2) `[text](url)` [c](../README.md \"Title\")\n")
        self.assertEqual(repo.check(self.root), [])
        self.write("docs/guide.md", "# Guide\n\n[c](gone.md \"Title\")\n")
        self.one_error("links to gone.md")

    def test_the_table_links_to_the_page(self):
        self.write("README.md", README.replace("`](docs/skills/my-skill.md)", "`](#my-skill)"))
        self.one_error("the table links to #my-skill")

    def test_what_a_removed_skill_leaves_is_an_error(self):
        for name in (".github/assets/old-one-wide.svg", ".github/assets/docs-structure-wide.svg", "tests/test_old_one.py", "tests/old-one/tasks.md"):
            self.write(name, "")
            self.one_error(name.rsplit("/tasks.md")[0])
            (self.root / name).unlink()
        self.write(".github/assets/docs-wide.svg", "")  # a category's own picture
        self.write(".github/assets/header-narrow.svg", "")
        self.write("tests/test_skill_tools.py", "")
        self.assertEqual(repo.check(self.root), [])

    def test_rows_of_one_category_stand_together(self):
        docs, docs_sections = self.add_skills(1)
        other, other_sections = self.add_skills(1, "Frontend", "page")
        sections = [*docs_sections, "## Frontend\n\n", *other_sections]
        self.write("README.md", self.readme_with([*docs, *other], sections))
        self.assertEqual(repo.check(self.root), [])
        self.write("README.md", self.readme_with([*other, *docs], sections))
        self.one_error("do not stand together")

    def test_a_dead_link_in_the_docs_is_an_error(self):
        self.write("docs/guide.md", "# Guide\n\n[a](https://example.com/x) [b](#guide) [c](gone.md)\n")
        self.one_error("docs/guide.md: links to gone.md, which does not exist")
        self.write("docs/guide.md", "# Guide\n\n[b](../README.md#gone)\n")
        self.one_error("docs/guide.md: links to ../README.md#gone, and there is no such heading")

    def test_a_repository_without_skills_is_an_error(self):
        (self.root / "skills/my-skill/SKILL.md").unlink()
        self.one_error("no skill found")

    def test_the_exit_code(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(repo.main([str(self.root)]), 0)
            (self.root / "tests/my-skill/tasks.md").unlink()
            self.assertEqual(repo.main([str(self.root)]), 1)
        self.assertIn("ok:", out.getvalue())
        self.assertIn("error: tests/my-skill/tasks.md is missing", out.getvalue())


if __name__ == "__main__":
    unittest.main()
