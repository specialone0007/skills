# Tidy Commits

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset="../../.github/assets/tidy-commits-narrow.svg">
    <img src="../../.github/assets/tidy-commits-wide.svg" width="100%" alt="tidy-commits: eight small commits such as wip, fix typo and address review become three logical commits, a refactor, a feature and its docs.">
  </picture>
</p>

An agent commits often: a step, a fix for the step, a typo, a review round. That is good while working and noisy in the history. Before a push, this skill regroups those commits into a few logical ones, one for each separate reason the change has.

Before this release it ran about 140 times on my own and my company's repositories: more than 1,000 commits became about 400.

It needs Python 3.9 or newer and git 2.36 or newer, and works with no setup.

## How It Works

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset="../../.github/assets/git-and-pull-requests-narrow.svg">
    <img src="../../.github/assets/git-and-pull-requests-wide.svg" width="100%" alt="Where each skill works, from code to merge: code, commit, tidy-commits (available now), push, pull request, pr-critic (coming next), merge.">
  </picture>
</p>

1. **You ask before a push**, in your own words: *"tidy my commits"* or *"clean up these commits before I push"*. The agent also starts the skill without being asked, before any push of two or more commits. To have it start only when you ask, delete the words `Use before pushing two or more commits, or` from the `description` line at the top of the skill's [`SKILL.md`](../../skills/tidy-commits/SKILL.md).
2. **The agent reads the diff** and decides the grouping and the messages.
3. **A bundled script does every git step**, so nothing is rebuilt by hand with `reset` or an interactive rebase. The script is [`tidy.py`](../../skills/tidy-commits/scripts/tidy.py).
4. **You get a short report and one command to undo the run:**

   > **Tidy Commits: feat/export** — 8 commits became 3; same files, byte for byte; `npm run build` passed on each new commit.

   ```text
   git update-ref refs/heads/feat/export refs/tidy-backup/feat/export/<time> <new tip>
   ```

The agent pushes only if you asked for a push. Otherwise the tidied commits stay local until you say so.

When a rewrite would not be safe, for example when some of the commits also belong to another local branch, the run stops, says why, and leaves the branch exactly as it was.

## What the Script Guarantees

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

A few optional git settings adapt it to your habits, such as which repositories must use `type(scope): subject` messages. They are listed in the skill's [settings.md](../../skills/tidy-commits/references/settings.md), and the rest of its [references](../../skills/tidy-commits/references/) folder covers the rarer cases: the stops that need a decision from you, credit lines, and unusual clones.

</details>

---

[← All skills](../../README.md#available-skills)
