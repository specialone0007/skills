# PR Critic

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset="../../.github/assets/pr-critic-narrow.svg">
    <img src="../../.github/assets/pr-critic-wide.svg" width="100%" alt="pr-critic: every critic is a fresh agent that never saw the work. Critic 1 reviews the pull request and scores it 5 out of 10. Your agent fixes the 6 problems, and critic 2 checks the fixes: 7 out of 10. Your agent fixes 2 more, and critic 3 gives 9 out of 10, which is good enough. You get one comment on the pull request and decide whether to merge.">
  </picture>
</p>

An agent that reviews its own work already believes in it. PR Critic gives the review to a fresh agent, the critic, that never saw how the change was made. Your agent fixes what the critic finds, and a new critic checks the result.

It needs Python 3.11 or newer, git, the [`gh`](https://cli.github.com) CLI signed in to GitHub, and an agent that can start a second agent. On macOS it also needs GNU grep (`brew install grep`).

## How It Works

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset="../../.github/assets/git-and-pull-requests-narrow.svg">
    <img src="../../.github/assets/git-and-pull-requests-wide.svg" width="100%" alt="Where each skill works, from code to merge: code, commit, tidy-commits, push, pull request, pr-critic, merge.">
  </picture>
</p>

1. **You ask**, in your own words: *"run pr-critic on this PR"*. It also works on a branch that has no pull request yet; then the result stays in chat.
2. **A fresh critic reads the change**, looks for what it breaks elsewhere, and scores it out of ten. It runs on your agent's own model or a stronger one, never a weaker one.
3. **Your agent fixes the problems** and commits the fixes. Nothing is pushed yet.
4. **A new critic checks each fix** and looks for new problems. Steps 3 and 4 repeat until the score reaches 9 and what was open then had one more fix and check, until what is left needs you, or until five rounds in a row bring no better score.
5. **The checked fixes are pushed once**, so your CI runs once and not after every round.

A round takes a few minutes, more on a large change. Each round uses a full agent, so a long run uses a fair share of your plan's limits. `max-rounds 2` keeps it short.

## What You Read

One comment on the pull request, updated as the run goes on. It says whether the change is ready, what is still open, what was fixed, and what the critic checked. Each problem says when it happens, what goes wrong and how to fix it.

| Level | What It Means | Highest Score While One Is Open |
| --- | --- | --- |
| Critical | Do not merge | 5 |
| Important | Fix it before the merge | 7 |
| Minor | Real, but small | 9, or 8 with three or more |
| Note | Good to know, and not fixed | 10 |

## What You Can Type

Add any of these after `pr-critic`:

- `review only`: one review and no fixes.
- `manual`: after each round you choose what gets fixed, in chat or with the tick boxes in the comment.
- `gate 10`: go on until this score. Without it, 9 is enough.
- `fix important`: leave the Minor problems open.
- `max-rounds 2`: stop after two reviews.
- `again`: a new run on the same pull request, with the same problem numbers.

The skill's [`SKILL.md`](../../skills/pr-critic/SKILL.md) lists the rest.

## What It Never Does

- **Approve, merge or label.** The score is advice, and a person decides.
- **Mark its own fix as done.** Only a critic does that, after it has looked at the new code.
- **Push a fix that no critic checked**, or force-push.
- **Fix someone else's pull request**, unless you ask. It only reviews it.
- **Push while a secret file or a key is in the change.** The comment names the file, never the value.
- **Edit CI, lock, env or Docker files.** It leaves those problems for you and says why.

---

[← All skills](../../README.md#available-skills)
