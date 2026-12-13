#!/usr/bin/env bash
# Fetch official sing-box & usque binaries for Linux (x86_64 / i686 32-bit / arm64 / armv7)
set -euo pipefail

DEST="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/warp/bin}"
mkdir -p "$DEST"

ARCH="${2:-$(uname -m)}"
case "$ARCH" in
  x86_64|amd64)          SB_ARCH="amd64"; USQ_ARCH="amd64" ;;
  i386|i486|i586|i686|x86) SB_ARCH="386";   USQ_ARCH="386" ;;
  aarch64|arm64)         SB_ARCH="arm64"; USQ_ARCH="arm64" ;;
  armv7l|armv7|armhf)    SB_ARCH="armv7"; USQ_ARCH="armv7" ;;
  *) echo "[error] Unsupported architecture: $ARCH" >&2; exit 1 ;;
esac

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

if [[ ! -x "$DEST/sing-box" ]]; then
  echo "[fetch] Downloading latest sing-box (linux-$SB_ARCH)..."
  SB_URL="$(curl -fsSL https://api.github.com/repos/SagerNet/sing-box/releases/latest \
    | grep -oE "https://[^\"]+linux-${SB_ARCH}\.tar\.gz" | head -n1)"
  if [[ -z "$SB_URL" ]]; then
    echo "[error] Could not find sing-box release asset for linux-$SB_ARCH" >&2
    exit 1
  fi
  curl -fsSL "$SB_URL" -o "$TMP/sing-box.tar.gz"
  tar -xzf "$TMP/sing-box.tar.gz" -C "$TMP"
  cp "$(find "$TMP" -name sing-box -type f | head -n1)" "$DEST/sing-box"
  chmod +x "$DEST/sing-box"
fi

if [[ ! -x "$DEST/usque" ]]; then
  echo "[fetch] Downloading latest usque (linux-$USQ_ARCH)..."
  USQ_URL="$(curl -fsSL https://api.github.com/repos/Diniboy1123/usque/releases/latest \
    | grep -oE "https://[^\"]+linux_${USQ_ARCH}\.zip" | head -n1)"
  if [[ -z "$USQ_URL" ]]; then
    echo "[warn] No prebuilt usque release for linux_$USQ_ARCH — VLESS/subscriptions mode still works via sing-box." >&2
  else
    curl -fsSL "$USQ_URL" -o "$TMP/usque.zip"
    unzip -qo "$TMP/usque.zip" -d "$TMP/usque"
    cp "$(find "$TMP/usque" -name usque -type f | head -n1)" "$DEST/usque"
    chmod +x "$DEST/usque"
  fi
fi

echo "[fetch] Binaries ready in $DEST (arch=$ARCH -> sing-box:$SB_ARCH, usque:$USQ_ARCH)"
