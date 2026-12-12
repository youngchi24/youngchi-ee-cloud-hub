#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$SCRIPT_DIR/.env"

if [[ -e "$ENV_FILE" ]]; then
  echo "Refusing to overwrite existing $ENV_FILE. Edit it manually if needed."
  exit 1
fi

read -r -p "Public hostname (e.g. cloudhub-example.duckdns.org): " DOMAIN
read -r -p "Email for TLS certificate notices: " ACME_EMAIL
read -r -s -p "Choose a strong Cloud Hub login password (minimum 16 characters): " HUB_PASSWORD
echo

if [[ ! "$DOMAIN" =~ ^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]]; then
  echo "That does not look like a valid hostname. Do not include https:// or a path." >&2
  exit 1
fi
if [[ ! "$ACME_EMAIL" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]]; then
  echo "Enter a valid email address." >&2
  exit 1
fi
if (( ${#HUB_PASSWORD} < 16 )); then
  echo "Use at least 16 characters for HUB_PASSWORD." >&2
  exit 1
fi
if [[ ! "$HUB_PASSWORD" =~ ^[A-Za-z0-9._@%+-]+$ ]]; then
  echo "Use only letters, numbers, dot, underscore, @, %, + or - in HUB_PASSWORD." >&2
  exit 1
fi

API_SECRET="$(openssl rand -hex 32)"
umask 077
cat > "$ENV_FILE" <<ENV
DOMAIN=$DOMAIN
ACME_EMAIL=$ACME_EMAIL
HUB_PASSWORD=$HUB_PASSWORD
API_SECRET=$API_SECRET
ENV
chmod 600 "$ENV_FILE"
echo "Created $ENV_FILE with restrictive permissions. Keep it private and out of Git."
