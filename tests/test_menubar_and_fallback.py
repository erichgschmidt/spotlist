"""Regression tests for macOS rumps Menu Bar initialization and crash-safe HTTP fallback."""

import tempfile
import unittest
from pathlib import Path

from companion.config import ConfigStore
from companion.menubar import build_menubar_app
from companion.queue_manager import QueueManager
from companion.sync_manager import SyncManager
from tests.test_queue_and_sync import FakeExecutor


class StrictFakeMenuItem:
    """Mimics real rumps.MenuItem where _menu is None until the first .add() call."""

    def __init__(self, title, callback=None):
        self.title = title
        self.callback = callback
        self._menu = None
        self.items = []

    def set_callback(self, callback):
        self.callback = callback

    def add(self, item):
        if self._menu is None:
            self._menu = []
        self._menu.append(item)
        self.items.append(item)

    def clear(self):
        if self._menu is None:
            raise AttributeError("'NoneType' object has no attribute 'removeAllItems'")
        self._menu.clear()
        self.items.clear()


class FakeTimer:
    def __init__(self, callback, interval):
        self.callback = callback
        self.interval = interval
        self.started = False

    def start(self):
        self.started = True


class FakeApp:
    def __init__(self, name, quit_button=None):
        self.name = name
        self.title = name
        self.quit_button = quit_button
        self.menu = []

    def run(self):
        return None


class FakeRumpsModule:
    App = FakeApp
    MenuItem = StrictFakeMenuItem
    Timer = FakeTimer

    @staticmethod
    def quit_application():
        return None


class TestMenuBarSubmenuSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.config_store = ConfigStore(base / "config.json")
        self.config_store.update_settings({"download_dir": str(base / "Music")})
        self.sync_manager = SyncManager(base / "syncs.json")
        self.queue_manager = QueueManager(
            config_store=self.config_store,
            sync_manager=self.sync_manager,
            executor=FakeExecutor(),
            history_path=base / "history.json",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_initializes_and_ticks_without_clearing_uninitialized_submenu(self):
        app = build_menubar_app(
            rumps=FakeRumpsModule,
            config_store=self.config_store,
            queue_manager=self.queue_manager,
            sync_manager=self.sync_manager,
            dashboard_url="http://127.0.0.1:47321",
        )
        self.assertTrue(app.timer.started)
        self.assertGreaterEqual(len(app.preset_menu.items), 4)
        self.assertEqual(len(app.recent_menu.items), 1)

        # Simulate periodic timer ticks and dynamic updates
        app._on_tick(None)
        self.assertEqual(app.title, "♫")

        # Select another preset and verify submenu rebuilds cleanly
        app._make_preset_cb("library-m4a")(None)
        self.assertEqual(self.config_store.load().default_preset_id, "library-m4a")
        self.assertTrue(any(item.title.startswith("✓ Artist / Album") for item in app.preset_menu.items))


if __name__ == "__main__":
    unittest.main()
