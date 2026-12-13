"""Spotify URL parsing, spotDL v4 CLI command building, and subprocess execution."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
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
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_FOUND_RE = re.compile(
    r"Found\s+(\d+)\s+songs?\s+in\s+(.+?)\s*\(([^)]+)\)", re.IGNORECASE
)
_DOWNLOADED_RE = re.compile(r'Downloaded\s+"([^"]+)"', re.IGNORECASE)
_SKIPPING_RE = re.compile(r"Skipping\s+(.+?)(?:\s*\(|$)", re.IGNORECASE)
_ERROR_LINE_RE = re.compile(
    r"(AudioProviderError|LookupError|FFmpegError|DownloaderError|Error downloading|Failed to download)",
    re.IGNORECASE,
)
_RATE_LIMIT_RE = re.compile(
    r"(rate(?:/request)?[\s-]?limit|retry will occur after:?\s+\d+|\b429\b)",
    re.IGNORECASE,
)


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

    extra_tokens: list[str] = []
    if preset.extra_args.strip():
        try:
            extra_tokens = shlex.split(preset.extra_args)
        except ValueError as exc:
            raise SpotdlCommandError(f"Invalid extra spotdl flags: {exc}") from exc

    # Use plain line-buffered output and surface per-track errors cleanly
    if "--simple-tui" not in extra_tokens:
        flags.append("--simple-tui")
    if "--print-errors" not in extra_tokens:
        flags.append("--print-errors")

    flags.extend(extra_tokens)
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


def clean_output_line(line: str) -> str:
    """Strip ANSI escape sequences and control noise from a spotdl output line."""
    return _ANSI_RE.sub("", line or "").strip()


def parse_progress_line(line: str) -> dict[str, object]:
    """Extract structured progress metadata and phase from a spotdl stdout line."""
    text = clean_output_line(line)
    if not text:
        return {}

    found = _FOUND_RE.search(text)
    if found:
        return {
            "total_tracks": int(found.group(1)),
            "title": found.group(2).strip(),
            "phase": "Downloading tracks…",
        }

    downloaded = _DOWNLOADED_RE.search(text)
    if downloaded:
        return {
            "track_done": True,
            "current_track": downloaded.group(1).strip(),
            "phase": "Downloading tracks…",
        }

    skipping = _SKIPPING_RE.search(text)
    if skipping:
        return {
            "track_skipped": True,
            "current_track": skipping.group(1).strip(),
            "phase": "Checking existing tracks…",
        }

    if _RATE_LIMIT_RE.search(text):
        return {
            "phase": "Spotify API rate limit — waiting to retry…",
            "rate_limited": True,
        }

    if _ERROR_LINE_RE.search(text):
        return {
            "track_failed": True,
            "error_line": text,
            "phase": "Downloading (some tracks had errors)…",
        }

    lower = text.lower()
    if "processing query" in lower or "fetching" in lower:
        return {"phase": "Fetching Spotify metadata…"}
    if "saved" in lower and ".spotdl" in lower:
        return {"phase": "Updating .spotdl sync file…"}
    if "deleting" in lower or "deleted" in lower:
        return {"phase": "Cleaning removed playlist tracks…"}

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
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    }


def _terminate_process_tree(proc: subprocess.Popen[str]) -> None:
    """Reliably terminate spotdl and any child ffmpeg/yt-dlp subprocesses."""
    if proc.poll() is not None:
        return

    if sys.platform != "win32":
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGTERM)
        except OSError:
            proc.terminate()
    else:
        proc.terminate()

    try:
        proc.wait(timeout=1.5)
        return
    except subprocess.TimeoutExpired:
        pass

    if sys.platform != "win32":
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, signal.SIGKILL)
        except OSError:
            proc.kill()
    else:
        proc.kill()


class SubprocessExecutor:
    """Executes spotdl non-interactively with immediate process-group cancellation."""

    def run(
        self,
        cmd: list[str],
        cwd: Path,
        on_line: Callable[[str], None],
        is_cancelled: Callable[[], bool],
    ) -> int:
        cwd.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        extra_paths = [
            "/opt/homebrew/bin",
            "/usr/local/bin",
            str(Path.home() / ".spotlist/venv/bin"),
        ]
        env["PATH"] = os.pathsep.join(extra_paths + [env.get("PATH", "")])
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["NO_COLOR"] = "1"

        popen_kwargs: dict[str, object] = {
            "cwd": str(cwd),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
            "env": env,
        }
        if sys.platform != "win32":
            popen_kwargs["start_new_session"] = True

        proc = subprocess.Popen(cmd, **popen_kwargs)  # type: ignore[arg-type]
        done_event = threading.Event()

        def cancel_watcher() -> None:
            while not done_event.wait(0.2):
                if is_cancelled():
                    _terminate_process_tree(proc)
                    return

        watcher = threading.Thread(target=cancel_watcher, daemon=True)
        watcher.start()

        assert proc.stdout is not None
        try:
            while True:
                raw_line = proc.stdout.readline()
                if not raw_line:
                    break
                if is_cancelled():
                    _terminate_process_tree(proc)
                    break
                for segment in raw_line.replace("\r", "\n").splitlines():
                    cleaned = clean_output_line(segment)
                    if cleaned:
                        on_line(cleaned)
            return proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _terminate_process_tree(proc)
            return proc.wait()
        finally:
            done_event.set()
            _terminate_process_tree(proc)
            try:
                proc.stdout.close()
            except Exception:
                pass
            watcher.join(timeout=1)
