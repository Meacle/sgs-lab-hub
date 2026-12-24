async function requestJson(url, options = {}) {
  const resp = await fetch(url, options);
  const text = await resp.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!resp.ok) {
    const raw = data?.detail || data?.message || data?.error || `请求失败 (${resp.status})`;
    const msg = typeof raw === "string" ? raw : JSON.stringify(raw);
    const err = new Error(msg || `请求失败 (${resp.status})`);
    err.status = resp.status;
    throw err;
  }
  return data;
}

function postJson(url, body) {
  return requestJson(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
}

export function listSessions() {
  return requestJson("/api/library/agent/sessions");
}

export function createSession(payload = {}) {
  return postJson("/api/library/agent/sessions", payload);
}

export function deleteSession(sid) {
  return requestJson(`/api/library/agent/sessions/${encodeURIComponent(sid)}`, { method: "DELETE" });
}

export function clearSession(sid) {
  return postJson(`/api/library/agent/sessions/${encodeURIComponent(sid)}/clear`, {});
}

export function listMessages(sid) {
  return requestJson(`/api/library/agent/sessions/${encodeURIComponent(sid)}/messages`);
}

export function sendChat(payload) {
  return postJson("/api/library/agent/chat", payload);
}

export function getTask(taskId) {
  return requestJson(`/api/core/tasks/${encodeURIComponent(taskId)}`);
}

export function cancelTask(taskId) {
  return postJson(`/api/core/tasks/${encodeURIComponent(taskId)}/cancel`, {});
}

export function exportArtifact(payload) {
  return postJson("/api/library/agent/export", payload);
}

export function saveStickyNote(payload) {
  return postJson("/api/library/sticky-notes", payload);
}

export function ensureVaultFile(docId) {
  return postJson(`/api/library/documents/${encodeURIComponent(docId)}/ensure-vault`, {});
}
