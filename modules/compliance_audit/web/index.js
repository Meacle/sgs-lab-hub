import ConsistencyView from "/modules/compliance_audit/web/consistency_view.js";
import ManualAudit from "/modules/compliance_audit/web/manual_audit.js";
import PromptsView from "/modules/compliance_audit/web/prompts_view.js";
import StandardsAndRules from "/modules/compliance_audit/web/standards_and_rules.js";
import {
  refreshConfig,
  refreshConsistencyAudits,
  refreshHistory,
  refreshRules,
  refreshStandards,
  store,
} from "/modules/compliance_audit/web/store.js";

const { onMounted } = window.Vue;

function ensureStyles() {
  const href = "/modules/compliance_audit/web/styles.css";
  if (!document.querySelector(`link[data-mod-ca="${href}"]`)) {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = href;
    link.setAttribute("data-mod-ca", href);
    document.head.appendChild(link);
  }
}

export default {
  name: "ComplianceAudit",
  components: { ManualAudit, ConsistencyView, StandardsAndRules, PromptsView },
  props: {
    ctx: { type: Object, required: true },
  },
  setup() {
    onMounted(async () => {
      ensureStyles();
      await Promise.all([
        refreshConfig(),
        refreshStandards(),
        refreshRules(),
        refreshHistory(),
        refreshConsistencyAudits(),
      ]);
    });
    return { store };
  },
  template: `
    <div class="mod-compliance_audit mod-compliance p-5 max-w-7xl space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex flex-wrap items-center gap-1.5 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-1 text-xs">
          <button @click="store.subTab = 'manual'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'manual' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">说明书/标签核查</button>
          <button @click="store.subTab = 'consistency'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'consistency' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">跨载体一致性稽核</button>
          <button @click="store.subTab = 'standards'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'standards' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">标准清单与先例库 ({{ store.standards.length }})</button>
          <button @click="store.subTab = 'prompts'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'prompts' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">提示词管理</button>
        </div>
        <div v-if="store.toast" class="text-xs px-3 py-1.5 rounded-lg border" :class="store.toastKind === 'err' ? 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-900' : 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-900'">
          {{ store.toast }}
        </div>
      </div>

      <ManualAudit v-show="store.subTab === 'manual'" :ctx="ctx" />
      <ConsistencyView v-show="store.subTab === 'consistency'" :ctx="ctx" />
      <StandardsAndRules v-show="store.subTab === 'standards'" />
      <PromptsView v-show="store.subTab === 'prompts'" />
    </div>
  `,
};
