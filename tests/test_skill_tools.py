"""Tests for tools/check_skills.py and tools/compare_skill.py.

Each test builds a small skill in a temporary folder. Standard library and git only:

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = load("check_skills")
compare = load("compare_skill")

READ = check.READ_FILES + "\n\n"
GOOD = """---
name: my-skill
description: Makes a thing. Use when the user asks for a thing. Not for other things.
license: MIT
---

# My Skill

Makes a thing.

## Rules

- Never break the thing, because it is the only one.

## Steps

1. **Make it.** Run it.
   Done when: the thing is there.
"""


class FolderTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.skill = self.root / "plugin" / "skills" / "my-skill"

    def write(self, name, text):
        path = self.skill / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


class CheckTests(FolderTest):
    def errors(self, text=GOOD):
        self.write("SKILL.md", text)
        return check.check_skill(self.skill)[0]

    def assert_error(self, part, text=GOOD):
        errors = self.errors(text)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(part, errors[0])

    def with_file(self, line="Read `references/more.md`."):
        return GOOD.replace("## Steps\n\n", "## Steps\n\n" + READ).replace("Run it.", line)

    def test_a_skill_that_follows_the_structure_has_no_errors(self):
        self.assertEqual(self.errors(), [])

    def test_windows_line_endings_change_nothing(self):
        self.write("SKILL.md", "")
        (self.skill / "SKILL.md").write_bytes(GOOD.replace("\n", "\r\n").encode())
        self.assertEqual(check.check_skill(self.skill), ([], []))

    def test_the_header_is_needed(self):
        self.assert_error("header", GOOD.split("---\n", 2)[2])

    def test_a_code_block_that_is_never_closed_is_an_error(self):
        self.assert_error("never closed", GOOD + "\n```\nx\n\n## Notes\n")
        self.write("references/more.md", "# More\n\n```\nx\n")
        self.assert_error("references/more.md: a code block", self.with_file())

    def test_a_cut_off_paragraph_about_reading_files_is_an_error(self):
        self.write("references/more.md", "# More\n")
        self.assert_error("Steps does not start", self.with_file().replace(" When it names a condition,", ""))

    def test_a_line_under_a_list_item_makes_no_heading(self):
        self.assertEqual(self.errors(GOOD + "\n2. Go.\n---\n"), [])

    def test_the_name_has_a_limit_and_no_product_name(self):
        for name, part in (("a" * 64, None), ("a" * 65, "at most 64"), ("my-claude", "'claude'")):
            with self.subTest(name):
                self.skill = self.skill.parent / name
                text = GOOD.replace("name: my-skill", f"name: {name}")
                self.assert_error(part, text) if part else self.assertEqual(self.errors(text), [])

    def test_the_name_is_the_folder_name(self):
        self.assert_error("not the folder's name", GOOD.replace("name: my-skill", "name: other"))

    def test_the_name_has_only_allowed_characters(self):
        self.assertIn("single hyphens", self.errors(GOOD.replace("name: my-skill", "name: My_Skill"))[0])

    def test_the_description_is_needed_and_has_a_limit(self):
        line = GOOD.split("\n")[2]
        self.assert_error("missing", GOOD.replace(line, "description:"))
        self.assertEqual(self.errors(GOOD.replace(line, "description: " + "a" * 1024)), [])
        self.assert_error("1025 characters", GOOD.replace(line, "description: " + "a" * 1025))

    def test_a_colon_in_the_description_needs_quotes(self):
        line = GOOD.split("\n")[2]
        self.assert_error("colon", GOOD.replace(line, "description: Makes a thing: a big one."))
        self.assertEqual(self.errors(GOOD.replace(line, 'description: "Makes a thing: a big one."')), [])
        self.assertEqual(self.errors(GOOD.replace(line, "description: >\n  Makes a thing: a\n  big one.")), [])

    def test_the_description_has_no_tags(self):
        self.assert_error("XML", GOOD.replace("Makes a thing. Use", "Makes a <b>thing</b>. Use"))

    def test_other_sections_are_refused(self):
        self.assert_error("'## Notes' is not one", GOOD + "\n## Notes\n\nText.\n")

    def test_sections_stand_in_order_and_once(self):
        rules = "## Rules\n\n- Never break the thing, because it is the only one.\n"
        self.assert_error("out of order", GOOD.replace(rules, "") + "\n" + rules)
        self.assert_error("more than once", GOOD.replace(rules, rules + "\n" + rules))

    def test_a_heading_in_a_code_block_is_no_section(self):
        block = "\n````markdown\n## Notes\n```\n## More\n```\n# Title\n````\n"
        self.assertEqual(self.errors(GOOD + block), [])

    def test_the_purpose_is_needed(self):
        self.assert_error("purpose", GOOD.replace("# My Skill\n\nMakes a thing.\n", "# My Skill\n"))

    def test_there_is_one_title_at_the_start(self):
        for text in (GOOD + "\n# Another\n", GOOD.replace("# My Skill\n", ""),
                     GOOD.replace("# My Skill\n\nMakes a thing.\n", "") + "\n# My Skill\n\nMakes a thing.\n"):
            with self.subTest(text[-40:]):
                self.assert_error("one # title", text)

    def test_steps_or_rules_are_needed(self):
        self.assert_error("neither", GOOD.split("## Rules")[0])

    def test_the_size_limits(self):
        room = check.MAX_CHARS - len(GOOD)
        self.assertEqual(self.errors(GOOD + "a" * room), [])
        self.assertEqual(len(check.check_skill(self.skill)[1]), 1)
        self.assert_error("split it", GOOD + "a" * (room + 1))
        lines = GOOD.count("\n")
        self.assertEqual(self.errors(GOOD + "a\n" * (check.MAX_LINES - lines)), [])
        self.assert_error("501 lines", GOOD + "a\n" * (check.MAX_LINES + 1 - lines))
        for size, warnings in ((check.WARN_CHARS, 0), (check.WARN_CHARS + 1, 1)):
            self.write("SKILL.md", GOOD + "a" * (size - len(GOOD)))
            self.assertEqual(len(check.check_skill(self.skill)[1]), warnings)

    def test_every_reference_file_is_named(self):
        self.write("references/more.md", "# More\n")
        self.assertEqual(self.errors(self.with_file()), [])
        self.assert_error("does not name references/more.md", self.with_file("Run it."))

    def test_naming_the_folder_covers_a_set_of_templates_only(self):
        self.write("references/letters/a.md", "# A\n")
        self.assertEqual(self.errors(self.with_file("Pick one from `references/letters/`.")), [])
        self.write("references/more.md", "# More\n")
        self.assert_error("references/more.md", self.with_file("Pick one from `references/letters/`."))

    def test_a_blank_in_the_file_name_names_the_folder_of_templates(self):
        self.write("references/letters/a.md", "# A\n")
        text = self.with_file("Read `references/letters/<lang>.md`.")
        self.assertEqual(self.errors(text), [])
        self.assertEqual(self.errors(text.replace("letters/<lang>.md", "letters/letter-*.md")), [])
        for setup, path in (("`REFS`: this skill's `references` folder", "REFS"),
                            ("`SKILL`: this skill's folder", "SKILL/references")):
            with self.subTest(path):
                short = text.replace("## Steps", f"## Setup\n\n- {setup}.\n\n## Steps")
                self.assertEqual(self.errors(short.replace("references/letters", path + "/letters")), [])
        self.assert_error("references/letters/a.md", self.with_file("Read `docs/references/letters/<lang>.md`."))
        self.assert_error("references/letters/a.md", self.with_file("Read `references/<lang>.md`."))
        self.write("references/more.md", "# More\n")
        self.assert_error("references/more.md", text)

    def test_the_paragraph_about_reading_files_is_needed(self):
        self.write("references/more.md", "# More\n")
        self.assert_error("does not start with the paragraph", GOOD.replace("Run it.", "Read `references/more.md`."))

    def test_a_skill_without_steps_has_the_paragraph_under_read_more(self):
        self.write("references/more.md", "# More\n")
        text = GOOD.split("## Steps")[0] + f"## Read More\n\n{check.READ_FILES_NO_STEPS}\n\n- `references/more.md`: more.\n"
        self.assertEqual(self.errors(text), [])
        self.assert_error("Read More does not start", text.replace(check.READ_FILES_NO_STEPS + "\n\n", ""))

    def test_a_picture_needs_only_to_be_named(self):
        self.write("references/more.md", "")
        (self.skill / "references" / "shot.png").write_bytes(b"\x89PNG\r\n\xff\xfe" + b"\n" * 200)
        text = self.with_file("Read `references/more.md` and `references/shot.png`.")
        self.assertEqual(self.errors(text), [])
        self.assert_error("does not name references/shot.png", self.with_file())

    def test_named_files_exist(self):
        self.assert_error("scripts/run.py", GOOD.replace("Run it.", "Run `scripts/run.py`."))
        self.assert_error("scripts/run.py", GOOD.replace(
            "## Steps", "## Setup\n\n- `SCRIPTS`: this skill's `scripts` folder.\n\n## Steps").replace(
            "Run it.", "Run `python SCRIPTS/run.py`."))
        self.assertEqual(self.errors(GOOD.replace("Run it.", "See `docs/scripts/run.py` and `scripts/`.")), [])
        self.write("references/more.md", "# More\n\nRun `scripts/run.py`.\n")
        self.assert_error("references/more.md: names scripts/run.py", self.with_file())

    def test_a_path_may_have_the_skill_folder_in_front(self):
        self.write("references/more.md", "# More\n")
        short = "## Setup\n\n- `SKILL`: this skill's folder.\n\n## Steps"
        for front in ("./", "${CLAUDE_SKILL_DIR}/", "<this skill's folder>/", "SKILL/"):
            with self.subTest(front):
                text = self.with_file(f"Read `{front}references/more.md`.").replace("## Steps", short)
                self.assertEqual(self.errors(text), [])
                self.assert_error("references/gone.md", text.replace("Read `", f"Read `{front}references/gone.md`, `"))

    def test_a_name_with_a_blank_or_a_pattern_is_no_path(self):
        self.assertEqual(self.errors(GOOD.replace("Run it.", "See `references/letter-<lang>.md`, `scripts/a_*.py`.")), [])

    def test_hidden_files_do_not_count_and_other_text_files_do(self):
        self.write("references/.DS_Store", "x")
        self.write("references/more.txt", "Use $ARGUMENTS.\n")
        self.assert_error("references/more.txt: $ARGUMENTS", self.with_file("Read `references/more.txt`."))

    def test_the_paragraph_stands_at_the_start_of_steps(self):
        self.write("references/more.md", "# More\n")
        self.assert_error("Steps does not start", self.with_file().replace(READ, "") + "\n## Gotchas\n\n" + READ)

    def test_headings_written_in_other_ways_are_seen(self):
        for heading in ("Notes\n-----", " ## Notes", "```x``` is code.\n\n## Notes"):
            with self.subTest(heading):
                self.assert_error("'## Notes' is not one", GOOD + f"\n{heading}\n\nText.\n")

    def test_a_heading_or_a_comment_is_no_purpose(self):
        for text in ("### Why", "<!-- later -->"):
            with self.subTest(text):
                self.assert_error("purpose", GOOD.replace("# My Skill\n\nMakes a thing.", "# My Skill\n\n" + text))

    def test_a_plugin_may_share_its_scripts(self):
        shared = self.skill.parent.parent / "scripts" / "run.py"
        shared.parent.mkdir(parents=True)
        shared.touch()
        self.assertEqual(self.errors(GOOD.replace("Run it.", "Run `scripts/run.py`.")), [])

    def test_a_long_reference_file_starts_with_its_sections(self):
        text = "# More\n\nIntro.\n\n## One `Part`\n\n" + "a\n" * 100 + "\n## Two\n\nb\n"
        self.write("references/more.md", text)
        self.assert_error("lacks: One `Part`, Two", self.with_file())
        self.write("references/more.md", text.replace("Intro.", "One part and two are here."))
        self.assert_error("lacks: One `Part`, Two", self.with_file())
        self.write("references/more.md", text.replace("Intro.", "- One\n  part\n- Two"))
        self.assertEqual(self.errors(self.with_file()), [])
        for heading in ("Contents", "Sections", "Table Of Contents"):
            with self.subTest(heading):
                self.write("references/more.md", text.replace("Intro.", f"## {heading}\n\n- One Part\n- Two"))
                self.assertEqual(self.errors(self.with_file()), [])
        self.write("references/more.md", text.replace("Intro.", "## Overview\n\n- One Part\n- Two"))
        self.assert_error("lacks: Overview", self.with_file())

    def test_a_reference_file_has_the_same_size_limit(self):
        self.write("references/more.md", "# More\n" + "a" * (check.MAX_CHARS - 7))
        self.assertEqual(self.errors(self.with_file()), [])
        self.write("references/more.md", "# More\n" + "a" * (check.MAX_CHARS - 6))
        self.assert_error("references/more.md: 16,001 characters", self.with_file())
        self.write("references/more.md", "# More\n" + "a\n" * (check.LIST_FROM_LINES - 1))
        self.assertEqual(self.errors(self.with_file()), [])
        self.write("references/more.md", "# More\n" + "a\n" * check.LIST_FROM_LINES)
        self.assert_error("101 lines without", self.with_file())

    def test_what_claude_code_fills_in_stays_in_the_main_file(self):
        header = GOOD.replace("license: MIT", "arguments: [film, year]")
        for text in ("$ARGUMENTS", "${CLAUDE_SKILL_DIR}", "$film"):
            with self.subTest(text):
                self.write("references/more.md", f"# More\n\nUse {text} here.\n")
                self.assert_error("filled in only in SKILL.md",
                                  self.with_file().replace(GOOD.split("# My")[0], header.split("# My")[0]))

    def run_main(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            return check.main([str(a) for a in args]), out.getvalue()

    def test_the_command_checks_a_folder_of_skills(self):
        self.write("SKILL.md", GOOD)
        self.assertEqual(self.run_main(self.skill.parent), (0, "my-skill: ok\n"))
        self.write("SKILL.md", GOOD + "\n## Notes\n\nText.\n")
        self.assertEqual(self.run_main(self.skill.parent)[0], 1)
        self.assertEqual(self.run_main(self.skill)[0], 1)
        self.assertEqual(self.run_main(self.skill.parent, "--skip", "my-skill"), (0, "my-skill: skipped\n"))

    def test_an_error_with_any_character_can_be_printed(self):
        self.write("SKILL.md", GOOD + "\n## Notes \u2192 More\n\nText.\n")
        done = subprocess.run([sys.executable, "-B", str(TOOLS / "check_skills.py"), str(self.skill)],
                              capture_output=True, env={**os.environ, "PYTHONIOENCODING": "cp1252"})
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("Notes \u2192 More", done.stdout.decode("utf-8"))

    def test_a_folder_without_skills_is_an_error(self):
        self.assertEqual(self.run_main(self.skill.parent)[0], 1)


class CompareTests(FolderTest):
    def setUp(self):
        super().setUp()
        self.write("SKILL.md", "# My Skill\n\nMake it\nwell. Then stop.\n\n- Never push.\n- Never push.\n")
        self.write("scripts/run.py", "print(1)\n")
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "old"]):
            subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def result(self):
        found = compare.Result(compare.old_files(self.skill, "HEAD"), compare.new_files(self.skill))
        return found.total, found.missing, found.added, found.changed

    def listed(self, old, new):
        """Whether the comparison shows anything at all."""
        found = compare.Result({"SKILL.md": old.encode()}, {"SKILL.md": new.encode()})
        return bool(found.missing or found.added or found.moved)

    def test_nothing_changed(self):
        self.assertEqual(self.result(), (5, [], [], []))

    def test_a_sentence_may_move_to_another_file_and_wrap_otherwise(self):
        self.write("SKILL.md", "# My Skill\n\nThen stop.\n\n* Never push.\n\n- Never push.\n")
        self.write("references/more.md", "Make it well.\n")
        self.assertEqual(self.result(), (5, [], [], []))

    def test_lost_and_added_sentences_are_listed(self):
        self.write("SKILL.md", "# My Skill\n\nMake it well. Then go on.\n\n- Never push.\n- Never push.\n")
        self.assertEqual(self.result(), (5, ["Then stop."], ["Then go on."], []))

    def test_one_of_two_equal_sentences_lost_is_noticed(self):
        self.write("SKILL.md", "# My Skill\n\nMake it\nwell. Then stop.\n\n- Never push.\n")
        self.assertEqual(self.result()[1], ["Never push."])

    def test_a_changed_script_is_noticed_and_line_endings_are_not(self):
        (self.skill / "scripts/run.py").write_bytes(b"print(1)\r\n")
        self.assertEqual(self.result()[3], [])
        self.write("scripts/run.py", "print(2)\n")
        self.write("scripts/new.py", "")
        self.assertEqual(self.result()[3], ["scripts/new.py", "scripts/run.py"])

    def test_a_swap_that_turns_the_meaning_around_is_listed(self):
        cases = {
            "values": ("- `hide`: Never print.\n- `show`: Print all.\n", "- `hide`: Print all.\n- `show`: Never print.\n"),
            "one line": ("Public repos: `show`. Private repos: `hide`.", "Public repos: `hide`. Private repos: `show`."),
            "rules": ("### Never\n\n- Push it.\n\n### Always\n\n- Test it.\n",
                      "### Never\n\n- Test it.\n\n### Always\n\n- Push it.\n"),
            "conditions": ("If it is there, stop. Ask the user.\n\nOtherwise go on. Send it.\n",
                           "If it is there, stop. Send it.\n\nOtherwise go on. Ask the user.\n"),
            "a wrapped number": ("Check again, at most\n3. Then stop.", "Check again, at most\n9. Then stop."),
        }
        for name, (old, new) in cases.items():
            with self.subTest(name):
                self.assertTrue(self.listed(old, new))
                self.assertFalse(self.listed(old, old))

    def test_every_line_of_a_code_block_counts(self):
        def block(text):
            return "Run:\n\n```\n" + text + "\n```\n"
        for old, new in (("npm ci\nnpm test", "npm ci npm test"), ("if a:\n    b()\nc()", "if a:\n    b()\n    c()"),
                         ("# clean\nrm x", "# clean rm x")):
            with self.subTest(old):
                self.assertTrue(self.listed(block(old), block(new)))
        self.assertTrue(self.listed(block("a") + "\nNever push.\n", block("a")[:-4] + "\nNever push.\n"))
        self.assertTrue(self.listed("```bash\nx\n```\n", "```powershell\nx\n```\n"))
        inside = "1. Look.\n   Run:\n\n   ```\n   if a:\n       b()\n   ```\n"
        self.assertTrue(self.listed(inside, "1. Look.\n   Run:\n\n```\nif a:\n    b()\n```\n"))
        # A step that becomes a heading: its block loses the indentation, and only the number is listed.
        found = compare.Result({"SKILL.md": inside.encode()},
                               {"SKILL.md": b"Look.\nRun:\n\n```\nif a:\n    b()\n```\n"})
        self.assertEqual((found.missing, found.moved), (["1. Look."], []))

    def test_a_restyled_heading_does_not_list_what_follows_it(self):
        old, new = "## Step 1: Check it\n\nLook.\n", "### 1. Check It\n\nLook.\n"
        found = compare.Result({"SKILL.md": old.encode()}, {"SKILL.md": new.encode()})
        self.assertEqual(found.moved, [])

    def moved(self, old, new):
        files = ({n: t.encode() for n, t in side.items()} for side in (old, new))
        return compare.Result(*files).moved

    def test_another_list_level_is_listed(self):
        cases = (
            ("- If it is there:\n  - Ask.\n  - Delete it.\n", "- If it is there:\n  - Ask.\n- Delete it.\n"),
            ("- If it fails, stop.\n\nPush it.\n", "- If it fails, stop. Push it.\n"),
            ("2. If no:\n   - Stop.\n     Send it.\n", "2. If no:\n   - Stop.\n\n   Send it.\n"),
        )
        for old, new in cases:
            with self.subTest(old):
                self.assertTrue(self.listed(old, new))
        # A step that becomes a heading: what stood inside it still does.
        old = "1. Look.\n   Then ask.\n\n   - One.\n   - Two.\n\n   Go on.\n"
        self.assertEqual(self.moved({"SKILL.md": old},
                                    {"SKILL.md": "Look.\nThen ask.\n\n- One.\n- Two.\n\nGo on.\n"}), [])

    def test_where_a_sentence_went_is_named(self):
        text = "A. Then stop. B. C.\n"
        self.assertEqual(self.moved({"SKILL.md": text},
                                    {"SKILL.md": "A. B. C.\n", "references/x.md": "# X\n\nThen stop.\n"}),
                         [("Then stop.", "A.", "# X"), ("B.", "Then stop.", "A.")])

    def test_a_repeated_sentence_is_followed_to_its_new_place(self):
        self.assertEqual(self.moved({"SKILL.md": "A. Then stop. B. Then stop. C."},
                                    {"SKILL.md": "A. Then stop. B. C. Then stop."}),
                         [("Then stop.", "B.", "C."), ("C.", "Then stop.", "B.")])

    def test_a_sentence_that_left_an_edited_neighbour_is_listed(self):
        old = {"SKILL.md": "If step 3 failed, warn. Delete the copy.\n\nIf it is sent, say so.\n"}
        new = {"SKILL.md": "If Gather failed, warn.\n\nIf it is sent, say so. Delete the copy.\n"}
        self.assertIn(("Delete the copy.", "If step 3 failed, warn.", "If it is sent, say so."), self.moved(old, new))
        # Reworded in place: the neighbour is in `missing`, and nothing else is listed.
        self.assertEqual(self.moved(old, {"SKILL.md": old["SKILL.md"].replace("step 3", "Gather")}), [])

    def test_two_files_that_swap_their_text_are_listed(self):
        moved = self.moved({"a.md": "Use x.\n", "b.md": "Use y.\n"}, {"a.md": "Use y.\n", "b.md": "Use x.\n"})
        self.assertEqual(len(moved), 2)

    def test_the_command_prints_what_moved(self):
        self.write("SKILL.md", "# My Skill\n\nThen stop. Make it\nwell.\n\n- Never push.\n- Never push.\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            compare.main([str(self.skill)])
        self.assertIn("  > Then stop.\n    was after: Make it well.\n    now after: # My Skill\n", out.getvalue())

    def test_the_command_pairs_a_changed_sentence_with_the_old_one(self):
        self.write("SKILL.md", "# My Skill\n\nMake it well. Then stop now.\n\n- Never push.\n- Never push.\n- New.\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(compare.main([str(self.skill)]), 0)
        self.assertIn("5 old sentences, 4 kept word for word", out.getvalue())
        self.assertIn("  - Then stop.\n    now: Then stop now.", out.getvalue())
        self.assertIn("added: 1\n  + New.", out.getvalue())


if __name__ == "__main__":
    unittest.main()
