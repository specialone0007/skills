<h1 align="center">Skills</h1>

<p align="center">
  Agent skills for daily engineering work, by <a href="https://www.linkedin.com/in/furkanreha">Furkan Reha</a>.<br>
  Each one ran daily on real repositories before it was released.
</p>

<p align="center">
  <a href="https://github.com/specialone0007/skills/actions/workflows/ci.yml"><img src="https://github.com/specialone0007/skills/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/specialone0007/skills/releases/latest"><img src="https://img.shields.io/github/v/release/specialone0007/skills?label=release&color=blue" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/specialone0007/skills" alt="MIT license"></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/skills-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/skills-light.svg">
    <img src=".github/assets/skills-light.svg" alt="Where each skill works, from code to merge: code, commit, tidy-commits (available now), push, pull request, pr-critic (coming next), merge.">
  </picture>
</p>

Works in Claude Code, Codex, Cursor, Copilot CLI and any other agent that reads the [Agent Skills](https://agentskills.io) format.

## Install

```bash
npx skills add specialone0007/skills
```

This goes through [skills.sh](https://skills.sh) and puts the skill files in your project, in your agent's own skills folder (`.claude/skills/` for Claude Code), where you can read, edit and commit them. Add `-g` to install for all your projects instead, `--list` to see what is available, or `--skill tidy-commits` to take only one.

<details>
<summary><b>Claude Code plugin</b></summary>

<br>

Use this route instead when Claude Code is your only agent and you want its plugin manager to handle the files. Pick one route per agent: installing both gives you every skill twice.

```text
/plugin marketplace add specialone0007/skills
/plugin install specialone0007-skills@specialone0007
```

</details>

<details>
<summary><b>Update or remove</b></summary>

<br>

Installed with `npx skills`:

```bash
npx skills update
npx skills remove tidy-commits
```

Installed as a Claude Code plugin, from a terminal:

```bash
claude plugin marketplace update specialone0007
claude plugin update specialone0007-skills@specialone0007
claude plugin uninstall specialone0007-skills@specialone0007
```

</details>

## Available skills

| Skill | What it does | Since |
| --- | --- | --- |
| [`tidy-commits`](#tidy-commits) | Regroups a pile of small commits into a few logical ones before a push | [0.1.0](https://github.com/specialone0007/skills/releases/tag/v0.1.0) |

More skills follow, one at a time. Each one gets a row here and its own section below.

What to expect from every one:

- **Used before released.** Every skill here ran on real repositories, mine and my company's, before it was published.
- **Any repository.** No skill assumes a framework, a language or a folder layout. It reads the conventions from the repository it runs in.
- **Stated requirements.** If a skill needs a tool on your machine, such as Python or a minimum git version, its section says so.

## tidy-commits

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/tidy-commits-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/tidy-commits-light.svg">
    <img src=".github/assets/tidy-commits-light.svg" alt="tidy-commits: eight small commits such as wip, fix typo and address review become three logical commits, a refactor, a feature and its docs.">
  </picture>
</p>

An agent commits often: a step, a fix for the step, a typo, a review round. That is good while working and noisy in the history. Before a push, this skill regroups those commits into a few logical ones, one for each separate reason the change has.

The agent reads the diff and decides the grouping and the messages. A bundled script, [`tidy.py`](skills/tidy-commits/scripts/tidy.py), does every git step, so nothing is rebuilt by hand with `reset` or an interactive rebase.

Before this release it ran about 140 times on my own and my company's repositories: more than 1,000 commits became about 400.

### Use it

Ask your agent before a push, in your own words:

> *"tidy my commits"* · *"clean up these commits before I push"*

The skill also tells the agent to run it on its own before it pushes two or more commits. It pushes only when you asked for a push. Otherwise the tidied commits stay local until you say so.

A run reports in plain lines:

> **Tidy Commits: feat/export** — 8 unpushed commits; regrouping them into 3.
>
> **Tidy Commits: feat/export** — 8 commits became 3; same files, byte for byte; `npm run build` passed on each new commit.

The report ends with the command that undoes the run:

```bash
git update-ref refs/heads/feat/export refs/tidy-backup/feat/export/<time>
```

When a rewrite would not be safe, for example when some of the commits also belong to another local branch, the run stops, says why, and leaves the branch exactly as it was.

### What the script guarantees

| Guarantee | What it means |
| --- | --- |
| **Same&nbsp;content** | The new last commit must hold exactly the files of the old one, or the branch is not moved. |
| **Folder&nbsp;not&nbsp;touched** | It never changes the working folder or the staging area. Uncommitted work, yours or another agent's, stays as it is. |
| **Pushed&nbsp;commits&nbsp;stay** | Only commits that are not on the remote yet are regrouped, and never one a tag points at, so it never needs a force push. It looks at the remote again right before it rewrites and once more after the checks have run. |
| **Others'&nbsp;commits&nbsp;stay** | Commits by another author are never rewritten. |
| **Each&nbsp;commit&nbsp;checked** | The agent picks the repository's own build or typecheck command, and the script runs it on each new commit in a throwaway checkout, where nothing is left over from the commit checked before. Where no check can run in a fresh checkout, the report says the checks were skipped. |
| **One&nbsp;command&nbsp;to&nbsp;undo** | Each run prints a restore command and keeps the old commits for 30 days. |
| **Credit&nbsp;kept** | `Signed-off-by` and `Co-authored-by` lines of the original commits are carried over, or the run stops until the plan says where each one goes. |
| **No&nbsp;waiting** | A call to the remote never asks for a password, and it is given up on after two minutes. |

<details>
<summary><b>What it leaves in your repository</b></summary>

<br>

Everything it keeps is inside `.git`, and nothing is added to your working folder:

- `refs/tidied/<branch>`: a marker that says this branch tip was tidied. A push hook can read it.
- `refs/tidy-backup/<branch>/<time>`: the old commits, for the restore command. A later run removes the ones older than 30 days.
- `.git/tidy/` and `.git/tidy-state.json`: the plan, the diff, the state of a run in progress and a log with one line per run. The log goes elsewhere only if you set `tidy.log`.

</details>

<details>
<summary><b>Requirements and settings</b></summary>

<br>

Python 3.9 or newer and git 2.36 or newer. The per-commit checks run in bash; on Windows that is the bash that comes with Git for Windows. Tested on Linux, macOS and Windows.

It works with no setup. A few optional git settings adapt it to your habits, such as which repositories must use `type(scope): subject` messages. They are listed under Settings in the skill's [SKILL.md](skills/tidy-commits/SKILL.md), and its [references](skills/tidy-commits/references/) folder covers the rarer cases: the stops that need a decision from you, credit lines, and unusual clones.

</details>

## Tests

The scripts that change a repository have a test suite. Every test builds its own git repository in a temporary folder, and it needs only Python and git. CI runs it on Linux, macOS and Windows.

```bash
python -m unittest discover -s tests -v
```

---

<p align="center">
  Have a case a skill should handle better, a question or an idea? <a href="https://github.com/specialone0007/skills/issues">Open an issue</a>.
</p>

<p align="center">
  <sub>
    <a href="CHANGELOG.md">Changelog</a> &nbsp;·&nbsp;
    <a href="https://github.com/specialone0007/skills/releases">Releases</a> &nbsp;·&nbsp;
    <a href="https://www.linkedin.com/in/furkanreha">LinkedIn</a> &nbsp;·&nbsp;
    <a href="LICENSE">MIT license</a>
  </sub>
</p>
