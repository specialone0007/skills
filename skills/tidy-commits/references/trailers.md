# Credit Lines

`Signed-off-by` and `Co-authored-by` lines of the original commits are never
lost silently. The script carries over the ones it can place on its own and
stops for the ones only the plan can place.

## Where A `Co-authored-by` Line Counts

Wherever it stands: in the last paragraph, above a `Fixes #12` line, indented,
in a list, quoted, in bold, in brackets inside a sentence, and in the subject
when it comes with an address. It also counts written `Co-authored by:` or
without the colon. `inspect` reports every line in the standard spelling, and
that is how the plan writes it. Lines on the user's own unpushed merge commits
count too. Other wordings (`Coauthored-by:`, `Co-author:`) are not read as
credit lines: keep them in the messages you write, like any other trailer.

- On every original commit (`onEvery` in `coauthors`): added to every new
  commit for you.
- On only some of them: write the line in the message of the new commit that
  holds that person's work. `apply` stops if a line is in no message.
- Leave a line out only when the user says so, by naming it in
  `"dropTrailers"` next to `commits` in the plan.

## Where A `Signed-off-by` Line Counts

As a sign-off where one closes a message: in the last paragraph, in a paragraph
of its own above it, or right under the last sentence. Those are reported in
`signoffs` and added to every new commit for you, at the end of the message.

A line that stands anywhere else is reported in `signoffsToPlace`. It may be a
real sign-off or only a quote, so it is yours to place like a co-author line:
keep it in the message of the new commit it belongs to, or name it in
`dropTrailers` when the user says so.

## Other Trailers

`Reviewed-by`, `Co-developed-by`, `Change-Id` and the like are not carried for
you. Keep them in the messages you write.
