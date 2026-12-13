"""macOS native integrations (Finder reveal, folder picker, notifications, active tab/Spotify detection)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from companion.spotdl_runner import SpotdlCommandError, parse_spotify_url


def _run_osascript(script: str, timeout: int = 8) -> str | None:
    if sys.platform != "darwin":
        return None
    try:
        proc = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def reveal_in_finder(target_path: str) -> bool:
    """Open a folder or reveal a file in macOS Finder (with cross-platform fallback)."""
    path = Path(target_path).expanduser()
    if not path.exists():
        path = path.parent
    if not path.exists():
        path.mkdir(parents=True, exist_ok=True)

    try:
        if sys.platform == "darwin":
            cmd = ["open", "-R", str(path)] if path.is_file() else ["open", str(path)]
            subprocess.Popen(cmd)
            return True
        if sys.platform == "win32":
            subprocess.Popen(["explorer", str(path)])
            return True
        subprocess.Popen(["xdg-open", str(path)])
        return True
    except OSError:
        return False


def pick_folder_dialog(initial_dir: str | None = None) -> str | None:
    """Open the native macOS Finder folder chooser dialog."""
    if sys.platform != "darwin":
        return None
    prompt = "Choose your Spotlist music download folder:"
    if initial_dir and Path(initial_dir).expanduser().exists():
        escaped = str(Path(initial_dir).expanduser()).replace('"', '\\"')
        script = (
            f'POSIX path of (choose folder with prompt "{prompt}" '
            f'default location POSIX file "{escaped}")'
        )
    else:
        script = f'POSIX path of (choose folder with prompt "{prompt}")'
    result = _run_osascript(script, timeout=120)
    return result.rstrip("/") if result else None


def send_notification(title: str, message: str) -> None:
    """Display a native macOS Notification Center alert."""
    if sys.platform != "darwin":
        return
    safe_title = title.replace("\\", "\\\\").replace('"', '\\"')
    safe_msg = message.replace("\\", "\\\\").replace('"', '\\"')
    _run_osascript(f'display notification "{safe_msg}" with title "{safe_title}"')


def get_clipboard_text() -> str:
    """Read plain text from the macOS clipboard via pbpaste."""
    if sys.platform != "darwin":
        return ""
    try:
        proc = subprocess.run(
            ["pbpaste"], capture_output=True, text=True, timeout=3, check=False
        )
        return proc.stdout.strip() if proc.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def get_active_browser_spotify_url() -> dict[str, str] | None:
    """Detect an open.spotify.com URL from the active Safari or Chromium tab on macOS."""
    if sys.platform != "darwin":
        return None

    checks = [
        (
            "Safari",
            'if application "Safari" is running then tell application "Safari" '
            'to if (count of windows) > 0 then return (URL of current tab of front window) & "||" & (name of current tab of front window)',
        ),
        (
            "Google Chrome",
            'if application "Google Chrome" is running then tell application "Google Chrome" '
            'to if (count of windows) > 0 then return (URL of active tab of front window) & "||" & (title of active tab of front window)',
        ),
        (
            "Arc",
            'if application "Arc" is running then tell application "Arc" '
            'to if (count of windows) > 0 then return (URL of active tab of front window) & "||" & (title of active tab of front window)',
        ),
        (
            "Brave Browser",
            'if application "Brave Browser" is running then tell application "Brave Browser" '
            'to if (count of windows) > 0 then return (URL of active tab of front window) & "||" & (title of active tab of front window)',
        ),
    ]
    for source, script in checks:
        output = _run_osascript(script, timeout=4)
        if not output or "||" not in output:
            continue
        url, title = output.split("||", 1)
        try:
            parsed = parse_spotify_url(url)
            clean_title = title.replace(" | Spotify", "").replace(" - playlist by", " —").strip()
            return {
                "url": parsed.canonical_url,
                "kind": parsed.kind,
                "title": clean_title or f"Spotify {parsed.kind.title()}",
                "source": source,
            }
        except SpotdlCommandError:
            continue
    return None


def get_spotify_app_current_track() -> dict[str, str] | None:
    """Read the currently playing track from the Spotify macOS desktop app."""
    if sys.platform != "darwin":
        return None
    script = (
        'if application "Spotify" is running then tell application "Spotify" '
        'to if player state is playing or player state is paused then '
        'return (spotify url of current track) & "||" & (artist of current track) & " - " & (name of current track)'
    )
    output = _run_osascript(script, timeout=4)
    if not output or "||" not in output:
        return None
    uri, title = output.split("||", 1)
    try:
        parsed = parse_spotify_url(uri)
        return {
            "url": parsed.canonical_url,
            "kind": parsed.kind,
            "title": title.strip() or "Spotify Track",
            "source": "Spotify Desktop",
        }
    except SpotdlCommandError:
        return None


def detect_spotify_context() -> dict[str, str] | None:
    """Try Clipboard -> Active Browser Tab -> Spotify Desktop App."""
    clip = get_clipboard_text()
    if clip:
        try:
            parsed = parse_spotify_url(clip)
            return {
                "url": parsed.canonical_url,
                "kind": parsed.kind,
                "title": f"Clipboard {parsed.kind.title()}",
                "source": "Clipboard",
            }
        except SpotdlCommandError:
            pass

    browser_hit = get_active_browser_spotify_url()
    if browser_hit:
        return browser_hit

    return get_spotify_app_current_track()
