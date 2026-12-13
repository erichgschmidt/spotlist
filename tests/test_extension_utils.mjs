import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  parseSpotifyUrl,
  isDownloadableSpotifyPage,
  formatResourceLabel,
} from "../extension/shared/spotify_url.js";

const __dirname = dirname(fileURLToPath(import.meta.url));
const rootDir = join(__dirname, "..");

test("parses standard open.spotify.com playlist URL", () => {
  const result = parseSpotifyUrl(
    "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=abc123"
  );
  assert.deepEqual(result, {
    kind: "playlist",
    id: "37i9dQZF1DXcBWIGoYBM5M",
    canonicalUrl: "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
  });
});

test("parses localized intl Spotify track URL", () => {
  const result = parseSpotifyUrl(
    "https://open.spotify.com/intl-de/track/4cOdK2wGLETKBW3PvgPWqT"
  );
  assert.equal(result.kind, "track");
  assert.equal(result.id, "4cOdK2wGLETKBW3PvgPWqT");
  assert.equal(
    result.canonicalUrl,
    "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT"
  );
});

test("parses spotify URI from desktop app", () => {
  const result = parseSpotifyUrl("spotify:artist:4tZwfgrHOc3mvqYlEYSvVi");
  assert.equal(result.kind, "artist");
  assert.equal(result.id, "4tZwfgrHOc3mvqYlEYSvVi");
});

test("returns null for non-downloadable Spotify pages", () => {
  assert.equal(parseSpotifyUrl("https://open.spotify.com/search"), null);
  assert.equal(isDownloadableSpotifyPage("https://open.spotify.com/"), false);
  assert.equal(
    isDownloadableSpotifyPage("https://open.spotify.com/album/4aawyAB9vmqN3uQ7FjRGTy"),
    true
  );
});

test("formats resource labels nicely", () => {
  assert.equal(formatResourceLabel("playlist"), "Playlist");
  assert.equal(formatResourceLabel("track"), "Track");
});

test("extension manifest.json is valid Manifest V3", () => {
  const manifestPath = join(rootDir, "extension", "manifest.json");
  const manifest = JSON.parse(readFileSync(manifestPath, "utf8"));
  assert.equal(manifest.manifest_version, 3);
  assert.ok(manifest.background?.service_worker);
  assert.ok(Array.isArray(manifest.content_scripts));
  assert.ok(manifest.host_permissions.includes("https://open.spotify.com/*"));
});
