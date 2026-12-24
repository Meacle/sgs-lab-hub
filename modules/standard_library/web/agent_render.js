import { unitHighlightHtml } from "/modules/standard_library/web/unit_converter.js";

const ESC_MAP = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
let uidSeq = 1;

export function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ESC_MAP[ch]);
}

function unitHtml(text) {
  try {
    return unitHighlightHtml(String(text ?? ""));
  } catch {
    return escapeHtml(text);
  }
}

function inlineMd(text) {
  const src = String(text ?? "");
  const out = [];
  const re = /(\*\*[^*\n]+\*\*|`[^`\n]+`)/g;
  let last = 0;
  let match;
  while ((match = re.exec(src)) !== null) {
    if (match.index > last) out.push(unitHtml(src.slice(last, match.index)));
    const token = match[0];
    if (token.startsWith("**")) out.push(`<strong>${unitHtml(token.slice(2, -2))}</strong>`);
    else out.push(`<code>${escapeHtml(token.slice(1, -1))}</code>`);
    last = re.lastIndex;
  }
  if (last < src.length) out.push(unitHtml(src.slice(last)));
  return out.join("");
}

function splitRow(line) {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  return s.split("|").map((c) => c.trim());
}

function isTableSep(line) {
  return /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(line);
}

export function renderMarkdown(raw) {
  const lines = String(raw ?? "").replace(/\r\n?/g, "\n").split("\n");
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }
    if (line.trim().startsWith("```")) {
      const buf = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) { buf.push(lines[i]); i += 1; }
      i += 1;
      blocks.push(`<pre><code>${escapeHtml(buf.join("\n"))}</code></pre>`);
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const head = splitRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(splitRow(lines[i]));
        i += 1;
      }
      const th = head.map((c) => `<th>${inlineMd(c)}</th>`).join("");
      const trs = rows.map((r) => `<tr>${head.map((_, idx) => `<td>${inlineMd(r[idx] || "")}</td>`).join("")}</tr>`).join("");
      blocks.push(`<div class="sl-agent-table overflow-x-auto"><table><thead><tr>${th}</tr></thead><tbody>${trs}</tbody></table></div>`);
      continue;
    }
    const h = line.match(/^(#{1,4})\s+(.+)$/);
    if (h) {
      const tag = h[1].length <= 2 ? "h3" : "h4";
      blocks.push(`<${tag}>${inlineMd(h[2])}</${tag}>`);
      i += 1;
      continue;
    }
    if (/^\s*[-*•]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
        items.push(`<li>${inlineMd(lines[i].replace(/^\s*[-*•]\s+/, ""))}</li>`);
        i += 1;
      }
      blocks.push(`<ul>${items.join("")}</ul>`);
      continue;
    }
    if (/^\s*\d+[.、)]\s*/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+[.、)]\s*/.test(lines[i])) {
        items.push(`<li>${inlineMd(lines[i].replace(/^\s*\d+[.、)]\s*/, ""))}</li>`);
        i += 1;
      }
      blocks.push(`<ol>${items.join("")}</ol>`);
      continue;
    }
    if (/^\s*>\s?/.test(line)) {
      const quote = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        quote.push(inlineMd(lines[i].replace(/^\s*>\s?/, "")));
        i += 1;
      }
      blocks.push(`<blockquote>${quote.join("<br>")}</blockquote>`);
      continue;
    }
    const para = [inlineMd(line)];
    i += 1;
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|```|\s*[-*•]\s|\s*\d+[.、)]\s|\s*>)/.test(lines[i]) && !(lines[i].includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1]))) {
      para.push(inlineMd(lines[i]));
      i += 1;
    }
    blocks.push(`<p>${para.join("<br>")}</p>`);
  }
  return blocks.join("");
}

export function normalizeMessage(raw = {}, sessionId = "") {
  const meta = raw.meta || {};
  return {
    ...raw,
    _uid: raw._uid || `u${uidSeq++}`,
    session_id: raw.session_id || sessionId,
    content: raw.content ?? "",
    citations: Array.isArray(raw.citations) ? raw.citations : (Array.isArray(meta.citations) ? meta.citations : []),
    artifacts: Array.isArray(raw.artifacts) ? raw.artifacts : (Array.isArray(meta.artifacts) ? meta.artifacts : []),
    sticky_notes: Array.isArray(raw.sticky_notes) ? raw.sticky_notes : (Array.isArray(meta.sticky_notes) ? meta.sticky_notes : []),
    missing_standards: Array.isArray(raw.missing_standards) ? raw.missing_standards : (Array.isArray(meta.missing_standards) ? meta.missing_standards : []),
  };
}

export function msgKey(msg) {
  if (msg.id !== undefined && msg.id !== null) return `id-${msg.id}`;
  if (!msg._uid) msg._uid = `u${uidSeq++}`;
  return msg._uid;
}

export function msgCitations(msg) {
  const list = msg.citations || msg.meta?.citations;
  return Array.isArray(list) ? list : [];
}

export function msgNotes(msg) {
  const list = msg.sticky_notes || msg.meta?.sticky_notes;
  return Array.isArray(list) ? list : [];
}

export function msgMissing(msg) {
  const list = msg.missing_standards || msg.meta?.missing_standards;
  return Array.isArray(list) ? list : [];
}

export function msgArtifacts(msg) {
  if (Array.isArray(msg.artifacts)) return msg.artifacts;
  if (Array.isArray(msg.meta?.artifacts)) {
    msg.artifacts = [...msg.meta.artifacts];
    return msg.artifacts;
  }
  msg.artifacts = [];
  return msg.artifacts;
}

export function plainSummary(text) {
  const clean = String(text || "").replace(/[#*`|>]/g, "").replace(/\s+/g, " ").trim();
  return clean.slice(0, 200);
}
