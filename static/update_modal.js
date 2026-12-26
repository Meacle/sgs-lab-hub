// 版本检查与热更新共享状态、模态框（Topbar 徽章 + 全局设置卡片复用同一套逻辑）
const { reactive, computed, onMounted, onBeforeUnmount } = window.Vue;

export const updateState = reactive({
  open: false,
  checking: false,
  applying: false,
  ok: true,
  current_version: "1.3.1",
  latest_version: "1.3.1",
  latest_tag: "",
  has_update: false,
  release_notes: "",
  release_url: "",
  changelog: "",
  source: "none",
  repo: "Meacle/sgs-lab-hub",
  branch: "main",
  checked_at: "",
  proxy_detected: false,
  error: "",
  hint: "",
  applyError: "",
  applyResult: null,
});

function assignStatus(data) {
  if (!data || typeof data !== "object") return;
  const keys = [
    "ok", "current_version", "latest_version", "latest_tag", "has_update",
    "release_notes", "release_url", "changelog", "source", "repo", "branch",
    "checked_at", "proxy_detected", "error", "hint",
  ];
  for (const k of keys) {
    if (k in data) updateState[k] = data[k];
  }
}

export function getBadgeTitle() {
  if (updateState.checking) return "正在检查 GitHub 新版本…";
  if (!updateState.ok && updateState.error) return `检查更新失败：${updateState.error}（点击查看详情）`;
  if (updateState.has_update) return `发现新版本 v${updateState.latest_version}，点击查看并更新`;
  return `当前已是最新 v${updateState.current_version}，点击检查更新`;
}

export async function loadUpdateStatus() {
  try {
    const r = await fetch("/api/core/update/status", { cache: "no-store" });
    if (!r.ok) return;
    assignStatus(await r.json());
  } catch {
    /* 启动静默读取缓存状态失败不打断页面加载 */
  }
}

export async function checkUpdate() {
  if (updateState.checking) return;
  updateState.checking = true;
  updateState.error = "";
  updateState.hint = "";
  updateState.applyError = "";
  try {
    const r = await fetch("/api/core/update/check", { method: "POST" });
    let data = {};
    try { data = await r.json(); } catch { data = {}; }
    if (!r.ok) {
      updateState.ok = false;
      updateState.error = data.detail || data.error || `检查更新请求失败（HTTP ${r.status}）`;
      updateState.hint = "请确认后端服务正常运行，并检查网络代理（如 Clash）后重试。";
      return;
    }
    assignStatus(data);
    if (data.ok === false && !updateState.error) {
      updateState.error = "检查更新失败，未获取到远端版本信息。";
      updateState.hint = "请检查网络连接或代理设置后重试。";
    }
  } catch (err) {
    updateState.ok = false;
    updateState.error = `网络请求失败：${err?.message || err}`;
    updateState.hint = "请检查本地后端服务是否运行正常，或查看浏览器控制台错误。";
  } finally {
    updateState.checking = false;
  }
}

export async function openUpdateModal({ autoCheck = true } = {}) {
  updateState.open = true;
  updateState.applyError = "";
  if (autoCheck) {
    await checkUpdate();
  }
}

export function closeUpdateModal() {
  if (updateState.applying) return;
  updateState.open = false;
}

export async function applyUpdate(onToast) {
  if (updateState.applying) return;
  updateState.applying = true;
  updateState.applyError = "";
  updateState.applyResult = null;
  try {
    const r = await fetch("/api/core/update/apply", { method: "POST" });
    let data = {};
    try { data = await r.json(); } catch { data = {}; }
    if (!r.ok || data.ok === false) {
      updateState.applyError = data.detail || data.error || `下载或应用更新失败（HTTP ${r.status}）`;
      return;
    }
    updateState.applyResult = data;
    if (typeof onToast === "function") {
      onToast(data.restarting ? "更新包已就绪，服务正在安全重启…" : `已更新至 v${data.new_version}，请重启服务生效`);
    }
  } catch (err) {
    updateState.applyError = `更新请求中断或超时：${err?.message || err}`;
  } finally {
    updateState.applying = false;
  }
}

