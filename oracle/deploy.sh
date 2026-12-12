#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="$SCRIPT_DIR/.env"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing $ENV_FILE. First run: bash oracle/configure.sh" >&2
  exit 1
fi
if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is not installed. Run: sudo bash oracle/prepare-ubuntu.sh" >&2
  exit 1
fi

cd "$PROJECT_DIR"
mkdir -p data "$SCRIPT_DIR/caddy-data" "$SCRIPT_DIR/caddy-config"
# The app container runs as UID/GID 10001, not root.
if [[ "${EUID}" -eq 0 ]]; then
  chown -R 10001:10001 data
else
  sudo chown -R 10001:10001 data
fi
chmod 700 data

COMPOSE=(docker compose --env-file "$ENV_FILE" -f "$SCRIPT_DIR/compose.yaml")
if [[ "${EUID}" -ne 0 ]]; then COMPOSE=(sudo "${COMPOSE[@]}"); fi

"${COMPOSE[@]}" config --quiet
"${COMPOSE[@]}" pull caddy
"${COMPOSE[@]}" up -d --build
"${COMPOSE[@]}" ps

echo
echo "Deployment requested. Check logs with:"
echo "  sudo docker compose --env-file oracle/.env -f oracle/compose.yaml logs -f --tail=100"
echo "After Caddy obtains its certificate, open the HTTPS hostname configured in oracle/.env."
