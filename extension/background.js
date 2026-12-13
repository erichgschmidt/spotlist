import {
  enqueueDownload,
  enqueueSync,
  getHealth,
  getJobs,
  revealInFinder,
} from "./shared/api_client.js";
import { parseSpotifyUrl } from "./shared/spotify_url.js";

const MENU_DOWNLOAD_ID = "spotlist-download-link";
const MENU_SYNC_ID = "spotlist-sync-link";

function setupContextMenus() {
  if (!chrome.contextMenus) return;
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: MENU_DOWNLOAD_ID,
      title: "Download with Spotlist",
      contexts: ["page", "link"],
      documentUrlPatterns: ["https://open.spotify.com/*"],
    });
    chrome.contextMenus.create({
      id: MENU_SYNC_ID,
      title: "Download & Sync Playlist with Spotlist",
      contexts: ["page", "link"],
      documentUrlPatterns: ["https://open.spotify.com/*"],
    });
  });
}

async function updateBadge() {
  try {
    const health = await getHealth();
    const pending = health?.queue_summary?.pending || 0;
    if (pending > 0) {
      await chrome.action.setBadgeText({ text: String(pending) });
      await chrome.action.setBadgeBackgroundColor({ color: "#1DB954" });
    } else {
      await chrome.action.setBadgeText({ text: "" });
    }
  } catch {
    await chrome.action.setBadgeText({ text: "" });
  }
}

chrome.runtime.onInstalled.addListener(() => {
  setupContextMenus();
  updateBadge();
});

chrome.runtime.onStartup?.addListener(() => {
  setupContextMenus();
  updateBadge();
});

chrome.contextMenus?.onClicked.addListener(async (info, tab) => {
  const targetUrl = info.linkUrl || info.pageUrl || tab?.url || "";
  const parsed = parseSpotifyUrl(targetUrl);
  if (!parsed) return;

  const title = (tab?.title || "").replace(/\s*\|\s*Spotify$/i, "").trim();
  try {
    if (info.menuItemId === MENU_SYNC_ID) {
      await enqueueSync({ url: parsed.canonicalUrl, name: title });
    } else {
      await enqueueDownload({ url: parsed.canonicalUrl, title });
    }
    await updateBadge();
  } catch (err) {
    console.warn("Spotlist companion request failed:", err);
  }
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  (async () => {
    try {
      if (message?.type === "SPOTLIST_DOWNLOAD") {
        const res = await enqueueDownload({
          url: message.url,
          title: message.title,
          preset_id: message.preset_id,
        });
        await updateBadge();
        sendResponse({ ok: true, data: res });
        return;
      }

      if (message?.type === "SPOTLIST_SYNC") {
        const res = await enqueueSync({
          url: message.url,
          name: message.title,
          preset_id: message.preset_id,
        });
        await updateBadge();
        sendResponse({ ok: true, data: res });
        return;
      }

      if (message?.type === "SPOTLIST_REVEAL") {
        const res = await revealInFinder(message.path || "");
        sendResponse({ ok: true, data: res });
        return;
      }

      if (message?.type === "SPOTLIST_HEALTH") {
        const res = await getHealth();
        await updateBadge();
        sendResponse({ ok: true, data: res });
        return;
      }

      if (message?.type === "SPOTLIST_ACTIVE_JOB") {
        const res = await getJobs();
        const active = (res.jobs || []).find(
          (j) => j.status === "running" || j.status === "queued"
        );
        await updateBadge();
        sendResponse({ ok: true, data: { active: active || null, summary: res.summary } });
        return;
      }

      sendResponse({ ok: false, error: "Unknown message type" });
    } catch (err) {
      sendResponse({
        ok: false,
        error: err instanceof Error ? err.message : String(err),
      });
    }
  })();
  return true;
});
