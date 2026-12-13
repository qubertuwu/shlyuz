#!/usr/bin/env bash
# Fetch official sing-box & usque binaries for Linux (amd64 / arm64)
set -euo pipefail

DEST="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/warp/bin}"
mkdir -p "$DEST"

ARCH="$(uname -m)"
case "$ARCH" in
  x86_64|amd64) SB_ARCH="amd64"; USQ_ARCH="amd64" ;;
  aarch64|arm64) SB_ARCH="arm64"; USQ_ARCH="arm64" ;;
  *) echo "[error] Unsupported architecture: $ARCH" >&2; exit 1 ;;
esac

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

if [[ ! -x "$DEST/sing-box" ]]; then
  echo "[fetch] Downloading latest sing-box (linux-$SB_ARCH)..."
  SB_URL="$(curl -fsSL https://api.github.com/repos/SagerNet/sing-box/releases/latest \
    | grep -oE "https://[^\"]+linux-${SB_ARCH}\.tar\.gz" | head -n1)"
  curl -fsSL "$SB_URL" -o "$TMP/sing-box.tar.gz"
  tar -xzf "$TMP/sing-box.tar.gz" -C "$TMP"
  cp "$(find "$TMP" -name sing-box -type f | head -n1)" "$DEST/sing-box"
  chmod +x "$DEST/sing-box"
fi

if [[ ! -x "$DEST/usque" ]]; then
  echo "[fetch] Downloading latest usque (linux-$USQ_ARCH)..."
  USQ_URL="$(curl -fsSL https://api.github.com/repos/Diniboy1123/usque/releases/latest \
    | grep -oE "https://[^\"]+linux_${USQ_ARCH}\.zip" | head -n1)"
  curl -fsSL "$USQ_URL" -o "$TMP/usque.zip"
  unzip -qo "$TMP/usque.zip" -d "$TMP/usque"
  cp "$(find "$TMP/usque" -name usque -type f | head -n1)" "$DEST/usque"
  chmod +x "$DEST/usque"
fi

echo "[fetch] Binaries ready in $DEST"
