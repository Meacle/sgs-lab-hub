import * as api from "/modules/compliance_audit/web/api.js";
import ConsistencyView from "/modules/compliance_audit/web/consistency_view.js";
import ManualAudit from "/modules/compliance_audit/web/manual_audit.js";
import PromptsView from "/modules/compliance_audit/web/prompts_view.js";
import StandardsView from "/modules/compliance_audit/web/standards_view.js";
import RulesView from "/modules/compliance_audit/web/rules_view.js";
import {
  notify,
  refreshConfig,
  refreshConsistencyAudits,
  refreshHistory,
  refreshRules,
  refreshStandards,
  store,
} from "/modules/compliance_audit/web/store.js";

const { onMounted, onBeforeUnmount, watch } = window.Vue;
const VALID_SUBTABS = ["manual", "consistency", "standards", "rules", "prompts"];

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
  components: { ManualAudit, ConsistencyView, StandardsView, RulesView, PromptsView },
  props: {
    ctx: { type: Object, required: true },
  },
  setup() {
    const applyNav = async (moduleName, subTab, runId) => {
      if (moduleName !== "compliance_audit") return false;
      if (VALID_SUBTABS.includes(subTab)) {
        store.subTab = subTab;
      }
      if (runId) {
        try {
          const detail = await api.getHistory(runId);
          if (detail?.item) {
            store.activeRun = detail.item;
            store.subTab = "manual";
          }
        } catch (err) {
          notify(err?.message || "加载指定核查结果失败", "err");
        }
      }
      return true;
    };

    const onModuleNavigate = (e) => {
      const detail = e?.detail || {};
      applyNav(detail.module, detail.subTab, detail.run_id);
    };

    watch(
      () => store.subTab,
      (tab) => {
        if (tab === "standards") refreshStandards();
        if (tab === "rules") refreshRules();
      }
    );

    onMounted(async () => {
      ensureStyles();
      const pending = window.__SGS_PENDING_NAV;
      if (pending && pending.module === "compliance_audit") {
        await applyNav(pending.module, pending.subTab, pending.run_id);
        delete window.__SGS_PENDING_NAV;
      }
      window.addEventListener("sgs:module-navigate", onModuleNavigate);
      await Promise.all([
        refreshConfig(),
        refreshStandards(),
        refreshRules(),
        refreshHistory(),
        refreshConsistencyAudits(),
      ]);
    });

    onBeforeUnmount(() => {
      window.removeEventListener("sgs:module-navigate", onModuleNavigate);
    });

    return { store };
  },
  template: `
    <div class="mod-compliance_audit mod-compliance w-full min-w-0 p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex flex-wrap items-center gap-1.5 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-1 text-xs">
          <button @click="store.subTab = 'manual'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'manual' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">说明书 / 标签核查</button>
          <button @click="store.subTab = 'consistency'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'consistency' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">跨载体一致性稽核</button>
          <button @click="store.subTab = 'standards'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'standards' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">核查标准管理</button>
          <button @click="store.subTab = 'rules'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'rules' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">判标经验库</button>
          <button @click="store.subTab = 'prompts'" class="px-3 py-1.5 rounded-lg transition" :class="store.subTab === 'prompts' ? 'bg-slate-900 text-white dark:bg-emerald-600 font-medium' : 'text-slate-600 dark:text-slate-300'">提示词管理</button>
        </div>
        <div class="flex items-center gap-3 min-w-0">
          <span v-if="store.subTab === 'standards'" class="text-xs text-slate-500">已入库 {{ store.standards.length }} 份核查标准</span>
          <span v-else-if="store.subTab === 'rules'" class="text-xs text-slate-500">共 {{ store.rules.length }} 条判标经验</span>
          <div v-if="store.toast" class="text-xs px-3 py-1.5 rounded-lg border" :class="store.toastKind === 'err' ? 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-900' : 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-900'">
            {{ store.toast }}
          </div>
        </div>
      </div>

      <ManualAudit v-show="store.subTab === 'manual'" :ctx="ctx" />
      <ConsistencyView v-show="store.subTab === 'consistency'" :ctx="ctx" />
      <StandardsView v-show="store.subTab === 'standards'" :ctx="ctx" />
      <RulesView v-show="store.subTab === 'rules'" :ctx="ctx" />
      <PromptsView v-show="store.subTab === 'prompts'" :ctx="ctx" />
    </div>
  `,
};
