import * as api from "/modules/standard_library/web/api.js";
import { notify, refreshAiConfig, store } from "/modules/standard_library/web/store.js";

const { ref, computed } = window.Vue;

export default {
  name: "StandardLibraryAiPanel",
  props: {
    comparison: { type: Object, required: true },
  },
  emits: ["updated"],
  setup(props, { emit }) {
    const running = ref(false);
    const jobId = ref("");
    const progressText = ref("");
    const progressPct = ref(0);
    let abortCtrl = null;

    const assessment = computed(() => props.comparison?.result?.ai_assessment || null);
    const overview = computed(() => assessment.value?.overview || null);
    const failedBatches = computed(() => assessment.value?.failed_batches || []);

    const startTriage = async (retryFailedOnly = false) => {
      await refreshAiConfig();
      if (!store.activeAiConfig) {
        notify("请先在顶栏模型切换器或【全局设置】中启用模型配置", "err");
        return;
      }
      running.value = true;
      progressText.value = retryFailedOnly ? "正在重试失败批次..." : "正在初始化 AI 变更分级...";
      progressPct.value = 5;
      abortCtrl = new AbortController();
      try {
        await api.streamAiTriage(
          props.comparison.id,
          retryFailedOnly,
          (evt) => {
            if (evt.job_id) jobId.value = evt.job_id;
            if (evt.type === "progress" || evt.type === "batch") {
              progressText.value = evt.message || `批次 ${evt.batch || ""}/${evt.total_batches || ""}`;
              if (evt.total_batches) {
                progressPct.value = Math.min(95, Math.round(((evt.batch || 0) / evt.total_batches) * 90));
              }
            } else if (evt.type === "done") {
              progressPct.value = 100;
              progressText.value = "AI 分级与概览已完成";
              notify("AI 变更分级完成");
              emit("updated");
            } else if (evt.type === "error") {
              notify(evt.message || "AI 分级出错", "err");
            }
          },
          abortCtrl.signal
        );
      } catch (err) {
        if (err.name !== "AbortError") notify(err.message || "AI 分级失败", "err");
      } finally {
        running.value = false;
        jobId.value = "";
        abortCtrl = null;
      }
    };

    const stopTriage = async () => {
      if (jobId.value) {
        try {
          await api.cancelAiTriage(props.comparison.id, jobId.value);
        } catch {
          /* ignore */
        }
      }
      abortCtrl?.abort();
      running.value = false;
      progressText.value = "已中止";
    };

    return { running, progressText, progressPct, assessment, overview, failedBatches, startTriage, stopTriage };
  },
  template: `
    <div class="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-sm font-semibold">AI 变更分级与技术评审概览</h3>
          <p class="text-xs text-slate-500">使用顶栏全局激活模型，自动识别实质变更 / 次要微调 / 噪音。</p>
        </div>
        <div class="flex items-center gap-2 text-xs">
          <button v-if="!running" @click="startTriage(false)" class="px-3 py-1.5 rounded-lg bg-slate-900 dark:bg-emerald-600 text-white hover:opacity-90">
            {{ assessment ? '重新 AI 分级' : '一键 AI 分级' }}
          </button>
          <button v-if="!running && failedBatches.length" @click="startTriage(true)" class="px-3 py-1.5 rounded-lg border border-amber-400 text-amber-700 dark:text-amber-300">
            重试失败批次 ({{ failedBatches.length }})
          </button>
          <button v-if="running" @click="stopTriage" class="px-3 py-1.5 rounded-lg border border-rose-400 text-rose-600">中止</button>
        </div>
      </div>

      <div v-if="running" class="space-y-1.5">
        <div class="flex justify-between text-xs text-slate-500"><span>{{ progressText }}</span><span>{{ progressPct }}%</span></div>
        <div class="h-1.5 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
          <div class="h-full bg-emerald-500 transition-all" :style="{ width: progressPct + '%' }"></div>
        </div>
      </div>

      <div v-if="overview" class="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
        <div class="md:col-span-2 p-3 rounded-lg bg-slate-50 dark:bg-slate-800/70">
          <span class="font-semibold">结论 ({{ overview.scale || '—' }})：</span>{{ overview.conclusion || '—' }}
        </div>
        <div class="p-2.5 rounded-lg border border-slate-200 dark:border-slate-800"><span class="text-slate-500">核心方向：</span>{{ overview.direction || '—' }}</div>
        <div class="p-2.5 rounded-lg border border-slate-200 dark:border-slate-800"><span class="text-slate-500">设备与夹具：</span>{{ overview.equipment || '—' }}</div>
        <div class="p-2.5 rounded-lg border border-slate-200 dark:border-slate-800"><span class="text-slate-500">方法与限值：</span>{{ overview.method || '—' }}</div>
        <div class="p-2.5 rounded-lg border border-slate-200 dark:border-slate-800"><span class="text-slate-500">说明书/标签：</span>{{ overview.labeling || '—' }}</div>
        <div class="md:col-span-2 p-2.5 rounded-lg border border-slate-200 dark:border-slate-800"><span class="text-slate-500">前言交叉核对：</span>{{ overview.foreword_crosscheck || '—' }}</div>
      </div>
    </div>
  `,
};
