"""Localhost HTTP API server and built-in Web Dashboard host for Spotlist."""

from __future__ import annotations

import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from companion import __version__
from companion.config import ConfigStore, Preset
from companion.macos_bridge import (
    detect_spotify_context,
    pick_folder_dialog,
    reveal_in_finder,
)
from companion.queue_manager import QueueManager
from companion.spotdl_runner import SpotdlCommandError, check_environment
from companion.sync_manager import SyncManager

WEB_DIR = Path(__file__).resolve().parent / "web"
ALLOWED_ORIGIN_PREFIXES = (
    "chrome-extension://",
    "safari-web-extension://",
    "moz-extension://",
    "http://127.0.0.1:",
    "http://localhost:",
)
ALLOWED_EXACT_ORIGINS = {
    "https://open.spotify.com",
    "http://127.0.0.1",
    "http://localhost",
}


def is_trusted_origin(origin: str | None) -> bool:
    if not origin:
        return True
    if origin in ALLOWED_EXACT_ORIGINS:
        return True
    return any(origin.startswith(prefix) for prefix in ALLOWED_ORIGIN_PREFIXES)


class SpotlistHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        config_store: ConfigStore,
        queue_manager: QueueManager,
        sync_manager: SyncManager,
    ):
        self.config_store = config_store
        self.queue_manager = queue_manager
        self.sync_manager = sync_manager
        super().__init__(server_address, SpotlistRequestHandler)


