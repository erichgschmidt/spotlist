"""Background download & sync queue manager for Spotlist."""

from __future__ import annotations

import json
import queue
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from companion.config import DEFAULT_DATA_DIR, ConfigStore
from companion.spotdl_runner import (
    SpotdlCommandError,
    SubprocessExecutor,
    build_download_command,
    build_sync_command,
    parse_progress_line,
    parse_spotify_url,
    resolve_spotdl_binary,
)
from companion.sync_manager import SyncEntry, SyncManager

MAX_LOG_LINES = 120
MAX_HISTORY_JOBS = 100


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_valid_sync_file(path: Path) -> bool:
    """Return True only if an existing .spotdl file is non-empty valid JSON."""
    try:
        if not path.is_file() or path.stat().st_size < 2:
            return False
        parsed = json.loads(path.read_text(encoding="utf-8"))
        return isinstance(parsed, (dict, list)) and bool(parsed)
    except (OSError, ValueError):
        return False


@dataclass
class Job:
    id: str
    mode: str
    url: str
    kind: str
    title: str
    preset_id: str
    output_dir: str
    sync_id: str | None = None
    sync_file: str | None = None
    sync_without_deleting: bool = True
    status: str = "queued"
    phase: str = "Queued"
    progress: int = 0
    total_tracks: int = 0
    completed_tracks: int = 0
    skipped_tracks: int = 0
    failed_tracks: int = 0
    current_track: str = ""
    last_log: str = ""
    logs: list[str] = field(default_factory=list)
    error: str = ""
    command: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now_iso)
    started_at: str | None = None
    last_output_at: str | None = None
    finished_at: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Job":
        return cls(
            id=str(data["id"]),
            mode=str(data.get("mode", "download")),
            url=str(data["url"]),
            kind=str(data.get("kind", "track")),
            title=str(data.get("title", "Spotify Item")),
            preset_id=str(data.get("preset_id", "playlist-mp3")),
            output_dir=str(data.get("output_dir", "")),
            sync_id=data.get("sync_id"),
            sync_file=data.get("sync_file"),
            sync_without_deleting=bool(data.get("sync_without_deleting", True)),
            status=str(data.get("status", "completed")),
            phase=str(data.get("phase", "")),
            progress=int(data.get("progress", 0)),
            total_tracks=int(data.get("total_tracks", 0)),
            completed_tracks=int(data.get("completed_tracks", 0)),
            skipped_tracks=int(data.get("skipped_tracks", 0)),
            failed_tracks=int(data.get("failed_tracks", 0)),
            current_track=str(data.get("current_track", "")),
            last_log=str(data.get("last_log", "")),
            logs=list(data.get("logs", []))[-MAX_LOG_LINES:],
            error=str(data.get("error", "")),
            command=list(data.get("command", [])),
            created_at=str(data.get("created_at", _now_iso())),
            started_at=data.get("started_at"),
            last_output_at=data.get("last_output_at"),
            finished_at=data.get("finished_at"),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class QueueManager:
    """Thread-safe sequential worker queue for spotdl downloads and syncs."""

    def __init__(
        self,
        config_store: ConfigStore,
        sync_manager: SyncManager,
        executor: Any | None = None,
        history_path: Path | None = None,
        on_job_finished: Callable[[Job], None] | None = None,
    ):
        self.config_store = config_store
        self.sync_manager = sync_manager
        self.executor = executor or SubprocessExecutor()
        self.history_path = history_path or (DEFAULT_DATA_DIR / "history.json")
        self.on_job_finished = on_job_finished

        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._cancelled: set[str] = set()
        self._work_queue: queue.Queue[str | None] = queue.Queue()
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._load_history()

    def _load_history(self) -> None:
        if not self.history_path.exists():
            return
        try:
            raw = json.loads(self.history_path.read_text(encoding="utf-8"))
            for item in raw if isinstance(raw, list) else []:
                job = Job.from_dict(item)
                if job.status in ("queued", "running"):
                    job.status = "cancelled"
                    job.phase = "Interrupted"
                    job.error = "Interrupted when companion stopped."
                self._jobs[job.id] = job
        except (OSError, ValueError, KeyError):
            self._jobs = {}

    def _save_history(self) -> None:
        with self._lock:
            ordered = self.list_jobs()[:MAX_HISTORY_JOBS]
            self.history_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.history_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps([j.to_dict() for j in ordered], indent=2),
                encoding="utf-8",
            )
            tmp.replace(self.history_path)

    def start(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._stop_event.clear()
        self._worker = threading.Thread(
            target=self._run_loop, name="spotlist-worker", daemon=True
        )
        self._worker.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            for job_id, job in self._jobs.items():
                if job.status in ("queued", "running"):
                    self._cancelled.add(job_id)
        self._work_queue.put(None)
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=3)

    def _find_active_duplicate(self, url: str, mode: str) -> Job | None:
        for job in self._jobs.values():
            if job.url == url and job.mode == mode and job.status in ("queued", "running"):
                return job
        return None

    def enqueue_download(
        self,
        url: str,
        title: str | None = None,
        preset_id: str | None = None,
        output_dir: str | None = None,
    ) -> Job:
        resource = parse_spotify_url(url)
        cfg = self.config_store.load()
        preset = cfg.get_preset(preset_id)
        target_dir = str(Path(output_dir or cfg.download_dir).expanduser())
        display_title = (title or "").strip() or f"Spotify {resource.kind.title()}"

        with self._lock:
            dup = self._find_active_duplicate(resource.canonical_url, "download")
            if dup:
                return dup
            job = Job(
                id=uuid.uuid4().hex[:10],
                mode="download",
                url=resource.canonical_url,
                kind=resource.kind,
                title=display_title,
                preset_id=preset.id,
                output_dir=target_dir,
            )
            self._jobs[job.id] = job
        self._save_history()
        self._work_queue.put(job.id)
        return job

    def enqueue_sync(
        self,
        url: str,
        name: str | None = None,
        preset_id: str | None = None,
        output_dir: str | None = None,
        sync_without_deleting: bool | None = None,
    ) -> tuple[Job, SyncEntry]:
        cfg = self.config_store.load()
        preset = cfg.get_preset(preset_id)
        target_dir = str(Path(output_dir or cfg.download_dir).expanduser())
        keep_removed = (
            cfg.sync_without_deleting_default
            if sync_without_deleting is None
            else bool(sync_without_deleting)
        )
        entry = self.sync_manager.add_or_update(
            url=url,
            name=name,
            output_dir=target_dir,
            preset_id=preset.id,
            sync_without_deleting=keep_removed,
        )
        job = self._enqueue_sync_entry(entry)
        return job, entry

    def enqueue_sync_by_id(self, sync_id: str) -> Job:
        entry = self.sync_manager.get(sync_id)
        if not entry:
            raise KeyError(f"Synced playlist '{sync_id}' not found.")
        return self._enqueue_sync_entry(entry)

    def enqueue_sync_all(self) -> list[Job]:
        return [self._enqueue_sync_entry(entry) for entry in self.sync_manager.list_syncs()]

    def _enqueue_sync_entry(self, entry: SyncEntry) -> Job:
        with self._lock:
            dup = self._find_active_duplicate(entry.url, "sync")
            if dup:
                return dup
            job = Job(
                id=uuid.uuid4().hex[:10],
                mode="sync",
                url=entry.url,
                kind=entry.kind,
                title=f"Sync: {entry.name}",
                preset_id=entry.preset_id,
                output_dir=entry.output_dir,
                sync_id=entry.id,
                sync_file=entry.sync_file,
                sync_without_deleting=entry.sync_without_deleting,
            )
            self._jobs[job.id] = job
        self._save_history()
        self._work_queue.put(job.id)
        return job

    def cancel_job(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            if job.status in ("queued", "running"):
                self._cancelled.add(job_id)
                if job.status == "queued":
                    job.status = "cancelled"
                    job.phase = "Cancelled"
                    job.finished_at = _now_iso()
                    self._save_history()
                else:
                    job.phase = "Cancelling…"
            return job

    def retry_job(self, job_id: str) -> Job:
        with self._lock:
            existing = self._jobs.get(job_id)
            if not existing:
                raise KeyError(f"Job '{job_id}' not found.")
        if existing.mode == "sync" and existing.sync_id:
            return self.enqueue_sync_by_id(existing.sync_id)
        return self.enqueue_download(
            url=existing.url,
            title=existing.title,
            preset_id=existing.preset_id,
            output_dir=existing.output_dir,
        )

    def clear_finished(self) -> int:
        with self._lock:
            to_delete = [
                job_id
                for job_id, job in self._jobs.items()
                if job.status in ("completed", "failed", "cancelled")
            ]
            for job_id in to_delete:
                del self._jobs[job_id]
            self._save_history()
            return len(to_delete)

    def get_job(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self) -> list[Job]:
        with self._lock:
            return sorted(
                self._jobs.values(), key=lambda item: item.created_at, reverse=True
            )

    def summary(self) -> dict[str, int]:
        with self._lock:
            active = sum(1 for j in self._jobs.values() if j.status == "running")
            queued = sum(1 for j in self._jobs.values() if j.status == "queued")
            completed = sum(1 for j in self._jobs.values() if j.status == "completed")
            failed = sum(1 for j in self._jobs.values() if j.status == "failed")
            return {
                "active": active,
                "queued": queued,
                "pending": active + queued,
                "completed": completed,
                "failed": failed,
            }

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                job_id = self._work_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if job_id is None:
                break
            self._execute_job(job_id)

    def _execute_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job_id in self._cancelled:
                if job and job.status != "cancelled":
                    job.status = "cancelled"
                    job.phase = "Cancelled"
                    job.finished_at = _now_iso()
                    self._save_history()
                return
            job.status = "running"
            job.phase = "Starting spotDL…"
            job.started_at = _now_iso()
            job.last_output_at = job.started_at
            job.progress = 3

        cfg = self.config_store.load()
        preset = cfg.get_preset(job.preset_id)
        spotdl_bin = resolve_spotdl_binary(cfg.spotdl_path) or "spotdl"
        output_path = Path(job.output_dir).expanduser()

        try:
            if job.mode == "sync" and job.sync_file:
                sync_file = Path(job.sync_file).expanduser()
                sync_file.parent.mkdir(parents=True, exist_ok=True)
                has_valid_sync = _is_valid_sync_file(sync_file)
                if not has_valid_sync and sync_file.exists():
                    sync_file.unlink(missing_ok=True)
                use_url = None if has_valid_sync else job.url
                cmd = build_sync_command(
                    spotdl_bin=spotdl_bin,
                    sync_file=sync_file,
                    output_dir=output_path,
                    preset=preset,
                    url=use_url,
                    sync_without_deleting=job.sync_without_deleting,
                )
            else:
                cmd = build_download_command(
                    spotdl_bin=spotdl_bin,
                    url=job.url,
                    output_dir=output_path,
                    preset=preset,
                )
            with self._lock:
                job.command = cmd
        except SpotdlCommandError as exc:
            self._finish_job(job, status="failed", error=str(exc))
            return

        def handle_line(line: str) -> None:
            event = parse_progress_line(line)
            now = _now_iso()
            with self._lock:
                job.last_output_at = now
                job.last_log = line[:180]
                job.logs.append(line)
                if len(job.logs) > MAX_LOG_LINES:
                    job.logs = job.logs[-MAX_LOG_LINES:]
                if "phase" in event:
                    job.phase = str(event["phase"])
                if "total_tracks" in event:
                    job.total_tracks = int(event["total_tracks"])
                if "title" in event and job.title.startswith("Spotify "):
                    job.title = str(event["title"])
                if event.get("track_done"):
                    job.completed_tracks += 1
                    job.current_track = str(event.get("current_track", ""))
                if event.get("track_skipped"):
                    job.skipped_tracks += 1
                    job.current_track = str(event.get("current_track", ""))
                if event.get("track_failed"):
                    job.failed_tracks += 1
                processed = job.completed_tracks + job.skipped_tracks + job.failed_tracks
                if job.total_tracks > 0:
                    pct = int((processed / job.total_tracks) * 95) + 3
                    job.progress = min(98, max(5, pct))
                    if processed >= job.total_tracks and job.mode == "sync":
                        job.phase = "Finalizing .spotdl sync file…"

        try:
            exit_code = self.executor.run(
                cmd=cmd,
                cwd=output_path,
                on_line=handle_line,
                is_cancelled=lambda: job_id in self._cancelled or self._stop_event.is_set(),
            )
        except FileNotFoundError:
            self._finish_job(
                job,
                status="failed",
                error="spotdl executable not found. Run macos/install-mac.command or set spotdl_path in Settings.",
            )
            return
        except Exception as exc:  # pragma: no cover - defensive fallback
            self._finish_job(job, status="failed", error=str(exc))
            return

        if job_id in self._cancelled:
            self._finish_job(job, status="cancelled", error="Cancelled by user.")
        elif exit_code == 0:
            self._finish_job(job, status="completed", error="")
        else:
            last_log = job.logs[-1] if job.logs else f"spotdl exited with code {exit_code}"
            self._finish_job(job, status="failed", error=last_log)

    def _finish_job(self, job: Job, status: str, error: str) -> None:
        with self._lock:
            job.status = status
            job.error = error
            job.finished_at = _now_iso()
            if status == "completed":
                job.progress = 100
                job.phase = (
                    f"Done ({job.failed_tracks} track error(s))"
                    if job.failed_tracks > 0
                    else "Completed"
                )
            elif status == "cancelled":
                job.phase = "Cancelled"
            else:
                job.phase = "Failed"
        if job.mode == "sync" and job.sync_id:
            clean_name = job.title.removeprefix("Sync: ").strip()
            self.sync_manager.mark_synced(
                job.sync_id,
                status=status,
                tracks_count=job.total_tracks
                or (job.completed_tracks + job.skipped_tracks),
                resolved_name=clean_name,
            )
        self._save_history()
        if self.on_job_finished:
            try:
                self.on_job_finished(job)
            except Exception:
                pass
