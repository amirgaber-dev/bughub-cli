#!/bin/sh
# Publish this folder (cli/ of the hub) as the public repository github.com/amirgaber-dev/bughub-cli.
# cli/ is the one source: the hub runs it from here (cli/bugs), developers install it from that repository with pip.
#
#   sh cli/publish.sh            # push the current cli/ to the public repository's main
#   sh cli/publish.sh v1.0.1     # and tag it (the tag must match bughub_cli.VERSION)
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="${BUGHUB_CLI_REPO:-https://github.com/amirgaber-dev/bughub-cli.git}"
TAG="${1:-}"
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$HERE/bughub_cli/__init__.py")"
if [ -n "$TAG" ] && [ "$TAG" != "v$VERSION" ]; then
  echo "tag $TAG does not match VERSION $VERSION in bughub_cli/__init__.py" >&2
  exit 1
fi
WORK="$(mktemp -d)"
git clone -q "$REPO" "$WORK/repo" 2>/dev/null || { mkdir -p "$WORK/repo"; git -C "$WORK/repo" init -q -b main; git -C "$WORK/repo" remote add origin "$REPO"; }
# the repository is exactly what git tracks in cli/ (nothing untracked, no caches)
git -C "$WORK/repo" rm -rq --ignore-unmatch . >/dev/null
PREFIX="$(git -C "$HERE" rev-parse --show-prefix)"
# from the top of the repository: in a subfolder, git archive keeps only that subfolder's paths of the tree
git -C "$(git -C "$HERE" rev-parse --show-toplevel)" archive "HEAD:${PREFIX%/}" | tar -x -C "$WORK/repo"
cd "$WORK/repo"
git add -A
if git rev-parse -q --verify HEAD >/dev/null && git diff --cached --quiet; then
  echo "nothing new to publish"
else
  git -c user.name="Amir Gaber" -c user.email="amirgaber-dev@users.noreply.github.com" commit -q -m "bugs $VERSION"
fi
git push -q origin HEAD:main
if [ -n "$TAG" ]; then
  git tag -f "$TAG" >/dev/null
  git push -q origin "$TAG"
fi
echo "published $(git rev-parse --short HEAD) to $REPO${TAG:+ ($TAG)}"
