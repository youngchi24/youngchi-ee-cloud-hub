#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run with: sudo bash oracle/prepare-ubuntu.sh" >&2
  exit 1
fi

if [[ ! -r /etc/os-release ]]; then
  echo "Cannot identify Linux distribution." >&2
  exit 1
fi
# shellcheck disable=SC1091
source /etc/os-release
if [[ "${ID:-}" != "ubuntu" || ! "${VERSION_ID:-}" =~ ^(22\.04|24\.04)$ ]]; then
  echo "This installer supports Ubuntu 22.04 or 24.04 only. Detected: ${PRETTY_NAME:-unknown}" >&2
  exit 1
fi
ARCH="$(dpkg --print-architecture)"
if [[ "$ARCH" != "arm64" ]]; then
  echo "Notice: this VM is $ARCH, not ARM64. It can still run the app, but the A1 path is ARM64." >&2
fi

apt-get update
apt-get install -y ca-certificates curl openssl git
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
CODENAME="${UBUNTU_CODENAME:-${VERSION_CODENAME}}"
printf 'Types: deb\nURIs: https://download.docker.com/linux/ubuntu\nSuites: %s\nComponents: stable\nArchitectures: %s\nSigned-By: /etc/apt/keyrings/docker.asc\n' "$CODENAME" "$ARCH" \
  > /etc/apt/sources.list.d/docker.sources
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker

echo
echo "Docker is installed. Verify with: docker --version && docker compose version"
echo "For convenience, use sudo with Docker commands or add your login user to the docker group and sign in again."
echo "Do not expose port 7860 publicly; only ports 80/443 should be public."
