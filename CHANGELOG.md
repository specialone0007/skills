# Changelog

User-visible changes by version, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.6.0] - 2026-12-30

### Changed

- `pr-critic`: the four levels have new rules, and each level now follows from one named reason. Critical is harm that undoing the merge would not repair, or a change that does not work at all. Important means that people cannot do something, or are not told that something is wrong. Minor is anything else the change makes worse. Expect more Important problems and fewer Notes.
- `pr-critic`: a missing test is Minor when a mistake there could go unnoticed, and a Note when somebody would see it at once.
- `pr-critic`: a comment that a fix adds during the run no longer excuses a problem as wanted.

## [0.5.3] - 2026-12-29

### Changed

- `pr-critic`: the comment shows a check that still runs as running, and says to wait for it. Before, it could count as missing, and the comment said to run it again.
- `pr-critic`: the docs page says to use auto mode in Claude Code for a run nobody watches, and that a run may correct a wrong claim in your own pull request's description.

### Fixed

- `pr-critic`: the last check before a post also finds keys of GitLab, Stripe, Google, npm and SendGrid, the newer GitHub tokens, JSON web tokens and private key headers when they stand alone in a sentence.
- `pr-critic`: after the push it waits at most 30 minutes for the checks. A check that never finished could keep the run open for good.
- `pr-critic`: before it corrects a claim in the pull request's description, it reads the description again. Before, it could overwrite an edit made during the run.

## [0.5.2] - 2026-12-29

### Fixed

- `pr-critic`: the command that lists the names in a sample env file ended in a stray backslash. An agent that runs the checks by hand could get an error there on a strict `awk`.

## [0.5.1] - 2026-12-28

### Fixed

- `pr-critic`: a secret file that the change renames or copies, such as `.env` to `settings.txt`, is still treated as a secret file. Before, the critic could read what was in it.
- `pr-critic`: a private key that the change puts into a file the project already has, such as `.npmrc` or `server.pem`, is now Critical and stops the push. The comment then says to take out the key and keep the file.
- `pr-critic`: with `same as`, the link to the other PR's comment has to be in the same repository.

## [0.5.0] - 2026-12-28

### Changed

- `pr-critic`: the comment has a new design. Problems, notes and the part about the review stand in tables with the level, the title and the file. A problem opens into short parts: what happens, why, and how to fix it.
- `pr-critic`: with `manual`, the box that picks a problem stands in the first column of its row.
- `pr-critic`: the box on top now starts with Next Step. Before, it was the last row.
- `pr-critic`: a problem that the critic takes back is now listed under "False Alarms", not "Dropped".
- `pr-critic`: when some problems need you and the agent can fix the others, Next Step now says which ones are yours.

## [0.4.1] - 2026-12-26

### Fixed

- `pr-critic`: the "Look Here" line of the comment no longer has a capital letter in the middle of its sentence, as in "because The description".

## [0.4.0] - 2026-12-25

### Removed

