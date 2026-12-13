#!/usr/bin/env bash
# Universal installer for Шлюз (shlyuz) — works on all Linux distributions
# (Arch/CachyOS/Manjaro, Debian/Ubuntu/Mint, Fedora/RHEL/openSUSE, NixOS, Void, Gentoo)
set -euo pipefail

PREFIX="${SHLYUZ_PREFIX:-$HOME/.local}"
SHARE_DIR="$PREFIX/share/shlyuz"
BIN_DIR="$PREFIX/bin"
APPS_DIR="$PREFIX/share/applications"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[shlyuz] Installing to $SHARE_DIR ..."
mkdir -p "$SHARE_DIR" "$BIN_DIR" "$APPS_DIR"

cp -a "$SRC_DIR/app" "$SHARE_DIR/"
cp -a "$SRC_DIR/warp" "$SHARE_DIR/"
cp -a "$SRC_DIR/shlyuz.sh" "$SRC_DIR/opencode-warp.sh" "$SRC_DIR/stop-warp.sh" "$SHARE_DIR/"
if [[ -d "$SRC_DIR/scripts" ]]; then
  cp -a "$SRC_DIR/scripts" "$SHARE_DIR/"
fi

# Strip node_modules if present in source tree
rm -rf "$SHARE_DIR/app/ui/node_modules"

chmod +x "$SHARE_DIR/shlyuz.sh" "$SHARE_DIR/opencode-warp.sh" "$SHARE_DIR/stop-warp.sh" \
         "$SHARE_DIR/app/window.py" "$SHARE_DIR/app/server.py" "$SHARE_DIR/warp/run.py"

ln -sf "$SHARE_DIR/shlyuz.sh" "$BIN_DIR/shlyuz"
ln -sf "$SHARE_DIR/opencode-warp.sh" "$BIN_DIR/opencode-warp"
ln -sf "$SHARE_DIR/stop-warp.sh" "$BIN_DIR/stop-opencode-warp"

cat > "$APPS_DIR/shlyuz.desktop" <<EOF
[Desktop Entry]
Name=Шлюз (Shlyuz)
GenericName=OpenCode WARP & VLESS Tunnel
Comment=Инженерный пульт управления WARP и Throne VLESS для OpenCode
Exec=$BIN_DIR/shlyuz
Icon=$SHARE_DIR/app/icon.svg
Terminal=false
Type=Application
Categories=Network;Utility;Development;
Keywords=opencode;warp;vless;throne;proxy;tunnel;
EOF

if [[ ! -x "$SHARE_DIR/warp/bin/sing-box" || ! -x "$SHARE_DIR/warp/bin/usque" ]]; then
  if [[ -x "$SHARE_DIR/scripts/fetch-binaries.sh" ]]; then
    echo "[shlyuz] Fetching native sing-box & usque binaries..."
    "$SHARE_DIR/scripts/fetch-binaries.sh" "$SHARE_DIR/warp/bin" || true
  fi
fi

echo "[shlyuz] Installed successfully!"
echo "  GUI:  shlyuz"
echo "  CLI:  opencode-warp [--mode auto|warp|vless] [--tun]"
echo "  Stop: stop-opencode-warp"
