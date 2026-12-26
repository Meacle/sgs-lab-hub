import * as api from "/modules/lab_report/web/api.js";

const { reactive } = window.Vue;

export const store = reactive({
  subTab: "projects", // projects | editor | import
  standards: [],
  reports: [],
  activeReport: null,
  activeSchema: null,
  schemasById: {},
  activeStdIdx: 0,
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

export async function ensureSchemaLoaded(standardId) {
  if (!standardId) return null;
  if (store.schemasById[standardId]) return store.schemasById[standardId];
  const schema = await api.getStandard(standardId);
  store.schemasById[standardId] = schema;
  return schema;
}

export async function openReport(id) {
  try {
    const rep = await api.getReport(id);
    if (!Array.isArray(rep.standards_data) || !rep.standards_data.length) {
      rep.standards_data = [
        {
          standard_id: rep.standard_id,
          sample: rep.sample || {},
          clause_results: rep.clause_results || {},
        },
      ];
    }
    const loaded = {};
    for (const entry of rep.standards_data) {
      if (entry.standard_id) {
        loaded[entry.standard_id] = await ensureSchemaLoaded(entry.standard_id);
      }
    }
    store.schemasById = { ...store.schemasById, ...loaded };
    store.activeStdIdx = 0;
    store.activeReport = rep;
    store.activeSchema = store.schemasById[rep.standards_data[0].standard_id] || null;
    store.subTab = "editor";
  } catch (err) {
    notify(err.message || "打开报告失败", "err");
  }
}
