import * as api from "/modules/compliance_audit/web/api.js";
import { notify, refreshStandards, store } from "/modules/compliance_audit/web/store.js";
import ExtractModal from "/modules/compliance_audit/web/extract_modal.js";
import { TaskProgressBar, useTaskProgress } from "/modules/compliance_audit/web/task_progress.js";

const { ref, reactive, computed, onMounted, watch } = window.Vue;

export default {
  name: "ComplianceStandardsView",
  components: { ExtractModal, TaskProgressBar },
  props: { ctx: { type: Object, default: null } },
  setup(props) {
    const libDocs = ref([]);
    const libLoading = ref(false);
    const libLoadError = ref("");
    const selectedDocId = ref("");
    const libProgress = useTaskProgress();
    const extractingLib = computed(() => libProgress.active);
    const libExtractError = ref("");
    const libCancelTip = ref("");

    const uploadFile = ref(null);
    const fileInputRef = ref(null);
    const dragOver = ref(false);
    const fileProgress = useTaskProgress();
    const extractingFile = computed(() => fileProgress.active);
    const fileExtractError = ref("");
    const fileCancelTip = ref("");

    const previewData = ref(null);
    const savingStd = ref(false);
    const stdForm = reactive({
      id: null,
      code: "",
      category: "manual",
      content: "",
      note: "",
      prompt_addon: "",
      source_library_doc_id: "",
    });

    const selectedLibDoc = computed(
      () => libDocs.value.find((d) => String(d.doc_id) === String(selectedDocId.value)) || null
    );

    const friendlyErr = (err, fallback) => {
      const msg = err?.message || "";
      if (!msg || /failed to fetch|networkerror/i.test(msg)) return fallback;
      return msg;
    };

    const loadLibraryDocs = async () => {
      libLoading.value = true;
      libLoadError.value = "";
      try {
        const res = await api.listLibraryStandards();
        libDocs.value = res.items || [];
        if (!selectedDocId.value && libDocs.value.length) {
          selectedDocId.value = libDocs.value[0].doc_id;
        }
      } catch (err) {
        libLoadError.value = friendlyErr(err, "读取标准库列表失败，请稍后重试");
      } finally {
        libLoading.value = false;
      }
    };

    const goSettings = () => {
      try {
        if (props.ctx && typeof props.ctx.switchTab === "function") {
          props.ctx.switchTab("settings");
          return;
        }
      } catch (e) {
        // fall through to toast
      }
      notify("请前往顶部【全局设置】启用或配置模型", "err");
    };

    const runLibraryExtract = async () => {
      libExtractError.value = "";
      libCancelTip.value = "";
      if (!selectedDocId.value) {
        libExtractError.value = "请先在下拉框中选择一份标准库文件";
        notify("请先选择要提炼的标准", "err");
        return;
      }
      const docId = selectedDocId.value;
      try {
        const started = await api.extractFromLibraryAsync(docId);
        const res = await libProgress.start(started.task_id, { initialMessage: "AI 正在通读标准全文并分批提炼…" });
        previewData.value = {
          ...res,
          source_library_doc_id: res?.source_library_doc_id || docId,
          source_name: res?.source_name || selectedLibDoc.value?.title || selectedLibDoc.value?.standard_code || docId,
        };
      } catch (err) {
        if (err?.silent) return;
        if (err?.cancelled || libProgress.cancelledByUser) libCancelTip.value = "已取消本次提炼";
        else libExtractError.value = friendlyErr(err, "提炼失败，请检查模型配置与网络");
      }
    };

    const cancelLibExtract = () => { libProgress.cancel(); };

    const acceptFile = (file) => {
      if (!file) return;
      const ok = /\.(pdf|docx|txt|md)$/i.test(file.name || "");
      if (!ok) {
        fileExtractError.value = "仅支持 PDF / DOCX / TXT / MD 格式的标准文件";
        return;
      }
      fileExtractError.value = "";
      uploadFile.value = file;
    };

    const openFilePicker = () => {
      if (fileInputRef.value) fileInputRef.value.click();
    };

    const onFileChange = (e) => {
      acceptFile(e.target.files?.[0]);
      e.target.value = "";
    };

    const onFileDrop = (e) => {
      dragOver.value = false;
      acceptFile(e.dataTransfer?.files?.[0]);
    };

    const runFileExtract = async () => {
      fileExtractError.value = "";
      fileCancelTip.value = "";
      if (!uploadFile.value) {
        fileExtractError.value = "请先选择或拖入一份 PDF / DOCX / TXT / MD 标准文件";
        return;
      }
      const file = uploadFile.value;
      try {
        const started = await api.extractUploadAsync(file);
        const res = await fileProgress.start(started.task_id, { initialMessage: "AI 正在解析文件并分批提炼…" });
        previewData.value = {
          ...res,
          source_library_doc_id: "",
          source_name: res?.source_name || file.name,
        };
      } catch (err) {
        if (err?.silent) return;
        if (err?.cancelled || fileProgress.cancelledByUser) fileCancelTip.value = "已取消本次提炼";
        else fileExtractError.value = friendlyErr(err, "提炼失败，请检查模型配置与网络");
      }
    };

    const cancelFileExtract = () => { fileProgress.cancel(); };

    const resetStdForm = () => {
      Object.assign(stdForm, {
        id: null, code: "", category: "manual", content: "", note: "", prompt_addon: "", source_library_doc_id: "",
      });
    };

    const saveStd = async () => {
      if (!stdForm.code.trim() || !stdForm.content.trim()) {
        notify("请填写标准名称/编号与条款原文", "err");
        return;
      }
      savingStd.value = true;
      try {
        const payload = {
          code: stdForm.code.trim(),
          category: stdForm.category,
          content: stdForm.content,
          note: stdForm.note || "",
          prompt_addon: stdForm.prompt_addon || "",
          source_library_doc_id: stdForm.source_library_doc_id || "",
        };
        await api.saveStandard(payload, stdForm.id);
        notify(stdForm.id ? "核查标准已更新" : "核查标准已新增");
        resetStdForm();
        await refreshStandards();
      } catch (err) {
        notify(friendlyErr(err, "保存标准失败"), "err");
      } finally {
        savingStd.value = false;
      }
    };

    const editStd = (s) => {
      Object.assign(stdForm, {
        id: s.id,
        code: s.code || "",
        category: s.category || "manual",
        content: s.content || "",
        note: s.note || "",
        prompt_addon: s.prompt_addon || "",
        source_library_doc_id: s.source_library_doc_id || "",
      });
      document.getElementById("ca-manual-card")?.scrollIntoView({ behavior: "smooth", block: "start" });
    };

    const copyStd = async (s) => {
      try {
        await api.copyStandard(s.id);
        notify(`已复制标准「${s.code}」`);
        await refreshStandards();
      } catch (err) {
        notify(friendlyErr(err, "复制标准失败"), "err");
      }
    };

    const removeStd = async (s) => {
      if (!confirm(`确定删除核查标准「${s.code}」？`)) return;
      try {
        await api.deleteStandard(s.id);
        notify("已删除核查标准");
        if (stdForm.id === s.id) resetStdForm();
        await refreshStandards();
      } catch (err) {
        notify(friendlyErr(err, "删除标准失败"), "err");
      }
    };

    const importSnapshot = async (e) => {
      const file = e.target.files?.[0];
      e.target.value = "";
      if (!file) return;
      try {
        const res = await api.importSnapshotFile(file);
        notify(`已导入外部快照 ${res.count} 份标准`);
        await refreshStandards();
      } catch (err) {
        notify(friendlyErr(err, "导入快照失败"), "err");
      }
    };

    const formatTime = (val) => {
      if (!val) return "—";
      const d = new Date(val);
      return Number.isNaN(d.getTime()) ? String(val).slice(0, 16) : d.toLocaleString("zh-CN", { hour12: false });
    };

    const formatSize = (bytes) => {
      if (!bytes) return "0 KB";
      return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(2)} MB` : `${(bytes / 1024).toFixed(1)} KB`;
    };

    const scrollToLibCard = () => {
      document.getElementById("ca-lib-card")?.scrollIntoView({ behavior: "smooth", block: "start" });
    };

    const onExtractSaved = async () => {
      await refreshStandards();
    };

    onMounted(loadLibraryDocs);
    watch(() => store.subTab, (v) => { if (v === "standards") loadLibraryDocs(); });
    watch(
      () => store.subTab,
      (tab) => {
        if (tab === "standards" && !libDocs.value.length && !libLoading.value) loadLibraryDocs();
      }
    );

    return {
      store, libDocs, libLoading, libLoadError, selectedDocId, selectedLibDoc,
      extractingLib, libExtractError, libProgress, libCancelTip, cancelLibExtract, uploadFile, fileInputRef, dragOver,
      extractingFile, fileExtractError, fileProgress, fileCancelTip, cancelFileExtract, previewData, savingStd, stdForm,
      goSettings, runLibraryExtract, runFileExtract, openFilePicker, onFileChange, onFileDrop,
      dragOverSet: (v) => { dragOver.value = v; },
      saveStd, resetStdForm, editStd, copyStd, removeStd, importSnapshot,
      formatTime, formatSize, scrollToLibCard, onExtractSaved,
    };
  },
  template: `
    <div class="w-full min-w-0 space-y-5">
      <div class="space-y-1">
        <h2 class="text-lg font-semibold text-slate-900 dark:text-slate-100">核查标准管理</h2>
        <p class="text-xs text-slate-500">把产品标准中跟说明书、标签有关的要求整理成清单；AI 提炼后可微调再一键入库。</p>
      </div>

      <div class="grid grid-cols-1 xl:grid-cols-12 gap-4 items-stretch">
        <!-- 卡片①：从标准库 AI 提炼 -->
        <section id="ca-lib-card" class="col-span-1 xl:col-span-6 ca-card p-5 space-y-4 flex flex-col">
          <div class="space-y-1">
            <h3 class="text-sm font-semibold">① 从标准库 AI 提炼</h3>
            <p class="text-xs text-slate-500">直接选用本机标准库中已收录的标准，AI 自动筛出说明书与标签相关条款。</p>
          </div>
          <div class="space-y-2 text-xs flex-1">
            <select v-model="selectedDocId" :disabled="libLoading || extractingLib" class="w-full h-10 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs">
              <option value="">{{ libLoading ? '正在加载标准库列表…' : (libDocs.length ? '请选择一份标准库标准…' : '标准库暂无可用标准') }}</option>
              <option v-for="d in libDocs" :key="d.doc_id" :value="d.doc_id">{{ d.standard_code }} {{ d.title }}{{ d.version_label ? ' (' + d.version_label + ')' : '' }}</option>
            </select>
            <p v-if="selectedLibDoc" class="text-slate-500">当前标准共收录 {{ selectedLibDoc.clause_count }} 条条款</p>
            <p v-else-if="libLoadError" class="text-rose-600">{{ libLoadError }}</p>
            <p v-else-if="!libLoading && !libDocs.length" class="text-slate-500">未找到标准库文档，可改用右侧上传文件或下方手动粘贴。</p>
          </div>
          <div class="space-y-3">
            <button @click="runLibraryExtract" :disabled="extractingLib || libLoading || !selectedDocId" class="w-full h-10 px-4 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:opacity-90 disabled:opacity-40">✨ AI 提炼说明书/标签要求</button>
            <TaskProgressBar :active="libProgress.active" :percent="libProgress.percent" :message="libProgress.message" :elapsed="libProgress.elapsed" title="AI 提炼标准" @cancel="cancelLibExtract" />
            <p v-if="libCancelTip && !libProgress.active" class="text-xs text-slate-500">{{ libCancelTip }}</p>
            <div v-if="libExtractError" class="p-3 rounded-lg bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900 text-rose-700 dark:text-rose-300 text-xs space-y-2">
              <p>{{ libExtractError }}</p>
              <button @click="goSettings" class="underline text-emerald-700 dark:text-emerald-300 font-medium">模型未配置或异常？去全局设置配置模型</button>
            </div>
          </div>
        </section>

        <!-- 卡片②：上传标准文件 AI 提炼 -->
        <section class="col-span-1 xl:col-span-6 ca-card p-5 space-y-4 flex flex-col">
          <div class="space-y-1">
            <h3 class="text-sm font-semibold">② 上传标准文件 AI 提炼</h3>
            <p class="text-xs text-slate-500">支持未入库的外部 PDF / DOCX / TXT / MD 文件，提炼后作为新核查标准保存。</p>
          </div>
          <div class="flex-1 space-y-3 text-xs">
            <div data-local-dropzone @drop.prevent.stop="onFileDrop" @dragover.prevent.stop="dragOverSet(true)" @dragenter.prevent.stop="dragOverSet(true)" @dragleave.prevent.stop="dragOverSet(false)" @click="openFilePicker" class="ca-dropzone p-6 text-center cursor-pointer flex flex-col items-center justify-center min-h-[132px]" :class="{ 'border-emerald-500 bg-emerald-50/40': dragOver }">
              <template v-if="uploadFile">
                <div class="font-semibold text-slate-800 dark:text-slate-100 text-sm break-all">{{ uploadFile.name }}</div>
                <div class="text-slate-500 mt-1">文件大小：{{ formatSize(uploadFile.size) }}（点击可重新选择文件）</div>
              </template>
              <template v-else>
                <div class="font-medium text-slate-700 dark:text-slate-200">点击选择或拖拽 PDF / DOCX 文件到此处</div>
                <div class="text-slate-400 mt-1">也支持 .txt、.md 纯文本标准文件</div>
              </template>
              <input ref="fileInputRef" type="file" accept=".pdf,.docx,.txt,.md" class="hidden" @click.stop @change="onFileChange" />
            </div>
          </div>
          <div class="space-y-3">
            <button @click="runFileExtract" :disabled="extractingFile || !uploadFile" class="w-full h-10 px-4 rounded-lg bg-slate-900 dark:bg-emerald-600 text-white text-xs font-semibold hover:opacity-90 disabled:opacity-40">✨ AI 提炼说明书/标签要求</button>
            <TaskProgressBar :active="fileProgress.active" :percent="fileProgress.percent" :message="fileProgress.message" :elapsed="fileProgress.elapsed" title="AI 提炼上传标准" @cancel="cancelFileExtract" />
            <p v-if="fileCancelTip && !fileProgress.active" class="text-xs text-slate-500">{{ fileCancelTip }}</p>
            <div v-if="fileExtractError" class="p-3 rounded-lg bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900 text-rose-700 dark:text-rose-300 text-xs space-y-2">
              <p>{{ fileExtractError }}</p>
              <button @click="goSettings" class="underline text-emerald-700 dark:text-emerald-300 font-medium">模型未配置或异常？去全局设置配置模型</button>
            </div>
          </div>
        </section>

        <!-- 卡片③：手动粘贴 / 编辑标准条款（全宽） -->
        <section id="ca-manual-card" class="col-span-1 xl:col-span-12 ca-card p-5 space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="space-y-1">
              <h3 class="text-sm font-semibold">{{ stdForm.id ? '编辑核查标准' : '③ 手动粘贴 / 编辑标准条款' }}</h3>
              <p class="text-xs text-slate-500">条款原文按「每行一条」或连续段落粘贴均可；保存后核查页下拉框立即可选。</p>
            </div>
            <button v-if="stdForm.id" @click="resetStdForm" class="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs">取消编辑，恢复新建</button>
          </div>
          <div class="grid grid-cols-1 md:grid-cols-12 gap-4 text-xs">
            <label class="md:col-span-7 space-y-1.5 block">
              <span class="font-medium text-slate-700 dark:text-slate-200">标准名称 / 编号 *</span>
              <input v-model="stdForm.code" placeholder="如 EN 71-1 说明书警示" class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent" />
            </label>
            <label class="md:col-span-5 space-y-1.5 block">
              <span class="font-medium text-slate-700 dark:text-slate-200">类型 *</span>
              <select v-model="stdForm.category" class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
                <option value="manual">manual · 说明书</option>
                <option value="label">label · 标签</option>
              </select>
            </label>
            <label class="md:col-span-12 space-y-1.5 block">
              <span class="font-medium text-slate-700 dark:text-slate-200">条款原文 content *（建议每行一条）</span>
              <textarea v-model="stdForm.content" rows="5" placeholder="粘贴标准中与说明书、标签、警示语、铭牌标识相关的条款原文，每行一条..." class="w-full p-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent leading-relaxed"></textarea>
            </label>
            <label class="md:col-span-7 space-y-1.5 block">
              <span class="font-medium text-slate-700 dark:text-slate-200">专属核查补充提示（选填，不影响输出格式）</span>
              <input v-model="stdForm.prompt_addon" placeholder="如：仅针对英文说明书判定，玩具年龄分级标识按 3 岁以上口径..." class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent" />
            </label>
            <label class="md:col-span-5 space-y-1.5 block">
              <span class="font-medium text-slate-700 dark:text-slate-200">备注 note（选填）</span>
              <input v-model="stdForm.note" placeholder="内部备注，如适用产品线..." class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent" />
            </label>
          </div>
          <div class="flex flex-wrap justify-end gap-2 text-xs">
            <button v-if="stdForm.id" @click="resetStdForm" class="px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700">取消</button>
            <button @click="saveStd" :disabled="savingStd" class="px-5 py-2 rounded-lg bg-slate-900 dark:bg-emerald-600 text-white font-medium disabled:opacity-40">{{ savingStd ? '保存中…' : (stdForm.id ? '保存修改' : '新增核查标准') }}</button>
          </div>
        </section>
      </div>

      <!-- 已入库核查标准台账 -->
      <section class="ca-card w-full min-w-0 p-5 space-y-4 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 class="text-sm font-semibold">已入库核查标准台账（{{ store.standards.length }}）</h3>
            <p class="text-slate-500 mt-0.5">核查页标准下拉框直接读取此台账；专属补充提示会与条款一起作为判标依据。</p>
          </div>
          <label class="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800">
            导入外部快照 (.zip/.json)<input type="file" accept=".zip,.json" class="hidden" @change="importSnapshot" />
          </label>
        </div>

        <div class="overflow-x-auto w-full">
          <table class="w-full text-left border-collapse">
            <thead class="bg-slate-50 dark:bg-slate-800/60 text-slate-500">
              <tr>
                <th class="px-3 py-2.5 font-medium">名称（标准号）</th>
                <th class="px-3 py-2.5 font-medium w-20">类型</th>
                <th class="px-3 py-2.5 font-medium w-32">来源</th>
                <th class="px-3 py-2.5 font-medium">条款长度 / 预览摘要</th>
                <th class="px-3 py-2.5 font-medium w-24">专属补充提示</th>
                <th class="px-3 py-2.5 font-medium w-36">更新时间</th>
                <th class="px-3 py-2.5 font-medium w-36">操作</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
              <tr v-if="!store.standards.length">
                <td colspan="7" class="px-3 py-10 text-center text-slate-400 space-y-3">
                  <div>台账暂无核查标准。可从上方标准库 AI 提炼、上传标准文件，或手动粘贴条款新增。</div>
                  <button @click="scrollToLibCard" class="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-medium">去 AI 提炼第一份核查标准</button>
                </td>
              </tr>
              <tr v-for="s in store.standards" :key="s.id" class="hover:bg-slate-50/60 dark:hover:bg-slate-800/30 align-top">
                <td class="px-3 py-3 font-medium text-slate-800 dark:text-slate-100">{{ s.code }}</td>
                <td class="px-3 py-3">
                  <span class="px-2 py-0.5 rounded-full text-[11px]" :class="s.category === 'label' ? 'bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300' : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300'">{{ s.category === 'label' ? '标签' : '说明书' }}</span>
                </td>
                <td class="px-3 py-3 text-slate-600 dark:text-slate-300">
                  <div>{{ s.source_library_doc_id ? '标准库提炼' : '手动/上传' }}</div>
                  <div v-if="s.source_name" class="text-[11px] text-slate-400 truncate max-w-[140px]" :title="s.source_name">{{ s.source_name }}</div>
                </td>
                <td class="px-3 py-3 text-slate-600 dark:text-slate-300" :title="(s.content || '').slice(0, 500)">
                  <span class="text-slate-400 mr-1">{{ (s.content || '').length }} 字</span>{{ (s.content || '').slice(0, 80) }}<span v-if="(s.content || '').length > 80">…</span>
                </td>
                <td class="px-3 py-3">
                  <span v-if="s.prompt_addon" class="text-emerald-600 dark:text-emerald-400" :title="s.prompt_addon">已配置</span>
                  <span v-else class="text-slate-400">—</span>
                </td>
                <td class="px-3 py-3 text-slate-500 whitespace-nowrap">{{ formatTime(s.updated_at || s.created_at) }}</td>
                <td class="px-3 py-3 whitespace-nowrap space-x-1.5">
                  <button @click="editStd(s)" class="px-2 py-1 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800">编辑</button>
                  <button @click="copyStd(s)" class="px-2 py-1 rounded border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800">复制</button>
                  <button @click="removeStd(s)" class="px-2 py-1 rounded border border-rose-300 text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/30">删除</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <ExtractModal v-if="previewData" :data="previewData" @close="previewData = null" @saved="onExtractSaved" />
    </div>
  `,
};
