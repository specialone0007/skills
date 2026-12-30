# PR Critic

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset="../../.github/assets/pr-critic-narrow.svg">
    <img src="../../.github/assets/pr-critic-wide.svg" width="100%" alt="pr-critic: in the old way, your agent builds, checks its own work, says it looks good, and 8 problems get merged. With PR Critic, a fresh agent that never saw your chat checks every round. Critic 1 gives 5 out of 10, and your agent fixes 6 problems. Critic 2 gives 7 out of 10, and it fixes 2 more. Critic 3 gives 10 out of 10, and you decide.">
  </picture>
</p>

An agent that reviews its own work already believes in it. PR Critic gives the review to a fresh agent, the critic, that never saw how the change was made. Your agent fixes what the critic finds, and a new critic checks the result.

It needs Python 3.11 or newer, git, the [`gh`](https://cli.github.com) CLI signed in to GitHub, and an agent that can start a second agent. On macOS it also needs GNU grep (`brew install grep`). Commit your work first: a run does not start while a tracked file has uncommitted changes.

In Claude Code, use auto mode for a run you do not want to watch. In the default and accept-edits modes, Claude Code asks you before it writes a file under `.git`, and PR Critic keeps its files there.

## How It Works

<p align="center">
  <picture>
    <source media="(max-width: 640px)" srcset="../../.github/assets/git-and-pull-requests-narrow.svg">
    <img src="../../.github/assets/git-and-pull-requests-wide.svg" width="100%" alt="Where each skill works, from code to merge: code, commit, tidy-commits, push, pull request, pr-critic, merge.">
  </picture>
</p>

1. **You ask**, in your own words: *"run pr-critic on this PR"*. It also works on a branch that has no pull request yet: the result then stays in chat, and the checked fixes are still pushed if the branch is on GitHub.
2. **A fresh critic reads the change**, looks for what it breaks elsewhere, and scores it out of ten. It runs on your agent's own model or a stronger one, never a weaker one.
3. **Your agent fixes the problems** and commits the fixes. Nothing is pushed yet. If it thinks a finding is wrong, it gives its evidence instead, and the next critic decides. When your pull request's description claims something the code does not do, it may correct that claim and leaves the rest as it is.
4. **A new critic checks each fix** and looks for new problems. Steps 3 and 4 repeat until the score reaches 9 and what was open then had one more fix and check, until what is left needs you, or until five rounds in a row bring no better score.
5. **The checked fixes are pushed once**, so your CI runs once and not after every round.

A round takes a few minutes, more on a large change. Each round uses a full agent, so a long run uses a fair share of your plan's limits: on a change of 38 files, one critic used about 220,000 tokens. `max-rounds 2` keeps it short.

## What You Read

One comment on the pull request. It is posted when the run starts, also with `review only`, and updated as the run goes on. It says whether the change is ready, what is still open, what was fixed, and what the critic checked. Each problem says when it happens, what goes wrong and how to fix it. If `gh` is not signed in, PR Critic only reviews, and posts nothing.

| Level | What It Means | Highest Score While One Is Open |
| --- | --- | --- |
| Critical | Undoing the merge would not repair the harm, or the change does not work at all | 5 |
| Important | People cannot do something, or are not told that something is wrong | 7 |
| Minor | Anything else the change makes worse, or a missing test for a mistake that could go unnoticed | 9, or 8 with three or more |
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
- **Fix someone else's pull request**, unless you ask. It only reviews it and posts its comment there.
- **Push a secret file, or a key that is not on GitHub yet.** The comment names the file, never the value. A key that is already on GitHub is reported and taken out of the code, and you have to replace it.
- **Edit CI, lock, env or Docker files.** It leaves those problems for you and says why.

These are rules your agent follows, not a locked box around it. When a change is delicate, use `review only` or `manual`.

---

[← All skills](../../README.md#available-skills)
