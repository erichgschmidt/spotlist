const WEB_URL_RE =
  /^https?:\/\/open\.spotify\.com\/(?:intl-[a-z]{2}(?:-[a-z]{2})?\/)?(track|album|playlist|artist)\/([A-Za-z0-9]{10,40})(?:[/?#].*)?$/i;
const URI_RE = /^spotify:(track|album|playlist|artist):([A-Za-z0-9]{10,40})$/i;

export function parseSpotifyUrl(raw) {
  if (!raw || typeof raw !== "string") return null;
  const trimmed = raw.trim();
  const match = trimmed.match(WEB_URL_RE) || trimmed.match(URI_RE);
  if (!match) return null;
  const kind = match[1].toLowerCase();
  const id = match[2];
  return {
    kind,
    id,
    canonicalUrl: `https://open.spotify.com/${kind}/${id}`,
  };
}

export function isDownloadableSpotifyPage(url) {
  return parseSpotifyUrl(url) !== null;
}

export function formatResourceLabel(kind) {
  const labels = {
    playlist: "Playlist",
    album: "Album",
    track: "Track",
    artist: "Artist",
  };
  return labels[String(kind || "").toLowerCase()] || "Spotify Item";
}
