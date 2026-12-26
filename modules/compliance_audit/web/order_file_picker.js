// 同单号共享文件一键复用选择器（读取 core.db files 表）
const { ref, computed } = window.Vue;

export default {
  name: "OrderFilePicker",
  props: {
    orderNo: { type: String, default: "" },
    compact: { type: Boolean, default: false },
  },
  emits: ["pick", "error"],
  setup(props, { emit }) {
    const open = ref(false);
    const loading = ref(false);
    const files = ref([]);

    const effectiveOrder = computed(() =>
      String(props.orderNo || window.HubState?.activeOrder?.order_no || "").trim()
    );

    const openPicker = async () => {
      const ord = effectiveOrder.value;
      if (!ord) {
        emit("error", "请先在顶栏或表单填写/选择当前工作单号");
        return;
      }
      open.value = true;
      loading.value = true;
      try {
        const res = await fetch(`/api/core/files?order_no=${encodeURIComponent(ord)}&limit=100`);
        if (!res.ok) throw new Error(`读取文件列表失败 (${res.status})`);
        const data = await res.json();
        files.value = data.items || [];
      } catch (err) {
        emit("error", err?.message || "读取同单号文件失败");
      } finally {
        loading.value = false;
      }
    };

    const choose = (f) => {
      open.value = false;
      emit("pick", f);
    };

    return { open, loading, files, effectiveOrder, openPicker, choose };
  },
  template: `
    <span class="inline-flex">
      <button type="button" @click="openPicker" data-testid="reuse-order-files-btn"
        :class="compact
          ? 'px-2 py-0.5 rounded border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 text-[11px]'
          : 'h-8 px-3 rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100 hover:bg-slate-50 dark:hover:bg-slate-700 text-xs'">
        {{ compact ? '📂 复用' : '📂 从当前单号复用已传文件' }}
      </button>

      <div v-if="open" class="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4" @mousedown.self="open = false">
        <div class="w-full max-w-lg rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-4 space-y-3 shadow-2xl text-xs">
          <div class="flex items-center justify-between">
            <h3 class="text-sm font-semibold text-slate-900 dark:text-slate-100">
              从单号 <span class="font-mono text-emerald-600 dark:text-emerald-400">{{ effectiveOrder }}</span> 复用已传文件
            </h3>
            <button type="button" @click="open = false" class="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200">关闭</button>
          </div>

          <div v-if="loading" class="py-6 text-center text-slate-500">正在查询共享文件库…</div>
          <div v-else-if="!files.length" class="py-6 text-center text-slate-500 dark:text-slate-400">该单号下暂无已上传的共享文件，请先拖拽上传。</div>
          <div v-else class="max-h-72 overflow-auto divide-y divide-slate-100 dark:divide-slate-800">
            <button v-for="f in files" :key="f.id" type="button" @click="choose(f)"
              class="w-full text-left px-3 py-2.5 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-center justify-between gap-2 rounded-md">
              <div class="min-w-0">
                <div class="font-medium text-slate-900 dark:text-slate-100 truncate">{{ f.original_name }}</div>
                <div class="text-[11px] text-slate-500 dark:text-slate-400">
                  {{ f.ext || 'file' }} · {{ f.page_count || 0 }} 页 · 模块: {{ f.module || 'core' }}
                </div>
              </div>
              <span class="px-2 py-0.5 rounded bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 shrink-0">选用</span>
            </button>
          </div>
        </div>
      </div>
    </span>
  `,
};
