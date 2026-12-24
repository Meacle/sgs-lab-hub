import * as api from "/modules/compliance_audit/web/api.js";
import { notify, refreshRules, refreshStandards, store } from "/modules/compliance_audit/web/store.js";
import { makeDropHandlers } from "/modules/compliance_audit/web/util.js";

const { ref, reactive } = window.Vue;

export default {
  name: "ComplianceStandardsAndRules",
  setup() {
    const stdForm = reactive({ id: null, code: "", category: "manual", content: "", note: "" });
    const ruleForm = reactive({
      id: null, standard_name: "*", category: "all", clause_pattern: "",
      ai_misjudgment: "", lab_rule: "", expected_tendency: "GUIDANCE",
    });

    const syncModal = reactive({
      open: false,
      loading: false,
      libDocs: [],
      selectedDocId: "",
      complianceOnly: true,
      includeNotes: true,
      category: "manual",
      clauses: [],
      checkedIds: [],
    });

    const saveStd = async () => {
      if (!stdForm.code.trim() || !stdForm.content.trim()) {
        notify("请填写标准名称与条款内容", "err");
        return;
      }
      try {
        await api.saveStandard({ ...stdForm }, stdForm.id);
        Object.assign(stdForm, { id: null, code: "", category: "manual", content: "", note: "" });
        notify("合规标准已保存");
        await refreshStandards();
      } catch (err) {
        notify(err.message || "保存标准失败", "err");
      }
    };

    const editStd = (s) => {
      Object.assign(stdForm, { id: s.id, code: s.code, category: s.category, content: s.content, note: s.note || "" });
    };

    const removeStd = async (id) => {
      if (!confirm("确定删除该合规标准？")) return;
      try {
        await api.deleteStandard(id);
        notify("已删除");
        await refreshStandards();
      } catch (err) {
        notify(err.message, "err");
      }
    };

    // ---------- 一键直连本机标准库同步 ----------
    const openSyncModal = async () => {
      syncModal.open = true;
      syncModal.loading = true;
      syncModal.clauses = [];
      syncModal.checkedIds = [];
      try {
        const res = await api.listLibraryStandards();
        syncModal.libDocs = res.items || [];
        if (syncModal.libDocs.length && !syncModal.selectedDocId) {
          syncModal.selectedDocId = syncModal.libDocs[0].doc_id;
        }
        if (syncModal.selectedDocId) await loadSyncClauses();
      } catch (err) {
        notify(err.message || "读取本机标准库失败", "err");
      } finally {
        syncModal.loading = false;
      }
    };

    const loadSyncClauses = async () => {
      if (!syncModal.selectedDocId) return;
      syncModal.loading = true;
      try {
        const res = await api.previewLibraryClauses(syncModal.selectedDocId, syncModal.complianceOnly, syncModal.includeNotes);
        syncModal.clauses = res.items || [];
        syncModal.checkedIds = syncModal.clauses.map((c) => c.id);
      } catch (err) {
        notify(err.message || "预览条款失败", "err");
      } finally {
        syncModal.loading = false;
      }
    };

    const toggleAllSync = () => {
      if (syncModal.checkedIds.length === syncModal.clauses.length) syncModal.checkedIds = [];
      else syncModal.checkedIds = syncModal.clauses.map((c) => c.id);
    };

    const commitSync = async () => {
      if (!syncModal.selectedDocId || !syncModal.checkedIds.length) {
        notify("请至少勾选一条条款", "err");
        return;
      }
      try {
        const res = await api.commitLibrarySync({
          doc_id: syncModal.selectedDocId,
          category: syncModal.category,
          filter_compliance_only: syncModal.complianceOnly,
          include_notes: syncModal.includeNotes,
          clause_ids: syncModal.checkedIds,
        });
        syncModal.open = false;
        notify(`已同步 ${res.clause_count} 条条款（含实验室批注 ${res.notes_count} 条）`);
        await refreshStandards();
      } catch (err) {
        notify(err.message || "同步失败", "err");
      }
    };

    // ---------- 外部快照拖拽导入 ----------
    const handleSnapshotFiles = async (files) => {
      if (!files[0]) return;
      try {
        const res = await api.importSnapshotFile(files[0]);
        notify(`已导入外部快照 ${res.count} 份标准`);
        await refreshStandards();
      } catch (err) {
        notify(err.message || "导入快照失败", "err");
      }
    };
    const snapDrop = makeDropHandlers(handleSnapshotFiles);

    // ---------- 实验室判标先例库 ----------
    const saveRule = async () => {
      if (!ruleForm.lab_rule.trim()) {
        notify("请填写实验室判标尺度", "err");
        return;
      }
      try {
        await api.saveFeedbackRule({ ...ruleForm, enabled: true }, ruleForm.id);
        Object.assign(ruleForm, { id: null, standard_name: "*", category: "all", clause_pattern: "", ai_misjudgment: "", lab_rule: "", expected_tendency: "GUIDANCE" });
        notify("先例规则已保存");
        await refreshRules();
      } catch (err) {
        notify(err.message, "err");
      }
    };

    const toggleRule = async (r) => {
      await api.toggleFeedbackRule(r.id);
      await refreshRules();
    };

    const removeRule = async (id) => {
      await api.deleteFeedbackRule(id);
      await refreshRules();
    };

    const handleRuleImport = async (files) => {
      if (!files[0]) return;
      try {
        const res = await api.importFeedbackRules(files[0]);
        notify(`已导入 ${res.count} 条先例规则`);
        await refreshRules();
      } catch (err) {
        notify(err.message, "err");
      }
    };
    const ruleDrop = makeDropHandlers(handleRuleImport);

    return {
      store, stdForm, ruleForm, syncModal, snapDrop, ruleDrop,
      saveStd, editStd, removeStd,
      openSyncModal, loadSyncClauses, toggleAllSync, commitSync,
      handleSnapshotFiles, saveRule, toggleRule, removeRule,
      exportRules: api.exportFeedbackRules, handleRuleImport,
    };
  },
  template: `
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <!-- 合规标准清单 -->
      <div class="ca-card p-4 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="text-sm font-semibold">合规核查标准清单</h2>
            <p class="text-xs text-slate-500">支持直连本机标准库一键同步（含批注），或拖入外部 ZIP/JSON 快照。</p>
          </div>
          <button @click="openSyncModal" class="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-medium hover:opacity-90">
            从本机标准库一键同步
          </button>
        </div>

        <label @dragover="snapDrop.onDragover" @drop="snapDrop.onDrop" class="ca-dropzone block p-3 text-center text-xs text-slate-500 cursor-pointer">
          拖入或点击导入外部 .zip / .json 快照（同事离线互传兜底）
          <input type="file" accept=".zip,.json" class="hidden" @change="handleSnapshotFiles($event.target.files)" />
        </label>

        <div class="space-y-2 text-xs">
          <div class="grid grid-cols-3 gap-2">
            <input v-model="stdForm.code" placeholder="标准名称（如 EN 71-1:2024）" class="col-span-2 h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
            <select v-model="stdForm.category" class="h-8 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
              <option value="manual">说明书</option><option value="label">标签</option>
            </select>
          </div>
          <textarea v-model="stdForm.content" rows="4" placeholder="粘贴标准条款原文..." class="w-full p-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent"></textarea>
          <div class="flex justify-end"><button @click="saveStd" class="px-3 py-1.5 rounded bg-slate-900 dark:bg-emerald-600 text-white">{{ stdForm.id ? '更新标准' : '新增标准' }}</button></div>
        </div>

        <div class="space-y-2 max-h-80 overflow-auto text-xs">
          <div v-if="!store.standards.length" class="text-center text-slate-400 py-4">暂无标准，请点击上方「从本机标准库一键同步」或新增。</div>
          <div v-for="s in store.standards" :key="s.id" class="p-2.5 rounded-lg border border-slate-200 dark:border-slate-800 space-y-1">
            <div class="flex items-center justify-between gap-2">
              <div class="font-medium truncate">{{ s.code }} <span class="text-slate-400 font-normal">[{{ s.category === 'label' ? '标签' : '说明书' }}]</span></div>
              <div class="flex gap-1.5 shrink-0">
                <button @click="editStd(s)" class="px-2 py-0.5 rounded border">编辑</button>
                <button @click="removeStd(s.id)" class="px-2 py-0.5 rounded border border-rose-300 text-rose-600">删</button>
              </div>
            </div>
            <div class="text-[11px] text-slate-500">{{ s.note }} <span v-if="s.source_library_doc_id" class="text-emerald-600">· 溯源 {{ s.source_library_doc_id }}</span></div>
          </div>
        </div>
      </div>

      <!-- 实验室判标先例记忆库 -->
      <div class="ca-card p-4 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="text-sm font-semibold">实验室判标先例记忆库</h2>
            <p class="text-xs text-slate-500">启用后的先例会自动作为 Few-Shot 规则注入合规核查 Prompt。</p>
          </div>
          <div class="flex gap-1.5 text-xs">
            <button @click="exportRules" class="px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700">导出 JSON</button>
            <label @dragover="ruleDrop.onDragover" @drop="ruleDrop.onDrop" class="px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 cursor-pointer">
              导入 JSON<input type="file" accept=".json" class="hidden" @change="handleRuleImport($event.target.files)" />
            </label>
          </div>
        </div>

        <div class="space-y-2 text-xs">
          <div class="grid grid-cols-3 gap-2">
            <input v-model="ruleForm.standard_name" placeholder="适用标准(*通用)" class="h-8 px-2 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
            <input v-model="ruleForm.clause_pattern" placeholder="条款特征(如 4.2)" class="h-8 px-2 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
            <select v-model="ruleForm.expected_tendency" class="h-8 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
              <option value="GUIDANCE">GUIDANCE</option><option value="PASS">偏向 PASS</option><option value="PARTIAL">偏向 PARTIAL</option><option value="FAIL">偏向 FAIL</option><option value="NA">偏向 NA</option>
            </select>
          </div>
          <input v-model="ruleForm.ai_misjudgment" placeholder="AI 曾出现的误判（可选）" class="w-full h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
          <textarea v-model="ruleForm.lab_rule" rows="2" placeholder="实验室确认的判标尺度（必填）..." class="w-full p-2 rounded border border-slate-300 dark:border-slate-700 bg-transparent"></textarea>
          <div class="flex justify-end"><button @click="saveRule" class="px-3 py-1.5 rounded bg-slate-900 dark:bg-emerald-600 text-white">保存先例</button></div>
        </div>

        <div class="space-y-2 max-h-80 overflow-auto text-xs">
          <div v-if="!store.rules.length" class="text-center text-slate-400 py-4">暂无判标先例规则</div>
          <div v-for="r in store.rules" :key="r.id" class="p-2.5 rounded-lg border border-slate-200 dark:border-slate-800 space-y-1">
            <div class="flex items-center justify-between gap-2">
              <span class="font-medium">{{ r.standard_name }} · {{ r.clause_pattern || '通用' }} <span class="text-slate-400">({{ r.expected_tendency }})</span></span>
              <div class="flex gap-1.5">
                <button @click="toggleRule(r)" class="px-2 py-0.5 rounded border">{{ r.enabled ? '已启用' : '已停用' }}</button>
                <button @click="removeRule(r.id)" class="px-2 py-0.5 rounded border border-rose-300 text-rose-600">删</button>
              </div>
            </div>
            <div class="text-slate-600 dark:text-slate-300">{{ r.lab_rule }}</div>
          </div>
        </div>
      </div>

      <!-- 直连本机标准库一键同步弹窗 -->
      <div v-if="syncModal.open" class="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
        <div class="w-full max-w-3xl max-h-[85vh] bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 flex flex-col overflow-hidden text-xs">
          <div class="h-12 px-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
            <h3 class="text-sm font-semibold">从本机标准库一键同步条款</h3>
            <button @click="syncModal.open = false" class="px-2.5 py-1 rounded border">关闭</button>
          </div>
          <div class="p-4 space-y-3 border-b border-slate-200 dark:border-slate-800">
            <div class="flex flex-wrap items-center gap-2">
              <select v-model="syncModal.selectedDocId" @change="loadSyncClauses" class="flex-1 min-w-[220px] h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
                <option v-for="d in syncModal.libDocs" :key="d.doc_id" :value="d.doc_id">
                  {{ d.standard_code || d.title }} {{ d.version_label }} ({{ d.clause_count }} 条款)
                </option>
              </select>
              <select v-model="syncModal.category" class="h-8 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
                <option value="manual">写入为说明书标准</option><option value="label">写入为标签标准</option>
              </select>
            </div>
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-4">
                <label class="flex items-center gap-1.5"><input type="checkbox" v-model="syncModal.complianceOnly" @change="loadSyncClauses" />仅说明书/标签/警示条款</label>
                <label class="flex items-center gap-1.5"><input type="checkbox" v-model="syncModal.includeNotes" @change="loadSyncClauses" />自动附带实验室批注</label>
              </div>
              <button @click="toggleAllSync" class="text-emerald-600">全选 / 反选 ({{ syncModal.checkedIds.length }}/{{ syncModal.clauses.length }})</button>
            </div>
          </div>
          <div class="flex-1 overflow-auto p-4 space-y-2">
            <div v-if="syncModal.loading" class="text-center text-slate-500 py-8">正在直连读取 standard_library.public_api...</div>
            <div v-else-if="!syncModal.clauses.length" class="text-center text-slate-500 py-8">当前筛选条件下无匹配条款，可尝试取消勾选「仅说明书/标签/警示条款」。</div>
            <label v-for="c in syncModal.clauses" :key="c.id" class="flex items-start gap-2.5 p-2.5 rounded-lg border border-slate-200 dark:border-slate-800 cursor-pointer">
              <input type="checkbox" :value="c.id" v-model="syncModal.checkedIds" class="mt-0.5" />
              <div class="min-w-0 space-y-0.5">
                <div class="font-semibold">{{ c.clause_no }} {{ c.title }}</div>
                <div class="text-slate-600 dark:text-slate-300 line-clamp-2">{{ c.content }}</div>
                <div v-if="c.notes_text" class="text-amber-700 dark:text-amber-300">[批注] {{ c.notes_text }}</div>
              </div>
            </label>
          </div>
          <div class="px-4 py-3 border-t border-slate-200 dark:border-slate-800 flex justify-end gap-2">
            <button @click="syncModal.open = false" class="px-3 py-1.5 rounded border">取消</button>
            <button @click="commitSync" :disabled="!syncModal.checkedIds.length" class="px-4 py-1.5 rounded bg-emerald-600 text-white disabled:opacity-40">确认同步写入合规清单</button>
          </div>
        </div>
      </div>
    </div>
  `,
};
