// 零依赖纯前端美标/公制单位换算与高亮（防 XSS：先转义再包裹固定模板 span）
const LBF_TO_N = 4.4482216152605;
const KGF_TO_N = 9.80665;
const INLB_TO_NM = 0.1129848290276167;
const FTLB_TO_NM = 1.3558179483314;
const IN_TO_MM = 25.4;
const FT_TO_MM = 304.8;
const LB_TO_KG = 0.45359237;
const PSI_TO_KPA = 6.894757293168;
const PSI_TO_BAR = 0.06894757293168;

const UNIT_ALIASES = [
  "in-lbf", "in·lbf", "in.lbf", "in.lb",
  "ft-lbf", "ft·lbf", "ft.lbf", "ft.lb",
  "inches", "inch.", "inch", "lbs", "lbf", "psi", "kgf",
  "in.", "in", "ft", "lb", "N",
];

const escapeRegExp = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const UNIT_PATTERN = UNIT_ALIASES.slice()
  .sort((a, b) => b.length - a.length)
  .map(escapeRegExp)
  .join("|");
const NUM = "(?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d+)?";
const MATCH_RE = new RegExp(
  `(^|[^0-9A-Za-z.,])(${NUM}(?:\\s*[~～-]\\s*${NUM})?)[ \\t\\u00a0]*(${UNIT_PATTERN})(?![A-Za-z])`,
  "gi"
);

const f = (v, d) => Number(v).toFixed(d);
const parseNum = (s) => Number(String(s).replace(/,/g, ""));

function canonicalUnit(u) {
  const k = String(u || "").toLowerCase();
  if (k.startsWith("in-lbf") || k.startsWith("in·lbf") || k.startsWith("in.lbf") || k === "in.lb") return "inlb";
  if (k.startsWith("ft-lbf") || k.startsWith("ft·lbf") || k.startsWith("ft.lbf") || k === "ft.lb") return "ftlb";
  if (k === "in" || k === "in." || k === "inch" || k === "inch." || k === "inches") return "inch";
  if (k === "ft") return "ft";
  if (k === "lb" || k === "lbs") return "lb";
  if (k === "lbf") return "lbf";
  if (k === "kgf") return "kgf";
  if (k === "psi") return "psi";
  if (k === "n") return "n";
  return "";
}

function convSingle(kind, v) {
  switch (kind) {
    case "lbf": {
      const n = v * LBF_TO_N;
      return `≈ ${f(n, 2)} N（${f(n, 5)} N）｜${f(v / KGF_TO_N, 2)} kgf`;
    }
    case "n":
      return `≈ ${f(v / LBF_TO_N, 2)} lbf（${f(v / LBF_TO_N, 5)} lbf）｜${f(v / KGF_TO_N, 2)} kgf`;
    case "kgf":
      return `≈ ${f(v * KGF_TO_N, 2)} N（${f(v * KGF_TO_N, 5)} N）`;
    case "inlb": {
      const nm = v * INLB_TO_NM;
      return `≈ ${f(nm, 3)} Nm（${f(nm, 6)} Nm）`;
    }
    case "ftlb": {
      const nm = v * FTLB_TO_NM;
      return `≈ ${f(nm, 3)} Nm（${f(nm, 6)} Nm）`;
    }
    case "inch": {
      const mm = v * IN_TO_MM;
      return `≈ ${f(mm, 2)} mm（${f(mm, 1)} mm）｜${f(v * 2.54, 2)} cm`;
    }
    case "ft": {
      const mm = v * FT_TO_MM;
      return `≈ ${f(mm, 2)} mm（${f(mm, 1)} mm）｜${f(v * 30.48, 2)} cm`;
    }
    case "lb":
      return `≈ ${f(v * LB_TO_KG, 2)} kg（${f(v * LB_TO_KG, 5)} kg）`;
    case "psi":
      return `≈ ${f(v * PSI_TO_KPA, 2)} kPa（${f(v * PSI_TO_KPA, 1)} kPa）｜${f(v * PSI_TO_BAR, 3)} bar`;
    default:
      return "";
  }
}

function convRangeShort(kind, v) {
  switch (kind) {
    case "lbf": return `${f(v * LBF_TO_N, 2)} N`;
    case "n": return `${f(v / LBF_TO_N, 2)} lbf`;
    case "kgf": return `${f(v * KGF_TO_N, 2)} N`;
    case "inlb": return `${f(v * INLB_TO_NM, 3)} Nm`;
    case "ftlb": return `${f(v * FTLB_TO_NM, 3)} Nm`;
    case "inch": return `${f(v * IN_TO_MM, 2)} mm`;
    case "ft": return `${f(v * FT_TO_MM, 2)} mm`;
    case "lb": return `${f(v * LB_TO_KG, 2)} kg`;
    case "psi": return `${f(v * PSI_TO_KPA, 2)} kPa`;
    default: return "";
  }
}

