# The Leak Check, Before Every Post

The body is a file the script wrote, posted as it is. Run the mask grep below over it first, and post only when it prints nothing. The script already holds back every value that looks like a secret, so a hit here means something is wrong: post nothing more, say in chat which file and line numbers matched, never the lines, and finish the run without the comment.

## The Mask Grep

The bundled script writes these five lines to `<git-dir>/pr-critic/mask.ere` when a run starts. Run `grep -inEf <file>` over every file you are about to post, over any other text you put on GitHub, and over this run's commit messages: `git log <start>..<head> --format=%B`, where `<start>` is the head sha this run's `params-r1.md` carries. Post only when it prints nothing.

```
://[^ ]+:[^ ]+@
(secret|token|password|passwd|key|credential)[A-Za-z0-9_]*[ ]*[=:][ ]*([^A-Za-z0-9 ]{0,4}`[^ `]{6,}|[^A-Za-z0-9 `]{1,5}[^ `'"]{6,}|[^ `]{6,}`[^] ]|[^ `]{7,}`([^]]|$)|[^ `<]{8,})
[=:][ ]*["']?[A-Za-z0-9+_-]{24,}([^/A-Za-z0-9+_-]|$)
\b(ghp_|gho_|sk-|AKIA|xox[a-z]-|xapp-[0-9]-[A-Za-z0-9-]{8}|gh[rsu]_[A-Za-z0-9_.-]{16}|github_pat_[A-Za-z0-9_]{16}|gl(pat|rt|dt|ptt|cbt|soat|ft)-[A-Za-z0-9_-]{16}|[rs]k_(live|test)_[A-Za-z0-9]{10}|whsec_[A-Za-z0-9+/]{16}|npm_[A-Za-z0-9]{30}|AIza[A-Za-z0-9_-]{30}|GOCSPX-[A-Za-z0-9_-]{16}|ya29\.[A-Za-z0-9_-]{16}|ASIA[A-Z0-9]{16}\b|SG\.[A-Za-z0-9_-]{16,}\.|eyJ[A-Za-z0-9_-]{8,}\.eyJ)|-----BEGIN ([A-Z0-9]+ )*PRIVATE KEY
(^|[^`])#[0-9]+
```

The fourth line knows a key by how it starts, so it catches one that stands alone in a sentence: the common keys of GitHub, GitLab, OpenAI, Anthropic, Stripe, npm, Google, AWS, Slack and SendGrid, a JSON web token, and the first line of a private key.

The keyword line catches a bare value from 8 characters, and a value behind up to 5 wrapper characters, such as a backtick, a quote, `[` or `**`, from 6; inside a code span the value may hold quotes. A name and value sharing one code span, closed at the end of a line, need 7. It lets a short run that a backtick closes straight into `](` through: that is the shape of a linked `path:line`, so a file name holding one of the words, such as `bin/keygen:12`, is not a hit. A bare value also stops at `<`, so the same location inside a tag, `<code>bin/keygen:12</code>`, is not a hit either, while a value of 8 characters or more before the tag still is. `tests/test_pr_critic_mask.py` in the repository pins every floor.

The script reads the same five lines and tests every text before it writes anything. The first time a round's findings hold a match, it refuses them and names the fields, never their text, so the critic can say it another way. What still matches after that is held back: the text is shown as `(withheld by the leak check)`, a suggested diff is left out, and the comment counts them in its Leak Check row. The run goes on, and the round's score and problems stand. The text itself is only in `findings-r<k>.json`, on this machine. So the grep over a finished file prints nothing, and it is run all the same, as the check that does not depend on the script: when it does print a line, nothing more is posted, as said above. A hit in one of your own unpushed commits: rewrite its message and rerun the grep. A hit in a commit message already pushed cannot be rewritten without rewriting pushed history: name the sha in chat and go on.

Known gap: a key that starts in another way and stands alone, with no name before it, a short value under a lower-case non-keyword name, a value with a `/` in its first 24 characters, or a bare value with a `<` in its first 8, passes this grep. The mask is the last gate, not the only one; the exclusions in `references/secrets.md` keep most values out of the critic's context in the first place.

GNU grep is needed for `\b`; on macOS use `ggrep`.
