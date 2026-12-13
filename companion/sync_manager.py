"""Persistent registry for spotDL .spotdl synced playlists."""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from companion.config import DEFAULT_DATA_DIR
from companion.spotdl_runner import parse_spotify_url, sanitize_folder_name


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class SyncEntry:
    id: str
    name: str
    url: str
    kind: str
    output_dir: str
    sync_file: str
    preset_id: str
    sync_without_deleting: bool = True
    created_at: str = ""
    last_synced_at: str | None = None
    last_status: str = "never"
    tracks_count: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SyncEntry":
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            url=str(data["url"]),
            kind=str(data.get("kind", "playlist")),
            output_dir=str(data["output_dir"]),
            sync_file=str(data["sync_file"]),
            preset_id=str(data.get("preset_id", "playlist-mp3")),
            sync_without_deleting=bool(data.get("sync_without_deleting", True)),
            created_at=str(data.get("created_at", "")),
            last_synced_at=data.get("last_synced_at"),
            last_status=str(data.get("last_status", "never")),
            tracks_count=int(data.get("tracks_count", 0)),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SyncManager:
    """Manages tracked playlists synchronized via spotDL .spotdl files."""

    def __init__(self, path: Path | None = None):
        self.path = path or (DEFAULT_DATA_DIR / "syncs.json")
        self._lock = threading.RLock()
        self._entries: dict[str, SyncEntry] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for item in raw if isinstance(raw, list) else []:
                entry = SyncEntry.from_dict(item)
                self._entries[entry.id] = entry
        except (OSError, ValueError, KeyError):
            self._entries = {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        payload = [entry.to_dict() for entry in self._entries.values()]
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def list_syncs(self) -> list[SyncEntry]:
        with self._lock:
            return sorted(
                self._entries.values(),
                key=lambda item: item.created_at,
                reverse=True,
            )

    def get(self, sync_id: str) -> SyncEntry | None:
        with self._lock:
            return self._entries.get(sync_id)

    def find_by_url(self, canonical_url: str) -> SyncEntry | None:
        with self._lock:
            for entry in self._entries.values():
                if entry.url == canonical_url:
                    return entry
            return None

    def add_or_update(
        self,
        url: str,
        name: str | None,
        output_dir: str,
        preset_id: str,
        sync_without_deleting: bool = True,
    ) -> SyncEntry:
        resource = parse_spotify_url(url)
        with self._lock:
            existing = self.find_by_url(resource.canonical_url)
            display_name = (name or "").strip() or (
                existing.name if existing else f"Spotify {resource.kind.title()} {resource.item_id[:6]}"
            )
            folder_name = sanitize_folder_name(display_name)
            base_out = Path(output_dir).expanduser()
            sync_dir = base_out / folder_name
            sync_file = sync_dir / f"{folder_name}.spotdl"

            if existing:
                existing.name = display_name
                existing.output_dir = str(base_out)
                existing.preset_id = preset_id
                existing.sync_without_deleting = sync_without_deleting
                if not Path(existing.sync_file).exists():
                    existing.sync_file = str(sync_file)
                self._save()
                return existing

            entry = SyncEntry(
                id=uuid.uuid4().hex[:10],
                name=display_name,
                url=resource.canonical_url,
                kind=resource.kind,
                output_dir=str(base_out),
                sync_file=str(sync_file),
                preset_id=preset_id,
                sync_without_deleting=sync_without_deleting,
                created_at=_now_iso(),
            )
            self._entries[entry.id] = entry
            self._save()
            return entry

    def mark_synced(
        self,
        sync_id: str,
        status: str,
        tracks_count: int | None = None,
        resolved_name: str | None = None,
    ) -> SyncEntry | None:
        with self._lock:
            entry = self._entries.get(sync_id)
            if not entry:
                return None
            entry.last_status = status
            entry.last_synced_at = _now_iso()
            if tracks_count is not None and tracks_count > 0:
                entry.tracks_count = tracks_count
            if resolved_name and entry.name.startswith("Spotify "):
                entry.name = resolved_name
            self._save()
            return entry

    def remove(self, sync_id: str) -> bool:
        with self._lock:
            if sync_id not in self._entries:
                return False
            del self._entries[sync_id]
            self._save()
            return True
