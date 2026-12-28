# Secrets: The File List And The Checks

Every command here runs on the fixer's side. The critic sees their rows in params and cites secret files by path. `scripts/prepare.py round` runs the four checks and writes the cached diff: it reads the patterns from the commands below, so they live here only. The mask grep you run yourself: `references/leak-check.md`.

- The Secret-File List
- Check 1: Secret Files In The Diff
- The Cached Diff Excludes Them
- Check 2: Sample And Tracked Env Values
- Check 3: Long Literals In The Diff
- Check 4: New Environment Reads

## The Secret-File List

Anchored to a whole file name, so `app/secrets.py` or `kubeconfig_loader.go` is ordinary source.

- `.env`, `.env.local`, `.env-production`, every other `.env*`, every file in a `.env*` folder such as `.envs/`, and every `*.env` such as `prod.env`, unless it is a sample. Samples are a `.env*` that ends in `example`, `sample`, `template` or `dist` after a `.`, `_` or `-`, such as `.env.example` or `.env.local.example`, and `example.env`, `sample.env`, `template.env`, `dist.env`, `env.example`.
- `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`, `*.p8`, `*.gpg`, `*.keystore`, `*.ovpn`, `*.tfvars`, `*.tfvars.json`, `*.tfstate`, `*.tfstate.backup`
- `.npmrc`, `.netrc`, `.htpasswd`, `.envrc`, `.pypirc`, `.git-credentials`, `.docker/config.json`, `credentials.json`
- `kubeconfig` with an optional `.yaml`, `.yml` or `.json`; `id_rsa`, `id_dsa`, `id_ecdsa` or `id_ed25519` with an optional `_<name>`
- `secrets.(json|yaml|yml|toml|env|properties|txt)`; `service-account*.json`
- every name above with `.bak`, `.old`, `.orig` or `.backup` added, such as `id_rsa.bak` or `server.pem.old`
- decided by content, not by name: `*.asc`, any other name that starts with `id_rsa`, `id_dsa`, `id_ecdsa` or `id_ed25519`, such as `id_rsa_ci.pub`, and any other `*.bak`, `*.old`, `*.orig` and `*.backup`, when it carries private key material; check 1's second command decides it
- a file that was one of these until the change renamed or copied it, such as `.env` moved to `settings.txt`

A file on this list that the base branch already tracks is judged by its values like a sample, not Critical by name: the project keeps it on purpose, such as an `.npmrc` with settings only. A private key that the change puts into it is Critical all the same, also in place of another key.

## Check 1: Secret Files In The Diff

Runs over the stat's names, before any exclusion; its output goes into params:

```sh
git -c core.quotePath=false diff --name-only --diff-filter=d -z <base> <head> | tr '\0' '\n' \
 | grep -iE '(^|/)\.env[^/]*(/|$)|(\.(env|pem|key|p12|pfx|jks|p8|gpg|keystore|ovpn|tfvars|tfvars\.json|tfstate|tfstate\.backup)|(^|/)(\.npmrc|\.netrc|\.htpasswd|\.envrc|\.pypirc|\.git-credentials|\.docker/config\.json|credentials\.json)|(^|/)kubeconfig(\.ya?ml|\.json)?|(^|/)id_(rsa|dsa|ecdsa|ed25519)(_[^/.]*)?|(^|/)secrets\.(json|ya?ml|toml|env|properties|txt)|(^|/)service-account[^/]*\.json)(\.(bak|old|orig|backup))?$' \
 | grep -vE '(^|/)(\.env[^/]*(\.|-|_)(example|sample|template|dist)|(example|sample|template|dist)\.env|env\.example)$'
```

It runs in every round, so before `start` and again after every fix commit, before `reading`: the paths it marks Critical are that input's `secret_files`.

A hit that is not on the base branch is Critical by name alone; `git cat-file -e <base>:<path>` settles that, exit 0 meaning tracked on base. A tracked one is Critical too when it holds a private key that its version on the base does not hold; check 2 reads the others. The comment cites the path and nothing else. Every push is blocked until the author takes it out: `git rm --cached <path>` and a new commit for a file that is already pushed, and a new value for every key it held. From a file that the base has too, the author takes only the key.

