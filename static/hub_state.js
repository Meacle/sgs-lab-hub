// 全局共享响应式状态：当前工作单号（持久化于 sessionStorage）
const { reactive } = window.Vue;
const STORAGE_KEY = "sgs_active_order_v1";

function readInitialOrder() {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed.order_no === "string" && parsed.order_no.trim()) {
      return {
        order_no: parsed.order_no.trim(),
        product_name: String(parsed.product_name || parsed.title || "").trim(),
      };
    }
  } catch {
    /* ignore storage errors */
  }
  return null;
}

if (!window.HubState) {
  window.HubState = reactive({
    activeOrder: readInitialOrder(),
  });
}

export const hubState = window.HubState;

export function getActiveOrder() {
  return hubState.activeOrder;
}

export function setActiveOrder(order) {
  if (!order || !String(order.order_no || "").trim()) {
    hubState.activeOrder = null;
    try { sessionStorage.removeItem(STORAGE_KEY); } catch { /* ignore */ }
  } else {
    const normalized = {
      order_no: String(order.order_no).trim(),
      product_name: String(order.product_name || order.title || "").trim(),
    };
    hubState.activeOrder = normalized;
    try { sessionStorage.setItem(STORAGE_KEY, JSON.stringify(normalized)); } catch { /* ignore */ }
  }
  window.dispatchEvent(new CustomEvent("hub:order-changed", { detail: { activeOrder: hubState.activeOrder } }));
  return hubState.activeOrder;
}

export function clearActiveOrder() {
  return setActiveOrder(null);
}
