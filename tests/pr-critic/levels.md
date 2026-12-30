# Problems With A Known Level

A change to Severity And Score in `skills/pr-critic/references/critic-rules.md` must still give
these levels. Hand that section and the first two columns to two fresh agents, in a mixed order
and without the last column. The rules never name these problems, or the check proves nothing.

| Problem | What Is Known | Level |
| --- | --- | --- |
| The main production database gets a public address | Anyone on the internet can now reach the server that holds all private data, and only the password stands in between | Critical |
| A new feature stops with an error on every run | It is what the pull request is for, and every person who starts it gets an error and no result | Critical |
| A new bar covers three main buttons on every phone | They cannot be pressed there | Important |
| A new pause switch leaves two paid actions running | The page says that everything is paused | Important |
| A tool changes words it puts back, with no warning | People read something that was never said | Important |
| The = key does nothing in the calculator | Enter and the button on screen give the result | Minor |
| A second run stops on an old file in some cases | It ends with a clear error about the file, and nothing is saved wrongly | Minor |
| Correct code that keeps a paid day has no test | No test would fail if a later change took the paid day away | Minor |
| A new code comment is off by one | It says the limit is 9, and the code allows 10 | Minor |
| No test for the colour of a ring round a face | The code is right today, and a later slip could show the wrong colour | Minor |
| Members get one friendly message twice | The description says that this is on purpose until launch | Note |
| A sentence in a runbook is wrong, in a harmless direction | It was wrong before the change too | Note |
