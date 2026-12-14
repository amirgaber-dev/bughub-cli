# `bugs`: the bug hub from the terminal

The developer's side of the bug hub, for people and for AI agents (Codex, Claude Code, Cursor, Gemini CLI…).
One Python package, standard library only. Works on Windows, macOS and Linux with Python 3.8 or newer.

## Install

```sh
pip install git+https://github.com/amirgaber-dev/bughub-cli
bugs --version
```

It needs Python 3 and `git`. Use `pip3` (or `python3 -m pip`) if `pip` is Python 2 on your machine.

**Windows:**

1. Install Python from [python.org](https://www.python.org/downloads/) and tick **«Add python.exe to PATH»** on the
   installer's first screen. Install [Git for Windows](https://git-scm.com/download/win) too.
2. Open a new PowerShell or Command Prompt window and run:

   ```powershell
   py -m pip install git+https://github.com/amirgaber-dev/bughub-cli
   bugs --version
   ```

3. If Windows says `bugs` is not recognized, pip's `Scripts` folder is not on `PATH`: run
   `py -m bughub_cli --version` instead, or add the folder that pip named in its warning to `PATH`.

Arabic titles show correctly: the CLI always writes UTF-8, whatever the console's code page. Your key is kept in
`%USERPROFILE%\.bughub` on Windows and `~/.bughub` elsewhere.

To update: `pip install --upgrade git+https://github.com/amirgaber-dev/bughub-cli`.

## Sign in once

Copy your personal key from the hub: **«حسابي» / My account → «مفتاح أداة bugs» / Key of the bugs tool**. Then:

```sh
bugs login --url=https://your-hub.example.com --key=bh_…
```

It prints your name and the projects and parts you work on. The key never goes into a project.

## In each repository

```sh
cd your-project
bugs init --project=<slug> --part=<part> [--test="<your test command>"]
```

`init` writes `.bughub.json` (project, part, test command, output folder; never the key), a «Bug reports» section in
`AGENTS.md` (read by Codex and most agents; between `<!-- bughub:start -->` markers, so running it again updates it),
a pointer line in `CLAUDE.md` when that file exists, and `/bugs/` in `.gitignore`.

## The fix loop

```sh
bugs next                  # the most urgent open report that is AI-ready, pulled into bugs/<id>/
bugs next --any            # the most urgent one even if it is not AI-ready
bugs pull --id=42          # one report
bugs pull                  # every open report of your part
bugs pull --part=all       # every open report of every part you have in the project
bugs fixed 42 --commit=<sha> --note="what was wrong and what changed"
```

`bugs/<id>/` holds:

| File | What |
| --- | --- |
| `REPORT.md` | everything in Markdown: the tester's words, build and commit, screen, the timeline (requests joined with the server's side), failed requests in full, `curl` replay lines, server log, images |
| `FIX.md` | the steps for this report: read, open the code at the report's commit, failing test first, fix, run the tests, commit, `bugs fixed` |
| `report.json` | the same, every raw value |
| `screen_tree.json` | the screen's outline, when the app sent one |
| `images/`, `frames/`, `files/` | the tester's pictures, video frames, other files |

More:

```sh
bugs fixed 42 --patch=fix.patch --note="…"     # when you may not commit: the patch is stored with the report
bugs fixed 42 --commit=<sha> --awaiting        # fixed, waits for the next release («في النسخة القادمة»)
bugs fixed 42 --commit=<sha> --group           # also the open reports of the same bug
bugs transfer 42 --to=backend --note="…"       # the cause is in another part
bugs request 42 --to=backend --note="…"        # another part does its share; the report returns to you
bugs reply 42 --body="…"                       # a message to the tester
bugs timeline 42                               # the report's timeline as text
bugs open 42                                   # the report in the browser
bugs released --project=<slug> --part=<part>   # a release went out: its reports become fixed
```

`bugs <command> -h` shows every option.

## AI agents

Both wrappers only call the CLI: nothing depends on one vendor. Take them from this repository (`agents/`).

- **Codex:** copy `agents/codex/bughub-fix.md` to `~/.codex/prompts/`, then `/bughub-fix 42`. Non-interactively
  (macOS, Linux, or Git Bash on Windows): `sh agents/codex/run.sh 42`. In Codex's sandbox `.git` is read-only, so Codex
  fixes, tests, writes `git diff > fix.patch` and closes with `bugs fixed 42 --patch fix.patch --note "…"`; you review,
  `git apply` and commit. `COMMIT=1 sh agents/codex/run.sh 42` lets Codex commit itself.
- **Claude Code:** copy `agents/claude/` to `~/.claude/skills/bughub-fix/`, then ask it to fix report 42.

### MCP server

`bugs mcp` is a stdio MCP server with `list_reports`, `next_report`, `get_report`, `get_timeline`, `mark_fixed`,
`transfer`, `request_from_part`, `reply`. It runs in the project's folder (it reads `.bughub.json` there).

```sh
claude mcp add bughub -- bugs mcp
```

Codex, `~/.codex/config.toml`:

```toml
[mcp_servers.bughub]
command = "bugs"
args = ["mcp"]
```

Cursor, `.cursor/mcp.json`:

```json
{ "mcpServers": { "bughub": { "command": "bugs", "args": ["mcp"] } } }
```

## Settings

- `BUGHUB_CONFIG`: another file for the URL and key (default `~/.bughub`, `%USERPROFILE%\.bughub` on Windows).
- `BUGS_AGENT`: the agent's name, shown in the report's history (Claude Code, Codex, Cursor and Gemini CLI are found
  by themselves).

## Development

```sh
python -m unittest discover -s tests -v
```

The tests run the CLI against a small fake hub on `127.0.0.1`, in a console that is not UTF-8. CI runs them on
Ubuntu, macOS and Windows with Python 3.8 and 3.12.

## License

MIT.
