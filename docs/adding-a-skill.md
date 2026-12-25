# Adding A Skill To This Repository

What a new skill needs here besides the skill itself, and what to do when the plugin grows too
big or a hook comes in. How to lay out the skill is in [skill-structure.md](skill-structure.md).

A skill can be used on its own, so its folder holds only what the agent needs. What people
read about it sits next to that, in the same places for every skill:

| Where | What |
| --- | --- |
| `skills/<name>/` | The skill, laid out as [skill-structure.md](skill-structure.md) says. Directly in `skills/`, never in a folder for its category |
| `README.md`, the cards at the top | One card: a small picture with the name and what the skill does in a few words, which leads to its section. The cards stand in the order of the sections |
| `README.md`, a section under its category's title | The panel, which is the picture under the skill's title and leads to its page. Then two or three sentences that say what the picture does not, and one line with how to ask for it and what it needs. At most 1,000 characters without the picture |
| `docs/skills/<name>.md` | Its page: the same picture, how it works, what it guarantees, its settings |
| `.github/assets/<name>-wide.svg`, `-narrow.svg` | The picture: what this skill does, at a glance. The narrow one is for phones |
| `<name>-panel-…`, `<name>-card-…`, in the same folder | The panel and the card for the README. The drawing script makes them |
| `tests/<name>/tasks.md` | The three tasks from [Testing A Skill](skill-structure.md#testing-a-skill) |
| `tests/test_<name>.py` | Tests, when the skill has scripts. Hyphens become underscores. More files are named `test_<name>_<topic>.py`, and all of them sit directly in `tests/`, or they never run |
| `CHANGELOG.md` | An entry under a new version that names the skill in backticks, and the version's link at the end of the file |
| `.claude-plugin/plugin.json` | The same new version. Without it, people who installed the plugin never get the skill |
| GitHub, after the merge | The owner publishes the release `v<version>` |

`python tools/check_repo.py --base origin/main` checks that every piece but the last is
there and has the form above, and that links between the README and the documents work. CI runs
it, so a pull request with a piece missing fails. It cannot judge what is written: the number of
sentences in the section, what the page and the tasks say, and whether the picture is right. Read
those yourself.

**The README has no text headings.** Its titles are pictures too, each in a paragraph with a name to
link to: `<p id="tidy-commits">`. A heading that holds only a picture leaves an empty line in GitHub's list
of contents. A link on its own is a button, since GitHub decides the colour of text links. Give every
picture an `alt` text that says what it shows: screen readers and search get nothing else.

**Titles.** The title of the panel and the page is the folder's name in words:
`pr-critic` is "PR Critic". Spell out "and", and leave out `/` and `&`. In a category's name "and"
stays lowercase.

**Changing a skill** that is there already needs a changelog entry and a new version too,
and the check compares `skills/` with the last release to see it. One merged pull request that
changes a skill is one version, and its release goes out right after the merge: people get
the plugin from `main`, and with an old version number they keep the copy they have. A change
to a plugin's hooks or to its list of skills needs a new version for the same reason, and
the check does not see that one.

Merge one pull request at a time, and give each its version last, right before its merge. The
ones that wait then meet the new main branch: put both skills and both changelog entries in, and
take the next version.

**A skill stands alone.** `npx skills` installs one skill's folder and nothing around it. So
in this repository skills share no files: copy the file into each skill that needs it.

**Pictures.** Add a function to `tools/draw_pictures.py`, next to the one for `tidy-commits`, and an
entry in `SKILLS` with the title, an icon and the words for the card. Then run the script: it draws the
picture, the panel and the card, each for a wide page (900) and for phones (376). A new category also gets
an entry in `SECTIONS`, and a new link one in `BUTTONS`. The colours, the rules and the shapes stand in
`tools/kit.py`, which stops when a text does not fit. The design is the same on a light and a dark page. The layout of the picture is the
skill's own: it shows what sets this skill apart, and never copies another skill's picture. Then copy
the card and the section of `tidy-commits` in the README and change them.

**Tests.** `python -m unittest discover -s tests -v` runs them all on your own computer. CI runs
them when a pull request changes more than documents and pictures. All of them
share one job of at most 60 minutes per system, and `test_tidy_commits.py` takes about 31 of
them on Windows. When a second skill needs more than 10, give each skill a job of its own.

**Categories.** Each skill has one: the place where someone would look for it first. The
list is `CATEGORIES` in `tools/check_repo.py`, and a category shows in the README once it
has a skill. Take one that is there. Add a new one only when none fits, as one line in
that list. The folders stay flat because Claude Code looks for a plugin's skills one level
deep, and a skill can then change its category without moving. A category can have a
picture of its own, named like the category's link: `git-and-pull-requests-wide.svg`. It stands
on the pages of its skills, and in the README only once the category has two. When it shows a
skill as coming next, update it when that skill arrives.

**Many skills.** The cards always show every skill, and every skill keeps its section and
its picture in the README. When a category has more than five, all of its sections are
folded into one `<details>` block, so that the page stays short and nothing has to move.

**Renaming and removing.** A rename breaks the command people type and the install of
everyone who has the skill, so it needs the owner's yes and a line under "Changed" in the
changelog. Rename every place in the table above, but not the old changelog entries. To remove
a skill, delete every place except its old changelog entries, and add a line under "Removed".

## When One Plugin Is Too Big

Today one plugin holds every skill. Its users get all of them and cannot switch one off,
and the name and description of each one take room in every conversation. Claude Code
gives that list about 1% of the context window and then drops descriptions, the least used
first. With descriptions as long as ours that is at about 13 skills, or fewer when the user
has other skills too. So `tools/check_repo.py` fails when one plugin has more than 12. Then
split it, without moving a folder:

1. In `.claude-plugin/marketplace.json`, add one plugin per category, named like the
   category's link (`git-and-pull-requests`), each with `"source": "./"`, `"strict": false`
   and a `skills` list of paths such as `"./skills/tidy-commits"`.
2. Keep the `specialone0007-skills` entry with the skills it has, in the same form, so that
   nobody's install or command breaks. New skills go only into the plugin of their category,
   and a skill that changes its category moves to the other list.
3. Give every entry the same `version`, the newest in the changelog, and raise them together.
4. Delete `.claude-plugin/plugin.json`: next to such entries the plugins do not load, and
   `claude plugin validate` does not notice.
5. In the README, list the category plugins under Install, Update and Remove, and say that
   someone with `specialone0007-skills` uninstalls it before installing them, or they have
   its skills twice.

When one category alone passes 12, split it in two, in `CATEGORIES`, the README and the
marketplace file. One half keeps the old name, so that the plugin people installed still exists.

`tools/check_repo.py` knows this form already.
[anthropics/skills](https://github.com/anthropics/skills/blob/main/.claude-plugin/marketplace.json)
is laid out this way. We have not loaded it here yet, so install it from a local copy
before the pull request.

## Adding A Hook

A plugin's hooks run for everyone who has the plugin. So a hook never goes into a plugin of
skills, and there is no `hooks/` folder at the top. It gets a plugin of its own:

- `plugins/<name>/`, with its own `.claude-plugin/plugin.json` and version, and the hook in `hooks/`
- An entry in `.claude-plugin/marketplace.json` with `"source": "./plugins/<name>"`
- In the README, a section under a title "Hooks", after the categories: what it does, when it
  runs, how to install it and how to switch it off
- Its page in `docs/plugins/<name>.md`, its pictures `.github/assets/<name>-*.svg`, and its
  tests in `tests/test_<name>.py`
