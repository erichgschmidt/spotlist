"""Spotify URL parsing, spotDL v4 CLI command building, and subprocess execution."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from companion.config import Preset

VALID_FORMATS = {"mp3", "m4a", "flac", "opus", "ogg", "wav"}
VALID_OVERWRITE = {"skip", "force", "metadata"}
VALID_LYRICS = {"genius", "musixmatch", "azlyrics", "synced"}

_WEB_URL_RE = re.compile(
    r"^https?://open\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?"
    r"(track|album|playlist|artist)/([A-Za-z0-9]{10,40})(?:[/?#].*)?$",
    re.IGNORECASE,
)
_URI_RE = re.compile(
    r"^spotify:(track|album|playlist|artist):([A-Za-z0-9]{10,40})$",
    re.IGNORECASE,
)
_FOUND_RE = re.compile(r"Found\s+(\d+)\s+songs?\s+in\s+(.+?)\s*\(([^)]+)\)", re.IGNORECASE)
_DOWNLOADED_RE = re.compile(r'Downloaded\s+"([^"]+)"', re.IGNORECASE)
_SKIPPING_RE = re.compile(r"Skipping\s+(.+?)(?:\s*\(|$)", re.IGNORECASE)


class SpotdlCommandError(ValueError):
    """Raised when a Spotify URL or preset cannot safely build a spotdl command."""


@dataclass(frozen=True)
class SpotifyResource:
    kind: str
    item_id: str
    canonical_url: str


def parse_spotify_url(raw: str) -> SpotifyResource:
    """Validate and normalize a Spotify web URL or desktop URI."""
    cleaned = (raw or "").strip()
    match = _WEB_URL_RE.match(cleaned) or _URI_RE.match(cleaned)
    if not match:
        raise SpotdlCommandError(
            "Please provide a valid Spotify track, album, playlist, or artist link."
        )
    kind = match.group(1).lower()
    item_id = match.group(2)
    return SpotifyResource(
        kind=kind,
        item_id=item_id,
        canonical_url=f"https://open.spotify.com/{kind}/{item_id}",
    )


def sanitize_folder_name(name: str) -> str:
    """Produce a clean, macOS/cross-platform safe folder or filename."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:100] if cleaned else "Spotify Playlist"


def _validate_preset(preset: Preset) -> None:
    if preset.audio_format not in VALID_FORMATS:
        raise SpotdlCommandError(
            f"Unsupported audio format '{preset.audio_format}'. "
            f"Choose one of: {', '.join(sorted(VALID_FORMATS))}."
        )
    if preset.overwrite not in VALID_OVERWRITE:
        raise SpotdlCommandError(
            f"Unsupported overwrite mode '{preset.overwrite}'. "
            f"Choose one of: {', '.join(sorted(VALID_OVERWRITE))}."
        )
    for provider in preset.lyrics:
        if provider not in VALID_LYRICS:
            raise SpotdlCommandError(
                f"Unsupported lyrics provider '{provider}'. "
                f"Choose from: {', '.join(sorted(VALID_LYRICS))}."
            )
    if not preset.output_template.strip():
        raise SpotdlCommandError("Output template cannot be empty.")


def _preset_flags(output_dir: Path, preset: Preset) -> list[str]:
    _validate_preset(preset)
    base = str(output_dir).rstrip("/\\")
    template = preset.output_template.lstrip("/\\")
    output_pattern = f"{base}/{template}"

    flags: list[str] = [
        "--output",
        output_pattern,
        "--format",
        preset.audio_format,
        "--overwrite",
        preset.overwrite,
    ]
    if preset.bitrate:
        flags.extend(["--bitrate", preset.bitrate])
    if preset.lyrics:
        flags.append("--lyrics")
        flags.extend(preset.lyrics)
    if preset.generate_lrc:
        flags.append("--generate-lrc")
    if preset.extra_args.strip():
        try:
            flags.extend(shlex.split(preset.extra_args))
        except ValueError as exc:
            raise SpotdlCommandError(f"Invalid extra spotdl flags: {exc}") from exc
    return flags


