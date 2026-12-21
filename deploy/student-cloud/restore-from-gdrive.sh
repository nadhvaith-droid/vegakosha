#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Disaster-recovery script: restores VEGAKosha DB and vault from rclone:gdrive:Encrypted-Backups.
# Usage: sudo ./restore-from-gdrive.sh [snapshot_id|latest]
set -euo pipefail

SNAPSHOT="${1:-latest}"
RESTIC_REPO="${RESTIC_REPOSITORY:-rclone:gdrive:Encrypted-Backups}"
RESTIC_PASS_FILE="${RESTIC_PASSWORD_FILE:-/etc/kosha/restic.pass}"
DB_PATH="${KOSHA_DB_PATH:-/var/lib/kosha/kosha.db}"
VAULT_DIR="${KOSHA_DATA_DIR:-/var/lib/kosha/vault}"

export RESTIC_REPOSITORY="$RESTIC_REPO"
export RESTIC_PASSWORD_FILE="$RESTIC_PASS_FILE"

STAGE="$(mktemp -d /tmp/kosha-restore-XXXXXX)"
cleanup() { rm -rf "$STAGE"; }
trap cleanup EXIT

echo "Restoring snapshot '${SNAPSHOT}' from ${RESTIC_REPO} into ${STAGE}..."
restic restore "$SNAPSHOT" --target "$STAGE"

RESTORED_DB="$(find "$STAGE" -name "kosha.db" -type f | head -n 1)"
if [[ -z "$RESTORED_DB" ]]; then
  echo "ERROR: kosha.db not found in snapshot ${SNAPSHOT}" >&2
  exit 1
fi

INTEGRITY="$(sqlite3 "$RESTORED_DB" "PRAGMA integrity_check;")"
if [[ "$INTEGRITY" != "ok" ]]; then
  echo "ERROR: Restored DB failed integrity_check: $INTEGRITY" >&2
  exit 1
fi

echo "Stopping kosha service..."
systemctl stop kosha || true

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
if [[ -f "$DB_PATH" ]]; then
  cp "$DB_PATH" "${DB_PATH}.pre-restore.${STAMP}"
fi
rm -f "${DB_PATH}-wal" "${DB_PATH}-shm"

install -d -o kosha -g kosha "$(dirname "$DB_PATH")" "$VAULT_DIR"
cp "$RESTORED_DB" "$DB_PATH"

RESTORED_VAULT="$(find "$STAGE" -path "*/var/lib/kosha/vault" -type d | head -n 1)"
if [[ -n "$RESTORED_VAULT" ]]; then
  rsync -a --delete "$RESTORED_VAULT/" "$VAULT_DIR/"
fi

chown -R kosha:kosha "$(dirname "$DB_PATH")" "$VAULT_DIR"
echo "Starting kosha service..."
systemctl start kosha
echo "Restore complete and verified (snapshot: ${SNAPSHOT})."
