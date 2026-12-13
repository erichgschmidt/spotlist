"""Unit tests for configuration, sync registry, and queue manager."""

import tempfile
import time
import unittest
from pathlib import Path

from companion.config import ConfigStore, Preset
from companion.queue_manager import QueueManager
from companion.sync_manager import SyncManager


class FakeExecutor:
    """Deterministic fake spotdl process executor for fast unit tests."""

    def __init__(self, lines=None, exit_code=0, delay=0.02):
        self.lines = lines or [
            "Found 2 songs in Focus Flow (Playlist)",
            'Downloaded "Artist A - Track 1": https://music.youtube.com/watch?v=1',
            'Downloaded "Artist B - Track 2": https://music.youtube.com/watch?v=2',
        ]
        self.exit_code = exit_code
        self.delay = delay
        self.invocations = []

    def run(self, cmd, cwd, on_line, is_cancelled):
        self.invocations.append({"cmd": list(cmd), "cwd": str(cwd)})
        for line in self.lines:
            if is_cancelled():
                return -15
            on_line(line)
            time.sleep(self.delay)
        return self.exit_code


class TestConfigAndSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.tmp.name)
        self.config_store = ConfigStore(self.base_dir / "config.json")
        self.sync_manager = SyncManager(self.base_dir / "syncs.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_creates_default_presets_and_persists_changes(self):
        cfg = self.config_store.load()
        self.assertGreaterEqual(len(cfg.presets), 4)
        self.assertEqual(cfg.default_preset_id, "playlist-mp3")

        custom = Preset(
            id="opus-fast",
            name="Opus Fast",
            output_template="{list-name}/{title}.{output-ext}",
            audio_format="opus",
            bitrate="disable",
        )
        updated = self.config_store.upsert_preset(custom)
        self.assertTrue(any(p.id == "opus-fast" for p in updated.presets))

        reloaded = self.config_store.load()
        self.assertTrue(any(p.id == "opus-fast" for p in reloaded.presets))

    def test_sync_registry_crud(self):
        entry = self.sync_manager.add_or_update(
            url="https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
            name="Today's Top Hits",
            output_dir=str(self.base_dir / "Music"),
            preset_id="playlist-mp3",
            sync_without_deleting=True,
        )
        self.assertTrue(entry.sync_file.endswith(".spotdl"))
        self.assertEqual(len(self.sync_manager.list_syncs()), 1)

        self.sync_manager.mark_synced(entry.id, status="completed", tracks_count=50)
        fetched = self.sync_manager.get(entry.id)
        self.assertEqual(fetched.last_status, "completed")
        self.assertEqual(fetched.tracks_count, 50)
        self.assertIsNotNone(fetched.last_synced_at)

        removed = self.sync_manager.remove(entry.id)
        self.assertTrue(removed)
        self.assertEqual(len(self.sync_manager.list_syncs()), 0)


class TestQueueManager(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.tmp.name)
        self.config_store = ConfigStore(self.base_dir / "config.json")
        self.config_store.update_settings({"download_dir": str(self.base_dir / "Music")})
        self.sync_manager = SyncManager(self.base_dir / "syncs.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_enqueues_and_completes_download_job(self):
        executor = FakeExecutor()
        queue = QueueManager(
            config_store=self.config_store,
            sync_manager=self.sync_manager,
            executor=executor,
            history_path=self.base_dir / "history.json",
        )
        queue.start()
        try:
            job = queue.enqueue_download(
                url="https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
                title="Focus Flow",
            )
            deadline = time.time() + 5
            while time.time() < deadline:
                state = queue.get_job(job.id)
                if state and state.status in ("completed", "failed"):
                    break
                time.sleep(0.05)

            final = queue.get_job(job.id)
            self.assertEqual(final.status, "completed")
            self.assertEqual(final.total_tracks, 2)
            self.assertEqual(final.completed_tracks, 2)
            self.assertEqual(final.progress, 100)
            self.assertEqual(len(executor.invocations), 1)
        finally:
            queue.stop()

    def test_enqueues_and_tracks_sync_job(self):
        executor = FakeExecutor()
        queue = QueueManager(
            config_store=self.config_store,
            sync_manager=self.sync_manager,
            executor=executor,
            history_path=self.base_dir / "history.json",
        )
        queue.start()
        try:
            job, sync_entry = queue.enqueue_sync(
                url="https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
                name="Gym Mix",
                sync_without_deleting=True,
            )
            deadline = time.time() + 5
            while time.time() < deadline:
                state = queue.get_job(job.id)
                if state and state.status in ("completed", "failed"):
                    break
                time.sleep(0.05)

            final = queue.get_job(job.id)
            self.assertEqual(final.status, "completed")
            updated_sync = self.sync_manager.get(sync_entry.id)
            self.assertEqual(updated_sync.last_status, "completed")
            self.assertEqual(updated_sync.tracks_count, 2)
        finally:
            queue.stop()


if __name__ == "__main__":
    unittest.main()
