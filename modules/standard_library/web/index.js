import * as api from "/modules/standard_library/web/api.js";
import CompareView from "/modules/standard_library/web/compare_view.js";
import DiffView from "/modules/standard_library/web/diff_view.js";
import LibraryView from "/modules/standard_library/web/library_view.js";
import StandardAgent from "/modules/standard_library/web/agent_view.js";
import { notify, openComparisonById, refreshAiConfig, refreshComparisons, refreshDocuments, store } from "/modules/standard_library/web/store.js";
import { shortTime } from "/modules/standard_library/web/util.js";

const { onMounted } = window.Vue;

const CSS_FILES = [
  "/modules/standard_library/web/styles_base.css",
  "/modules/standard_library/web/styles_layout.css",
  "/modules/standard_library/web/styles_diff.css",
  "/modules/standard_library/web/styles_doc.css",
  "/modules/standard_library/web/styles_extract.css",
  "/modules/standard_library/web/styles_agent.css",
];

function ensureModuleStyles() {
  for (const href of CSS_FILES) {
    if (!document.querySelector(`link[data-mod-sl="${href}"]`)) {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = href;
      link.setAttribute("data-mod-sl", href);
      document.head.appendChild(link);
    }
  }
}

export default {
  name: "StandardLibrary",
  components: { LibraryView, DiffView, CompareView, StandardAgent },
  props: {
    ctx: { type: Object, required: true },
  },
  setup() {
    const deleteHistory = async (id) => {
      if (!confirm("确定删除该对比记录？")) return;
      try {
        await api.deleteComparison(id);
        if (store.activeComparison?.id === id) store.activeComparison = null;
        await refreshComparisons();
        notify("记录已删除");
      } catch (err) {
        notify(err.message || "删除失败", "err");
      }
    };

    onMounted(async () => {
      ensureModuleStyles();
      await Promise.all([refreshAiConfig(), refreshDocuments(), refreshComparisons()]);
    });

    return { store, openComparisonById, deleteHistory, shortTime };
  },
  template: `
    <div class="mod-standard_library mod-library w-full min-w-0 max-w-none p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex items-center gap-1.5 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-1 text-xs">
          <button @click="store.subTab = 'library'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'library' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">标准台账 ({{ store.documents.length }})</button>
          <button @click="store.subTab = 'agent'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'agent' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">🤖 标准 AI 助手</button>
          <button @click="store.subTab = 'diff'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'diff' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">版本对比</button>
          <button @click="store.subTab = 'compare'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'compare' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">横向对比与问答</button>
          <button @click="store.subTab = 'history'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'history' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">历史记录 ({{ store.comparisons.length }})</button>
        </div>
        <div v-if="store.toast" class="text-xs px-3 py-1.5 rounded-lg border" :class="store.toastKind === 'err' ? 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-900' : 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-900'">
          {{ store.toast }}
        </div>
      </div>

      <LibraryView v-show="store.subTab === 'library'" :ctx="ctx" />
      <StandardAgent v-show="store.subTab === 'agent'" :ctx="ctx" />
      <DiffView v-show="store.subTab === 'diff'" />
      <CompareView v-show="store.subTab === 'compare'" />

      <div v-show="store.subTab === 'history'" class="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
        <div v-if="!store.comparisons.length" class="p-8 text-center text-sm text-slate-500">暂无历史对比记录</div>
        <div v-else class="overflow-x-auto">
          <table class="w-full text-xs">
          <thead class="bg-slate-50 dark:bg-slate-800/60 text-slate-500">
            <tr><th class="px-4 py-2 text-left">模式</th><th class="px-4 py-2 text-left">旧版 → 新版</th><th class="px-4 py-2 text-left">时间</th><th class="px-4 py-2 text-right">操作</th></tr>
          </thead>
          <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
            <tr v-for="item in store.comparisons" :key="item.id">
              <td class="px-4 py-2">{{ item.mode === 'doc' ? '标准文档' : 'Excel Protocol' }}</td>
              <td class="px-4 py-2 font-medium">{{ item.old_filename }} → {{ item.new_filename }}</td>
              <td class="px-4 py-2 text-slate-500">{{ shortTime(item.created_at) }}</td>
              <td class="px-4 py-2 text-right space-x-1.5">
                <button @click="openComparisonById(item.id)" class="px-2.5 py-1 rounded bg-slate-900 dark:bg-emerald-600 text-white">打开</button>
                <button @click="deleteHistory(item.id)" class="px-2.5 py-1 rounded border border-rose-300 text-rose-600">删除</button>
              </td>
            </tr>
          </tbody>
          </table>
        </div>
      </div>
    </div>
  `,
};
