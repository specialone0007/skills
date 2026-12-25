---
name: tidy-commits
description: Regroups the commits a push is about to publish into as few logical, well-named commits as the change needs, without touching the working folder or anything already pushed. A bundled script does every Git step - it keeps the content byte for byte, checks that each new commit builds, and leaves an undo command. Use before pushing two or more commits, or when the user asks to tidy, clean up, regroup or squash commits before a push. Not for commits already pushed (that needs a force push and the user's yes), and not for reviewing a commit or a pull request.
license: MIT
---

# Tidy Commits

Nothing reaches the remote as a pile of small commits. Before a push, the commits it
would publish become as few logical commits as the change has separate reasons.
You decide the grouping and the messages. `scripts/tidy.py` does every Git step, so
nothing is rebuilt by hand.

Related, where it is installed: use `pr-critic` when the ask is a review of a pull request
or a whole branch, not its grouping. Tidy before a `pr-critic` run: its commits keep their SHAs.

Needs: Python 3.9 or newer, git 2.36 or newer, and bash for the checks. On
Windows that is the bash that comes with Git for Windows.

## Rules

### Never

- Rebuild commits by hand (`reset --soft`, `rebase -i`, `commit --amend` chains)
  instead of `apply`.
- Rewrite or force-push commits already pushed without the user's yes.
- Run `mark --put-back` before the user has said those commits may go back on
  the remote.
- Write `refs/tidied/*` or change a `tidy.*` setting yourself.
- Stash, reset or commit someone else's uncommitted edits to get a clean
  folder. The script does not need one.
- Edit or delete `.git/tidy-state.json`. If `tidy.py` says another run is in
  progress and none is, tell the user the state file path it printed; deleting
  it is theirs to do.

## Setup

Run `scripts/tidy.py` from the repo folder, or pass `--repo <path>`:
`python <this skill's folder>/scripts/tidy.py <subcommand>`, with whichever of
`python`, `python3` or `py -3` the machine has. It prints one JSON object
(`--format text` prints the same as plain lines). Exit 0 means done, 3 means
stopped with a reason in `stop`, 1 means an error. Options go before or after the
subcommand, and `--help` prints the usage.

With no network, add `--no-fetch` to `inspect` and `apply`, and say in your
report that the remote was not fetched.

## Steps

When a step sends you to a file, read all of it, or all of the section it names, before you
go on, unless you have read it since the conversation was last compacted. When it names a
condition, read the file only if the condition holds. After a compaction, first read again
what Setup and the current step name, on the same conditions.

Most runs are this short: `inspect`; if `markable` is true and each commit is
already one logical change with a subject that says what it does, `mark`; then step 4,
whose report also names every file in `untracked` and `uncommitted`. Steps 2
and 3 are for the rest.

### 1. Inspect

`tidy.py inspect` fetches the push remote, then reports what the next push would
publish. A slow remote can take a few minutes, so run it in the foreground with
a timeout of 5 minutes or more.

- `commits`: the unpushed commits, oldest first, with their bodies.
- `files`: the changed files, each with its number of `hunks`. Hunks are
  numbered from 1 in the order they stand in that file's diff; `hunkAt`
  lists the line each one starts at in the new file. `diff`: the path of
  the full diff.
- `style`: the rules new subjects follow, and `houseStyle`: recent subjects
  to copy (see Messages).
- `signoffs`, `coauthors`, `signoffsToPlace`: credit lines the original
  commits carry (see Messages).
- `untracked`, `uncommitted`: files with work that is in no commit.
- `markable`: whether the rules allow the commits to be recorded as they
  are. Whether they are logical is still yours to judge (step 2).
- `notes`: anything else the run has to say, for example unpushed commits
  by another author below yours, which stay as they are and are pushed with
  yours. Pass the notes on in your report.
- `plan`: where to write the plan.

What the result asks of you:

- `nothing`: no unpushed commits, or only a merge commit, so there is
  nothing to tidy.
- `stop`: a rewrite is not safe. Do what the stop says (`next`, where it has
  one). Where it offers `mark`, take it only if each commit is already a
  logical change with a subject that says what it does; otherwise ask the
  user, quoting the reason. Never work around a stop. Where it names a `tidy.*`
  setting, quote the command to the user and never run it yourself. Where it
  names `--put-back`, ask, and run it only after the user's yes.
  [references/stops.md](references/stops.md) explains each stop.
- `untracked` is not empty: each file must be committed first (then inspect
  again), or named in your report with why it is not part of the change.
- `uncommitted` is not empty: these edits never block a run and are left
  exactly as they are, since the script touches neither the folder nor the
  index. If they belong to the change, commit them first, then inspect
  again. Otherwise they are often another agent's work in progress: leave
  them alone and name them in your report.

Done when: `inspect` ended without a `stop`, and every file in `untracked` and `uncommitted` is
committed or noted for your report. After you fix what a stop names, inspect again. On
`nothing`, or after a `mark` that a stop offered, go to step 4. On a stop that only the user
can settle, the run ends with your report, which asks them.

### 2. Decide The Grouping

**Read the diff**, then decide.

- The commits are already logical and `markable` is true: `tidy.py mark`,
  then go to step 4. `markable` only says the rules allow it: `mark` refuses
  more than 5 commits and any commit that fails the subject rules, whoever
  its author. It cannot tell that `readme` or `use two` says too little, or
  that two commits belong together. You can; if so, regroup them. It records
  the tip in `refs/tidied/<branch>`, which a push hook or CI can read, and
  changes nothing else.
- Otherwise write `plan.json` at the `plan` path (it is inside `.git`, so it
  can never be committed by accident).
- A commit body with a `PR Critic round <k>:` line: read
  [references/pr-critic.md](references/pr-critic.md) before you decide.

#### plan.json

```json
{
  "base": "<base from inspect, unchanged>",
  "orig": "<orig from inspect, unchanged>",
  "commits": [
    {
      "message": "refactor(api): extract request parsing\n\nThe export needs the same parsing.",
      "paths": ["src/api/parse.ts"],
      "hunks": { "src/api/index.ts": [1] }
    },
    {
      "message": "feat(export): add CSV export",
      "paths": ["src/api/index.ts", "src/export.ts", "src/export.test.ts"]
    }
  ]
}
```

- Every changed file appears in exactly one commit's `paths`; that commit takes
  the file's final content.
- To split a file, earlier commits take some of its numbered hunks in `hunks`,
  and a later commit takes the rest of it in `paths`. Each hunk goes to one
  commit only. A binary file, and a path that changed its type (a file that
  became a link), is never split.
- Both sides of a rename go in the same commit.
- Commits are listed in order. Each one must build on its own, and each one
  must change something: a commit with no files of its own is refused.
- `"dropTrailers": ["Co-authored-by: ..."]`, next to `commits`, leaves a
  credit line out. Use it only when the user says so.

#### Grouping

- One commit = one reason to change, revertable on its own.
- Typical shape: a preparatory refactor; the feature or fix with its own tests;
  docs; unrelated drive-by fixes each alone; formatting-only changes alone.
- Fold wip, typo, lint and review-fix commits into the commit they fix.
- Generated files (lockfiles, snapshots) go with the change that caused them.
- As few commits as the change has separate reasons. A one-purpose branch is
  one commit; most first pushes are 1–3. A review or CI-fix round is normally
  one commit per push, unless its fixes are clearly unrelated. Never split for
  its own sake, and never squash unrelated changes together to get the count
  down.
- Order so every commit builds: refactors and infrastructure first, code with
  its tests.

#### A Long Pile (Dozens Of Commits)

This is the case the skill exists for. Never answer it with "push as is" or a
hand rewrite; regroup it with `apply`.

- Group by area or by part of the feature, not by commit: for example the
  shared changes the feature leans on, the backend, the UI, docs, and the
  review fixes folded into whichever part they fix. Aim for 3 to 8 commits.
- Files touched by several groups go in `paths` of the last group that needs
  them, with earlier groups taking their hunks.
- If a per-commit check fails because two groups depend on each other, merge
  those two groups and apply again. If the parts truly cannot build apart, use
  fewer, larger groups; one commit is the last resort, not the first answer.
- If a stop message has no exit that works, report that message to the user
  word for word. Do not invent other options.

#### Messages

`inspect` reports which rules the new subjects follow, as `style`:

- `strict`: `type(scope): subject`, then a short body saying why. Types: feat,
  fix, chore, docs, refactor, test, perf, ci, build, style, revert.
- `conventional`: the same shape, with the types `houseStyle` shows.
- `house`: copy the style of `houseStyle`; only junk subjects are refused.

Keep what the original bodies carry and still applies: issue references,
`BREAKING CHANGE:` notes, the reason for the change. The repo's own
`commit-msg` hook runs on every message.

Trailers follow the original commits. Add none they did not carry: no
co-author or attribution line of your own.

- Added to every new commit for you: `Signed-off-by` lines, and a
  `Co-authored-by` line that every original commit carries (`onEvery`).
- Yours to place: a `Co-authored-by` line on only some of them goes in the
  message of the new commit that holds that person's work, or `apply` stops.
  Other trailers (`Reviewed-by`, `Change-Id`) are kept the same way.

Read [references/trailers.md](references/trailers.md) when `coauthors` or
`signoffsToPlace` is not empty, or `apply` stops on a credit line.

Done when: `mark` has recorded the commits, or `plan.json` names every changed file. If `mark`
refuses commits of a review round, the run ends with your question to the user.

### 3. Apply

`tidy.py apply <plan.json> --check "<cmd>" [--setup "<cmd>"]`, in the
foreground with your shell tool's longest timeout.

- `--check` is the repo's own build or typecheck command (package.json
  scripts, Makefile, CI config, contributor docs), written in bash. It runs on
  every new commit in a throwaway checkout. Pick one where (commits + 1) runs
  fit in about 8 minutes; CI runs the full suite.
