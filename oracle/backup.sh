#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_DIR"
mkdir -p backups
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
COMPOSE=(docker compose --env-file "$SCRIPT_DIR/.env" -f "$SCRIPT_DIR/compose.yaml")
if [[ "${EUID}" -ne 0 ]]; then COMPOSE=(sudo "${COMPOSE[@]}"); fi

# Stop the single app process so SQLite WAL files, messaging sessions, and
# cookie/config files are captured as one consistent offline snapshot.
"${COMPOSE[@]}" stop cloud-hub
trap '"${COMPOSE[@]}" start cloud-hub >/dev/null 2>&1 || true' EXIT
tar -czf "backups/cloud-hub-data-$STAMP.tar.gz" data
chmod 600 "backups/cloud-hub-data-$STAMP.tar.gz"
"${COMPOSE[@]}" start cloud-hub
trap - EXIT
echo "Backup created: backups/cloud-hub-data-$STAMP.tar.gz"
echo "Copy this archive off the VM and store it securely; it contains private messaging sessions and data."
