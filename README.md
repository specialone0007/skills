# Skills

[![CI](https://github.com/specialone0007/skills/actions/workflows/ci.yml/badge.svg)](https://github.com/specialone0007/skills/actions/workflows/ci.yml)

Agent skills I built for my own daily engineering work and use at my company. Each one is a plain `SKILL.md` folder, so it works in Claude Code and in any other agent that reads the Agent Skills format.

I release them here one at a time. Each skill gets its own section below: what it does, when to reach for it, and a real before and after from my own repositories.

## Install

Pick one route per agent. Installing both gives you every skill twice.

### Any agent

Works with Claude Code, Codex, Cursor, Copilot CLI and other agents that read `SKILL.md`, through [skills.sh](https://skills.sh):

```bash
npx skills add specialone0007/skills
```

This copies the skill files into your project, so you can read and edit them. Add `--list` to see what is available, or `--skill <name>` to take only one.

### Claude Code plugin

```text
/plugin marketplace add specialone0007/skills
/plugin install specialone0007-skills@specialone0007
```

To get new skills later, run `/plugin marketplace update specialone0007`.

## Skills

### `tidy-commits`: a pile of small commits becomes a few logical ones

> *"tidy my commits"* · *"clean up these commits before I push"*

An agent commits often: a step, a fix for the step, a typo, a review round. That is good while working and noisy in the history. Before a push, this skill regroups the commits the push would publish into as few logical commits as the change has separate reasons. For example:

```text
before                               after
a41c9e2 add export endpoint          7d02b1c refactor(api): extract request parsing
9be7f10 wip                          e3f9a44 feat(export): add CSV export
2c6d3aa fix typo                     51c8e07 docs(export): describe the CSV columns
f08b7d5 parsing helper
6a1e4c9 address review
c5d92e1 tests for export
0b7f3a8 fix tests
d94a6b2 docs
```

The agent reads the diff and decides the grouping and the messages. A bundled script, [`tidy.py`](skills/tidy-commits/scripts/tidy.py), does every git step, so nothing is rebuilt by hand with `reset` or an interactive rebase.

Before this release it ran about 140 times on my own and my company's repositories: more than 1,000 commits became about 400.

**What the script guarantees**

- **Same content.** The new last commit must hold exactly the files of the old one, or the branch is not moved.
- **Your folder is not touched.** It never changes the working folder or the staging area. Uncommitted work, yours or another agent's, stays as it is.
- **Pushed commits stay.** Only commits that are not on the remote yet are regrouped, and never one a tag points at, so it never needs a force push. It looks at the remote again right before it rewrites and once more after the checks have run.
- **Other people's commits stay.** Commits by another author are never rewritten.
- **Every new commit is checked.** You give it your build or typecheck command, and it runs it on each new commit in a throwaway checkout, where nothing is left over from the commit checked before.
- **One command to undo.** Each run prints a restore command and keeps the old commits for 30 days.
- **Credit is kept.** `Signed-off-by` and `Co-authored-by` lines of the original commits are carried over, or the run stops until the plan says where each one goes.
- **No waiting on a prompt.** No git call asks for a password, and a fetch is given up on after two minutes.

**What it leaves in your repository**

Everything it keeps is inside `.git`, and nothing is added to your working folder:

- `refs/tidied/<branch>`: a marker that says this branch tip was tidied. A push hook or CI can read it.
- `refs/tidy-backup/<branch>/<time>`: the old commits, for the restore command. Removed after 30 days.
- `.git/tidy/`: the plan, the diff and a one-line-per-run log.

**Install only this skill**

```bash
npx skills add specialone0007/skills --skill tidy-commits
```

**Requirements:** Python 3.9 or newer and git 2.36 or newer. The per-commit checks run in bash; on Windows that is the bash that comes with Git for Windows. Tested on Linux, macOS and Windows.

It works with no setup. A few optional git settings adapt it to your habits, such as which repositories must use `type(scope): subject` messages. They are listed under Settings in the skill's [SKILL.md](skills/tidy-commits/SKILL.md), and its [references](skills/tidy-commits/references/) folder covers the rarer cases: each stop, credit lines, and unusual clones.

## What to expect

- **Used before released.** Every skill here ran on real repositories, mine and my company's, before it was published.
- **Any repository.** No skill assumes a framework, a language or a folder layout. It reads the conventions from the repository it runs in.
- **Stated requirements.** If a skill needs a tool on your machine, such as Python or a minimum git version, its section says so.

## Tests

The scripts that change a repository have a test suite. Every test builds its own git repository in a temporary folder. It needs only Python and git:

```bash
python -m unittest discover -s tests -v
```

CI runs it on Linux, macOS and Windows.

## Releases

Changes are listed in [CHANGELOG.md](CHANGELOG.md). I post each new skill on [LinkedIn](https://www.linkedin.com/in/furkanreha).

## License

[MIT](LICENSE)
