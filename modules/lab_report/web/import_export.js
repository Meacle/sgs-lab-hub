import * as api from "/modules/lab_report/web/api.js";
import { notify, refreshStandards } from "/modules/lab_report/web/store.js";

const { ref } = window.Vue;

export default {
  name: "LabReportImportExport",
  setup() {
    const scanning = ref(false);
    const generating = ref(false);
    const session = ref(null);
    const selectedIdx = ref(0);
    const useLlm = ref(false);
    const datasheetFile = ref(null);
    const generated = ref(null);

    const handleScan = async (files) => {
      const f = files?.[0];
      if (!f) return;
      scanning.value = true;
      session.value = null;
      generated.value = null;
      try {
        session.value = await api.scanImportReport(f);
        selectedIdx.value = 0;
        notify(`识别到 ${session.value.blocks?.length || 0} 个标准区块`);
      } catch (err) {
        notify(err.message || "扫描参考报告失败", "err");
      } finally {
        scanning.value = false;
      }
    };

    const onDropScan = (e) => {
      e.preventDefault();
      e.stopPropagation();
      handleScan(e.dataTransfer?.files);
    };

    const onGenerate = async () => {
      if (!session.value) return;
      generating.value = true;
      try {
        generated.value = await api.generateImportedSchema({
          sessionId: session.value.session_id,
          blockIndex: selectedIdx.value,
          useLlm: useLlm.value,
          datasheet: datasheetFile.value,
        });
        notify("模板 Schema 生成成功，可点击保存入库");
      } catch (err) {
        notify(err.message || "生成失败", "err");
      } finally {
        generating.value = false;
      }
    };

    const onSaveSchema = async () => {
      if (!generated.value?.schema) return;
      try {
        await api.saveSchema(generated.value.schema);
        notify("新标准模板已保存到模块资产库");
        await refreshStandards();
      } catch (err) {
        notify(err.message || "保存失败", "err");
      }
    };

    return {
      scanning, generating, session, selectedIdx, useLlm, datasheetFile, generated,
      handleScan, onDropScan, onGenerate, onSaveSchema,
    };
  },
  template: `
    <div class="lr-card p-5 space-y-4 text-xs">
      <div>
        <h2 class="text-sm font-semibold">参考报告导入向导（.docx + 可选 Datasheet）</h2>
        <p class="text-xs text-slate-500 mt-0.5">拖入历史 Word 报告自动切片生成母版与 Schema JSON（资产隔离存放于 modules/lab_report/assets/）。</p>
      </div>

      <label data-local-dropzone @dragover.prevent.stop @drop="onDropScan" class="lr-dropzone block p-6 text-center cursor-pointer">
        <div class="font-medium">{{ scanning ? '正在扫描参考报告...' : '拖入或点击选择参考测试报告 (.docx)' }}</div>
        <div class="text-slate-500 mt-1">支持从单份多标准报告中拆出独立标准区块</div>
        <input type="file" accept=".docx" class="hidden" @change="handleScan($event.target.files)" />
      </label>

      <div v-if="session?.blocks?.length" class="space-y-3">
        <div class="font-medium">已识别区块（选择目标区块生成模板）：</div>
        <select v-model.number="selectedIdx" class="w-full h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
          <option v-for="b in session.blocks" :key="b.block_index" :value="b.block_index">
            #{{ b.block_index + 1 }} {{ b.full_title || b.code }} ({{ b.scorable_count }} 条款)
          </option>
        </select>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <label class="flex items-center gap-1.5"><input type="checkbox" v-model="useLlm" />使用顶栏模型辅助补全联动规则</label>
          <button @click="onGenerate" :disabled="generating" class="px-3.5 py-1.5 rounded bg-slate-900 dark:bg-emerald-600 text-white disabled:opacity-40">
            {{ generating ? '生成中...' : '生成母版与 Schema' }}
          </button>
        </div>
      </div>

      <div v-if="generated?.schema" class="p-3 rounded-lg bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900 flex items-center justify-between">
        <span>已生成 <b>{{ generated.schema.code }}</b>（{{ generated.mode }}）· 母版 {{ generated.master_bytes }} 字节</span>
        <button @click="onSaveSchema" class="px-3 py-1 rounded bg-emerald-600 text-white">保存到模板库</button>
      </div>
    </div>
  `,
};
