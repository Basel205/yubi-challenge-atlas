#!/usr/bin/env bash
# Pre-submission freeze check (spec 16). Read-only: it does not commit, tag or push.
# Fails unless the working tree is clean, SUBMISSION.md is within 800 words and the golden
# hash file exists; then prints the commit hash to put in SUBMISSION.md.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

if [[ -n "$(git status --porcelain)" ]]; then
  echo "working tree is not clean; commit or stash first" >&2
  git status --short >&2
  exit 1
fi
python scripts/check_submission_words.py SUBMISSION.md
test -s benchmarks/golden/sample_logical_hash.txt || { echo "golden hash file missing" >&2; exit 1; }

echo "branch: $(git rev-parse --abbrev-ref HEAD)"
echo "commit: $(git rev-parse HEAD)"
echo "short:  $(git rev-parse --short=12 HEAD)"
echo "golden: $(grep -v '^#' benchmarks/golden/sample_logical_hash.txt)"
echo "Next (by hand): run scripts/run_clean_container.sh on this commit, then tag and push."
