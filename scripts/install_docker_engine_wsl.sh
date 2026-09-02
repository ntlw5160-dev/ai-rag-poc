#!/usr/bin/env bash
set -Eeuo pipefail

if [[ "$(id -u)" -eq 0 ]]; then
  echo "Run this script as the normal WSL user, not as root." >&2
  exit 1
fi

if [[ ! -r /etc/os-release ]]; then
  echo "Ubuntu release information was not found." >&2
  exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release
case "${ID:-}" in
  ubuntu) ;;
  *)
    echo "This installer supports Ubuntu only. Detected: ${ID:-unknown}" >&2
    exit 1
    ;;
esac

echo "Ubuntu: ${PRETTY_NAME:-unknown}"
echo "User: $USER"
echo "Requesting administrator permission for package installation..."
sudo -v

sudo apt-get update
sudo apt-get install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
  -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

architecture="$(dpkg --print-architecture)"
codename="${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}"
if [[ -z "$codename" ]]; then
  echo "Ubuntu codename could not be detected." >&2
  exit 1
fi

sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $codename
Components: stable
Architectures: $architecture
Signed-By: /etc/apt/keyrings/docker.asc
EOF

sudo apt-get update
sudo apt-get install -y \
  docker-ce \
  docker-ce-cli \
  containerd.io \
  docker-buildx-plugin \
  docker-compose-plugin

if [[ "$(ps -p 1 -o comm= | tr -d '[:space:]')" == "systemd" ]]; then
  sudo systemctl enable --now docker
else
  sudo service docker start
  echo "WARNING: systemd is not active in this WSL distribution." >&2
  echo "Docker was started for this session; persistent startup will be configured next." >&2
fi

sudo usermod -aG docker "$USER"

echo "Docker Engine version:"
sudo docker version --format '{{.Server.Version}}'
echo "Docker Compose version:"
sudo docker compose version
echo "Running the official hello-world verification container..."
sudo docker run --rm hello-world

echo
echo "Docker Engine installation and hello-world verification completed."
echo "Close this WSL session and open it again before using docker without sudo."
