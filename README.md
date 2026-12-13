# Skills

[![CI](https://github.com/specialone0007/skills/actions/workflows/ci.yml/badge.svg)](https://github.com/specialone0007/skills/actions/workflows/ci.yml)

Agent skills by [Furkan Reha](https://www.linkedin.com/in/furkanreha), built for my own daily engineering work and used at my company. Each one is a plain `SKILL.md` folder in the [Agent Skills](https://agentskills.io) format, so it works in Claude Code and in any other agent that reads it.

The first one is [`tidy-commits`](#tidy-commits). An agent commits often: a step, a fix for the step, a typo, a review round. That is good while working and noisy in the history. Before a push, `tidy-commits` regroups those commits into a few logical ones, one for each separate reason the change has:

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

Your working folder and anything already pushed stay as they are, and every run leaves one command to undo it. More skills follow, one at a time, each with its own section below.

## Install

There are two routes. Pick one per agent: installing both gives you every skill twice.

### Any agent

Use this route for Codex, Cursor, Copilot CLI and other agents that read `SKILL.md`, or when you want the skill files in your project to read, edit and commit. It goes through [skills.sh](https://skills.sh):

```bash
npx skills add specialone0007/skills
```

The files land in your project, in the agent's own skills folder (`.claude/skills/` for Claude Code). Add `-g` to install for all your projects instead, `--list` to see what is available, or `--skill <name>` to take only one.

Later, `npx skills update` brings in new versions and `npx skills remove` takes a skill out.

### Claude Code plugin

Use this route when Claude Code is your only agent and you want its plugin manager to handle the files:

```text
/plugin marketplace add specialone0007/skills
/plugin install specialone0007-skills@specialone0007
```

To get new skills and versions later, from a terminal:

```bash
claude plugin marketplace update specialone0007
claude plugin update specialone0007-skills@specialone0007
```

`claude plugin uninstall specialone0007-skills@specialone0007` removes it.

## Skills

### `tidy-commits`

Regroups the commits a push is about to publish, as in the example at the top of this page. The agent reads the diff and decides the grouping and the messages. A bundled script, [`tidy.py`](skills/tidy-commits/scripts/tidy.py), does every git step, so nothing is rebuilt by hand with `reset` or an interactive rebase.

Before this release it ran about 140 times on my own and my company's repositories: more than 1,000 commits became about 400.

**Use it**

Ask your agent before a push, in your own words:

> *"tidy my commits"* · *"clean up these commits before I push"*

The skill also tells the agent to run it on its own before it pushes two or more commits. It pushes only when you asked for a push. Otherwise the tidied commits stay local until you say so.

A run reports in plain lines:

```text
Tidy Commits: feat/export — 8 unpushed commits; regrouping them into 3.
Tidy Commits: feat/export — 8 commits became 3; same files, byte for byte; `npm run build` passed on each new commit.
```

The report ends with the command that undoes the run:

```bash
git update-ref refs/heads/feat/export refs/tidy-backup/feat/export/<time>
```

When a rewrite would not be safe, for example when some of the commits also belong to another local branch, the run stops, says why, and leaves the branch exactly as it was.

**What the script guarantees**

- **Same content.** The new last commit must hold exactly the files of the old one, or the branch is not moved.
- **Your folder is not touched.** It never changes the working folder or the staging area. Uncommitted work, yours or another agent's, stays as it is.
- **Pushed commits stay.** Only commits that are not on the remote yet are regrouped, and never one a tag points at, so it never needs a force push. It looks at the remote again right before it rewrites and once more after the checks have run.
- **Other people's commits stay.** Commits by another author are never rewritten.
- **Each new commit is checked.** The agent picks the repository's own build or typecheck command, and the script runs it on each new commit in a throwaway checkout, where nothing is left over from the commit checked before. Where no check can run in a fresh checkout, the report says the checks were skipped.
- **One command to undo.** Each run prints a restore command and keeps the old commits for 30 days.
- **Credit is kept.** `Signed-off-by` and `Co-authored-by` lines of the original commits are carried over, or the run stops until the plan says where each one goes.
- **No waiting on the remote.** A call to the remote never asks for a password, and it is given up on after two minutes.

**What it leaves in your repository**

Everything it keeps is inside `.git`, and nothing is added to your working folder:

- `refs/tidied/<branch>`: a marker that says this branch tip was tidied. A push hook can read it.
- `refs/tidy-backup/<branch>/<time>`: the old commits, for the restore command. A later run removes the ones older than 30 days.
- `.git/tidy/` and `.git/tidy-state.json`: the plan, the diff, the state of a run in progress and a log with one line per run. The log goes elsewhere only if you set `tidy.log`.

**Install only this skill**

```bash
npx skills add specialone0007/skills --skill tidy-commits
```

**Requirements:** Python 3.9 or newer and git 2.36 or newer. The per-commit checks run in bash; on Windows that is the bash that comes with Git for Windows. Tested on Linux, macOS and Windows.

It works with no setup. A few optional git settings adapt it to your habits, such as which repositories must use `type(scope): subject` messages. They are listed under Settings in the skill's [SKILL.md](skills/tidy-commits/SKILL.md), and its [references](skills/tidy-commits/references/) folder covers the rarer cases: the stops that need a decision from you, credit lines, and unusual clones.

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

## Feedback

Questions, ideas and cases a skill should handle better are welcome: [open an issue](https://github.com/specialone0007/skills/issues).

## Releases

Changes are listed in [CHANGELOG.md](CHANGELOG.md). I post each new skill on [LinkedIn](https://www.linkedin.com/in/furkanreha).

## License

[MIT](LICENSE)
