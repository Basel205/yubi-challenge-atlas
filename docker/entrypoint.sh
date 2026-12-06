#!/bin/sh
# Container entrypoint: run `atlas` as an unprivileged user that can write the results mount.
#
# A bind-mounted results directory keeps its host owner and mode. On Linux that is either
# the host user (mode 755) or root, when Docker creates a missing host path. A fixed uid
# such as 10001 can write neither, so the container would fail before the run starts.
#
# The image therefore starts as root only to choose the user, then drops privileges with
# setpriv before any ATLAS code runs. Order of preference:
#   1. atlas (uid 10001), when it can write the directory (the image's own directory, a
#      named volume, Docker Desktop bind mounts);
#   2. the directory's owner, when that is not root (a Linux host user's directory: the
#      evidence files then belong to that host user);
#   3. atlas, after taking ownership of a root-owned directory (a host path Docker created).
# Otherwise it exits 3 with the reason. It never runs ATLAS as root. Started with --user,
# the container is already unprivileged and runs atlas directly.
set -eu

OUT_DIR=/app/results
ATLAS_UID=10001
ATLAS_GID=10001

if [ "$(id -u)" != "0" ]; then
  exec atlas "$@"
fi

can_write() {
  setpriv --reuid="$1" --regid="$2" --clear-groups -- test -w "$OUT_DIR"
}

uid=$ATLAS_UID
gid=$ATLAS_GID
if ! can_write "$uid" "$gid"; then
  owner_uid=$(stat -c %u "$OUT_DIR")
  owner_gid=$(stat -c %g "$OUT_DIR")
  if [ "$owner_uid" != "0" ] && can_write "$owner_uid" "$owner_gid"; then
    uid=$owner_uid
    gid=$owner_gid
  elif [ "$owner_uid" = "0" ] && chown "$ATLAS_UID:$ATLAS_GID" "$OUT_DIR" 2>/dev/null \
      && can_write "$uid" "$gid"; then
    :
  else
    echo "output error: no unprivileged user can write $OUT_DIR" \
      "(owner $owner_uid:$owner_gid, mode $(stat -c %a "$OUT_DIR"));" \
      "mount a directory you own, or pass --user UID:GID" >&2
    exit 3
  fi
fi

if [ "$uid" != "$ATLAS_UID" ]; then
  # A host uid has no home directory in the image.
  HOME=/tmp
  export HOME
fi
exec setpriv --reuid="$uid" --regid="$gid" --clear-groups -- atlas "$@"
