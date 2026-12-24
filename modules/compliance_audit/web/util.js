export function renderMarkdown(text) {
  const raw = String(text ?? "");
  if (!raw.trim()) return "";
  if (window.marked && typeof window.marked.parse === "function") {
    return window.marked.parse(raw);
  }
  return raw.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/\n/g, "<br>");
}

export function statusBadgeClass(status) {
  const s = String(status || "").toUpperCase();
  if (s === "PASS" || s === "MATCH") return "ca-badge-pass";
  if (s === "PARTIAL") return "ca-badge-partial";
  if (s === "FAIL" || s === "CONFLICT") return "ca-badge-fail";
  return "ca-badge-na";
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename || "report.docx";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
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

export function buildEmailDraft(run) {
  const items = (run?.result?.items || []).filter((i) => i.status === "FAIL" || i.status === "PARTIAL");
  if (!items.length) return "当前核查无待整改项。";
  const lines = [
    `Subject: [${run.order_no || "Order"}] Manual / Label Compliance Revision Required (${run.standard_name || ""})`,
    "",
    "Dear Customer,",
    `Please review and update the following ${items.length} item(s) according to ${run.standard_name || "the applicable standard"}:`,
    "",
  ];
  items.forEach((it, idx) => {
    lines.push(`${idx + 1}. [${it.status}] Clause ${it.clause || "-"}: ${it.gap_analysis || ""}`);
    if (it.suggested_copy) lines.push(`   Suggested wording: ${it.suggested_copy}`);
  });
  lines.push("", "Best regards,", "SGS Lab Team");
  return lines.join("\n");
}
