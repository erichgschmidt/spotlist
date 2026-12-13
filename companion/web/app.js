(() => {
  const { escapeHtml, renderJobsHtml, renderSyncsHtml, renderPresetsHtml } =
    window.SpotlistRender;

  const state = {
    config: null,
    configSig: "",
    jobs: [],
    syncs: [],
    expandedLogs: new Set(),
    cancellingIds: new Set(),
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

  async function loadHealth() {
    try {
      const data = await api("/api/health");
      const badge = $("envBadge");
      const env = data.environment || {};
      const py = env.python_version ? ` • Py ${env.python_version}` : "";
      if (env.spotdl_found && env.ffmpeg_found) {
        badge.textContent = `spotDL + ffmpeg Ready${py}`;
        badge.className = "badge ok";
      } else if (env.spotdl_found) {
        badge.textContent = `spotDL Ready (ffmpeg missing)${py}`;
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

  async function loadConfig(forceFormUpdate = false) {
    const { config } = await api("/api/config");
    const sig = JSON.stringify({
      download_dir: config.download_dir,
      default_preset_id: config.default_preset_id,
      presets: config.presets.map((p) => [p.id, p.name]),
    });
    const changed = sig !== state.configSig;
    state.config = config;
    state.configSig = sig;

    $("currentFolderLabel").textContent = config.download_dir;

    if (changed || forceFormUpdate) {
      const optionsHtml = config.presets
        .map(
          (p) =>
            `<option value="${escapeHtml(p.id)}"${
              p.id === config.default_preset_id ? " selected" : ""
            }>${escapeHtml(p.name)}</option>`
        )
        .join("");

      const quickSelect = $("quickPresetSelect");
      if (document.activeElement !== quickSelect) {
        quickSelect.innerHTML = optionsHtml;
        quickSelect.value = config.default_preset_id;
      }

      const settingsActive = document.activeElement?.closest("#settingsForm");
      if (!settingsActive || forceFormUpdate) {
        $("settingDownloadDir").value = config.download_dir;
        $("settingSpotdlPath").value = config.spotdl_path || "";
        $("settingNotify").checked = Boolean(config.notify_on_complete);
        $("settingKeepRemoved").checked = Boolean(config.sync_without_deleting_default);
        $("settingDefaultPreset").innerHTML = optionsHtml;
        $("settingDefaultPreset").value = config.default_preset_id;
      }
      $("presetsList").innerHTML = renderPresetsHtml(state.config);
    }
  }

  async function loadJobs() {
    const { jobs, summary } = await api("/api/jobs");
    state.jobs = jobs;
    for (const j of jobs) {
      if (j.status !== "running" && j.status !== "queued") {
        state.cancellingIds.delete(j.id);
      }
    }
    $("queueCount").textContent =
      summary.pending > 0 ? `${summary.pending} active` : String(jobs.length);
    $("jobsList").innerHTML = renderJobsHtml(
      state.jobs,
      state.expandedLogs,
      state.cancellingIds
    );
  }

  async function loadSyncs() {
    const { syncs } = await api("/api/syncs");
    state.syncs = syncs;
    $("syncCount").textContent = String(syncs.length);
    $("syncsList").innerHTML = renderSyncsHtml(state.syncs);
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

    $("quickPresetSelect").addEventListener("change", async () => {
      try {
        await api("/api/config", {
          method: "PUT",
          body: JSON.stringify({ default_preset_id: $("quickPresetSelect").value }),
        });
        await loadConfig();
      } catch (err) {
        showToast(err.message, true);
      }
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
          return showToast(
            "No Spotify link found in Clipboard, Safari, Chrome, or Spotify Desktop.",
            true
          );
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
          await loadConfig(true);
        } else {
          showToast(
            "Native Finder folder picker is available on macOS (or edit the folder path under Settings)."
          );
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
        $("jobsList").innerHTML = renderJobsHtml(
          state.jobs,
          state.expandedLogs,
          state.cancellingIds
        );
      } else if (action === "cancel") {
        const id = btn.dataset.id;
        state.cancellingIds.add(id);
        $("jobsList").innerHTML = renderJobsHtml(
          state.jobs,
          state.expandedLogs,
          state.cancellingIds
        );
        await api(`/api/jobs/${id}/cancel`, { method: "POST" });
        setTimeout(() => loadJobs().catch(() => {}), 400);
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
        await loadConfig(true);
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
        await loadConfig(true);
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
          await loadConfig(true);
        } catch (err) {
          showToast(err.message, true);
        }
      }
    });
  }

  async function init() {
    bindEvents();
    setupSafariBookmarklet();
    await Promise.all([loadHealth(), loadConfig(true), loadJobs(), loadSyncs()]);
    setInterval(() => {
      loadJobs().catch(() => {});
      loadSyncs().catch(() => {});
      loadConfig(false).catch(() => {});
    }, 1500);
  }

  init();
})();
