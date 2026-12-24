import * as api from "/modules/lab_report/web/api.js";
import { notify, refreshReports, store } from "/modules/lab_report/web/store.js";

const { ref, computed } = window.Vue;

export default {
  name: "LabReportDataEditor",
  setup() {
    const saving = ref(false);
    const exporting = ref(false);
    const verdict = ref(null);
    const clauseFilter = ref("");

    const rows = computed(() => {
      const list = (store.activeSchema?.rows || []).filter((r) => r.row_type === "clause");
      const q = clauseFilter.value.trim().toLowerCase();
      if (!q) return list;
      return list.filter((r) => `${r.clause_key || ""} ${r.clause || ""} ${r.requirement || ""}`.toLowerCase().includes(q));
    });

    const getClauseEntry = (key) => {
      if (!store.activeReport.clause_results[key]) {
        store.activeReport.clause_results[key] = { result: "Pass", confirmed: true, see_note: false, reason: "" };
      }
      return store.activeReport.clause_results[key];
    };

    const payloadFromActive = () => ({
      order_no: store.activeReport.order_no || store.activeReport.report_no || "",
      report_no: store.activeReport.report_no || store.activeReport.order_no || "",
      sample_model: store.activeReport.sample_model || "",
      section_no: store.activeReport.section_no || "1",
      sample: store.activeReport.sample || {},
      clause_results: store.activeReport.clause_results || {},
      standards_data: [
        {
          standard_id: store.activeReport.standard_id,
          sample: store.activeReport.sample || {},
          clause_results: store.activeReport.clause_results || {},
        },
      ],
    });

    const save = async () => {
      if (!store.activeReport) return;
      saving.value = true;
      try {
        store.activeReport = await api.updateReport(store.activeReport.id, payloadFromActive());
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

    return { store, rows, clauseFilter, saving, exporting, verdict, getClauseEntry, save, exportDocx, loadVerdict };
  },
  template: `
    <div v-if="!store.activeReport" class="lr-card p-10 text-center text-sm text-slate-500">
      请先在「报告项目」中创建或打开一份报告。
    </div>
    <div v-else class="space-y-4">
      <div class="lr-card p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div class="flex flex-wrap items-center gap-2">
          <input v-model="store.activeReport.order_no" placeholder="统一单号" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent font-mono" />
          <input v-model="store.activeReport.sample_model" placeholder="样品型号" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
          <span class="px-2 py-1 rounded bg-slate-100 dark:bg-slate-800">{{ store.activeSchema?.short_code || store.activeReport.standard_id }}</span>
        </div>
        <div class="flex flex-wrap gap-2">
          <button @click="loadVerdict" class="h-8 px-3 rounded border border-emerald-400 text-emerald-700 dark:text-emerald-300">查看本单合规核查结论</button>
          <button @click="save" :disabled="saving" class="h-8 px-3 rounded border border-slate-300 dark:border-slate-700">{{ saving ? '保存中...' : '保存草稿' }}</button>
          <button @click="exportDocx" :disabled="exporting" class="h-8 px-3.5 rounded bg-slate-900 dark:bg-emerald-600 text-white font-medium">{{ exporting ? '导出中...' : '导出 Word (.docx)' }}</button>
        </div>
      </div>

      <!-- 跨模块只读合规核查结论 -->
      <div v-if="verdict" class="lr-card p-3.5 text-xs space-y-1 border-emerald-300 dark:border-emerald-900">
        <div class="flex items-center justify-between">
          <span class="font-semibold">只读合规结论（单号：{{ verdict.order_no }}）· 判定：{{ verdict.verdict }}</span>
          <button @click="verdict = null" class="text-slate-400">收起</button>
        </div>
        <div v-if="verdict.latest_audit" class="text-slate-600 dark:text-slate-300">
          说明书/标签核查：第 {{ verdict.latest_audit.round }} 轮 · PASS {{ verdict.latest_audit.pass_count }} / FAIL {{ verdict.latest_audit.fail_count }} / PARTIAL {{ verdict.latest_audit.partial_count }}
        </div>
        <div v-else class="text-slate-500">该单号下暂无说明书/标签核查记录。</div>
        <div v-if="verdict.latest_consistency" class="text-slate-600 dark:text-slate-300">
          跨载体一致性：冲突 {{ verdict.latest_consistency.conflict_count }} · 缺失 {{ verdict.latest_consistency.partial_count }} · 一致 {{ verdict.latest_consistency.match_count }}
        </div>
      </div>

      <!-- 条款结果录入表格 -->
      <div class="lr-card overflow-hidden">
        <div class="px-4 py-2.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2 text-xs">
          <span class="font-medium">条款实测结果（共 {{ rows.length }} 条）</span>
          <input v-model="clauseFilter" placeholder="筛选条款号/标题..." class="h-7 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
        </div>
        <div class="max-h-[520px] overflow-auto">
          <table class="w-full text-xs">
            <thead class="bg-slate-50 dark:bg-slate-800/60 text-slate-500 sticky top-0">
              <tr>
                <th class="px-3 py-2 text-left w-28">条款</th>
                <th class="px-3 py-2 text-left">测试要求</th>
                <th class="px-3 py-2 text-left w-32">判定结果</th>
                <th class="px-3 py-2 text-center w-16">已确认</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
              <tr v-for="r in rows" :key="r.key || r.clause_key || r.clause">
                <td class="px-3 py-2 font-mono">{{ r.clause || r.clause_key || r.key }}</td>
                <td class="px-3 py-2">{{ r.requirement || r.title || r.text || '—' }}</td>
                <td class="px-3 py-2">
                  <select v-model="getClauseEntry(r.key || r.clause_key || r.clause).result" class="h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
                    <option value="Pass">Pass</option>
                    <option value="Fail">Fail</option>
                    <option value="N/A">N/A</option>
                    <option value="-">-</option>
                  </select>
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
