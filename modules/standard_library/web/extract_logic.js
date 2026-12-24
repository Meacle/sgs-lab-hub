async function readJsonOrThrow(resp) {
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!resp.ok || data?.ok === false) {
    const msg = data?.detail || data?.message || data?.error || `请求失败 (HTTP ${resp.status})`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data || {};
}

export async function fetchExtractFromLibrary(docId) {
  const resp = await fetch("/api/compliance/standards/extract-from-library", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ doc_id: docId }),
  });
  return readJsonOrThrow(resp);
}

export async function saveExtracted(payload) {
  const resp = await fetch("/api/compliance/standards/save-extracted", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return readJsonOrThrow(resp);
}

export function makeChecklistName(code, kind) {
  const base = String(code || "").trim();
  return kind === "label" ? `${base} 标签核查清单` : `${base} 说明书核查清单`;
}

export function normalizeItems(list) {
  if (!Array.isArray(list)) return [];
  return list.map((it) => ({
    clause_no: String(it?.clause_no ?? ""),
    original: String(it?.original ?? ""),
    point: String(it?.point ?? ""),
  }));
}

export function cleanItems(list) {
  return (list || [])
    .map((it) => ({
      clause_no: String(it?.clause_no ?? "").trim(),
      original: String(it?.original ?? "").trim(),
      point: String(it?.point ?? "").trim(),
    }))
    .filter((it) => it.clause_no || it.original || it.point);
}

export function isModelConfigError(msg) {
  return /配置|模型|API|api[_ -]?key|model/i.test(String(msg || ""));
}
