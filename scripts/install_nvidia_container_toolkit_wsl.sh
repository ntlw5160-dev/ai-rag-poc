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
if [[ "${ID:-}" != "ubuntu" ]]; then
  echo "This installer supports Ubuntu only. Detected: ${ID:-unknown}" >&2
  exit 1
fi

if [[ ! -x /usr/lib/wsl/lib/nvidia-smi ]]; then
  echo "WSL NVIDIA GPU support was not detected." >&2
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  echo "Docker Engine is not running or the current user cannot access it." >&2
  exit 1
fi

echo "WSL GPU:"
/usr/lib/wsl/lib/nvidia-smi \
  --query-gpu=name,memory.total,driver_version \
  --format=csv,noheader

echo "Requesting administrator permission for NVIDIA package installation..."
sudo -v

sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  ca-certificates \
  curl \
  gnupg2

keyring_temp="$(mktemp)"
trap 'rm -f "$keyring_temp"' EXIT
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | gpg --dearmor >"$keyring_temp"
sudo install -m 0644 "$keyring_temp" \
  /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg

curl -fsSL \
  https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list >/dev/null

sudo apt-get update
toolkit_version="1.20.0-1"
sudo apt-get install -y \
  "nvidia-container-toolkit=${toolkit_version}" \
  "nvidia-container-toolkit-base=${toolkit_version}" \
  "libnvidia-container-tools=${toolkit_version}" \
  "libnvidia-container1=${toolkit_version}"

sudo nvidia-ctk runtime configure --runtime=docker
if [[ "$(ps -p 1 -o comm= | tr -d '[:space:]')" == "systemd" ]]; then
  sudo systemctl restart docker
else
  sudo service docker restart
fi

echo "NVIDIA Container Toolkit version:"
nvidia-ctk --version
echo "Running NVIDIA's Docker GPU verification workload..."
docker run --rm --runtime=nvidia --gpus all ubuntu nvidia-smi

echo
echo "NVIDIA Container Toolkit installation and Docker GPU verification completed."
