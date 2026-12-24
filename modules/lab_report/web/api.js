function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename || "TestResults.docx";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function jsonOrThrow(resp) {
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!resp.ok) {
    const msg = data?.detail || data?.message || `请求失败 (${resp.status})`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

export const listStandards = async () => jsonOrThrow(await fetch("/api/report/standards"));
export const getStandard = async (id) => jsonOrThrow(await fetch(`/api/report/standards/${encodeURIComponent(id)}`));
export const deleteStandard = async (id) =>
  jsonOrThrow(await fetch(`/api/report/standards/${encodeURIComponent(id)}`, { method: "DELETE" }));

export const listReports = async (q = "") => {
  const qs = q ? `?q=${encodeURIComponent(q)}` : "";
  return jsonOrThrow(await fetch(`/api/report/reports${qs}`));
};
export const getReport = async (id) => jsonOrThrow(await fetch(`/api/report/reports/${encodeURIComponent(id)}`));
export const createReport = async (payload) =>
  jsonOrThrow(
    await fetch("/api/report/reports", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
export const updateReport = async (id, payload) =>
  jsonOrThrow(
    await fetch(`/api/report/reports/${encodeURIComponent(id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
export const duplicateReport = async (id) =>
  jsonOrThrow(await fetch(`/api/report/reports/${encodeURIComponent(id)}/duplicate`, { method: "POST" }));
export const deleteReport = async (id) =>
  jsonOrThrow(await fetch(`/api/report/reports/${encodeURIComponent(id)}`, { method: "DELETE" }));

export const previewReport = async (payload) =>
  jsonOrThrow(
    await fetch("/api/report/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );

export const exportReportDocx = async (id, payload = null) => {
  const resp = await fetch(`/api/report/reports/${encodeURIComponent(id)}/export`, {
    method: "POST",
    headers: payload ? { "Content-Type": "application/json" } : {},
    body: payload ? JSON.stringify(payload) : undefined,
  });
  if (!resp.ok) await jsonOrThrow(resp);
  const hdr = resp.headers.get("X-Export-Filename") || "";
  const fname = hdr ? decodeURIComponent(hdr) : `report_${id}.docx`;
  downloadBlob(await resp.blob(), fname);
  return fname;
};

export const fetchComplianceVerdict = async (orderNo) =>
  jsonOrThrow(await fetch(`/api/report/compliance-verdict/${encodeURIComponent(orderNo)}`));

export const scanImportReport = async (file) => {
  const fd = new FormData();
  fd.append("file", file);
  return jsonOrThrow(await fetch("/api/report/standards/import/scan", { method: "POST", body: fd }));
};

export const generateImportedSchema = async ({ sessionId, blockIndex, targetSchemaId = "", useLlm = true, datasheet = null }) => {
  const fd = new FormData();
  fd.append("session_id", sessionId);
  fd.append("block_index", String(blockIndex));
  fd.append("target_schema_id", targetSchemaId);
  fd.append("use_llm", String(useLlm));
  if (datasheet) fd.append("datasheet", datasheet);
  return jsonOrThrow(await fetch("/api/report/standards/import/generate", { method: "POST", body: fd }));
};

export const saveSchema = async (schemaData) =>
  jsonOrThrow(
    await fetch("/api/report/standards", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ schema_data: schemaData }),
    })
  );
