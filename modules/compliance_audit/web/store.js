import * as api from "/modules/compliance_audit/web/api.js";

const { reactive } = window.Vue;

export const store = reactive({
  subTab: "manual", // manual | consistency | standards | rules | prompts
  standardsLoaded: false,
  standards: [],
  rules: [],
  history: [],
  activeRun: null,
  consistencyAudits: [],
  activeConsistency: null,
  activeConfig: null,
  toast: "",
  toastKind: "ok",
});

let timer = null;

export function notify(msg, kind = "ok") {
  store.toast = msg;
  store.toastKind = kind;
  if (timer) clearTimeout(timer);
  timer = setTimeout(() => {
    if (store.toast === msg) store.toast = "";
  }, 3500);
}

export async function refreshConfig() {
  try {
    store.activeConfig = await api.getActiveModelConfig();
  } catch {
    store.activeConfig = null;
  }
}

export async function refreshStandards() {
  try {
    const res = await api.listStandards();
    store.standards = res.items || [];
  } catch (err) {
    notify(err.message || "加载合规标准失败", "err");
  } finally {
    store.standardsLoaded = true;
  }
}

export async function refreshRules() {
  try {
    const res = await api.listFeedbackRules();
    store.rules = res.items || [];
  } catch (err) {
    notify(err.message || "加载判标经验库失败", "err");
  }
}

export async function refreshHistory() {
  try {
    const res = await api.listHistory();
    store.history = res.items || [];
  } catch (err) {
    notify(err.message || "加载核查历史失败", "err");
  }
}

export async function refreshConsistencyAudits() {
  try {
    const res = await api.listConsistencyAudits();
    store.consistencyAudits = res.items || [];
  } catch (err) {
    notify(err.message || "加载跨载体历史失败", "err");
  }
}
