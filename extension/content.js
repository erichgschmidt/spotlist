(() => {
  const BAR_ID = "spotlist-floating-bar";
  const URL_RE =
    /^https?:\/\/open\.spotify\.com\/(?:intl-[a-z]{2}(?:-[a-z]{2})?\/)?(track|album|playlist|artist)\/([A-Za-z0-9]{10,40})(?:[/?#].*)?$/i;

  let lastUrl = "";
  let toastTimeout = null;
  let pollingActive = false;

  async function pollActiveProgress() {
    const bar = document.getElementById(BAR_ID);
    if (!bar || bar.style.display === "none") return;
    const res = await sendAction("SPOTLIST_ACTIVE_JOB", {});
    if (!res.ok) return;
    const active = res.data?.active;
    const status = bar.querySelector(".spotlist-bar-status");
    if (!status) return;
    if (active) {
      pollingActive = true;
      const done =
        (active.completed_tracks || 0) +
        (active.skipped_tracks || 0) +
        (active.failed_tracks || 0);
      const countLabel = active.total_tracks
        ? `${done}/${active.total_tracks}`
        : `${active.progress || 0}%`;
      status.textContent = `${active.phase || "Working…"} • ${countLabel}`;
      status.classList.remove("is-error");
      status.classList.add("is-visible");
    } else if (pollingActive) {
      pollingActive = false;
      showStatus(bar, "Spotlist finished! Click 📁 to reveal in Finder.");
    }
  }

  function parsePage(url) {
    const match = (url || "").match(URL_RE);
    if (!match) return null;
    return {
      kind: match[1].toLowerCase(),
      id: match[2],
      canonicalUrl: `https://open.spotify.com/${match[1].toLowerCase()}/${match[2]}`,
    };
  }

  function extractPageTitle() {
    const h1 = document.querySelector("main h1, [data-testid='entityTitle'] h1");
    if (h1 && h1.textContent.trim()) {
      return h1.textContent.trim();
    }
    return document.title
      .replace(/\s*\|\s*Spotify$/i, "")
      .replace(/\s*-\s*playlist by.*$/i, "")
      .trim();
  }

  function sendAction(type, payload) {
    return new Promise((resolve) => {
      chrome.runtime.sendMessage({ type, ...payload }, (response) => {
        if (chrome.runtime.lastError) {
          resolve({ ok: false, error: chrome.runtime.lastError.message });
          return;
        }
        resolve(response || { ok: false, error: "No response from extension" });
      });
    });
  }

  function showStatus(bar, text, isError = false) {
    const status = bar.querySelector(".spotlist-bar-status");
    if (!status) return;
    status.textContent = text;
    status.classList.toggle("is-error", isError);
    status.classList.add("is-visible");
    clearTimeout(toastTimeout);
    toastTimeout = setTimeout(() => status.classList.remove("is-visible"), 4000);
  }

  function ensureBar(resource) {
    let bar = document.getElementById(BAR_ID);
    if (!bar) {
      bar = document.createElement("div");
      bar.id = BAR_ID;
      bar.innerHTML = `
        <div class="spotlist-bar-inner">
          <span class="spotlist-logo" title="Spotlist Companion">♫</span>
          <button type="button" class="spotlist-btn spotlist-btn-primary" data-action="download">
            Download
          </button>
          <button type="button" class="spotlist-btn spotlist-btn-secondary" data-action="sync">
            Sync
          </button>
          <button type="button" class="spotlist-btn spotlist-btn-icon" data-action="reveal" title="Reveal Music Folder in Finder">
            📁
          </button>
        </div>
        <div class="spotlist-bar-status"></div>
      `;

      bar.addEventListener("click", async (event) => {
        const btn = event.target.closest("button[data-action]");
        if (!btn) return;
        const current = parsePage(window.location.href);
        const action = btn.dataset.action;

        if (action === "reveal") {
          const res = await sendAction("SPOTLIST_REVEAL", {});
          if (!res.ok) {
            showStatus(bar, "Start Spotlist on Mac first.", true);
          }
          return;
        }

        if (!current) return;
        const title = extractPageTitle();
        btn.disabled = true;
        try {
          const msgType = action === "sync" ? "SPOTLIST_SYNC" : "SPOTLIST_DOWNLOAD";
          const res = await sendAction(msgType, {
            url: current.canonicalUrl,
            title,
          });
          if (res.ok) {
            const label = action === "sync" ? "Syncing" : "Queued";
            showStatus(bar, `${label}: ${title || current.kind}`);
            pollingActive = true;
          } else {
            showStatus(
              bar,
              res.error?.includes("Failed to fetch")
                ? "Spotlist Mac companion isn't running."
                : res.error || "Could not reach Spotlist companion.",
              true
            );
          }
        } finally {
          btn.disabled = false;
        }
      });

      document.body.appendChild(bar);
    }

    const syncBtn = bar.querySelector("button[data-action='sync']");
    const dlBtn = bar.querySelector("button[data-action='download']");
    const labels = {
      playlist: "Download Playlist",
      album: "Download Album",
      track: "Download Track",
      artist: "Download Artist",
    };
    if (dlBtn) dlBtn.textContent = labels[resource.kind] || "Download";
    if (syncBtn) {
      syncBtn.style.display =
        resource.kind === "playlist" || resource.kind === "album" ? "inline-flex" : "none";
    }
    bar.style.display = "flex";
  }

  function removeBar() {
    const bar = document.getElementById(BAR_ID);
    if (bar) bar.style.display = "none";
  }

  function syncWithLocation() {
    const href = window.location.href;
    if (href === lastUrl && document.getElementById(BAR_ID)) return;
    lastUrl = href;
    const resource = parsePage(href);
    if (resource) {
      ensureBar(resource);
    } else {
      removeBar();
    }
  }

  syncWithLocation();
  setInterval(syncWithLocation, 1000);
  setInterval(() => {
    if (pollingActive) pollActiveProgress();
  }, 2000);
})();
