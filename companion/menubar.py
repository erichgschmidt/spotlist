"""Native macOS Menu Bar app for Spotlist (powered by rumps when available)."""

from __future__ import annotations

import sys
import traceback
import webbrowser
from typing import Any

from companion.config import ConfigStore
from companion.macos_bridge import (
    get_active_browser_spotify_url,
    get_clipboard_text,
    get_spotify_app_current_track,
    pick_folder_dialog,
    reveal_in_finder,
    send_notification,
)
from companion.queue_manager import QueueManager
from companion.spotdl_runner import SpotdlCommandError, parse_spotify_url
from companion.sync_manager import SyncManager


def _clear_submenu_safely(submenu: Any) -> None:
    """Only clear a rumps submenu if its underlying NSMenu has been initialized."""
    if getattr(submenu, "_menu", None) is not None:
        submenu.clear()


def _hide_dock_icon() -> None:
    """Keep Spotlist strictly as a macOS Menu Bar accessory with no Dock bounce."""
    try:
        import AppKit

        app = AppKit.NSApplication.sharedApplication()
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    except Exception:
        pass


def build_menubar_app(
    rumps: Any,
    config_store: ConfigStore,
    queue_manager: QueueManager,
    sync_manager: SyncManager,
    dashboard_url: str,
) -> Any:
    """Construct the Spotlist rumps.App instance (separated for testability)."""

    class SpotlistMenuBar(rumps.App):
        def __init__(self) -> None:
            super().__init__("♫", quit_button=None)
            self._last_preset_sig: Any = None
            self._last_recent_sig: Any = None

            self.status_item = rumps.MenuItem("Status: Ready")
            self.status_item.set_callback(None)
            self.preset_menu = rumps.MenuItem("Active Preset")
            self.recent_menu = rumps.MenuItem("Recent Downloads")

            self._populate_presets(force=True)
            self._populate_recent(force=True)

            self.menu = [
                self.status_item,
                None,
                rumps.MenuItem(
                    "Download Active Browser Tab (Safari / Chrome)",
                    callback=self.download_browser_tab,
                ),
                rumps.MenuItem(
                    "Download Current Spotify App Track",
                    callback=self.download_spotify_track,
                ),
                rumps.MenuItem(
                    "Download Copied Spotify Link",
                    callback=self.download_clipboard,
                ),
                rumps.MenuItem("Sync All Playlists Now", callback=self.sync_all),
                None,
                self.preset_menu,
                self.recent_menu,
                None,
                rumps.MenuItem("Open Spotlist Dashboard", callback=self.open_dashboard),
                rumps.MenuItem(
                    "Reveal Music Folder in Finder", callback=self.open_music_folder
                ),
                rumps.MenuItem("Change Download Folder…", callback=self.choose_folder),
                None,
                rumps.MenuItem("Quit Spotlist", callback=self.quit_app),
            ]
            self.timer = rumps.Timer(self._on_tick, 2)
            self.timer.start()

        def _populate_presets(self, force: bool = False) -> None:
            cfg = config_store.load()
            sig = (cfg.default_preset_id, tuple((p.id, p.name) for p in cfg.presets))
            if not force and sig == self._last_preset_sig:
                return
            self._last_preset_sig = sig

            _clear_submenu_safely(self.preset_menu)
            for preset in cfg.presets:
                prefix = "✓ " if preset.id == cfg.default_preset_id else "   "
                item = rumps.MenuItem(
                    f"{prefix}{preset.name}",
                    callback=self._make_preset_cb(preset.id),
                )
                self.preset_menu.add(item)

        def _populate_recent(self, force: bool = False) -> None:
            jobs = queue_manager.list_jobs()[:6]
            sig = tuple((j.id, j.status, j.title, j.output_dir) for j in jobs)
            if not force and sig == self._last_recent_sig:
                return
            self._last_recent_sig = sig

            _clear_submenu_safely(self.recent_menu)
            if not jobs:
                empty = rumps.MenuItem("No downloads yet")
                empty.set_callback(None)
                self.recent_menu.add(empty)
                return

            icons = {
                "running": "⏳",
                "queued": "🕒",
                "completed": "✅",
                "failed": "⚠️",
                "cancelled": "✕",
            }
            for job in jobs:
                badge = icons.get(job.status, "•")
                label = f"{badge} {job.title[:36]}"
                self.recent_menu.add(
                    rumps.MenuItem(label, callback=self._make_reveal_cb(job.output_dir))
                )

        def _refresh_dynamic_menus(self) -> None:
            try:
                self._populate_presets()
                self._populate_recent()
            except Exception:
                traceback.print_exc(file=sys.stderr)

        def _make_preset_cb(self, preset_id: str) -> Any:
            def _select(_: Any) -> None:
                config_store.update_settings({"default_preset_id": preset_id})
                self._populate_presets(force=True)

            return _select

        def _make_reveal_cb(self, path: str) -> Any:
            def _open(_: Any) -> None:
                reveal_in_finder(path)

            return _open

        def _on_tick(self, _: Any) -> None:
            try:
                summary = queue_manager.summary()
                pending = summary["pending"]
                if pending > 0:
                    self.title = f"♫ ↓{pending}"
                    self.status_item.title = (
                        f"Downloading ({summary['active']} active, {summary['queued']} queued)"
                    )
                else:
                    self.title = "♫"
                    sync_count = len(sync_manager.list_syncs())
                    self.status_item.title = f"Ready • {sync_count} synced playlist(s)"
                self._refresh_dynamic_menus()
            except Exception:
                traceback.print_exc(file=sys.stderr)

        def download_browser_tab(self, _: Any) -> None:
            hit = get_active_browser_spotify_url()
            if not hit:
                send_notification(
                    "Spotlist",
                    "Open a Spotify track, album, or playlist in Safari or Chrome first.",
                )
                return
            queue_manager.enqueue_download(url=hit["url"], title=hit["title"])
            send_notification("Spotlist", f"Queued from {hit['source']}: {hit['title']}")

        def download_spotify_track(self, _: Any) -> None:
            hit = get_spotify_app_current_track()
            if not hit:
                send_notification(
                    "Spotlist", "Play a track in the Spotify desktop app first."
                )
                return
            queue_manager.enqueue_download(url=hit["url"], title=hit["title"])
            send_notification("Spotlist", f"Queued track: {hit['title']}")

        def download_clipboard(self, _: Any) -> None:
            clip = get_clipboard_text()
            try:
                parsed = parse_spotify_url(clip)
                queue_manager.enqueue_download(url=parsed.canonical_url)
                send_notification("Spotlist", f"Queued {parsed.kind} from clipboard.")
            except SpotdlCommandError:
                send_notification(
                    "Spotlist", "Copy a Spotify track, album, or playlist link first."
                )

        def sync_all(self, _: Any) -> None:
            jobs = queue_manager.enqueue_sync_all()
            if not jobs:
                send_notification(
                    "Spotlist",
                    "No synced playlists configured yet. Open Dashboard to add one.",
                )
            else:
                send_notification("Spotlist", f"Syncing {len(jobs)} playlist(s)...")

        def open_dashboard(self, _: Any) -> None:
            webbrowser.open(dashboard_url)

        def open_music_folder(self, _: Any) -> None:
            reveal_in_finder(config_store.load().download_dir)

        def choose_folder(self, _: Any) -> None:
            chosen = pick_folder_dialog(config_store.load().download_dir)
            if chosen:
                config_store.update_settings({"download_dir": chosen})
                send_notification("Spotlist", f"Download folder updated to {chosen}")

        def quit_app(self, _: Any) -> None:
            queue_manager.stop()
            rumps.quit_application()

    return SpotlistMenuBar()


def run_menubar_app(
    config_store: ConfigStore,
    queue_manager: QueueManager,
    sync_manager: SyncManager,
    dashboard_url: str,
) -> bool:
    """Launch the native macOS Menu Bar app. Returns False if rumps is unavailable."""
    try:
        import rumps
    except ImportError:
        return False

    _hide_dock_icon()
    app = build_menubar_app(
        rumps=rumps,
        config_store=config_store,
        queue_manager=queue_manager,
        sync_manager=sync_manager,
        dashboard_url=dashboard_url,
    )
    app.run()
    return True
