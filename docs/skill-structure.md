# Skill Structure

How every skill is laid out, whatever its size, so that Claude finds the right skill,
reads only what the task needs, and still has the rules late in a long run.

The idea in one line: **`SKILL.md` is the map and the rules. Detail sits in files that
open only when they are needed. Exact work sits in scripts.**

[moving-a-skill.md](moving-a-skill.md) says how an older skill moves into it, with an
example, and lists the sources.

The guide is for any skill in the [Agent Skills](https://agentskills.io) format, not only the
ones here. What a skill needs to be added to this repository is in
[adding-a-skill.md](adding-a-skill.md).

## The Folder

```
skill-name/
├── SKILL.md        the map: rules, inputs, steps, report
├── references/     detail for one step, one case or one subagent
├── scripts/        work that must come out the same every time
├── assets/         templates and files the skill copies or fills in
└── agents/         settings for other apps, such as openai.yaml
```

Only `SKILL.md` is required. Do not make a file for one short paragraph. In a plugin,
files that several skills share, and the plugin's subagents, stay in the plugin's own
folders. Setup gives the folder; the step, or its file, names the script or the
subagent's type.

## The Sections

The order is fixed. A section with nothing to say is left out, and there are no other
`##` sections.

| Section | Job Skill (gets something done) | Guideline Skill (how to do something well) |
| --- | --- | --- |
| Description | always | always |
| Purpose (the lines under the title, no heading) | always | always |
| Rules | when something holds in several steps, or breaking it does harm | the main part |
| Inputs | when the user can choose something | rarely |
| Setup | when several steps share a path, a name or a procedure | rarely |
| Steps | always | a short check of the result, or none |
| Report Format | when the output has a fixed shape | rarely |
| Gotchas | when there are any | when there are any |
| Read More | when a file is named nowhere else | when there are files |

A description, a purpose and five steps can be a complete skill. A skill that is mostly
facts, such as table layouts or an API, follows the guideline column, with one file per
topic. Anything that seems to need its own section has a home:

- Used by one step: under that step.
- Used by several steps: Setup.
- Steps that run side by side: one step, with one "Done when" for all of them.
- Related skills: Purpose. Notes on other apps: tools under Needs, surprises in Gotchas.
- Short facts in a skill of facts: Rules, under `###` topics. Long ones get a file.
- A shortcut for the simple case, or a choice between ways to run: the first lines of
  Steps, right after the paragraph about reading files.

## Small, Medium And Big

The sections and their order are the same at every size. Only the place of the detail
changes. So a skill grows by moving text into files, and is never laid out anew.

| Size | What It Looks Like | It Moves Up When |
| --- | --- | --- |
| Small | `SKILL.md` alone | some text is needed only in some runs or only by a subagent, or runs keep writing the same code |
| Medium | `SKILL.md` holds the steps in full; files hold the special cases, scripts the exact work | the special cases are out, and `SKILL.md` still passes 14,000 characters |
| Big | `SKILL.md` is a map: a step is a few lines that name its files | people start two parts of it on their own, and neither part needs the other |
| Several Skills | one skill per job, in a plugin that keeps the shared files once | |

## The Template

````markdown
---
name: skill-name
description: <What the user gets, in one sentence.> Use when <the situations and the words people type>. Not for <the nearest thing it is confused with>.
license: MIT
---

# Skill Name

<Two to four lines: the result, who does what, and what is never touched.>
Needs: <tools and versions, or leave this line out>.

## Rules

- <What must always or never happen>, because <what goes wrong otherwise>.

## Inputs

| Input | Meaning | Default |
| --- | --- | --- |
| `<word>` | <what it changes> | <what happens when it is not given> |

## Setup

- `WORK`: <the folder this run writes to>.

## Steps

When a step sends you to a file, read all of it, or all of the section it names, before you
go on, unless you have read it since the conversation was last compacted. When it names a
condition, read the file only if the condition holds. After a compaction, first read again
what Setup and the current step name, on the same conditions.
<Leave this paragraph out when the skill has no `references/` files. With files but no Steps,
start Read More with: "Read a file in full when its condition holds. After a compaction,
read it again if the condition still holds.">

<Only if there is a limit: how often to fix and check again, and what to do after that.>

1. **<Verb and object>.** <What to do, short enough to act on.>
   Done when: <something you can see or run>.
2. **<Verb and object>.** Read `references/<step-topic>.md`.
   <One line on what this step produces.> If <condition>, read `references/<case>.md`.
   <Otherwise: what to do instead, if anything.>
   Done when: <something you can see or run>.

## Report Format

<The exact shape, as a filled-in example rather than a description.>

## Gotchas

- <What you will see>: <what it really means, and what to do>.

## Read More

- `references/<other-topic>.md`: read it when <a condition you can observe>.
````

## How To Write Each Part

Write only what Claude would get wrong without it. Use one word for one thing, forward
slashes in paths, full names for connector tools (`Server:tool`), and no facts that go out
of date.

**Name.** Lowercase letters, numbers and single hyphens, at most 64 characters, the same
as the folder, without `claude` or `anthropic` in it.

**Description.** Claude picks a skill from this text alone, so the words users type
belong here and not in the body. Write it in the third person, main use first, in at
most 1,024 characters, without XML tags. Say what the user gets, not how the steps go: a
summary of the steps invites Claude to follow the summary and skip the skill. A colon
followed by a space breaks the header unless the whole text is in quotes.

**Other settings at the top.** Keep any the skill already has. Add
`disable-model-invocation: true` when only the user should ever start the skill.

**Purpose.** What a new colleague needs before the first step. No history, no selling. An
opening that is moved from an older skill keeps its length.

**Rules.** What holds in more than one step, or does real harm if it is forgotten.
Everything else goes in its step. Give the reason, because Claude then applies the rule
to cases it does not name. In a guideline skill, group the rules under `###` topics and
show a good and a bad example where a topic asks for judgment.

**Inputs.** One input can be a single line instead of a table. `$ARGUMENTS` goes here.

**Setup.** Paths, names and procedures that several steps use, each explained once. When
one is long, or belongs to a mode, it gets a file, and Setup says when to read it.

**Steps.** Each one ends with a check, unless it is one command whose own result is the
check. "Done when the tests pass" can be checked; "when it looks right" cannot. Give
each step a name that stays true as it grows. Cover every way the step can end, an early
end of the run included, so that Claude is never stuck on a check that cannot pass. Give
exact commands where a mistake is costly, and a goal where several ways work. Offer one
default, and name another only with the case that needs it. A step that is hard to undo
first writes its plan to a file and checks it. A long step can be a `### 2. Verb And
Object` heading instead of a list item.

**Report Format.** Claude copies an example more faithfully than a description of one.

**Gotchas.** Facts that go against what anyone would assume. A mistake you had to
correct during a run usually belongs here.

**Read More.** Only for files that Setup and the steps do not name. Say when to open
each one: "when the script exits with 3", never "for more details".

## Splitting A Long Skill

**The limit: `SKILL.md` is at most 16,000 characters and 500 lines.** When a long
conversation is compacted, Claude Code keeps only the first 5,000 tokens of each skill,
roughly 20,000 characters, and can drop an older skill completely. The limit is lower
because text full of paths and code takes more tokens.

Past 14,000 characters, move text out in this order until about 12,000 are left. That
leaves room to grow. When all that is left is needed in every run, under 14,000 is enough:

1. **What only a subagent reads.** The step passes it the file's path, or the
   filled-in text when the file has blanks.
2. **What only some runs need:** a mode, a platform, a rare failure.
3. **Long examples, templates and shared procedures.**
4. **The detail of the longest steps**, one file per step, or per group of steps that
   always run together. In a guideline skill, one file per topic.

In a job skill, Rules and Gotchas stay in `SKILL.md`: Claude cannot look up a surprise
it does not see coming. Only a gotcha with an exact sign, such as an error text or an
exit code, can move. A long procedure inside a rule moves to the file of its step, and the
rule itself stays. The details of an input can move the same way. A procedure that
nearly every step uses stays in Setup as long as it fits, even when it is long.

Rules for the files:

- When a file is read only on a condition, the step also says what to do when the
  condition does not hold, because nobody sees that line inside a file that stays
  closed. When it is not certain that a run can do without a file, the step always reads
  it.
- Every step that needs a file names it, also when an earlier step did or the step only
  goes back to use a part of it, unless Setup names it for the whole run.
- Every file in `references/` is named in `SKILL.md`, or its folder is, for a set of
  templates. A script may be named in the file of its step. Files that only a script or
  another app uses stay where they are and need no mention.
- Paths used in commands and prompts get a short name in Setup, such as "`SCRIPTS`: this
  skill's `scripts` folder", and the files use that name. A subagent or a script gets
  the full path.
- What Claude Code fills in works only in `SKILL.md`, never in the other files:
  `${CLAUDE_...}` names, `$ARGUMENTS`, the skill's own named arguments, and lines that run
  a command with an exclamation mark. A skill meant for other apps too does without them.
- Shell or awk code with `$0` or `$1` goes in a script or a reference file. In `SKILL.md`
  Claude Code can replace it with what the user typed, unless it is written `\$1`.
- The file name says what is inside: `fixing.md`, not `step-3.md` or `details.md`.
- A file over 100 lines starts with a list of its sections, right under the title or under a
  heading "Contents", "Sections" or "Table Of Contents". A file over 16,000 characters
  is split like `SKILL.md`: by step, by case or by topic.
- All files sit directly in `references/`, however many there are. Only a set of templates
  gets its own folder.

Subagents and long runs:

- A subagent sees neither the conversation nor the skill. When a rule binds it and its
  own agent file does not already say so, its prompt includes the rule.
- A long run keeps its progress in a file, and Setup says where, so that a compaction does
  not lose the step.
- When Claude writes that file itself, and no script or subagent reads it, it starts
  with this line: "If the skill's text is gone, load the skill again, or ask the user
  to. Do not open `SKILL.md` as a file, where path names are not filled in."

## How A Skill Grows

Most changes add one thing. It goes here:

| What Came Up | Where It Goes |
| --- | --- |
| A mistake with one right answer | a script and its test; the text that explained it goes |
| A mistake of judgment in one step | that step, or its file |
| The same mistake in several steps | Rules |
| A tool that behaves in a way nobody expects | Gotchas |
| A mistake a script can find but not settle | the check in a script, the choice in the step |
| Something new the user can type | a row in Inputs, and what it changes in the step, or in a file once it is longer than a paragraph |
| A new case, platform or kind of file | the step that meets it, or a file once it is longer than a paragraph |
| A new stage of the work | a new step. Inside an entry that covers several steps: a new section in its file, and the entry's "Done when" covers it |
| What one user likes | the settings file that Setup names, or else that user's own `CLAUDE.md`. In a skill made for one person: the skill |
| A job people ask for in other words | a new skill |

For every change:

1. **Start from something real:** something the user asked for, a run that went wrong, a
   correction, a failed test. Do not add a rule for a problem nobody has seen.
2. **For a mistake, look for the line that should have prevented it,** and make that
   line clearer or wider. Add a new one only when none covers the case. Each rule stands
   in one place.
3. **Keep the case.** The mistake becomes a script test, or a task to run the skill on.
   The next change to that part runs it again.
4. **Keep room.** When the change takes `SKILL.md` past 14,000 characters, the same pull
   request splits it, as [above](#splitting-a-long-skill).
5. **Say why in the commit message.** The skill itself holds no history.

**What others rely on stays the same:** the skill's name, its inputs, what its report
already holds, and any file another skill reads. Adding to them is fine. Removing one is
the owner's decision. A new input gets a default that keeps today's behavior. Files and
documents call a step by its name, not its number, so that a new step can go in between.
Where old numbers are kept, the new step takes the next letter, such as "10b".

**A skill also gets shorter.** When a new model comes, or the limit is near, look for
rules that no longer seem needed. One goes only after a task that would break it has
passed without it. A rule that prevents harm stays, whatever the tests say.

## Scripts

Write a script when the work must be exact, or when runs keep writing the same code
again. It is run, not read, unless the step says otherwise. It prints a short result, its
errors say what to do next, and its tests sit outside the skill's folder.

## Testing A Skill

Use three tasks, each in a fresh session: a normal request in a user's own words, without
the skill's name; the hardest path; and a request the skill should not answer. Mistakes
found later add their own. The list is kept in `tests/<skill-name>/tasks.md`, next to the
script tests.

- **A new skill:** run them without the skill first. What goes wrong there is what the
  skill has to say, and nothing more.
- **A moved skill:** run all of them with the old and the new version.
- **A changed skill:** run the tasks the change touches, old against new. A
  change that leaves the meaning the same needs no run.

Look at the result, at which files were opened, and at which were skipped. Test on
the model that runs the skill most, and on the others when it is new or moved.

A test is a real run. Use a throwaway repository, file or account, and ask the user
before a test that posts, uploads, deletes or costs money.

## Moving An Existing Skill

Follow [moving-a-skill.md](moving-a-skill.md): move the text without rewording it, prove
that nothing was lost, and shorten it later.

Every skill is moved, also one that is short enough already: rules that come first, steps
that can be checked and one fixed order help at any size. Each skill moves in a change of
its own. The ones over the limit go first, then the rest. Until a skill has moved, move it
before you add or remove a step, a rule or an input. A change that
leaves the meaning the same goes straight in.

## Checklist

`python tools/check_skills.py <folder>`, run from a copy of this repository, checks these on any
skill. CI runs it on every skill here:

- [ ] The name and the description follow the limits above
- [ ] `SKILL.md` is at most 16,000 characters and 500 lines, with a warning from 14,000
- [ ] Every file in `references/` is at most 16,000 characters, and starts with a list of
      its sections when it is over 100 lines
- [ ] There is a purpose under the title, the sections are in the fixed order, and there
      are no others
- [ ] The paragraph about reading files is there when the skill has any
- [ ] Every file in `references/`, or its folder, is named in `SKILL.md`, and every
      `references/`, `scripts/` or `assets/` path it names exists
- [ ] No `${CLAUDE_...}`, `$ARGUMENTS` or named argument in `references/`

A reader checks the finished skill against How To Write Each Part, and that the three
tasks were run.
