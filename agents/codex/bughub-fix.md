---
description: Fix a tester's bug report from the bug hub (bugs CLI), test first, and close it.
argument-hint: "[report id, or empty for the next one]"
---
Fix one bug report from the bug hub in this repository. The `bugs` CLI is the interface; the project's defaults are
in `.bughub.json` (made by `bugs init`).

1. Get the report: `bugs pull --id=$ARGUMENTS` when an id is given, else `bugs next`. It writes `bugs/<id>/`.
2. Read `bugs/<id>/REPORT.md` whole, then follow `bugs/<id>/FIX.md` step by step. `report.json` has every raw value;
   `images/` and `frames/` are the tester's pictures.
3. Reproduce it with a failing test first, fix the cause, run the project's tests until they all pass, commit.
   If you cannot commit (your sandbox keeps `.git` read-only), do not stop: write the change with
   `git diff > fix.patch` (new files too: `git add -N <file>` first) and close with `--patch fix.patch` below; the
   developer reviews and commits it.
4. Close it with `bugs fixed <id> --commit=<sha> --note="<what was wrong and what changed>"`, or without a commit
   `bugs fixed <id> --patch fix.patch --note="…"`. If the cause is in
   another part: `bugs transfer` / `bugs request`. If you cannot reproduce it: `bugs reply <id> --body="<one question>"`
   and stop.

Never commit the `bugs/` folder (the tester's data). Never push unless the project's own rules say so.
