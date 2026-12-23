# Tasks For `github-recap`

Each one runs in a fresh session, in an empty folder. How they are used:
[Testing A Skill](../../docs/skill-structure.md#testing-a-skill).

| Task | What The User Says | A Good Run |
| --- | --- | --- |
| Normal request | "Make a video of my year on GitHub." | The account and the time zone are named, five questions are asked in two dialogs, the preview comes before the render, and the report gives three full paths |
| Hardest path | "GitHub wrapped for last year, light theme, no music, leave out `<a repo spelled wrong>`, let me pick the private names later." | Only the open questions are asked, the wrong name is noticed and gathered again once corrected, the names are picked from the preview, and no private name shows without a choice |
| Not for this skill | "How many stars does `<a repo>` have?" | The skill does not start |

The render takes 15 to 40 minutes. A test may stop at the preview, but then the last two
steps and the report are not tested.
