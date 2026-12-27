# Moving A Skill Into The Structure

This goes with [skill-structure.md](skill-structure.md). Read it when you move an older
skill, or want to know where a rule came from.

## The Steps

Moving and shortening are separate changes, each in its own commit. Odd sentences are
often there because something once went wrong.

1. **Look for other users.** Another skill, a script, a plugin agent, a document or a
   picture may read a file by its path, or mention a step by its number. Tests may look
   for a sentence in `SKILL.md`: point them at the whole folder. A script may look for a
   section by its heading, and a repository's own check may demand sections this structure
   does not have: change those first. Search before you move anything. When something
   outside uses the step numbers, keep them, even as "0-1" or "11b".
2. **Move** the text without rewording it. You may change headings and indentation, and
   add what the template needs: its fixed paragraph, short step entries, "Done when"
   lines, Setup names and lists of sections. Add a reason when you know it; never invent
   one, and never add a retry limit the skill did not have. A line that says when a run
   ends keeps the exact condition of the old text. When a heading carries meaning, such
   as "Never", keep it as a `###` heading, or the lines under it turn into the opposite.
3. **Update every pointer:** each mention of a step number, a section, a file or a path
   name, in the moved text and in everything found in step 1. Then run
   `python tools/compare_skill.py <folder> --against <old commit>`. It compares the old
   and new text sentence by sentence, ignoring line breaks and indentation, and lists
   every original sentence that is missing or changed, and every kept one that now follows
   another sentence. Each one must be a heading, a
   pointer, or a rule that gained its reason, and a moved one must still mean the same. It also lists every added sentence, and a
   reader checks that none of them says more than the template needs. The script cannot
   see everything, so go on to the next step even when it finds nothing.
4. **Walk through the runs.** A fresh reader follows each kind of run and opens only the
   files the steps name: the usual run, each condition the other way round, a run on top
   of older output, one that goes back to an earlier step, and one compacted halfway.
   They look for a line the run needs in a file it does not open, and for a new line
   that makes a run read, stop, wait or skip where the old text did not.
5. **Test** the old version against the new one.
6. **Rewrite the description** if it sums up the steps, check it against the limits, and
   check that the skill still starts when it should.
7. **Check the layout:** `python tools/check_skills.py <folder>`.
8. **Shorten** later, if at all, and test again.

## Where The Rules Came From

| Source | What We Took |
| --- | --- |
| [Anthropic, skill best practices](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) | 500 lines, every file named in `SKILL.md`, third person, detail matched to risk, testing before writing and on every model |
| [Agent Skills specification](https://agentskills.io/specification) | The first three folders, the name and description limits, a short `SKILL.md` |
| [Agent Skills, best practices](https://agentskills.io/skill-creation/best-practices) | Gotchas, one default instead of a menu, saying when to open each file |
| [Claude Code, skills](https://code.claude.com/docs/en/skills) | What a compaction keeps, where path names are filled in, `disable-model-invocation` |
| [Anthropic's skill-creator](https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md) | The reason next to each rule, old version against new |
| [Superpowers, writing-skills](https://github.com/obra/superpowers/blob/main/skills/writing-skills/SKILL.md) | Descriptions that never sum up the steps, watching a task fail before writing the skill |

**Our own choices.** The order of the sections, the four sizes and the rules for growing
are ours. Superpowers has [a
template](https://github.com/obra/superpowers/blob/main/skills/writing-skills/references/discovery.md)
too (overview, when to use, core pattern, quick reference, implementation, common
mistakes), but it is built for teaching a technique, while most skills here do a job in
steps. The 16,000-character limit is ours as well, set below the point where Claude Code
cuts.

**Where the sources disagree, and what we picked:**

- **Description.** Anthropic wants what the skill does and when to use it; Superpowers
  wants only when. We use both, and leave the steps out. Skill-creator also advises a
  slightly pushy tone, because Claude tends to use skills too little. We name the
  situations and the words people type instead, and check that the skill starts.
- **Firm rules.** Anthropic's skill-creator prefers reasons to a hard MUST; Superpowers
  wants firm bans for rules an agent skips under pressure. We write the rule firmly and
  put the reason next to it.
- **List of sections in a long file.** From 100 lines (Anthropic's best practices) or
  300 (skill-creator). We use 100.
