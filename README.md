<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset=".github/assets/header-narrow.svg">
    <img src=".github/assets/header-wide.svg" width="100%" alt="Skills: agent skills for daily engineering work, by Furkan Reha.">
  </picture>
</p>

<p>
  <a href="https://github.com/specialone0007/skills/actions/workflows/ci.yml"><img src="https://github.com/specialone0007/skills/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/specialone0007/skills/releases/latest"><img src="https://img.shields.io/github/v/release/specialone0007/skills?label=release&color=25c0d8" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/specialone0007/skills?color=7d828e" alt="MIT license"></a>
</p>

For Claude Code, Codex, Cursor, Copilot CLI and any other agent that reads the [Agent Skills](https://agentskills.io) format.

## Install

```bash
npx skills add specialone0007/skills
```

The [skills installer](https://github.com/vercel-labs/skills) asks which skills, which agents, and this project or all projects. Needs Node.js&nbsp;22.20+.

<details>
<summary><b>Updates, Removal and the Claude Code Plugin</b></summary>

<br>

```bash
npx skills update
npx skills remove tidy-commits
```

To use the Claude Code plugin instead, type this inside Claude Code. With both installed you get every skill twice:

```text
/plugin marketplace add specialone0007/skills
/plugin install specialone0007-skills@specialone0007
```

To update or uninstall the plugin, from a terminal:

```bash
claude plugin marketplace update specialone0007
claude plugin update specialone0007-skills@specialone0007
claude plugin uninstall specialone0007-skills@specialone0007
```

</details>

## Available Skills

| Category | Skill | What It Does |
| --- | --- | --- |
| [Git and Pull Requests](#git-and-pull-requests) | [`tidy-commits`](docs/skills/tidy-commits.md) | Turns a pile of small commits into a few logical ones |
| [Git and Pull Requests](#git-and-pull-requests) | [`pr-critic`](docs/skills/pr-critic.md) | Reviews a pull request, gets it fixed and scores it |
| [Videos and Posts](#videos-and-posts) | [`github-recap`](docs/skills/github-recap.md) | Makes a short video of your year on GitHub |

## Git and Pull Requests

### Tidy Commits

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset=".github/assets/tidy-commits-narrow.svg">
    <img src=".github/assets/tidy-commits-wide.svg" width="100%" alt="tidy-commits: eight small commits such as wip, fix typo and address review become three logical commits, a refactor, a feature and its docs.">
  </picture>
</p>

Groups unpushed commits by purpose, when you ask or by itself before a push of two or more. Files stay identical, pushed commits stay untouched, and one command undoes it. In real use, over 1,000 commits became about 400.

**Ask for it:** *"tidy my commits"* &nbsp;·&nbsp; **Needs:** Python 3.9+, git 2.36+ &nbsp;·&nbsp; [How it works&nbsp;→](docs/skills/tidy-commits.md)

### PR Critic

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset=".github/assets/pr-critic-narrow.svg">
    <img src=".github/assets/pr-critic-wide.svg" width="100%" alt="pr-critic: every critic is a fresh agent that never saw the work. Critic 1 reviews the pull request and scores it 5 out of 10. Your agent fixes the 6 problems, and critic 2 checks the fixes: 7 out of 10. Your agent fixes 2 more, and critic 3 gives 9 out of 10, which is good enough. You get one comment on the pull request and decide whether to merge.">
  </picture>
</p>

A fresh critic, one that never saw the work, reads the change and scores it out of ten. Your agent fixes what it finds, a new critic checks each fix, and this repeats until the score is good enough. You read one comment on the pull request; it never approves or merges.

**Ask for it:** *"run pr-critic on this PR"* &nbsp;·&nbsp; **Needs:** `gh`, Python 3.11+, git &nbsp;·&nbsp; [How it works&nbsp;→](docs/skills/pr-critic.md)

## Videos and Posts

### GitHub Recap

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset=".github/assets/github-recap-narrow.svg">
    <img src=".github/assets/github-recap-wide.svg" width="100%" alt="github-recap in four steps: you answer five questions, the skill reads your stats from GitHub, you check a preview sheet of every card as a still, and you get a two-minute 1080x1350 video with a soundtrack.">
  </picture>
</p>

Shows your contributions, longest streak, busiest hours, top repos, languages, pull requests and reviews, sized for LinkedIn and X. Private repo names stay hidden unless you choose to show them.

**Ask for it:** *"make my GitHub recap"* &nbsp;·&nbsp; **Needs:** `gh`, Node.js 22+, Python 3.9+, ffmpeg, Chrome &nbsp;·&nbsp; [How it works&nbsp;→](docs/skills/github-recap.md)

## How the Skills Are Built

Each skill is one short file of rules and steps, plus files the agent opens only when needed. [Skill Structure](docs/skill-structure.md) describes the layout and has a template. CI checks every skill and runs over 500 tests on Linux, macOS and Windows.

---

[Open an issue](https://github.com/specialone0007/skills/issues) &nbsp;·&nbsp; [Changelog](CHANGELOG.md) &nbsp;·&nbsp; [LinkedIn](https://www.linkedin.com/in/furkanreha)
