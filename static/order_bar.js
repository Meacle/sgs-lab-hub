// 顶栏「📌 当前工作单号」紧凑选择器与快速新建单号弹窗
import { clearActiveOrder, hubState, setActiveOrder } from "./hub_state.js";

const { ref, reactive, computed, onMounted, onBeforeUnmount } = window.Vue;

export default {
  name: "OrderBar",
  props: {
    orders: { type: Array, default: () => [] },
  },
  emits: ["orders-updated", "toast"],
  setup(props, { emit }) {
    const open = ref(false);
    const search = ref("");
    const modalOpen = ref(false);
    const creating = ref(false);
    const rootRef = ref(null);
    const form = reactive({ order_no: "", product_name: "" });

    const filteredOrders = computed(() => {
      const q = search.value.trim().toLowerCase();
      const list = props.orders || [];
      if (!q) return list.slice(0, 40);
      return list.filter((o) =>
        `${o.order_no || ""} ${o.product_name || ""} ${o.title || ""}`.toLowerCase().includes(q)
      ).slice(0, 40);
    });

    const displayLabel = computed(() => {
      const cur = hubState.activeOrder;
      if (!cur) return "未绑定单号";
      return cur.product_name ? `${cur.order_no} · ${cur.product_name}` : cur.order_no;
    });

    const selectOrder = (order) => {
      setActiveOrder(order);
      open.value = false;
      search.value = "";
      emit("toast", `已切换当前工作单号：${order.order_no}`);
    };

    const unbindOrder = () => {
      clearActiveOrder();
      open.value = false;
      emit("toast", "已清空当前工作单号绑定");
    };

    const openCreateModal = () => {
      open.value = false;
      form.order_no = "";
      form.product_name = "";
      modalOpen.value = true;
    };

    const submitCreate = async () => {
      const orderNo = form.order_no.trim();
      if (!orderNo) {
        emit("toast", "请输入新单号");
        return;
      }
      creating.value = true;
      try {
        const res = await fetch("/api/core/orders", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ order_no: orderNo, product_name: form.product_name.trim() }),
        });
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.detail || `创建失败 (${res.status})`);
        }
        const data = await res.json();
        const saved = data.item || { order_no: orderNo, product_name: form.product_name.trim() };
        setActiveOrder(saved);
        modalOpen.value = false;
        emit("orders-updated");
        emit("toast", `已新建并选中单号：${saved.order_no}`);
      } catch (err) {
        emit("toast", err?.message || "创建单号失败");
      } finally {
        creating.value = false;
      }
    };

    const onDocClick = (e) => {
      if (open.value && rootRef.value && !rootRef.value.contains(e.target)) {
        open.value = false;
      }
    };

    onMounted(() => document.addEventListener("mousedown", onDocClick));
    onBeforeUnmount(() => document.removeEventListener("mousedown", onDocClick));

    return {
      hubState, open, search, modalOpen, creating, form, rootRef,
      filteredOrders, displayLabel, selectOrder, unbindOrder, openCreateModal, submitCreate,
    };
  },
  template: `
    <div ref="rootRef" class="relative shrink-0" data-testid="active-order-bar">
      <button type="button" @click="open = !open"
        data-testid="active-order-trigger"
        class="h-8 px-2.5 rounded-md border text-xs flex items-center gap-1.5 max-w-[230px] transition"
        :class="hubState.activeOrder
          ? 'border-emerald-400 bg-emerald-50 text-emerald-900 dark:border-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-200 font-medium'
          : 'border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700'">
        <span aria-hidden="true">📌</span>
        <span class="truncate">{{ displayLabel }}</span>
        <span class="opacity-60 text-[10px]">▾</span>
      </button>

      <div v-if="open" data-testid="active-order-dropdown"
        class="absolute right-0 mt-1.5 w-80 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl z-50 p-2.5 space-y-2 text-xs">
        <div class="flex items-center gap-1.5">
          <input v-model="search" placeholder="搜索单号 / 样品型号..."
            class="flex-1 h-8 px-2.5 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100" />
          <button type="button" @click="openCreateModal" data-testid="active-order-new-btn"
            class="h-8 px-2.5 rounded-md bg-slate-900 dark:bg-emerald-600 text-white font-medium shrink-0 hover:opacity-90">+ 新建</button>
        </div>

        <div class="max-h-56 overflow-auto divide-y divide-slate-100 dark:divide-slate-800">
          <div v-if="!filteredOrders.length" class="py-4 text-center text-slate-500 dark:text-slate-400">暂无匹配单号</div>
          <button v-for="o in filteredOrders" :key="o.order_no" type="button" @click="selectOrder(o)"
            class="w-full text-left px-2.5 py-2 rounded-md hover:bg-slate-100 dark:hover:bg-slate-800 flex items-center justify-between gap-2"
            :class="hubState.activeOrder?.order_no === o.order_no ? 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-800 dark:text-emerald-200 font-medium' : 'text-slate-800 dark:text-slate-200'">
            <div class="min-w-0 truncate">
              <span class="font-mono">{{ o.order_no }}</span>
              <span v-if="o.product_name || o.title" class="text-slate-500 dark:text-slate-400 ml-1">· {{ o.product_name || o.title }}</span>
            </div>
            <span v-if="hubState.activeOrder?.order_no === o.order_no" class="text-emerald-600 shrink-0">✓</span>
          </button>
        </div>

        <div class="pt-1.5 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between">
          <span class="text-[11px] text-slate-500 dark:text-slate-400">切换后自动回填各模块表单</span>
          <button type="button" @click="unbindOrder" :disabled="!hubState.activeOrder"
            class="text-slate-500 hover:text-rose-600 dark:text-slate-400 dark:hover:text-rose-400 disabled:opacity-40">清空/不绑定</button>
        </div>
      </div>

      <div v-if="modalOpen" class="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4" @mousedown.self="modalOpen = false">
        <div class="w-full max-w-sm rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-5 space-y-3 shadow-2xl text-xs">
          <div class="flex items-center justify-between">
            <h3 class="text-sm font-semibold text-slate-900 dark:text-slate-100">新建并绑定当前工作单号</h3>
            <button type="button" @click="modalOpen = false" class="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200">关闭</button>
          </div>
          <div class="space-y-2">
            <div>
              <label class="block text-slate-500 dark:text-slate-400 mb-1">单号（必填）</label>
              <input v-model="form.order_no" data-testid="modal-order-no" placeholder="如 SHHL260001" @keyup.enter="submitCreate"
                class="w-full h-9 px-3 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 font-mono" />
            </div>
            <div>
              <label class="block text-slate-500 dark:text-slate-400 mb-1">样品型号 / 产品名称</label>
              <input v-model="form.product_name" data-testid="modal-order-product" placeholder="如 Foldable E-Bike X1" @keyup.enter="submitCreate"
                class="w-full h-9 px-3 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100" />
            </div>
          </div>
          <div class="flex justify-end gap-2 pt-1">
            <button type="button" @click="modalOpen = false" class="h-8 px-3 rounded-md border border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-200">取消</button>
            <button type="button" @click="submitCreate" :disabled="creating" data-testid="modal-order-submit"
              class="h-8 px-4 rounded-md bg-slate-900 dark:bg-emerald-600 text-white font-medium disabled:opacity-50">
              {{ creating ? '创建中…' : '创建并选中' }}
            </button>
          </div>
        </div>
      </div>
    </div>
  `,
};
