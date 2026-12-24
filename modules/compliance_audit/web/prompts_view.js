import * as api from "/modules/compliance_audit/web/api.js";
import { notify } from "/modules/compliance_audit/web/store.js";

const { ref, onMounted } = window.Vue;

export default {
  name: "CompliancePromptsView",
  setup() {
    const tabs = [
      { key: "manual", label: "说明书提示词" },
      { key: "label", label: "标签提示词" },
      { key: "consistency", label: "跨载体一致性提示词" },
    ];
    const activeCat = ref("manual");
    const content = ref("");
    const isDefault = ref(true);
    const schemaLocked = ref(true);
    const saving = ref(false);

    const loadCat = async (cat) => {
      activeCat.value = cat;
      try {
        const res = await api.getPrompt(cat);
        content.value = res.content || "";
        isDefault.value = !!res.is_default;
        schemaLocked.value = res.schema_locked !== false;
      } catch (err) {
        notify(err.message || "加载提示词失败", "err");
      }
    };

    const save = async () => {
      saving.value = true;
      try {
        const res = await api.savePrompt(activeCat.value, content.value);
        isDefault.value = !!res.is_default;
        notify("提示词已保存");
      } catch (err) {
        notify(err.message || "保存失败", "err");
      } finally {
        saving.value = false;
      }
    };

    const reset = async () => {
      if (!confirm("确定将当前提示词恢复为系统默认？")) return;
      try {
        const res = await api.resetPrompt(activeCat.value);
        content.value = res.content || "";
        isDefault.value = true;
        notify("已恢复默认提示词");
      } catch (err) {
        notify(err.message || "还原失败", "err");
      }
    };

    onMounted(() => loadCat("manual"));

    return { tabs, activeCat, content, isDefault, schemaLocked, saving, loadCat, save, reset };
  },
  template: `
    <div class="ca-card w-full min-w-0 p-5 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 class="text-sm font-semibold">提示词管理（说明书 / 标签 / 跨载体一致性）</h2>
          <p class="text-xs text-slate-500 mt-0.5">代码层已锁定输出 JSON Schema，可安全调整业务判标规则与关注重点。</p>
        </div>
        <div class="flex gap-1.5 text-xs">
          <button v-for="t in tabs" :key="t.key" @click="loadCat(t.key)" class="ca-pill" :class="{ active: activeCat === t.key }">{{ t.label }}</button>
        </div>
      </div>

      <div class="flex items-center justify-between text-xs">
        <div class="flex items-center gap-2">
          <span class="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800">{{ isDefault ? '默认内置' : '已自定义' }}</span>
          <span v-if="schemaLocked" class="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300">JSON Schema 已锁死保护</span>
        </div>
        <div class="flex gap-2">
          <button @click="reset" class="px-3 py-1 rounded border border-slate-300 dark:border-slate-700">一键还原默认</button>
          <button @click="save" :disabled="saving" class="px-3 py-1 rounded bg-slate-900 dark:bg-emerald-600 text-white disabled:opacity-40">{{ saving ? '保存中...' : '保存修改' }}</button>
        </div>
      </div>

      <textarea v-model="content" rows="18" class="w-full min-w-0 p-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent font-mono text-xs leading-relaxed"></textarea>
    </div>
  `,
};
