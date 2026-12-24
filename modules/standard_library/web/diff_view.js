import * as api from "/modules/standard_library/web/api.js";
import AiPanel from "/modules/standard_library/web/ai_panel.js";
import DiffTable from "/modules/standard_library/web/diff_table.js";
import { notify, refreshComparisons, refreshDocuments, store } from "/modules/standard_library/web/store.js";
import { makeDropHandlers } from "/modules/standard_library/web/util.js";

const { ref } = window.Vue;

export default {
  name: "StandardLibraryDiffView",
  components: { AiPanel, DiffTable },
  setup() {
    const mode = ref("doc"); // doc | excel
    const oldFile = ref(null);
    const newFile = ref(null);
    const busy = ref(false);
    const inspectData = ref(null);
    const sheetConfigs = ref([]);

    const onPickOld = (files) => { if (files[0]) oldFile.value = files[0]; };
    const onPickNew = (files) => { if (files[0]) newFile.value = files[0]; };
    const oldDrop = makeDropHandlers(onPickOld);
    const newDrop = makeDropHandlers(onPickNew);

    const doInspect = async () => {
      if (!oldFile.value || !newFile.value) {
        notify("请同时选择旧版与新版文件", "err");
        return;
      }
      busy.value = true;
      inspectData.value = null;
      try {
        if (mode.value === "doc") {
          inspectData.value = await api.inspectDocFiles(oldFile.value, newFile.value);
          notify("标准文档预检完成，点击开始比对");
        } else {
          const res = await api.inspectExcelFiles(oldFile.value, newFile.value);
          inspectData.value = res;
          sheetConfigs.value = (res.sheet_matches || []).map((m) => ({
            enabled: m.matched !== false,
            old_sheet: m.old_sheet || "",
            new_sheet: m.new_sheet || "",
            label: m.label || m.new_sheet || m.old_sheet || "",
            key_columns: m.recommended_keys || [],
            category_column: "",
            ignore_columns: [],
          }));
          notify("Excel 预检完成，可勾选工作表后开始比对");
        }
      } catch (err) {
        notify(err.message || "预检失败", "err");
      } finally {
        busy.value = false;
      }
    };

    const doCompare = async () => {
      if (!inspectData.value?.session_id) return;
      busy.value = true;
      try {
        const res =
          mode.value === "doc"
            ? await api.runDocCompare({ session_id: inspectData.value.session_id })
            : await api.runExcelCompare({ session_id: inspectData.value.session_id, sheet_configs: sheetConfigs.value });
        store.activeComparison = res;
        notify("版本对比已完成");
        await refreshComparisons();
      } catch (err) {
        notify(err.message || "对比失败", "err");
      } finally {
        busy.value = false;
      }
    };

    const reloadActive = async () => {
      if (!store.activeComparison?.id) return;
      store.activeComparison = await api.fetchComparison(store.activeComparison.id);
    };

    const archiveActive = async () => {
      if (!store.activeComparison?.id) return;
      try {
        await api.archiveComparison(store.activeComparison.id);
        notify("已归档入标准库");
        await refreshDocuments();
      } catch (err) {
        notify(err.message || "归档失败", "err");
      }
    };

    const exportXlsx = () => api.exportComparisonExcel(store.activeComparison.id).catch((e) => notify(e.message, "err"));
    const exportDocx = () => api.exportComparisonWord(store.activeComparison.id).catch((e) => notify(e.message, "err"));

    return {
      store, mode, oldFile, newFile, busy, inspectData, sheetConfigs, oldDrop, newDrop,
      onPickOld, onPickNew, doInspect, doCompare, reloadActive, archiveActive, exportXlsx, exportDocx,
    };
  },
  template: `
    <div class="w-full min-w-0 space-y-4">
      <div class="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex gap-1.5 text-xs">
            <button @click="mode = 'doc'; inspectData = null" class="px-3 py-1.5 rounded-lg" :class="mode === 'doc' ? 'bg-slate-900 text-white dark:bg-emerald-600' : 'border border-slate-300 dark:border-slate-700'">标准文档 (PDF/DOCX)</button>
            <button @click="mode = 'excel'; inspectData = null" class="px-3 py-1.5 rounded-lg" :class="mode === 'excel' ? 'bg-slate-900 text-white dark:bg-emerald-600' : 'border border-slate-300 dark:border-slate-700'">Excel Protocol</button>
          </div>
          <div class="flex gap-2 text-xs">
            <button @click="doInspect" :disabled="busy || !oldFile || !newFile" class="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 disabled:opacity-40">{{ busy ? '处理中...' : '1. 预检文件' }}</button>
            <button @click="doCompare" :disabled="busy || !inspectData" class="px-3 py-1.5 rounded-lg bg-slate-900 dark:bg-emerald-600 text-white disabled:opacity-40">2. 开始对比</button>
          </div>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs sl-fluid-grid">
          <label data-local-dropzone @dragover="oldDrop.onDragover" @drop="oldDrop.onDrop" class="border-2 border-dashed border-slate-300 dark:border-slate-700 rounded-lg p-4 text-center cursor-pointer hover:border-emerald-500">
            <div class="font-medium">旧版本 (Baseline)</div>
            <div class="text-slate-500 mt-1">{{ oldFile ? oldFile.name : '点击选择或拖入文件' }}</div>
            <input type="file" class="hidden" :accept="mode === 'doc' ? '.pdf,.docx' : '.xlsx,.xlsm'" @change="onPickOld($event.target.files)" />
          </label>
          <label data-local-dropzone @dragover="newDrop.onDragover" @drop="newDrop.onDrop" class="border-2 border-dashed border-slate-300 dark:border-slate-700 rounded-lg p-4 text-center cursor-pointer hover:border-emerald-500">
            <div class="font-medium">新版本 (Target)</div>
            <div class="text-slate-500 mt-1">{{ newFile ? newFile.name : '点击选择或拖入文件' }}</div>
            <input type="file" class="hidden" :accept="mode === 'doc' ? '.pdf,.docx' : '.xlsx,.xlsm'" @change="onPickNew($event.target.files)" />
          </label>
        </div>

        <div v-if="mode === 'excel' && sheetConfigs.length" class="flex flex-wrap gap-2 text-xs">
          <label v-for="(sc, i) in sheetConfigs" :key="i" class="px-2 py-1 rounded border border-slate-200 dark:border-slate-700 flex items-center gap-1.5">
            <input type="checkbox" v-model="sc.enabled" /><span>{{ sc.old_sheet || '无' }} → {{ sc.new_sheet || '无' }}</span>
          </label>
        </div>
      </div>

      <template v-if="store.activeComparison">
        <div class="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
          <div>
            <div class="font-semibold text-sm">{{ store.activeComparison.old_filename }} → {{ store.activeComparison.new_filename }}</div>
            <div class="text-slate-500 mt-0.5">模式：{{ store.activeComparison.mode === 'doc' ? '标准文档' : 'Excel Protocol' }} · ID: {{ store.activeComparison.id }}</div>
          </div>
          <div class="flex flex-wrap gap-2">
            <button @click="exportXlsx" class="px-3 py-1.5 rounded border border-slate-300 dark:border-slate-700">导出 Excel</button>
            <button @click="exportDocx" class="px-3 py-1.5 rounded border border-slate-300 dark:border-slate-700">导出 Word</button>
            <button @click="archiveActive" class="px-3 py-1.5 rounded bg-emerald-600 text-white">归档至标准库</button>
          </div>
        </div>
        <AiPanel :comparison="store.activeComparison" @updated="reloadActive" />
        <DiffTable :comparison="store.activeComparison" @review-saved="reloadActive" />
      </template>
    </div>
  `,
};