function computeConversion(numText, unitText) {
  const kind = canonicalUnit(unitText);
  if (!kind) return "";
  const parts = String(numText).split(/[~～-]/).map((s) => s.trim()).filter(Boolean);
  if (parts.length === 2) {
    const a = convRangeShort(kind, parseNum(parts[0]));
    const b = convRangeShort(kind, parseNum(parts[1]));
    return a && b ? `≈ ${a} ~ ${b}` : "";
  }
  return convSingle(kind, parseNum(parts[0]));
}

function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/**
 * 输入纯文本，返回已 HTML 转义并将常见单位数值包裹为 .sl-unit-conv span 的 HTML。
 * data-conv 与 title 只含程序生成的数字和固定单位文本，无用户原文拼接，防 XSS。
 */
export function unitHighlightHtml(rawText) {
  const escaped = escapeHtml(rawText);
  if (!escaped) return "";
  return escaped.replace(MATCH_RE, (_m, prefix, numText, unitText) => {
    const conv = computeConversion(numText, unitText);
    if (!conv) return `${prefix}${numText}${unitText}`;
    const unitGap = _m.slice(prefix.length + numText.length, _m.length - unitText.length);
    const rawFrag = `${numText}${unitGap}${unitText}`;
    return `${prefix}<span class="sl-unit-conv" data-conv="${escapeHtml(conv)}" title="${escapeHtml(conv)}">${rawFrag}</span>`;
  });
}

/**
 * 纯文本场景：在原数值单位后追加（≈ 换算结果）。
 */
export function convertUnitText(text) {
  const src = String(text ?? "");
  if (!src) return "";
  return src.replace(MATCH_RE, (m, prefix, numText, unitText) => {
    const conv = computeConversion(numText, unitText);
    return conv ? `${prefix}${numText}${unitText}（${conv}）` : m;
  });
}

/**
 * 给容器绑定单位悬停事件委托，鼠标移入 .sl-unit-conv 显示浮动换算提示。
 * 返回清理函数：解绑事件并移除浮动 DOM。
 */
export function attachUnitTooltips(rootEl) {
  if (!rootEl || typeof rootEl.addEventListener !== "function") return () => {};
  let tip = null;
  let activeEl = null;

  const ensureTip = () => {
    if (tip && tip.isConnected) return tip;
    tip = document.createElement("div");
    tip.className = "sl-unit-tooltip";
    tip.setAttribute("data-testid", "unit-tooltip");
    tip.setAttribute("role", "tooltip");
    Object.assign(tip.style, {
      position: "fixed",
      zIndex: "99999",
      display: "none",
      pointerEvents: "none",
      maxWidth: "min(420px, 90vw)",
      padding: "8px 12px",
      borderRadius: "8px",
      background: "#0f172a",
      color: "#f8fafc",
      border: "1px solid #38bdf8",
      boxShadow: "0 10px 25px rgba(15, 23, 42, 0.28)",
      fontSize: "12px",
      lineHeight: "1.5",
      whiteSpace: "nowrap",
    });
    document.body.appendChild(tip);
    return tip;
  };

  const hide = () => {
    activeEl = null;
    if (tip) tip.style.display = "none";
  };

  const show = (el) => {
    const conv = el.getAttribute("data-conv") || el.getAttribute("title") || "";
    if (!conv) return hide();
    const box = ensureTip();
    box.textContent = conv;
    box.style.display = "block";
    const rect = el.getBoundingClientRect();
    let left = rect.left;
    const top = rect.bottom + 6;
    const w = box.offsetWidth || 260;
    if (left + w > window.innerWidth - 8) left = Math.max(8, window.innerWidth - w - 8);
    box.style.left = `${Math.max(8, left)}px`;
    box.style.top = `${top}px`;
    activeEl = el;
  };

  const findTarget = (e) => {
    const t = e.target;
    if (!t || typeof t.closest !== "function") return null;
    const el = t.closest(".sl-unit-conv");
    return el && rootEl.contains(el) ? el : null;
  };

  const onOver = (e) => {
    const el = findTarget(e);
    if (el) show(el);
  };

  const onOut = (e) => {
    if (!activeEl) return;
    const toEl = e.relatedTarget && e.relatedTarget.closest
      ? e.relatedTarget.closest(".sl-unit-conv")
      : null;
    if (toEl !== activeEl) hide();
  };

  rootEl.addEventListener("pointerover", onOver);
  rootEl.addEventListener("mouseover", onOver);
  rootEl.addEventListener("pointerout", onOut);
  rootEl.addEventListener("mouseout", onOut);
  rootEl.addEventListener("scroll", hide, true);

  return () => {
    rootEl.removeEventListener("pointerover", onOver);
    rootEl.removeEventListener("mouseover", onOver);
    rootEl.removeEventListener("pointerout", onOut);
    rootEl.removeEventListener("mouseout", onOut);
    rootEl.removeEventListener("scroll", hide, true);
    if (tip && tip.parentNode) tip.parentNode.removeChild(tip);
    tip = null;
    activeEl = null;
  };
}
