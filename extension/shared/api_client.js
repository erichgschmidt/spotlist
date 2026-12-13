export const DEFAULT_COMPANION_URL = "http://127.0.0.1:47321";

export async function getCompanionBaseUrl() {
  try {
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      const stored = await chrome.storage.local.get(["companionUrl"]);
      if (stored?.companionUrl) {
        return String(stored.companionUrl).replace(/\/+$/, "");
      }
    }
  } catch {
    // Fallback to default localhost companion URL
  }
  return DEFAULT_COMPANION_URL;
}

async function request(path, options = {}) {
  const baseUrl = await getCompanionBaseUrl();
  const resp = await fetch(`${baseUrl}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || `Companion error (${resp.status})`);
  }
  return data;
}

export function getHealth() {
  return request("/api/health");
}

export function getConfig() {
  return request("/api/config");
}

export function updateConfig(updates) {
  return request("/api/config", {
    method: "PUT",
    body: JSON.stringify(updates),
  });
}

export function getJobs() {
  return request("/api/jobs");
}

export function getSyncs() {
  return request("/api/syncs");
}

export function enqueueDownload({ url, title, preset_id }) {
  return request("/api/downloads", {
    method: "POST",
    body: JSON.stringify({ url, title, preset_id }),
  });
}

export function enqueueSync({ url, name, preset_id }) {
  return request("/api/syncs", {
    method: "POST",
    body: JSON.stringify({ url, name, preset_id }),
  });
}

export function runSyncAll() {
  return request("/api/syncs/run-all", { method: "POST" });
}

export function cancelJob(jobId) {
  return request(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: "POST",
  });
}

export function revealInFinder(path = "") {
  return request("/api/system/reveal", {
    method: "POST",
    body: JSON.stringify(path ? { path } : {}),
  });
}
