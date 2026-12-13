"""Configuration and preset storage for Spotlist."""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_DATA_DIR = Path.home() / ".spotlist"
DEFAULT_DOWNLOAD_DIR = Path.home() / "Music" / "Spotlist"
DEFAULT_PORT = 47321


@dataclass
class Preset:
    id: str
    name: str
    output_template: str = "{list-name}/{artists} - {title}.{output-ext}"
    audio_format: str = "mp3"
    bitrate: str = "320k"
    lyrics: list[str] = field(default_factory=lambda: ["genius", "synced"])
    generate_lrc: bool = False
    overwrite: str = "skip"
    extra_args: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Preset":
        lyrics = data.get("lyrics", ["genius"])
        if isinstance(lyrics, str):
            lyrics = [item.strip() for item in lyrics.split(",") if item.strip()]
        return cls(
            id=str(data["id"]).strip(),
            name=str(data["name"]).strip(),
            output_template=str(
                data.get("output_template", "{list-name}/{artists} - {title}.{output-ext}")
            ).strip(),
            audio_format=str(data.get("audio_format", "mp3")).strip().lower(),
            bitrate=str(data.get("bitrate", "320k")).strip().lower(),
            lyrics=[str(x).strip().lower() for x in lyrics if str(x).strip()],
            generate_lrc=bool(data.get("generate_lrc", False)),
            overwrite=str(data.get("overwrite", "skip")).strip().lower(),
            extra_args=str(data.get("extra_args", "")).strip(),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def default_presets() -> list[Preset]:
    return [
        Preset(
            id="playlist-mp3",
            name="Playlist Folders (MP3 320k)",
            output_template="{list-name}/{artists} - {title}.{output-ext}",
            audio_format="mp3",
            bitrate="320k",
            lyrics=["genius", "synced"],
            generate_lrc=False,
            overwrite="skip",
        ),
        Preset(
            id="library-m4a",
            name="Artist / Album Library (M4A Native)",
            output_template="{artist}/{album}/{track-number} - {title}.{output-ext}",
            audio_format="m4a",
            bitrate="disable",
            lyrics=["genius"],
            generate_lrc=False,
            overwrite="skip",
        ),
        Preset(
            id="playlist-flac",
            name="Playlist Folders (FLAC Lossless)",
            output_template="{list-name}/{artists} - {title}.{output-ext}",
            audio_format="flac",
            bitrate="auto",
            lyrics=["genius", "synced"],
            generate_lrc=True,
            overwrite="skip",
        ),
        Preset(
            id="singles-mp3",
            name="Flat Singles (MP3 Auto)",
            output_template="{artists} - {title}.{output-ext}",
            audio_format="mp3",
            bitrate="auto",
            lyrics=["genius"],
            generate_lrc=False,
            overwrite="skip",
        ),
    ]


@dataclass
class AppConfig:
    download_dir: str = field(default_factory=lambda: str(DEFAULT_DOWNLOAD_DIR))
    default_preset_id: str = "playlist-mp3"
    spotdl_path: str = ""
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    notify_on_complete: bool = True
    sync_without_deleting_default: bool = True
    presets: list[Preset] = field(default_factory=default_presets)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppConfig":
        raw_presets = data.get("presets")
        presets = (
            [Preset.from_dict(item) for item in raw_presets]
            if isinstance(raw_presets, list) and raw_presets
            else default_presets()
        )
        preset_ids = {p.id for p in presets}
        default_preset_id = str(data.get("default_preset_id", presets[0].id))
        if default_preset_id not in preset_ids:
            default_preset_id = presets[0].id
        return cls(
            download_dir=str(data.get("download_dir", DEFAULT_DOWNLOAD_DIR)),
            default_preset_id=default_preset_id,
            spotdl_path=str(data.get("spotdl_path", "")),
            host=str(data.get("host", "127.0.0.1")),
            port=int(data.get("port", DEFAULT_PORT)),
            notify_on_complete=bool(data.get("notify_on_complete", True)),
            sync_without_deleting_default=bool(
                data.get("sync_without_deleting_default", True)
            ),
            presets=presets,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "download_dir": self.download_dir,
            "default_preset_id": self.default_preset_id,
            "spotdl_path": self.spotdl_path,
            "host": self.host,
            "port": self.port,
            "notify_on_complete": self.notify_on_complete,
            "sync_without_deleting_default": self.sync_without_deleting_default,
            "presets": [p.to_dict() for p in self.presets],
        }

    def get_preset(self, preset_id: str | None = None) -> Preset:
        target = preset_id or self.default_preset_id
        for preset in self.presets:
            if preset.id == target:
                return preset
        return self.presets[0]


class ConfigStore:
    """Thread-safe persistent JSON configuration store."""

    def __init__(self, path: Path | None = None):
        self.path = path or (DEFAULT_DATA_DIR / "config.json")
        self._lock = threading.RLock()

    def load(self) -> AppConfig:
        with self._lock:
            if not self.path.exists():
                cfg = AppConfig()
                self.save(cfg)
                return cfg
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                return AppConfig.from_dict(raw)
            except (OSError, ValueError, KeyError):
                cfg = AppConfig()
                self.save(cfg)
                return cfg

    def save(self, config: AppConfig) -> AppConfig:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.path.with_suffix(".tmp")
            tmp_path.write_text(
                json.dumps(config.to_dict(), indent=2), encoding="utf-8"
            )
            tmp_path.replace(self.path)
            return config

    def update_settings(self, updates: dict[str, Any]) -> AppConfig:
        with self._lock:
            cfg = self.load()
            if "download_dir" in updates and str(updates["download_dir"]).strip():
                cfg.download_dir = str(Path(str(updates["download_dir"])).expanduser())
            if "default_preset_id" in updates:
                candidate = str(updates["default_preset_id"]).strip()
                if any(p.id == candidate for p in cfg.presets):
                    cfg.default_preset_id = candidate
            if "spotdl_path" in updates:
                cfg.spotdl_path = str(updates["spotdl_path"]).strip()
            if "notify_on_complete" in updates:
                cfg.notify_on_complete = bool(updates["notify_on_complete"])
            if "sync_without_deleting_default" in updates:
                cfg.sync_without_deleting_default = bool(
                    updates["sync_without_deleting_default"]
                )
            return self.save(cfg)

    def upsert_preset(self, preset: Preset) -> AppConfig:
        with self._lock:
            cfg = self.load()
            replaced = False
            for idx, existing in enumerate(cfg.presets):
                if existing.id == preset.id:
                    cfg.presets[idx] = preset
                    replaced = True
                    break
            if not replaced:
                cfg.presets.append(preset)
            return self.save(cfg)

    def delete_preset(self, preset_id: str) -> AppConfig:
        with self._lock:
            cfg = self.load()
            if len(cfg.presets) <= 1:
                raise ValueError("Cannot delete the last remaining preset.")
            cfg.presets = [p for p in cfg.presets if p.id != preset_id]
            if cfg.default_preset_id == preset_id:
                cfg.default_preset_id = cfg.presets[0].id
            return self.save(cfg)
