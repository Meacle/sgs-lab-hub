import * as api from "/modules/lab_report/web/api.js";
import { notify, openReport, refreshReports, store } from "/modules/lab_report/web/store.js";

const { ref, reactive, onMounted, onBeforeUnmount } = window.Vue;

export default {
  name: "LabReportProjectList",
  setup() {
    const search = ref("");
    const creating = ref(false);
    const form = reactive({
      order_no: "",
      report_no: "",
      sample_model: "",
      selectedStandardIds: ["en_iso_20957_1_2024"],
      section_no: "1",
    });

    const syncFromActiveOrder = (order) => {
      if (!order || !order.order_no) return;
      form.order_no = order.order_no;
      if (order.product_name) form.sample_model = order.product_name;
    };
    const onOrderChanged = (e) => syncFromActiveOrder(e?.detail?.activeOrder);

    onMounted(() => {
      syncFromActiveOrder(window.HubState?.activeOrder);
      window.addEventListener("hub:order-changed", onOrderChanged);
    });
    onBeforeUnmount(() => {
      window.removeEventListener("hub:order-changed", onOrderChanged);
    });

    const toggleStandard = (schemaId) => {
      const idx = form.selectedStandardIds.indexOf(schemaId);
      if (idx >= 0) {
        if (form.selectedStandardIds.length > 1) form.selectedStandardIds.splice(idx, 1);
      } else {
        form.selectedStandardIds.push(schemaId);
      }
    };

    const create = async () => {
      if (!form.selectedStandardIds.length) {
        notify("请至少选择一份报告标准模板", "err");
        return;
      }
      creating.value = true;
      try {
        const rep = await api.createReport({
          order_no: form.order_no.trim() || form.report_no.trim(),
          report_no: form.report_no.trim() || form.order_no.trim(),
          sample_model: form.sample_model.trim(),
          standard_id: form.selectedStandardIds[0],
          standard_ids: [...form.selectedStandardIds],
          section_no: form.section_no.trim() || "1",
        });
        notify(
          form.selectedStandardIds.length > 1
            ? `已创建 ${form.selectedStandardIds.length} 标准联合报告并同步单号中心`
            : "报告项目已创建并同步单号中心"
        );
        await refreshReports();
        await openReport(rep.id);
      } catch (err) {
        notify(err.message || "创建报告失败", "err");
      } finally {
        creating.value = false;
      }
    };

    const dup = async (id) => {
      try {
        await api.duplicateReport(id);
        notify("已复制草稿");
        await refreshReports(search.value);
      } catch (err) {
        notify(err.message, "err");
      }
    };

    const del = async (id) => {
      if (!confirm("确定删除该报告项目？")) return;
      try {
        await api.deleteReport(id);
        if (store.activeReport?.id === id) {
          store.activeReport = null;
          store.activeSchema = null;
        }
        notify("已删除");
        await refreshReports(search.value);
      } catch (err) {
        notify(err.message, "err");
      }
    };

    const formatStds = (r) => {
      const list = Array.isArray(r.standards_data) ? r.standards_data : [];
      if (list.length > 1) return list.map((x) => x.standard_id).join(" + ");
      return r.standard_id;
    };

    return { store, search, creating, form, toggleStandard, create, openReport, dup, del, refreshReports, formatStds };
  },
  template: `
    <div class="space-y-4">
      <div class="lr-card p-4 space-y-3">
        <div>
          <h2 class="text-sm font-semibold">新建测试报告项目（支持多标准联合选单 · 自动联动当前工作单号）</h2>
          <p class="text-xs text-slate-500 dark:text-slate-400 mt-0.5">可勾选 1 份或多份标准合并生成同一份 Word 测试报告。</p>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-4 gap-2 text-xs">
          <input v-model="form.order_no" data-testid="report-order-no-input" placeholder="统一单号 (如 SHHL260001)" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100" />
          <input v-model="form.sample_model" data-testid="report-model-input" placeholder="样品型号/名称" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100" />
          <input v-model="form.section_no" placeholder="章节号 (默认 1)" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100" />
          <button @click="create" :disabled="creating" class="h-8 px-3 rounded sgs-btn-primary font-medium disabled:opacity-40">
            {{ creating ? '创建中...' : ('创建报告项目' + (form.selectedStandardIds.length > 1 ? ' (' + form.selectedStandardIds.length + ' 标联合)' : '')) }}
          </button>
        </div>
        <div class="flex flex-wrap items-center gap-1.5 text-xs pt-1">
          <span class="text-slate-500 dark:text-slate-400 mr-1">选择标准模板（可多选）：</span>
          <button v-for="s in store.standards" :key="s.schema_id" type="button" @click="toggleStandard(s.schema_id)"
            class="px-2.5 py-1 rounded-full border transition"
            :class="form.selectedStandardIds.includes(s.schema_id)
              ? 'bg-slate-900 text-white border-slate-900 dark:bg-emerald-600 dark:border-emerald-600 font-medium'
              : 'border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800'">
            {{ s.short_code || s.code }}
          </button>
        </div>
      </div>

      <div class="lr-card overflow-hidden">
        <div class="px-4 py-3 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2 text-xs">
          <span class="font-medium">报告项目列表 ({{ store.reports.length }})</span>
          <input v-model="search" @input="refreshReports(search)" placeholder="搜索单号/型号/文件名..." class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100" />
        </div>
        <div v-if="!store.reports.length" class="p-8 text-center text-sm text-slate-500 dark:text-slate-400">暂无报告项目，请在上方勾选标准模板创建。</div>
        <table v-else class="w-full text-xs">
          <thead class="bg-slate-50 dark:bg-slate-800/60 text-slate-500 dark:text-slate-400">
            <tr>
              <th class="px-4 py-2 text-left">单号</th>
              <th class="px-4 py-2 text-left">型号</th>
              <th class="px-4 py-2 text-left">选用标准</th>
              <th class="px-4 py-2 text-left">完成度</th>
              <th class="px-4 py-2 text-left">状态 / 导出文件</th>
              <th class="px-4 py-2 text-right">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
            <tr v-for="r in store.reports" :key="r.id">
              <td class="px-4 py-2 font-mono">{{ r.order_no || r.report_no || '—' }}</td>
              <td class="px-4 py-2">{{ r.sample_model || '—' }}</td>
              <td class="px-4 py-2">{{ formatStds(r) }}</td>
              <td class="px-4 py-2">{{ r.summary?.completion_pct ?? 0 }}% ({{ r.summary?.confirmed ?? 0 }}/{{ r.summary?.total ?? 0 }})</td>
              <td class="px-4 py-2 text-slate-500 dark:text-slate-400">{{ r.exported_filename || '草稿' }}</td>
              <td class="px-4 py-2 text-right space-x-1.5 whitespace-nowrap">
                <button @click="openReport(r.id)" class="px-2.5 py-1 rounded sgs-btn-primary">编辑</button>
                <button @click="dup(r.id)" class="px-2 py-1 rounded sgs-btn-secondary">复制</button>
                <button @click="del(r.id)" class="px-2 py-1 rounded sgs-btn-danger">删</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  `,
};