export const UpdateModal = {
  name: "UpdateModal",
  emits: ["toast"],
  setup(_, { emit }) {
    const sourceLabel = computed(() => {
      const s = updateState.source;
      if (s === "release") return "GitHub Release";
      if (s === "tag") return "Git Tag";
      if (s === "branch") return "分支 VERSION";
      return "未查询";
    });
    const notesText = computed(() => updateState.release_notes || updateState.changelog || "暂无更新说明。");
    const onKeyDown = (e) => {
      if (e.key === "Escape" && updateState.open) closeUpdateModal();
    };
    onMounted(() => window.addEventListener("keydown", onKeyDown));
    onBeforeUnmount(() => window.removeEventListener("keydown", onKeyDown));

    return {
      u: updateState,
      sourceLabel,
      notesText,
      checkUpdate,
      closeUpdateModal,
      runApply: () => applyUpdate((m) => emit("toast", m)),
      reloadPage: () => window.location.reload(),
    };
  },
  template: `
    <div v-if="u.open" data-testid="update-modal"
      class="fixed inset-0 z-50 bg-black/55 flex items-center justify-center p-4"
      @mousedown.self="closeUpdateModal">
      <div class="w-full max-w-xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-2xl overflow-hidden text-xs">
        <div class="px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3">
          <div class="flex items-center gap-2 min-w-0">
            <span class="w-2.5 h-2.5 rounded-full shrink-0"
              :class="!u.ok && u.error ? 'bg-rose-500' : (u.has_update ? 'bg-amber-500' : 'bg-emerald-500')"></span>
            <h2 class="text-sm font-semibold text-slate-900 dark:text-slate-100 truncate">版本与热更新</h2>
            <span class="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[10px] text-slate-600 dark:text-slate-300 font-mono shrink-0">{{ u.repo }}</span>
          </div>
          <button type="button" @click="closeUpdateModal" :disabled="u.applying"
            class="px-2 py-1 rounded sgs-btn-secondary disabled:opacity-40">关闭</button>
        </div>

        <div class="p-5 space-y-4">
          <!-- 版本对比摘要 -->
          <div class="grid grid-cols-2 gap-3">
            <div class="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/50">
              <div class="text-slate-500 dark:text-slate-400">当前本地版本</div>
              <div class="text-lg font-mono font-semibold text-slate-900 dark:text-slate-100 mt-0.5">v{{ u.current_version }}</div>
            </div>
            <div class="p-3 rounded-xl border"
              :class="u.has_update
                ? 'border-amber-300 bg-amber-50 dark:border-amber-700 dark:bg-amber-950/40'
                : 'border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-800/50'">
              <div class="flex items-center justify-between text-slate-500 dark:text-slate-400">
                <span>远端最新版本</span>
                <span class="text-[10px] px-1.5 py-0.5 rounded bg-white/80 dark:bg-slate-900 border border-slate-200 dark:border-slate-700">{{ sourceLabel }}</span>
              </div>
              <div class="text-lg font-mono font-semibold mt-0.5"
                :class="u.has_update ? 'text-amber-700 dark:text-amber-300' : 'text-slate-900 dark:text-slate-100'">
                {{ u.checking ? '检查中…' : ('v' + (u.latest_version || u.current_version)) }}
              </div>
            </div>
          </div>

          <div class="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500 dark:text-slate-400">
            <span>
              <template v-if="u.checked_at">上次检查：{{ u.checked_at }}</template>
              <template v-else>尚未联网检查</template>
              · {{ u.proxy_detected ? '已检测到系统/环境代理' : '当前为直连模式（未检测到代理）' }}
            </span>
            <a v-if="u.release_url" :href="u.release_url" target="_blank" rel="noopener noreferrer"
              class="text-emerald-700 dark:text-emerald-400 hover:underline">查看 GitHub 发布页 ↗</a>
          </div>

          <!-- 错误与排查建议（严禁静默吞错） -->
          <div v-if="!u.ok && u.error" data-testid="update-error-box"
            class="p-3.5 rounded-xl border border-rose-300 bg-rose-50 dark:border-rose-800 dark:bg-rose-950/40 text-rose-800 dark:text-rose-200 space-y-1">
            <div class="font-semibold">检查更新失败：{{ u.error }}</div>
            <div v-if="u.hint" class="opacity-90 leading-relaxed">排查建议：{{ u.hint }}</div>
          </div>

          <div v-if="u.applyError" data-testid="update-apply-error-box"
            class="p-3.5 rounded-xl border border-rose-300 bg-rose-50 dark:border-rose-800 dark:bg-rose-950/40 text-rose-800 dark:text-rose-200 space-y-1">
            <div class="font-semibold">安全更新失败：{{ u.applyError }}</div>
            <div class="opacity-90 leading-relaxed">原有程序与 data/ 数据目录未被破坏，请排查网络/代理后重试。</div>
          </div>

          <!-- 成功反馈 -->
          <div v-if="u.applyResult" data-testid="update-success-box"
            class="p-3.5 rounded-xl border border-emerald-300 bg-emerald-50 dark:border-emerald-800 dark:bg-emerald-950/40 text-emerald-900 dark:text-emerald-100 space-y-2">
            <div class="font-semibold">
              {{ u.applyResult.restarting
                ? '更新已暂存，正在等待旧进程释放数据库锁并自动覆盖重启…'
                : ('已更新至 v' + u.applyResult.new_version + '（更新 ' + u.applyResult.updated_count + ' 个文件，已保护 ' + (u.applyResult.skipped_protected?.length || 0) + ' 个数据/配置项）') }}
            </div>
            <div class="flex items-center justify-between gap-2 text-[11px]">
              <span>{{ u.applyResult.restarting ? '请等待约 5~10 秒新窗口启动完成后刷新页面。' : '请重启后端服务后刷新页面以加载新版本。' }}</span>
              <button type="button" @click="reloadPage" class="px-2.5 py-1 rounded bg-emerald-600 text-white font-medium shrink-0">刷新页面</button>
            </div>
          </div>

          <!-- 更新说明 -->
          <div class="space-y-1.5">
            <div class="font-medium text-slate-700 dark:text-slate-200">
              {{ u.has_update ? '本次更新说明（Release Notes / Changelog）' : '当前版本说明 / Changelog 摘要' }}
            </div>
            <div class="max-h-56 overflow-auto p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 text-slate-700 dark:text-slate-300 whitespace-pre-wrap leading-relaxed font-sans">{{ notesText }}</div>
          </div>

          <div class="text-[11px] text-slate-500 dark:text-slate-400">
            🔒 安全保证：热更新自动排除 <code class="px-1 rounded bg-slate-100 dark:bg-slate-800">data/</code>（4 个 SQLite 库与上传原件）、<code class="px-1 rounded bg-slate-100 dark:bg-slate-800">venv/</code>、<code class="px-1 rounded bg-slate-100 dark:bg-slate-800">update_config.json</code>。
          </div>
        </div>

        <div class="px-5 py-3 border-t border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900 flex flex-wrap items-center justify-between gap-2">
          <button type="button" @click="checkUpdate" :disabled="u.checking || u.applying" data-testid="update-recheck-btn"
            class="h-8 px-3.5 rounded-md sgs-btn-secondary font-medium disabled:opacity-50">
            {{ u.checking ? '检查中…' : '重新检查' }}
          </button>
          <div class="flex items-center gap-2">
            <button type="button" @click="closeUpdateModal" :disabled="u.applying"
              class="h-8 px-3 rounded-md sgs-btn-secondary disabled:opacity-50">关闭</button>
            <button type="button" @click="runApply" :disabled="u.applying || u.checking || !u.has_update" data-testid="update-apply-btn"
              class="h-8 px-4 rounded-md sgs-btn-primary font-medium disabled:opacity-45">
              {{ u.applying ? '正在安全更新…' : (u.has_update ? ('一键安全更新至 v' + u.latest_version) : '当前已是最新') }}
            </button>
          </div>
        </div>
      </div>
    </div>
  `,
};

