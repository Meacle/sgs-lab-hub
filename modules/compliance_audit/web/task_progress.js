const { reactive, onBeforeUnmount } = window.Vue;

export const TaskProgressBar = {
  name: "TaskProgressBar",
  props: {
    active: { type: Boolean, default: false },
    percent: { type: Number, default: 0 },
    message: { type: String, default: "" },
    elapsed: { type: String, default: "00:00" },
    cancellable: { type: Boolean, default: true },
    title: { type: String, default: "" },
    cancelText: { type: String, default: "取消任务" },
  },
  emits: ["cancel"],
  template: `
    <div v-if="active" data-testid="task-progress-bar" class="p-3.5 rounded-xl border border-emerald-200 dark:border-emerald-800 bg-emerald-50/60 dark:bg-emerald-950/20 space-y-2.5 text-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="font-medium text-emerald-800 dark:text-emerald-200 min-w-0 break-all">
          <span v-if="title" class="mr-1.5">{{ title }}</span><span>{{ message || '任务进行中…' }}</span>
        </div>
        <div class="flex items-center gap-3 shrink-0 text-emerald-700 dark:text-emerald-300">
          <span class="font-semibold text-sm tabular-nums">{{ Math.round(percent) }}%</span>
          <span class="tabular-nums text-slate-500 dark:text-slate-400">⏱ {{ elapsed }}</span>
        </div>
      </div>
      <div class="w-full h-2.5 rounded-full bg-slate-200 dark:bg-slate-700 overflow-hidden" role="progressbar" :aria-valuenow="Math.round(percent)" aria-valuemin="0" aria-valuemax="100">
        <div class="h-full rounded-full bg-emerald-500 dark:bg-emerald-400 transition-all duration-300" :style="{ width: Math.min(100, Math.max(0, percent)) + '%' }"></div>
      </div>
      <div v-if="cancellable" class="flex justify-end">
        <button type="button" data-testid="cancel-task-btn" @click="$emit('cancel')" class="px-3 py-1 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 font-medium">
          {{ cancelText }}
        </button>
      </div>
    </div>
  `,
};

