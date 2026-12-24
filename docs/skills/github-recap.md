# GitHub Recap

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset="../../.github/assets/github-recap-narrow.svg">
    <img src="../../.github/assets/github-recap-wide.svg" width="100%" alt="github-recap in four steps: you answer five questions, the skill reads your stats from GitHub, you check a preview sheet of every card as a still, and you get a two-minute 1080x1350 video with a soundtrack.">
  </picture>
</p>

A video of about two minutes on your year on GitHub: contributions, your longest streak, the hours you code, your top repos and languages, pull requests and code review, in 1080x1350 for a LinkedIn or X post, with a soundtrack made on your computer.

Every number on screen comes from GitHub, read through the `gh` CLI for the account it is signed in to. Nothing is typed in by hand.

It needs the `gh` CLI signed in (with the `repo` scope for private repos), Node.js 22 or newer, Python 3.9 or newer with numpy, scipy and Pillow, ffmpeg, and Chrome, Chromium or Edge. The skill checks all of them first and tells you what is missing.

## How It Works

1. **You ask**, in your own words: *"make my GitHub recap"*.
2. **Five short questions**: the year, whether private repo names show (hidden by default, shown as "and 3 private repos"), repos to leave out of the numbers, the soundtrack (calm, bright or none) and the colour theme (classic, light or GitHub green).
3. **The stats are gathered** from GitHub. A busy year takes a few minutes.
4. **You see every card as a still** on one sheet, and can change the theme or the repo names before anything renders.
5. **The video renders** in 15 to 40 minutes, depending on the computer, into a `github-recap-<year>` folder: the video, a silent copy and the stats behind every card. A new soundtrack on the finished video takes under a minute.

---

[← All skills](../../README.md#available-skills)
