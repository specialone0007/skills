# Ending A Run: Steps 7 And 8

## 7. End, Or Go On To The Fix

The script decides this in `round`, before anything is posted, so the comment never says "fixing" on a run that is over. What it decides, first match first:

- A secret file is in the diff or in a commit that is not pushed yet, or a key is in such a commit: the loop ends, in both modes, with nothing fixed and a score below the gate: `stopped: nothing is pushed while a secret file is in the PR`, or the key's own ending in SKILL.md § Rules That Never Bend.
- The score reaches the gate: `passed`, once nothing in scope is open. While something is, a Minor included, one more fix step and one more critic come first: step 6, then step 3. When that round reaches the gate too, the run ends `passed`, whatever new it found, since a fresh critic nearly always finds something small; what is open stays listed. Only a problem whose fix failed keeps it going, for the three tries every problem gets. A round cap that is reached, or five rounds without a better score, ends it `passed` with no such extra round.
- Nothing in scope is open: the loop ends at its score. `finished: a skipped Critical needs a person's approval`; `finished: every open problem is left for the author`, once three fixes failed or the fix needs a file the agent may not edit; `finished: nothing left to fix at this fix level`; or `finished: nothing open, a reviewable file not read`, which `references/unread-files.md` can still turn into a pass.
- A round cap typed with `max-rounds <n>` is reached: `finished at the round limit`. With none typed there is no cap: nothing stops the loop at a round number.
- The last five rounds of this run brought no score above the best score before them: the loop ends with no further fix, `stopped: five rounds without a better score`. So it can fire after round 6 at the earliest, and only a new run, `again`, goes on. When a typed cap is reached at the same round, the round limit is the ending.
- Otherwise something in scope is open: step 6, then step 3.

A stuck problem, a fix the agent cannot make, two fixes that keep undoing each other, a fix that is only ever partial, or a dispute the critic keeps rejecting cannot keep an uncapped run going, since three failed tries take a problem out of scope. Fixes that keep turning up new problems are caught by the five-round ending.

In automatic mode only three things end a run before its work is done: a secret file or a key that a push would publish, five rounds without a better score, and a push GitHub refuses at step 8. A critic on a weaker model and a value the leak check held back are warnings, never endings.

In `manual` mode the person is the loop control: any open problem an answer could pick, a Minor included, keeps the run waiting, at the gate too, and only a secret file or key that a push would publish, an answer, or nothing left open ends it.

## 8. Push Once, Then Report

A run that only reports pushes nothing: `references/starting-a-run.md` § Report Mode. `references/starting-a-run.md` § Check The Ground says which remote and branch the push goes to, and with no PR `references/before-a-pr.md` says when there is one. The commands that edit or create the comment are in `references/critic-round.md`, § 5 and § 3.

On a PR, first read `gh pr view <n> --json state,headRefOid,mergeable` once more, and give `end.json` `conflict` when it still cannot be merged. When the PR is not open, or its head is not `pr head`, push nothing and end the run as for a refused push below. Then run `git push <remote> <last checked sha>:<branch>` once, the sha in full, at the end, to the remote step 1 found, below the gate too, so the cited shas and the comment's line links exist on the PR. When the last checked sha is `pr head` already, there is nothing to push: `"pushed": false`, and the CI read below still runs. Only commits a critic checked reach the PR: a fix no critic checked stays on your machine, and the chat names it. A push GitHub refuses because the branch moved ends the run with nothing pushed: `"ending": "changed"` in `end.json`, and a chat line naming the commits that exist only here (`references/chat-lines.md`). A push that fails for another reason, such as the network or a protected branch, is tried once more. When it fails again, `end.json` has `"pushed": false`, `"ci": null` and the command as `push_command`: the comment then says the checked commits still have to be pushed, and the chat says why the push failed.

Then, when a PR exists, wait for its checks, at most 30 minutes; with no PR there is no CI read. The list `gh` saves here has the state of each check between two tabs, and the wait goes on while one is `pending`, also after another failed:

```sh
i=0; while gh pr checks <n> > "<git-dir>/pr-critic/checks.txt" 2>&1; grep -q "$(printf '\tpending\t')" "<git-dir>/pr-critic/checks.txt" && [ $i -lt 60 ]; do i=$((i+1)); sleep 30; done; cat "<git-dir>/pr-critic/checks.txt"
```

Run it in the background where your shell tool stops a long command, and go on when it ends. Right after a push it can answer that no checks are reported, since GitHub has not started them yet: wait a minute and run it once more before writing that none ran. A check that still runs after the wait, such as one a person has to approve, is counted under `running` and named in `why`, and the run ends all the same. Write `end.json`, run the script's `end`, mask-grep `block-last.md` and post it as the end-of-run edit. A red check is reported, never fixed here. Then write the chat report: see `references/chat-lines.md`.