**Renamed files.** A new name can hide a secret file, so `scripts/prepare.py` looks for renames, and for content that is the same to the byte, between the base and the head and in every commit of the change. Such a file is judged as if it still had its old name, its row names both, and both stay out of the cached diff: with only the new one left out, Git shows the old file in full. A file that was also edited can escape this when Git no longer sees a rename: after heavy edits, or when the old name still exists or the new name was already in use. A new file that gets the name of a deleted one counts as that file. When it is harmless and blocked for that reason, renaming it does not help: the author deletes it in one commit and adds it under another name in a later one.

**Commits that are not pushed yet.** A push sends every commit, not only the newest state, so a secret that a later commit took out is still published with the older one. `scripts/prepare.py` therefore looks at every commit of `<base>..<head>` that the place this branch is pushed to does not have yet: not in the PR's head, the base branch or a branch of that remote. What only another remote holds counts as not pushed. It keeps the result in `unpushed.json` in the run folder, which `scripts/comment.py` reads.

- **A secret file** that such a commit adds or changes is Critical and blocks the push, whether or not a later commit deleted it.
- **A long literal under a name like `key` or `token`, or a long value in a sample or tracked env file,** that is no longer in the diff gets a row under check 3 or check 2 with the commit that holds it, so the critic can look at it there with `git show <commit>:<path>`.
- **Any other secret the critic files**, a whole file or a key with `key: true`, blocks the push while a commit that is not pushed holds that file or that value, wherever it stands by then. The script reads the value from Git each time, compares it in memory and keeps only its place. One that is pushed already is an ordinary problem: it is fixed in a new commit, and needs a new value. For the others a fix in a new commit does not lift the block.

One more commit never helps, because the older one is pushed too. The commits have to be rewritten, and the comment gives the author the exact commands, or says in words what to do when one of those commits is a merge.

A secret file that is already pushed and that the change deletes is not in the output and is not a finding: deleting it is the fix. When it held a real value, a Note says that the value is still in Git history and has to be rotated, with the path only.

Some names say nothing for certain: a `.asc` can be a private key, a public key or a signature, and `id_rsa_ci.pub`, `notes.bak` or a `.json` file in a `service-accounts/` folder can be harmless. Run this second command as well, and paste its rows beside the first command's. It prints paths, never content:

```sh
git -c core.quotePath=false diff --name-only --diff-filter=d -z <base> <head> | tr '\0' '\n' | grep -iE '^kubeconfig/|(^|/)id_(rsa|dsa|ecdsa|ed25519)|(^|/)service-account.*\.json$|\.(asc|bak|old|orig|backup)$' \
 | while IFS= read -r f; do
     git show "<head>:$f" \
      | grep -qE '(-----BEGIN ([A-Z0-9 ]*PRIVATE KEY( BLOCK)?|PGP MESSAGE)-----([[:space:]]*($|[A-Za-z0-9+/]{32})|\\+[rn])|^PuTTY-User-Key-File-|LS0tLS1CRUdJTi(BQUklWQVRF|BSU0EgUFJJ|BFQyBQUklW|BEU0EgUFJJ|BPUEVOU1NI|BFTkNSWVBU))' \
      && printf '%s\n' "$f"
   done
```

A path it prints is Critical, also when the base has that file, unless its version on the base holds the same key: then it is tracked, and check 2 reads it. One of these files that neither command prints holds no private key: not a secret, and no block on the push. It goes back into the cached diff, and the critic reads it like any other file: `scripts/prepare.py` adds it there, unless its version on the base holds a key, which gets a row that says so. Deletions are dropped: there is nothing at the head to read, and a removed key is not one being added. The script gives each of these files that the change deletes a row that says so.

The exclusion list below is a pathspec and cannot look inside a file, so it keeps every one of them out first — which is why this check has to run here, on the fixer's side.

