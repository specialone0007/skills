# Settings

All optional, and all the user's: you never set them yourself. When a stop names
one, quote the command to the user.

```bash
git config --global --add tidy.owner <owner>    # repos under this owner are "own": subjects must be type(scope): subject
git config --global --add tidy.email <address>  # another author address that counts as the user's
git config tidy.guest true                      # this repo follows its own house style; the shape of subjects is not checked
git config --global tidy.log <path>             # one run log for every repo
git config --add tidy.pointer <branch or glob>  # a deploy pointer moved by force pushes, e.g. build/loadtest
git config --global tidy.fetchTimeout <seconds> # how long one call to the remote may take (default 120)
```

## Own And Guest Repos

`inspect` reports which one a repo is, as `kind`.

- An own repo (its owner is a `tidy.owner`) gets the `strict` style.
- Every other repo is a guest repo, and with no setting at all every repo is
  one. The script reads its style from the history: `conventional` when
  nearly all recent subjects on the default branch are `type(scope): subject`,
  and `house` otherwise.
- `tidy.guest true` makes one repo a guest repo whatever its owner, and never
  checks the shape of its subjects.

## Where The Script Keeps Its Files

Plans, the run state and the default log live under `.git/`, so a throwaway
cloud session loses them with the session; the chat keeps the report. `tidy.log`
moves the log somewhere that lasts.
