#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
OUT_DIR="$SCRIPT_DIR/SafariExtension"

if ! command -v xcrun >/dev/null 2>&1 || ! xcrun --find safari-web-extension-converter >/dev/null 2>&1; then
  echo "Xcode's safari-web-extension-converter was not found."
  echo ""
  echo "Good news — you do NOT need Xcode to use Spotlist with Safari!"
  echo "  Option 1: Click ♫ in your macOS Menu Bar -> 'Download Active Browser Tab (Safari / Chrome)'."
  echo "  Option 2: Open http://127.0.0.1:47321 -> 'Chrome & Safari Setup' and drag the 1-click Safari Bookmarklet to your Favorites Bar."
  echo ""
  echo "If you want the full native Safari extension, install Xcode from the Mac App Store and re-run this script."
  exit 1
fi

echo "Converting $REPO_DIR/extension into a native Safari Web Extension project..."
rm -rf "$OUT_DIR"
xcrun safari-web-extension-converter "$REPO_DIR/extension" \
  --project-location "$OUT_DIR" \
  --app-name "Spotlist Safari" \
  --bundle-identifier "com.spotlist.safari" \
  --macos-only \
  --no-prompt

echo ""
echo "✅ Safari Web Extension Xcode project created at: $OUT_DIR"
echo "   Press Run (⌘R) in Xcode once, then enable 'Spotlist' in Safari -> Settings -> Extensions."
