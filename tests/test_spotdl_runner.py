"""Unit tests for Spotify URL parsing, spotdl command building, and progress parsing."""

import unittest
from pathlib import Path

from companion.config import Preset
from companion.spotdl_runner import (
    SpotdlCommandError,
    build_download_command,
    build_sync_command,
    parse_progress_line,
    parse_spotify_url,
    sanitize_folder_name,
)


class TestSpotifyUrlParser(unittest.TestCase):
    def test_parses_standard_playlist_url_with_query_params(self):
        parsed = parse_spotify_url(
            "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=abc123"
        )
        self.assertEqual(parsed.kind, "playlist")
        self.assertEqual(parsed.item_id, "37i9dQZF1DXcBWIGoYBM5M")
        self.assertEqual(
            parsed.canonical_url,
            "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
        )

    def test_parses_localized_intl_track_url(self):
        parsed = parse_spotify_url(
            "https://open.spotify.com/intl-en/track/4cOdK2wGLETKBW3PvgPWqT?si=xyz"
        )
        self.assertEqual(parsed.kind, "track")
        self.assertEqual(parsed.item_id, "4cOdK2wGLETKBW3PvgPWqT")
        self.assertEqual(
            parsed.canonical_url,
            "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT",
        )

    def test_parses_spotify_desktop_uri(self):
        parsed = parse_spotify_url("spotify:album:4aawyAB9vmqN3uQ7FjRGTy")
        self.assertEqual(parsed.kind, "album")
        self.assertEqual(parsed.item_id, "4aawyAB9vmqN3uQ7FjRGTy")
        self.assertEqual(
            parsed.canonical_url,
            "https://open.spotify.com/album/4aawyAB9vmqN3uQ7FjRGTy",
        )

    def test_rejects_non_spotify_url(self):
        with self.assertRaises(SpotdlCommandError):
            parse_spotify_url("https://example.com/playlist/12345")

    def test_rejects_shell_injection_payload(self):
        with self.assertRaises(SpotdlCommandError):
            parse_spotify_url("https://open.spotify.com/track/abc;rm -rf /")


class TestCommandBuilder(unittest.TestCase):
    def setUp(self):
        self.preset = Preset(
            id="playlist-mp3",
            name="Playlist Folders (MP3 320k)",
            output_template="{list-name}/{artists} - {title}.{output-ext}",
            audio_format="mp3",
            bitrate="320k",
            lyrics=["genius", "synced"],
            generate_lrc=True,
            overwrite="skip",
            extra_args="--threads 4",
        )

    def test_builds_download_command_with_all_preset_flags(self):
        cmd = build_download_command(
            spotdl_bin="/usr/local/bin/spotdl",
            url="https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=test",
            output_dir=Path("/Users/test/Music/Spotlist"),
            preset=self.preset,
        )
        self.assertEqual(cmd[0], "/usr/local/bin/spotdl")
        self.assertEqual(cmd[1], "download")
        self.assertEqual(
            cmd[2], "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
        )
        self.assertIn("--format", cmd)
        self.assertEqual(cmd[cmd.index("--format") + 1], "mp3")
        self.assertIn("--bitrate", cmd)
        self.assertEqual(cmd[cmd.index("--bitrate") + 1], "320k")
        self.assertIn("--generate-lrc", cmd)
        self.assertIn("--overwrite", cmd)
        self.assertEqual(cmd[cmd.index("--overwrite") + 1], "skip")
        self.assertIn("--lyrics", cmd)
        lyrics_idx = cmd.index("--lyrics")
        self.assertEqual(cmd[lyrics_idx + 1 : lyrics_idx + 3], ["genius", "synced"])
        self.assertIn("--threads", cmd)
        self.assertEqual(cmd[cmd.index("--threads") + 1], "4")
        out_val = cmd[cmd.index("--output") + 1]
        self.assertTrue(out_val.endswith("{list-name}/{artists} - {title}.{output-ext}"))

    def test_builds_initial_sync_command_with_save_file(self):
        sync_file = Path("/Users/test/Music/Spotlist/Chill/Chill.spotdl")
        cmd = build_sync_command(
            spotdl_bin="spotdl",
            sync_file=sync_file,
            output_dir=Path("/Users/test/Music/Spotlist"),
            preset=self.preset,
            url="https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
            sync_without_deleting=True,
        )
        self.assertEqual(cmd[0:2], ["spotdl", "sync"])
        self.assertIn("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M", cmd)
        self.assertIn("--save-file", cmd)
        self.assertEqual(cmd[cmd.index("--save-file") + 1], str(sync_file))
        self.assertIn("--sync-without-deleting", cmd)

    def test_builds_existing_sync_command_from_spotdl_file(self):
        sync_file = Path("/Users/test/Music/Spotlist/Chill/Chill.spotdl")
        cmd = build_sync_command(
            spotdl_bin="spotdl",
            sync_file=sync_file,
            output_dir=Path("/Users/test/Music/Spotlist"),
            preset=self.preset,
            url=None,
            sync_without_deleting=False,
        )
        self.assertEqual(cmd[0:3], ["spotdl", "sync", str(sync_file)])
        self.assertNotIn("--save-file", cmd)
        self.assertNotIn("--sync-without-deleting", cmd)

    def test_rejects_invalid_format(self):
        bad_preset = Preset(
            id="bad",
            name="Bad",
            output_template="{title}.{output-ext}",
            audio_format="exe",
            bitrate="auto",
        )
        with self.assertRaises(SpotdlCommandError):
            build_download_command(
                spotdl_bin="spotdl",
                url="https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT",
                output_dir=Path("/tmp/music"),
                preset=bad_preset,
            )


class TestProgressAndSanitization(unittest.TestCase):
    def test_parses_found_songs_line(self):
        event = parse_progress_line('Found 12 songs in Chill Vibes (Playlist)')
        self.assertEqual(event.get("total_tracks"), 12)
        self.assertEqual(event.get("title"), "Chill Vibes")

    def test_parses_downloaded_line(self):
        event = parse_progress_line('Downloaded "Daft Punk - One More Time": https://music.youtube.com/watch?v=123')
        self.assertTrue(event.get("track_done"))
        self.assertEqual(event.get("current_track"), "Daft Punk - One More Time")

    def test_parses_skipping_line(self):
        event = parse_progress_line('Skipping Daft Punk - Digital Love (file already exists)')
        self.assertTrue(event.get("track_skipped"))
        self.assertEqual(event.get("current_track"), "Daft Punk - Digital Love")

    def test_parses_rate_limit_and_track_error_lines(self):
        rl = parse_progress_line("Your application has reached a rate/request limit. Retry will occur after: 45 s")
        self.assertTrue(rl.get("rate_limited"))
        self.assertIn("rate limit", str(rl.get("phase", "")).lower())

        err = parse_progress_line("AudioProviderError: YT-DLP download error - Some Track")
        self.assertTrue(err.get("track_failed"))

    def test_command_includes_simple_tui_and_print_errors(self):
        preset = Preset(id="p", name="P")
        cmd = build_download_command(
            spotdl_bin="spotdl",
            url="https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT",
            output_dir=Path("/tmp/music"),
            preset=preset,
        )
        self.assertIn("--simple-tui", cmd)
        self.assertIn("--print-errors", cmd)

    def test_sanitizes_folder_names_for_macos(self):
        self.assertEqual(sanitize_folder_name("Road Trip: 2026 / Chill*"), "Road Trip 2026 Chill")
        self.assertEqual(sanitize_folder_name("   "), "Spotify Playlist")


if __name__ == "__main__":
    unittest.main()
