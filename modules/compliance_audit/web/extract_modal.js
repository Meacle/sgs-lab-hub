import * as api from "/modules/compliance_audit/web/api.js";
import { notify, refreshStandards } from "/modules/compliance_audit/web/store.js";

const { reactive, ref, watch } = window.Vue;

export default {
  name: "ComplianceExtractModal",
  props: {
    data: { type: Object, required: true },
  },
  emits: ["close", "saved"],
  setup(props, { emit }) {
    const baseCode = props.data?.suggested_code || "";
    const draft = reactive({
      code: baseCode,
      manual_code: baseCode ? `${baseCode} 说明书核查清单` : "",
      label_code: baseCode ? `${baseCode} 标签核查清单` : "",
      prompt_addon: props.data?.prompt_addon || "",
      source_library_doc_id: props.data?.source_library_doc_id || "",
      source_name: props.data?.source_name || "",
      manual_items: (props.data?.manual_items || []).map((it) => ({
        clause_no: it.clause_no || "",
        original: it.original || "",
        point: it.point || "",
      })),
      label_items: (props.data?.label_items || []).map((it) => ({
        clause_no: it.clause_no || "",
        original: it.original || "",
        point: it.point || "",
      })),
    });
    const warnings = props.data?.warnings || [];
    const manualCodeTouched = ref(false);
    const labelCodeTouched = ref(false);
    const saving = ref(false);
    const errorMsg = ref("");

    watch(
      () => draft.code,
      (val) => {
        const code = (val || "").trim();
        if (!manualCodeTouched.value) draft.manual_code = code ? `${code} 说明书核查清单` : "";
        if (!labelCodeTouched.value) draft.label_code = code ? `${code} 标签核查清单` : "";
      }
    );

    const closeModal = () => {
      if (!saving.value) emit("close");
    };

    const addItem = (list) => {
      list.push({ clause_no: "", original: "", point: "" });
    };

    const removeItem = (list, idx) => {
      list.splice(idx, 1);
    };

    const cleanItems = (list) =>
      (list || [])
        .map((it) => ({
          clause_no: String(it.clause_no || "").trim(),
          original: String(it.original || "").trim(),
          point: String(it.point || "").trim(),
        }))
        .filter((it) => it.clause_no || it.original || it.point)
        .map((it) => ({ ...it, original: it.original || it.point }))
        .filter((it) => it.original || it.point);

    const save = async () => {
      errorMsg.value = "";
      const manualItems = cleanItems(draft.manual_items);
      const labelItems = cleanItems(draft.label_items);
      if (!manualItems.length && !labelItems.length) {
        errorMsg.value = "请至少保留一条有效的说明书或标签要求";
        return;
      }
      const code = draft.code.trim() || draft.manual_code.trim() || draft.label_code.trim();
      const payload = {
        code,
        manual_code: draft.manual_code.trim() || `${code} 说明书核查清单`,
        label_code: draft.label_code.trim() || `${code} 标签核查清单`,
        prompt_addon: draft.prompt_addon || "",
        source_library_doc_id: draft.source_library_doc_id || "",
        source_name: draft.source_name || "",
        manual_items: manualItems,
        label_items: labelItems,
      };
      saving.value = true;
      try {
        await api.saveExtracted(payload);
        await refreshStandards();
        notify("已保存到核查标准管理，回到「说明书 / 标签核查」即可下拉选用");
        emit("saved");
        emit("close");
      } catch (err) {
        errorMsg.value = err?.message || "保存失败，请稍后重试";
      } finally {
        saving.value = false;
      }
    };

    return {
      draft, warnings, saving, errorMsg, manualCodeTouched, labelCodeTouched,
      closeModal, addItem, removeItem, save,
    };
  },
  template: `
    <div class="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4" @click.self="closeModal">
      <div class="max-w-6xl w-full max-h-[90vh] overflow-y-auto bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-2xl text-xs">
        <div class="sticky top-0 z-10 bg-white dark:bg-slate-900 px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex flex-wrap items-start justify-between gap-3">
          <div class="min-w-0">
            <h3 class="text-base font-semibold">AI 提炼预览 · 审阅微调后一键入库</h3>
            <p class="text-xs text-slate-500 mt-1 truncate">来源：{{ draft.source_name || '本机标准库' }}<span v-if="draft.source_library_doc_id">（doc_id: {{ draft.source_library_doc_id }}）</span></p>
          </div>
          <button @click="closeModal" :disabled="saving" class="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800">关闭</button>
        </div>

        <div class="p-6 space-y-6">
          <div v-if="warnings.length" class="p-3.5 rounded-xl bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900 text-amber-800 dark:text-amber-200 space-y-1.5">
            <div class="font-semibold">部分批次提炼出现警告（已成功提炼说明书 {{ draft.manual_items.length }} 条、标签 {{ draft.label_items.length }} 条）</div>
            <ul class="list-disc pl-5 space-y-0.5">
              <li v-for="(w, wi) in warnings" :key="wi">{{ w }}</li>
            </ul>
            <p class="text-[11px] opacity-90">失败或遗漏的批次可稍后重试提炼，或在下方直接手动补录缺失条款。</p>
          </div>

          <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
            <label class="block space-y-1.5">
              <span class="font-medium text-slate-700 dark:text-slate-200">基础标准号</span>
              <input v-model="draft.code" placeholder="如 EN 71-1:2024" class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent" />
            </label>
            <label class="block space-y-1.5">
              <span class="font-medium text-slate-700 dark:text-slate-200">说明书清单名称</span>
              <input v-model="draft.manual_code" @input="manualCodeTouched = true" placeholder="说明书核查清单名称" class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent" />
            </label>
            <label class="block space-y-1.5">
              <span class="font-medium text-slate-700 dark:text-slate-200">标签清单名称</span>
              <input v-model="draft.label_code" @input="labelCodeTouched = true" placeholder="标签核查清单名称" class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent" />
            </label>
          </div>

          <section class="space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <h4 class="text-sm font-semibold">说明书核查清单（{{ draft.manual_items.length }} 条）</h4>
              <button @click="addItem(draft.manual_items)" class="px-3 py-1.5 rounded-lg border border-emerald-400 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/30">+ 添加说明书条款</button>
            </div>
            <div class="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
              <table class="w-full text-left border-collapse">
                <thead class="bg-slate-50 dark:bg-slate-800/60 text-slate-500">
                  <tr>
                    <th class="w-28 px-3 py-2 font-medium">条款号</th>
                    <th class="px-3 py-2 font-medium">完整要求原文</th>
                    <th class="px-3 py-2 font-medium">中文要点</th>
                    <th class="w-16 px-3 py-2 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
                  <tr v-if="!draft.manual_items.length">
                    <td colspan="4" class="px-3 py-5 text-center text-slate-400">暂无说明书要求，可点击下方按钮手动添加</td>
                  </tr>
                  <tr v-for="(it, idx) in draft.manual_items" :key="idx" class="align-top">
                    <td class="px-3 py-2.5"><input v-model="it.clause_no" placeholder="如 5.1" class="w-28 max-w-full px-2 py-1.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" /></td>
                    <td class="px-3 py-2.5"><textarea v-model="it.original" rows="2" placeholder="标准条款原文..." class="w-full min-w-0 p-2 rounded border border-slate-300 dark:border-slate-700 bg-transparent leading-relaxed"></textarea></td>
                    <td class="px-3 py-2.5"><textarea v-model="it.point" rows="2" placeholder="提炼后的中文核查要点..." class="w-full min-w-0 p-2 rounded border border-slate-300 dark:border-slate-700 bg-transparent leading-relaxed"></textarea></td>
                    <td class="px-3 py-2.5"><button @click="removeItem(draft.manual_items, idx)" class="px-2 py-1 rounded text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/30">删除</button></td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section class="space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <h4 class="text-sm font-semibold">标签 / 铭牌核查清单（{{ draft.label_items.length }} 条）</h4>
              <button @click="addItem(draft.label_items)" class="px-3 py-1.5 rounded-lg border border-emerald-400 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/30">+ 添加标签条款</button>
            </div>
            <div class="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
              <table class="w-full text-left border-collapse">
                <thead class="bg-slate-50 dark:bg-slate-800/60 text-slate-500">
                  <tr>
                    <th class="w-28 px-3 py-2 font-medium">条款号</th>
                    <th class="px-3 py-2 font-medium">完整要求原文</th>
                    <th class="px-3 py-2 font-medium">中文要点</th>
                    <th class="w-16 px-3 py-2 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
                  <tr v-if="!draft.label_items.length">
                    <td colspan="4" class="px-3 py-5 text-center text-slate-400">暂无标签要求，可点击下方按钮手动添加</td>
                  </tr>
                  <tr v-for="(it, idx) in draft.label_items" :key="idx" class="align-top">
                    <td class="px-3 py-2.5"><input v-model="it.clause_no" placeholder="如 7.2" class="w-28 max-w-full px-2 py-1.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" /></td>
                    <td class="px-3 py-2.5"><textarea v-model="it.original" rows="2" placeholder="标签/铭牌要求原文..." class="w-full min-w-0 p-2 rounded border border-slate-300 dark:border-slate-700 bg-transparent leading-relaxed"></textarea></td>
                    <td class="px-3 py-2.5"><textarea v-model="it.point" rows="2" placeholder="提炼后的中文核查要点..." class="w-full min-w-0 p-2 rounded border border-slate-300 dark:border-slate-700 bg-transparent leading-relaxed"></textarea></td>
                    <td class="px-3 py-2.5"><button @click="removeItem(draft.label_items, idx)" class="px-2 py-1 rounded text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/30">删除</button></td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section class="space-y-2">
            <label class="block font-semibold text-slate-700 dark:text-slate-200">该标准专属核查提示（Prompt Addon）</label>
            <textarea v-model="draft.prompt_addon" rows="4" placeholder="选填：该标准特有的判标尺度、豁免条件或注意事项..." class="w-full p-3 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent leading-relaxed"></textarea>
            <p class="text-slate-500">仅作为该标准特有的判标尺度补充，不会修改底层 JSON 输出格式约束。</p>
          </section>

          <div v-if="errorMsg" class="p-3 rounded-lg bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900 text-rose-700 dark:text-rose-300">{{ errorMsg }}</div>
        </div>

        <div class="sticky bottom-0 bg-white dark:bg-slate-900 px-6 py-4 border-t border-slate-200 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
          <button @click="save" :disabled="saving" class="px-4 py-2 rounded-lg bg-emerald-600 text-white font-medium hover:opacity-90 disabled:opacity-40">{{ saving ? '正在保存…' : '一键保存至核查标准管理' }}</button>
          <button @click="closeModal" :disabled="saving" class="px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800">取消 / 关闭</button>
        </div>
      </div>
    </div>
  `,
};
