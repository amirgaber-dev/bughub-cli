---
name: bughub-fix
description: Fix a tester's bug report from the bug hub through the `bugs` CLI (pull, reproduce with a failing test, fix, close). Use when asked to fix a bug report, «صلّح البلاغ», "bugs next", or a report number from the hub.
---
# Fix a bug-hub report

The `bugs` CLI is the interface (the same one Codex and other agents use); project defaults are in `.bughub.json`.

1. `bugs pull --id=<n>` for a given report, else `bugs next` (the most urgent AI-ready one). It writes `bugs/<id>/`.
2. Read `bugs/<id>/REPORT.md` whole, then do what `bugs/<id>/FIX.md` says, in order. `report.json` holds every raw
   value; `images/` and `frames/` are the tester's pictures (read them).
3. A failing test first, then the fix, then the project's tests (`.bughub.json` → `test`) until green, then commit.
4. `bugs fixed <id> --commit=<sha> --note="…"` (if you may not commit: `git diff > fix.patch`, then `--patch fix.patch` instead of `--commit`); another part's cause → `bugs transfer` / `bugs request`; missing
   information → `bugs reply <id> --body="…"` and stop.

With the MCP server instead of the shell: `claude mcp add bughub -- bugs mcp`, then the tools `next_report`,
`get_report`, `get_timeline`, `mark_fixed`, `transfer`, `request_from_part`, `reply`.
