import * as api from "/modules/lab_report/web/api.js";
import { notify, openReport, refreshReports, store } from "/modules/lab_report/web/store.js";

const { ref, reactive } = window.Vue;

export default {
  name: "LabReportProjectList",
  setup() {
    const search = ref("");
    const creating = ref(false);
    const form = reactive({
      order_no: "",
      report_no: "",
      sample_model: "",
      standard_id: "en_iso_20957_1_2024",
      section_no: "1",
    });

    const create = async () => {
      if (!form.standard_id) return;
      creating.value = true;
      try {
        const rep = await api.createReport({
          order_no: form.order_no.trim() || form.report_no.trim(),
          report_no: form.report_no.trim() || form.order_no.trim(),
          sample_model: form.sample_model.trim(),
          standard_id: form.standard_id,
          section_no: form.section_no.trim() || "1",
        });
        notify("报告项目已创建并同步单号中心");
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

    return { store, search, creating, form, create, openReport, dup, del, refreshReports };
  },
  template: `
    <div class="space-y-4">
      <div class="lr-card p-4 space-y-3">
        <div>
          <h2 class="text-sm font-semibold">新建测试报告项目（自动关联单号中心）</h2>
          <p class="text-xs text-slate-500 mt-0.5">内置 16 CFR 1512、EN ISO 20957-1:2024、EN ISO 20957-4:2016 等多标准模板。</p>
        </div>
        <div class="grid grid-cols-1 md:grid-cols-5 gap-2 text-xs">
          <input v-model="form.order_no" placeholder="统一单号 (如 SHHL260001)" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
          <input v-model="form.sample_model" placeholder="样品型号/名称" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
          <select v-model="form.standard_id" class="h-8 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
            <option v-for="s in store.standards" :key="s.schema_id" :value="s.schema_id">{{ s.short_code || s.code }} · {{ s.name }}</option>
          </select>
          <input v-model="form.section_no" placeholder="章节号 (默认 1)" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
          <button @click="create" :disabled="creating" class="h-8 px-3 rounded bg-slate-900 dark:bg-emerald-600 text-white font-medium disabled:opacity-40">
            {{ creating ? '创建中...' : '创建报告项目' }}
          </button>
        </div>
      </div>

      <div class="lr-card overflow-hidden">
        <div class="px-4 py-3 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2 text-xs">
          <span class="font-medium">报告项目列表 ({{ store.reports.length }})</span>
          <input v-model="search" @input="refreshReports(search)" placeholder="搜索单号/型号/文件名..." class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
        </div>
        <div v-if="!store.reports.length" class="p-8 text-center text-sm text-slate-500">暂无报告项目，请在上方选择标准模板创建。</div>
        <table v-else class="w-full text-xs">
          <thead class="bg-slate-50 dark:bg-slate-800/60 text-slate-500">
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
              <td class="px-4 py-2">{{ r.standard_id }}</td>
              <td class="px-4 py-2">{{ r.summary?.completion_pct ?? 0 }}% ({{ r.summary?.confirmed ?? 0 }}/{{ r.summary?.total ?? 0 }})</td>
              <td class="px-4 py-2 text-slate-500">{{ r.exported_filename || '草稿' }}</td>
              <td class="px-4 py-2 text-right space-x-1.5 whitespace-nowrap">
                <button @click="openReport(r.id)" class="px-2.5 py-1 rounded bg-slate-900 dark:bg-emerald-600 text-white">编辑</button>
                <button @click="dup(r.id)" class="px-2 py-1 rounded border border-slate-300 dark:border-slate-700">复制</button>
                <button @click="del(r.id)" class="px-2 py-1 rounded border border-rose-300 text-rose-600">删</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  `,
};
