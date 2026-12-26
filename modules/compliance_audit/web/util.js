export function renderMarkdown(text) {
  const raw = String(text ?? "");
  if (!raw.trim()) return "";
  if (window.marked && typeof window.marked.parse === "function") {
    return window.marked.parse(raw);
  }
  return raw.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/\n/g, "<br>");
}

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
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

export function parsePageNumbers(locationText) {
  const raw = String(locationText || "");
  if (!raw) return [];
  const nums = new Set();
  const re = /(?:P\.?\s*|page\s*|第\s*)(\d{1,4})(?:\s*[-–~]\s*(\d{1,4}))?/gi;
  let m;
  while ((m = re.exec(raw)) !== null) {
    const start = Number(m[1]);
    if (start >= 1 && start <= 9999) nums.add(start);
    if (m[2]) {
      const end = Number(m[2]);
      if (end >= start && end - start <= 10) {
        for (let p = start; p <= end; p++) nums.add(p);
      }
    }
  }
  return Array.from(nums).slice(0, 6);
}

export function buildBilingualEmailDraft(run) {
  const items = (run?.result?.items || []).filter((i) => i.status === "FAIL" || i.status === "PARTIAL");
  if (!items.length) {
    return {
      text: "当前核查无待整改项。\nNo revision items found in this audit.",
      html: "<p>当前核查无待整改项。</p><p>No revision items found in this audit.</p>",
    };
  }
  const order = run.order_no || "Order";
  const std = run.standard_name || "applicable standard";
  const textLines = [
    `Subject: [${order}] 说明书/标签合规整改通知 | Compliance Revision Required (${std})`,
    "",
    "您好，",
    `依据标准 ${std} 对贵司提交的资料进行了核查，以下 ${items.length} 项存在不符合或缺失，请协助修订并回复更新版本：`,
    "",
  ];
  items.forEach((it, idx) => {
    textLines.push(`${idx + 1}. [${it.status}] 条款 ${it.clause || "-"}（${it.location || "位置未标"}）：${it.gap_analysis || ""}`);
    if (it.suggested_copy) textLines.push(`   建议参考英文范文: ${it.suggested_copy}`);
  });
  textLines.push(
    "",
    "--------------------------------------------------",
    "Dear Customer,",
    `Please review and revise the following ${items.length} item(s) according to ${std}:`,
    "",
  );
  items.forEach((it, idx) => {
    textLines.push(`${idx + 1}. [${it.status}] Clause ${it.clause || "-"} (${it.location || "N/A"}): ${it.gap_analysis || ""}`);
    if (it.suggested_copy) textLines.push(`   Suggested wording: ${it.suggested_copy}`);
  });
  textLines.push("", "Best regards,", "SGS Lab Team");

  const rowsHtml = items
    .map(
      (it, idx) => `
      <tr>
        <td style="padding:6px 8px;border:1px solid #cbd5e1;">${idx + 1}</td>
        <td style="padding:6px 8px;border:1px solid #cbd5e1;font-weight:600;color:${it.status === "FAIL" ? "#b91c1c" : "#b45309"};">${escapeHtml(it.status)}</td>
        <td style="padding:6px 8px;border:1px solid #cbd5e1;">${escapeHtml(it.clause || "-")}</td>
        <td style="padding:6px 8px;border:1px solid #cbd5e1;">${escapeHtml(it.location || "—")}</td>
        <td style="padding:6px 8px;border:1px solid #cbd5e1;">${escapeHtml(it.gap_analysis || "")}</td>
        <td style="padding:6px 8px;border:1px solid #cbd5e1;font-family:monospace;font-size:12px;">${escapeHtml(it.suggested_copy || "—")}</td>
      </tr>`
    )
    .join("");

  const html = `
  <div style="font-family:Arial,'Microsoft YaHei',sans-serif;font-size:13px;color:#0f172a;line-height:1.6;">
    <p><strong>Subject:</strong> [${escapeHtml(order)}] 说明书/标签合规整改通知 | Compliance Revision Required (${escapeHtml(std)})</p>
    <p>您好，依据标准 <strong>${escapeHtml(std)}</strong> 核查，以下 <strong>${items.length}</strong> 项需要修订（Please review and update the following ${items.length} item(s)）：</p>
    <table style="border-collapse:collapse;width:100%;font-size:12px;">
      <thead>
        <tr style="background:#f1f5f9;">
          <th style="padding:6px 8px;border:1px solid #cbd5e1;text-align:left;">#</th>
          <th style="padding:6px 8px;border:1px solid #cbd5e1;text-align:left;">状态 Status</th>
          <th style="padding:6px 8px;border:1px solid #cbd5e1;text-align:left;">条款 Clause</th>
          <th style="padding:6px 8px;border:1px solid #cbd5e1;text-align:left;">位置 Location</th>
          <th style="padding:6px 8px;border:1px solid #cbd5e1;text-align:left;">差异说明 Gap</th>
          <th style="padding:6px 8px;border:1px solid #cbd5e1;text-align:left;">建议范文 Suggested Wording</th>
        </tr>
      </thead>
      <tbody>${rowsHtml}</tbody>
    </table>
    <p style="margin-top:12px;">Best regards,<br/>SGS Lab Team</p>
  </div>`;

  return { text: textLines.join("\n"), html };
}

export function buildEmailDraft(run) {
  return buildBilingualEmailDraft(run).text;
}

export async function copyHtmlToClipboard(html, plainText) {
  if (navigator.clipboard && window.ClipboardItem) {
    const item = new window.ClipboardItem({
      "text/html": new Blob([html], { type: "text/html" }),
      "text/plain": new Blob([plainText], { type: "text/plain" }),
    });
    await navigator.clipboard.write([item]);
    return;
  }
  await navigator.clipboard.writeText(plainText);
}
