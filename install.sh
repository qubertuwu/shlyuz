#!/usr/bin/env bash
# Universal installer for Shluz — works on all Linux distributions
set -euo pipefail

PREFIX="${SHLUZ_PREFIX:-$HOME/.local}"
SHARE_DIR="$PREFIX/share/shluz"
BIN_DIR="$PREFIX/bin"
APPS_DIR="$PREFIX/share/applications"
ICON_SVG_DIR="$PREFIX/share/icons/hicolor/scalable/apps"
ICON_PNG_DIR="$PREFIX/share/icons/hicolor/256x256/apps"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Refuse to install from an uncommitted tree: mixing a new frontend with an old
# backend produced a build that could not be reproduced from git.
if git -C "$SRC_DIR" rev-parse --git-dir >/dev/null 2>&1; then
  if ! git -C "$SRC_DIR" diff --quiet || ! git -C "$SRC_DIR" diff --cached --quiet; then
    echo "[shluz] ОТКАЗ: рабочее дерево грязное. Закоммить или переключись на ветку." >&2
    echo "[shluz] Изменено файлов: $(git -C "$SRC_DIR" status --porcelain | wc -l)" >&2
    exit 1
  fi
  echo "[shluz] Installing $(git -C "$SRC_DIR" describe --tags --always --dirty)"
fi

echo "[shluz] Installing to $SHARE_DIR ..."
mkdir -p "$SHARE_DIR" "$BIN_DIR" "$APPS_DIR" "$ICON_SVG_DIR" "$ICON_PNG_DIR"

# Drop stale bundles so the installed UI always matches the installed backend.
rm -rf "$SHARE_DIR/app/ui/dist"
cp -a "$SRC_DIR/app" "$SHARE_DIR/"
cp -a "$SRC_DIR/warp" "$SHARE_DIR/"
cp -a "$SRC_DIR/shluz.sh" "$SRC_DIR/opencode-warp.sh" "$SRC_DIR/stop-warp.sh" "$SHARE_DIR/"
if [[ -d "$SRC_DIR/scripts" ]]; then
  cp -a "$SRC_DIR/scripts" "$SHARE_DIR/"
fi

rm -rf "$SHARE_DIR/app/ui/node_modules"

chmod +x "$SHARE_DIR/shluz.sh" "$SHARE_DIR/opencode-warp.sh" "$SHARE_DIR/stop-warp.sh" \
         "$SHARE_DIR/app/window.py" "$SHARE_DIR/app/server.py" "$SHARE_DIR/warp/run.py"

ln -sf "$SHARE_DIR/shluz.sh" "$BIN_DIR/shluz"
ln -sf "$SHARE_DIR/opencode-warp.sh" "$BIN_DIR/opencode-warp"
ln -sf "$SHARE_DIR/stop-warp.sh" "$BIN_DIR/stop-opencode-warp"

cp "$SHARE_DIR/app/icon.svg" "$ICON_SVG_DIR/shluz.svg"
[[ -f "$SHARE_DIR/app/icon.png" ]] && cp "$SHARE_DIR/app/icon.png" "$ICON_PNG_DIR/shluz.png"

cat > "$APPS_DIR/shluz.desktop" <<EOF
[Desktop Entry]
Name=Shluz
GenericName=OpenCode Tunnel Controller
Comment=WARP and VLESS/Reality tunnel controller for OpenCode
Exec=$BIN_DIR/shluz
Icon=shluz
Terminal=false
Type=Application
Categories=Network;Utility;Development;
Keywords=opencode;warp;vless;proxy;tunnel;vpn;
StartupWMClass=shluz
EOF

if [[ ! -x "$SHARE_DIR/warp/bin/sing-box" || ! -x "$SHARE_DIR/warp/bin/usque" ]]; then
  if [[ -x "$SHARE_DIR/scripts/fetch-binaries.sh" ]]; then
    echo "[shluz] Fetching native sing-box & usque binaries..."
    "$SHARE_DIR/scripts/fetch-binaries.sh" "$SHARE_DIR/warp/bin" || true
  fi
fi

echo "[shluz] Installed successfully!"
echo "  GUI:  shluz"
echo "  CLI:  opencode-warp [--mode auto|warp|vless] [--tun]"
echo "  Stop: stop-opencode-warp"
