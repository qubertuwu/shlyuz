#!/usr/bin/env bash
# Builds an architecture-independent Debian/Ubuntu .deb package (amd64, i386 32-bit, arm64, armhf)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERSION="${1:-2.2.0}"
OUT_DIR="${2:-$ROOT/dist-packages}"
mkdir -p "$OUT_DIR"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

STAGE="$WORK/data"
CTRL="$WORK/control"
mkdir -p "$STAGE/usr/lib/shluz" "$STAGE/usr/bin" "$STAGE/usr/share/applications" \
  "$STAGE/usr/share/icons/hicolor/scalable/apps" "$STAGE/usr/share/icons/hicolor/256x256/apps" \
  "$STAGE/usr/share/doc/shluz" "$CTRL"

cp -a "$ROOT/app" "$STAGE/usr/lib/shluz/"
rm -rf "$STAGE/usr/lib/shluz/app/ui/node_modules" "$STAGE/usr/lib/shluz/app/ui/src"
cp -a "$ROOT/warp" "$STAGE/usr/lib/shluz/"
rm -rf "$STAGE/usr/lib/shluz/warp/logs/"*.log "$STAGE/usr/lib/shluz/warp/configs/rot-"*.json \
       "$STAGE/usr/lib/shluz/warp/configs/usque-config.json" "$STAGE/usr/lib/shluz/warp/configs/sing-box-active.json" \
       "$STAGE/usr/lib/shluz/warp/bin/"*
cp -a "$ROOT/scripts" "$STAGE/usr/lib/shluz/"
install -Dm755 "$ROOT/shluz.sh" "$STAGE/usr/lib/shluz/shluz.sh"
install -Dm755 "$ROOT/stop-warp.sh" "$STAGE/usr/lib/shluz/stop-warp.sh"

ln -sf /usr/lib/shluz/shluz.sh "$STAGE/usr/bin/shluz"
install -Dm644 "$ROOT/app/icon.svg" "$STAGE/usr/share/icons/hicolor/scalable/apps/shluz.svg"
install -Dm644 "$ROOT/app/icon.png" "$STAGE/usr/share/icons/hicolor/256x256/apps/shluz.png"
install -Dm644 "$ROOT/LICENSE" "$STAGE/usr/share/doc/shluz/copyright"

cat > "$STAGE/usr/share/applications/shluz.desktop" <<'EOF'
[Desktop Entry]
Name=Shluz
GenericName=OpenCode Tunnel Controller
Comment=WARP, VLESS/Reality & subscription manager for OpenCode
Exec=/usr/bin/shluz
Icon=shluz
Terminal=false
Type=Application
Categories=Network;Utility;Development;
StartupWMClass=shluz
EOF

INSTALLED_SIZE="$(du -sk "$STAGE" | awk '{print $1}')"

cat > "$CTRL/control" <<EOF
Package: shluz
Version: $VERSION
Section: net
Priority: optional
Architecture: all
Installed-Size: $INSTALLED_SIZE
Depends: python3 (>= 3.10), python3-gi, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0, curl
Recommends: gir1.2-ayatanaappindicator3-0.1, libnotify-bin
Maintainer: qubertuwu <qubertuwu@users.noreply.github.com>
Description: Shluz — Native OpenCode VPN & subscription desktop client (64/32-bit)
 Lightweight monochrome desktop VPN client for OpenCode with system tray,
 subscriptions, node health checks, live traffic graph, WARP IPv6 /64 rotation,
 and VLESS/Reality support. Works on 64-bit and 32-bit Linux architectures.
EOF

echo "2.0" > "$WORK/debian-binary"
tar -czf "$WORK/control.tar.gz" -C "$CTRL" .
tar -czf "$WORK/data.tar.gz" -C "$STAGE" .

OUT_DEB="$OUT_DIR/shluz_${VERSION}_all.deb"
rm -f "$OUT_DEB"
(cd "$WORK" && ar rcs "$OUT_DEB" debian-binary control.tar.gz data.tar.gz)
echo "[deb] Built $OUT_DEB"
