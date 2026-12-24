# Hosts: How To Start A Fresh Critic

The default critic is the host's subagent tool. These CLI forms are for the cases `references/critic-round.md` sends here: a host with no subagent that takes or inherits a model, another vendor's model asked for with `on <model>`, and a replacement round, after `cannot tell` or after a second critic on a weaker model; their sandbox enforces what the subagent only promises. Flags drift between versions: check `--help` first, and say the exact command you ran in chat, with `<skill dir>` and `<git-dir>` kept as placeholders.

Every form reads the prompt file `prepare.py round` writes, `<git-dir>/pr-critic/critic-r<k>.md`, on stdin, since a command line has a length cap the prompt can pass. The findings come back in `<git-dir>/pr-critic/out-r<k>.txt`, which the detached command below fills, and `prepare.py take <k>` lifts them out of it. For a replacement round, name the form when you prepare it: `prepare.py round 2a 'codex exec'`. `<git-dir>` is the folder SKILL.md § Setup names. `<skill dir>` is the skill folder whose path the prompt carries, the one that holds this skill's SKILL.md; the forms add it so the `references/` files the prompt names resolve. The Claude and Gemini forms have no shell and see the working tree only: use them only when params' head sha is `git rev-parse HEAD`, and their critic checks the way `references/critic-rules.md` § Ticking gives for a critic with no shell.

## Sandboxed CLI Forms (Optional)

Codex, read-only sandbox:

```sh
codex exec -m <model> --sandbox read-only --add-dir <skill dir> --add-dir <git-dir> \
  < <git-dir>/pr-critic/critic-r<k>.md
```

Claude Code CLI, tool allowlist, the first form with no shell. `--restricted` ignores settings files and hooks, so the allowlist is the whole tool set. It holds no Bash entry: any shell command can write through a redirect or a flag such as `--output`, and the comment says the critic ran where it could only read. The `Read` entries under `--disallowedTools` mirror the secret-file list in `references/secrets.md`; change them together:

```sh
claude -p --model <model> --output-format text --restricted --tools "Read,Grep,Glob" \
  --allowedTools "Read,Grep,Glob" \
  --disallowedTools "Read(./.env*),Read(**/.env*),Read(**/*.env),Read(**/*.pem),Read(**/*.key),Read(**/*.p12),Read(**/*.pfx),Read(**/*.jks),Read(**/*.p8),Read(**/*.gpg),Read(**/*.keystore),Read(**/*.ovpn),Read(**/*.tfvars),Read(**/*.tfvars.json),Read(**/*.tfstate),Read(**/*.tfstate.backup),Read(**/*.asc),Read(**/.npmrc),Read(**/.netrc),Read(**/.htpasswd),Read(**/.envrc),Read(**/.pypirc),Read(**/.git-credentials),Read(**/.docker/config.json),Read(**/credentials.json),Read(**/kubeconfig),Read(**/kubeconfig.yaml),Read(**/kubeconfig.yml),Read(**/kubeconfig.json),Read(**/id_rsa*),Read(**/id_dsa*),Read(**/id_ecdsa*),Read(**/id_ed25519*),Read(**/secrets.json),Read(**/secrets.yaml),Read(**/secrets.yml),Read(**/secrets.toml),Read(**/secrets.env),Read(**/secrets.properties),Read(**/secrets.txt),Read(**/service-account*.json),Read(**/*.bak),Read(**/*.old),Read(**/*.orig),Read(**/*.backup)" \
  --add-dir <skill dir> --add-dir <git-dir> < <git-dir>/pr-critic/critic-r<k>.md
```

Gemini, plan mode, the second form with no shell:

```sh
gemini -m <model> --approval-mode plan --include-directories <skill dir>,<git-dir> \
  < <git-dir>/pr-critic/critic-r<k>.md
```

