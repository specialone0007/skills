# The Scripts, And The Input Of Each Action

`scripts/comment.py` writes every version of the comment, from the first minute to the end. You never write or edit the comment's text yourself: you run the script, check the file it wrote with the mask grep, and post that file. It keeps the run's memory in `state.json`, in the run folder, so a wrong step is refused rather than shown on the PR.

The comment is written for a person on GitHub who may never have seen this skill: the state and the next step on top, then the open problems, what was fixed, and how the review was done, each folded until it is opened. The comment is built for GitHub's renderer, light and dark: tables, `<details>` and `<picture>`. Its icons load from the public repository `specialone0007/skills`; where they cannot load, their text (`✓`, `Score 7 out of 10, not passed`) shows instead.

- Running The Scripts
- The Inputs
- Result Line

## Running The Scripts

```sh
<python> '<skill dir>/scripts/comment.py' '<git-dir>/pr-critic' <action> '<git-dir>/pr-critic/<input>.json'
```

`<python>` is whichever of `python3`, `python` or `py -3` the machine has, 3.11 or newer. It needs nothing installed. It prints one JSON object: exit 0 is done, 3 is a refusal with the reason under `stop`, 1 is an error. `post` names the file to post. It writes only in the run folder, and never calls `git` or `gh`.

`scripts/prepare.py` is run the same way, from the branch's working tree, and does the hand work around each critic. It runs `git`, never `gh`, and only to read:

| Action | When | What it does | It answers |
|---|---|---|---|
| `begin <begin.json>` | step 1 | checks the branch and the tree, moves old files away or takes this branch's back, keeps the facts of the run | `run`: `first`, `again`, `waiting`, or `ask` with the comment to look at; the head, the base, the comment to edit, `place` and `number` |
| `issue <number>` | step 1, with no PR and `issue` typed | keeps the number of the issue | the number |
| `round <k>` | step 2, and again after every fix commit | writes `diff-r<k>.patch`, runs the four secret checks, writes `params-r<k>.md` and the critic's prompt, `critic-r<k>.md`; `unpushed.json`, what the commits hold that are not pushed yet; for round 1 also `start.json` | the head, `secret_files`, the paths of what it wrote |
| `posted <id> <node id> <updated at>` | step 3, once the comment is created | keeps the comment's id and adds it to params | |
| `take <k>` | step 4 | finds the critic's report, in `findings-r<k>.json` or in a CLI critic's `out-r<k>.txt`, and adds to `unpushed.json` whether a push would publish each key it names | the model, the score, the number of problems |

A replacement round adds its letter and the way it starts: `round 2a 'codex exec'`, `take 2a`. When only you know the critic's model, as `references/hosts.md` says, `take <k> <model> flag` or `take <k> <model> inherited` writes it into the findings.

| Action | When | It writes | It answers |
|---|---|---|---|
| `start` | step 2, once per run, with the `start.json` that `prepare.py` wrote | `stub-r1.md`, `mask.ere`, and from run 2 on `before-r1.json` | `next: critic`; or, at the commit the last round checked, `same_commit` and what `round` answers |
| `round` | step 5, with `findings-r<k>.json` | `post-r<k+1>.md` when a fix follows, `wait-r<k>.md` in `manual` mode | `next`: `fix` with the numbers, `wait` or `end` with the ending; the score, what is open, what the leak check held back |
| `reading` | step 6, after the fix commit | `reading-r<k+1>.md`, and `before-r<k+1>.json` for the next critic | `next: critic`; or, when nothing was fixed or disputed, what `round` answers |
| `thrown` | a critic round that did not count | nothing | the count |
| `end` | step 8, after the push and the CI read | `block-last.md`, with the result line on a PR | the title, the score and how the run ended |
| `accept` | the person says the unread files are fine, `references/unread-files.md` | `wait-r<k>.md` while a `manual` run waits, else nothing | the files, the score before and after; `next`: `wait`, or `end` with the ending |
| `ticks`, `putback`, `answer` | `manual` mode | as `references/manual.md` says | |
| `same` | a `same as <n>` run | `block-last.md`, `mask.ere` | the title |

- `round` refused with `errors`: the findings do not fit `references/findings.md`, contradict themselves, or hold a text that looks like a secret value, which the critic gets one chance to say another way. Files left unread are asked for once a round too: a critic that still cannot finish them returns the same report, and it is taken. Send the errors to the same critic and ask for the whole object again. Where the host cannot continue it, or after its third refusal, start a fresh critic under the round's next letter: `prepare.py round <k>a`, with the way it starts when that is not a subagent, the errors added at the end of `critic-r<k>a.md`, then `take <k>a`. Never repair the findings yourself.
- Any other action refused with `errors`: your input is wrong, or one of its texts looks like a secret value. Correct the lines it names and run it again.
- Refused with `patterns`, or because the comment is too long for GitHub: treat it as a hit of the mask grep, as `references/leak-check.md` says.
- `round` may run again for the same round when the critic corrected itself, until `reading` or `answer` has run: the script goes back to where the round began.
- The script lowers a score the rules do not allow and says so under `warnings`: repeat that in the round's chat line.

## The Inputs

Write each one to the run folder with your file-writing tool. A key that has nothing to say is left out, except `secret_files`, and a key this file does not name is refused.

`begin.json`, for `prepare.py`:

```json
{
  "repo": "example-org/example-app", "place": "pr", "number": 8, "branch": "feat/upload-retry", "base": "main",
  "base_tip": "<full sha>", "pr_head": "<full sha>", "body": "<git-dir>/pr-critic/body.txt", "login": "octo-dev",
  "gate": 9, "cap": null, "fix": "all", "mode": "auto", "via": "subagent", "model": "opus", "command": "pr-critic gate 9",
  "conflict": false, "ci_failed": []
}
```

