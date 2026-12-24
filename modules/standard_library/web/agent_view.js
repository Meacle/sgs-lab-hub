import { store, notify } from "/modules/standard_library/web/store.js";
import { attachUnitTooltips } from "/modules/standard_library/web/unit_converter.js";
import {
  cancelTask, clearSession, createSession, deleteSession, ensureVaultFile,
  exportArtifact, getTask, listMessages, listSessions, saveStickyNote, sendChat,
} from "/modules/standard_library/web/agent_api.js";
import {
  msgArtifacts, msgCitations, msgKey, msgMissing, msgNotes,
  normalizeMessage, plainSummary, renderMarkdown,
} from "/modules/standard_library/web/agent_render.js";
const { ref, reactive, computed, onMounted, onBeforeUnmount, nextTick } = window.Vue;
const MODE_META = {
  hop: { placeholder: "输入测试项目或工况，如：车架垂直疲劳的力值、循环次数与夹具要求", template: "请穿透查询「车架垂直疲劳」相关测试速查参数：试验力值/载荷、循环次数、频率、夹具与判定依据。" },
  compare: { placeholder: "输入测试名称，生成一测多标打印级参数对照表", template: "请为「车架垂直疲劳」生成一测多标打印级快查表，列出不同标准的力值、次数、加载方式差异。" },
  explain: { placeholder: "粘贴条款或术语，给出防瞎判白话解读与边界条件", template: "请用白话解读「车架垂直疲劳」相关条款：适用边界、容易误判的点、夹具与垫片要求。" },
  general: { placeholder: "自由提问标准问题；可指定检索范围，Shift+Enter 换行", template: "" },
};
function safeAttachTips(el) {
  try { return attachUnitTooltips(el); } catch { return null; }
}

