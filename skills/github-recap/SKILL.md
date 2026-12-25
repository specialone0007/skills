---
name: github-recap
description: Makes a "my year on GitHub" recap video for the signed-in GitHub account - a 1080x1350 MP4 of about two minutes, with animated cards for contributions, streaks, busiest hours, top repos, languages, pull requests and code review, set to a generated soundtrack. Every number comes from GitHub only, through the gh CLI. Use when the user asks for a GitHub recap, a year-in-review or "wrapped" video of their GitHub activity, or says github-recap. Not for another person's account, for a single repository's stats, or for editing an existing video.
license: MIT
---

# GitHub Recap

Turns one year of the signed-in account's GitHub activity into a short video. The bundled scripts
do all the work; your part is the questions, the preview loop and reporting.

## Rules

- Every number on screen comes from GitHub through `gather.py`. Never type, round, guess or "fix" a
  stat by hand, and never add one from anywhere else.
- Only the signed-in account. If the user asks for someone else's recap, say it works only for the
  account `gh` is signed in to.
- Install nothing yourself. Missing tools are listed with their install command and the user
  installs them.
- Private repo names stay hidden unless the user chose to show them.
- Run anything slow (gather, render) in the background and keep the user posted only when a step
  ends or fails.

## Setup

- `SCRIPTS`: this skill's `scripts` folder.
- `FOLDER`: `github-recap-<year>` inside the current working folder; it holds the answers, the
  stats, the preview and the videos.
- `python` in the commands: `python3` on macOS and Linux.

## Steps

### 1. Check The Tools

```
python SCRIPTS/check.py
```

It prints JSON. If `ok` is false, show each `missing` item as its tool, why it is needed and the
`fix` command, then stop. Show any `warnings` in one line each and go on. Keep `account` and `time_zone` for the next step.

Done when: `ok` is true. If something is missing, the run ends with the list.

### 2. Ask

Start with one line, not a question: "Recap for **<account>**, times in **<time_zone>**. Say if
either is wrong." If the user names a different zone, it must be an IANA name such as
`America/New_York`, never a fixed offset.

Before asking, list the repos for the likely year so the third question can name them:

```
python SCRIPTS/gather.py --list-repos <year>
```

Skip any question the user already answered in their request. Ask the rest with AskUserQuestion,
in two dialogs, options in this order with the first marked "(Recommended)":

Dialog 1

1. **Year** - which year to recap. Options: this year (Recommended); last year. From 1 to 31
   January, last year is the recommended one and comes first.
2. **Private repo names** - "Show private repo names?" Options: Hide them (Recommended) - shown as
   "and 3 private repos"; Show all; Let me pick after the preview.
3. **Leave repos out** - "Leave any repos out of the numbers?" Options: No, count everything
   (Recommended); Yes, I'll type the names. Name a few repos from the list in the question so the
   user sees what counts. Forks are always left out and are not asked about. When they type names,
   tell them the contribution total and the streak still count those repos: GitHub's calendar cannot
   leave one out.

Dialog 2

4. **Soundtrack** - Options: Calm and warm (Recommended); Bright - same beat and effects in a major
   key; No music - only the chimes and number sounds. All are 128 BPM and made on the computer.
5. **Colour theme** - Options: Classic (Recommended) - a different colour per card; Light; GitHub
   green. Only colours change; layout and motion stay the same.

Write `FOLDER/recap.json`:

```json
{"year": 2026, "tz": "Europe/Istanbul", "exclude": [], "names": "hide",
 "soundtrack": "calm", "theme": "classic"}
```

- `names`: `"hide"`, `"show"`, or a list of private repo names to show. "Let me pick" starts as
  `"hide"` and is settled in step 4.
- `soundtrack`: `calm`, `bright` or `none`. `theme`: `classic`, `light` or `green`.
- `exclude`: repo names (or `owner/name`) to leave out of the commit, pull request, review, repo and
  release numbers. GitHub's contribution calendar cannot leave a repo out, so the contribution, streak and
  day counts still include them.

Done when: `FOLDER/recap.json` holds this run's answer to each of the five questions.

### 3. Gather The Stats

```
python SCRIPTS/gather.py FOLDER
```

Run it in the background: a busy account takes several minutes (it reads every commit and the files
of every merged pull request). It writes `FOLDER/stats.json` and prints a summary. If the summary
has `notes`, pass each on to the user in one line:
- a partial card and why: the rate limit, or the search's 1,000 pull request cap;
- too many repos left out for GitHub search, so the pull request and code review cards still count
  them;
- a name to leave out that matched no repo. Ask whether it was a typo; if they give the right name,
  fix `exclude` in `recap.json` and run gather again.

Exit code 1 means `gh` failed; show its message.

Done when: the summary is printed, each of its `notes` was passed on, and a name that matched no
repo is settled. After exit code 1, go on only once the cause is fixed (for an unknown time zone,
`tz` in `recap.json`) and gather has run again; if it cannot be fixed now, the run ends with the
message.

### 4. Preview And Approve

```
node SCRIPTS/record.mjs preview FOLDER
```

It saves one still per card as a contact sheet, `FOLDER/preview.png`, in a few seconds. Show the
sheet to the user (open it, or send it as a file). If they answered "Let me pick" in step 2
and have not picked yet, do **Change repo names** below first. Then ask one question: "Render the
video?"
Options: Render it (Recommended); Change theme; Change repo names.

- **Change theme**: ask the theme question again, update `recap.json`, run the preview again.
- **Change repo names**: list the private repos from `stats.json` `top_repos` and ask which to show
  (multiSelect, or typed names when there are more than four). Write them as the `names` list, run
  the preview again.
- Anything else the user wants changed that the data does not support (a different number, a card
  of their own): say the cards show only what GitHub reports.

No step here fetches from GitHub again; each loop takes seconds.

Done when: the user chose to render. If they do not want the video, or no preview can be made, the
run ends here; say where the files are that were written.

### 5. Render

```
node SCRIPTS/record.mjs render FOLDER
```

Run it in the background; at 60 fps it takes 15 to 40 minutes, depending on the computer, and logs an estimate every few
hundred frames. Send one note when it ends. If the user is in a hurry, `render FOLDER 30` halves the
time with less smooth motion.

Done when: the command exited with 0. If it failed and a gotcha names the fix, apply it and render
again; otherwise report the error, and the run ends here. A video from an earlier run may still be
in `FOLDER` then: do not hand that one over.

### 6. Hand Over

Report as in Report Format.

Done when: the report is sent.

## Report Format

Tell the user, with full paths:

- `FOLDER/github-recap-<year>.mp4` - the video.
- `FOLDER/github-recap-<year>-silent.mp4` - the same video without sound.
- `FOLDER/stats.json` - every number on screen.

Then one line: to change the soundtrack later, set `soundtrack` in `recap.json` and run
`node SCRIPTS/record.mjs music FOLDER`; it takes under a minute and needs no browser. The `work`
folder can be deleted.

## Gotchas

- `check.py` says private repos are missing: the fix is `gh auth refresh -s repo,read:org`.
- `record.mjs` cannot find a browser: set `CHROME_PATH` to Chrome, Chromium or Edge.
- `record.mjs` uses `python` (Windows) or `python3`; set `RECAP_PYTHON` to another one.
- A page error during preview or render is printed with its message; report it as is.
