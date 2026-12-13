import {
  DEFAULT_COMPANION_URL,
  cancelJob,
  enqueueDownload,
  enqueueSync,
  getConfig,
  getHealth,
  getJobs,
  revealInFinder,
  runSyncAll,
  updateConfig,
} from "./shared/api_client.js";
import { formatResourceLabel, parseSpotifyUrl } from "./shared/spotify_url.js";

const $ = (id) => document.getElementById(id);

let currentResource = null;
let currentTitle = "";
let online = false;
let lastPresetSig = "";
const cancellingIds = new Set();

function showFeedback(text, isError = false) {
  const el = $("feedback");
  el.textContent = text;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text == null ? "" : String(text);
  return div.innerHTML;
}

async function detectActiveTab() {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs[0];
  const parsed = parseSpotifyUrl(tab?.url || "");
  currentResource = parsed;
  currentTitle = (tab?.title || "")
    .replace(/\s*\|\s*Spotify$/i, "")
    .replace(/\s*-\s*playlist by.*$/i, "")
    .trim();

  if (parsed) {
    $("pageTitle").textContent = `${formatResourceLabel(parsed.kind)}: ${currentTitle || parsed.id}`;
  } else {
    $("pageTitle").textContent =
      "Navigate to a track, album, or playlist on open.spotify.com";
  }
  updateActionButtons();
}

function updateActionButtons() {
  const canUse = online && Boolean(currentResource);
  $("downloadPageBtn").disabled = !canUse;
  $("syncPageBtn").disabled =
    !canUse || !["playlist", "album"].includes(currentResource?.kind);
}

async function refreshCompanion() {
  try {
    await getHealth();
    online = true;
    $("connStatus").textContent = "Connected";
    $("connStatus").className = "status-pill online";
    $("offlineBanner").classList.add("hidden");

    const [{ config }, { jobs }] = await Promise.all([getConfig(), getJobs()]);
    for (const j of jobs) {
      if (j.status !== "running" && j.status !== "queued") {
        cancellingIds.delete(j.id);
      }
    }

    const presetSig = JSON.stringify([
      config.default_preset_id,
      config.presets.map((p) => [p.id, p.name]),
    ]);
    const select = $("presetSelect");
    if (presetSig !== lastPresetSig && document.activeElement !== select) {
      lastPresetSig = presetSig;
      select.innerHTML = config.presets
        .map(
          (p) =>
            `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`
        )
        .join("");
      select.value = config.default_preset_id;
    }

    renderJobs(jobs.slice(0, 5));
  } catch {
    online = false;
    $("connStatus").textContent = "Offline";
    $("connStatus").className = "status-pill offline";
    $("offlineBanner").classList.remove("hidden");
    $("queueList").innerHTML = `<div class="empty">Start Spotlist on your Mac to see queue status.</div>`;
  }
  updateActionButtons();
}

function renderJobs(jobs) {
  const list = $("queueList");
  if (!jobs.length) {
    list.innerHTML = `<div class="empty">Queue is empty.</div>`;
    return;
  }
  list.innerHTML = jobs
    .map((job) => {
      const active = job.status === "running" || job.status === "queued";
      const isCancelling =
        cancellingIds.has(job.id) || job.phase === "Cancelling…";
      const processed =
        (job.completed_tracks || 0) +
        (job.skipped_tracks || 0) +
        (job.failed_tracks || 0);
      const counts = job.total_tracks
        ? `${processed}/${job.total_tracks} (${job.progress || 0}%)`
        : `${job.progress || 0}%`;
      const phase = job.phase || job.status;
      const sub = active ? `${phase} • ${counts}` : `${phase} • ${counts}`;
      const logSnippet =
        active && job.last_log
          ? `<div class="job-log">${escapeHtml(job.last_log)}</div>`
          : "";
      return `
        <div class="job-row">
          <div class="job-top">
            <span class="job-name">${escapeHtml(job.title)}</span>
            ${
              active
                ? `<button class="link-btn danger" data-cancel="${escapeHtml(job.id)}"${isCancelling ? " disabled" : ""}>${isCancelling ? "Cancelling…" : "Cancel"}</button>`
                : `<button class="link-btn" data-reveal="${escapeHtml(job.output_dir)}">Finder</button>`
            }
          </div>
          <div class="job-sub">${escapeHtml(sub)}</div>
          ${logSnippet}
          <div class="bar"><div class="bar-fill" style="width:${job.progress || 0}%"></div></div>
        </div>
      `;
    })
    .join("");
}

$("presetSelect").addEventListener("change", async () => {
  try {
    await updateConfig({ default_preset_id: $("presetSelect").value });
    lastPresetSig = "";
    showFeedback("Default preset synced across Chrome & Dashboard.");
  } catch (err) {
    showFeedback(err.message, true);
  }
});

$("downloadPageBtn").addEventListener("click", async () => {
  if (!currentResource) return;
  try {
    const { job } = await enqueueDownload({
      url: currentResource.canonicalUrl,
      title: currentTitle,
      preset_id: $("presetSelect").value,
    });
    showFeedback(`Queued: ${job.title}`);
    refreshCompanion();
  } catch (err) {
    showFeedback(err.message, true);
  }
});

$("syncPageBtn").addEventListener("click", async () => {
  if (!currentResource) return;
  try {
    const { sync } = await enqueueSync({
      url: currentResource.canonicalUrl,
      name: currentTitle,
      preset_id: $("presetSelect").value,
    });
    showFeedback(`Syncing: ${sync.name}`);
    refreshCompanion();
  } catch (err) {
    showFeedback(err.message, true);
  }
});

$("syncAllBtn").addEventListener("click", async () => {
  try {
    const { count } = await runSyncAll();
    showFeedback(
      count ? `Queued ${count} synced playlist(s).` : "No synced playlists yet."
    );
    refreshCompanion();
  } catch (err) {
    showFeedback(err.message, true);
  }
});

$("revealBtn").addEventListener("click", async () => {
  try {
    await revealInFinder();
  } catch (err) {
    showFeedback(err.message, true);
  }
});

$("dashboardBtn").addEventListener("click", () => {
  chrome.tabs.create({ url: DEFAULT_COMPANION_URL });
});

$("queueList").addEventListener("click", async (e) => {
  const cancelBtn = e.target.closest("[data-cancel]");
  if (cancelBtn) {
    const id = cancelBtn.dataset.cancel;
    cancellingIds.add(id);
    cancelBtn.textContent = "Cancelling…";
    cancelBtn.disabled = true;
    await cancelJob(id);
    setTimeout(refreshCompanion, 350);
    return;
  }
  const revealBtn = e.target.closest("[data-reveal]");
  if (revealBtn) {
    await revealInFinder(revealBtn.dataset.reveal);
  }
});

await detectActiveTab();
await refreshCompanion();
setInterval(refreshCompanion, 1500);