export default {
  name: "StandardAgent",
  props: { ctx: { type: Object, required: true } },
  directives: {
    unitTips: {
      mounted(el, binding) { el._slUnitCleanup = safeAttachTips(el); },
      updated(el, binding) {
        if (binding.value !== binding.oldValue) {
          if (typeof el._slUnitCleanup === "function") { try { el._slUnitCleanup(); } catch {} }
          el._slUnitCleanup = safeAttachTips(el);
        }
      },
      unmounted(el) {
        if (typeof el._slUnitCleanup === "function") { try { el._slUnitCleanup(); } catch {} }
      },
    },
  },
  setup(props) {
    const sessions = ref([]), sessionsLoading = ref(false), currentSessionId = ref(""), messages = ref([]), loadingMessages = ref(false);
    const currentMode = ref("general"), selectedDocIds = ref([]), inputText = ref(""), sending = ref(false), scrollEl = ref(null);
    const progress = reactive({ visible: false, taskId: "", percent: 0, message: "", startedAt: 0, elapsedSec: 0 });
    const exportErrors = reactive({});
    const exportingKey = ref("");
    const noteOpenKey = ref("");
    const noteSaving = ref(false);
    const noteDraft = reactive({ doc_id: "", clause_no: "", tag: "", content: "", error: "" });
    let activeRunId = 0;
    let pollTimer = null;
    let elapsedTimer = null;
    const elapsedText = computed(() => { const s = progress.elapsedSec; return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; });
    const modePlaceholder = computed(() => MODE_META[currentMode.value]?.placeholder || MODE_META.general.placeholder);
    const clearRunTimers = () => {
      if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
      if (elapsedTimer) { clearInterval(elapsedTimer); elapsedTimer = null; }
    };
    const stopRunUi = () => { clearRunTimers(); progress.visible = false; sending.value = false; };
    const scrollBottom = async () => {
      try { await nextTick(); if (scrollEl.value) scrollEl.value.scrollTop = scrollEl.value.scrollHeight; } catch {}
    };
    const sameSession = (a, b) => String(a || "") === String(b || "");
    const shortTime = (v) => (v ? String(v).replace("T", " ").slice(5, 16) : "");
    const loadSessions = async () => {
      sessionsLoading.value = true;
      try { const res = await listSessions(); sessions.value = Array.isArray(res.items) ? res.items : []; }
      catch { sessions.value = []; }
      finally { sessionsLoading.value = false; }
    };
    const selectSession = async (s) => {
      if (!s || !s.id) return;
      currentSessionId.value = s.id;
      messages.value = [];
      noteOpenKey.value = "";
      loadingMessages.value = true;
      try {
        const res = await listMessages(s.id);
        if (sameSession(currentSessionId.value, s.id)) {
          messages.value = (res.items || []).map((m) => normalizeMessage(m, s.id));
        }
        await scrollBottom();
      } catch (err) { notify(err.message || "加载会话消息失败", "err"); }
      finally { loadingMessages.value = false; }
    };
    const createNewSession = async () => {
      try {
        const res = await createSession({ title: "新会话", mode: currentMode.value });
        const s = res.session || {};
        currentSessionId.value = s.id || "";
        messages.value = [];
        noteOpenKey.value = "";
        await loadSessions();
        notify("已新建会话");
      } catch (err) {
        currentSessionId.value = "";
        messages.value = [];
        notify(err.message || "新建会话失败，可直接输入问题自动创建", "err");
      }
    };
    const removeSession = async (s) => {
      try {
        await deleteSession(s.id);
        if (sameSession(currentSessionId.value, s.id)) { currentSessionId.value = ""; messages.value = []; }
        await loadSessions();
        notify("会话已删除");
      } catch (err) { notify(err.message || "删除会话失败", "err"); }
    };
    const clearCurrentSession = async () => {
      if (!currentSessionId.value) { messages.value = []; return; }
      try {
        await clearSession(currentSessionId.value);
        messages.value = [];
        notify("当前会话消息已清空");
      } catch (err) { notify(err.message || "清空失败", "err"); }
    };
    const pushAssistantError = (content, sessionId = currentSessionId.value, settingsLabel = "去全局设置检查模型") => {
      messages.value.push(normalizeMessage({ role: "assistant", content, isError: true, showSettings: true, settingsLabel }, sessionId));
      scrollBottom();
    };
    const finishWithTaskError = (task, taskSessionId) => {
      const status = task.status;
      const reason = task.error || (status === "timeout" ? "任务执行超时" : status === "cancelled" ? "任务已取消" : "模型生成失败");
      if (status === "cancelled") notify("后台任务已取消");
      else pushAssistantError(`本次回答未完成（${status || "failed"}）：${reason}。请检查模型配置或稍后重试。`, taskSessionId);
      stopRunUi();
      loadSessions();
    };
    const pollTick = async (runId) => {
      if (runId !== activeRunId) return;
      let failures = 0;
      const loop = async () => {
        if (runId !== activeRunId) return;
        try {
          const res = await getTask(progress.taskId);
          failures = 0;
          const task = res.task || {};
          progress.percent = Math.max(0, Math.min(100, Math.round(Number(task.progress ?? progress.percent) || 0)));
          progress.message = task.message || (task.status === "running" ? "AI 正在检索与生成解读…" : "任务排队中…");
          if (task.status === "done") {
            stopRunUi();
            const taskSid = task.session_id || task.result?.session_id || currentSessionId.value;
            const rawMsg = task.result?.message || (task.result?.content ? task.result : null);
            const sid = rawMsg?.session_id || taskSid;
            if (rawMsg && sameSession(currentSessionId.value, taskSessionId)) {
              messages.value.push(normalizeMessage(rawMsg, sid));
              scrollBottom();
            } else if (rawMsg) notify("回答已生成并保存到原会话");
            loadSessions();
            return;
          }
          if (["failed", "timeout", "cancelled"].includes(task.status)) {
            finishWithTaskError(task, taskSessionId);
            return;
          }
        } catch (err) {
          failures += 1;
          if (failures >= 3) {
            pushAssistantError(`任务进度查询连续失败：${err.message || "网络异常"}。任务可能仍在后台执行，请稍后查看会话记录。`);
            stopRunUi();
            return;
          }
        }
        pollTimer = setTimeout(() => { loop().catch(() => {}); }, 800);
      };
      await loop();
    };
    let taskSessionId = "";
    const sendMessage = async () => {
      const text = inputText.value.trim();
      if (!text || sending.value) return;
      const originSession = currentSessionId.value;
      taskSessionId = originSession;
      const runId = ++activeRunId;
      clearRunTimers();
      const localUser = normalizeMessage({ role: "user", content: text, mode: currentMode.value }, taskSessionId);
      messages.value.push(localUser);
      inputText.value = "";
      sending.value = true;
      Object.assign(progress, { visible: true, taskId: "", percent: 1, message: "正在提交问题并启动标准检索…", startedAt: Date.now(), elapsedSec: 0 });
      elapsedTimer = setInterval(() => { progress.elapsedSec = Math.floor((Date.now() - progress.startedAt) / 1000); }, 1000);
      scrollBottom();
      try {
        const body = { message: text, mode: currentMode.value };
        if (taskSessionId) body.session_id = taskSessionId;
        if (selectedDocIds.value.length) body.doc_ids = [...selectedDocIds.value];
        const res = await sendChat(body);
        if (runId !== activeRunId) return;
        taskSessionId = res.session_id || taskSessionId;
        if (res.session_id && sameSession(currentSessionId.value, originSession)) currentSessionId.value = res.session_id;
        localUser.session_id = taskSessionId;
        if (!res.task_id) throw new Error("后端未返回任务编号");
        progress.taskId = res.task_id;
        progress.message = "任务已启动，准备检索标准…";
        loadSessions();
        pollTimer = setTimeout(() => { pollTick(runId).catch(() => {}); }, 400);
      } catch (err) {
        if (runId !== activeRunId) return;
        stopRunUi();
        pushAssistantError(`暂时无法发起回答：${err.message || "请求失败"}。若是未配置模型或模型不可用，请点击下方按钮前往全局设置。`, currentSessionId.value, "去全局设置");
      }
    };
    const cancelGeneration = async () => {
      const taskId = progress.taskId;
      activeRunId += 1;
      stopRunUi();
      if (taskId) { try { await cancelTask(taskId); } catch {} }
      notify("已取消本次生成");
    };
    const onInputKeydown = (e) => {
      if (e.key !== "Enter" || e.shiftKey || e.isComposing || e.keyCode === 229) return;
      e.preventDefault();
      sendMessage();
    };
    const setInputValue = (val) => { inputText.value = String(val ?? ""); };
    const selectMode = (mode) => {
      const prevTpl = MODE_META[currentMode.value]?.template || "";
      const nextMode = mode !== "general" && currentMode.value === mode ? "general" : mode;
      currentMode.value = nextMode;
      if (!inputText.value.trim() || inputText.value === prevTpl) setInputValue(MODE_META[nextMode]?.template || "");
    };
    const goSettings = () => {
      try { Promise.resolve(props.ctx.switchTab?.("settings")).catch(() => {}); } catch {}
    };
    const openCitation = async (cit) => {
      try {
        let fileId = cit.file_id;
        if (!fileId && cit.doc_id) {
          try {
            const res = await ensureVaultFile(cit.doc_id);
            fileId = res.file_id || res.file?.file_id || res.data?.file_id;
          } catch {}
        }
        if (!fileId) { notify("该文件暂不支持抽屉预览", "err"); return; }
        await props.ctx.openPdfDrawer({ fileId, pageNo: cit.page_no || 1, title: cit.label || "原标准页" });
      } catch { notify("该文件暂不支持抽屉预览", "err"); }
    };
    const artifactKind = (item) => (item.kind || String(item.filename || "").split(".").pop() || "xlsx").toLowerCase().includes("doc") ? "docx" : "xlsx";
    const downloadUrl = (item) => {
      if (item.download_url && String(item.download_url).startsWith("/")) return item.download_url;
      return item.file_id ? `/api/core/files/${encodeURIComponent(item.file_id)}/download` : "#";
    };
    const exportFile = async (msg, format) => {
      const key = `${msgKey(msg)}:${format}`;
      if (exportingKey.value) return;
      exportingKey.value = key;
      delete exportErrors[msgKey(msg)];
      try {
        const body = { format, message_id: msg.id || undefined, session_id: msg.session_id || currentSessionId.value || undefined };
        const spec = msg.export_spec || msg.spec;
        if (spec && typeof spec === "object") body.spec = spec;
        const res = await exportArtifact(body);
        const artifact = res.artifact ? { ...res.artifact } : {
          file_id: res.file_id, filename: res.filename, download_url: res.download_url,
          kind: res.kind || format, row_count: res.row_count,
        };
        artifact.kind = artifact.kind || format;
        artifact.filename = artifact.filename || (format === "docx" ? "标准解读.docx" : "标准快查表.xlsx");
        if (!artifact.download_url && artifact.file_id) artifact.download_url = `/api/core/files/${artifact.file_id}/download`;
        msgArtifacts(msg).push(artifact);
        notify("导出文件已生成");
      } catch (err) {
        exportErrors[msgKey(msg)] = err.message || "服务暂时不可用，请稍后重试";
      } finally { exportingKey.value = ""; }
    };
    const openNoteForm = (msg) => {
      const key = msgKey(msg);
      if (noteOpenKey.value === key) { noteOpenKey.value = ""; return; }
      const citDoc = msgCitations(msg)[0]?.doc_id || "";
      const firstDoc = store.documents[0];
      Object.assign(noteDraft, {
        doc_id: citDoc || (firstDoc ? (firstDoc.doc_id || String(firstDoc.id)) : ""),
        clause_no: msgCitations(msg)[0]?.clause_no || "",
        tag: "",
        content: plainSummary(msg.content),
        error: "",
      });
      noteOpenKey.value = key;
    };
    const submitNote = async (msg) => {
      if (noteSaving.value) return;
      noteDraft.error = "";
      if (!noteDraft.doc_id) { noteDraft.error = "请选择关联标准"; return; }
      if (!noteDraft.content.trim()) { noteDraft.error = "请填写避坑内容"; return; }
      noteSaving.value = true;
      try {
        const res = await saveStickyNote({
          doc_id: noteDraft.doc_id, clause_no: noteDraft.clause_no.trim(),
          tag: noteDraft.tag.trim(), content: noteDraft.content.trim(),
        });
        const saved = res.note || {};
        if (!Array.isArray(msg.sticky_notes)) msg.sticky_notes = [];
        msg.sticky_notes.push({ ...saved, text: saved.text || saved.content || noteDraft.content, tag: saved.tag || noteDraft.tag, clause_no: saved.clause_no || noteDraft.clause_no });
        noteOpenKey.value = "";
        notify("已存入老师傅避坑便利贴");
      } catch (err) { noteDraft.error = err.message || "保存失败，请稍后重试"; }
      finally { noteSaving.value = false; }
    };
    onMounted(loadSessions);
    onBeforeUnmount(() => { activeRunId += 1; stopRunUi(); });
    return {
      store, sessions, sessionsLoading, currentSessionId, messages, loadingMessages,
      currentMode, selectedDocIds, inputText, sending, scrollEl, progress, elapsedText,
      modePlaceholder, exportErrors, exportingKey, noteOpenKey, noteDraft, noteSaving,
      renderMarkdown, msgKey, msgCitations, msgNotes, msgMissing, msgArtifacts,
      artifactKind, downloadUrl, shortTime, selectMode, setInputValue, createNewSession,
      selectSession, removeSession, clearCurrentSession, sendMessage, onInputKeydown,
      cancelGeneration, openCitation, goSettings, exportFile, openNoteForm, submitNote,
    };
  },
  template: `
    <div class="sl-agent-root w-full min-w-0 space-y-4">
      <div class="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        <aside class="col-span-12 xl:col-span-3 sl-agent-panel p-3 space-y-3">
          <div class="flex items-center justify-between gap-2">
            <div class="font-semibold text-sm text-slate-800">会话列表</div>
            <button type="button" @click="createNewSession" class="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium" data-testid="agent-new-session">＋ 新建会话</button>
          </div>
          <div class="text-xs text-slate-400" v-if="sessionsLoading">正在加载历史会话…</div>
          <div v-if="!sessions.length && !sessionsLoading" class="text-xs text-slate-400 py-4 text-center border border-dashed border-slate-200 rounded-lg">暂无历史会话，直接提问即可自动保存</div>
          <div class="space-y-1.5 max-h-80 overflow-y-auto">
            <div v-for="s in sessions" :key="s.id" class="sl-agent-session-item flex items-center gap-1 px-2 py-2" :class="currentSessionId === s.id ? 'active' : ''">
              <button type="button" @click="selectSession(s)" class="flex-1 min-w-0 text-left">
                <div class="text-xs font-medium text-slate-700 truncate">{{ s.title || '未命名会话' }}</div>
                <div class="text-[11px] text-slate-400 mt-0.5">{{ shortTime(s.updated_at || s.created_at) }}</div>
              </button>
              <button type="button" @click="removeSession(s)" title="删除会话" class="px-1.5 py-0.5 text-xs text-slate-400 hover:text-rose-600 rounded" :data-session-id="s.id">✕</button>
            </div>
          </div>
          <button type="button" @click="clearCurrentSession" class="w-full px-3 py-1.5 rounded-lg border border-slate-200 text-xs text-slate-600 hover:bg-slate-50 hover:text-rose-600" data-testid="agent-clear-session">清空当前会话消息</button>
        </aside>

        <section class="col-span-12 xl:col-span-9 sl-agent-panel flex flex-col min-w-0 overflow-hidden">
          <div class="p-3.5 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
            <div>
              <div class="font-semibold text-sm text-slate-800">标准助手 · 参数速查与条款解读</div>
              <div class="text-[11px] text-slate-500 mt-0.5">穿透查数 · 多标对照 · 白话防瞎判，结论均可回溯原页</div>
            </div>
            <div class="flex items-start gap-2 text-xs">
              <span class="text-slate-500 pt-1.5">指定检索范围：</span>
              <div>
                <select v-model="selectedDocIds" multiple class="text-xs border border-slate-200 rounded-lg px-2 py-1 bg-white max-w-[260px] min-w-[180px] h-20">
                  <option v-for="d in store.documents" :key="d.id || d.doc_id" :value="d.doc_id || String(d.id)">{{ d.standard_code || d.doc_id || d.id }}{{ d.title ? ' · ' + d.title : '' }}</option>
                </select>
                <div class="text-[10px] text-slate-400 mt-0.5">默认全部库内标准；按住 Ctrl/Cmd 多选</div>
              </div>
            </div>
          </div>

          <div ref="scrollEl" class="sl-agent-messages flex-1 overflow-y-auto p-4 space-y-4">
            <div v-if="loadingMessages" class="text-center text-xs text-slate-400 py-10">正在加载历史消息…</div>
            <div v-else-if="!messages.length" class="max-w-2xl mx-auto text-center py-10 space-y-3">
              <div class="text-base font-semibold text-slate-700">标准问题，问有依据的答案</div>
              <div class="text-xs text-slate-500 leading-relaxed">点击下方模式胶囊会自动填入引导模板（不会直接发送），修改后按 Enter 发送。回答支持原页核对、单位悬停换算、打印级表格导出与避坑经验沉淀。</div>
            </div>

            <div v-for="msg in messages" :key="msgKey(msg)" :class="msg.role === 'user' ? 'flex justify-end' : 'flex justify-start w-full'">
              <div v-if="msg.role === 'user'" class="sl-agent-user whitespace-pre-wrap">{{ msg.content }}</div>
              <div v-else class="sl-agent-assistant space-y-3" :class="msg.isError ? 'error' : ''">
                <div v-if="msgMissing(msg).length" class="px-3 py-2 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-xs font-medium" data-testid="missing-standards-warning">
                  ⚠️ 本地库缺少被引用分册：{{ msgMissing(msg).join('、') }}（严禁凭记忆编造力值/次数）
                </div>
                <div class="sl-agent-md w-full min-w-0" v-unit-tips="msg.content" v-html="renderMarkdown(msg.content)"></div>
                <button v-if="msg.showSettings" type="button" @click="goSettings" class="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs">{{ msg.settingsLabel || '去全局设置检查模型' }}</button>

                <div v-if="msgCitations(msg).length" class="flex flex-wrap items-center gap-2 pt-1">
                  <span class="text-[11px] text-slate-400">出处核对：</span>
                  <button v-for="(cit, ci) in msgCitations(msg)" :key="ci" type="button" data-testid="citation-page-btn" :title="cit.label || '打开原页预览'" @click="openCitation(cit)" class="px-2.5 py-1 rounded-full border border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100 text-xs font-medium">📄 原页 P.{{ cit.page_no || 1 }}</button>
                </div>

                <div class="space-y-2">
                  <div v-for="(note, ni) in msgNotes(msg)" :key="note.note_id || ni" data-testid="agent-sticky-note" class="sl-agent-sticky px-3 py-2.5 text-xs">
                    <div class="flex flex-wrap items-center gap-2 mb-1">
                      <span v-if="note.tag" class="px-2 py-0.5 rounded bg-amber-200/80 text-amber-900 font-semibold">{{ note.tag }}</span>
                      <span v-if="note.clause_no" class="text-amber-700">条款 {{ note.clause_no }}</span>
                      <span v-if="note.standard_code" class="text-amber-700">{{ note.standard_code }}</span>
                    </div>
                    <div class="leading-relaxed whitespace-pre-wrap">{{ note.text || note.content }}</div>
                  </div>
                </div>

                <div v-if="msgArtifacts(msg).length" class="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                  <div v-for="(item, ai) in msgArtifacts(msg)" :key="item.file_id || ai" data-testid="artifact-card" class="flex items-center justify-between gap-3 p-3 rounded-xl border border-emerald-200 bg-emerald-50/60">
                    <div class="min-w-0">
                      <div class="flex items-center gap-2">
                        <span class="text-base">📊</span>
                        <span class="text-xs font-semibold text-slate-800 truncate" :title="item.filename">{{ item.filename }}</span>
                      </div>
                      <div class="text-[11px] text-slate-500 mt-1 flex flex-wrap items-center gap-2">
                        <span class="px-1.5 py-0.5 rounded bg-white border border-emerald-200 text-emerald-700 font-mono">.{{ artifactKind(item) }}</span>
                        <span v-if="item.row_count !== undefined && item.row_count !== null">共 {{ item.row_count }} 行数据</span>
                      </div>
                    </div>
                    <a :href="downloadUrl(item)" :download="item.filename" class="shrink-0 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium no-underline">下载 {{ artifactKind(item) === 'docx' ? 'Word' : 'Excel' }}</a>
                  </div>
                </div>
                <div v-if="exportErrors[msgKey(msg)]" class="text-xs text-rose-600">导出失败：{{ exportErrors[msgKey(msg)] }}</div>

                <div class="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100">
                  <button type="button" data-testid="gen-excel-btn" :disabled="!!exportingKey" @click="exportFile(msg, 'xlsx')" class="px-2.5 py-1.5 rounded-lg border border-emerald-200 text-emerald-700 bg-white hover:bg-emerald-50 text-xs disabled:opacity-50">{{ exportingKey === msgKey(msg) + ':xlsx' ? '生成中…' : '📥 生成打印级 Excel' }}</button>
                  <button type="button" data-testid="gen-word-btn" :disabled="!!exportingKey" @click="exportFile(msg, 'docx')" class="px-2.5 py-1.5 rounded-lg border border-sky-200 text-sky-700 bg-white hover:bg-sky-50 text-xs disabled:opacity-50">{{ exportingKey === msgKey(msg) + ':docx' ? '生成中…' : '📄 生成 Word 解读' }}</button>
                  <button type="button" data-testid="save-sticky-note-btn" @click="openNoteForm(msg)" class="px-2.5 py-1.5 rounded-lg border border-amber-200 text-amber-800 bg-amber-50/70 hover:bg-amber-100 text-xs">⭐ 存为老师傅避坑便利贴</button>
                </div>

                <div v-if="noteOpenKey === msgKey(msg)" class="mt-2 p-3 rounded-xl bg-amber-50/60 border border-amber-200 space-y-2 text-xs" data-testid="sticky-note-form">
                  <div class="grid grid-cols-1 md:grid-cols-2 gap-2">
                    <label class="block">关联标准
                      <select v-model="noteDraft.doc_id" class="mt-1 w-full rounded-lg border border-amber-200 bg-white px-2 py-1.5">
                        <option value="" disabled>请选择关联标准</option>
                        <option v-for="d in store.documents" :key="d.id || d.doc_id" :value="d.doc_id || String(d.id)">{{ d.standard_code || d.id }}</option>
                      </select>
                    </label>
                    <label class="block">条款号
                      <input v-model="noteDraft.clause_no" placeholder="如 6.2（可留空）" class="mt-1 w-full rounded-lg border border-amber-200 bg-white px-2 py-1.5" />
                    </label>
                  </div>
                  <label class="block">关键词标签
                    <input v-model="noteDraft.tag" placeholder="关键词标签（如：管状轮胎、夹具垫片）" class="mt-1 w-full rounded-lg border border-amber-200 bg-white px-2 py-1.5" />
                  </label>
                  <label class="block">避坑内容
                    <textarea v-model="noteDraft.content" rows="3" class="mt-1 w-full rounded-lg border border-amber-200 bg-white px-2 py-1.5"></textarea>
                  </label>
                  <div v-if="noteDraft.error" class="text-rose-600">{{ noteDraft.error }}</div>
                  <div class="flex justify-end gap-2">
                    <button type="button" @click="noteOpenKey = ''" class="px-3 py-1 rounded-lg border border-slate-200 bg-white text-slate-600">取消</button>
                    <button type="button" :disabled="noteSaving" @click="submitNote(msg)" class="px-3 py-1 rounded-lg bg-amber-500 text-white font-medium disabled:opacity-50">{{ noteSaving ? '保存中…' : '保存便利贴' }}</button>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div v-if="progress.visible" data-testid="agent-progress-bar" class="mx-4 mt-3 p-3.5 rounded-xl border border-emerald-200 bg-emerald-50/80 space-y-2">
            <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span class="font-semibold text-emerald-900">AI 正在思考与检索标准（{{ progress.percent }}%）</span>
              <div class="flex items-center gap-3">
                <span class="text-slate-600 font-mono">已用时 {{ elapsedText }}</span>
                <button type="button" @click="cancelGeneration" data-testid="agent-cancel-btn" class="px-2.5 py-1 rounded-lg bg-white border border-rose-200 text-rose-600 hover:bg-rose-50">停止生成 / 取消</button>
              </div>
            </div>
            <div class="sl-agent-progress-track"><div class="sl-agent-progress-fill" :style="{ width: (progress.percent || 0) + '%' }"></div></div>
            <div class="text-xs text-emerald-800">{{ progress.message || 'AI 正在处理…' }}</div>
          </div>

          <div class="p-4 border-t border-slate-200 bg-white space-y-3">
            <div class="flex flex-wrap items-center gap-2">
              <button type="button" @click="selectMode('hop')" class="rounded-full px-3 py-1.5 text-xs border font-medium transition" :class="currentMode === 'hop' ? 'bg-emerald-600 text-white border-emerald-600 shadow-sm' : 'bg-slate-50 text-slate-700 border-slate-200 hover:bg-emerald-50'">⚡ 嵌套穿透查数（测试速查卡）</button>
              <button type="button" @click="selectMode('compare')" class="rounded-full px-3 py-1.5 text-xs border font-medium transition" :class="currentMode === 'compare' ? 'bg-emerald-600 text-white border-emerald-600 shadow-sm' : 'bg-slate-50 text-slate-700 border-slate-200 hover:bg-emerald-50'">📊 一测多标打印级快查表</button>
              <button type="button" @click="selectMode('explain')" class="rounded-full px-3 py-1.5 text-xs border font-medium transition" :class="currentMode === 'explain' ? 'bg-emerald-600 text-white border-emerald-600 shadow-sm' : 'bg-slate-50 text-slate-700 border-slate-200 hover:bg-emerald-50'">🧠 术语/条款防瞎判白话解读</button>
              <button type="button" @click="selectMode('general')" class="rounded-full px-3 py-1.5 text-xs border transition" :class="currentMode === 'general' ? 'bg-slate-900 text-white border-slate-900' : 'bg-white text-slate-500 border-slate-200'">自由问答</button>
            </div>
            <div class="flex items-end gap-2">
              <textarea v-model="inputText" rows="3" :placeholder="modePlaceholder" @keydown="onInputKeydown" class="flex-1 min-w-0 rounded-xl border border-slate-300 focus:border-emerald-500 focus:ring-2 focus:ring-emerald-100 px-3 py-2 text-sm resize-y outline-none"></textarea>
              <button type="button" @click="sendMessage" :disabled="sending || !inputText.trim()" class="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-sm font-semibold shrink-0">发送</button>
            </div>
            <div class="text-[11px] text-slate-400">Enter 发送，Shift+Enter 换行；当前模式：{{ currentMode === 'hop' ? '嵌套穿透查数' : currentMode === 'compare' ? '一测多标快查表' : currentMode === 'explain' ? '白话解读' : '自由问答' }}</div>
          </div>
        </section>
      </div>
    </div>
  `,
};
