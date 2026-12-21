#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Safe zero-drama upgrade script with automatic rollback for VEGAKosha on Azure Ubuntu 24.04 LTS.
# Usage: sudo /opt/kosha/app/deploy/student-cloud/update.sh
set -euo pipefail

REPO_DIR="${KOSHA_REPO_DIR:-/opt/kosha/app}"
VENV_DIR="${KOSHA_VENV_DIR:-/opt/kosha/venv}"
DB_PATH="${KOSHA_DB_PATH:-/var/lib/kosha/kosha.db}"
HEALTH_URL="${KOSHA_HEALTH_URL:-http://127.0.0.1:8080/api/health}"

if [[ ! -d "$REPO_DIR/.git" ]]; then
  echo "ERROR: Git repo not found at $REPO_DIR" >&2
  exit 1
fi

PREV_SHA="$(git -C "$REPO_DIR" rev-parse HEAD)"
SNAP=""
UPGRADE_STARTED=0

rollback() {
  local exit_code=$?
  trap - ERR
  if [[ "$UPGRADE_STARTED" -eq 0 ]]; then
    exit "$exit_code"
  fi
  echo "" >&2
  echo "ERROR: Upgrade failed (exit $exit_code). Starting automatic rollback to $PREV_SHA..." >&2
  journalctl -u kosha -n 30 --no-pager >&2 || true

  systemctl stop kosha || true
  git -C "$REPO_DIR" reset --hard "$PREV_SHA" || true

  if [[ -n "$SNAP" && -f "$SNAP" ]]; then
    echo "Restoring SQLite snapshot: $SNAP -> $DB_PATH" >&2
    rm -f "${DB_PATH}-wal" "${DB_PATH}-shm"
    cp -f "$SNAP" "$DB_PATH"
    chown kosha:kosha "$DB_PATH"
  fi

  chown -R kosha:kosha "$REPO_DIR" || true
  systemctl start kosha || true
  echo "Rollback completed to $PREV_SHA. Check 'journalctl -u kosha -f' for root cause." >&2
  exit 1
}

echo "[1/5] Taking pre-upgrade WAL-safe SQLite backup (current HEAD: $PREV_SHA)..."
if [[ -f "$DB_PATH" ]]; then
  STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
  SNAP="$(dirname "$DB_PATH")/pre-upgrade-${STAMP}.db"
  sqlite3 "$DB_PATH" ".timeout 15000" ".backup '$SNAP'"
  chown kosha:kosha "$SNAP"
  echo "Saved pre-upgrade snapshot: $SNAP"
  # Retain only the 5 most recent pre-upgrade snapshots
  ls -1t "$(dirname "$DB_PATH")"/pre-upgrade-*.db 2>/dev/null | tail -n +6 | xargs -r rm -f
fi

trap rollback ERR
UPGRADE_STARTED=1

echo "[2/5] Pulling latest code from origin/main..."
cd "$REPO_DIR"
git fetch origin main
git pull --ff-only origin main

echo "[3/5] Updating Python dependencies..."
"$VENV_DIR/bin/pip" install --upgrade -r "$REPO_DIR/server/requirements.txt"

echo "[4/5] Fixing permissions and restarting kosha service..."
chown -R kosha:kosha "$REPO_DIR"
systemctl restart kosha

echo "[5/5] Verifying health endpoint ($HEALTH_URL, up to 15s)..."
HEALTHY=0
for attempt in $(seq 1 15); do
  if curl -fsS "$HEALTH_URL" >/dev/null 2>&1; then
    echo "Health check passed on attempt ${attempt}/15:"
    curl -fsS "$HEALTH_URL"
    echo ""
    HEALTHY=1
    break
  fi
  sleep 1
done

if [[ "$HEALTHY" -ne 1 ]]; then
  echo "ERROR: Health endpoint did not return 200 within 15 seconds." >&2
  false
fi

trap - ERR
NEW_SHA="$(git -C "$REPO_DIR" rev-parse --short HEAD)"
echo "VEGAKosha upgrade complete (previous: ${PREV_SHA:0:8} -> current: ${NEW_SHA})."
