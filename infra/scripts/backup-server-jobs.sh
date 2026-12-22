#!/usr/bin/env bash
set -u
# Run independent backup sets even if one of them fails, preserving a failed status.
readonly SCRIPTS_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
status=0
/usr/bin/flock /run/lock/edabalans-site-recovery.lock /usr/bin/python3 "${SCRIPTS_DIR}/backup-server-point.py" --prune-shared || status=$?
/usr/bin/python3 "${SCRIPTS_DIR}/backup-private-restic.py" --apply-retention || status=$?
exit "$status"
