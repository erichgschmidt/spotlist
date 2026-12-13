window.SpotlistRender = (() => {
  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function formatDuration(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) return "";
    const s = Math.floor(seconds);
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    return `${m}m ${s % 60}s`;
  }

  function secondsSince(iso) {
    if (!iso) return null;
    const ms = Date.now() - Date.parse(iso);
    return Number.isFinite(ms) ? Math.max(0, ms / 1000) : null;
  }

  function formatTrackSummary(job) {
    const parts = [];
    const processed =
      (job.completed_tracks || 0) +
      (job.skipped_tracks || 0) +
      (job.failed_tracks || 0);
    if (job.total_tracks > 0) {
      parts.push(`${processed}/${job.total_tracks} tracks (${job.progress || 0}%)`);
      const detail = [];
      if (job.completed_tracks) detail.push(`${job.completed_tracks} new`);
      if (job.skipped_tracks) detail.push(`${job.skipped_tracks} skipped`);
      if (job.failed_tracks) detail.push(`${job.failed_tracks} errors`);
      if (detail.length) parts.push(detail.join(", "));
    } else if (job.status === "running") {
      parts.push(`${job.progress || 0}%`);
    } else {
      parts.push(job.kind);
    }

    if (job.status === "running" && job.started_at) {
      const elapsed = secondsSince(job.started_at);
      if (elapsed !== null) parts.push(`elapsed ${formatDuration(elapsed)}`);
    }
    return parts.join(" • ");
  }

  function renderJobsHtml(jobs, expandedLogs, cancellingIds) {
    if (!jobs.length) {
      return `<div class="empty-state">No downloads yet. Paste a Spotify link above or click <strong>Download</strong> on open.spotify.com.</div>`;
    }
    return jobs
      .map((job) => {
        const showLogs = expandedLogs.has(job.id);
        const canCancel = job.status === "queued" || job.status === "running";
        const isCancelling =
          cancellingIds.has(job.id) || job.phase === "Cancelling…";
        const canRetry = job.status === "failed" || job.status === "cancelled";
        const idleSec =
          job.status === "running"
            ? secondsSince(job.last_output_at || job.started_at)
            : null;
        const idleWarn =
          idleSec !== null && idleSec >= 25
            ? `<div class="idle-warn">Waiting on spotDL (${formatDuration(idleSec)} since last output — may be converting, syncing metadata, or waiting on a Spotify rate limit).</div>`
            : "";
        const liveLine =
          job.status === "running" && job.last_log
            ? `<div class="live-log-line">${escapeHtml(job.last_log)}</div>`
            : "";

        return `
          <div class="item-card">
            <div class="item-top">
              <div style="min-width:0; flex:1;">
                <div class="item-title">
                  <span class="status-tag status-${escapeHtml(job.status)}">${escapeHtml(job.status)}</span>
                  ${escapeHtml(job.title)}
                </div>
                <div class="item-meta">
                  <strong>${escapeHtml(job.phase || job.status)}</strong> • ${escapeHtml(formatTrackSummary(job))}
                </div>
                <div class="item-meta">
                  Preset: <code>${escapeHtml(job.preset_id)}</code> • Folder: <code>${escapeHtml(job.output_dir)}</code>
                </div>
                ${liveLine}
                ${idleWarn}
                ${job.error ? `<div class="item-meta" style="color:#fca5a5;">${escapeHtml(job.error)}</div>` : ""}
              </div>
              <div class="item-actions">
                <button class="btn btn-secondary btn-sm" data-action="reveal" data-path="${escapeHtml(job.output_dir)}">Finder</button>
                <button class="btn btn-secondary btn-sm" data-action="logs" data-id="${escapeHtml(job.id)}">${showLogs ? "Hide Logs" : "Logs"}</button>
                ${
                  canCancel
                    ? `<button class="btn btn-danger btn-sm" data-action="cancel" data-id="${escapeHtml(job.id)}"${isCancelling ? " disabled" : ""}>${isCancelling ? "Cancelling…" : "Cancel"}</button>`
                    : ""
                }
                ${canRetry ? `<button class="btn btn-outline btn-sm" data-action="retry" data-id="${escapeHtml(job.id)}">Retry</button>` : ""}
              </div>
            </div>
            <div class="progress-bar"><div class="progress-fill${job.status === "running" ? " is-active" : ""}" style="width:${job.progress || 0}%"></div></div>
            ${showLogs ? `<div class="logs-box">${escapeHtml((job.logs || []).join("\n") || "Waiting for spotDL output…")}</div>` : ""}
          </div>
        `;
      })
      .join("");
  }

  function renderSyncsHtml(syncs) {
    if (!syncs.length) {
      return `<div class="empty-state">No synced playlists yet. Paste a playlist URL above and click <strong>Download &amp; Sync</strong>.</div>`;
    }
    return syncs
      .map((entry) => {
        const syncedAt = entry.last_synced_at
          ? new Date(entry.last_synced_at).toLocaleString()
          : "Never";
        const modeLabel = entry.sync_without_deleting
          ? "Keep removed tracks"
          : "Mirror (delete removed)";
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

  function renderPresetsHtml(config) {
    if (!config) return "";
    return config.presets
      .map(
        (preset) => `
          <div class="item-card">
            <div class="item-top">
              <div>
                <div class="item-title">
                  ${escapeHtml(preset.name)}
                  ${preset.id === config.default_preset_id ? `<span class="status-tag status-completed" style="margin-left:6px;">Default</span>` : ""}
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

  return {
    escapeHtml,
    renderJobsHtml,
    renderSyncsHtml,
    renderPresetsHtml,
  };
})();
