<h1 align="center">Skills</h1>

<p align="center">
  Agent skills for daily engineering work, by <a href="https://www.linkedin.com/in/furkanreha">Furkan Reha</a>.<br>
  Each engineering skill was used every day on real repositories before it was released.
</p>

<p align="center">
  <a href="https://github.com/specialone0007/skills/actions/workflows/ci.yml"><img src="https://github.com/specialone0007/skills/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/specialone0007/skills/releases/latest"><img src="https://img.shields.io/github/v/release/specialone0007/skills?label=release&color=blue" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/specialone0007/skills" alt="MIT license"></a>
</p>

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset=".github/assets/skills-narrow.svg">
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

This uses [skills.sh](https://skills.sh), an open installer for agent skills, and needs Node.js 22.20 or later. It asks which of your agents to install for, and which skills once a repository holds more than one, then puts the files in your project, in the agent's own skills folder (`.claude/skills/` for Claude Code), where you can read, edit and commit them.

To install for all your projects instead:

```bash
npx skills add specialone0007/skills -g
```

<details>
<summary><b>Install as a Claude Code Plugin Instead</b></summary>

<br>

Use this route when Claude Code is your only agent and you want its plugin manager to handle the files. Pick one route per agent: installing both gives you every skill twice. Type these inside Claude Code:

```text
/plugin marketplace add specialone0007/skills
/plugin install specialone0007-skills@specialone0007
```

</details>

<details>
<summary><b>Update or Remove</b></summary>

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

## Available Skills

| Skill | What It Does | Since |
| --- | --- | --- |
| [`tidy-commits`](#tidy-commits) | Regroups a pile of small commits into a few logical ones before a push | [0.1.0](https://github.com/specialone0007/skills/releases/tag/v0.1.0) |
| [`github-recap`](#github-recap) | Makes a short video of your year on GitHub, every number from GitHub itself | [0.2.0](https://github.com/specialone0007/skills/releases/tag/v0.2.0) |

More skills follow, one at a time. None assumes a framework, a language or a folder layout: each reads the conventions from the repository it runs in.

All of them are laid out the same way, described in [Skill Structure](docs/skill-structure.md): one short file with the rules and the steps, and extra files that the agent opens only when a step needs them.

## Tidy Commits

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset=".github/assets/tidy-commits-narrow.svg">
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/tidy-commits-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/tidy-commits-light.svg">
    <img src=".github/assets/tidy-commits-light.svg" alt="tidy-commits: eight small commits such as wip, fix typo and address review become three logical commits, a refactor, a feature and its docs.">
  </picture>
</p>

An agent commits often: a step, a fix for the step, a typo, a review round. That is good while working and noisy in the history. Before a push, this skill regroups those commits into a few logical ones, one for each separate reason the change has.

Before this release it ran about 140 times on my own and my company's repositories: more than 1,000 commits became about 400.

It needs Python 3.9 or newer and git 2.36 or newer, and works with no setup.

### How It Works

1. **You ask before a push**, in your own words: *"tidy my commits"* or *"clean up these commits before I push"*. The agent also starts the skill without being asked, before any push of two or more commits. To have it start only when you ask, delete the words `Use before pushing two or more commits, or` from the `description` line at the top of the skill's [`SKILL.md`](skills/tidy-commits/SKILL.md).
2. **The agent reads the diff** and decides the grouping and the messages.
3. **A bundled script does every git step**, so nothing is rebuilt by hand with `reset` or an interactive rebase. The script is [`tidy.py`](skills/tidy-commits/scripts/tidy.py).
4. **You get a short report and one command to undo the run:**

   > **Tidy Commits: feat/export** — 8 commits became 3; same files, byte for byte; `npm run build` passed on each new commit.

   ```text
   git update-ref refs/heads/feat/export refs/tidy-backup/feat/export/<time> <new tip>
   ```

The agent pushes only if you asked for a push. Otherwise the tidied commits stay local until you say so.

When a rewrite would not be safe, for example when some of the commits also belong to another local branch, the run stops, says why, and leaves the branch exactly as it was.

### What the Script Guarantees

- **Same content.** The last new commit must hold exactly the same files as the last old one, or the branch is not moved.
- **Your folder is not touched.** It never changes the working folder or the staging area. Uncommitted work, yours or another agent's, stays as it is.
- **Nothing pushed is rewritten.** Only commits that are not on the remote yet are regrouped, so it never needs a force push. Commits by another author stay as they are too.
- **Each new commit is checked.** The script runs the repository's build or typecheck command, which the agent picks, on each new commit in a throwaway checkout. If no check can run there, the report says the checks were skipped.
- **One command to undo.** Each regroup prints an undo command and keeps the old commits for 30 days. The command refuses if you have committed on top since, so it never drops newer work.
- **Author and date kept.** A new commit keeps the author of the commits it is made from, and the date of the newest one that touched its files. Where those commits carry more than one author name, the new ones are under your current name and the report says so.

<details>
<summary><b>More Guarantees</b></summary>

<br>

- **Tags.** A commit that a tag points at is never regrouped.
- **A second look at the remote.** The script looks at the remote again right before it rewrites, and once more after the checks have run.
- **Clean checks.** Each check starts in a folder with nothing left over from the check before it.
- **Credit kept.** `Signed-off-by` and `Co-authored-by` lines of the original commits are carried over, or the run stops until the agent says where each one goes.
- **No waiting.** A call to the remote never asks for a password and ends after two minutes.

</details>

<details>
<summary><b>What It Leaves in Your Repository</b></summary>

<br>

Everything it keeps is inside `.git`, and nothing is added to your working folder:

- `refs/tidied/<branch>`: a marker that says this branch tip was tidied. A push hook can read it.
- `refs/tidy-backup/<branch>/<time>`: the old commits, for the undo command. A later run removes the ones older than 30 days.
- `.git/tidy/` and `.git/tidy-state.json`: the agent's grouping plan, the diff, the state of a run in progress and a log with one line per run. The log goes elsewhere only if you set `tidy.log`.

</details>

<details>
<summary><b>Platforms and Settings</b></summary>

<br>

Tested on Linux, macOS and Windows. The per-commit checks run in bash; on Windows that is the bash that comes with Git for Windows.

A few optional git settings adapt it to your habits, such as which repositories must use `type(scope): subject` messages. They are listed in the skill's [settings.md](skills/tidy-commits/references/settings.md), and the rest of its [references](skills/tidy-commits/references/) folder covers the rarer cases: the stops that need a decision from you, credit lines, and unusual clones.

</details>

## GitHub Recap

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset=".github/assets/github-recap-narrow.svg">
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/github-recap-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/github-recap-light.svg">
    <img src=".github/assets/github-recap-light.svg" alt="github-recap in four steps: you answer five questions, the skill reads your stats from GitHub, you check a preview sheet of every card as a still, and you get a two-minute 1080x1350 video with a soundtrack.">
  </picture>
</p>

A video of about two minutes on your year on GitHub: contributions, your longest streak, the hours you code, your top repos and languages, pull requests and code review, in 1080x1350 for a LinkedIn or X post, with a soundtrack made on your computer.

Every number on screen comes from GitHub, read through the `gh` CLI for the account it is signed in to. Nothing is typed in by hand.

It needs the `gh` CLI signed in (with the `repo` scope for private repos), Node.js 22 or newer, Python 3.9 or newer with numpy, scipy and Pillow, ffmpeg, and Chrome, Chromium or Edge. The skill checks all of them first and tells you what is missing.

### How It Works

1. **You ask**, in your own words: *"make my GitHub recap"*.
2. **Five short questions**: the year, whether private repo names show (hidden by default, shown as "and 3 private repos"), repos to leave out of the numbers, the soundtrack (calm, bright or none) and the colour theme (classic, light or GitHub green).
3. **The stats are gathered** from GitHub. A busy year takes a few minutes.
4. **You see every card as a still** on one sheet, and can change the theme or the repo names before anything renders.
5. **The video renders** in 15 to 40 minutes, depending on the computer, into a `github-recap-<year>` folder: the video, a silent copy and the stats behind every card. A new soundtrack on the finished video takes under a minute.

## Tests

Every script that changes a repository is covered by tests, more than 230 so far. Every test builds its own git repository in a temporary folder, so the suite needs only Python and git. CI runs it on Linux, macOS and Windows, and once on git 2.36, the oldest version the skill supports.

```bash
python -m unittest discover -s tests -v
```

---

<p align="center">
  Have a case a skill should handle better, a question or an idea? <a href="https://github.com/specialone0007/skills/issues">Open an issue</a>.
  <br>
  <sub>
    <a href="CHANGELOG.md">Changelog</a> &nbsp;·&nbsp;
    <a href="https://github.com/specialone0007/skills/releases">Releases</a> &nbsp;·&nbsp;
    <a href="https://www.linkedin.com/in/furkanreha">LinkedIn</a> &nbsp;·&nbsp;
    <a href="LICENSE">MIT license</a>
  </sub>
</p>
