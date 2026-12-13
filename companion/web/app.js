(() => {
  const state = {
    config: null,
    jobs: [],
    syncs: [],
    expandedLogs: new Set(),
  };

  const $ = (id) => document.getElementById(id);

  async function api(path, options = {}) {
    const resp = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || `Request failed (${resp.status})`);
    }
    return data;
  }

  let toastTimer = null;
  function showToast(message, isError = false) {
    const el = $("statusToast");
    el.textContent = message;
    el.classList.toggle("error", isError);
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 4500);
  }

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  async function loadHealth() {
    try {
      const data = await api("/api/health");
      const badge = $("envBadge");
      const env = data.environment || {};
      if (env.spotdl_found && env.ffmpeg_found) {
        badge.textContent = "spotDL + ffmpeg Ready";
        badge.className = "badge ok";
      } else if (env.spotdl_found) {
        badge.textContent = "spotDL Ready (ffmpeg missing)";
        badge.className = "badge warn";
      } else {
        badge.textContent = "spotDL not found — run Mac installer";
        badge.className = "badge warn";
      }
    } catch {
      $("envBadge").textContent = "Companion Offline";
      $("envBadge").className = "badge warn";
    }
  }

  async function loadConfig() {
    const { config } = await api("/api/config");
    state.config = config;
    $("currentFolderLabel").textContent = config.download_dir;
    $("settingDownloadDir").value = config.download_dir;
    $("settingSpotdlPath").value = config.spotdl_path || "";
    $("settingNotify").checked = Boolean(config.notify_on_complete);
    $("settingKeepRemoved").checked = Boolean(config.sync_without_deleting_default);

    const optionsHtml = config.presets
      .map(
        (p) =>
          `<option value="${escapeHtml(p.id)}"${
            p.id === config.default_preset_id ? " selected" : ""
          }>${escapeHtml(p.name)}</option>`
      )
      .join("");
    $("quickPresetSelect").innerHTML = optionsHtml;
    $("settingDefaultPreset").innerHTML = optionsHtml;
    renderPresets();
  }

  async function loadJobs() {
    const { jobs, summary } = await api("/api/jobs");
    state.jobs = jobs;
    $("queueCount").textContent = summary.pending > 0 ? `${summary.pending} active` : String(jobs.length);
    renderJobs();
  }

  async function loadSyncs() {
    const { syncs } = await api("/api/syncs");
    state.syncs = syncs;
    $("syncCount").textContent = String(syncs.length);
    renderSyncs();
  }

  function renderJobs() {
    const container = $("jobsList");
    if (!state.jobs.length) {
      container.innerHTML = `<div class="empty-state">No downloads yet. Paste a Spotify link above or click <strong>Download</strong> on open.spotify.com.</div>`;
      return;
    }

    container.innerHTML = state.jobs
      .map((job) => {
        const showLogs = state.expandedLogs.has(job.id);
        const trackMeta = job.total_tracks
          ? `${job.completed_tracks + job.skipped_tracks}/${job.total_tracks} tracks`
          : job.current_track || job.kind;
        const canCancel = job.status === "queued" || job.status === "running";
        const canRetry = job.status === "failed" || job.status === "cancelled";
        return `
          <div class="item-card">
            <div class="item-top">
              <div>
                <div class="item-title">
                  <span class="status-tag status-${escapeHtml(job.status)}">${escapeHtml(job.status)}</span>
                  ${escapeHtml(job.title)}
                </div>
                <div class="item-meta">
                  ${escapeHtml(trackMeta)} • Preset: <code>${escapeHtml(job.preset_id)}</code> • Folder: <code>${escapeHtml(job.output_dir)}</code>
                </div>
                ${job.error ? `<div class="item-meta" style="color:#fca5a5;">${escapeHtml(job.error)}</div>` : ""}
              </div>
              <div class="item-actions">
                <button class="btn btn-secondary btn-sm" data-action="reveal" data-path="${escapeHtml(job.output_dir)}">Finder</button>
                <button class="btn btn-secondary btn-sm" data-action="logs" data-id="${escapeHtml(job.id)}">${showLogs ? "Hide Logs" : "Logs"}</button>
                ${canCancel ? `<button class="btn btn-danger btn-sm" data-action="cancel" data-id="${escapeHtml(job.id)}">Cancel</button>` : ""}
                ${canRetry ? `<button class="btn btn-outline btn-sm" data-action="retry" data-id="${escapeHtml(job.id)}">Retry</button>` : ""}
              </div>
            </div>
            <div class="progress-bar"><div class="progress-fill" style="width:${job.progress || 0}%"></div></div>
            ${showLogs ? `<div class="logs-box">${escapeHtml((job.logs || []).join("\n") || "Waiting for spotDL output…")}</div>` : ""}
          </div>
        `;
      })
      .join("");
  }

  function renderSyncs() {
    const container = $("syncsList");
    if (!state.syncs.length) {
      container.innerHTML = `<div class="empty-state">No synced playlists yet. Paste a playlist URL above and click <strong>Download &amp; Sync</strong>.</div>`;
      return;
    }

    container.innerHTML = state.syncs
      .map((entry) => {
        const syncedAt = entry.last_synced_at
          ? new Date(entry.last_synced_at).toLocaleString()
          : "Never";
        const modeLabel = entry.sync_without_deleting ? "Keep removed tracks" : "Mirror (delete removed)";
        return `
          <div class="item-card">
            <div class="item-top">
              <div>
                <div class="item-title">${escapeHtml(entry.name)}</div>
                <div class="item-meta">
                  Last sync: ${escapeHtml(syncedAt)} (${escapeHtml(entry.last_status)}) • ${entry.tracks_count || 0} tracks • ${escapeHtml(modeLabel)}
                </div>
                <div class="item-meta"><code>${escapeHtml(entry.sync_file)}</code></div>
              </div>
              <div class="item-actions">
                <button class="btn btn-primary btn-sm" data-sync-action="run" data-id="${escapeHtml(entry.id)}">Sync Now</button>
                <button class="btn btn-secondary btn-sm" data-sync-action="reveal" data-path="${escapeHtml(entry.sync_file)}">Finder</button>
                <button class="btn btn-danger btn-sm" data-sync-action="delete" data-id="${escapeHtml(entry.id)}">Remove</button>
              </div>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderPresets() {
    const container = $("presetsList");
    if (!state.config) return;
    container.innerHTML = state.config.presets
      .map(
        (preset) => `
          <div class="item-card">
            <div class="item-top">
              <div>
                <div class="item-title">
                  ${escapeHtml(preset.name)}
                  ${preset.id === state.config.default_preset_id ? `<span class="status-tag status-completed" style="margin-left:6px;">Default</span>` : ""}
                </div>
                <div class="item-meta">
                  <code>${escapeHtml(preset.output_template)}</code> • ${escapeHtml(preset.audio_format.toUpperCase())} (${escapeHtml(preset.bitrate)}) • Lyrics: ${escapeHtml((preset.lyrics || []).join(", ") || "none")}
                </div>
              </div>
              <div class="item-actions">
                <button class="btn btn-secondary btn-sm" data-preset-action="edit" data-id="${escapeHtml(preset.id)}">Edit</button>
                <button class="btn btn-danger btn-sm" data-preset-action="delete" data-id="${escapeHtml(preset.id)}">Delete</button>
              </div>
            </div>
          </div>
        `
      )
      .join("");
  }

  function setupSafariBookmarklet() {
    const base = window.location.origin;
    const code = `javascript:(function(){var u=location.href;if(!/open\\.spotify\\.com\\/(intl-[a-z-]+\\/)?(track|album|playlist|artist)\\//.test(u)){alert('Open a Spotify track, album, playlist, or artist page first.');return;}fetch('${base}/api/downloads',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:u,title:document.title.replace(/\\s*\\|\\s*Spotify$/,'')})}).then(function(r){return r.json()}).then(function(d){alert(d.error?('Spotlist Error: '+d.error):('Queued in Spotlist: '+d.job.title));}).catch(function(){alert('Spotlist companion is not running on ${base}.');});})();`;
    $("safariBookmarklet").setAttribute("href", code);
  }

  function bindEvents() {
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        $(`tab-${btn.dataset.tab}`).classList.add("active");
      });
    });

    $("downloadBtn").addEventListener("click", async () => {
      const url = $("urlInput").value.trim();
      if (!url) return showToast("Paste a Spotify URL first.", true);
      try {
        const { job } = await api("/api/downloads", {
          method: "POST",
          body: JSON.stringify({ url, preset_id: $("quickPresetSelect").value }),
        });
        $("urlInput").value = "";
        showToast(`Queued download: ${job.title}`);
        loadJobs();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("syncAddBtn").addEventListener("click", async () => {
      const url = $("urlInput").value.trim();
      if (!url) return showToast("Paste a Spotify playlist URL first.", true);
      try {
        const { sync } = await api("/api/syncs", {
          method: "POST",
          body: JSON.stringify({ url, preset_id: $("quickPresetSelect").value }),
        });
        $("urlInput").value = "";
        showToast(`Syncing playlist: ${sync.name}`);
        loadSyncs();
        loadJobs();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("detectBtn").addEventListener("click", async () => {
      try {
        const { detected } = await api("/api/system/detect");
        if (!detected) {
          return showToast("No Spotify link found in Clipboard, Safari, Chrome, or Spotify Desktop.", true);
        }
        $("urlInput").value = detected.url;
        showToast(`Detected from ${detected.source}: ${detected.title}`);
      } catch (err) {
        showToast(err.message, true);
      }
    });

    async function pickFolder() {
      try {
        const { path } = await api("/api/system/pick-folder", {
          method: "POST",
          body: JSON.stringify({ save_as_default: true }),
        });
        if (path) {
          showToast(`Download folder set to ${path}`);
          await loadConfig();
        } else {
          showToast("Native Finder folder picker is available on macOS (or edit the folder path under Settings).");
        }
      } catch (err) {
        showToast(err.message, true);
      }
    }

    $("pickFolderBtn").addEventListener("click", pickFolder);
    $("settingPickFolderBtn").addEventListener("click", pickFolder);

    $("revealRootBtn").addEventListener("click", async () => {
      await api("/api/system/reveal", { method: "POST", body: JSON.stringify({}) });
    });

    $("clearFinishedBtn").addEventListener("click", async () => {
      await api("/api/jobs/clear", { method: "POST" });
      loadJobs();
    });

    $("syncAllBtn").addEventListener("click", async () => {
      const { count } = await api("/api/syncs/run-all", { method: "POST" });
      showToast(count ? `Queued ${count} synced playlist(s).` : "No synced playlists to run.");
      loadJobs();
    });

    $("jobsList").addEventListener("click", async (e) => {
      const btn = e.target.closest("button[data-action]");
      if (!btn) return;
      const action = btn.dataset.action;
      if (action === "reveal") {
        await api("/api/system/reveal", {
          method: "POST",
          body: JSON.stringify({ path: btn.dataset.path }),
        });
      } else if (action === "logs") {
        const id = btn.dataset.id;
        if (state.expandedLogs.has(id)) state.expandedLogs.delete(id);
        else state.expandedLogs.add(id);
        renderJobs();
      } else if (action === "cancel") {
        await api(`/api/jobs/${btn.dataset.id}/cancel`, { method: "POST" });
        loadJobs();
      } else if (action === "retry") {
        await api(`/api/jobs/${btn.dataset.id}/retry`, { method: "POST" });
        loadJobs();
      }
    });

    $("syncsList").addEventListener("click", async (e) => {
      const btn = e.target.closest("button[data-sync-action]");
      if (!btn) return;
      const action = btn.dataset.syncAction;
      if (action === "run") {
        await api(`/api/syncs/${btn.dataset.id}/run`, { method: "POST" });
        showToast("Sync queued.");
        loadJobs();
      } else if (action === "reveal") {
        await api("/api/system/reveal", {
          method: "POST",
          body: JSON.stringify({ path: btn.dataset.path }),
        });
      } else if (action === "delete") {
        await api(`/api/syncs/${btn.dataset.id}`, { method: "DELETE" });
        loadSyncs();
      }
    });

    $("settingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await api("/api/config", {
          method: "PUT",
          body: JSON.stringify({
            download_dir: $("settingDownloadDir").value.trim(),
            default_preset_id: $("settingDefaultPreset").value,
            spotdl_path: $("settingSpotdlPath").value.trim(),
            notify_on_complete: $("settingNotify").checked,
            sync_without_deleting_default: $("settingKeepRemoved").checked,
          }),
        });
        showToast("Settings saved.");
        await loadConfig();
        await loadHealth();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("templateChips").addEventListener("click", (e) => {
      const chip = e.target.closest(".chip");
      if (!chip) return;
      const input = $("presetTemplate");
      const token = chip.dataset.var;
      const start = input.selectionStart || input.value.length;
      const end = input.selectionEnd || input.value.length;
      input.value = input.value.slice(0, start) + token + input.value.slice(end);
      input.focus();
    });

    $("presetForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = $("presetName").value.trim();
      const id =
        $("presetId").value.trim() ||
        name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") ||
        `preset-${Date.now()}`;
      try {
        await api("/api/presets", {
          method: "POST",
          body: JSON.stringify({
            id,
            name,
            output_template: $("presetTemplate").value.trim(),
            audio_format: $("presetFormat").value,
            bitrate: $("presetBitrate").value,
            lyrics: $("presetLyrics").value,
            overwrite: $("presetOverwrite").value,
            generate_lrc: $("presetLrc").checked,
            extra_args: $("presetExtraArgs").value.trim(),
          }),
        });
        showToast(`Saved preset "${name}".`);
        $("presetForm").reset();
        $("presetId").value = "";
        await loadConfig();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    $("presetResetBtn").addEventListener("click", () => {
      $("presetForm").reset();
      $("presetId").value = "";
    });

    $("presetsList").addEventListener("click", async (e) => {
      const btn = e.target.closest("button[data-preset-action]");
      if (!btn || !state.config) return;
      const action = btn.dataset.presetAction;
      const id = btn.dataset.id;
      if (action === "edit") {
        const preset = state.config.presets.find((p) => p.id === id);
        if (!preset) return;
        $("presetId").value = preset.id;
        $("presetName").value = preset.name;
        $("presetTemplate").value = preset.output_template;
        $("presetFormat").value = preset.audio_format;
        $("presetBitrate").value = preset.bitrate;
        $("presetLyrics").value = (preset.lyrics || []).join(", ");
        $("presetOverwrite").value = preset.overwrite;
        $("presetLrc").checked = Boolean(preset.generate_lrc);
        $("presetExtraArgs").value = preset.extra_args || "";
      } else if (action === "delete") {
        try {
          await api(`/api/presets/${id}`, { method: "DELETE" });
          showToast("Preset deleted.");
          await loadConfig();
        } catch (err) {
          showToast(err.message, true);
        }
      }
    });
  }

  async function init() {
    bindEvents();
    setupSafariBookmarklet();
    await Promise.all([loadHealth(), loadConfig(), loadJobs(), loadSyncs()]);
    setInterval(() => {
      loadJobs().catch(() => {});
      loadSyncs().catch(() => {});
    }, 2000);
  }

  init();
})();
