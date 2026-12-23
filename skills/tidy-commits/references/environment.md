# Where And How The Script Runs

Read the section a stop or a note points at. None of this needs an action on a
normal run.

- Requirements
- The Throwaway Checkout
- The Network
- What Counts As Pushed
- Clones That Follow Only Part Of A Remote
- Which Repo, And What State It Is In
- Git Settings
- Housekeeping

## Requirements

- Python 3.9 or newer. Run the script with whichever of `python`, `python3` or
  `py -3` the machine has.
- git 2.36 or newer. With an older git the repo's `commit-msg` hook is skipped,
  and `notes` says so.
- bash, for `--check` and `--setup`. On Windows that is Git for Windows' own
  bash, found next to `git`; a `bash` on PATH may be WSL's and is never used.
  Git Bash's tools (`ls`, `grep`, `sed`) are on PATH for the checks, also when
  the run was started from PowerShell or cmd.

## The Throwaway Checkout

Checks run in a temporary checkout in the system temp folder. It is removed
when the run ends, and a killed run's checkout is removed by the next run.

- Between two checks, everything the last one left is deleted, ignored files
  too, also inside a folder `--setup` made. What `--setup` itself made stays.
- It is emptied without following a link. A symlink or a Windows junction that
  a check left there is removed, and what it points at stays. A link that a
  check put where a tracked folder was is removed before the next commit is
  checked out, so nothing is written through it.
- A link that cannot be removed (it is in use, say) is never handed to git,
  which would delete what it points at. The checkout is then left as it is,
  and `notes` names the folder to delete.
- A check that deletes or changes the `.git` file of the checkout stops the
  run before the next commit is checked out, with nothing changed. git is
  told not to look for a repository above the checkout, so the user's own
  folder is never taken for it.
- A file that a check hard-linked in from elsewhere (a package cache) is
  removed without changing its permissions.
- A program that a check leaves running does not hold the run. On Windows, one
  that still runs inside the checkout can keep its empty folder from being
  removed; `notes` then names the folder to delete later.
- The repo's checkout hooks do not run there. The `commit-msg` hook still runs
  on every message.
- Where the shared config sets `core.worktree` and `extensions.worktreeConfig`
  is on, git would take a second checkout for the real folder. `apply --check`
  sees that, stops before it runs anything, and says to use `--no-check`.

## The Network

- `inspect` fetches the push remote, and `apply` fetches it again just before
  it rewrites. Both use the credentials the user already has for `git fetch`.
  `--no-fetch` skips the fetch on either.
- Nothing asks for a password, on the terminal or in a window. A fetch that
  needs one fails with a note, and so does one with no answer after two minutes
  (`tidy.fetchTimeout`). Over ssh that means `BatchMode=yes`; an ssh command
  the user has set is used as it is.
- If the push remote cannot be reached, the run goes on from the last fetch and
  says so in `notes`.
- In a clone that downloads files when they are needed (Git LFS, a partial
  clone), any git command can reach the remote. Every git call is told not to
  ask for a password; only the fetch has a time limit.

## What Counts As Pushed

- Everything under `refs/remotes/`, also where no remote is configured behind
  it (git-p4 and git-svn keep what they sent there).
- In a shallow clone, the commits its history is cut off at.
- The script's own fetch never prunes, whatever `fetch.prune` says: the record
  of a branch that was deleted on the remote is what says its commits were
  pushed. A branch that an earlier fetch of the user's own pruned, or a push
  made by URL with no remote set up, leaves no such record.

## Clones That Follow Only Part Of A Remote

A clone made with `git clone --single-branch`, a shallow CI checkout, a remote
added without a fetch setting, or a remote that was never fetched has no record
of what was pushed on the other branches.

- There `inspect` and `apply` fetch every branch of that remote for the run,
  into `refs/remotes/<remote>/`, and say so in `notes`. The clone's settings
  stay as they are, and no tags are fetched.
- This covers every remote of the clone, not only the one a push goes to. In a
  large repo that fetch can be big.
- If such a remote cannot be reached, or with `--no-fetch`, the run stops.

## Which Repo, And What State It Is In

- The repo is the one the folder (or `--repo`) belongs to. `GIT_DIR` and
  `GIT_WORK_TREE` in the environment are not followed, so the script is safe to
  start from a git alias or a hook. If `GIT_DIR` names a different repo, the
  run stops and says so. It also stops while `GIT_OBJECT_DIRECTORY` is set,
  since the new commits would be stored outside the repo.
- The run stops while a merge, rebase, cherry-pick, revert or bisect is in
  progress, also one of several commits that is stopped between two of them.
- In a submodule, a commit that the project above it records, in its last
  commit or in its index, is not regrouped. The run stops, because that project
  would point at a commit that is on no branch.

## Git Settings

- The new commits are built in an index file of the script's own inside
  `.git`, never a split index, so `core.splitIndex` and its expiry setting do
  not reach the user's index.
- When the branch moves, the working folder is not read again, so the user's
  clean filters (Git LFS and the like) do not run over it.
- What the script reads from git is not changed by the user's display
  settings: `log.showSignature`, `GIT_DIFF_OPTS` and an external diff program
  are left out of its own git calls.
- With `commit.gpgsign` on, the new commits are signed, and the signing program
  may ask for its passphrase as it does on `git commit`.
- Commit messages are read and written as UTF-8, whatever `i18n.commitEncoding`
  says. An old message that is not UTF-8 and names no encoding is read as
  Latin-1, with a note. A changed file whose name is not valid UTF-8 stops the
  run, since a plan could not name it.
- The plan is a UTF-8 file, with or without a byte order mark.

## Housekeeping

Any subcommand finishes or cleans up a run whose process is gone, before it
does its own work. `tidy.py cleanup` does only that. If a run stops because
another one started at the same moment, run it again.

Every subcommand removes old helper refs: backup refs after 30 days, and
markers of branches that no longer exist. After a killed run, what its state
file names is checked against the repo first: a folder is removed only if it is
a throwaway checkout of the script's own, a backup ref only if it is that
run's, and the marker is written only where that run's backup ref shows the
branch was really rebuilt.
