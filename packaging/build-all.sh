#!/usr/bin/env bash
# Builds all local distribution packages (universal tar.gz, .deb, Arch .pkg.tar.zst, Windows .exe + portable zip)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="${1:-1.0.0}"
OUT="$ROOT/dist-packages"
mkdir -p "$OUT"

echo "=== 1. Universal Linux tarball ==="
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
STAGE="$TMP/shlyuz-$VERSION"
mkdir -p "$STAGE"
cp -a "$ROOT/app" "$ROOT/warp" "$ROOT/scripts" "$ROOT/shlyuz.sh" "$ROOT/opencode-warp.sh" "$ROOT/stop-warp.sh" "$ROOT/install.sh" "$ROOT/LICENSE" "$ROOT/README.md" "$STAGE/"
rm -rf "$STAGE/app/ui/node_modules" "$STAGE/app/ui/src" \
       "$STAGE/warp/logs/"*.log "$STAGE/warp/configs/rot-"*.json \
       "$STAGE/warp/configs/usque-config.json" "$STAGE/warp/configs/sing-box-active.json" \
       "$STAGE/warp/configs/hops.test.txt" "$STAGE/warp/bin/"*
tar -czf "$OUT/shlyuz-${VERSION}-linux-x86_64.tar.gz" -C "$TMP" "shlyuz-$VERSION"
echo "[tar] Built $OUT/shlyuz-${VERSION}-linux-x86_64.tar.gz"

echo "=== 2. Debian / Ubuntu .deb ==="
bash "$ROOT/packaging/deb/build-deb.sh" "$VERSION" "$OUT"

echo "=== 3. Arch / CachyOS / Manjaro .pkg.tar.zst ==="
if command -v makepkg >/dev/null 2>&1; then
  ARCH_TMP="$TMP/archbuild"
  mkdir -p "$ARCH_TMP"
  cp "$ROOT/packaging/arch/PKGBUILD" "$ARCH_TMP/"
  (cd "$ARCH_TMP" && SHLYUZ_SRC_DIR="$ROOT" PKGDEST="$OUT" makepkg -f --nodeps --skipinteg)
fi

echo "=== 4. Windows Win64 native .exe + portable zip ==="
if command -v x86_64-w64-mingw32-gcc >/dev/null 2>&1; then
  x86_64-w64-mingw32-gcc -O2 -mwindows -municode \
    "$ROOT/packaging/windows/shlyuz_launcher.c" \
    -o "$OUT/shlyuz-launcher-win64.exe"
  echo "[win64] Compiled $OUT/shlyuz-launcher-win64.exe"

  WIN_STAGE="$TMP/shlyuz-$VERSION-windows-x64"
  mkdir -p "$WIN_STAGE"
  cp "$OUT/shlyuz-launcher-win64.exe" "$WIN_STAGE/shlyuz.exe"
  cp -a "$STAGE/app" "$STAGE/warp" "$STAGE/LICENSE" "$STAGE/README.md" "$WIN_STAGE/"
  (cd "$TMP" && zip -qr "$OUT/shlyuz-${VERSION}-windows-x64-portable.zip" "shlyuz-$VERSION-windows-x64")
  echo "[win64] Built $OUT/shlyuz-${VERSION}-windows-x64-portable.zip"
fi

ls -lh "$OUT"
