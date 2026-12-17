#!/usr/bin/env bash
set -euo pipefail

# Downloads and installs the pinned Xray-core release for the target platform.
# Usage: download-xray.sh <version> <target_os> <target_arch> <install_dir>
# Example: download-xray.sh v24.12.31 linux amd64 /usr/local/bin

VERSION="${1:-}"
TARGET_OS="${2:-linux}"
TARGET_ARCH="${3:-amd64}"
INSTALL_DIR="${4:-/usr/local/bin}"

if [[ -z "$VERSION" ]]; then
  echo "XRAY version is required (e.g. v24.12.31)" >&2
  exit 1
fi

case "${TARGET_OS}-${TARGET_ARCH}" in
  linux-amd64)
    ASSET="Xray-linux-64.zip"
    ;;
  linux-arm64)
    ASSET="Xray-linux-arm64-v8a.zip"
    ;;
  linux-armv7|linux-arm)
    ASSET="Xray-linux-arm32-v7a.zip"
    ;;
  *)
    echo "Unsupported target: ${TARGET_OS}-${TARGET_ARCH}" >&2
    exit 1
    ;;
esac

BASE_URL="https://github.com/XTLS/Xray-core/releases/download/${VERSION}"
TMP_DIR="$(mktemp -d)"
cleanup() { rm -rf "$TMP_DIR"; }
trap cleanup EXIT

echo "Downloading ${ASSET} (${VERSION})..."
curl -fL --retry 3 --retry-delay 2 -o "${TMP_DIR}/${ASSET}" "${BASE_URL}/${ASSET}"
curl -fL --retry 3 --retry-delay 2 -o "${TMP_DIR}/Xray-checksums.txt" "${BASE_URL}/Xray-checksums.txt" || true

if [[ -s "${TMP_DIR}/Xray-checksums.txt" ]]; then
  echo "Verifying checksum..."
  # checksums file may contain multiple algos; prefer SHA256 line for the asset
  grep " ${ASSET}$" "${TMP_DIR}/Xray-checksums.txt" | grep -E 'SHA256|sha256' | awk '{print $1"  '"${TMP_DIR}/${ASSET}"'"}' > "${TMP_DIR}/sha256.txt" || true
  if [[ -s "${TMP_DIR}/sha256.txt" ]]; then
    sha256sum -c "${TMP_DIR}/sha256.txt"
  else
    echo "No SHA256 entry found for ${ASSET} in checksums file; skipping strict sha256 verification (file downloaded over HTTPS)." >&2
  fi
else
  echo "Checksum file not available; skipping checksum verification (downloaded over HTTPS)." >&2
fi

unzip -q -o "${TMP_DIR}/${ASSET}" -d "${TMP_DIR}/xray"
install -m 0755 "${TMP_DIR}/xray/xray" "${INSTALL_DIR}/xray"

# Some releases include geo files; keep them next to binary if present
for f in geoip.dat geosite.dat; do
  if [[ -f "${TMP_DIR}/xray/${f}" ]]; then
    install -m 0644 "${TMP_DIR}/xray/${f}" "${INSTALL_DIR}/${f}"
  fi
done

echo "Installed xray to ${INSTALL_DIR}/xray"
"${INSTALL_DIR}/xray" version || true
