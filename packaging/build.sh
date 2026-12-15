#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-0.1.0}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "==> [1/3] Building Web Cockpit (apps/dashboard)..."
(cd "$ROOT/apps/dashboard" && npm ci --silent || npm install)
(cd "$ROOT/apps/dashboard" && npm run build)

echo "==> [2/3] Building standalone bundle via PyInstaller..."
pyinstaller --noconfirm --clean "$ROOT/packaging/deskpilot.spec"

mkdir -p "$ROOT/release-artifacts"
UNAME_S="$(uname -s)"
ARCH="$(uname -m)"

if [[ "$UNAME_S" == "Darwin" ]]; then
  echo "==> [3/3] Ad-hoc signing DeskPilot.app and packaging macOS DMG..."
  APP_PATH="$ROOT/dist/DeskPilot.app"
  codesign --force --deep --sign - "$APP_PATH"
  STAGE_DIR="$ROOT/dist/dmg-stage"
  rm -rf "$STAGE_DIR"
  mkdir -p "$STAGE_DIR"
  cp -R "$APP_PATH" "$STAGE_DIR/"
  ln -s /Applications "$STAGE_DIR/Applications"
  DMG_PATH="$ROOT/release-artifacts/DeskPilot-${VERSION}-macos-${ARCH}.dmg"
  rm -f "$DMG_PATH"
  hdiutil create -volname "DeskPilot" -srcfolder "$STAGE_DIR" -ov -format UDZO "$DMG_PATH"
  rm -rf "$STAGE_DIR"
  echo "Done! Created: $DMG_PATH"
else
  echo "==> [3/3] Creating Linux portable tarball..."
  TAR_PATH="$ROOT/release-artifacts/DeskPilot-${VERSION}-linux-${ARCH}.tar.gz"
  tar -czf "$TAR_PATH" -C "$ROOT/dist" DeskPilot
  echo "Done! Created: $TAR_PATH"
fi
