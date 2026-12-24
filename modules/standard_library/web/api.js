import { downloadBlob, filenameFromHeader, readSSEStream } from "/modules/standard_library/web/util.js";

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

export async function checkActiveAiConfig() {
  const r = await fetch("/api/core/configs");
  if (!r.ok) return null;
  const d = await r.json();
  return (d.items || []).find((c) => c.is_active) || null;
}

// ---------- Library ----------
export async function fetchDocuments() {
  return jsonOrThrow(await fetch("/api/library/documents"));
}

export async function uploadLibraryFiles(files, metadata = null) {
  const fd = new FormData();
  for (const f of files) fd.append("files", f);
  if (metadata) fd.append("metadata_json", JSON.stringify(metadata));
  return jsonOrThrow(await fetch("/api/library/upload", { method: "POST", body: fd }));
}

export async function patchDocument(docId, payload) {
  return jsonOrThrow(
    await fetch(`/api/library/documents/${encodeURIComponent(docId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function reextractDocument(docId) {
  return jsonOrThrow(await fetch(`/api/library/documents/${encodeURIComponent(docId)}/reextract`, { method: "POST" }));
}

export async function makeDocumentLatest(docId) {
  return jsonOrThrow(await fetch(`/api/library/documents/${encodeURIComponent(docId)}/make-latest`, { method: "POST" }));
}

export async function deleteDocument(docId) {
  return jsonOrThrow(await fetch(`/api/library/documents/${encodeURIComponent(docId)}`, { method: "DELETE" }));
}

export async function fetchDocumentChain(docId) {
  return jsonOrThrow(await fetch(`/api/library/documents/${encodeURIComponent(docId)}/chain`));
}

export async function fetchDocumentClauses(docId) {
  return jsonOrThrow(await fetch(`/api/library/documents/${encodeURIComponent(docId)}/clauses`));
}

export async function saveClauseNote(docId, payload) {
  return jsonOrThrow(
    await fetch(`/api/library/documents/${encodeURIComponent(docId)}/notes`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function deleteClauseNote(docId, clauseId) {
  return jsonOrThrow(
    await fetch(`/api/library/documents/${encodeURIComponent(docId)}/notes/${encodeURIComponent(clauseId)}`, {
      method: "DELETE",
    })
  );
}

export async function searchLibrary(q, limit = 40) {
  const qs = new URLSearchParams({ q, limit: String(limit) });
  return jsonOrThrow(await fetch(`/api/library/search?${qs.toString()}`));
}

export async function exportSnapshotZip() {
  const resp = await fetch("/api/library/snapshot/export", { method: "POST" });
  if (!resp.ok) await jsonOrThrow(resp);
  downloadBlob(await resp.blob(), filenameFromHeader(resp, "sgs_library_snapshot.zip"));
}

export async function importSnapshotZip(file) {
  const fd = new FormData();
  fd.append("file", file);
  return jsonOrThrow(await fetch("/api/library/snapshot/import", { method: "POST", body: fd }));
}

export async function archiveComparison(comparisonId, payload = {}) {
  return jsonOrThrow(
    await fetch(`/api/library/archive/${encodeURIComponent(comparisonId)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function compareLibraryDocs(docIds, query) {
  return jsonOrThrow(
    await fetch("/api/library/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ doc_ids: docIds, query }),
    })
  );
}

export async function exportLibraryCompareExcel(docIds, query) {
  const resp = await fetch("/api/library/compare/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ doc_ids: docIds, query }),
  });
  if (!resp.ok) await jsonOrThrow(resp);
  downloadBlob(await resp.blob(), filenameFromHeader(resp, "library_strictest_compare.xlsx"));
}

export async function streamAskLibrary(question, history, aggregate, onEvent, signal) {
  const resp = await fetch("/api/library/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, history, aggregate }),
    signal,
  });
  if (!resp.ok) await jsonOrThrow(resp);
  await readSSEStream(resp, onEvent);
}

// ---------- Diff ----------
export async function inspectExcelFiles(oldFile, newFile, ignoreHidden = true) {
  const fd = new FormData();
  fd.append("old_file", oldFile);
  fd.append("new_file", newFile);
  const qs = new URLSearchParams({ ignore_hidden: String(ignoreHidden) });
  return jsonOrThrow(await fetch(`/api/library/diff/inspect?${qs.toString()}`, { method: "POST", body: fd }));
}

export async function previewSheetHeader(payload) {
  return jsonOrThrow(
    await fetch("/api/library/diff/preview-header", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function runExcelCompare(payload) {
  return jsonOrThrow(
    await fetch("/api/library/diff/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function inspectDocFiles(oldFile, newFile, opts = {}) {
  const fd = new FormData();
  fd.append("old_file", oldFile);
  fd.append("new_file", newFile);
  const qs = new URLSearchParams(Object.entries(opts).map(([k, v]) => [k, String(v)]));
  return jsonOrThrow(await fetch(`/api/library/diff/doc/inspect?${qs.toString()}`, { method: "POST", body: fd }));
}

export async function runDocCompare(payload) {
  return jsonOrThrow(
    await fetch("/api/library/diff/doc/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function fetchComparisons(limit = 50) {
  return jsonOrThrow(await fetch(`/api/library/diff/comparisons?limit=${limit}`));
}

export async function fetchComparison(id) {
  return jsonOrThrow(await fetch(`/api/library/diff/comparisons/${encodeURIComponent(id)}`));
}

export async function deleteComparison(id) {
  return jsonOrThrow(await fetch(`/api/library/diff/comparisons/${encodeURIComponent(id)}`, { method: "DELETE" }));
}

export async function recompareSaved(id, payload) {
  return jsonOrThrow(
    await fetch(`/api/library/diff/comparisons/${encodeURIComponent(id)}/recompare`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function saveRowReview(compId, rowUid, payload) {
  return jsonOrThrow(
    await fetch(`/api/library/diff/comparisons/${encodeURIComponent(compId)}/reviews/${encodeURIComponent(rowUid)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
}

export async function exportComparisonExcel(compId) {
  const resp = await fetch(`/api/library/diff/comparisons/${encodeURIComponent(compId)}/export`);
  if (!resp.ok) await jsonOrThrow(resp);
  downloadBlob(await resp.blob(), filenameFromHeader(resp, "diff_report.xlsx"));
}

export async function exportComparisonWord(compId) {
  const resp = await fetch(`/api/library/diff/comparisons/${encodeURIComponent(compId)}/export-docx`);
  if (!resp.ok) await jsonOrThrow(resp);
  downloadBlob(await resp.blob(), filenameFromHeader(resp, "revision_ai_report.docx"));
}

export async function streamRowAiInterpret(compId, rowUid, onEvent, signal) {
  const resp = await fetch(
    `/api/library/diff/comparisons/${encodeURIComponent(compId)}/rows/${encodeURIComponent(rowUid)}/ai-interpret`,
    { method: "POST", signal }
  );
  if (!resp.ok) await jsonOrThrow(resp);
  await readSSEStream(resp, onEvent);
}

export async function streamAiTriage(compId, retryFailedOnly, onEvent, signal) {
  const resp = await fetch(`/api/library/diff/comparisons/${encodeURIComponent(compId)}/ai-triage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ retry_failed_only: !!retryFailedOnly }),
    signal,
  });
  if (!resp.ok) await jsonOrThrow(resp);
  await readSSEStream(resp, onEvent);
}

export async function cancelAiTriage(compId, jobId) {
  const qs = new URLSearchParams({ job_id: jobId });
  return jsonOrThrow(
    await fetch(`/api/library/diff/comparisons/${encodeURIComponent(compId)}/ai-triage/cancel?${qs.toString()}`, {
      method: "POST",
    })
  );
}
