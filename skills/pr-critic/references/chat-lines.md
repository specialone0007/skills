# Chat Lines

SKILL.md § Report Format says how every line starts, and when to say one.

## The Lines

```markdown
**PR Critic: PR 8** — round 1 started: the critic is reading 1d44d5b, usually a few minutes. Comment: <comment link>
**PR Critic: PR 8** — CI already failed before this review (`build`), and the PR conflicts with `main`. I review it anyway.
**PR Critic: PR 8** — this PR is someone else's, so I only review it. Type `fix all` to have the problems fixed too.
**PR Critic: PR 8** — round 1 done, score 6/10, needs 9. Round 2 started: the agent is fixing `#1`, `#2` and `#3`.
**PR Critic: PR 8** — round 1 done, score 9/10, which passes. Round 2 started: the agent is still fixing `#1`, and a fresh critic checks it.
**PR Critic: PR 8** — fixed `#1`, `#2` and `#3` in 3f0a8b1, `npm test` passed. A fresh critic is checking 3f0a8b1.
**PR Critic: PR 8** — fixed `#1` and `#2` in 3f0a8b1, `npm test` passed; corrected the PR description's claim for `#3`, old body saved as pr-body-r2.md. A fresh critic is checking 3f0a8b1.
**PR Critic: PR 8** — fixed `#1` in 3f0a8b1, `npm test` passed; disputed `#3`, citing `tests/upload.test.ts:41`. A fresh critic is checking 3f0a8b1.
**PR Critic: PR 8** — disputed `#3`, citing `tests/upload.test.ts:41`; nothing to commit. A fresh critic is reading the dispute on 3f0a8b1.
**PR Critic: PR 8** — round 2 came back from sonnet, below opus, the model I am on, so I threw it away and am running round 2 again.
**PR Critic: PR 8** — the leak check held back 2 values of round 2's findings, so the comment does not show them. They are in findings-r2.json on this machine, and the run goes on.
**PR Critic: PR 8** — `db/seed.sql` accepted as you said, on 3f0a8b1: the score went from 7/10 to 10/10, so the PR passes. Comment: <comment link>
**PR Critic: PR 8** — `on sonnet` was not honoured: sonnet is below opus, the model I am on, and the critic is never weaker than the agent. Every round runs on opus.
```

These can show in any mode:

```markdown
**PR Critic: feat/upload-retry** — the branch has no upstream, so the checked fix commits stay here: `git push -u origin feat/upload-retry` pushes them.
**PR Critic: feat/upload;retry** — the branch name has a character I will not put in a command, so I stopped before writing or posting anything. Rename the branch to letters, digits, `.`, `_`, `/` and `-`, then run PR Critic again.
**PR Critic: staging** — the branch is the base itself, so there is nothing to review. Check out the branch with the change, or type `against <branch>`.
**PR Critic: PR 8** — the PR is already <merged | closed>, so there is nothing left to review.
**PR Critic: PR 8** — the PR changed during the run (merged, closed, or a commit I did not push), so I pushed nothing and the run ended. Commits that exist only here: <shas>. Push them yourself, or drop them.
**PR Critic: PR 8** — round 2 came back from sonnet twice, below opus, the model I am on, and no CLI critic is installed, so I wrote its prompt to <path>. Run it in a second session in this repository, on opus or a stronger model of the same vendor, and tell me here when it is done. The PR comment shows round 1 until then.
**PR Critic: PR 8** — this host has no way to start a fresh critic, so I wrote its prompt to <path>. Run it in a second session in this repository, on <model> or a stronger model of the same vendor, and tell me here when it is done. The PR comment, when there is one, keeps its stub until then.
```

## The Report

The report, when the run ends. Verdict first, one fact per line, no zero counts:

```markdown
**PR Critic: <scope>** — Score <n>/10, <ready to merge | ready to merge once CI passes | not ready: <needs <g> | CI failed | tests failed | it conflicts with <base> | a Critical was skipped | <n> files were not read | the checked commits are not pushed | the PR changed> | do not merge: <path> is committed>. Run <j>, <automatic | manual | review only>, <n> rounds, <how it ended>.

- Reviewed commit <sha>, <pushed once | nothing pushed>. CI: <state>. Tests: <command> <passed | failed | not run>.
- Fixed this run: <numbers>, <all confirmed by the critic | which ones were not, their commits never pushed>. Skipped: <numbers with reasons>, left out when nothing was skipped.
- Not read: <files>, <why>. Look at them yourself and tell me if they are fine, or run PR Critic again. Left out when everything was read or accepted.
- Still open: <`#<n>` <Severity>, `<path:line>` — <phrase>. <its note or Optional.>>, one line each
- Notes, not in the score and not fixed: `<path:line>` — <phrase>, one line each
- Critic: <model>, <named by the critic itself | a flag on the command I ran | inherited from me by construction>, ran as <a subagent told to only read | a sandboxed `codex exec`, `claude -p` or `gemini`>. Read <all <n> | <k> of <n>> reviewable files, <m> added lines; accepted by you without a critic: <files>.
- Comment: <comment link, or with no PR the path of `block-last.md`>

**Next:** <merge after a human review | the one line the user must do>, or `pr-critic again` (`pr-critic again manual` after a manual run) to fix <numbers>, with `fix all` added on someone else's PR.
```

The verdict and the Next line say what the `title` that `end` printed says: a title that starts `Not Ready to Merge` is never `ready to merge` here, whatever the score. When a check still runs or never started, a title that starts `Passed` is `ready to merge once CI passes`, and the Next line says what the comment's Next Step says. `<how it ended>` is the `ending` the script printed; `<n> rounds` counts the rounds run, written `1 round` for one. `CI: <state>` is `passed`, `failed`, `<n> still running`, `no checks ran` or `not run`. Numbers in the report are code spans joined with `and`, as in the chat lines. The `Still open` line is left out when nothing is open, and the `Notes` lines when there are none; the `accepted by you` clause is dropped when nothing was; with one number, `all confirmed by the critic` reads `confirmed by the critic`. `<comment link>` is the form step 3 gives. When nothing is left for the agent, the Next line is the author's step: ``the PR author edits `<path>` for `#1`, then runs `pr-critic again` ``, ending `` then runs `pr-critic again manual` `` after a `manual` run.

With no PR and no `issue`, nothing is on GitHub: the report lists every open problem with its When and Fix in one line each, and its Comment line names the file `<git-dir>/pr-critic/block-last.md`.
