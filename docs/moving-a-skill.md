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

## Example: `translate`, Moved As A Trial

`translate`, from the public [subtitle-it](https://github.com/specialone0007/subtitle-it)
plugin, turns a film's subtitles into Turkish with ten kinds of subagent. It is the
longest skill we have: 72,424 characters, more than four times the limit. A compaction
keeps only its start, up to a third of the way into step 2 of 12. It was moved on a
throwaway copy:

| Today | Characters | New Home |
| --- | --- | --- |
| Header, opening, paths, how to run a script | 4,900 | `SKILL.md`: header, Purpose, Rules, Setup |
| Time and usage: how to wait | 4,200 | `SKILL.md`, Setup, since nearly every step waits |
| Steps 0 and 1: start, find the film | 2,400 | `references/starting.md` |
| Step 2: pick the files | 7,300 | `references/choosing-sources.md` |
| Step 2: build, on-screen text | 4,400 | `references/building.md` |
| Step 2: read the picture | 5,800 | `references/picture.md`, for a video only |
| Step 2: check against the speech | 8,500 | `references/speech-timing.md`, for a video only |
| Steps 3 to 5: voices, film bible, its check | 9,700 | `references/film-bible.md` |
| Steps 6 and 7: translate | 3,400 | `references/translating.md` |
| Steps 8 and 9: assemble, check | 5,700 | `references/checking.md` |
| Steps 10 to 11b: review, listen, fast lines | 5,500 | `references/reviewing.md` |
| Step 12: deliver | 3,700 | `references/delivering.md` |
| Step 12: what the report holds | 6,900 | `references/film-report.md` |
| Step 12: the closing message | 300 | `SKILL.md`, Report Format |
| `pack-tr.md`, `setup.md` | 16,700 | `references/`, unchanged but for their place |
| `preferences-template.md` | 2,700 | `assets/`, unchanged but for its place |

What the trial showed:

- **It fits, with room.** `SKILL.md` came to about 13,000 characters.
- **No wording was lost.** Of 574 sentences, 536 are there word for word. The other 38
  differ only in a heading, a pointer or a path name.
- **It still works as code.** All 1,719 of the plugin's tests pass. 11 of them had
  looked for text at its old place, and were changed to read the whole folder or the new
  path.
- **The script missed at least seven mistakes,** all in the new lines of `SKILL.md`:
  which file a run opens, when it ends, and what an input means. Five of them: "For an
  `.srt`, say in the report that the picture was not read" sat in a file that such a run
  never opens. One new line could stop a run for a setup it did not need. The update of
  an older report never saw the rules for the report. Fix rounds used a prompt from a
  file their step did not name. The worst one ended a run when no draft was written yet,
  although the fix rounds exist to repair that. Walking through the runs found them.
- **The old step numbers stayed,** because the plugin's documents and pictures use them.
  "11b" is a step that was added later, when numbers could no longer move.

What it did not show: no film has been translated with the moved version. And `pack-tr.md`
still needs its list of sections, which takes a change to the test that caps its size.

This skill also shows how one grows well. What a user corrects goes into that user's
settings file, not into the skill. Work with one right answer moved into scripts. And a
test caps the language pack's size, so a new case has to sharpen a rule that is there.

One step then reads like this in `SKILL.md`:

```markdown
### 8-9. Assemble And Check

Read `references/checking.md`. Its fix rounds use the prompt in
`references/translating.md`.
Done when: `check` lists no hard fail, or the fix rounds are used up. The run ends here
when `check` still wrote no draft after the last fix round.
```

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
