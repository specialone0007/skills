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

Run it from the repo folder, or pass `--repo <path>`:
`python <this skill's folder>/scripts/tidy.py <subcommand>`, with whichever of
`python`, `python3` or `py -3` the machine has. It prints one JSON object
(`--format text` prints the same as plain lines). Exit 0 means done, 3 means
stopped with a reason in `stop`, 1 means an error. Options go before or after the
subcommand, and `--help` prints the usage.

## Steps

1. **Inspect.** `tidy.py inspect` fetches the push remote, then reports what the
   next push would publish. A slow remote can take a few minutes, so run it in
   the foreground with a timeout of 5 minutes or more.

   - `commits`: the unpushed commits, oldest first, with their bodies.
   - `files`: the changed files and their numbered hunks. `diff`: the path of
     the full diff.
   - `kind`: `own` or `guest` (see Settings). `style`: the rules new subjects
     follow, and `houseStyle`: recent subjects to copy (see Messages).
   - `signoffs`, `coauthors`, `signoffsToPlace`: credit lines the original
     commits carry (see Messages).
   - `untracked`, `uncommitted`: files with work that is in no commit.
   - `markable`: whether the commits can be recorded as they are.
   - `plan`: where to write the plan.

   What the result asks of you:

   - `nothing`: no unpushed commits, or only a merge commit, so there is
     nothing to tidy.
   - `stop`: a rewrite is not safe. Do what the stop says (`next`, where it has
     one): run `mark` if the commits already pass, otherwise ask the user,
     quoting the reason. Never work around a stop. Where it names a `tidy.*`
     setting or `--put-back`, quote the command to the user and never run it
     yourself. [references/stops.md](references/stops.md) explains each stop.
   - `untracked` is not empty: each file must be committed first (then inspect
     again), or named in your report with why it is not part of the change.
   - `uncommitted` is not empty: these edits never block a run and are left
     exactly as they are, since the script touches neither the folder nor the
     index. If they belong to the change, commit them first, then inspect
     again. Otherwise they are often another agent's work in progress: leave
     them alone and name them in your report.
2. **Read the diff**, then decide.
   - The commits are already logical and `markable` is true: `tidy.py mark`,
     then go to step 4. `mark` refuses more than 5 commits, and any commit that
     fails the subject rules, whoever its author, so a pile is never pushed as
     it is. It records the tip in `refs/tidied/<branch>`, which a push hook or
     CI can read, and changes nothing else.
   - Otherwise write `plan.json` at the `plan` path (it is inside `.git`, so it
     can never be committed by accident).
   - Commits with a `PR Critic round <k>:` line in the body come from the
     pr-critic skill and follow a rule of their own: read
     [references/pr-critic.md](references/pr-critic.md) before you decide.
3. **Apply.** `tidy.py apply <plan.json> --check "<cmd>" [--setup "<cmd>"]`, in
   the foreground with your shell tool's longest timeout.
   - `--check` is the repo's own build or typecheck command (package.json
     scripts, Makefile, CI config, contributor docs), written in bash. It runs on
     every new commit in a throwaway checkout. Pick one where (commits + 1) runs
     fit in about 8 minutes; CI runs the full suite.
   - `--setup` is what a fresh checkout needs first, for example `npm ci`. It
     runs once. Each check starts clean, and only what `--setup` made carries
     over, so put the install in `--setup` and the build in `--check`.
   - If the checks cannot run in a fresh checkout at all, use `--no-check` and
     say so in your report.
   - `apply` fetches once more before it rewrites and looks again after the
     checks have run: a push or a tag made meanwhile stops the run with nothing
     changed.
   - A `stop` leaves the branch exactly as it was. Fix the plan and apply once
     more; after a second stop, report to the user.
4. **Report, and push only if asked.** If the user asked for a push, run
   `git push` as its own command, then report (see Report format). If they
   asked only to tidy, report and stop: the commits stay local until they say
   push.

With no network, add `--no-fetch` to `inspect` and `apply`, and say in your
report that the remote was not fetched.

## plan.json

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
  credit line out. Use it only when the user says so (see Messages).

## Grouping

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

### A long pile (dozens of commits)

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

## Messages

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

- `Signed-off-by` lines are added to every new commit for you, at the end of
  the message. Where only some of the original commits carried one, `notes`
  says so.
- A `Co-authored-by` line that every original commit carries (`onEvery` in
  `coauthors`) is added to every new commit for you.
- A `Co-authored-by` line on only some of them is yours to place: write it in
  the message of the new commit that holds that person's work. `apply` stops
  if a line is in no message. Leave one out only when the user says so, by
  naming it in `dropTrailers`.
- Other trailers (`Reviewed-by`, `Co-developed-by`, `Change-Id`) are not
  carried for you: keep them in the messages you write.

Read [references/trailers.md](references/trailers.md) when `apply` stops on a
credit line or `inspect` reports `signoffsToPlace`.

## Never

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

## If a run was killed

Any subcommand finishes or cleans up a run whose process is gone. `tidy.py
cleanup` does only that. If a run stops because another one started at the same
moment, run it again.

## Report format

Each chat line starts `**Tidy Commits: <branch>** —` and says one thing:

```markdown
**Tidy Commits: feat/export** — 7 unpushed commits; regrouping them into 3.
**Tidy Commits: feat/export** — 7 commits became 3; same files, byte for byte; `npm run build` passed on each new commit.
**Tidy Commits: feat/export** — the 2 commits already pass, so they were marked as they are.
**Tidy Commits: feat/export** — stopped: some unpushed commits here also belong to other local branches: feat/export-old.
```

After a regroup, tell the user, in plain words:

- the commits before and after (`before`, `after`);
- that the content check passed (same files, byte for byte);
- which checks ran on which commit, or that they were skipped and why;
- any `notes`;
- how to undo: the `restore` command. The backup ref it names is kept for 30 days.

Then the result line, always last:

```
Tidy Commits: <branch> — result: <tidied | marked | nothing to tidy | stopped> · before <n> · after <n> · checks <passed | skipped | none> · restore <the restore command, or none>
```

A stop's line ends `· reason: <the stop message's first sentence>`.

## Settings

All optional, and all the user's: you never set them yourself. When a stop names
one, quote the command to the user.

```bash
git config --global --add tidy.owner <owner>    # repos under this owner are "own": subjects must be type(scope): subject
git config --global --add tidy.email <address>  # another author address that counts as the user's
git config tidy.guest true                      # this repo follows its own house style; the shape of subjects is not checked
git config --global tidy.log <path>             # one run log for every repo
git config --add tidy.pointer <branch or glob>  # a deploy pointer moved by force pushes, e.g. build/loadtest
git config --global tidy.fetchTimeout <seconds> # how long one call to the remote may take (default 120)
```

An own repo gets the `strict` style. Every other repo is a guest repo, and with
no setting at all every repo is one: the script reads its style from the
history, `conventional` when nearly all recent subjects on the default branch
are `type(scope): subject`, and `house` otherwise.

## Where it runs

- Needs Python 3.9 or newer, git 2.36 or newer, and bash for the checks. On
  Windows the checks run in Git for Windows' own bash, found next to `git`.
- Plans, the run state and the default log live under `.git/`, so a throwaway
  cloud session loses them with the session; the chat keeps the report.
- Read [references/environment.md](references/environment.md) when a stop or a
  note mentions the clone (shallow, single-branch, partial, a submodule), the
  network, Windows, commit signing or an environment variable.
