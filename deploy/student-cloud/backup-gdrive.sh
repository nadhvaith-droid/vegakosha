#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# WAL-safe SQLite snapshot + encrypted restic backup to Google Drive (gdrive:Encrypted-Backups)
# + weekly Team-Shared-Releases sync + Admin > Health backup-status.json update.
set -euo pipefail

DB_PATH="${KOSHA_DB_PATH:-/var/lib/kosha/kosha.db}"
VAULT_DIR="${KOSHA_DATA_DIR:-/var/lib/kosha/vault}"
STATUS_FILE="${KOSHA_BACKUP_STATUS:-/var/lib/kosha/backup-status.json}"
RESTIC_REPO="${RESTIC_REPOSITORY:-rclone:gdrive:Encrypted-Backups}"
RESTIC_PASS_FILE="${RESTIC_PASSWORD_FILE:-/etc/kosha/restic.pass}"
RELEASES_REMOTE="${KOSHA_RELEASES_REMOTE:-gdrive:Team-Shared-Releases}"
RELEASES_LOCAL="${KOSHA_RELEASES_LOCAL:-/var/lib/kosha/releases-export}"

export RESTIC_REPOSITORY="$RESTIC_REPO"
export RESTIC_PASSWORD_FILE="$RESTIC_PASS_FILE"

TMP_DIR="$(mktemp -d /tmp/kosha-backup-XXXXXX)"
cleanup() { rm -rf "$TMP_DIR"; }
trap cleanup EXIT

write_status() {
  local ok="$1"
  local msg="$2"
  local ts
  ts="$(date -u +"%Y-%m-%dT%H:%M:%S+00:00")"
  local tmp_status="${STATUS_FILE}.tmp"
  cat > "$tmp_status" <<EOF
{"at":"${ts}","ok":${ok},"folder":"${RESTIC_REPO}","message":"${msg}"}
EOF
  mv "$tmp_status" "$STATUS_FILE"
}

on_err() {
  write_status false "Backup failed at line ${1:-?}; check journalctl -u kosha-backup.service"
}
trap 'on_err $LINENO' ERR

if [[ ! -f "$DB_PATH" ]]; then
  echo "Database not found at $DB_PATH" >&2
  exit 1
fi

# 1. WAL-safe online SQLite snapshot + integrity check
SNAP_DB="$TMP_DIR/kosha.db"
sqlite3 "$DB_PATH" ".timeout 15000" ".backup '$SNAP_DB'"
INTEGRITY="$(sqlite3 "$SNAP_DB" "PRAGMA integrity_check;")"
if [[ "$INTEGRITY" != "ok" ]]; then
  echo "SQLite integrity check failed: $INTEGRITY" >&2
  exit 1
fi

# 2. Initialize restic repo on first run if needed
if ! restic snapshots >/dev/null 2>&1; then
  restic init
fi

# 3. Encrypted incremental backup of DB snapshot + hot vault + /etc/kosha/kosha.env
BACKUP_PATHS=("$SNAP_DB" "$VAULT_DIR")
[[ -f /etc/kosha/kosha.env ]] && BACKUP_PATHS+=("/etc/kosha/kosha.env")

restic backup "${BACKUP_PATHS[@]}" \
  --tag vegakosha \
  --exclude "$VAULT_DIR/work"

# 4. Retention policy (48 two-hourly, 14 daily, 8 weekly, 6 monthly)
restic forget \
  --keep-last 48 \
  --keep-daily 14 \
  --keep-weekly 8 \
  --keep-monthly 6 \
  --prune

# 5. Weekly readable Team-Shared-Releases sync (Sundays, 02:00-03:59 UTC)
DOW="$(date -u +%u)"
HOUR="$(date -u +%H)"
if [[ "$DOW" == "7" && ( "$HOUR" == "02" || "$HOUR" == "03" ) && -d "$RELEASES_LOCAL" ]]; then
  rclone sync "$RELEASES_LOCAL" "$RELEASES_REMOTE" --transfers 2 --checkers 4
fi

write_status true "Encrypted restic backup verified and pruned (${RESTIC_REPO})"
echo "VEGAKosha backup completed successfully."
