#!/bin/sh
# Fix one bug-hub report with Codex, non-interactively, from anywhere inside the repository:
#
#   sh /path/to/cli/agents/codex/run.sh 42      # report 42
#   sh /path/to/cli/agents/codex/run.sh         # the next one (`bugs next`)
#   COMMIT=1 sh /path/to/cli/agents/codex/run.sh 42   # let Codex commit itself
#
# The command it runs (Codex 0.17x):
#   codex exec --sandbox workspace-write -c sandbox_workspace_write.network_access=true -C <repo root> "<bughub-fix.md>"
#
# - workspace-write: Codex edits only this repository.
# - network_access=true: the `bugs` CLI has to reach the hub (pull the report, close it).
# - In that sandbox `.git` is read-only, so Codex cannot commit: it fixes, runs the tests, writes `git diff > fix.patch`
#   and closes the report with `bugs fixed <id> --patch fix.patch --note "…"`. You review, `git apply`, commit.
#   COMMIT=1 adds `.git` to the writable roots so Codex commits and closes with `--commit` instead.
set -e
ROOT="$(git rev-parse --show-toplevel)"
HERE="$(cd "$(dirname "$0")" && pwd)"
ID="${1:-}"
# the prompt without its front matter, with the id in place of $ARGUMENTS
PROMPT="$(awk 'n >= 2 { print } /^---$/ { n++ }' "$HERE/bughub-fix.md" | sed "s/\\\$ARGUMENTS/$ID/g")"
if [ -n "$COMMIT" ]; then
  exec codex exec --sandbox workspace-write -c sandbox_workspace_write.network_access=true \
    -c "sandbox_workspace_write.writable_roots=[\"$ROOT/.git\"]" -C "$ROOT" "$PROMPT"
fi
exec codex exec --sandbox workspace-write -c sandbox_workspace_write.network_access=true -C "$ROOT" "$PROMPT"