export const UpdateSettingsCard = {
  name: "UpdateSettingsCard",
  setup() {
    return {
      u: updateState,
      openModal: () => openUpdateModal({ autoCheck: true }),
      openCached: () => openUpdateModal({ autoCheck: false }),
    };
  },
  template: `
    <div data-testid="settings-update-card"
      class="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 flex flex-wrap items-center justify-between gap-4 text-xs">
      <div class="space-y-1 min-w-0">
        <div class="flex flex-wrap items-center gap-2">
          <h2 class="text-sm font-semibold text-slate-900 dark:text-slate-100">版本与在线热更新</h2>
          <span class="px-2 py-0.5 rounded-full font-mono text-[11px] border"
            :class="!u.ok && u.error
              ? 'bg-rose-50 text-rose-700 border-rose-300 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-700'
              : (u.has_update
                ? 'bg-amber-50 text-amber-800 border-amber-300 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-700'
                : 'bg-emerald-50 text-emerald-700 border-emerald-300 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-700')">
            当前 v{{ u.current_version }}
            <template v-if="u.has_update"> → 可更新至 v{{ u.latest_version }}</template>
            <template v-else-if="!u.ok && u.error"> · 检查异常</template>
          </span>
        </div>
        <p class="text-slate-500 dark:text-slate-400">
          源仓库：<code class="font-mono">{{ u.repo }}</code>（分支 {{ u.branch }}）· 兼容 Release Tag 与系统代理；更新自动跳过 <code>data/</code>、<code>venv/</code> 与 <code>update_config.json</code>。
        </p>
      </div>
      <div class="flex items-center gap-2 shrink-0">
        <button type="button" @click="openCached" class="h-8 px-3 rounded-md sgs-btn-secondary">查看详情</button>
        <button type="button" @click="openModal" data-testid="settings-check-update-btn"
          class="h-8 px-3.5 rounded-md sgs-btn-primary font-medium">
          {{ u.checking ? '检查中…' : '检查更新' }}
        </button>
      </div>
    </div>
  `,
};
