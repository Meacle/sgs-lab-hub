import * as api from "/modules/compliance_audit/web/api.js";
import { notify, refreshConfig, refreshConsistencyAudits, store } from "/modules/compliance_audit/web/store.js";
import { makeDropHandlers, statusBadgeClass } from "/modules/compliance_audit/web/util.js";

const { ref, reactive, computed, onMounted } = window.Vue;

export default {
  name: "ComplianceConsistencyView",
  props: { ctx: { type: Object, required: true } },
  setup() {
    const orderNo = ref("");
    const project = ref("");
    const dimensions = ref([]);
    const selectedDims = ref([]);
    const customFieldInput = ref("");
    const statusFilter = ref("all");
    const running = ref(false);

    const carriers = reactive([
      { role: "manual", label: "说明书 (Manual)", file_id: "", file_name: "", manual_text: "" },
      { role: "label", label: "铭牌 / 标签 (Label)", file_id: "", file_name: "", manual_text: "" },
      { role: "packaging", label: "彩盒 / 外箱 (Packaging)", file_id: "", file_name: "", manual_text: "" },
      { role: "spec", label: "申请单 / 规格表 (Spec)", file_id: "", file_name: "", manual_text: "" },
    ]);

    const toggleDim = (key) => {
      const idx = selectedDims.value.indexOf(key);
      if (idx >= 0) selectedDims.value.splice(idx, 1);
      else selectedDims.value.push(key);
    };

    const uploadToCarrier = async (carrier, files) => {
      const f = files[0];
      if (!f) return;
      try {
        const res = await api.uploadCoreFile(f, orderNo.value.trim());
        carrier.file_id = res.file.id;
        carrier.file_name = res.file.original_name;
        notify(`已绑定 ${carrier.label}: ${carrier.file_name}`);
      } catch (err) {
        notify(err.message || "上传失败", "err");
      }
    };

    const dropFor = (carrier) => makeDropHandlers((files) => uploadToCarrier(carrier, files));
    const onPasteCarrier = (carrier, e) => {
      const files = Array.from(e.clipboardData?.files || []);
      if (files.length) {
        e.preventDefault();
        uploadToCarrier(carrier, files);
      }
    };

    const runAudit = async () => {
      await refreshConfig();
      if (!store.activeConfig) {
        notify("请先在顶栏模型切换器或【全局设置】启用模型配置", "err");
        return;
      }
      const activeCarriers = carriers.filter((c) => c.file_id || c.manual_text.trim());
      if (activeCarriers.length < 2) {
        notify("请至少为 2 份载体上传文件或输入文本摘要", "err");
        return;
      }
      const customFields = customFieldInput.value.split(/[,，;；]/).map((s) => s.trim()).filter(Boolean);
      running.value = true;
      try {
        const res = await api.runConsistencyAudit({
          order_no: orderNo.value.trim(),
          project: project.value.trim(),
          dimensions: [...selectedDims.value],
          custom_fields: customFields,
          carriers: activeCarriers.map((c) => ({
            role: c.role, file_id: c.file_id, file_name: c.file_name, manual_text: c.manual_text,
          })),
        });
        store.activeConsistency = res.item;
        notify("跨载体一致性稽核完成");
        await refreshConsistencyAudits();
      } catch (err) {
        notify(err.message || "跨载体稽核失败", "err");
      } finally {
        running.value = false;
      }
    };

    const filteredRows = computed(() => {
      const rows = store.activeConsistency?.result?.rows || [];
      if (statusFilter.value === "all") return rows;
      return rows.filter((r) => r.status === statusFilter.value);
    });

    onMounted(async () => {
      try {
        const res = await api.listConsistencyDims();
        dimensions.value = res.items || [];
        selectedDims.value = dimensions.value.map((d) => d.key);
      } catch (err) {
        notify(err.message || "加载稽核维度失败", "err");
      }
    });

    return {
      store, orderNo, project, dimensions, selectedDims, customFieldInput, statusFilter, running,
      carriers, filteredRows, toggleDim, uploadToCarrier, dropFor, onPasteCarrier, runAudit,
      exportDocx: (id) => api.exportConsistencyDocx(id).catch((e) => notify(e.message, "err")),
      statusBadgeClass,
    };
  },
  template: `
    <div class="w-full min-w-0 space-y-4">
      <div class="ca-card p-4 space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="text-sm font-semibold">跨载体参数一致性稽核（支持拖拽与 Ctrl+V 贴图）</h2>
            <p class="text-xs text-slate-500">上传 2~4 份载体自动比对冲突参数；纯文本模型（text_only）上传图片时自动拦截提示。</p>
          </div>
          <div class="flex items-center gap-2 text-xs">
            <input v-model="orderNo" placeholder="单号（如 SHHL260001）" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
            <input v-model="project" placeholder="项目/产品名" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
            <button @click="runAudit" :disabled="running" class="h-8 px-3.5 rounded bg-slate-900 dark:bg-emerald-600 text-white disabled:opacity-40">{{ running ? '稽核中...' : '开始跨载体稽核' }}</button>
          </div>
        </div>

        <!-- 8 大必查维度可勾选胶囊 -->
        <div class="space-y-2 text-xs">
          <div class="font-medium text-slate-600 dark:text-slate-300">必查维度（点击切换勾选）：</div>
          <div class="flex flex-wrap gap-1.5">
            <button v-for="d in dimensions" :key="d.key" @click="toggleDim(d.key)" class="ca-pill" :class="{ active: selectedDims.includes(d.key) }">
              {{ d.label }}
            </button>
          </div>
          <input v-model="customFieldInput" placeholder="自定义增补维度（逗号分隔，如：轮胎气压, 包装语言）" class="w-full h-8 px-3 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
        </div>

        <!-- 4 份载体卡片 -->
        <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3 text-xs">
          <div v-for="c in carriers" :key="c.role" class="ca-dropzone p-3 space-y-2" @dragover="dropFor(c).onDragover" @drop="dropFor(c).onDrop" @paste="onPasteCarrier(c, $event)">
            <div class="flex items-center justify-between gap-2">
              <span class="font-medium">{{ c.label }}</span>
              <label class="px-2 py-0.5 rounded border border-slate-300 dark:border-slate-700 cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800">
                上传文件<input type="file" class="hidden" @change="uploadToCarrier(c, $event.target.files)" />
              </label>
            </div>
            <div v-if="c.file_name" class="flex items-center justify-between text-emerald-700 dark:text-emerald-300 bg-emerald-50/70 dark:bg-emerald-950/30 px-2 py-1 rounded">
              <span class="truncate">{{ c.file_name }}</span>
              <div class="flex gap-1.5 shrink-0">
                <button v-if="c.file_name.toLowerCase().endsWith('.pdf')" @click="ctx.openPdfDrawer({ fileId: c.file_id, pageNo: 1, title: c.file_name })" class="underline">卡尺</button>
                <button @click="c.file_id = ''; c.file_name = ''" class="text-rose-500">移除</button>
              </div>
            </div>
            <textarea v-model="c.manual_text" rows="2" placeholder="或直接粘贴该载体关键参数文本 / 在此处 Ctrl+V 粘贴截图..." class="w-full p-2 rounded border border-slate-200 dark:border-slate-800 bg-transparent"></textarea>
          </div>
        </div>
      </div>

      <!-- 稽核结果 -->
      <div v-if="store.activeConsistency" class="ca-card w-full min-w-0 p-4 space-y-3 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="font-semibold text-sm">
            稽核结论：冲突 {{ store.activeConsistency.conflict_count }} · 缺失 {{ store.activeConsistency.partial_count }} · 一致 {{ store.activeConsistency.match_count }}
          </div>
          <div class="flex items-center gap-2">
            <select v-model="statusFilter" class="h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
              <option value="all">全部维度</option><option value="CONFLICT">仅看冲突</option><option value="PARTIAL">仅看缺失</option><option value="MATCH">一致</option>
            </select>
            <button @click="exportDocx(store.activeConsistency.id)" class="h-7 px-3 rounded bg-slate-900 dark:bg-emerald-600 text-white">导出 Word</button>
          </div>
        </div>
        <div v-for="(r, idx) in filteredRows" :key="idx" class="p-3 rounded-lg border border-slate-200 dark:border-slate-800 space-y-1.5">
          <div class="flex items-center justify-between">
            <span class="font-semibold">{{ r.dimension }}</span>
            <span class="px-2 py-0.5 rounded font-medium" :class="statusBadgeClass(r.status)">{{ r.status }}</span>
          </div>
          <div class="flex flex-wrap gap-2">
            <span v-for="(v, vi) in (r.values || [])" :key="vi" class="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800">
              <b>{{ v.role }}</b>: {{ v.value }} <span class="text-slate-400">{{ v.location }}</span>
            </span>
          </div>
          <div class="text-slate-600 dark:text-slate-300">{{ r.analysis }}</div>
        </div>
      </div>
    </div>
  `,
};