- `github-recap`: the skill is gone, and updating the plugin removes it. Its last version stays in [v0.3.1](https://github.com/specialone0007/skills/tree/v0.3.1/skills/github-recap).

## [0.3.1] - 2026-12-25

### Fixed

- `tidy-commits`: when nothing needs regrouping, the report now also names files that are in no commit. Before, only the longer path did.
- `tidy-commits`: the skill no longer says two different things about commits that someone took off the remote. It asks you, and records them only after your yes.
- `github-recap`: when you choose "Let me pick" for private repository names, it now asks which ones to show before it asks to render.
- `pr-critic`: the step that fixes problems now also reads the list of secret files it must never open.

### Changed

- `tidy-commits`: says to tidy unpushed commits before a `pr-critic` run, because the commits that run makes keep their SHAs.
- `pr-critic`: [its page](docs/skills/pr-critic.md) now says what one review costs, what happens when your agent disagrees with a finding, and when a key stops the push.

## [0.3.0] - 2026-12-25

### Added

- `pr-critic`: a new skill that has a pull request, or a branch without one, reviewed by a fresh critic that never saw the work. Your agent fixes what it finds, a new critic checks each fix, and the result is one comment with a score out of ten. It pushes once at the end and never approves or merges. Needs Python 3.11 or newer.

### Changed

- `tidy-commits`: the skill text names only skills that this repository publishes. What the skill does is the same.

## [0.2.4] - 2026-12-23

### Added

- [docs/skill-structure.md](docs/skill-structure.md) describes one layout for every skill, small or large, and [docs/moving-a-skill.md](docs/moving-a-skill.md) how to move an older skill into it. `tools/check_skills.py` checks the layout, and `tools/compare_skill.py` lists every sentence that a move changed.

### Changed

- `tidy-commits` and `github-recap`: the skill text follows the common layout, with the rules first and each step ending in a line that says when it is done. The scripts and what the skills do are the same.

## [0.2.3] - 2026-12-23

### Changed

- `tidy-commits`: the skill now says what happens to unpushed commits that fix what a review of one commit found: they are folded into the commit they fix, like any other review fix. The script already did this.
- `tidy-commits`: the skill text has an example line for commits that are recorded as they are, and says which skills to use for a review instead.

## [0.2.2] - 2026-12-21

### Fixed

- `github-recap`: numbers of 1,000 and more roll like smaller ones. Every digit, the ones before the comma included, now spins at its own speed and they all settle together, so no two digits move in step and the front no longer crawls from 0 to 1 while the rest spin.

## [0.2.1] - 2026-12-21

### Changed

- `github-recap`: the video runs a little quicker, at 128 beats a minute instead of 120. Every card is about 6% shorter, with its number rolls and reading time sped up to match, and the soundtrack keeps to the same beat, so a full year comes to about 1 minute 50 seconds.

## [0.2.0] - 2026-12-20

### Added

- `github-recap`: a new skill that makes a short video of the signed-in account's year on GitHub, with every number read from GitHub. It asks five questions, shows the cards as stills to approve, then renders a 1080x1350 MP4 with a generated soundtrack.

## [0.1.3] - 2026-12-15

### Fixed

- `tidy-commits`: on Windows with the system's long-path setting off, a check that leaves a file with a path longer than 260 characters no longer stops the run before the next check. 0.1.2 fixed this for the end of the run only.
- `tidy-commits`: on Windows, a fetch that passes its time limit now also ends a helper program git started in its first moments. Before, such a helper could keep running after the run gave up on the remote.

## [0.1.2] - 2026-12-15

### Fixed

- `tidy-commits`: on Windows with the system's long-path setting off, a check that left files with a path longer than 260 characters (deep `node_modules` files, say) no longer leaves the temporary checkout behind in the temp folder.

## [0.1.1] - 2026-12-15

### Fixed

- `tidy-commits`: on Windows, a read-only folder link (junction) that a check left in the temporary checkout is now removed as a link. Before, git could delete the files it pointed at.
- `tidy-commits`: a check that deletes the temporary checkout's `.git` file can no longer make the next checkout land on your own folder. The run stops with nothing changed.
- `tidy-commits`: a stop no longer says commits "already pass the checks" when only their subjects were looked at, and a failed check no longer offers `--no-check` as a way out.
- `tidy-commits`: subjects that start with `wip` or `fixup` count as junk, not only those exact words, and so do `tmp` or `oops` with one more word, such as `tmp commit`.
- `tidy-commits`: the undo command names the new tip, so git refuses it once you have committed on top. Before, it dropped those newer commits without a word.
- `tidy-commits`: a file name that holds a carriage return (macOS keeps a folder's icon in one) no longer ends the run with "content check failed".
- `tidy-commits`: where git refuses a folder for its owner, as in a container, the stop passes on git's own message. Before, it said the folder was not a git repository.
- `tidy-commits`: several runs started at the same moment end in a plain stop that says to run again, not in a raw git error.
- `tidy-commits`: a state file left by a killed run no longer blocks every later run when its process number has gone to another program.

### Added

- `tidy-commits`: `inspect` names unpushed commits by another author that stay below yours, and gives the line each hunk of a file starts at (`hunkAt`).

### Changed

- `tidy-commits`: a new commit keeps the author of the commits it is made from and the date of the newest one that touched its files. Before, every new commit carried your current name and the time of the run. Where the commits carry more than one author name, the new ones are under your current one and a note says so.
- `tidy-commits`: `SKILL.md` opens with the short path for a small push, and the settings and the notes on a killed run moved into the skill's `references/` folder, so an agent reads them only when a run needs them.

## [0.1.0] - 2026-12-13

### Added

- `tidy-commits`: regroups the commits a push would publish into a few logical ones. A bundled script does every git step: it keeps the content identical, checks each new commit with your build command, never touches the working folder or pushed commits, and leaves an undo command.
- A test suite for `tidy-commits`, run in CI on Linux, macOS and Windows.
- Repository layout: the `skills/` folder, the Claude Code plugin and marketplace files, install instructions for both routes, and CI validation of the plugin files.

[0.6.0]: https://github.com/specialone0007/skills/releases/tag/v0.6.0
[0.5.3]: https://github.com/specialone0007/skills/releases/tag/v0.5.3
[0.5.2]: https://github.com/specialone0007/skills/releases/tag/v0.5.2
[0.5.1]: https://github.com/specialone0007/skills/releases/tag/v0.5.1
[0.5.0]: https://github.com/specialone0007/skills/releases/tag/v0.5.0
[0.4.1]: https://github.com/specialone0007/skills/releases/tag/v0.4.1
[0.4.0]: https://github.com/specialone0007/skills/releases/tag/v0.4.0
[0.3.1]: https://github.com/specialone0007/skills/releases/tag/v0.3.1
[0.3.0]: https://github.com/specialone0007/skills/releases/tag/v0.3.0
[0.2.4]: https://github.com/specialone0007/skills/releases/tag/v0.2.4
[0.2.3]: https://github.com/specialone0007/skills/releases/tag/v0.2.3
[0.2.2]: https://github.com/specialone0007/skills/releases/tag/v0.2.2
[0.2.1]: https://github.com/specialone0007/skills/releases/tag/v0.2.1
[0.2.0]: https://github.com/specialone0007/skills/releases/tag/v0.2.0
[0.1.3]: https://github.com/specialone0007/skills/releases/tag/v0.1.3
[0.1.2]: https://github.com/specialone0007/skills/releases/tag/v0.1.2
[0.1.1]: https://github.com/specialone0007/skills/releases/tag/v0.1.1
[0.1.0]: https://github.com/specialone0007/skills/releases/tag/v0.1.0
