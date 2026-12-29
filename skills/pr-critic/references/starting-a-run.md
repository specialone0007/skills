# Starting A Run: Step 1

## Reading The Command

**Read the words the way people type them.** A space, `=` or `:` may stand before the value, dashes may come first, and a word may be singular, plural or plain English: `max-rounds 3`, `rounds=3`, `round 3`, `at most 3 rounds`, `--gate 10`, `gate:10`, `model opus` and `fix minor` (which is `all`) all count.

A word that would limit the run — its rounds, its score, what it fixes, which PR or branch — and that you cannot read with certainty, such as `max-rounds few` or `gate high`, or a number out of range, such as `gate 1`, is asked about before anything starts, in one short question. Never start without a limit the person tried to set. Any other word shaped like an option that the table in SKILL.md § Inputs does not know is ignored: the comment's settings name it, and the round 1 started chat line ends `Ignored words: <words>.`

Ask nothing else before round 1, with two exceptions, both at step 3, where the critic is started: when you cannot name the model this session runs on, ask which it is; and when the host has no way to start a fresh critic, hand the prompt file to the user to run in a second session.

`on <model>` below your own is not honoured, and does not stop the run. Every round goes on your own model instead, and the comment's settings and the chat both say `on <model>` was not honoured and why, naming both models. A round that comes *back* on a model below your own is the other case, and that one is void — see SKILL.md § Rules That Never Bend.

## Check The Ground

On a PR, look at it first, before anything is checked out, written or posted: `gh pr view <n> --json number,state,mergeable,author,headRefName,headRefOid,baseRefName,body` and `gh pr checks <n>`, `<n>` left out for the branch's own PR.

- Merged or closed: stop with the chat line `references/chat-lines.md` gives. There is nothing left to review. One exception: with no `pr <n>` typed and `git rev-parse HEAD` not its `headRefOid`, the branch is in use again since that PR, so go on as a branch with no PR.
- `mergeable` is `CONFLICTING`: set `conflict`, say so in chat, and go on. `UNKNOWN` means GitHub is still working it out: ask once more after a few seconds, then go on without it.
- A check already failed: name it under `ci_failed`, say so in chat, and go on. The run never fixes CI.
- The author is not the account you post as: the run is `review only`, and the chat says so. It fixes someone else's PR only when a `fix <level>` other than `none`, or `manual`, was typed.

The PR's branch is checked out and the tree is clean: `git status --porcelain --untracked-files=no` prints nothing. Run `git fetch` and `git merge --ff-only @{push}`; a diverged head stops the run, and a branch with no upstream yet skips the merge. The remote is the one `@{push}` names, `git rev-parse --abbrev-ref @{push}` (`origin/<branch>`), and step 8 pushes to it. On a PR, when `@{push}` does not resolve or names another branch, use the PR's own in its place, here and in step 8: its `headRefName`, on the remote whose address is the PR's head repository, or that repository's URL (`gh pr view <n> --json headRepository,headRepositoryOwner`) when no remote has it: `git fetch <it> <branch>`, then `git merge --ff-only FETCH_HEAD`.

Collect the facts of the run:

- the login you post as: `gh api user --jq .login`
- the PR number: the one the look above answered
- the head branch: the one checked out here, `git branch --show-current`. For a fork's PR, `gh pr checkout` can give it another name than the PR's `headRefName`; the push still goes to `headRefName`
- the repository: `gh repo view --json nameWithOwner --jq .nameWithOwner`
- the base branch: the PR's `baseRefName`; with no PR, the branch `against <branch>` names, or else the remote's default branch, `gh repo view --json defaultBranchRef --jq .defaultBranchRef.name`, which prints the bare name (`main`, not `origin/main`), or where `gh` cannot be used `git symbolic-ref --short refs/remotes/origin/HEAD` with its `origin/` prefix removed, or `main` when there is no remote
- the base tip: `git fetch <base remote> <base>`, then `git rev-parse FETCH_HEAD`, only once the base branch name has passed the check below. `<base remote>` is the remote whose address is the repository above, or `https://github.com/<repository>.git` when every remote is another GitHub repository, as in a fork's clone, whose own base branch is often old; otherwise `origin`. With no remote at all, the tip is the local base branch
- the PR head, in full: the PR's `headRefOid`; with no PR `git rev-parse @{push}`, or `none` on a branch with no upstream
- the PR's description, saved as `body.txt` in the run folder

Check each branch name the moment it is known, before any command carries it: the head branch, the base branch as `gh` prints it, and `against <branch>` as typed. A name with any character outside `A-Z a-z 0-9 . _ / -` stops the run there, before anything is written, posted or pushed, with the chat line `references/chat-lines.md` gives: the name goes into commands and an issue title, and Git allows `;`, `$` and backquotes in it.

`begin.json` also says how the critic starts, as `via`, and whether `on <model>` was honoured, as `asked`. When no subagent tool can start the critic, or `on <model>` was typed, read `references/critic-round.md` § 3 and `references/hosts.md` before you write it.

Write the facts to `begin.json` and run `prepare.py begin`, both as `references/scripts.md` gives them. It finds the merge base, and puts away the files of another branch or an older run, so an old comment is never posted over a live one. Its `run` says what this run is:

- `first`: a new comment, unless it names a comment id, whose comment is then edited in place.
- `again`: the comment is edited in place, the problem numbers continue, and the rounds start at 1.
- `ask`: read the comment it names (`gh api repos/<repo>/issues/comments/<id> --jq .body`), then run `begin` again with `comment_live`.
- `waiting`: a `manual` run is waiting for an answer. Continue that run, as `references/manual.md` § Picking Up Again says.

With no PR, when `issue` was typed or `begin` answers `place` `issue`, find, retitle or open the branch's issue now: `references/before-a-pr.md`. Otherwise the run uses no issue.

## Report Mode

`report` mode is steps 1 to 5 with nothing fixed, committed or pushed, then step 8 without its push: one `gh pr checks <n>`, without waiting, when a PR exists, and the script's `end` with `"pushed": false`. `begin.json` gets `"mode": "review only"`. It covers `review only`, `fix none`, someone else's PR (step 1), and a session where `gh` cannot be used (below), whose `place` is `file`. When a `manual` run still waits on this branch, with `state: waiting` in the run folder's `wait.md`, first do what `references/manual.md` § Picking Up Again says about `review only`.

A token session where `gh api user` fails, or no `gh` at all: `report` mode — no stub, no CI row, no issue, the branch's full commit messages in place of the PR body, locations as plain code spans — with `place` set to `file` and `<git-dir>/pr-critic/block-last.md` handed to the user to post, and the chat saying `gh` could not be used.