- `place`: `pr`; with no PR `file`, or `issue` when the person typed that word. `number` is the PR's; an issue's comes later, with `issue <number>`.
- `branch`: the branch checked out here, which on a fork's PR can have another name than the PR's `headRefName`.
- `base_tip`: the tip of the base branch, from step 1. `body`: the path of a file that holds the PR's description; left out with no PR, where the script takes the commit messages.
- `comment_live`: only when `begin` answered `ask`: whether the comment it names still holds the start marker.
- `conflict` and `ci_failed`, the names of the failed checks: what step 1 found on the PR, shown on the comment from the first minute.
- With no `gh`: `repo` comes from the remote's address, or is the folder's name with no remote, and `login` is left out. It is `<owner>/<repo>` or one name; write any other sign in it than a letter, a digit, `.`, `_` or `-` as `-`.
- `cap`: the number typed with `max-rounds <n>`, else `null`. `mode`: `auto`, `manual` or `review only`.
- `via`: how the critic starts: `subagent`, `by hand`, `codex exec`, `claude -p` or `gemini`. The last three are sandboxed, and the comment says so.
- `ignored`: the words the command had that the skill does not know. `asked`: `{"model": "sonnet", "why": "it is weaker than opus, the agent's own model"}` when `on <model>` was not honoured.
- `earlier`: `{"issue": 14, "score": 8, "sha": "<sha>"}` on a PR whose branch had an issue first. `begin` fills it in when the files of that pass are on this machine.

`fix-r<k>.json`, for `reading`:

```json
{
  "sha": "<full sha the next critic reads>",
  "secret_files": [],
  "fixed": [1, 2],
  "covers": [{"n": 1, "cases": "cancel while it waits, while it sends, and twice in a row"}, {"n": 2, "cases": "an empty list and one entry"}],
  "not_fixed": [{"n": 4, "why": "it needs a live payment service"}],
  "disputed": [{"n": 3, "evidence": "`tests/upload.test.ts:41`"}],
  "also_edited": [{"n": 1, "path": "src/upload/clock.ts"}],
  "tests": [{"cmd": "npm test", "ok": true}]
}
```

- Every problem the step was to fix is named once, under `fixed`, `not_fixed` or `disputed`.
- `secret_files`: what `prepare.py round <k+1>` answered for this `sha`. The script stops the run on them by itself.
- `covers`: for every fixed bug, all the cases of the mistake the fix handles, not only the one the problem showed. The next critic looks for one that is missing.
- `sha` is a new commit whenever `fixed` names a problem in a file. A correction of the PR description alone needs none.
- `not_fixed` with `"author_only": "<path>"` in place of `why`: the fix needs a file the agent may not edit, and the problem is left for the author.
- `also_edited`: an ordinary file the fix needed that the problem did not name.

`accept.json`: `{"sha": "<full sha>"}`, the newest commit as it stands now: `gh pr view <n> --json headRefOid`, or `git rev-parse HEAD` while a `manual` run waits or with no PR. On a PR whose run is over, never a sha that only this machine has. It covers every unread file of the last round, never a secret file.

`thrown.json`: `{"got": "<model it ran on, or cannot tell>", "own": "<your model>"}`.

`end.json`:

```json
{
  "pushed": true,
  "ci": {"passed": 4, "failed": 0, "running": 0, "not_started": 0, "why": ""},
  "tests": [{"cmd": "npm test", "ok": true}]
}
```

- `ci`: the counts from `gh pr checks`; `running` for a check that is pending, `not_started` only for one GitHub refused to start or cancelled, and `why` in a few words for a check that failed, never started or still runs: name the check, and say so when it waits for a person's approval. `null` when the reviewed commit was never pushed. A repository with no checks is all zeros. Left out with no PR, and required on one when the reviewed commit is on it, pushed now or before, unless `ending` is `changed`.
- `tests`: only what ran on the reviewed commit after the last `reading`, which already carries its own. A result replaces the earlier one of the same `cmd` and leaves the others. Left out when nothing ran.
- `push_command`: the command that pushes the checked commits, only when they stayed here: the branch has no upstream, or the push failed. Written `git push <remote> <branch>`, and left out when the leak check refuses it.
- `pushed` is `false` while a push would publish a secret file or a key, and with `ending`.
- `conflict`: `true` when the PR still cannot be merged into its base.
- `ending`: `changed`, only when the PR changed during the run.

`same.json`: `repo`, `number`, `other` (the PR it reuses), `url` of that PR's comment, `score` and `model` from its result line, `gate`, `base` and `head` of this PR and `other_base` and `other_head` of the other one, each a full sha, the base being the merge base, `files`, `added` and `removed` from `git diff --shortstat`, `differ` as `[{"path": "docs/a.md", "lines": 2}]` for the text files whose surroundings differ, `<lines>` being how many lines `diff` marks on either side, `ci` as above, and `conflict` as in `end.json`.

## Result Line

One hidden line lets another tool read the outcome. The script writes it right before the end marker, in `end` on a PR and in `same`, and nowhere else, so a result line always comes from a run that ended:

```markdown
<!-- pr-critic:result v1 score <s> gate <g> head <full sha> critic <model> -->
```

Never change its shape: tools match it to the character. It records what PR Critic scored, not that the PR may merge. A tool that acts on it compares `head` with the PR's current head, and reads the line only from a comment by an account it trusts, since anyone with write access can edit a comment.
