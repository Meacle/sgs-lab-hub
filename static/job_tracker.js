// 全局后台任务浮动进度胶囊与完成/失败提示横幅（切页不断连）
const { ref, computed, onMounted, onBeforeUnmount } = window.Vue;

const TERMINAL = new Set(["done", "failed", "cancelled", "timeout"]);

export default {
  name: "JobTracker",
  props: {
    navigate: { type: Function, required: true },
  },
  setup(props) {
    const jobs = ref([]);
    const bannerJob = ref(null);
    const seenRunning = new Set();
    const dismissedIds = new Set();
    let timer = null;
    let polling = false;

    const runningJobs = computed(() =>
      jobs.value.filter((j) => j.status === "pending" || j.status === "running")
    );

    const primaryJob = computed(() => runningJobs.value[0] || null);

    const batchText = (j) => {
      if (j.progress_current != null && j.progress_total != null && j.progress_total > 0) {
        return `${j.progress_current}/${j.progress_total} 批`;
      }
      return `${Math.round(j.progress || 0)}%`;
    };

    const scheduleNext = () => {
      if (timer) clearTimeout(timer);
      const delay = runningJobs.value.length > 0 ? 2500 : 6000;
      timer = setTimeout(poll, delay);
    };

    const poll = async () => {
      if (polling || document.hidden) {
        scheduleNext();
        return;
      }
      polling = true;
      try {
        const res = await fetch("/api/core/jobs/active", { cache: "no-store" });
        if (res.ok) {
          const data = await res.json();
          const list = Array.isArray(data?.items) ? data.items : [];
          jobs.value = list;
          for (const j of list) {
            if (j.status === "pending" || j.status === "running") {
              seenRunning.add(j.job_id);
            } else if (TERMINAL.has(j.status) && seenRunning.has(j.job_id) && !dismissedIds.has(j.job_id)) {
              seenRunning.delete(j.job_id);
              bannerJob.value = j;
            }
          }
        }
      } catch {
        /* 后台接口短暂不可用时静默忽略 */
      } finally {
        polling = false;
        scheduleNext();
      }
    };

    const jumpToJob = (j) => {
      if (!j) return;
      const mod = j.module || "compliance_audit";
      const subTab = j.meta?.subTab || (mod === "compliance_audit" ? "manual" : undefined);
      const targetTab = mod === "core" ? "overview" : mod;
      props.navigate(targetTab, { subTab, run_id: j.result_id || undefined, job_id: j.job_id });
      if (TERMINAL.has(j.status)) {
        dismissedIds.add(j.job_id);
        if (bannerJob.value?.job_id === j.job_id) bannerJob.value = null;
      }
    };

    const dismissBanner = () => {
      if (bannerJob.value?.job_id) dismissedIds.add(bannerJob.value.job_id);
      bannerJob.value = null;
    };

    onMounted(() => {
      poll();
      window.addEventListener("sgs:job-started", poll);
    });

    onBeforeUnmount(() => {
      if (timer) clearTimeout(timer);
      window.removeEventListener("sgs:job-started", poll);
    });

    return { runningJobs, primaryJob, bannerJob, batchText, jumpToJob, dismissBanner };
  },
  template: `
    <div class="fixed bottom-5 right-5 z-40 flex flex-col items-end gap-2 pointer-events-none" data-testid="global-job-tracker">
      <div v-if="bannerJob" role="status" data-testid="job-complete-banner"
        class="pointer-events-auto max-w-md rounded-xl border px-4 py-3 text-xs shadow-xl flex items-start gap-3"
        :class="bannerJob.status === 'done'
          ? 'bg-emerald-50 border-emerald-300 text-emerald-900 dark:bg-emerald-950 dark:border-emerald-700 dark:text-emerald-100'
          : 'bg-rose-50 border-rose-300 text-rose-900 dark:bg-rose-950 dark:border-rose-700 dark:text-rose-100'">
        <div class="min-w-0 flex-1 space-y-0.5">
          <div class="font-semibold">
            {{ bannerJob.status === 'done' ? '✓ 后台任务已完成' : '⚠ 后台任务异常结束' }}
            <span v-if="bannerJob.order_no" class="font-mono ml-1">[{{ bannerJob.order_no }}]</span>
          </div>
          <div class="truncate opacity-90">{{ bannerJob.title }}</div>
          <div v-if="bannerJob.error" class="text-[11px] opacity-80 break-words">{{ bannerJob.error }}</div>
        </div>
        <div class="flex flex-col gap-1 shrink-0">
          <button type="button" @click="jumpToJob(bannerJob)"
            class="px-2.5 py-1 rounded-md bg-slate-900 dark:bg-emerald-600 text-white font-medium hover:opacity-90">立即查看结果</button>
          <button type="button" @click="dismissBanner"
            class="px-2 py-0.5 rounded border border-current/25 text-[11px] opacity-75 hover:opacity-100">关闭</button>
        </div>
      </div>

      <button v-if="primaryJob" type="button" @click="jumpToJob(primaryJob)" data-testid="job-progress-pill"
        class="pointer-events-auto rounded-full bg-slate-900 dark:bg-emerald-700 text-white border border-slate-700 dark:border-emerald-500 px-4 py-2 text-xs shadow-xl flex items-center gap-2.5 hover:opacity-95 max-w-sm">
        <span class="animate-pulse">⏳</span>
        <span class="truncate font-medium">
          {{ primaryJob.title }}
          <span v-if="primaryJob.order_no" class="font-mono opacity-85">[{{ primaryJob.order_no }}]</span>
        </span>
        <span class="font-mono text-emerald-300 dark:text-emerald-100 shrink-0">{{ batchText(primaryJob) }}</span>
        <span v-if="runningJobs.length > 1" class="px-1.5 py-0.5 rounded-full bg-white/15 text-[10px] shrink-0">+{{ runningJobs.length - 1 }}</span>
      </button>
    </div>
  `,
};
