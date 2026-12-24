import * as api from "/modules/standard_library/web/api.js";

const { reactive } = window.Vue;

export const store = reactive({
  subTab: "library", // library | diff | compare | history
  documents: [],
  docsLoading: false,
  comparisons: [],
  activeComparison: null,
  activeAiConfig: null,
  toast: "",
  toastKind: "ok", // ok | err
  selectedDocIds: [],
});

let toastTimer = null;

export function notify(msg, kind = "ok") {
  store.toast = msg;
  store.toastKind = kind;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    if (store.toast === msg) store.toast = "";
  }, 3500);
}

export async function refreshAiConfig() {
  try {
    store.activeAiConfig = await api.checkActiveAiConfig();
  } catch {
    store.activeAiConfig = null;
  }
}

export async function refreshDocuments() {
  store.docsLoading = true;
  try {
    const res = await api.fetchDocuments();
    store.documents = res.items || [];
  } catch (err) {
    notify(err.message || "加载标准库失败", "err");
  } finally {
    store.docsLoading = false;
  }
}

export async function refreshComparisons() {
  try {
    const res = await api.fetchComparisons(50);
    store.comparisons = res.items || [];
  } catch (err) {
    notify(err.message || "加载历史对比记录失败", "err");
  }
}

export async function openComparisonById(id) {
  try {
    const data = await api.fetchComparison(id);
    store.activeComparison = data;
    store.subTab = "diff";
  } catch (err) {
    notify(err.message || "读取对比记录失败", "err");
  }
}
