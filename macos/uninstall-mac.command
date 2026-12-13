#!/usr/bin/env bash
set -euo pipefail

LAUNCH_AGENT="$HOME/Library/LaunchAgents/com.spotlist.companion.plist"
APP_BUNDLE="$HOME/Applications/Spotlist.app"
SPOTLIST_HOME="$HOME/.spotlist"

echo "Stopping Spotlist background service..."
launchctl bootout "gui/$(id -u)" "$LAUNCH_AGENT" >/dev/null 2>&1 || launchctl unload "$LAUNCH_AGENT" >/dev/null 2>&1 || true
rm -f "$LAUNCH_AGENT"

echo "Removing Spotlist.app and virtual environment..."
rm -rf "$APP_BUNDLE" "$SPOTLIST_HOME/venv" "$SPOTLIST_HOME/app"

echo ""
echo "✅ Spotlist has been uninstalled."
echo "   Your downloaded music and settings (~/.spotlist/config.json) were left untouched."