function formatElapsed(totalSec) {
  const sec = Math.max(0, Math.floor(totalSec || 0));
  const mm = String(Math.floor(sec / 60)).padStart(2, "0");
  const ss = String(sec % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

export function useTaskProgress({ fetchInterval = 800 } = {}) {
  const state = reactive({
    active: false,
    percent: 0,
    message: "",
    elapsed: "00:00",
    elapsedSec: 0,
    error: "",
    timerId: null,
    clockTimerId: null,
    startedAt: 0,
    cancelledByUser: false,
  });

  let currentTaskId = "";
  let pollUrl = "";
  let defaultCancelUrl = "";
  let failCount = 0;
  let settled = true;
  let resolveFn = null;
  let rejectFn = null;
  let disposed = false;

  const updateClock = () => {
    if (!state.startedAt) return;
    const sec = Math.max(0, Math.floor((Date.now() - state.startedAt) / 1000));
    state.elapsedSec = sec;
    state.elapsed = formatElapsed(sec);
  };

  const clearTimers = () => {
    if (state.timerId) {
      clearTimeout(state.timerId);
      state.timerId = null;
    }
    if (state.clockTimerId) {
      clearInterval(state.clockTimerId);
      state.clockTimerId = null;
    }
  };

  const settleReject = (err) => {
    if (settled) return;
    settled = true;
    clearTimers();
    state.active = false;
    const reject = rejectFn;
    resolveFn = null;
    rejectFn = null;
    if (reject) reject(err);
  };

  const settleResolve = (value) => {
    if (settled) return;
    settled = true;
    clearTimers();
    state.active = false;
    const resolve = resolveFn;
    resolveFn = null;
    rejectFn = null;
    if (resolve) resolve(value);
  };

  const makeCancelledError = () => {
    const err = new Error("任务已取消");
    err.cancelled = true;
    return err;
  };

  const pollOnce = async () => {
    if (settled || disposed || !state.active || state.cancelledByUser) return;
    try {
      const resp = await fetch(pollUrl, { cache: "no-store" });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || data.ok === false) {
        throw new Error(data.detail || data.message || `进度查询失败 (${resp.status})`);
      }
      failCount = 0;
      if (settled || state.cancelledByUser) return;
      const task = data.task || {};
      const p = Number(task.progress);
      if (!Number.isNaN(p)) state.percent = Math.min(100, Math.max(0, p));
      state.message = task.message || state.message || "任务进行中…";

      if (task.status === "done") {
        state.percent = 100;
        settleResolve(task.result);
        return;
      }
      if (task.status === "failed" || task.status === "timeout") {
        const msg = task.error || (task.status === "timeout" ? "任务执行超时，请稍后重试" : "任务执行失败");
        state.error = msg;
        settleReject(new Error(msg));
        return;
      }
      if (task.status === "cancelled" || task.status === "canceled") {
        state.cancelledByUser = true;
        settleReject(makeCancelledError());
        return;
      }
    } catch (err) {
      if (settled) return;
      failCount += 1;
      if (failCount >= 3) {
        const msg = err?.message ? `进度查询异常：${err.message}` : "进度查询网络异常，请检查网络后重试";
        state.error = msg;
        settleReject(new Error(msg));
        return;
      }
    }
    if (!settled && !state.cancelledByUser) {
      state.timerId = setTimeout(pollOnce, fetchInterval);
    }
  };

  const start = (taskId, options = {}) => {
    if (disposed) return Promise.reject(Object.assign(makeCancelledError(), { silent: true }));
    if (!settled && rejectFn) {
      const pendingReject = rejectFn;
      clearTimers();
      settled = true;
      rejectFn = null;
      resolveFn = null;
      pendingReject(Object.assign(makeCancelledError(), { silent: true }));
    }

    currentTaskId = String(taskId || "");
    pollUrl = currentTaskId.startsWith("/") ? currentTaskId : `/api/core/tasks/${encodeURIComponent(currentTaskId)}`;
    defaultCancelUrl = options.cancelUrl || `/api/core/tasks/${encodeURIComponent(currentTaskId)}/cancel`;
    failCount = 0;
    settled = false;
    Object.assign(state, {
      active: true,
      percent: 0,
      message: options.initialMessage || "任务已启动，正在查询进度…",
      elapsed: "00:00",
      elapsedSec: 0,
      error: "",
      startedAt: Date.now(),
      cancelledByUser: false,
    });

    const promise = new Promise((resolve, reject) => {
      resolveFn = resolve;
      rejectFn = reject;
    });
    state.clockTimerId = setInterval(updateClock, 1000);
    pollOnce();
    return promise;
  };

  const cancel = async (customCancelUrl) => {
    if (state.cancelledByUser && settled) return;
    state.cancelledByUser = true;
    const url = customCancelUrl || defaultCancelUrl;
    settleReject(makeCancelledError());
    if (url) {
      try {
        await fetch(url, { method: "POST", cache: "no-store" });
      } catch (e) {
        // 本地已停止轮询并复位状态，取消请求失败不阻塞用户操作
      }
    }
  };

  const reset = () => {
    if (!settled) {
      settleReject(Object.assign(makeCancelledError(), { silent: true }));
    } else {
      clearTimers();
    }
    state.active = false;
    state.percent = 0;
    state.message = "";
    state.error = "";
    state.elapsed = "00:00";
    state.elapsedSec = 0;
  };

  onBeforeUnmount(() => {
    disposed = true;
    clearTimers();
    if (!settled) {
      const reject = rejectFn;
      settled = true;
      rejectFn = null;
      resolveFn = null;
      state.active = false;
      if (reject) reject(Object.assign(makeCancelledError(), { silent: true }));
    }
  });

  return {
    state,
    start,
    startTask: start,
    cancel,
    reset,
    get active() { return state.active; },
    get percent() { return state.percent; },
    get message() { return state.message; },
    get elapsed() { return state.elapsed; },
    get elapsedSec() { return state.elapsedSec; },
    get error() { return state.error; },
    get cancelledByUser() { return state.cancelledByUser; },
  };
}
