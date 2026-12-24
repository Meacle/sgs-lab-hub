import * as api from "/modules/lab_report/web/api.js";

const { reactive } = window.Vue;

export const store = reactive({
  subTab: "projects", // projects | editor | import
  standards: [],
  reports: [],
  activeReport: null,
  activeSchema: null,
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

export async function refreshStandards() {
  try {
    store.standards = await api.listStandards();
  } catch (err) {
    notify(err.message || "加载报告标准模板失败", "err");
  }
}

export async function refreshReports(q = "") {
  try {
    store.reports = await api.listReports(q);
  } catch (err) {
    notify(err.message || "加载报告项目列表失败", "err");
  }
}

export async function openReport(id) {
  try {
    const rep = await api.getReport(id);
    const schema = await api.getStandard(rep.standard_id);
    store.activeReport = rep;
    store.activeSchema = schema;
    store.subTab = "editor";
  } catch (err) {
    notify(err.message || "打开报告失败", "err");
  }
}
