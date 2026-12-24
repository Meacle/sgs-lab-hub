import { downloadBlob } from "/modules/compliance_audit/web/util.js";

async function jsonOrThrow(resp) {
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!resp.ok) {
    const msg = data?.detail || data?.message || data?.error || `请求失败 (${resp.status})`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

export async function getActiveModelConfig() {
  const r = await fetch("/api/core/configs");
  if (!r.ok) return null;
  const d = await r.json();
  return (d.items || []).find((c) => c.is_active) || null;
}

export async function uploadCoreFile(file, orderNo = "") {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("order_no", orderNo);
  fd.append("module", "compliance_audit");
  return jsonOrThrow(await fetch("/api/core/files/upload", { method: "POST", body: fd }));
}

// ---------- Standards & Library Sync ----------
export const listStandards = async () => jsonOrThrow(await fetch("/api/compliance/standards"));
export const saveStandard = async (payload, id = null) =>
  jsonOrThrow(
    await fetch(id ? `/api/compliance/standards/${id}` : "/api/compliance/standards", {
      method: id ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
export const deleteStandard = async (id) =>
  jsonOrThrow(await fetch(`/api/compliance/standards/${id}`, { method: "DELETE" }));

export const listLibraryStandards = async () => jsonOrThrow(await fetch("/api/compliance/library-sync/standards"));
export const copyStandard = async (id) =>
  jsonOrThrow(await fetch(`/api/compliance/standards/${id}/copy`, { method: "POST" }));

export const extractFromLibraryAsync = async (docId) =>
  jsonOrThrow(
    await fetch("/api/compliance/standards/extract-from-library-async", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ doc_id: docId }),
    })
  );

export const extractUploadAsync = async (file) => {
  const fd = new FormData();
  fd.append("file", file);
  return jsonOrThrow(await fetch("/api/compliance/standards/extract-upload-async", { method: "POST", body: fd }));
};

export const saveExtracted = async (payload) =>
  jsonOrThrow(
    await fetch("/api/compliance/standards/save-extracted", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
export const previewLibraryClauses = async (docId, complianceOnly = true, includeNotes = true) => {
  const qs = new URLSearchParams({ filter_compliance_only: String(complianceOnly), include_notes: String(includeNotes) });
  return jsonOrThrow(await fetch(`/api/compliance/library-sync/clauses/${encodeURIComponent(docId)}?${qs.toString()}`));
};
export const commitLibrarySync = async (payload) =>
  jsonOrThrow(
    await fetch("/api/compliance/library-sync/commit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
export const importSnapshotFile = async (file) => {
  const fd = new FormData();
  fd.append("file", file);
  return jsonOrThrow(await fetch("/api/compliance/standards/import-snapshot", { method: "POST", body: fd }));
};

// ---------- Prompts ----------
export const getPrompt = async (cat) => jsonOrThrow(await fetch(`/api/compliance/prompts/${cat}`));
export const savePrompt = async (cat, content) =>
  jsonOrThrow(
    await fetch(`/api/compliance/prompts/${cat}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
    })
  );
export const resetPrompt = async (cat) =>
  jsonOrThrow(await fetch(`/api/compliance/prompts/${cat}/reset`, { method: "POST" }));

// ---------- Feedback Rules ----------
export const listFeedbackRules = async () => jsonOrThrow(await fetch("/api/compliance/feedback-rules"));
export const saveFeedbackRule = async (payload, id = null) =>
  jsonOrThrow(
    await fetch(id ? `/api/compliance/feedback-rules/${id}` : "/api/compliance/feedback-rules", {
      method: id ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
export const toggleFeedbackRule = async (id) =>
  jsonOrThrow(await fetch(`/api/compliance/feedback-rules/${id}/toggle`, { method: "PATCH" }));
export const deleteFeedbackRule = async (id) =>
  jsonOrThrow(await fetch(`/api/compliance/feedback-rules/${id}`, { method: "DELETE" }));
export const exportFeedbackRules = async () => {
  const data = await jsonOrThrow(await fetch("/api/compliance/feedback-rules/export"));
  downloadBlob(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }), "feedback_rules.json");
};
export const importFeedbackRules = async (file) => {
  const fd = new FormData();
  fd.append("file", file);
  return jsonOrThrow(await fetch("/api/compliance/feedback-rules/import", { method: "POST", body: fd }));
};

// ---------- Manual / Label Check & History ----------
export const runAuditCheck = async (payload) =>
  jsonOrThrow(
    await fetch("/api/compliance/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
export const startAuditStream = async (payload) =>
  jsonOrThrow(
    await fetch("/api/compliance/check/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
export const detectProductProfile = async (fileRefs) =>
  jsonOrThrow(
    await fetch("/api/compliance/profile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file_refs: fileRefs }),
    })
  );
export const listHistory = async (orderNo = "") => {
  const qs = orderNo ? `?order_no=${encodeURIComponent(orderNo)}` : "";
  return jsonOrThrow(await fetch(`/api/compliance/history${qs}`));
};
export const getHistory = async (id) => jsonOrThrow(await fetch(`/api/compliance/history/${id}`));
export const saveHistoryReview = async (id, items) =>
  jsonOrThrow(
    await fetch(`/api/compliance/history/${id}/review`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items }),
    })
  );
export const exportHistoryDocx = async (id) => {
  const resp = await fetch(`/api/compliance/history/${id}/export`);
  if (!resp.ok) await jsonOrThrow(resp);
  downloadBlob(await resp.blob(), `compliance_audit_${id}.docx`);
};

// ---------- Consistency Audit ----------
export const listConsistencyDims = async () => jsonOrThrow(await fetch("/api/compliance/consistency/dimensions"));
export const runConsistencyAudit = async (payload) =>
  jsonOrThrow(
    await fetch("/api/compliance/consistency/audit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
export const listConsistencyAudits = async () => jsonOrThrow(await fetch("/api/compliance/consistency/audits"));
export const exportConsistencyDocx = async (id) => {
  const resp = await fetch(`/api/compliance/consistency/audits/${id}/export`);
  if (!resp.ok) await jsonOrThrow(resp);
  downloadBlob(await resp.blob(), `consistency_audit_${id}.docx`);
};
