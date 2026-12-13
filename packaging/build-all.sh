#!/usr/bin/env bash
# Builds all Shluz distribution packages locally (Linux 64/32-bit all distros + Windows x64 & x86 32-bit)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="${1:-2.1.0}"
OUT="$ROOT/dist-packages"
rm -rf "$OUT"
mkdir -p "$OUT"

echo "=== 1. Universal Linux tarball (64-bit & 32-bit: x86_64, i686, arm64, armv7) ==="
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
STAGE="$TMP/shluz-$VERSION"
mkdir -p "$STAGE"
cp -a "$ROOT/app" "$ROOT/warp" "$ROOT/scripts" "$ROOT/shluz.sh" "$ROOT/stop-warp.sh" "$ROOT/install.sh" "$ROOT/LICENSE" "$ROOT/README.md" "$STAGE/"
rm -rf "$STAGE/app/ui/node_modules" "$STAGE/app/ui/src" \
       "$STAGE/warp/logs/"*.log "$STAGE/warp/configs/rot-"*.json \
       "$STAGE/warp/configs/usque-config.json" "$STAGE/warp/configs/sing-box-active.json" \
       "$STAGE/warp/configs/hops.test.txt" "$STAGE/warp/bin/"*
tar -czf "$OUT/shluz-${VERSION}-linux-universal.tar.gz" -C "$TMP" "shluz-$VERSION"
echo "[tar] Built $OUT/shluz-${VERSION}-linux-universal.tar.gz"

echo "=== 2. Debian / Ubuntu / Mint .deb (Architecture: all — amd64, i386 32-bit, arm64, armhf) ==="
bash "$ROOT/packaging/deb/build-deb.sh" "$VERSION" "$OUT"

echo "=== 3. Arch / CachyOS / Manjaro / Arch32 .pkg.tar.zst (arch: any) ==="
if command -v makepkg >/dev/null 2>&1; then
  ARCH_TMP="$TMP/archbuild"
  mkdir -p "$ARCH_TMP"
  sed "s/^pkgver=.*/pkgver=${VERSION}/" "$ROOT/packaging/arch/PKGBUILD" > "$ARCH_TMP/PKGBUILD"
  (cd "$ARCH_TMP" && SHLUZ_SRC_DIR="$ROOT" PKGDEST="$OUT" makepkg -f --nodeps --skipinteg)
fi

echo "=== 4. Windows Win64 (x64) native .exe + portable zip ==="
if command -v x86_64-w64-mingw32-gcc >/dev/null 2>&1; then
  x86_64-w64-mingw32-gcc -O2 -mwindows -municode \
    "$ROOT/packaging/windows/shluz_launcher.c" \
    -o "$OUT/shluz-launcher-win64.exe"
  echo "[win64] Compiled $OUT/shluz-launcher-win64.exe"

  WIN64_STAGE="$TMP/shluz-$VERSION-windows-x64"
  mkdir -p "$WIN64_STAGE"
  cp "$OUT/shluz-launcher-win64.exe" "$WIN64_STAGE/Shluz.exe"
  cp -a "$STAGE/app" "$STAGE/warp" "$STAGE/LICENSE" "$STAGE/README.md" "$WIN64_STAGE/"
  (cd "$TMP" && zip -qr "$OUT/shluz-${VERSION}-windows-x64-portable.zip" "shluz-$VERSION-windows-x64")
  echo "[win64] Built $OUT/shluz-${VERSION}-windows-x64-portable.zip"
fi

echo "=== 5. Windows Win32 (32-bit x86 / i686) native .exe + portable zip ==="
if command -v i686-w64-mingw32-gcc >/dev/null 2>&1; then
  i686-w64-mingw32-gcc -O2 -mwindows -municode \
    "$ROOT/packaging/windows/shluz_launcher.c" \
    -o "$OUT/shluz-launcher-win32.exe"
  echo "[win32] Compiled $OUT/shluz-launcher-win32.exe"

  WIN32_STAGE="$TMP/shluz-$VERSION-windows-x86"
  mkdir -p "$WIN32_STAGE"
  cp "$OUT/shluz-launcher-win32.exe" "$WIN32_STAGE/Shluz.exe"
  cp -a "$STAGE/app" "$STAGE/warp" "$STAGE/LICENSE" "$STAGE/README.md" "$WIN32_STAGE/"
  (cd "$TMP" && zip -qr "$OUT/shluz-${VERSION}-windows-x86-portable.zip" "shluz-$VERSION-windows-x86")
  echo "[win32] Built $OUT/shluz-${VERSION}-windows-x86-portable.zip"
fi

ls -lh "$OUT"
