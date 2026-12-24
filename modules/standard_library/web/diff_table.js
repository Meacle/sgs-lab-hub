import * as api from "/modules/standard_library/web/api.js";
import { notify, refreshAiConfig, store } from "/modules/standard_library/web/store.js";
import { renderMarkdown, statusLabel, triageLabel } from "/modules/standard_library/web/util.js";

const { ref, reactive, computed } = window.Vue;

export default {
  name: "StandardLibraryDiffTable",
  props: {
    comparison: { type: Object, required: true },
  },
  emits: ["review-saved"],
  setup(props, { emit }) {
    const statusFilter = ref("all");
    const levelFilter = ref("all");
    const kw = ref("");
    const activeRow = ref(null);
    const reviewDraft = reactive({ tag: "", note: "" });
    const aiText = ref("");
    const aiLoading = ref(false);
    const pdfPreview = reactive({ open: false, side: "new", page: 1 });
    let aiAbort = null;

    const isDoc = computed(() => props.comparison?.mode === "doc");
    const reviews = computed(() => props.comparison?.reviews || {});
    const aiItems = computed(() => props.comparison?.result?.ai_assessment?.items || {});

    const allRows = computed(() => {
      const res = props.comparison?.result || {};
      if (isDoc.value) return res.clauses || [];
      const out = [];
      for (const sh of res.sheets || []) {
        for (const r of sh.rows || []) out.push({ ...r, _sheet: sh.label || sh.new_sheet || sh.old_sheet || "" });
      }
      return out;
    });

    const filteredRows = computed(() => {
      const q = kw.value.trim().toLowerCase();
      return allRows.value.filter((r) => {
        if (statusFilter.value === "changed" && r.status === "unchanged") return false;
        if (!["all", "changed"].includes(statusFilter.value) && r.status !== statusFilter.value) return false;
        const lv = aiItems.value[r.row_uid]?.level || "";
        if (levelFilter.value !== "all" && lv !== levelFilter.value) return false;
        if (q) {
          const hay = JSON.stringify([r.clause_id, r.old_clause_id, r.new_clause_id, r.title, r.key_display, r.old_content, r.new_content, r.category]).toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
    });

    const selectRow = (r) => {
      activeRow.value = r;
      const rev = reviews.value[r.row_uid] || {};
      reviewDraft.tag = rev.tag || "";
      reviewDraft.note = rev.note || "";
      aiText.value = rev.ai_summary || "";
    };

    const saveReview = async () => {
      if (!activeRow.value) return;
      try {
        await api.saveRowReview(props.comparison.id, activeRow.value.row_uid, { tag: reviewDraft.tag, note: reviewDraft.note });
        notify("审阅标注已保存");
        emit("review-saved");
      } catch (err) {
        notify(err.message || "保存失败", "err");
      }
    };

    const runAiInterpret = async () => {
      if (!activeRow.value || aiLoading.value) return;
      await refreshAiConfig();
      if (!store.activeAiConfig) {
        notify("请先在顶栏模型切换器或【全局设置】启用模型配置", "err");
        return;
      }
      aiLoading.value = true;
      aiText.value = "";
      aiAbort = new AbortController();
      try {
        await api.streamRowAiInterpret(
          props.comparison.id,
          activeRow.value.row_uid,
          (evt) => {
            if (evt.type === "chunk") aiText.value += evt.text || "";
            else if (evt.type === "done") {
              if (evt.text) aiText.value = evt.text;
              emit("review-saved");
            } else if (evt.type === "error") notify(evt.message || "AI 解读失败", "err");
          },
          aiAbort.signal
        );
      } catch (err) {
        if (err.name !== "AbortError") notify(err.message || "AI 解读中断", "err");
      } finally {
        aiLoading.value = false;
        aiAbort = null;
      }
    };

    const pdfUrl = computed(() =>
      `/api/library/diff/comparisons/${encodeURIComponent(props.comparison.id)}/pdf-page?side=${pdfPreview.side}&page=${pdfPreview.page}&zoom=1.5`
    );

    const openPdf = (side, page) => {
      if (!page || page < 1) return;
      pdfPreview.side = side;
      pdfPreview.page = page;
      pdfPreview.open = true;
    };

    return {
      isDoc, statusFilter, levelFilter, kw, filteredRows, reviews, aiItems,
      activeRow, reviewDraft, aiText, aiLoading, pdfPreview, pdfUrl,
      statusLabel, triageLabel, renderMarkdown, selectRow, saveReview, runAiInterpret, openPdf,
    };
  },
  template: `
    <div class="w-full min-w-0 space-y-3">
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <select v-model="statusFilter" class="h-8 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
          <option value="all">全部状态</option><option value="changed">仅看变更</option>
          <option value="modified">修改</option><option value="added">新增</option><option value="deleted">删除</option>
          <option v-if="isDoc" value="renumbered">改号顺延</option>
        </select>
        <select v-model="levelFilter" class="h-8 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
          <option value="all">全部分级</option><option value="SUBSTANTIVE">实质变更</option><option value="MINOR">次要微调</option><option value="NOISE">编辑/噪音</option>
        </select>
        <input v-model="kw" placeholder="搜索条款号 / 测试项 / 内容..." class="flex-1 min-w-[200px] h-8 px-3 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
        <span class="text-slate-500">共 {{ filteredRows.length }} 条</span>
      </div>

      <div class="sl-fluid-grid grid grid-cols-1 xl:grid-cols-3 gap-3">
        <div class="xl:col-span-2 min-w-0 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-auto max-h-[540px]">
          <table class="w-full text-xs">
            <thead class="bg-slate-50 dark:bg-slate-800/60 text-slate-500 sticky top-0">
              <tr>
                <th class="px-3 py-2 text-left">状态</th>
                <th class="px-3 py-2 text-left">{{ isDoc ? '条款号 / 标题' : '工作表 / 主键' }}</th>
                <th class="px-3 py-2 text-left">AI 分级</th>
                <th class="px-3 py-2 text-left">审阅</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
              <tr v-for="r in filteredRows.slice(0, 300)" :key="r.row_uid" @click="selectRow(r)"
                  class="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/50"
                  :class="activeRow?.row_uid === r.row_uid ? 'bg-emerald-50/70 dark:bg-emerald-950/30' : ''">
                <td class="px-3 py-2 whitespace-nowrap">{{ statusLabel(r.status) }}</td>
                <td class="px-3 py-2">
                  <div class="font-medium">{{ isDoc ? (r.new_clause_id || r.old_clause_id || '—') + ' ' + (r.title || r.new_title || r.old_title || '') : (r.key_display || '—') }}</div>
                  <div class="text-[11px] text-slate-500 truncate max-w-md">{{ isDoc ? (r.new_content || r.old_content || '').slice(0, 90) : r._sheet + (r.changed_columns?.length ? ' · 变更列: ' + r.changed_columns.join(', ') : '') }}</div>
                </td>
                <td class="px-3 py-2 whitespace-nowrap">{{ triageLabel(aiItems[r.row_uid]?.level) }}</td>
                <td class="px-3 py-2 whitespace-nowrap text-slate-500">{{ reviews[r.row_uid]?.tag || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="min-w-0 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3 text-xs">
          <div v-if="!activeRow" class="text-slate-400 text-center py-12">点击左侧任意差异行查看详情、标注与 AI 解读。</div>
          <template v-else>
            <div class="flex items-center justify-between gap-2">
              <div class="font-semibold text-sm truncate">{{ isDoc ? (activeRow.new_clause_id || activeRow.old_clause_id) : activeRow.key_display }}</div>
              <div v-if="isDoc" class="flex gap-1 shrink-0">
                <button v-if="activeRow.old_page" @click="openPdf('old', activeRow.old_page)" class="px-2 py-0.5 rounded border">旧 P.{{ activeRow.old_page }}</button>
                <button v-if="activeRow.new_page" @click="openPdf('new', activeRow.new_page)" class="px-2 py-0.5 rounded border">新 P.{{ activeRow.new_page }}</button>
              </div>
            </div>
            <div class="space-y-1.5 max-h-48 overflow-auto">
              <div class="p-2 rounded bg-rose-50/60 dark:bg-rose-950/20"><b>旧版：</b><div class="whitespace-pre-wrap mt-0.5">{{ isDoc ? (activeRow.old_content || '（无）') : JSON.stringify(activeRow.old_cells || {}, null, 0) }}</div></div>
              <div class="p-2 rounded bg-emerald-50/60 dark:bg-emerald-950/20"><b>新版：</b><div class="whitespace-pre-wrap mt-0.5">{{ isDoc ? (activeRow.new_content || '（无）') : JSON.stringify(activeRow.new_cells || {}, null, 0) }}</div></div>
            </div>
            <div class="space-y-1.5 pt-2 border-t border-slate-200 dark:border-slate-800">
              <div class="flex gap-2">
                <select v-model="reviewDraft.tag" class="h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-transparent">
                  <option value="">无标签</option><option value="已确认">已确认</option><option value="需更新SOP">需更新SOP</option><option value="需购夹具">需购夹具</option><option value="忽略">忽略</option>
                </select>
                <button @click="saveReview" class="h-7 px-3 rounded bg-slate-900 dark:bg-emerald-600 text-white">保存标注</button>
              </div>
              <textarea v-model="reviewDraft.note" rows="2" placeholder="实验室内部审阅批注..." class="w-full p-2 rounded border border-slate-300 dark:border-slate-700 bg-transparent"></textarea>
            </div>
            <div class="space-y-1.5 pt-2 border-t border-slate-200 dark:border-slate-800">
              <div class="flex items-center justify-between"><span class="font-semibold">AI 变更解读</span><button @click="runAiInterpret" :disabled="aiLoading" class="px-2.5 py-1 rounded bg-emerald-600 text-white disabled:opacity-40">{{ aiLoading ? '解读中...' : '生成解读' }}</button></div>
              <div v-if="aiText" class="p-2.5 rounded bg-slate-50 dark:bg-slate-800 leading-relaxed prose dark:prose-invert max-w-none" v-html="renderMarkdown(aiText)"></div>
            </div>
          </template>
        </div>
      </div>

      <div v-if="pdfPreview.open" class="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4">
        <div class="w-full max-w-3xl max-h-[90vh] bg-white dark:bg-slate-900 rounded-xl flex flex-col overflow-hidden">
          <div class="h-10 px-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs">
            <span>{{ pdfPreview.side === 'old' ? '旧版原件' : '新版原件' }} · 第 {{ pdfPreview.page }} 页</span>
            <button @click="pdfPreview.open = false" class="px-2.5 py-1 rounded bg-slate-900 text-white">关闭</button>
          </div>
          <div class="flex-1 overflow-auto p-3 bg-slate-200 dark:bg-slate-950 flex justify-center"><img :src="pdfUrl" class="max-w-full shadow bg-white" /></div>
        </div>
      </div>
    </div>
  `,
};
