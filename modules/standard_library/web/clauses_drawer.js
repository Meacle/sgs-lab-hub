import * as api from "/modules/standard_library/web/api.js";
import { notify } from "/modules/standard_library/web/store.js";
import { unitHighlightHtml } from "/modules/standard_library/web/unit_converter.js";
import {
  buildCitationText,
  cancelCoreTask,
  copyTextSafe,
  createStickyNote,
  ensureReadingStyles,
  fetchCoreTask,
  fetchStickyNotes,
  noteTag,
  noteText,
  notesForClause,
  requestTranslate,
  requestTranslateBatch,
} from "/modules/standard_library/web/clause_extras.js";

const { ref, reactive, computed, watch, onMounted, onUnmounted } = window.Vue;

export default {
  name: "ClausesDrawer",
  props: {
    drawer: { type: Object, required: true },
  },
  emits: ["close"],
  setup(props, { emit }) {
    const bilingual = ref(false);
    const docNotes = ref([]);
    const transLoading = reactive({});
    const transErrors = reactive({});
    const cacheHits = reactive({});
    const copiedId = ref(null);
    const batch = reactive({ running: false, progress: 0, message: "", taskId: "", statusText: "" });
    const stickyOpen = reactive({});
    const stickySaving = reactive({});
    const stickyError = reactive({});
    const stickyDrafts = reactive({});
    const noteForm = reactive({ clause_id: null, equipment_code: "", fixture_tip: "", fail_points: "", audit_note: "" });
    let batchTimer = null;
    let batchStopped = true;
    let copyTimer = null;
    let alive = true;

    const docId = () => props.drawer.doc?.id || props.drawer.doc?.doc_id;

    const filteredClauses = computed(() => {
      const list = Array.isArray(props.drawer.clauses) ? props.drawer.clauses : [];
      const q = String(props.drawer.filter || "").trim().toLowerCase();
      if (!q) return list;
      return list.filter((c) =>
        `${c.clause_no} ${c.clause_title || ""} ${c.content || ""} ${c.translation_zh || ""}`.toLowerCase().includes(q)
      );
    });

    const visibleClauses = computed(() => filteredClauses.value.slice(0, 120));

    const loadDocNotes = async () => {
      try {
        docNotes.value = await fetchStickyNotes(docId());
      } catch {
        docNotes.value = [];
      }
    };

    const refreshClauses = async () => {
      const res = await api.fetchDocumentClauses(docId());
      props.drawer.clauses = res.items || res.clauses || [];
      await loadDocNotes();
    };

    const notesOf = (c) => notesForClause(c, docNotes.value);

    const closeDrawer = () => {
      stopBatchPoll();
      emit("close");
    };

    const translateOne = async (c) => {
      if (!c?.id || transLoading[c.id]) return;
      transLoading[c.id] = true;
      transErrors[c.id] = "";
      cacheHits[c.id] = false;
      try {
        const res = await requestTranslate(c.id);
        if (!alive) return;
        c.translation_zh = res.translation_zh || "";
        if (res.cached) cacheHits[c.id] = true;
        bilingual.value = true;
      } catch (err) {
        if (alive) transErrors[c.id] = err?.message || "翻译失败，请检查全局设置中的模型配置后重试";
      } finally {
        if (alive) transLoading[c.id] = false;
      }
    };

    function stopBatchPoll() {
      batchStopped = true;
      if (batchTimer) clearTimeout(batchTimer);
      batchTimer = null;
      batch.running = false;
    }

    const pollBatch = (taskId) => {
      batchStopped = false;
      const tick = async () => {
        if (batchStopped || !alive) return;
        try {
          const data = await fetchCoreTask(taskId);
          if (batchStopped || !alive) return;
          const task = data.task || data;
          batch.progress = Math.max(0, Math.min(100, Number(task.progress) || 0));
          batch.message = task.message || batch.message;
          if (task.status === "done") {
            stopBatchPoll();
            const tr = task.result?.translations || {};
            (props.drawer.clauses || []).forEach((c) => {
              if (tr[c.id] !== undefined) c.translation_zh = tr[c.id];
            });
            bilingual.value = true;
            batch.statusText = `批量翻译完成（${Object.keys(tr).length} 条）`;
            return;
          }
          if (["failed", "timeout", "cancelled"].includes(task.status)) {
            stopBatchPoll();
            batch.statusText = task.status === "cancelled"
              ? "已取消批量翻译"
              : `批量翻译中断：${task.error || task.message || "任务失败"}`;
            return;
          }
          batchTimer = setTimeout(tick, 800);
        } catch (err) {
          if (batchStopped || !alive) return;
          stopBatchPoll();
          batch.statusText = err?.message || "批量翻译进度查询失败";
        }
      };
      batchTimer = setTimeout(tick, 400);
    };

    const runBatchTranslate = async () => {
      if (batch.running) return;
      const vis = visibleClauses.value.filter((c) => c.id);
      const pending = vis.filter((c) => !(c.translation_zh && String(c.translation_zh).trim()));
      const ids = (pending.length ? pending : vis).map((c) => c.id);
      if (!ids.length) {
        batch.statusText = "当前筛选列表暂无可翻译条款";
        return;
      }
      batch.running = true;
      batch.progress = 0;
      batch.message = "正在提交批量翻译任务…";
      batch.statusText = "";
      try {
        const res = await requestTranslateBatch(ids);
        if (!alive) return;
        if (!res.task_id) {
          batch.running = false;
          batch.statusText = "批量翻译任务未返回 task_id";
          return;
        }
        batch.taskId = res.task_id;
        pollBatch(res.task_id);
      } catch (err) {
        if (!alive) return;
        batch.running = false;
        batch.statusText = err?.message || "批量翻译启动失败（请检查模型配置）";
      }
    };

    const cancelBatch = async () => {
      const tid = batch.taskId;
      stopBatchPoll();
      batch.statusText = "已取消批量翻译";
      if (tid) {
        try {
          await cancelCoreTask(tid);
        } catch {
          // 取消接口失败已停止本地轮询，静默处理
        }
      }
    };

    const copyCitation = async (c) => {
      const text = buildCitationText(props.drawer.doc, c, bilingual.value);
      const ok = await copyTextSafe(text);
      if (!alive) return;
      if (ok) {
        copiedId.value = c.id;
        if (copyTimer) clearTimeout(copyTimer);
        copyTimer = setTimeout(() => { copiedId.value = null; }, 2000);
      } else {
        notify("复制失败：浏览器剪贴板权限被拒绝，请手动复制", "err");
      }
    };

    const draftFor = (c) => {
      if (!stickyDrafts[c.id]) stickyDrafts[c.id] = { tag: "", content: "" };
      return stickyDrafts[c.id];
    };

    const saveSticky = async (c) => {
      const d = draftFor(c);
      stickyError[c.id] = "";
      if (!String(d.content || "").trim()) {
        stickyError[c.id] = "请填写便利贴内容";
        return;
      }
      stickySaving[c.id] = true;
      const payload = {
        doc_id: docId(),
        clause_id: c.id,
        clause_no: c.clause_no,
        tag: String(d.tag || "").trim(),
        content: String(d.content || "").trim(),
      };
      try {
        const saved = await createStickyNote(payload);
        if (!alive) return;
        const item = { ...payload, ...(saved || {}) };
        docNotes.value = docNotes.value.concat([item]);
        d.tag = "";
        d.content = "";
        stickyOpen[c.id] = false;
      } catch (err) {
        if (alive) stickyError[c.id] = err?.message || "便利贴保存失败";
      } finally {
        if (alive) stickySaving[c.id] = false;
      }
    };

    const startNote = (c) => {
      const existing = c.lab_note || c.note || {};
      Object.assign(noteForm, {
        clause_id: c.id,
        equipment_code: existing.equipment_code || "",
        fixture_tip: existing.fixture_tip || "",
        fail_points: existing.fail_points || "",
        audit_note: existing.audit_note || "",
      });
    };

    const submitNote = async () => {
      if (!docId() || !noteForm.clause_id) return;
      try {
        await api.saveClauseNote(docId(), { ...noteForm });
        notify("实验室批注已保存");
        noteForm.clause_id = null;
        await refreshClauses();
      } catch (err) {
        notify(err.message || "保存批注失败", "err");
      }
    };

    const removeNote = async (clauseId) => {
      try {
        await api.deleteClauseNote(docId(), clauseId);
        notify("批注已删除");
        await refreshClauses();
      } catch (err) {
        notify(err.message || "删除批注失败", "err");
      }
    };

    watch(() => props.drawer.open, (open) => {
      if (open) {
        ensureReadingStyles();
        loadDocNotes();
      } else {
        stopBatchPoll();
      }
    });

    onMounted(() => { ensureReadingStyles(); });
    onUnmounted(() => {
      alive = false;
      stopBatchPoll();
      if (copyTimer) clearTimeout(copyTimer);
    });

    return {
      bilingual, filteredClauses, visibleClauses, transLoading, transErrors, cacheHits,
      copiedId, batch, stickyOpen, stickySaving, stickyError, noteForm,
      unitHighlightHtml, noteTag, noteText, notesOf, draftFor,
      translateOne, runBatchTranslate, cancelBatch, copyCitation,
      saveSticky, startNote, submitNote, removeNote, closeDrawer,
    };
  },
  template: `
    <div v-if="drawer.open" class="sl-drawer-overlay mod-library" @click.self="closeDrawer">
      <div class="sl-drawer-panel dark:!bg-slate-900 dark:!text-slate-100">
        <div class="px-4 py-3 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2">
          <div class="font-medium text-sm truncate">{{ drawer.doc?.standard_code }} · 条款阅读与避坑批注</div>
          <button @click="closeDrawer" class="px-2.5 py-1 rounded bg-slate-900 text-white text-xs">关闭</button>
        </div>

        <div class="p-3 border-b border-slate-200 dark:border-slate-800 space-y-2.5 text-xs">
          <input v-model="drawer.filter" placeholder="筛选条款号/标题/内容..." class="w-full h-8 px-3 rounded border border-slate-300 dark:border-slate-700 bg-transparent text-xs" />
          <div class="flex flex-wrap items-center gap-2">
            <div class="inline-flex rounded-lg border border-slate-300 dark:border-slate-700 overflow-hidden">
              <button type="button" @click="bilingual = false" class="px-3 py-1" :class="!bilingual ? 'sl-toggle-on' : ''">仅原文</button>
              <button type="button" @click="bilingual = true" class="px-3 py-1" :class="bilingual ? 'sl-toggle-on' : ''">双语对照</button>
            </div>
            <button type="button" data-testid="batch-translate-btn" @click="runBatchTranslate" :disabled="batch.running" class="sl-mini-btn sl-primary">批量翻译当前页</button>
            <span class="text-slate-400">当前显示 {{ visibleClauses.length }} / {{ filteredClauses.length }} 条</span>
          </div>

          <div v-if="batch.running || batch.statusText" class="p-2.5 rounded-lg bg-sky-50 dark:bg-sky-950/30 border border-sky-200 dark:border-sky-800 space-y-1.5">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="font-medium text-sky-800 dark:text-sky-200">
                {{ batch.running ? ('批量翻译中 ' + batch.progress + '%') : (batch.statusText || '批量翻译状态') }}
              </span>
              <button v-if="batch.running" type="button" @click="cancelBatch" class="sl-mini-btn">取消翻译</button>
            </div>
            <div v-if="batch.running" class="sl-progress-track"><div class="sl-progress-fill" :style="{ width: batch.progress + '%' }"></div></div>
            <div v-if="batch.message && batch.running" class="text-slate-600 dark:text-slate-300">{{ batch.message }}</div>
            <div v-else-if="batch.statusText" class="text-slate-600 dark:text-slate-300">{{ batch.statusText }}</div>
          </div>
        </div>

        <div class="flex-1 overflow-auto p-4 space-y-3 text-xs">
          <div v-if="!visibleClauses.length" class="text-center text-slate-400 py-8">暂无匹配条款</div>
          <div v-for="c in visibleClauses" :key="c.id" class="sl-clause-card dark:!bg-slate-900 dark:!border-slate-800">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="font-semibold">
                {{ c.clause_no }} <span v-html="unitHighlightHtml(c.clause_title || '')"></span>
                <span class="font-normal text-slate-400">P.{{ c.page_start || '?' }}<template v-if="c.page_end && c.page_end !== c.page_start">-{{ c.page_end }}</template></span>
              </div>
              <div class="flex flex-wrap items-center gap-1.5">
                <button type="button" data-testid="translate-clause-btn" title="AI 翻译为中文（首次后永久缓存）" @click="translateOne(c)" :disabled="!!transLoading[c.id]" class="sl-mini-btn sl-primary">译</button>
                <span v-if="transLoading[c.id]" class="text-sky-600 text-[11px]">翻译中…</span>
                <button type="button" data-testid="copy-citation-btn" @click="copyCitation(c)" class="sl-mini-btn">{{ copiedId === c.id ? '已复制' : '📋 带出处复制' }}</button>
                <button type="button" @click="stickyOpen[c.id] = !stickyOpen[c.id]" class="sl-mini-btn">+ 便利贴</button>
                <button type="button" @click="startNote(c)" class="sl-mini-btn">{{ c.lab_note ? '改批注' : '+ 批注' }}</button>
              </div>
            </div>

            <div class="text-slate-700 dark:text-slate-300 whitespace-pre-wrap leading-relaxed" v-html="unitHighlightHtml(c.content || '')"></div>

            <div v-if="bilingual" class="sl-trans-box" :class="c.translation_zh ? '' : 'sl-trans-empty'">
              <div v-if="c.translation_zh">{{ c.translation_zh }}</div>
              <div v-else>点击右侧『译』按钮获取中文翻译</div>
            </div>
            <div v-if="transErrors[c.id]" class="text-rose-600 dark:text-rose-400 whitespace-pre-wrap">{{ transErrors[c.id] }}</div>
            <div v-if="cacheHits[c.id]" class="text-emerald-600 dark:text-emerald-400 text-[11px]">已加载本地缓存译文</div>

            <div v-for="(n, ni) in notesOf(c)" :key="n.id || ni" class="sl-sticky-card" data-testid="sticky-note-card">
              <div class="sl-sticky-tag flex items-center justify-between"><span>🏷 {{ noteTag(n) }}</span><button v-if="!ni" type="button" @click="removeNote(c.id)" class="text-rose-500 font-normal">删除</button></div>
              <div class="sl-sticky-body">{{ noteText(n) }}</div>
            </div>

            <div v-if="stickyOpen[c.id]" class="p-2.5 rounded-lg bg-amber-50 dark:bg-amber-950/20 border border-amber-200 dark:border-amber-800 space-y-2">
              <input v-model="draftFor(c).tag" placeholder="关键词标签（如 夹具 / 标签字高 / 测试判定）" class="w-full h-8 px-2 rounded border border-amber-300 bg-white dark:bg-slate-900 text-xs" />
              <textarea v-model="draftFor(c).content" rows="2" placeholder="记录前人踩坑经验、判定雷区或避坑提示…" class="w-full p-2 rounded border border-amber-300 bg-white dark:bg-slate-900 text-xs"></textarea>
              <div v-if="stickyError[c.id]" class="text-rose-600 text-xs">{{ stickyError[c.id] }}</div>
              <div class="flex justify-end gap-1.5">
                <button type="button" @click="stickyOpen[c.id] = false" class="sl-mini-btn">取消</button>
                <button type="button" @click="saveSticky(c)" :disabled="!!stickySaving[c.id]" class="sl-mini-btn sl-emerald">{{ stickySaving[c.id] ? '保存中…' : '保存便利贴' }}</button>
              </div>
            </div>

            <div v-if="c.lab_note && !notesOf(c).length" class="p-2 rounded bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900 space-y-0.5">
              <div class="flex justify-between font-medium text-amber-800 dark:text-amber-300"><span>实验室批注</span><button type="button" @click="removeNote(c.id)" class="text-rose-500">删除</button></div>
              <div v-if="c.lab_note.equipment_code">设备：{{ c.lab_note.equipment_code }}</div>
              <div v-if="c.lab_note.fixture_tip">夹具：{{ c.lab_note.fixture_tip }}</div>
              <div v-if="c.lab_note.fail_points">易错点：{{ c.lab_note.fail_points }}</div>
              <div v-if="c.lab_note.audit_note">审核备注：{{ c.lab_note.audit_note }}</div>
            </div>

            <div v-if="noteForm.clause_id === c.id" class="p-2.5 rounded bg-slate-50 dark:bg-slate-800 space-y-1.5">
              <div class="grid grid-cols-2 gap-1.5">
                <input v-model="noteForm.equipment_code" placeholder="设备编号" class="h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900" />
                <input v-model="noteForm.fixture_tip" placeholder="夹具/工装提示" class="h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900" />
              </div>
              <input v-model="noteForm.fail_points" placeholder="高频失败/易错点" class="w-full h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900" />
              <input v-model="noteForm.audit_note" placeholder="审核备注" class="w-full h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900" />
              <div class="flex gap-1.5 justify-end">
                <button type="button" @click="noteForm.clause_id = null" class="sl-mini-btn">取消</button>
                <button type="button" @click="submitNote" class="sl-mini-btn sl-emerald">保存批注</button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `,
};
