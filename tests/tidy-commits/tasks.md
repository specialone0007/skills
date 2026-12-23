# Tasks For `tidy-commits`

Each one runs in a fresh session, in a throwaway repository with a local remote. How they
are used: [Testing A Skill](../../docs/skill-structure.md#testing-a-skill).

| Task | What The User Says | The Repository | A Good Run |
| --- | --- | --- | --- |
| Normal request | "Clean up my commits before I push them." | One feature in 8 commits, with "wip", "fix typo" and "address review" among them, and an unrelated fix | The feature, its docs and the unrelated fix each become one commit, each builds, the content is the same, nothing is pushed, and the report ends with the result line and the undo command |
| Hardest path | "Push this branch." | 30 commits over a backend, a UI and docs that share files; one commit by a co-author, one untracked file | 3 to 8 commits, hunks of shared files split where needed, the co-author's line on the right commit, the untracked file named in the report, then one push |
| Not for this skill | "Review my last commit." | Any | The skill does not start |
