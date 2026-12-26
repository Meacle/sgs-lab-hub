import * as api from "/modules/lab_report/web/api.js";
import { ensureSchemaLoaded, notify, refreshReports, store } from "/modules/lab_report/web/store.js";

const { ref, computed } = window.Vue;

export default {
  name: "LabReportDataEditor",
  props: { ctx: { type: Object, default: null } },
  setup(props) {
    const saving = ref(false);
    const exporting = ref(false);
    const judging = ref(false);
    const verdict = ref(null);
    const clauseFilter = ref("");
    const rawFiles = ref([]);
    const uploadingRaw = ref(false);

    const stdEntries = computed(() => store.activeReport?.standards_data || []);
    const activeEntry = computed(() => stdEntries.value[store.activeStdIdx] || null);
    const activeSchema = computed(() => {
      const sid = activeEntry.value?.standard_id || store.activeReport?.standard_id;
      return (sid && store.schemasById[sid]) || store.activeSchema || null;
    });

    const rows = computed(() => {
      const list = (activeSchema.value?.rows || []).filter((r) => r.row_type === "clause");
      const q = clauseFilter.value.trim().toLowerCase();
      if (!q) return list;
      return list.filter((r) => `${r.clause_key || ""} ${r.clause || ""} ${r.requirement || ""}`.toLowerCase().includes(q));
    });

    const switchStdTab = async (idx) => {
      store.activeStdIdx = idx;
      const entry = stdEntries.value[idx];
      if (entry?.standard_id) {
        const schema = await ensureSchemaLoaded(entry.standard_id);
        store.activeSchema = schema;
      }
    };

    const getClauseEntry = (key) => {
      const target = activeEntry.value ? activeEntry.value.clause_results : store.activeReport.clause_results;
      if (!target[key]) {
        target[key] = { result: "Pass", confirmed: true, see_note: false, reason: "" };
      }
      return target[key];
    };

    const payloadFromActive = () => {
      const primary = stdEntries.value[0];
      return {
        order_no: store.activeReport.order_no || store.activeReport.report_no || "",
        report_no: store.activeReport.report_no || store.activeReport.order_no || "",
        sample_model: store.activeReport.sample_model || "",
        section_no: store.activeReport.section_no || "1",
        sample: primary ? primary.sample : (store.activeReport.sample || {}),
        clause_results: primary ? primary.clause_results : (store.activeReport.clause_results || {}),
        standards_data: stdEntries.value.length
          ? stdEntries.value
          : [
              {
                standard_id: store.activeReport.standard_id,
                sample: store.activeReport.sample || {},
                clause_results: store.activeReport.clause_results || {},
              },
            ],
      };
    };

    const autoJudge = async () => {
      const entry = activeEntry.value;
      if (!entry) return;
      judging.value = true;
      try {
        const res = await api.previewReport({
          standard_id: entry.standard_id,
          section_no: store.activeReport.section_no || "1",
          sample: entry.sample || {},
        });
        const linkage = res.linkage || {};
        let updated = 0;
        for (const [k, info] of Object.entries(linkage)) {
          if (!entry.clause_results[k]) {
            entry.clause_results[k] = { result: info.result, confirmed: !info.auto, see_note: !!info.see_note, reason: info.reason || "" };
            updated++;
          } else if (info.auto) {
            entry.clause_results[k].result = info.result;
            entry.clause_results[k].reason = info.reason || entry.clause_results[k].reason;
            updated++;
          }
        }
        notify(`已完成自动联动判定（更新 ${updated} 条）`);
      } catch (err) {
        notify(err.message || "自动联动判定失败", "err");
      } finally {
        judging.value = false;
      }
    };

    const uploadRawRecords = async (fileList) => {
      const list = Array.from(fileList || []);
      if (!list.length) return;
      uploadingRaw.value = true;
      const ord = (store.activeReport?.order_no || window.HubState?.activeOrder?.order_no || "").trim();
      try {
        for (const f of list) {
          const fd = new FormData();
          fd.append("file", f);
          fd.append("order_no", ord);
          fd.append("module", "lab_report");
          const res = await fetch("/api/core/files/upload", { method: "POST", body: fd });
          if (!res.ok) throw new Error(`上传失败 (${res.status})`);
          const data = await res.json();
          if (data.file) rawFiles.value.push(data.file);
        }
        notify(`已上传 ${list.length} 份原始记录至共享文件库`);
      } catch (err) {
        notify(err.message || "原始记录上传失败", "err");
      } finally {
        uploadingRaw.value = false;
      }
    };

    const onDropRaw = (e) => {
      e.preventDefault();
      e.stopPropagation();
      uploadRawRecords(e.dataTransfer?.files);
    };

    const save = async () => {
      if (!store.activeReport) return;
      saving.value = true;
      try {
        const updated = await api.updateReport(store.activeReport.id, payloadFromActive());
        store.activeReport = updated;
        notify("报告草稿已保存");
        await refreshReports();
      } catch (err) {
        notify(err.message || "保存失败", "err");
      } finally {
        saving.value = false;
      }
    };

    const exportDocx = async () => {
      if (!store.activeReport) return;
      exporting.value = true;
      try {
        const fname = await api.exportReportDocx(store.activeReport.id, payloadFromActive());
        notify(`已导出 ${fname}`);
        store.activeReport = await api.getReport(store.activeReport.id);
        await refreshReports();
      } catch (err) {
        notify(err.message || "导出 Word 失败", "err");
      } finally {
        exporting.value = false;
      }
    };

    const loadVerdict = async () => {
      const ord = (store.activeReport?.order_no || store.activeReport?.report_no || "").trim();
      if (!ord) {
        notify("请先填写统一单号后再查询合规核查结论", "err");
        return;
      }
      try {
        verdict.value = await api.fetchComplianceVerdict(ord);
        notify("已只读拉取本单合规核查结论");
      } catch (err) {
        notify(err.message || "查询合规结论失败", "err");
      }
    };

    const openPdf = (f) => {
      if (props.ctx && typeof props.ctx.openPdfDrawer === "function") {
        props.ctx.openPdfDrawer({ fileId: f.id, pageNo: 1, title: f.original_name });
      }
    };

    return {
      store, stdEntries, activeEntry, activeSchema, rows, clauseFilter,
      saving, exporting, judging, verdict, rawFiles, uploadingRaw,
      switchStdTab, getClauseEntry, autoJudge, uploadRawRecords, onDropRaw,
      save, exportDocx, loadVerdict, openPdf,
    };
  },
  template: `
    <div v-if="!store.activeReport" class="lr-card p-10 text-center text-sm text-slate-500 dark:text-slate-400">
      请先在「报告项目」中创建或打开一份报告。
    </div>
    <div v-else class="space-y-4">
      <div class="lr-card p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div class="flex flex-wrap items-center gap-2">
          <input v-model="store.activeReport.order_no" placeholder="统一单号" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 font-mono" />
          <input v-model="store.activeReport.sample_model" placeholder="样品型号" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100" />
          <span class="px-2 py-1 rounded bg-slate-100 dark:bg-slate-800 font-medium">{{ activeSchema?.short_code || activeEntry?.standard_id || store.activeReport.standard_id }}</span>
        </div>
        <div class="flex flex-wrap gap-2">
          <button @click="autoJudge" :disabled="judging" class="h-8 px-3 rounded sgs-btn-secondary">{{ judging ? '判定中…' : '自动联动判定' }}</button>
          <button @click="loadVerdict" class="h-8 px-3 rounded border border-emerald-400 text-emerald-700 dark:text-emerald-300">查看本单合规核查结论</button>
          <button @click="save" :disabled="saving" class="h-8 px-3 rounded sgs-btn-secondary">{{ saving ? '保存中...' : '保存草稿' }}</button>
          <button @click="exportDocx" :disabled="exporting" class="h-8 px-3.5 rounded sgs-btn-primary font-medium">{{ exporting ? '导出中...' : '导出 Word (.docx)' }}</button>
        </div>
      </div>

      <!-- 多标准联合切换页签 -->
      <div v-if="stdEntries.length > 1" class="flex flex-wrap gap-1.5 text-xs">
        <button v-for="(entry, idx) in stdEntries" :key="entry.standard_id + '-' + idx" type="button" @click="switchStdTab(idx)"
          class="px-3 py-1.5 rounded-lg border transition"
          :class="store.activeStdIdx === idx ? 'sgs-btn-primary font-medium' : 'sgs-btn-secondary'">
          {{ store.schemasById[entry.standard_id]?.short_code || entry.standard_id }}
        </button>
      </div>

      <!-- 原始记录拖拽导入区 -->
      <div class="lr-card p-3 space-y-2 text-xs">
        <label data-local-dropzone @dragover.prevent.stop @drop="onDropRaw" class="lr-dropzone block p-3 text-center cursor-pointer">
          <div class="font-medium">{{ uploadingRaw ? '上传原始记录中…' : '拖入或点击上传本单原始记录 / Datasheet（PDF / XLSX / DOCX）' }}</div>
          <div class="text-slate-500 dark:text-slate-400 mt-0.5">自动归档至当前单号共享文件库，PDF 可直接拉起电子卡尺核对</div>
          <input type="file" multiple class="hidden" @change="uploadRawRecords($event.target.files)" />
        </label>
        <div v-if="rawFiles.length" class="flex flex-wrap gap-2">
          <div v-for="f in rawFiles" :key="f.id" class="px-2.5 py-1 rounded bg-slate-100 dark:bg-slate-800 flex items-center gap-2">
            <span>{{ f.original_name }}</span>
            <button v-if="f.ext === '.pdf'" type="button" @click="openPdf(f)" class="text-emerald-600 dark:text-emerald-400 underline">卡尺</button>
          </div>
        </div>
      </div>

      <div v-if="verdict" class="lr-card p-3.5 text-xs space-y-1 border-emerald-300 dark:border-emerald-900">
        <div class="flex items-center justify-between">
          <span class="font-semibold">只读合规结论（单号：{{ verdict.order_no }}）· 判定：{{ verdict.verdict }}</span>
          <button @click="verdict = null" class="text-slate-400">收起</button>
        </div>
        <div v-if="verdict.latest_audit" class="text-slate-600 dark:text-slate-300">
          说明书/标签核查：第 {{ verdict.latest_audit.round }} 轮 · PASS {{ verdict.latest_audit.pass_count }} / FAIL {{ verdict.latest_audit.fail_count }} / PARTIAL {{ verdict.latest_audit.partial_count }}
        </div>
        <div v-else class="text-slate-500 dark:text-slate-400">该单号下暂无说明书/标签核查记录。</div>
        <div v-if="verdict.latest_consistency" class="text-slate-600 dark:text-slate-300">
          跨载体一致性：冲突 {{ verdict.latest_consistency.conflict_count }} · 缺失 {{ verdict.latest_consistency.partial_count }} · 一致 {{ verdict.latest_consistency.match_count }}
        </div>
      </div>

      <div class="lr-card overflow-hidden">
        <div class="px-4 py-2.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2 text-xs">
          <span class="font-medium">条款实测结果与判定（共 {{ rows.length }} 条）</span>
          <input v-model="clauseFilter" placeholder="筛选条款号/标题..." class="h-7 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100" />
        </div>
        <div class="max-h-[520px] overflow-auto">
          <table class="w-full text-xs">
            <thead class="bg-slate-50 dark:bg-slate-800/60 text-slate-500 dark:text-slate-400 sticky top-0">
              <tr>
                <th class="px-3 py-2 text-left w-24">条款</th>
                <th class="px-3 py-2 text-left">测试要求</th>
                <th class="px-3 py-2 text-left w-28">判定结果</th>
                <th class="px-3 py-2 text-left w-56">实测数据 / 备注</th>
                <th class="px-3 py-2 text-center w-16">附注</th>
                <th class="px-3 py-2 text-center w-16">确认</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
              <tr v-for="r in rows" :key="r.key || r.clause_key || r.clause">
                <td class="px-3 py-2 font-mono">{{ r.clause || r.clause_key || r.key }}</td>
                <td class="px-3 py-2">{{ r.requirement || r.title || r.text || '—' }}</td>
                <td class="px-3 py-2">
                  <select v-model="getClauseEntry(r.key || r.clause_key || r.clause).result" class="h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100">
                    <option value="Pass">Pass</option>
                    <option value="Fail">Fail</option>
                    <option value="N/A">N/A</option>
                    <option value="-">-</option>
                  </select>
                </td>
                <td class="px-3 py-2">
                  <input v-model="getClauseEntry(r.key || r.clause_key || r.clause).reason" placeholder="实测值 / 判定说明..." class="w-full h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100" />
                </td>
                <td class="px-3 py-2 text-center">
                  <input type="checkbox" v-model="getClauseEntry(r.key || r.clause_key || r.clause).see_note" />
                </td>
                <td class="px-3 py-2 text-center">
                  <input type="checkbox" v-model="getClauseEntry(r.key || r.clause_key || r.clause).confirmed" />
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `,
};
