#!/usr/bin/env bash
# Builds a valid Debian/Ubuntu .deb package using standard tar + ar (works on any Linux distro)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERSION="${1:-1.0.0}"
OUT_DIR="${2:-$ROOT/dist-packages}"
mkdir -p "$OUT_DIR"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

STAGE="$WORK/data"
CTRL="$WORK/control"
mkdir -p "$STAGE/usr/lib/shlyuz" "$STAGE/usr/bin" "$STAGE/usr/share/applications" "$STAGE/usr/share/icons/hicolor/scalable/apps" "$STAGE/usr/share/doc/shlyuz" "$CTRL"

cp -a "$ROOT/app" "$STAGE/usr/lib/shlyuz/"
rm -rf "$STAGE/usr/lib/shlyuz/app/ui/node_modules" "$STAGE/usr/lib/shlyuz/app/ui/src"
cp -a "$ROOT/warp" "$STAGE/usr/lib/shlyuz/"
rm -rf "$STAGE/usr/lib/shlyuz/warp/logs/"*.log "$STAGE/usr/lib/shlyuz/warp/configs/rot-"*.json "$STAGE/usr/lib/shlyuz/warp/configs/usque-config.json" "$STAGE/usr/lib/shlyuz/warp/configs/sing-box-active.json" "$STAGE/usr/lib/shlyuz/warp/bin/"*
cp -a "$ROOT/scripts" "$STAGE/usr/lib/shlyuz/"
install -Dm755 "$ROOT/shlyuz.sh" "$STAGE/usr/lib/shlyuz/shlyuz.sh"
install -Dm755 "$ROOT/opencode-warp.sh" "$STAGE/usr/lib/shlyuz/opencode-warp.sh"
install -Dm755 "$ROOT/stop-warp.sh" "$STAGE/usr/lib/shlyuz/stop-warp.sh"

ln -sf /usr/lib/shlyuz/shlyuz.sh "$STAGE/usr/bin/shlyuz"
ln -sf /usr/lib/shlyuz/opencode-warp.sh "$STAGE/usr/bin/opencode-warp"
ln -sf /usr/lib/shlyuz/stop-warp.sh "$STAGE/usr/bin/stop-opencode-warp"
install -Dm644 "$ROOT/app/icon.svg" "$STAGE/usr/share/icons/hicolor/scalable/apps/shlyuz.svg"
install -Dm644 "$ROOT/LICENSE" "$STAGE/usr/share/doc/shlyuz/copyright"

cat > "$STAGE/usr/share/applications/shlyuz.desktop" <<'EOF'
[Desktop Entry]
Name=Шлюз (Shlyuz)
GenericName=OpenCode WARP & VLESS Tunnel
Comment=Инженерный пульт управления WARP и Throne VLESS для OpenCode
Exec=/usr/bin/shlyuz
Icon=shlyuz
Terminal=false
Type=Application
Categories=Network;Utility;Development;
EOF

INSTALLED_SIZE="$(du -sk "$STAGE" | awk '{print $1}')"

cat > "$CTRL/control" <<EOF
Package: shlyuz
Version: $VERSION
Section: net
Priority: optional
Architecture: amd64
Installed-Size: $INSTALLED_SIZE
Depends: python3 (>= 3.10), python3-gi, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0, curl
Maintainer: qubertuwu <qubertuwu@users.noreply.github.com>
Homepage: https://github.com/qubertuwu/shlyuz
Description: OpenCode WARP and Throne VLESS desktop tunnel controller
 Native dark-mode engineering console for managing Cloudflare WARP (usque)
 and Throne VLESS/Reality (sing-box) routing, IP rotation, and quota checks.
EOF

echo "2.0" > "$WORK/debian-binary"
tar -czf "$WORK/control.tar.gz" -C "$CTRL" .
tar -czf "$WORK/data.tar.gz" -C "$STAGE" .

OUT_DEB="$OUT_DIR/shlyuz_${VERSION}_amd64.deb"
rm -f "$OUT_DEB"
(cd "$WORK" && ar rcs "$OUT_DEB" debian-binary control.tar.gz data.tar.gz)
echo "[deb] Built $OUT_DEB"
