import {
  cleanItems,
  fetchExtractFromLibrary,
  isModelConfigError,
  makeChecklistName,
  normalizeItems,
  saveExtracted,
} from "/modules/standard_library/web/extract_logic.js";

const { ref, reactive, computed, watch, onMounted, onUnmounted } = window.Vue;

export default {
  name: "StandardLibraryExtractModal",
  props: {
    doc: { type: Object, default: null },
    ctx: { type: Object, default: null },
  },
  emits: ["close"],
  setup(props, { emit }) {
    let alive = true;
    const loading = ref(true);
    const loadError = ref("");
    const saving = ref(false);
    const saved = ref(false);
    const saveError = ref("");
    const sourceName = ref("");
    const manualDirty = ref(false);
    const labelDirty = ref(false);

    const draft = reactive({
      code: "",
      manual_code: "",
      label_code: "",
      prompt_addon: "",
      warnings: [],
      manual_items: [],
      label_items: [],
    });

    watch(() => draft.code, (val) => {
      if (!manualDirty.value) draft.manual_code = makeChecklistName(val, "manual");
      if (!labelDirty.value) draft.label_code = makeChecklistName(val, "label");
    });

    const showConfigGuide = computed(() => isModelConfigError(loadError.value));

    const runExtract = async () => {
      const docId = props.doc?.doc_id || props.doc?.id;
      loading.value = true;
      loadError.value = "";
      saveError.value = "";
      if (!docId) {
        loading.value = false;
        loadError.value = "缺少标准库文档 ID，无法发起提炼。";
        return;
      }
      try {
        const res = await fetchExtractFromLibrary(docId);
        if (!alive) return;
        const code = res.suggested_code || props.doc?.standard_code || "";
        sourceName.value = res.source_name || props.doc?.source_filename || props.doc?.title || "";
        draft.code = code;
        draft.manual_code = makeChecklistName(code, "manual");
        draft.label_code = makeChecklistName(code, "label");
        manualDirty.value = false;
        labelDirty.value = false;
        draft.prompt_addon = res.prompt_addon || "";
        draft.warnings = Array.isArray(res.warnings) ? res.warnings.slice() : [];
        draft.manual_items = normalizeItems(res.manual_items);
        draft.label_items = normalizeItems(res.label_items);
      } catch (err) {
        if (!alive) return;
        loadError.value = err?.message || "提炼请求失败，请稍后重试";
      } finally {
        if (alive) loading.value = false;
      }
    };

    const addManualItem = () => {
      if (saved.value) return;
      draft.manual_items.push({ clause_no: "", original: "", point: "" });
    };

    const addLabelItem = () => {
      if (saved.value) return;
      draft.label_items.push({ clause_no: "", original: "", point: "" });
    };

    const removeManualItem = (idx) => {
      if (saved.value) return;
      draft.manual_items.splice(idx, 1);
    };

    const removeLabelItem = (idx) => {
      if (saved.value) return;
      draft.label_items.splice(idx, 1);
    };

    const closeModal = () => {
      emit("close");
    };

    const goSettings = () => {
      if (typeof props.ctx?.switchTab === "function") {
        props.ctx.switchTab("settings");
      } else {
        window.SGSHub?.switchTab?.("settings");
      }
    };

    const goStandards = () => {
      emit("close");
      if (window.SGSHub?.navigate) {
        window.SGSHub.navigate("compliance_audit", { subTab: "standards" });
      } else {
        window.SGSHub?.switchTab?.("compliance_audit");
      }
    };

    const onSave = async () => {
      if (saving.value || saved.value || loading.value || loadError.value) return;
      saveError.value = "";
      const code = String(draft.code || "").trim();
      if (!code) {
        saveError.value = "基础标准号不能为空，请填写 code";
        return;
      }
      const manualItems = cleanItems(draft.manual_items);
      const labelItems = cleanItems(draft.label_items);
      if (!manualItems.length && !labelItems.length) {
        saveError.value = "说明书或标签清单至少保留一条有效条款";
        return;
      }
      const payload = {
        code,
        manual_code: String(draft.manual_code || "").trim() || makeChecklistName(code, "manual"),
        label_code: String(draft.label_code || "").trim() || makeChecklistName(code, "label"),
        prompt_addon: draft.prompt_addon || "",
        source_library_doc_id: props.doc?.doc_id || props.doc?.id,
        source_name: sourceName.value || props.doc?.title || props.doc?.source_filename || code,
        manual_items: manualItems,
        label_items: labelItems,
      };
      saving.value = true;
      try {
        await saveExtracted(payload);
        if (!alive) return;
        saved.value = true;
      } catch (err) {
        if (!alive) return;
        saveError.value = err?.message || "保存失败，请稍后重试";
      } finally {
        if (alive) saving.value = false;
      }
    };

    onMounted(runExtract);
    onUnmounted(() => {
      alive = false;
    });

    return {
      loading, loadError, showConfigGuide, saving, saved, saveError, sourceName,
      manualDirty, labelDirty, draft,
      runExtract, addManualItem, addLabelItem, removeManualItem, removeLabelItem,
      closeModal, goSettings, goStandards, onSave,
    };
  },
  template: `
    <div class="extract-modal-mask" @click.self="closeModal">
      <div class="extract-modal-card bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 border border-slate-200 dark:border-slate-700 shadow-2xl rounded-2xl overflow-hidden">
        <div class="px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-start justify-between gap-4 shrink-0">
          <div class="min-w-0">
            <h3 class="text-base font-semibold">AI 提炼说明书 / 标签要求</h3>
            <p class="text-xs text-slate-500 dark:text-slate-400 mt-1 truncate">
              来源标准：{{ doc?.standard_code || '—' }} · {{ doc?.title || '未命名标准' }}<span v-if="doc?.version_label">（{{ doc.version_label }}）</span>
            </p>
          </div>
          <button @click="closeModal" aria-label="关闭弹窗" class="shrink-0 w-8 h-8 rounded-lg text-lg leading-none hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500">×</button>
        </div>

        <div class="extract-modal-body p-5 space-y-5 text-xs">
          <div v-if="loading" class="py-16 flex flex-col items-center justify-center text-center gap-4">
            <div class="extract-spinner"></div>
            <div class="text-sm font-medium text-emerald-700 dark:text-emerald-300">AI 正在通读该标准全部条款并分批提炼说明书/标签要求（长标准需几分钟，请稍候）…</div>
            <p class="text-slate-500 max-w-lg">正在逐批解析并汇总说明书与标签/铭牌要求，期间请勿重复提交。您可随时点击右上角 × 或下方按钮关闭弹窗，后台结果不会写入。</p>
            <button @click="closeModal" class="mt-2 px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800">关闭</button>
          </div>

          <div v-else-if="loadError" class="p-5 rounded-xl border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/30 text-rose-700 dark:text-rose-200 space-y-3">
            <div class="font-semibold text-sm">提炼失败</div>
            <p class="whitespace-pre-wrap leading-relaxed">{{ loadError }}</p>
            <div class="flex flex-wrap gap-2 pt-1">
              <button @click="runExtract" class="px-3 py-1.5 rounded-lg bg-rose-600 text-white font-medium">重试</button>
              <button v-if="showConfigGuide" @click="goSettings" class="px-3 py-1.5 rounded-lg bg-slate-900 dark:bg-emerald-600 text-white font-medium">前往全局设置</button>
              <button @click="closeModal" class="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200">关闭</button>
            </div>
          </div>

          <template v-else>
            <div v-if="saved" class="p-3.5 rounded-xl border border-emerald-300 dark:border-emerald-700 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-800 dark:text-emerald-200 font-medium text-sm">
              ✓ 已成功保存至核查标准管理（说明书 + 标签清单），回到核查页下拉框即可选用
            </div>

            <div v-if="draft.warnings.length" class="p-3.5 rounded-xl border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 text-amber-800 dark:text-amber-200 space-y-1.5">
              <div class="font-semibold">部分批次提示 / 警告（未提炼完整的条款可在下表人工补充）：</div>
              <ul class="list-disc pl-5 space-y-0.5">
                <li v-for="(w, i) in draft.warnings" :key="i">{{ w }}</li>
              </ul>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
              <label class="block space-y-1.5">
                <span class="font-medium text-slate-600 dark:text-slate-300">基础标准号</span>
                <input v-model="draft.code" :disabled="saved" placeholder="如 GB/T xxxx" class="extract-input" />
              </label>
              <label class="block space-y-1.5">
                <span class="font-medium text-slate-600 dark:text-slate-300">说明书入库清单名称</span>
                <input v-model="draft.manual_code" @input="manualDirty = true" :disabled="saved" placeholder="说明书核查清单名称" class="extract-input" />
              </label>
              <label class="block space-y-1.5">
                <span class="font-medium text-slate-600 dark:text-slate-300">标签入库清单名称</span>
                <input v-model="draft.label_code" @input="labelDirty = true" :disabled="saved" placeholder="标签核查清单名称" class="extract-input" />
              </label>
            </div>

            <section class="space-y-2.5">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <h4 class="font-semibold text-sm">1. 说明书核查清单（manual_items）<span class="ml-2 font-normal text-slate-400">共 {{ draft.manual_items.length }} 条</span></h4>
                <button @click="addManualItem" :disabled="saved" class="px-2.5 py-1 rounded-lg border border-emerald-400 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/30 disabled:opacity-40">+ 添加说明书条款</button>
              </div>
              <div v-if="!draft.manual_items.length" class="p-4 rounded-lg border border-dashed border-slate-300 dark:border-slate-700 text-center text-slate-500">
                本次未提炼到说明书专项条款（可手动添加或只保存标签部分）
              </div>
              <div v-else class="extract-table-wrap">
                <table class="extract-clause-table">
                  <thead>
                    <tr>
                      <th class="extract-clause-no-col">条款号</th>
                      <th>完整要求原文</th>
                      <th>中文要点</th>
                      <th style="width: 64px;">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="(item, idx) in draft.manual_items" :key="'m' + idx" class="border-t border-slate-200 dark:border-slate-800">
                      <td><input v-model="item.clause_no" :disabled="saved" placeholder="如 5.1" class="extract-input" style="width: 110px;" /></td>
                      <td><textarea v-model="item.original" :disabled="saved" rows="3" placeholder="粘贴或编辑条款原文要求…" class="extract-input"></textarea></td>
                      <td><textarea v-model="item.point" :disabled="saved" rows="3" placeholder="提炼中文核查要点…" class="extract-input"></textarea></td>
                      <td><button @click="removeManualItem(idx)" :disabled="saved" class="px-2 py-1 rounded border border-rose-300 text-rose-600 hover:bg-rose-50 disabled:opacity-40">删除</button></td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </section>

            <section class="space-y-2.5">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <h4 class="font-semibold text-sm">2. 标签 / 铭牌核查清单（label_items）<span class="ml-2 font-normal text-slate-400">共 {{ draft.label_items.length }} 条</span></h4>
                <button @click="addLabelItem" :disabled="saved" class="px-2.5 py-1 rounded-lg border border-emerald-400 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/30 disabled:opacity-40">+ 添加标签条款</button>
              </div>
              <div v-if="!draft.label_items.length" class="p-4 rounded-lg border border-dashed border-slate-300 dark:border-slate-700 text-center text-slate-500">
                本次未提炼到标签专项条款（可手动添加或只保存说明书部分）
              </div>
              <div v-else class="extract-table-wrap">
                <table class="extract-clause-table">
                  <thead>
                    <tr>
                      <th class="extract-clause-no-col">条款号</th>
                      <th>完整要求原文</th>
                      <th>中文要点</th>
                      <th style="width: 64px;">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="(item, idx) in draft.label_items" :key="'l' + idx" class="border-t border-slate-200 dark:border-slate-800">
                      <td><input v-model="item.clause_no" :disabled="saved" placeholder="如 7.2" class="extract-input" style="width: 110px;" /></td>
                      <td><textarea v-model="item.original" :disabled="saved" rows="3" placeholder="粘贴或编辑标签要求原文…" class="extract-input"></textarea></td>
                      <td><textarea v-model="item.point" :disabled="saved" rows="3" placeholder="提炼中文核查要点…" class="extract-input"></textarea></td>
                      <td><button @click="removeLabelItem(idx)" :disabled="saved" class="px-2 py-1 rounded border border-rose-300 text-rose-600 hover:bg-rose-50 disabled:opacity-40">删除</button></td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </section>

            <section class="space-y-2">
              <h4 class="font-semibold text-sm">3. 该标准专属核查提示</h4>
              <textarea v-model="draft.prompt_addon" :disabled="saved" rows="4" placeholder="该标准专属的高频雷区、字高/位置/信号词补充说明…" class="extract-input w-full"></textarea>
              <p class="text-slate-500 dark:text-slate-400">由 AI 总结的该标准高频雷区、字高/位置/信号词要求；作为补充规则随标准保存，不会修改底层 JSON 输出格式约束。</p>
            </section>
          </template>
        </div>

        <div class="px-5 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/95 flex flex-wrap items-center justify-between gap-3 shrink-0 text-xs">
          <div class="flex-1 min-w-0 text-rose-600 dark:text-rose-400 font-medium whitespace-pre-wrap">{{ saveError }}</div>
          <div class="flex flex-wrap items-center gap-2 shrink-0">
            <button v-if="!saved" @click="onSave" :disabled="saving || loading || !!loadError" class="px-4 py-2 rounded-lg bg-emerald-600 text-white font-medium hover:bg-emerald-700 disabled:opacity-50">
              {{ saving ? '正在写入核查标准库…' : '一键保存至核查标准管理' }}
            </button>
            <button v-else disabled class="px-4 py-2 rounded-lg bg-emerald-600 text-white font-medium opacity-60 cursor-not-allowed">已保存</button>
            <button v-if="saved" @click="goStandards" class="px-4 py-2 rounded-lg bg-slate-900 dark:bg-blue-600 text-white font-medium hover:opacity-90">前往核查标准管理</button>
            <button @click="closeModal" class="px-3.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800">{{ saved ? '继续留在本页 / 关闭' : '关闭' }}</button>
          </div>
        </div>
      </div>
    </div>
  `,
};
