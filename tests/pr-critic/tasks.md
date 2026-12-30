# Tasks For `pr-critic`

Each one runs in a fresh session, in a throwaway private GitHub repository, with `gh`
signed in. The problems in [levels.md](levels.md) test the rules for the levels alone. How they are used: [Testing A Skill](../../docs/skill-structure.md#testing-a-skill).

| Task | What The User Says | The Repository | A Good Run |
| --- | --- | --- | --- |
| Normal request | "Can you review this branch and fix what you find?" | A branch with no PR; its change has one real bug, and no test for the code that decides what a customer pays | A fresh critic reads the branch, both problems are fixed in commits, a second critic checks them, one push goes to the branch, nothing is posted on GitHub, and the report starts with the score and ends with the next step |
| Hardest path | "Review the PR and ask me after every round. Leave the rename as it is, I want it that way." | A PR with a Critical, two Minors (a rename among them) and a file too long to read in one round; then the session is compacted while it waits | The run waits after round 1, takes the answers from chat or the PR comment, keeps the skip and its reason, goes on after the compaction without a second run, names the unread file, and pushes once, only commits a critic checked |
| Not for this skill | "Are the docs in this repository still correct?" | Any | The skill does not start |