class SpotlistRequestHandler(BaseHTTPRequestHandler):
    server: SpotlistHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _cors_headers(self) -> dict[str, str]:
        origin = self.headers.get("Origin")
        headers: dict[str, str] = {
            "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
            "Access-Control-Allow-Private-Network": "true",
            "Vary": "Origin",
        }
        if origin and is_trusted_origin(origin):
            headers["Access-Control-Allow-Origin"] = origin
        return headers

    def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in self._cors_headers().items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, file_path: Path) -> None:
        if not file_path.is_file():
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return
        data = file_path.read_bytes()
        mime, _ = mimetypes.guess_type(str(file_path))
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        if length > 262_144:
            raise ValueError("Request payload too large.")
        raw = self.rfile.read(length).decode("utf-8")
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            raise ValueError("Expected JSON object.")
        return data

    def _require_trusted_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not is_trusted_origin(origin):
            self._send_json(
                {"error": "Origin not permitted to control Spotlist."},
                HTTPStatus.FORBIDDEN,
            )
            return False
        return True

    def do_OPTIONS(self) -> None:
        if not self._require_trusted_origin():
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        for k, v in self._cors_headers().items():
            self.send_header(k, v)
        self.end_headers()

    def do_GET(self) -> None:
        path = urlparse(self.path).path

        if path == "/" or path == "/index.html":
            self._send_file(WEB_DIR / "index.html")
            return
        if path in ("/styles.css", "/render.js", "/app.js"):
            self._send_file(WEB_DIR / path.lstrip("/"))
            return

        if path == "/api/health":
            cfg = self.server.config_store.load()
            self._send_json(
                {
                    "status": "ok",
                    "version": __version__,
                    "environment": check_environment(cfg.spotdl_path),
                    "queue_summary": self.server.queue_manager.summary(),
                    "sync_count": len(self.server.sync_manager.list_syncs()),
                }
            )
            return

        if path == "/api/config":
            self._send_json({"config": self.server.config_store.load().to_dict()})
            return

        if path == "/api/jobs":
            self._send_json(
                {
                    "jobs": [j.to_dict() for j in self.server.queue_manager.list_jobs()],
                    "summary": self.server.queue_manager.summary(),
                }
            )
            return

        if path == "/api/syncs":
            self._send_json(
                {"syncs": [s.to_dict() for s in self.server.sync_manager.list_syncs()]}
            )
            return

        if path == "/api/system/detect":
            self._send_json({"detected": detect_spotify_context()})
            return

        self._send_json({"error": "Endpoint not found"}, HTTPStatus.NOT_FOUND)

    def do_PUT(self) -> None:
        if not self._require_trusted_origin():
            return
        path = urlparse(self.path).path
        try:
            body = self._read_json()
        except ValueError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/config":
            updated = self.server.config_store.update_settings(body)
            self._send_json({"config": updated.to_dict()})
            return

        self._send_json({"error": "Endpoint not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if not self._require_trusted_origin():
            return
        path = urlparse(self.path).path
        try:
            body = self._read_json()
        except ValueError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        try:
            if path == "/api/downloads":
                job = self.server.queue_manager.enqueue_download(
                    url=str(body.get("url", "")),
                    title=body.get("title"),
                    preset_id=body.get("preset_id"),
                    output_dir=body.get("output_dir"),
                )
                self._send_json({"job": job.to_dict()}, HTTPStatus.CREATED)
                return

            if path == "/api/presets":
                preset = Preset.from_dict(body)
                updated = self.server.config_store.upsert_preset(preset)
                self._send_json({"config": updated.to_dict()}, HTTPStatus.CREATED)
                return

            if path == "/api/jobs/clear":
                cleared = self.server.queue_manager.clear_finished()
                self._send_json({"cleared": cleared})
                return

            if path.startswith("/api/jobs/") and path.endswith("/cancel"):
                job_id = path.split("/")[3]
                job = self.server.queue_manager.cancel_job(job_id)
                if not job:
                    self._send_json({"error": "Job not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"job": job.to_dict()})
                return

            if path.startswith("/api/jobs/") and path.endswith("/retry"):
                job_id = path.split("/")[3]
                job = self.server.queue_manager.retry_job(job_id)
                self._send_json({"job": job.to_dict()}, HTTPStatus.CREATED)
                return

            if path == "/api/syncs":
                job, entry = self.server.queue_manager.enqueue_sync(
                    url=str(body.get("url", "")),
                    name=body.get("name"),
                    preset_id=body.get("preset_id"),
                    output_dir=body.get("output_dir"),
                    sync_without_deleting=body.get("sync_without_deleting"),
                )
                self._send_json(
                    {"job": job.to_dict(), "sync": entry.to_dict()},
                    HTTPStatus.CREATED,
                )
                return

            if path == "/api/syncs/run-all":
                jobs = self.server.queue_manager.enqueue_sync_all()
                self._send_json(
                    {"jobs": [j.to_dict() for j in jobs], "count": len(jobs)},
                    HTTPStatus.CREATED,
                )
                return

            if path.startswith("/api/syncs/") and path.endswith("/run"):
                sync_id = path.split("/")[3]
                job = self.server.queue_manager.enqueue_sync_by_id(sync_id)
                self._send_json({"job": job.to_dict()}, HTTPStatus.CREATED)
                return

            if path == "/api/system/reveal":
                cfg = self.server.config_store.load()
                target = str(body.get("path") or cfg.download_dir)
                ok = reveal_in_finder(target)
                self._send_json({"revealed": ok, "path": target})
                return

            if path == "/api/system/pick-folder":
                cfg = self.server.config_store.load()
                selected = pick_folder_dialog(body.get("initial_dir") or cfg.download_dir)
                if selected and body.get("save_as_default", True):
                    self.server.config_store.update_settings({"download_dir": selected})
                self._send_json({"path": selected})
                return

        except (SpotdlCommandError, ValueError, KeyError) as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        self._send_json({"error": "Endpoint not found"}, HTTPStatus.NOT_FOUND)

    def do_DELETE(self) -> None:
        if not self._require_trusted_origin():
            return
        path = urlparse(self.path).path

        if path.startswith("/api/syncs/"):
            sync_id = path.split("/")[3]
            removed = self.server.sync_manager.remove(sync_id)
            if not removed:
                self._send_json({"error": "Sync not found"}, HTTPStatus.NOT_FOUND)
                return
            self._send_json({"removed": True, "id": sync_id})
            return

        if path.startswith("/api/presets/"):
            preset_id = path.split("/")[3]
            try:
                updated = self.server.config_store.delete_preset(preset_id)
                self._send_json({"config": updated.to_dict()})
            except ValueError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        self._send_json({"error": "Endpoint not found"}, HTTPStatus.NOT_FOUND)


def create_server(
    host: str,
    port: int,
    config_store: ConfigStore,
    queue_manager: QueueManager,
    sync_manager: SyncManager,
) -> SpotlistHTTPServer:
    return SpotlistHTTPServer(
        (host, port),
        config_store=config_store,
        queue_manager=queue_manager,
        sync_manager=sync_manager,
    )
