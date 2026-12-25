#!/usr/bin/env bash
# Cleanup all isolated runtime systemd units and temp state for KF-199 Option C (n3w-kf199-exp-*).
# Never touches any product unit or production path.
set -euo pipefail

PREFIX="n3w-kf199-exp"
RUNTIME_DIR="/run/systemd/system"
EXP_TMP="/tmp/${PREFIX}"

SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  SUDO="sudo"
fi

for unit in \
  "${PREFIX}-recovery.timer" \
  "${PREFIX}-recovery.service" \
  "${PREFIX}-activate.service" \
  "${PREFIX}-ipc.service" \
  "${PREFIX}-ipc.socket"; do
  $SUDO systemctl stop "$unit" 2>/dev/null || true
  $SUDO systemctl reset-failed "$unit" 2>/dev/null || true
  $SUDO rm -f "${RUNTIME_DIR}/${unit}"
done

$SUDO systemctl daemon-reload
$SUDO rm -rf "${EXP_TMP}"
echo "CLEANUP_COMPLETE=true"