def build_download_command(
    spotdl_bin: str,
    url: str,
    output_dir: Path,
    preset: Preset,
) -> list[str]:
    """Build a safe spotDL v4 `download` argv list."""
    resource = parse_spotify_url(url)
    return [
        spotdl_bin,
        "download",
        resource.canonical_url,
        *_preset_flags(output_dir, preset),
    ]


def build_sync_command(
    spotdl_bin: str,
    sync_file: Path,
    output_dir: Path,
    preset: Preset,
    url: str | None = None,
    sync_without_deleting: bool = False,
) -> list[str]:
    """Build a safe spotDL v4 `sync` argv list (initial or incremental)."""
    cmd = [spotdl_bin, "sync"]
    if url:
        resource = parse_spotify_url(url)
        cmd.extend([resource.canonical_url, "--save-file", str(sync_file)])
    else:
        cmd.append(str(sync_file))

    cmd.extend(_preset_flags(output_dir, preset))
    if sync_without_deleting:
        cmd.append("--sync-without-deleting")
    return cmd


def parse_progress_line(line: str) -> dict[str, object]:
    """Extract structured progress metadata from a spotdl stdout line."""
    text = (line or "").strip()
    if not text:
        return {}

    found = _FOUND_RE.search(text)
    if found:
        return {
            "total_tracks": int(found.group(1)),
            "title": found.group(2).strip(),
        }

    downloaded = _DOWNLOADED_RE.search(text)
    if downloaded:
        return {
            "track_done": True,
            "current_track": downloaded.group(1).strip(),
        }

    skipping = _SKIPPING_RE.search(text)
    if skipping:
        return {
            "track_skipped": True,
            "current_track": skipping.group(1).strip(),
        }

    return {}


def resolve_spotdl_binary(configured_path: str = "") -> str | None:
    """Locate the spotdl executable across venv, Homebrew, and PATH."""
    candidates: list[Path] = []
    if configured_path.strip():
        candidates.append(Path(configured_path.strip()).expanduser())

    py_dir = Path(sys.executable).resolve().parent
    candidates.extend(
        [
            py_dir / "spotdl",
            py_dir / "spotdl.exe",
            Path.home() / ".spotlist" / "venv" / "bin" / "spotdl",
            Path("/opt/homebrew/bin/spotdl"),
            Path("/usr/local/bin/spotdl"),
            Path.home() / ".local" / "bin" / "spotdl",
        ]
    )
    for path in candidates:
        if path.is_file():
            return str(path)

    return shutil.which("spotdl")


def resolve_ffmpeg_binary() -> str | None:
    """Locate ffmpeg in Homebrew, spotdl cache, or PATH."""
    for path in (
        Path("/opt/homebrew/bin/ffmpeg"),
        Path("/usr/local/bin/ffmpeg"),
        Path.home() / ".spotdl" / "ffmpeg",
    ):
        if path.is_file():
            return str(path)
    return shutil.which("ffmpeg")


def check_environment(configured_spotdl: str = "") -> dict[str, object]:
    spotdl_bin = resolve_spotdl_binary(configured_spotdl)
    ffmpeg_bin = resolve_ffmpeg_binary()
    return {
        "spotdl_found": bool(spotdl_bin),
        "spotdl_path": spotdl_bin or "",
        "ffmpeg_found": bool(ffmpeg_bin),
        "ffmpeg_path": ffmpeg_bin or "",
        "platform": sys.platform,
    }


class SubprocessExecutor:
    """Executes spotdl as a child process without shell interpolation."""

    def run(
        self,
        cmd: list[str],
        cwd: Path,
        on_line: Callable[[str], None],
        is_cancelled: Callable[[], bool],
    ) -> int:
        cwd.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        extra_paths = ["/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".spotlist/venv/bin")]
        env["PATH"] = os.pathsep.join(extra_paths + [env.get("PATH", "")])
        env["PYTHONIOENCODING"] = "utf-8"

        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                if is_cancelled():
                    proc.terminate()
                    break
                line = raw_line.rstrip("\r\n")
                if line:
                    on_line(line)
            if is_cancelled() and proc.poll() is None:
                proc.terminate()
            return proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
