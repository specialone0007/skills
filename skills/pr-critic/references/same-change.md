# The Same Change As Another PR

`same as <n>` reuses PR `<n>`'s result instead of starting a critic, and only when all three of these hold; the comparison never trusts two changes that merely look alike. When one does not, say in chat which one, then run as if the word were not there.

The facts are the ones step 1 collects: `references/starting-a-run.md` § Check The Ground. The commands that create and edit the comment, and the form of its link, are in `references/critic-round.md`, § 3 and § 5, and the CI read is in `references/ending.md` § 8.

1. PR `<n>`'s last run passed: its PR Critic comment, the one whose `user.login` is yours and whose body holds `<!-- pr-critic:start -->` (`gh api --paginate repos/<repo>/issues/<n>/comments`), has a title starting `## PR Critic - Passed`, or `## PR Critic · Passed` or `## ✅ PR Critic` from an older version, and a result line whose score is at or above this run's passing score: the one typed with `gate`, or 9. A score that passed PR `<n>`'s own lower gate fails this check, and the chat names both numbers.
2. That run checked PR `<n>`'s final commit: `head` in its result line is `gh pr view <n> --json headRefOid --jq .headRefOid`, merged or not.
3. The change is the same. Fetch PR `<n>`'s head with `git fetch <base remote> pull/<n>/head`, the remote step 1 names. Its base is `git merge-base <x> <its head>`, where `<x>` is the first parent of its merge commit (`gh pr view <n> --json mergeCommit`) once it is merged, and the tip of its base branch, fetched as step 1 fetches this run's, before. Then compare the two PRs in two steps, writing each output to a file in the run folder and comparing with `cmp`:
   - The changed lines must match exactly: `git diff --binary -U0 <base> <head> | sed -E '/^index /d; s/^@@ .*/@@/'` for both PRs, identical. This also means the same files changed, and `--binary` compares what is in an image or a library too.
   - The surroundings must match file by file: for each path in `git diff --name-only <base> <head>`, `git diff --binary <base> <head> -- <path> | sed -E '/^index /d; s/^@@ -[0-9]+(,[0-9]+)? \+[0-9]+(,[0-9]+)? @@/@@/'` for both PRs, identical. A file where these differ still passes when it is Markdown or plain text (`.md`, `.txt`), or a JSON file under a test, eval or fixture folder (a path segment `test`, `tests`, `evals` or `fixtures`), since a neighbouring line there changes no behaviour; the comment names each such file. Any other file whose surroundings differ fails the check: code, scripts, and config, `package.json`, `tsconfig.json` and other JSON outside those folders included, since the same lines can behave differently there.

Then nothing is fixed, committed or pushed, and no stub is posted: wait for this PR's checks as step 8 does; write `same.json`, run the script's `same`, as `references/scripts.md` gives them, mask-grep `block-last.md`, and post it, or edit your comment already on this PR. Write `params-r1.md` too, with `mode: same as <n>`, the `PR number`, `head branch` and `base branch`, and under a `## The PR so far` heading the `block comment id`, one `- <field>: <value>` line each, so a later run on this branch finds the comment. The chat report is the three lines below. The script refuses `same` when this PR's own run holds a secret file or a skipped Critical that still counts: say so, and run as if the word were not there.

A `same as <n>` run reports in three lines, the end-of-run report cut down to what a reuse has:

```markdown
**PR Critic: PR 31** — Score 10/10 from PR 30, ready to merge. Same change as PR 30, compared line by line; no critic ran.

- Comment: <comment link>

**Next:** merge after a human review.
```

When CI failed on this PR, the verdict reads `not ready: CI failed` and the Next line is `the PR author looks at the failed check. PR Critic reports CI and never fixes it.` When a check still runs or never started, and none failed, the verdict reads `ready to merge once CI passes` and the Next line says what the comment's Next Step says.
