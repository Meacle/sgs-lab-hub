import * as api from "/modules/standard_library/web/api.js";
import { notify, refreshAiConfig, store } from "/modules/standard_library/web/store.js";
import { renderMarkdown } from "/modules/standard_library/web/util.js";

const { ref, computed } = window.Vue;

export default {
  name: "StandardLibraryCompareView",
  setup() {
    const query = ref("");
    const comparing = ref(false);
    const compareResult = ref(null);

    const question = ref("");
    const askAggregate = ref(true);
    const asking = ref(false);
    const askHistory = ref([]);
    const askSources = ref([]);
    const askAnswer = ref("");
    let askAbort = null;

    const canCompare = computed(() => store.selectedDocIds.length >= 2 && query.value.trim().length > 0);
    const renderedAnswer = computed(() => renderMarkdown(askAnswer.value));

    const toggleDoc = (id) => {
      const idx = store.selectedDocIds.indexOf(id);
      if (idx >= 0) store.selectedDocIds.splice(idx, 1);
      else if (store.selectedDocIds.length < 4) store.selectedDocIds.push(id);
      else notify("最多同时选择 4 份标准", "err");
    };

    const runCompare = async () => {
      if (!canCompare.value) return;
      comparing.value = true;
      compareResult.value = null;
      try {
        compareResult.value = await api.compareLibraryDocs([...store.selectedDocIds], query.value.trim());
        notify("横向最严苛对比已完成");
      } catch (err) {
        notify(err.message || "横向对比失败", "err");
      } finally {
        comparing.value = false;
      }
    };

    const exportCompare = async () => {
      if (!canCompare.value) return;
      try {
        await api.exportLibraryCompareExcel([...store.selectedDocIds], query.value.trim());
        notify("横向对比 Excel 已导出");
      } catch (err) {
        notify(err.message || "导出失败", "err");
      }
    };

    const sendAsk = async () => {
      if (!question.value.trim() || asking.value) return;
      await refreshAiConfig();
      if (!store.activeAiConfig) {
        notify("请先在顶栏模型切换器或【全局设置】启用模型配置", "err");
        return;
      }
      const q = question.value.trim();
      asking.value = true;
      askAnswer.value = "";
      askSources.value = [];
      askAbort = new AbortController();
      try {
        await api.streamAskLibrary(
          q,
          askHistory.value.slice(-6),
          askAggregate.value,
          (evt) => {
            if (evt.type === "sources") askSources.value = evt.items || evt.sources || [];
            else if (evt.type === "chunk" || evt.type === "delta") askAnswer.value += evt.text || evt.delta || "";
            else if (evt.type === "done") {
              if (evt.text && !askAnswer.value) askAnswer.value = evt.text;
              askHistory.value.push({ role: "user", content: q }, { role: "assistant", content: askAnswer.value });
            } else if (evt.type === "error") {
              notify(evt.message || "穿透问答出错", "err");
            }
          },
          askAbort.signal
        );
      } catch (err) {
        if (err.name !== "AbortError") notify(err.message || "问答中断", "err");
      } finally {
        asking.value = false;
        askAbort = null;
      }
    };

    const stopAsk = () => {
      askAbort?.abort();
      asking.value = false;
    };

    return {
      store, query, comparing, compareResult, canCompare,
      question, askAggregate, asking, askHistory, askSources, askAnswer, renderedAnswer,
      toggleDoc, runCompare, exportCompare, sendAsk, stopAsk,
    };
  },
  template: `
    <div class="sl-fluid-grid w-full min-w-0 grid grid-cols-1 lg:grid-cols-2 gap-4">
      <!-- 横向最严苛对比 -->
      <div class="min-w-0 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
        <div>
          <h2 class="text-sm font-semibold">横向最严苛对比矩阵（2~4 份标准）</h2>
          <p class="text-xs text-slate-500 mt-0.5">勾选标准并输入测试项/关键词，自动汇总多标准限值与严苛度对照。</p>
        </div>
        <div class="flex flex-wrap gap-1.5 max-h-36 overflow-auto p-2 rounded-lg border border-slate-200 dark:border-slate-800 text-xs">
          <button v-for="d in store.documents" :key="d.id" @click="toggleDoc(d.id)"
            class="px-2 py-1 rounded border transition"
            :class="store.selectedDocIds.includes(d.id) ? 'bg-slate-900 text-white border-slate-900 dark:bg-emerald-600 dark:border-emerald-600' : 'border-slate-300 dark:border-slate-700'">
            {{ d.standard_code || d.source_filename }} {{ d.version_label }}
          </button>
          <span v-if="!store.documents.length" class="text-slate-400">标准库为空，请先在台账上传文件。</span>
        </div>
        <div class="flex gap-2 text-xs">
          <input v-model="query" @keyup.enter="runCompare" placeholder="对比关键词（如 跌落高度 / 拉力 / 警示语）" class="flex-1 min-w-0 h-8 px-3 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
          <button @click="runCompare" :disabled="!canCompare || comparing" class="h-8 px-3 rounded bg-slate-900 dark:bg-emerald-600 text-white disabled:opacity-40">{{ comparing ? '对比中...' : '对比' }}</button>
          <button @click="exportCompare" :disabled="!canCompare" class="h-8 px-3 rounded border border-slate-300 dark:border-slate-700 disabled:opacity-40">导出</button>
        </div>
        <div v-if="compareResult" class="space-y-2 text-xs max-h-96 overflow-auto">
          <div v-if="compareResult.strictest_summary" class="p-2.5 rounded-lg bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900">
            <b>最严苛结论：</b>{{ compareResult.strictest_summary }}
          </div>
          <div v-for="(col, idx) in (compareResult.columns || compareResult.results || [])" :key="idx" class="p-2.5 rounded-lg border border-slate-200 dark:border-slate-800 space-y-1">
            <div class="font-semibold">{{ col.standard_code }} {{ col.version_label }} <span class="text-slate-400">({{ (col.hits || col.clauses || []).length }} 命中)</span></div>
            <div v-for="(h, hi) in (col.hits || col.clauses || []).slice(0, 4)" :key="hi" class="text-slate-600 dark:text-slate-300 pl-2 border-l-2 border-emerald-400">
              <span class="font-mono">{{ h.clause_no }}</span>：{{ h.snippet || h.content }}
            </div>
          </div>
        </div>
      </div>

      <!-- 跨标准穿透问答 -->
      <div class="min-w-0 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 flex flex-col gap-3">
        <div class="flex items-start justify-between gap-2">
          <div>
            <h2 class="text-sm font-semibold">跨标准穿透问答（RAG + AI）</h2>
            <p class="text-xs text-slate-500 mt-0.5">穿透全部已入库标准与条款，引用页码与标准号回答。</p>
          </div>
          <label class="flex items-center gap-1 text-xs shrink-0"><input type="checkbox" v-model="askAggregate" />聚合卡片</label>
        </div>
        <div class="flex gap-2 text-xs">
          <input v-model="question" @keyup.enter="sendAsk" placeholder="例如：婴儿推车在欧标与美标下的静态强度要求差异？" class="flex-1 min-w-0 h-8 px-3 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
          <button v-if="!asking" @click="sendAsk" class="h-8 px-3 rounded bg-slate-900 dark:bg-emerald-600 text-white">提问</button>
          <button v-else @click="stopAsk" class="h-8 px-3 rounded border border-rose-400 text-rose-600">停止</button>
        </div>
        <div v-if="askSources.length" class="flex flex-wrap gap-1 text-[11px]">
          <span v-for="(s, idx) in askSources.slice(0, 8)" :key="idx" class="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800">
            {{ s.standard_code }} {{ s.clause_no }} P.{{ s.page_start || '?' }}
          </span>
        </div>
        <div class="flex-1 min-h-[220px] max-h-96 overflow-auto rounded-lg border border-slate-200 dark:border-slate-800 p-3 text-xs leading-relaxed prose dark:prose-invert max-w-none">
          <div v-if="askAnswer" v-html="renderedAnswer"></div>
          <div v-else class="text-slate-400 text-center py-10">输入问题后，AI 将检索标准库并流式输出带引用的专业解读。</div>
        </div>
      </div>
    </div>
  `,
};
