# Spotlist — Zero-Terminal spotDL for macOS

**Spotlist** turns [`spotdl`](https://github.com/spotDL/spotify-downloader) into a smooth, terminal-free macOS experience with:

- **Browser Extension (Chrome / Arc / Brave / Edge + Safari):** Floating **Download** and **Sync** buttons directly on `open.spotify.com` (tracks, albums, playlists, and artists), right-click context menu, and a live queue popup.
- **Native macOS Menu Bar App (`♫`):** Download the active Safari/Chrome tab, the currently playing track in the **Spotify macOS Desktop App**, or a copied Spotify link in one click — plus **Sync All Playlists**, preset switching, and **Reveal in Finder**.
- **Auto-Organized Folders & Presets:** Out-of-the-box presets for `{list-name}/{artists} - {title}.{output-ext}` (MP3 320k / FLAC) and `{artist}/{album}/{track-number} - {title}.{output-ext}` (M4A native), plus a custom preset editor with lyrics, bitrate, overwrite, `.lrc`, and extra CLI flags.
- **Playlist Sync (`.spotdl`):** Keep local folders automatically up to date with `spotdl sync` and an optional **Keep removed tracks** (`--sync-without-deleting`) toggle.
- **Local Web Dashboard (`http://127.0.0.1:47321`):** Live queue progress, logs, Finder integration, native macOS folder picker, and a zero-Xcode Safari Bookmarklet.

---

## Quick Start on macOS

### 1. Get the repo on your Mac
```bash
git clone <your-repo-url>
cd spotlist
```

### 2. Run the one-click macOS installer
Double-click **`macos/install-mac.command`** in Finder (or run it once from Terminal if macOS Gatekeeper asks):
```bash
chmod +x macos/*.command
./macos/install-mac.command
```

What the installer sets up automatically:
- Isolated Python virtual environment in `~/.spotlist/venv` with `spotdl` and `rumps`
- Ensures `ffmpeg` is installed (via Homebrew or `spotdl --download-ffmpeg`)
- Creates **`~/Applications/Spotlist.app`** (runs quietly in the macOS Menu Bar with no Dock clutter)
- Installs a `LaunchAgent` (`~/Library/LaunchAgents/com.spotlist.companion.plist`) so Spotlist auto-starts every time you log in — **no Terminal needed again**
- Opens the Dashboard at `http://127.0.0.1:47321`

### 3. Add the Browser Extension

#### Chrome / Arc / Brave / Edge
1. Open `chrome://extensions` (or `arc://extensions`, `brave://extensions`, `edge://extensions`).
2. Toggle **Developer mode** ON (top right).
3. Click **Load unpacked** and choose the `extension/` folder inside this repo.
4. Visit any playlist, album, track, or artist on `open.spotify.com` — you'll see the **♫ Download / Sync** floating bar and toolbar popup.

#### Safari (3 easy options)
- **No Xcode needed — Menu Bar:** Browse Spotify in Safari, click **♫** in your Mac's Menu Bar → **Download Active Browser Tab (Safari / Chrome)**.
- **No Xcode needed — 1-Click Bookmarklet:** Open `http://127.0.0.1:47321` → **Chrome & Safari Setup**, and drag **♫ Send to Spotlist** onto your Safari Favorites Bar.
- **Native Safari Extension (requires Xcode):** Double-click `macos/build-safari-extension.command`, press Run (`⌘R`) in Xcode once, then enable **Spotlist** in **Safari → Settings → Extensions**.

> **macOS Automation Permission Tip:** The first time you use *"Download Active Browser Tab"* or *"Download Current Spotify App Track"* from the Menu Bar, macOS will ask permission for Spotlist to read the active URL/track from Safari, Chrome, or Spotify. Click **Allow**.

---

## Project Structure

- `companion/` — Localhost HTTP API (`127.0.0.1:47321`), sequential `spotdl` queue worker, `.spotdl` sync registry, macOS AppleScript/Finder bridge, native Menu Bar app (`rumps`), and built-in Web Dashboard (`companion/web/`).
- `extension/` — Manifest V3 browser extension (Chromium + Safari convertible).
- `macos/` — One-click Mac installer, uninstaller, LaunchAgent template, and Safari Web Extension converter.
- `tests/` — Python (`unittest`) and JavaScript (`node --test`) test suites.

---

## Running Tests Locally (Windows or macOS)

```bash
npm test
```

Or run individually:
```bash
python -m unittest discover -s tests -p "test_*.py" -v
node --test tests/test_extension_utils.mjs
```

## Uninstalling on macOS

Double-click **`macos/uninstall-mac.command`** (your downloaded music and `~/.spotlist/config.json` are preserved).