Labels, as params carries them: `critic via: subagent` with `critic sandbox: prompt only` for the subagent tool; `critic via: codex exec` with `critic sandbox: read-only`; `critic via: claude -p` with `critic sandbox: allowlist`; `critic via: gemini` with `critic sandbox: read-only (no shell)`. `begin.json`'s `via` is the same word, and the comment says in plain words whether a sandbox held the critic to reading.

Run detached, since the host's own command timeout would kill a long round:

```sh
nohup sh -c '<cli> > <git-dir>/pr-critic/out-r<k>.txt 2>&1 & echo $! > <git-dir>/pr-critic/pid-r<k>; wait $!; echo "pr-critic:exit $?" >> <git-dir>/pr-critic/out-r<k>.txt' &
```

Poll `grep -c pr-critic:exit <out file>` every 60 seconds. After 30 minutes without it, `kill $(cat <pid file>)` and log it. That, or a CLI that exits non-zero with no JSON object in its output, makes the CLI not installed for this run: the subagent tool runs instead where the host has one, otherwise the critic goes to the hand-off in step 3 of `references/critic-round.md`. A CLI that was replacing a void round, one that came back on a weaker model or with `cannot tell`, goes to the hand-off too, never back to the subagent.

## Model Choice

### Naming It On The Way In

The call that starts the critic always names the model, for the reason step 3 gives. A spawn that inherits the caller's model by construction counts as naming it, and is preferred where the host has one; it cannot be pointed at another model, so when `on <model>` names one other than your own, use a spawn that takes a model, or a CLI form above. The CLI forms already name it: `-m <model>` on Codex and Gemini, `--model <model>` on the Claude CLI.

### Reading It On The Way Back

A named model is a request the host may not honour, so the model on the comment comes from one of three places and never from params:

- The critic read it from its own runtime and wrote it under `model`, on the subagent path or on a CLI form. This always wins.
- A flag on the command the fixer ran: when a CLI form's critic wrote `cannot tell`, the fixer passes the flag's model on, `prepare.py take <k> <model> flag`, which writes it under `model` with `"named": "flag"`. The critic cannot misreport a flag, so this counts without its help. `take` refuses it when the critic did name its model.
- Inherited by construction: the fixer used a spawn that takes the caller's model by design and cannot be pointed at another, so the caller's own name is the answer. On the same terms: `prepare.py take <k> <model> inherited`.

A round that ran another way than `begin.json` says also gets its own `"via"`, and one whose host gave another model than `on <model>` asked for gets `"asked"`, as `references/scripts.md` gives both. `model`, `named`, `via` and `asked` are the only keys the fixer ever writes in the critic's findings. `cannot tell` voids the round only when nothing else knows the model: a subagent that took the model as an argument. `references/critic-round.md` § A Void Round sends the replacement round to a CLI form above.

### Comparing It

Tiers inside one vendor's ladder, weakest first:

| Ladder | Tiers |
|---|---|
| Claude | `haiku` < `sonnet` < `opus` < `fable` |
| GPT and Codex | `nano` < `mini` < the bare name < `pro` |
| Gemini | `flash-lite` < `flash` < `pro` |
| Llama, Qwen, Mistral and other open weights | by parameter count, smallest first |

Two names in one tier are equal, so either clears a floor set by the other. A name that carries a version or a vendor prefix (`Fable 5.1`, `claude-fable-5-1`) sits on the tier its tier word names. Same tier, two generations: the newer is above, the same is equal. Fallback on your own ladder, for a new tier word, a name you cannot place, or a ladder the table does not list: it is below. A model of another vendor is never placed on a ladder; the next paragraph decides it. The ladders are hardcoded because a guess that lands high is the failure this whole section exists to stop.

Two ladders cannot be compared. The critic is on another vendor's model: honoured when the caller asked for it by name with `on <model>`, and a void round when the caller did not. Starting it needs that vendor's CLI form above, since a subagent tool runs its own vendor's models. With none installed the request is not honoured and the run goes on: every round runs on your own model, and the comment, through `asked` in `begin.json`, and the chat both say so, as `references/starting-a-run.md` § Reading The Command does for a model below your own.