## The Cached Diff Excludes Them

The diff the critic reads is produced with pathspec exclusions, so no secret file's contents reach it. Two things shape the list. Each dotfile name appears twice, because a bare `.env*` is root-anchored. And every entry carries `icase` rather than the shorter `:!`, because a pathspec is case-sensitive even where the filesystem is not — check 1's grep is `-i`, so a `Key.Asc` it flags would otherwise still have its contents handed to the critic:

```
-- . ':(exclude,icase).env*' ':(exclude,icase)*/.env*' ':(exclude,icase)example.env' ':(exclude,icase)*/example.env' ':(exclude,icase)env.example' ':(exclude,icase)*/env.example' ':(exclude,icase).npmrc' ':(exclude,icase)*/.npmrc' ':(exclude,icase).netrc' ':(exclude,icase)*/.netrc' ':(exclude,icase).htpasswd' ':(exclude,icase)*/.htpasswd' ':(exclude,icase).envrc' ':(exclude,icase)*/.envrc' ':(exclude,icase).pypirc' ':(exclude,icase)*/.pypirc' ':(exclude,icase).git-credentials' ':(exclude,icase)*/.git-credentials' ':(exclude,icase).docker/config.json' ':(exclude,icase)*/.docker/config.json' ':(exclude,icase)credentials.json' ':(exclude,icase)*/credentials.json' ':(exclude,icase)kubeconfig' ':(exclude,icase)kubeconfig.yaml' ':(exclude,icase)kubeconfig.yml' ':(exclude,icase)kubeconfig.json' ':(exclude,icase)*/kubeconfig' ':(exclude,icase)*/kubeconfig.yaml' ':(exclude,icase)*/kubeconfig.yml' ':(exclude,icase)*/kubeconfig.json' ':(exclude,icase)id_rsa*' ':(exclude,icase)*/id_rsa*' ':(exclude,icase)id_dsa*' ':(exclude,icase)*/id_dsa*' ':(exclude,icase)id_ecdsa*' ':(exclude,icase)*/id_ecdsa*' ':(exclude,icase)id_ed25519*' ':(exclude,icase)*/id_ed25519*' ':(exclude,icase)secrets.json' ':(exclude,icase)secrets.yaml' ':(exclude,icase)secrets.yml' ':(exclude,icase)secrets.toml' ':(exclude,icase)secrets.env' ':(exclude,icase)secrets.properties' ':(exclude,icase)secrets.txt' ':(exclude,icase)*/secrets.json' ':(exclude,icase)*/secrets.yaml' ':(exclude,icase)*/secrets.yml' ':(exclude,icase)*/secrets.toml' ':(exclude,icase)*/secrets.env' ':(exclude,icase)*/secrets.properties' ':(exclude,icase)*/secrets.txt' ':(exclude,icase)service-account*.json' ':(exclude,icase)*/service-account*.json' ':(exclude,icase)*.env' ':(exclude,icase)*.pem' ':(exclude,icase)*.key' ':(exclude,icase)*.p12' ':(exclude,icase)*.pfx' ':(exclude,icase)*.jks' ':(exclude,icase)*.p8' ':(exclude,icase)*.gpg' ':(exclude,icase)*.keystore' ':(exclude,icase)*.ovpn' ':(exclude,icase)*.tfvars' ':(exclude,icase)*.tfvars.json' ':(exclude,icase)*.tfstate' ':(exclude,icase)*.tfstate.backup' ':(exclude,icase)*.asc' ':(exclude,icase)*.bak' ':(exclude,icase)*.old' ':(exclude,icase)*.orig' ':(exclude,icase)*.backup'
```

Sample env files are excluded too and reviewed only through check 2.

## Check 2: Sample And Tracked Env Values

