# Stops

A stop means a rewrite is not safe here. The branch, the refs and the folder are
exactly as they were. Each stop names its reason in `stop`, and many say what to
do in `next`. This file gives the background for the ones that need a decision
from the user. Never work around a stop, and never set a `tidy.*` setting
yourself: quote the command to the user. Run `mark --put-back` only after the
user's yes.

## Whose Commits These Are

Commits by any other address than `user.email` or a `tidy.email` belong to
someone else and are never rewritten. Where a CI job or a container sets
`GIT_AUTHOR_EMAIL`, that address counts as the user's too.

- No address at all: the run stops, because the user's commits cannot be told
  from other people's. The stop gives the `git config user.email` command.
- Someone else's merge commit among the user's commits: the run stops, since a
  regroup would drop it.
- None of the unpushed commits is under one of the user's addresses: the run
  stops and names the `tidy.email` setting. `mark` records such commits only
  if they pass its rules, and says so in `notes`. A pile of them is the user's
  call.
- Commits under another address below the user's own: they stay as they are
  and the regroup starts above them. If they would not pass `mark`'s rules
  (junk subjects, more than 5 commits), the run stops and names `tidy.email`,
  and `mark` stops the same way. Ask the user: the commits may be theirs under
  another address, or someone else's to sort out.

## A Tag On A Commit

A tag on a commit that would be regrouped stops the run: the tag may already be
on the remote, and it would stay on the old commit. The user moves or deletes
the tag, or the commits are marked as they are. A tag that git cannot read
stops the run too, since it would hide the others.

## Commits That Were Taken Off The Remote

Commits that were on a remote branch and are gone from it now stop the run,
because someone force-pushed them away, and a push would put them back. The
stop names the branch the commits were seen on. Where something else stops the
run as well (a tag, another author's commit), the stop names both.

- `mark` refuses these commits too. Ask the user, and only if they say those
  commits may go back on the remote, run `tidy.py mark --put-back`.
- A `tidy.pointer` branch is the exception. It only tells a deploy which commit
  to build, so a commit whose only past remote home was such a branch counts as
  never pushed. A commit also seen on any other remote branch still stops the
  run, and a pattern never covers the branch being tidied or a long-lived one
  such as `main`.

## Plans The Script Sends Back

- **A file moved without changes, split over two commits.** Both sides of a
  rename go in one commit. If the two are unrelated files that only hold the
  same content, say so next to `commits`:
  `"notRenames": [["old/path", "new/path"]]`.
- **A file that became a folder, or a folder that became a file** (`config`
  became `config/a.txt`). That path and everything under it go in one commit.
- **A credit line in no message.** See [trailers.md](trailers.md).
- **A check that fails on a new commit.** Two groups depend on each other:
  merge them, or reorder so the one the other needs comes first.
