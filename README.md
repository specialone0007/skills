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

The first skill is on its way. This list grows with each release.

## What to expect

- **Used before released.** Every skill here ran on real repositories, mine and my company's, before it was published.
- **Any repository.** No skill assumes a framework, a language or a folder layout. It reads the conventions from the repository it runs in.
- **Stated requirements.** If a skill needs a tool on your machine, such as Python or a minimum git version, its section says so.

## Releases

Changes are listed in [CHANGELOG.md](CHANGELOG.md). I post each new skill on [LinkedIn](https://www.linkedin.com/in/furkanreha).

## License

[MIT](LICENSE)
