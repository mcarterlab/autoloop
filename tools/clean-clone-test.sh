#!/usr/bin/env bash
# Pz — the clean-clone test. A repo you have never cloned and run is a hope, not a
# repo. This clones the given URL (default: this checkout's `origin`) into a fresh
# temporary directory, follows the README's install steps verbatim, runs the test
# suite (no model, no network) and runs the loop on an example — then says so.
#
#   tools/clean-clone-test.sh [git-url]
#
# It needs only git, python and a network for pip (or a warm pip cache).
set -euo pipefail

URL="${1:-$(git config --get remote.origin.url)}"
[ -n "$URL" ] || { echo "usage: clean-clone-test.sh <git-url>"; exit 2; }

WORK="$(mktemp -d "${TMPDIR:-/tmp}/clean-clone.XXXXXX")"
# Native programs (git) do not translate MSYS paths; hand them a native one.
NATIVE="$(cygpath -m "$WORK" 2>/dev/null || printf '%s' "$WORK")"
trap 'rm -rf "$WORK"' EXIT
echo "clean-clone test: $URL -> $WORK"

git clone --quiet "$URL" "$NATIVE/repo"
cd "$NATIVE/repo"
FILES="$(git ls-files | wc -l | tr -d ' ')"
echo "[1/4] cloned — HEAD $(git rev-parse --short HEAD), $FILES files"

# --- the README's install steps, verbatim -------------------------------------
python -m venv .venv
if [ -f .venv/Scripts/python.exe ]; then PY=".venv/Scripts/python.exe"; else PY=".venv/bin/python"; fi
"$PY" -m pip install --quiet --disable-pip-version-check -r requirements.txt
echo "[2/4] venv built, requirements installed"

# --- the suite: no model, no network ------------------------------------------
"$PY" -m unittest discover -s tests 2>&1 | grep -E '^(Ran|OK|FAILED)' | sed 's/^/      /'
echo "[3/4] test suite run"

# --- the loop, on an example, against the mock endpoint -----------------------
OUT="$("$PY" -m autoloop.watcher --root examples/feedback --mock examples/feedback/mock.py)"
echo "$OUT" | tail -2 | sed 's/^/      /'
echo "$OUT" | grep -q "2 task(s) run" \
  || { echo "FAILED: examples/feedback did not refuse then advance"; exit 1; }
echo "[4/4] the loop ran on examples/feedback (refused, re-ran, passed)"

echo "CLEAN-CLONE OK: clone, install, tests and an example all behave"
