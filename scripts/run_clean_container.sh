#!/usr/bin/env bash
# Clean-container run (spec 12.4): clone into a temporary directory, build the image, run the
# default container command (run-all with the golden hash check), and print the timings.
#
# Usage: scripts/run_clean_container.sh [REPO] [REF]
#   REPO  path or URL to clone (default: this repository)
#   REF   commit, branch or tag to check out (default: HEAD of REPO)
# Env:    ATLAS_RESULTS_VOLUME=1 writes results to a Docker named volume instead of a bind
#         mount (bind mounts on Docker Desktop for Windows are much slower to write).
set -euo pipefail

REPO="${1:-$(git rev-parse --show-toplevel)}"
REF="${2:-HEAD}"
WORK="$(mktemp -d)"
TAG="atlas:clean-$$"
trap 'rm -rf "$WORK"; docker image rm -f "$TAG" >/dev/null 2>&1 || true' EXIT

now() { date +%s.%N; }
elapsed() { awk -v a="$1" -v b="$2" 'BEGIN { printf "%.1f", b - a }'; }

git clone --quiet "$REPO" "$WORK/repo"
git -C "$WORK/repo" checkout --quiet "$REF"
COMMIT="$(git -C "$WORK/repo" rev-parse HEAD)"
echo "commit: $COMMIT"

t0="$(now)"
docker build --quiet -t "$TAG" "$WORK/repo" >/dev/null
t1="$(now)"

mkdir -p "$WORK/results"
if [[ "${ATLAS_RESULTS_VOLUME:-0}" == "1" ]]; then
  VOL="atlas-clean-$$"
  MOUNT=(-v "$VOL:/app/results")
else
  # Same mount as `make run`: a directory owned by the invoking user with its default mode.
  MOUNT=(-v "$WORK/results:/app/results")
fi
set +e
MSYS_NO_PATHCONV=1 docker run --rm --network none "${MOUNT[@]}" "$TAG" | tee "$WORK/run.log"
STATUS=${PIPESTATUS[0]}
set -e
t2="$(now)"
if [[ "${ATLAS_RESULTS_VOLUME:-0}" == "1" ]]; then
  docker volume rm -f "$VOL" >/dev/null 2>&1 || true
fi

echo "---"
echo "build_seconds: $(elapsed "$t0" "$t1")"
echo "container_run_seconds: $(elapsed "$t1" "$t2")"
echo "total_seconds: $(elapsed "$t0" "$t2")"
echo "golden: $(grep -o 'golden hash: [A-Z]*' "$WORK/run.log" || echo 'not reported')"
echo "exit_code: $STATUS"
exit "$STATUS"
