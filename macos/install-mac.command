#!/usr/bin/env bash
set -euo pipefail

echo "=========================================="
echo "  Spotlist — Zero-Terminal macOS Setup"
echo "=========================================="
echo ""

export PATH="/opt/homebrew/bin:/opt/homebrew/opt/python@3.13/bin:/opt/homebrew/opt/python@3.12/bin:/opt/homebrew/opt/python@3.11/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/3.13/bin:/Library/Frameworks/Python.framework/Versions/3.12/bin:/Library/Frameworks/Python.framework/Versions/3.11/bin:/Library/Frameworks/Python.framework/Versions/3.10/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
SPOTLIST_HOME="$HOME/.spotlist"
VENV_DIR="$SPOTLIST_HOME/venv"
APP_SRC_DIR="$SPOTLIST_HOME/app"
APP_BUNDLE="$HOME/Applications/Spotlist.app"
LAUNCH_AGENT="$HOME/Library/LaunchAgents/com.spotlist.companion.plist"
LOG_PATH="$HOME/Library/Logs/spotlist.log"

find_python() {
  for candidate in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
      if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
        command -v "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

if ! PYTHON_BIN="$(find_python)"; then
  echo "Python 3.10+ is required by spotDL / yt-dlp (macOS's built-in Python 3.9 is too old)."
  if command -v brew >/dev/null 2>&1; then
    echo "Installing Python 3.12 via Homebrew..."
    brew install python@3.12
    export PATH="/opt/homebrew/opt/python@3.12/bin:/usr/local/opt/python@3.12/bin:$PATH"
    PYTHON_BIN="$(find_python)"
  else
    echo ""
    echo "Please install Python 3.12 from https://www.python.org/downloads/macos/ (one-click .pkg installer)"
    echo "and then re-run ./macos/install-mac.command."
    exit 1
  fi
fi

echo "Using Python: $PYTHON_BIN ($("$PYTHON_BIN" --version))"
mkdir -p "$SPOTLIST_HOME" "$APP_SRC_DIR" "$HOME/Applications" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"

echo "1/5 Copying Spotlist companion files to $APP_SRC_DIR..."
rm -rf "$APP_SRC_DIR/companion"
cp -R "$REPO_DIR/companion" "$APP_SRC_DIR/companion"

echo "2/5 Creating isolated virtual environment (Python 3.10+) and installing spotDL + yt-dlp + Menu Bar support..."
if [ -x "$VENV_DIR/bin/python" ]; then
  if ! "$VENV_DIR/bin/python" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    echo "Previous venv used Python < 3.10 — rebuilding with $PYTHON_BIN..."
    rm -rf "$VENV_DIR"
  fi
fi
if [ ! -d "$VENV_DIR" ]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install --upgrade pip >/dev/null
"$VENV_DIR/bin/pip" install --upgrade spotdl yt-dlp rumps

echo "3/5 Ensuring ffmpeg is available..."
if ! command -v ffmpeg >/dev/null 2>&1 && [ ! -f "$HOME/.spotdl/ffmpeg" ]; then
  if command -v brew >/dev/null 2>&1; then
    brew install ffmpeg
  else
    "$VENV_DIR/bin/spotdl" --download-ffmpeg
  fi
else
  echo "ffmpeg already available."
fi

echo "4/5 Creating macOS app bundle at $APP_BUNDLE..."
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"

cat > "$APP_BUNDLE/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>Spotlist</string>
  <key>CFBundleDisplayName</key>
  <string>Spotlist</string>
  <key>CFBundleIdentifier</key>
  <string>com.spotlist.companion</string>
  <key>CFBundleVersion</key>
  <string>1.0.0</string>
  <key>CFBundleShortVersionString</key>
  <string>1.0.0</string>
  <key>CFBundleExecutable</key>
  <string>Spotlist</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>LSUIElement</key>
  <true/>
</dict>
</plist>
PLIST

cat > "$APP_BUNDLE/Contents/MacOS/Spotlist" <<LAUNCHER
#!/usr/bin/env bash
export PATH="/opt/homebrew/bin:/usr/local/bin:\$PATH"
export PYTHONPATH="$APP_SRC_DIR"
exec "$VENV_DIR/bin/python" -m companion.main
LAUNCHER
chmod +x "$APP_BUNDLE/Contents/MacOS/Spotlist"

echo "5/5 Installing login auto-start LaunchAgent..."
launchctl bootout "gui/$(id -u)" "$LAUNCH_AGENT" >/dev/null 2>&1 || launchctl unload "$LAUNCH_AGENT" >/dev/null 2>&1 || true
pkill -f "companion.main" >/dev/null 2>&1 || true
sleep 1
: > "$LOG_PATH"

sed \
  -e "s|__APP_EXEC__|$APP_BUNDLE/Contents/MacOS/Spotlist|g" \
  -e "s|__LOG_PATH__|$LOG_PATH|g" \
  "$SCRIPT_DIR/com.spotlist.companion.plist.template" > "$LAUNCH_AGENT"

launchctl bootstrap "gui/$(id -u)" "$LAUNCH_AGENT" 2>/dev/null || launchctl load -w "$LAUNCH_AGENT"

echo ""
echo "Waiting for Spotlist companion to come online..."
HEALTHY=0
for _ in $(seq 1 15); do
  if curl -fsS http://127.0.0.1:47321/api/health >/dev/null 2>&1; then
    sleep 3
    if curl -fsS http://127.0.0.1:47321/api/health >/dev/null 2>&1; then
      HEALTHY=1
      break
    fi
  fi
  sleep 1
done

if [ "$HEALTHY" -ne 1 ]; then
  echo ""
  echo "⚠️ Spotlist companion did not stay online. Recent log ($LOG_PATH):"
  tail -n 30 "$LOG_PATH" || true
  exit 1
fi

echo ""
echo "✅ Spotlist is installed and running in your macOS Menu Bar (♫)!"
echo "   Dashboard: http://127.0.0.1:47321"
echo "   Chrome/Arc/Brave Extension folder: $REPO_DIR/extension"
echo ""
open "http://127.0.0.1:47321"
