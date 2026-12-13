"""Integration tests for the Spotlist local HTTP companion server."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from companion.config import ConfigStore
from companion.queue_manager import QueueManager
from companion.server import create_server
from companion.sync_manager import SyncManager
from tests.test_queue_and_sync import FakeExecutor


class TestServerAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.tmp.name)
        self.config_store = ConfigStore(self.base_dir / "config.json")
        self.config_store.update_settings({"download_dir": str(self.base_dir / "Music")})
        self.sync_manager = SyncManager(self.base_dir / "syncs.json")
        self.executor = FakeExecutor(delay=0.01)
        self.queue = QueueManager(
            config_store=self.config_store,
            sync_manager=self.sync_manager,
            executor=self.executor,
            history_path=self.base_dir / "history.json",
        )
        self.queue.start()
        self.server = create_server(
            host="127.0.0.1",
            port=0,
            config_store=self.config_store,
            queue_manager=self.queue,
            sync_manager=self.sync_manager,
        )
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        import threading

        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.queue.stop()
        self.tmp.cleanup()

    def _request(self, method, path, payload=None, origin="https://open.spotify.com"):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Origin": origin}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        with urlopen(req, timeout=5) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, dict(resp.headers), body

    def test_health_and_dashboard_html(self):
        status, headers, body = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "https://open.spotify.com")

        status, _, html = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("Spotlist", html)

    def test_blocks_untrusted_origin_on_post(self):
        with self.assertRaises(HTTPError) as ctx:
            self._request(
                "POST",
                "/api/downloads",
                payload={"url": "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT"},
                origin="https://evil.example.com",
            )
        self.assertEqual(ctx.exception.code, 403)

    def test_download_and_sync_endpoints(self):
        status, _, body = self._request(
            "POST",
            "/api/downloads",
            payload={
                "url": "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
                "title": "Coding Chill",
                "preset_id": "playlist-mp3",
            },
        )
        self.assertEqual(status, 201)
        job = json.loads(body)["job"]
        self.assertEqual(job["title"], "Coding Chill")

        # Wait briefly for fake executor to finish
        time.sleep(0.15)
        status, _, body = self._request("GET", "/api/jobs")
        self.assertEqual(status, 200)
        jobs = json.loads(body)["jobs"]
        self.assertEqual(jobs[0]["status"], "completed")

        # Create a synced playlist
        status, _, body = self._request(
            "POST",
            "/api/syncs",
            payload={
                "url": "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
                "name": "Coding Chill",
                "sync_without_deleting": True,
            },
        )
        self.assertEqual(status, 201)
        sync_id = json.loads(body)["sync"]["id"]

        status, _, body = self._request("GET", "/api/syncs")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["syncs"]), 1)

        status, _, _ = self._request("DELETE", f"/api/syncs/{sync_id}")
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
