#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Safe zero-drama upgrade script for VEGAKosha on Azure Ubuntu 24.04 LTS.
# Usage: sudo /opt/kosha/deploy/student-cloud/update.sh
set -euo pipefail

REPO_DIR="${KOSHA_REPO_DIR:-/opt/kosha}"
VENV_DIR="${KOSHA_VENV_DIR:-/opt/kosha/venv}"
DB_PATH="${KOSHA_DB_PATH:-/var/lib/kosha/kosha.db}"

echo "[1/5] Taking pre-upgrade WAL-safe SQLite backup..."
if [[ -f "$DB_PATH" ]]; then
  STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
  SNAP="/var/lib/kosha/pre-upgrade-${STAMP}.db"
  sqlite3 "$DB_PATH" ".timeout 15000" ".backup '$SNAP'"
  chown kosha:kosha "$SNAP"
  echo "Saved pre-upgrade snapshot: $SNAP"
fi

echo "[2/5] Pulling latest code from origin/main..."
cd "$REPO_DIR"
git fetch origin main
git pull --ff-only origin main

echo "[3/5] Updating Python dependencies..."
"$VENV_DIR/bin/pip" install --upgrade -r "$REPO_DIR/server/requirements.txt"

echo "[4/5] Fixing permissions and restarting kosha service..."
chown -R kosha:kosha "$REPO_DIR"
systemctl restart kosha

echo "[5/5] Verifying health endpoint..."
sleep 2
curl -fsS http://127.0.0.1:8080/api/health
echo ""
echo "VEGAKosha upgrade complete."
