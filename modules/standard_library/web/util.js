export function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function renderMarkdown(text) {
  const raw = String(text ?? "");
  if (!raw.trim()) return "";
  if (window.marked && typeof window.marked.parse === "function") {
    return window.marked.parse(raw);
  }
  return escapeHtml(raw).replace(/\n/g, "<br>");
}

export function formatBytes(n) {
  const num = Number(n || 0);
  if (num < 1024) return `${num} B`;
  if (num < 1024 * 1024) return `${(num / 1024).toFixed(1)} KB`;
  return `${(num / 1024 / 1024).toFixed(2)} MB`;
}

export function shortTime(iso) {
  if (!iso) return "—";
  return String(iso).replace("T", " ").slice(0, 16);
}

export function statusLabel(s) {
  const map = {
    modified: "修改",
    added: "新增",
    deleted: "删除",
    renumbered: "改号",
    unchanged: "未变",
  };
  return map[s] || s || "—";
}

export function triageLabel(lv) {
  const map = {
    SUBSTANTIVE: "实质变更",
    MINOR: "次要微调",
    NOISE: "编辑/噪音",
  };
  return map[lv] || "未分级";
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename || "download";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function filenameFromHeader(resp, fallback) {
  const cd = resp.headers.get("Content-Disposition") || "";
  const mUtf = cd.match(/filename\*=UTF-8''([^;]+)/i);
  if (mUtf) {
    try {
      return decodeURIComponent(mUtf[1]);
    } catch {
      /* ignore */
    }
  }
  const mPlain = cd.match(/filename="([^"]+)"/i);
  return mPlain ? mPlain[1] : fallback;
}

export async function readSSEStream(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const frames = buf.split("\n\n");
    buf = frames.pop() || "";
    for (const frame of frames) {
      const lines = frame.split("\n").filter((l) => l.startsWith("data:"));
      for (const line of lines) {
        const raw = line.slice(5).trim();
        if (!raw) continue;
        try {
          onEvent(JSON.parse(raw));
        } catch {
          /* ignore malformed chunk */
        }
      }
    }
  }
}

export function makeDropHandlers(onFiles) {
  return {
    onDragover(e) {
      e.preventDefault();
      e.stopPropagation();
    },
    onDrop(e) {
      e.preventDefault();
      e.stopPropagation();
      const files = Array.from(e.dataTransfer?.files || []);
      if (files.length) onFiles(files);
    },
  };
}