- `--setup` is what a fresh checkout needs first, for example `npm ci`. It
  runs once. Each check starts clean, and only what `--setup` made carries
  over, so put the install in `--setup` and the build in `--check`.
- If the checks cannot run in a fresh checkout at all, use `--no-check` and
  say so in your report. A check that fails on a new commit is never a
  reason for `--no-check`: regroup.
- `apply` fetches once more before it rewrites and looks again after the
  checks have run: a push or a tag made meanwhile stops the run with nothing
  changed.
- A `stop` leaves the branch exactly as it was. Fix the plan and apply once
  more; after a second stop, report to the user.
  When a stop needs explaining, read [references/stops.md](references/stops.md),
  and [references/trailers.md](references/trailers.md) for one on a credit line.

Done when: `apply` exits with 0. After a second stop, or one that only the user can
settle, the run ends with your report.

### 4. Report, And Push Only If Asked

If the user asked for a push, run `git push` as its own command
(`git push -u <remote> <branch>` for a branch that is not on the remote yet),
then report (see Report Format). If they asked only to tidy, report and stop:
the commits stay local until they say push.

Done when: the result line is sent. After a push that failed, the report says so.

## Report Format

Each chat line starts `**Tidy Commits: <branch>** —` and says one thing:

```markdown
**Tidy Commits: feat/export** — 7 commits became 3; same files, byte for byte; `npm run build` passed on each new commit.
**Tidy Commits: feat/export** — the 2 commits already pass, so they were marked as they are.
**Tidy Commits: feat/export** — stopped: some unpushed commits here also belong to other local branches: feat/export-old.
```

After a regroup, tell the user, in plain words:

- the commits before and after (`before`, `after`);
- that the content check passed (same files, byte for byte);
- which checks ran on which commit, or that they were skipped and why;
- any `notes`;
- how to undo: the `restore` command. The backup ref it names is kept for 30
  days, and the command refuses once commits were added on top of the new ones.

Then the result line, always last:

```
Tidy Commits: <branch> — result: <tidied | marked | nothing to tidy | stopped> · before <n> · after <n> · checks <passed | skipped | none> · restore <the restore command, or none>
```

A stop's line ends `· reason: <the stop message's first sentence>`.

## Read More

Nothing below is needed on a normal run.

- [references/settings.md](references/settings.md): when a stop names a
  `tidy.*` setting, or the user asks how to adapt the skill. The settings are
  the user's; you never set one yourself.
- [references/environment.md](references/environment.md): when a stop or a
  note mentions the clone (shallow, single-branch, partial, a submodule), the
  network, Windows, commit signing, an environment variable or a killed run.
