import * as api from "/modules/compliance_audit/web/api.js";
import { notify, refreshRules, store } from "/modules/compliance_audit/web/store.js";
import { makeDropHandlers } from "/modules/compliance_audit/web/util.js";

const { reactive, onMounted } = window.Vue;

export default {
  name: "ComplianceRulesView",
  setup() {
    const ruleForm = reactive({
      id: null,
      standard_name: "*",
      category: "all",
      clause_pattern: "",
      ai_misjudgment: "",
      lab_rule: "",
      expected_tendency: "GUIDANCE",
      enabled: true,
    });

    const resetRuleForm = () => {
      Object.assign(ruleForm, {
        id: null,
        standard_name: "*",
        category: "all",
        clause_pattern: "",
        ai_misjudgment: "",
        lab_rule: "",
        expected_tendency: "GUIDANCE",
        enabled: true,
      });
    };

    const saveRule = async () => {
      if (!ruleForm.lab_rule.trim()) {
        notify("请填写实验室判标尺度", "err");
        return;
      }
      try {
        await api.saveFeedbackRule({ ...ruleForm }, ruleForm.id);
        notify(ruleForm.id ? "判标经验规则已更新" : "判标经验规则已保存");
        resetRuleForm();
        await refreshRules();
      } catch (err) {
        notify(err.message || "保存判标经验失败", "err");
      }
    };

    const editRule = (r) => {
      Object.assign(ruleForm, {
        id: r.id,
        standard_name: r.standard_name || "*",
        category: r.category || "all",
        clause_pattern: r.clause_pattern || "",
        ai_misjudgment: r.ai_misjudgment || "",
        lab_rule: r.lab_rule || "",
        expected_tendency: r.expected_tendency || "GUIDANCE",
        enabled: r.enabled !== false,
      });
      document.getElementById("ca-rule-form")?.scrollIntoView({ behavior: "smooth", block: "start" });
    };

    const toggleRule = async (r) => {
      try {
        await api.toggleFeedbackRule(r.id);
        await refreshRules();
      } catch (err) {
        notify(err.message || "切换启用状态失败", "err");
      }
    };

    const removeRule = async (id) => {
      if (!confirm("确定删除这条判标经验规则？")) return;
      try {
        await api.deleteFeedbackRule(id);
        notify("已删除判标经验规则");
        await refreshRules();
      } catch (err) {
        notify(err.message || "删除失败", "err");
      }
    };

    const handleRuleImport = async (files) => {
      if (!files[0]) return;
      try {
        const res = await api.importFeedbackRules(files[0]);
        notify(`已导入 ${res.count} 条判标经验规则`);
        await refreshRules();
      } catch (err) {
        notify(err.message || "导入失败", "err");
      }
    };

    const ruleDrop = makeDropHandlers(handleRuleImport);
    const categoryLabel = (c) => (c === "manual" ? "说明书" : c === "label" ? "标签" : "通用");

    onMounted(() => refreshRules());

    return {
      store, ruleForm, ruleDrop, saveRule, resetRuleForm, editRule, toggleRule, removeRule,
      handleRuleImport, categoryLabel,
      exportRules: () => api.exportFeedbackRules().catch((e) => notify(e.message || "导出失败", "err")),
    };
  },
  template: `
    <div class="w-full min-w-0 space-y-4">
      <div class="p-4 rounded-xl bg-emerald-50/70 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-900 space-y-1">
        <h2 class="text-base font-semibold text-slate-900 dark:text-slate-100">判标经验库</h2>
        <p class="text-sm text-slate-700 dark:text-slate-200">记录实验室人工改判过的判标尺度，AI 下次审同一标准会自动遵守，避免重复误报</p>
        <p class="text-xs text-slate-500">启用后的经验会自动作为 Few-Shot 规则注入合规核查 Prompt。</p>
      </div>

      <section id="ca-rule-form" class="ca-card w-full min-w-0 p-5 space-y-4 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-sm font-semibold">{{ ruleForm.id ? '编辑判标经验规则' : '新增判标经验规则' }}</h3>
          <div class="flex items-center gap-2">
            <button @click="exportRules" class="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700">导出 JSON</button>
            <label @dragover="ruleDrop.onDragover" @drop="ruleDrop.onDrop" class="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800">
              导入 JSON（可拖入）<input type="file" accept=".json" class="hidden" @change="handleRuleImport($event.target.files)" />
            </label>
          </div>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          <label class="space-y-1.5 block">
            <span class="font-medium text-slate-600 dark:text-slate-300">适用标准（* 表示全部通用）</span>
            <input v-model="ruleForm.standard_name" placeholder="如 EN 71-1:2024 或 *" class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent" />
          </label>
          <label class="space-y-1.5 block">
            <span class="font-medium text-slate-600 dark:text-slate-300">类别</span>
            <select v-model="ruleForm.category" class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
              <option value="all">通用（说明书 + 标签）</option>
              <option value="manual">说明书 manual</option>
              <option value="label">标签 label</option>
            </select>
          </label>
          <label class="space-y-1.5 block">
            <span class="font-medium text-slate-600 dark:text-slate-300">条款关键词 / 特征（如 4.2）</span>
            <input v-model="ruleForm.clause_pattern" placeholder="留空表示该标准下全部条款" class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent" />
          </label>
          <label class="space-y-1.5 block">
            <span class="font-medium text-slate-600 dark:text-slate-300">判标倾向</span>
            <select v-model="ruleForm.expected_tendency" class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
              <option value="GUIDANCE">GUIDANCE（尺度参考）</option>
              <option value="PASS">偏向 PASS</option>
              <option value="PARTIAL">偏向 PARTIAL</option>
              <option value="FAIL">偏向 FAIL</option>
              <option value="NA">偏向 NA</option>
            </select>
          </label>
          <label class="md:col-span-2 space-y-1.5 block">
            <span class="font-medium text-slate-600 dark:text-slate-300">AI 曾出现的误判点（选填）</span>
            <input v-model="ruleForm.ai_misjudgment" placeholder="记录 AI 原本怎么判错，便于模型对照避坑" class="w-full h-9 px-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent" />
          </label>
          <label class="md:col-span-2 xl:col-span-3 space-y-1.5 block">
            <span class="font-medium text-slate-600 dark:text-slate-300">实验室确认的判标尺度（必填）*</span>
            <textarea v-model="ruleForm.lab_rule" rows="3" placeholder="请写清实验室实际采用的判定口径与理由..." class="w-full p-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent leading-relaxed"></textarea>
          </label>
        </div>

        <div class="flex justify-end gap-2">
          <button v-if="ruleForm.id" @click="resetRuleForm" class="px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-700">取消编辑</button>
          <button @click="saveRule" class="px-5 py-2 rounded-lg bg-slate-900 dark:bg-emerald-600 text-white font-medium">{{ ruleForm.id ? '更新判标经验' : '保存判标经验' }}</button>
        </div>
      </section>

      <section class="ca-card w-full min-w-0 p-5 space-y-4 text-xs">
        <h3 class="text-sm font-semibold">经验规则列表（{{ store.rules.length }}）</h3>
        <div class="overflow-x-auto w-full">
          <table class="w-full text-left border-collapse">
            <thead class="bg-slate-50 dark:bg-slate-800/60 text-slate-500">
              <tr>
                <th class="px-3 py-2.5 font-medium w-32">适用标准</th>
                <th class="px-3 py-2.5 font-medium w-20">类别</th>
                <th class="px-3 py-2.5 font-medium w-28">条款关键词</th>
                <th class="px-3 py-2.5 font-medium">AI 误判点</th>
                <th class="px-3 py-2.5 font-medium">实验室尺度</th>
                <th class="px-3 py-2.5 font-medium w-28">倾向</th>
                <th class="px-3 py-2.5 font-medium w-24">启用状态</th>
                <th class="px-3 py-2.5 font-medium w-32">操作</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
              <tr v-if="!store.rules.length">
                <td colspan="8" class="px-3 py-8 text-center text-slate-400">暂无判标经验规则，可在上方新增或在核查结果中一键沉淀</td>
              </tr>
              <tr v-for="r in store.rules" :key="r.id" class="align-top hover:bg-slate-50/60 dark:hover:bg-slate-800/30">
                <td class="px-3 py-3 font-medium text-slate-800 dark:text-slate-100 break-words">{{ r.standard_name || '*' }}</td>
                <td class="px-3 py-3 text-slate-600 dark:text-slate-300">{{ categoryLabel(r.category) }}</td>
                <td class="px-3 py-3 text-slate-600 dark:text-slate-300">{{ r.clause_pattern || '通用' }}</td>
                <td class="px-3 py-3 text-slate-600 dark:text-slate-300 break-words">{{ r.ai_misjudgment || '—' }}</td>
                <td class="px-3 py-3 text-slate-700 dark:text-slate-200 break-words">{{ r.lab_rule }}</td>
                <td class="px-3 py-3"><span class="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800">{{ r.expected_tendency }}</span></td>
                <td class="px-3 py-3">
                  <button @click="toggleRule(r)" class="px-2 py-1 rounded-full text-[11px]" :class="r.enabled ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-slate-100 text-slate-500 dark:bg-slate-800'">{{ r.enabled ? '已启用' : '已停用' }}</button>
                </td>
                <td class="px-3 py-3 whitespace-nowrap space-x-1.5">
                  <button @click="editRule(r)" class="px-2 py-1 rounded border border-slate-300 dark:border-slate-700">编辑</button>
                  <button @click="removeRule(r.id)" class="px-2 py-1 rounded border border-rose-300 text-rose-600">删除</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>
  `,
};
