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

<p id="available-skills">
  <a href="#tidy-commits"><picture><source media="(max-width: 640px)" srcset=".github/assets/tidy-commits-card-narrow.svg"><img src=".github/assets/tidy-commits-card-wide.svg" alt="tidy-commits: turns a pile of small commits into a few logical ones"></picture></a><!--
  --><a href="#pr-critic"><picture><source media="(max-width: 640px)" srcset=".github/assets/pr-critic-card-narrow.svg"><img src=".github/assets/pr-critic-card-wide.svg" alt="pr-critic: reviews a pull request, gets it fixed and scores it"></picture></a><!--
  --><a href="#github-recap"><picture><source media="(max-width: 640px)" srcset=".github/assets/github-recap-card-narrow.svg"><img src=".github/assets/github-recap-card-wide.svg" alt="github-recap: makes a short video of your year on GitHub"></picture></a>
</p>

<p id="install">
  <picture>
    <source media="(max-width: 640px)" srcset=".github/assets/section-install-narrow.svg">
    <img src=".github/assets/section-install-wide.svg" width="100%" alt="Install">
  </picture>
</p>

```bash
npx skills add specialone0007/skills
```

For Claude Code, Codex, Cursor, Copilot CLI and any other agent that reads the Agent Skills format. The installer asks which skills, which agents and where. Needs Node.js&nbsp;22.20+.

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

<a href="https://github.com/vercel-labs/skills"><img src=".github/assets/button-about-the-installer.svg" height="40" alt="About the Installer"></a>

</details>

<p id="git-and-pull-requests">
  <picture>
    <source media="(max-width: 640px)" srcset=".github/assets/section-git-and-pull-requests-narrow.svg">
    <img src=".github/assets/section-git-and-pull-requests-wide.svg" width="100%" alt="Git and Pull Requests">
  </picture>
</p>

<p id="tidy-commits">
  <a href="docs/skills/tidy-commits.md">
    <picture>
      <source media="(max-width: 640px)" srcset=".github/assets/tidy-commits-panel-narrow.svg">
      <img src=".github/assets/tidy-commits-panel-wide.svg" width="100%" alt="Tidy Commits: eight small commits such as wip, fix typo and address review become three logical commits, a refactor, a feature and its docs.">
    </picture>
  </a>
</p>

Runs when you ask, or by itself before a push of two or more commits. Files stay identical, pushed commits stay untouched, and one command undoes it. In real use, over 1,000 commits became about 400.

**Ask for it:** *"tidy my commits"* &nbsp;·&nbsp; **Needs:** Python 3.9+, git 2.36+

<p id="pr-critic">
  <a href="docs/skills/pr-critic.md">
    <picture>
      <source media="(max-width: 640px)" srcset=".github/assets/pr-critic-panel-narrow.svg">
      <img src=".github/assets/pr-critic-panel-wide.svg" width="100%" alt="PR Critic: every critic is a fresh agent that never saw the work. Critic 1 reviews the pull request and scores it 5 out of 10. Your agent fixes the 6 problems, and critic 2 checks the fixes: 7 out of 10. Your agent fixes 2 more, and critic 3 gives 9 out of 10, which is good enough. You get one comment on the pull request and decide whether to merge.">
    </picture>
  </a>
</p>

Looks for bugs, missing tests, leaked secrets and docs that no longer match the code. The next critic checks every fix, and only checked fixes are pushed. It never approves or merges.

**Ask for it:** *"run pr-critic on this PR"* &nbsp;·&nbsp; **Needs:** `gh`, Python 3.11+, git

<p id="videos-and-posts">
  <picture>
    <source media="(max-width: 640px)" srcset=".github/assets/section-videos-and-posts-narrow.svg">
    <img src=".github/assets/section-videos-and-posts-wide.svg" width="100%" alt="Videos and Posts">
  </picture>
</p>

<p id="github-recap">
  <a href="docs/skills/github-recap.md">
    <picture>
      <source media="(max-width: 640px)" srcset=".github/assets/github-recap-panel-narrow.svg">
      <img src=".github/assets/github-recap-panel-wide.svg" width="100%" alt="GitHub Recap in four steps: you answer five questions, the skill reads your stats from GitHub, you check a preview sheet of every card as a still, and you get a two-minute 1080x1350 video with a soundtrack.">
    </picture>
  </a>
</p>

Shows your contributions, longest streak, busiest hours, top repos, languages, pull requests and reviews, sized for LinkedIn and X. Private repo names stay hidden unless you choose to show them.

**Ask for it:** *"make my GitHub recap"* &nbsp;·&nbsp; **Needs:** `gh`, Node.js 22+, Python 3.9+, ffmpeg, Chrome

<p id="how-the-skills-are-built">
  <picture>
    <source media="(max-width: 640px)" srcset=".github/assets/section-how-the-skills-are-built-narrow.svg">
    <img src=".github/assets/section-how-the-skills-are-built-wide.svg" width="100%" alt="How the Skills Are Built">
  </picture>
</p>

Each skill is one short file of rules and steps, plus files the agent opens only when needed. One guide describes the layout and has a template. CI checks every skill and runs over 500 tests on Linux, macOS and Windows.

<p>
  <a href="docs/skill-structure.md"><img src=".github/assets/button-skill-structure.svg" height="40" alt="Skill Structure"></a>
  <a href="CHANGELOG.md"><img src=".github/assets/button-changelog.svg" height="40" alt="Changelog"></a>
  <a href="https://github.com/specialone0007/skills/issues"><img src=".github/assets/button-open-an-issue.svg" height="40" alt="Open an Issue"></a>
  <a href="https://www.linkedin.com/in/furkanreha"><img src=".github/assets/button-linkedin.svg" height="40" alt="LinkedIn"></a>
</p>
