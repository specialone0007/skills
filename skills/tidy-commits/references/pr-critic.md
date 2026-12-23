# Review-round commits from pr-critic and commit-critic

`pr-critic` (a pull request) and `commit-critic` (one commit) are separate
skills that review in rounds and commit their fixes. This file applies only
where one of them is in use. The round commits of `pr-critic` carry a body line
`PR Critic round <k>:`, and its PR comment cites them by SHA, so they keep
their SHAs.

- pr-critic's own push (`git push <remote> <sha>:<branch>` at its end) pushes
  the exact commit it checked. Run `tidy.py mark <sha>` and push again; never
  regroup those commits. `mark` accepts more than 5 commits when every one is
  a round commit. If `mark` refuses, stop and ask the user.
- Round commits from a pass that ran before the branch was ever pushed are
  folded like any other commits.
- Commits from `commit-critic` carry a body line `Commit Critic round <k>:`.
  Nothing cites them, so they are folded too, and `mark` counts them like any
  other commit.
- Before starting pr-critic on a branch with unpushed commits of your own, run
  this skill first, so its push carries only its own commits.