For each sample env file, and for each file of check 1 that the base already tracks, run this over `git show <head>:<path>` and paste the rows; a path deleted at the head is skipped. A key file, one whose name ends in `.pem`, `.key`, `.p12`, `.pfx`, `.jks`, `.p8`, `.gpg`, `.keystore`, `.ovpn` or `.asc`, with or without a backup ending such as `.bak`, or starts with `id_`, gets the row `<path>, changed, content not shown` instead. The sample files are listed by `git -c core.quotePath=false diff --name-only --diff-filter=d -z <base> <head> | tr '\0' '\n' | grep -iE '(^|/)(\.env[^/]*(\.|-|_)(example|sample|template|dist)|(example|sample|template|dist)\.env|env\.example)$'`. It never prints a value.

```sh
awk '{ t=$0; sep="[=:]"; if (sub(/^[[:space:]]*#[[:space:]]*/,"",t)) sep="="; hit=0
  if (match(t, "[A-Za-z_][A-Za-z0-9_-]*[\"'"'"']?[[:space:]]*" sep)) {
    n=substr(t,RSTART,RLENGTH); v=substr(t,RSTART+RLENGTH); sub(/["'"'"']?[[:space:]]*[=:]$/,"",n); sub(/^[[:space:]]*/,"",v); sub(/[ \t]+#.*$/,"",v)
    hit = length(n) <= 60 && v !~ /^=+$/ && (v != "" || n ~ /^([A-Z][A-Z0-9_]*|[a-z][a-z0-9_-]*)$/) }
  if (hit) { f=(tolower(v) ~ /localhost|127\.0\.0\.1|example|change[-_]?me|replace|placeholder|dummy|todo|fixme|sample|test|fake|demo|xxx|your[-_]|<[^>]*>|\$\{|^$/) ? " placeholder=yes" : ""; print "line "FNR" "n" value_len="length(v) f }
  else if (sep != "=" && t ~ /[^[:space:]]/) other++ } END { if (other) print other" more lines, not shown" }\'
```

A name counts in any case, before `=` or `:`, indented or commented out, since a real key is often only commented out. Lines that hold no name are only counted, never shown. Quotes count toward `value_len`. Paste every row as it is, with no verdict of your own: the critic decides each row by the rule in `references/critic-rules.md` § The Critic's Checklist, step 3.

## Check 3: Long Literals In The Diff

Run over the cached diff. Prints the patch line, the name and the value's length, never the value:

```sh
awk '/^\+[^+]/ && match($0, /["'"'"']?[A-Za-z_][A-Za-z0-9_]*["'"'"']?[[:space:]]*[=:][[:space:]]*["'"'"']?[^"'"'"' ,]{24}[^"'"'"' ,]*/) { m=substr($0,RSTART,RLENGTH); n=m; sub(/[[:space:]]*[=:].*/,"",n); gsub(/["'"'"']/,"",n); v=m; sub(/^[^=:]*[=:][[:space:]]*["'"'"']?/,"",v); print "line "FNR" "n" value_len="length(v) }'
```

Paste every printed row as it is, with no verdict of your own: the critic decides each row by the same rule, `references/critic-rules.md` § The Critic's Checklist, step 3.

## Check 4: New Environment Reads

Locate reads in the cached diff; the nearest `+++ b/<path>` line above a hit names its file. Find the line on the head with `grep -nF '<matched text>' <path>`, then look eight lines down from it for a default:

```sh
grep -noE '(getenv|environ|env::|process\.env|ENV\.fetch|LookupEnv|\$\{)[A-Za-z0-9_.\["'"'"' ]*' <cached diff>
sed -n '<line>,<line+8>p' <path> | grep -oE ':-|\?\?|\|\||[[:space:]]or[[:space:]]|(environ\.get|getenv|ENV\.fetch)\([^)]*,|exit|throw|panic|raise|fatal|return err|expect|unwrap'
```

Written as `env read <NAME> <path>:<line> default: none|present|unclear`. A default can be a shell `:-`, a `??` or `||`, a Python `or <value>` after the read, or a second argument to the read itself, such as `os.environ.get("X", "5")`, `os.getenv("X", 5)` or `ENV.fetch("X", 1)`; an `or` the grep finds in a comment or a string is not one, and neither is a two-argument call to anything but the read, so read the line before writing `present`.
