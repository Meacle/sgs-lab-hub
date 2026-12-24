// 条款阅读增效辅助：样式注入、便利贴、翻译任务与剪贴板安全封装
export const READING_CSS_HREF = "/modules/standard_library/web/styles_reading.css";

export function ensureReadingStyles() {
  if (typeof document === "undefined") return;
  if (!document.querySelector('link[data-mod-sl-reading="1"]')) {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = READING_CSS_HREF;
    link.setAttribute("data-mod-sl-reading", "1");
    document.head.appendChild(link);
  }
}

export async function readJsonOrThrow(resp) {
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!resp.ok || data?.ok === false) {
    const msg = data?.detail || data?.message || data?.error || `请求失败 (HTTP ${resp.status})`;
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.status = resp.status;
    throw err;
  }
  return data || {};
}

export function noteTag(note) {
  return (note && (note.tag || note.equipment_code)) || "避坑提示";
}

export function noteText(note) {
  if (!note) return "";
  if (note.text && String(note.text).trim()) return String(note.text).trim();
  return [note.fail_points, note.audit_note, note.fixture_tip, note.content]
    .filter((s) => s && String(s).trim())
    .map((s) => String(s).trim())
    .join("；");
}

export function noteMatchesClause(note, clause) {
  if (!note || !clause) return false;
  if (note.clause_id !== null && note.clause_id !== undefined && note.clause_id !== ""
    && clause.id !== null && clause.id !== undefined) {
    if (Number(note.clause_id) === Number(clause.id)) return true;
  }
  if (note.clause_no !== null && note.clause_no !== undefined && String(note.clause_no).trim() !== "") {
    return String(note.clause_no).trim() === String(clause.clause_no ?? "").trim();
  }
  return false;
}

export function notesForClause(clause, docNotes) {
  const merged = [];
  const seen = new Set();
  const add = (n) => {
    if (!n || !noteText(n)) return;
    const key = n.id !== undefined && n.id !== null
      ? `id:${n.id}`
      : `v:${n.clause_id ?? ""}|${n.clause_no ?? ""}|${noteTag(n)}|${noteText(n)}`;
    if (seen.has(key)) return;
    seen.add(key);
    merged.push(n);
  };
  if (Array.isArray(clause?.notes)) clause.notes.forEach(add);
  (Array.isArray(docNotes) ? docNotes : []).forEach((n) => {
    if (noteMatchesClause(n, clause)) add(n);
  });
  return merged;
}

export async function fetchStickyNotes(docId) {
  if (!docId) return [];
  const res = await readJsonOrThrow(
    await fetch(`/api/library/sticky-notes?doc_id=${encodeURIComponent(docId)}`)
  );
  return Array.isArray(res.items) ? res.items : Array.isArray(res) ? res : [];
}

export async function createStickyNote(payload) {
  const res = await readJsonOrThrow(
    await fetch("/api/library/sticky-notes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
  return res.note || res.item || res;
}

export async function requestTranslate(clauseId) {
  return readJsonOrThrow(
    await fetch(`/api/library/clauses/${encodeURIComponent(clauseId)}/translate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    })
  );
}

export async function requestTranslateBatch(clauseIds) {
  return readJsonOrThrow(
    await fetch("/api/library/clauses/translate-batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clause_ids: clauseIds }),
    })
  );
}

export async function fetchCoreTask(taskId) {
  return readJsonOrThrow(await fetch(`/api/core/tasks/${encodeURIComponent(taskId)}`));
}

export async function cancelCoreTask(taskId) {
  return readJsonOrThrow(
    await fetch(`/api/core/tasks/${encodeURIComponent(taskId)}/cancel`, { method: "POST" })
  );
}

export function fallbackCopyText(text) {
  if (typeof document === "undefined") return false;
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.top = "-9999px";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  try {
    ta.focus();
    ta.select();
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    if (ta.parentNode) ta.parentNode.removeChild(ta);
  }
}

export async function copyTextSafe(text) {
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // 权限拒绝时继续走 execCommand 兜底
  }
  try {
    return fallbackCopyText(text);
  } catch {
    return false;
  }
}

export function buildCitationText(doc, clause, bilingual) {
  const stdCode = doc?.standard_code || doc?.title || "标准";
  const ver = doc?.version_label || doc?.version_year || "";
  const head = ver
    ? `[${stdCode}:${ver} Clause ${clause?.clause_no ?? ""}]`
    : `[${stdCode} Clause ${clause?.clause_no ?? ""}]`;
  let out = `${head} ${clause?.content || ""}`.trimEnd();
  if (bilingual && clause?.translation_zh) {
    out += `\n中文译文：${clause.translation_zh}`;
  }
  return out;
}
