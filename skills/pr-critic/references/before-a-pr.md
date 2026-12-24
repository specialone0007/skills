# Before A PR Exists

A branch with no PR runs the same loop: every round, the fixes, and one push at the end. Nothing is posted on GitHub: the checked fixes are still pushed to the branch, and the result is the chat report and the file `block-last.md`, which the chat links. What else differs with no PR:

- There is no CI read and no CI row, and no result line, since no PR exists for a tool to act on.
- The push goes to the branch's own remote, `@{push}`, only when it resolves, and never to the default branch or the base branch; with no upstream, the checked fix commits stay here, and the chat says so with the push command.
- A branch that is itself the base has nothing to review, and the run stops with one chat line saying so.

## The Issue

**`issue`** puts the comment on a GitHub issue, so a team can read it before the PR opens. Later passes on the branch update that issue without the word being typed again, as long as the run folder that remembers it is on this machine.

- A branch has one open issue, titled `PR Critic: <head branch> against <base branch>` after the base of its latest pass. Find it first: the open issue whose author is the login you post as and whose title starts `PR Critic: <head branch> against ` (`gh issue list --state open --author @me --limit 1000 --json number,title`, then keep the one whose title starts with exactly that text). List the issues rather than search them: GitHub's search can take a while to include a new issue, and a search that misses one would open a second. When its title names another base, retitle it: `gh api -X PATCH repos/<repo>/issues/<m> -f title='<title>'`. When none exists, open it: `gh api repos/<repo>/issues -f title='<title>' -F body=@<git-dir>/pr-critic/issue-body.md --jq .number`, with the body below. Then run `prepare.py issue <m>`. A repository with issues turned off (`gh repo view --json hasIssuesEnabled --jq .hasIssuesEnabled` prints `false`) gets no issue: the result stays in chat, and the chat says why.
- The review is a comment on that issue, never the issue's own text, posted and edited as step 3 says.
- When the branch's PR opens, `begin` hands the first run on the PR the issue's number, score and sha, as `earlier`. When it does not, because the pass ran on another machine, look for the issue as above, and give `begin` the `earlier` value yourself: the score off its comment's score picture (`Score <n> out of 10`) and the sha off its Reviewed row. Once the stub is posted, comment on the issue with the Continued line below, and close it: `gh api -X PATCH repos/<repo>/issues/<m> -f state=closed -f state_reason=completed`. Close only an issue whose author is the login you post as and whose title starts `PR Critic: <head branch> against ` for this branch. The PR run starts fresh at run 1: nothing is carried over from the issue.

## The Texts On The Issue

The issue's own text is this sentence, filled in and never edited afterwards:

```markdown
PR Critic checks branch `<head branch>` here until a pull request opens. The results are in the comment below, and they move to the pull request once one opens.
```

It holds nothing but the two branch names step 1 checked, so it is the one text posted without the mask grep, whose pattern file `start` has not written yet.

When the branch's PR opens, its first run posts this line on the issue, then closes it:

```markdown
Continued in [PR <n>](https://github.com/<owner>/<repo>/pull/<n>): the branch now has a pull request, so PR Critic posts its results there. Closing this issue.
```

The PR is named `PR <n>`, never with `#`, so GitHub links nothing. The line is mask-grepped before it is posted, like every comment. The issue keeps its comment as the last pass left it.
