# Manual Mode: What The Chat Shows

## The Card

While a `manual` run waits, the chat shows this card instead of the report. Then the watcher, a background read of the PR comment (`references/watcher.md`), starts where the host can run one; otherwise the turn ends, and a tick on the comment is read when you next write here. Below the passing score:

```markdown
**PR Critic: PR 8** — round 1, score 6/10, needs 9. Open: 2 Important (`#1`, `#2`), 1 Minor (`#3`).
**Waiting for you**, here or on the PR comment: <comment link>

- `go` — fix `#1`, `#2` and `#3` (the ones ticked), then round 2 checks the fixes
- `fix 1 2 3` — fix only those
- `skip 1: <reason>` — leave one as it is for good; a Critical needs a proof I can check, or `I accept the risk`, and then a person has to approve the PR
- `stop` — end the run; <nothing is pushed yet | only the fixes the critic has checked are pushed>
```

At the passing score the first option is `finish` — `end the run here and push the <n> checked commit(s)`, then `fix <numbers>` and `skip`. With a Critical open the first line reads `**PR Critic: PR 8** — round 1, score 4/10, a Critical problem is open. Open: ...`. The `fix` line lists every problem the agent can fix (`fix 2 3`), the script's `can_fix`; the `skip` line shows the lowest open number. An open problem left for the author reads `` 1 Critical (`#1`, left for the PR author) ``; a skipped one goes on its own `` Skipped: 1 Minor (`#3`) `` part after Open, and an unread file nobody accepted on a `` Not read: `db/seed.sql` `` part after that. With nothing the agent can fix, the `go` and `fix` lines are dropped.

## The Lines

The other manual lines, each followed by the card where an answer is still possible; the Go on line is said right after the comment shows the fixing state, before the fix. `references/chat-lines.md` has the ones that can show in any mode:

```markdown
**PR Critic: PR 8** — Go on ticked on the PR comment: fixing `#1` and `#2`. Round 2 checks the fixes.
**PR Critic: PR 8** — 👎 on the PR comment: stopping after round 2. Pushing the checked fixes and reading CI.
**PR Critic: PR 8** — Stop here ticked on the PR comment: stopping after round 2. Pushing the checked fixes and reading CI.
**PR Critic: PR 8** — "ok" is not an answer I can act on. The card again:
**PR Critic: PR 8** — an edit on the comment outside the boxes was put back (<what changed>), and the boxes with it. Only the boxes count there; tick them again, or answer here.
**PR Critic: PR 8** — the comment was edited outside the boxes a second time, so the boxes are gone for the rest of this run. Answer here: `go`, `fix 1 2`, `skip 3: <reason>` or `stop`; a 👎 on the comment still stops.
**PR Critic: PR 8** — still waiting after 12 hours; nothing changed on the PR. Answer here, or tick on the PR comment and then send any message here.
**PR Critic: PR 8** — the comment was hidden on GitHub, so ticks there are no longer read. Answer here: `go`, `fix 1 2`, `skip 3: <reason>` or `stop`.
**PR Critic: PR 8** — the comment was deleted on GitHub. Answer here: `go`, `fix 1 2`, `skip 3: <reason>` or `stop`. `pr-critic again manual` posts a new comment later.
**PR Critic: PR 8** — GitHub could not be read for 10 minutes, so I stopped watching the comment. Answer here: `go`, `fix 1 2`, `skip 3: <reason>` or `stop`.
```

The Stop here line reads the same with `Finish ticked on the PR comment` when Finish was ticked.
