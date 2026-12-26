import DataEditor from "/modules/lab_report/web/data_editor.js";
import ImportExport from "/modules/lab_report/web/import_export.js";
import ProjectList from "/modules/lab_report/web/project_list.js";
import { refreshReports, refreshStandards, store } from "/modules/lab_report/web/store.js";

const { onMounted } = window.Vue;

function ensureStyles() {
  const href = "/modules/lab_report/web/styles.css";
  if (!document.querySelector(`link[data-mod-lr="${href}"]`)) {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = href;
    link.setAttribute("data-mod-lr", href);
    document.head.appendChild(link);
  }
}

export default {
  name: "LabReport",
  components: { ProjectList, DataEditor, ImportExport },
  props: {
    ctx: { type: Object, required: true },
  },
  setup() {
    onMounted(async () => {
      ensureStyles();
      await Promise.all([refreshStandards(), refreshReports()]);
    });
    return { store };
  },
  template: `
    <div class="mod-lab_report mod-report p-5 max-w-7xl space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-1.5 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-1 text-xs">
          <button @click="store.subTab = 'projects'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'projects' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">报告项目 ({{ store.reports.length }})</button>
          <button @click="store.subTab = 'editor'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'editor' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">数据录入与导出</button>
          <button @click="store.subTab = 'import'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'import' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">模板导入向导</button>
        </div>
        <div v-if="store.toast" class="text-xs px-3 py-1.5 rounded-lg border" :class="store.toastKind === 'err' ? 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-900' : 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-900'">
          {{ store.toast }}
        </div>
      </div>

      <ProjectList v-show="store.subTab === 'projects'" />
      <DataEditor v-show="store.subTab === 'editor'" :ctx="ctx" />
      <ImportExport v-show="store.subTab === 'import'" />
    </div>
  `,
};
