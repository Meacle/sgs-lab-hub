// 全局设置：数据安全（发送公网 API 前自动脱敏）与 SQLite 全库热备份/安全恢复
const { ref, reactive, onMounted } = window.Vue;

export default {
  name: "BackupPanel",
  emits: ["toast"],
  setup(_, { emit }) {
    const sec = reactive({
      enabled: false,
      redact_email: true,
      redact_phone: true,
      customWordsText: "",
    });
    const savingSec = ref(false);
    const exporting = ref("");
    const restoring = ref(false);
    const dragOver = ref(false);
    const restoreResult = ref(null);
    const restoreError = ref("");

    const loadSecurity = async () => {
      try {
        const res = await fetch("/api/core/security/settings");
        if (!res.ok) return;
        const data = await res.json();
        const s = data.settings || {};
        sec.enabled = !!s.enabled;
        sec.redact_email = s.redact_email !== false;
        sec.redact_phone = s.redact_phone !== false;
        sec.customWordsText = Array.isArray(s.custom_words) ? s.custom_words.join("\n") : "";
      } catch {
        /* ignore */
      }
    };

    const saveSecurity = async () => {
      savingSec.value = true;
      try {
        const words = sec.customWordsText.split(/[\r\n,，;；]+/).map((s) => s.trim()).filter(Boolean);
        const res = await fetch("/api/core/security/settings", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            enabled: sec.enabled,
            redact_email: sec.redact_email,
            redact_phone: sec.redact_phone,
            custom_words: words,
          }),
        });
        if (!res.ok) throw new Error(`保存失败 (${res.status})`);
        emit("toast", sec.enabled ? "已开启公网 API 自动脱敏策略" : "已保存脱敏设置（当前未开启）");
      } catch (err) {
        emit("toast", err?.message || "保存脱敏设置失败");
      } finally {
        savingSec.value = false;
      }
    };

    const exportBackup = async (includeUploads) => {
      exporting.value = includeUploads ? "full" : "db";
      try {
        const res = await fetch(`/api/core/backup/export?include_uploads=${includeUploads ? "true" : "false"}`);
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.detail || `导出失败 (${res.status})`);
        }
        const hdr = res.headers.get("X-Backup-Filename") || "";
        const fname = hdr ? decodeURIComponent(hdr) : "sgs-lab-hub-backup.zip";
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = fname;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        emit("toast", `热备份导出成功：${fname}`);
      } catch (err) {
        emit("toast", err?.message || "导出备份失败");
      } finally {
        exporting.value = "";
      }
    };

    const doRestore = async (file) => {
      if (!file) return;
      if (!file.name.toLowerCase().endsWith(".zip")) {
        restoreError.value = "请选择合法的备份 .zip 文件";
        return;
      }
      if (!confirm(`确定使用「${file.name}」恢复数据？\n恢复前系统会自动在 data/_pre_restore_bak/ 保存当前回滚快照。`)) return;
      restoring.value = true;
      restoreError.value = "";
      restoreResult.value = null;
      try {
        const fd = new FormData();
        fd.append("file", file);
        const res = await fetch("/api/core/backup/restore", { method: "POST", body: fd });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `恢复失败 (${res.status})`);
        restoreResult.value = data;
        emit("toast", "备份已安全恢复，请刷新页面");
      } catch (err) {
        restoreError.value = err?.message || "恢复失败";
        emit("toast", restoreError.value);
      } finally {
        restoring.value = false;
      }
    };

    const onDropRestore = (e) => {
      e.preventDefault();
      e.stopPropagation();
      dragOver.value = false;
      const f = e.dataTransfer?.files?.[0];
      if (f) doRestore(f);
    };

    const onFileChange = (e) => {
      const f = e.target.files?.[0];
      e.target.value = "";
      if (f) doRestore(f);
    };

    const reloadPage = () => window.location.reload();

    onMounted(loadSecurity);

    return {
      sec, savingSec, exporting, restoring, dragOver, restoreResult, restoreError,
      saveSecurity, exportBackup, onDropRestore, onFileChange, reloadPage,
    };
  },
  template: `
    <div class="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start">
      <!-- 发送公网 API 前自动脱敏 -->
      <div class="xl:col-span-6 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3.5 text-xs">
        <div class="flex items-start justify-between gap-3">
          <div>
            <h2 class="text-sm font-semibold text-slate-900 dark:text-slate-100">数据安全 · 发送公网 API 前自动脱敏</h2>
            <p class="text-slate-500 dark:text-slate-400 mt-0.5">仅在目标模型为 ☁️ 公网 API 时在发包前替换敏感文本，绝不修改本地原件；内网/本地模型自动直通。</p>
          </div>
          <label class="inline-flex items-center gap-2 shrink-0 cursor-pointer select-none font-medium text-slate-800 dark:text-slate-200">
            <input type="checkbox" v-model="sec.enabled" data-testid="sanitization-toggle" />
            <span>{{ sec.enabled ? '已开启' : '已关闭' }}</span>
          </label>
        </div>

        <div class="flex flex-wrap gap-4 pt-1">
          <label class="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" v-model="sec.redact_email" />自动替换邮箱 → <code class="px-1 rounded bg-slate-100 dark:bg-slate-800">[REDACTED_EMAIL]</code></label>
          <label class="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" v-model="sec.redact_phone" />自动替换电话 → <code class="px-1 rounded bg-slate-100 dark:bg-slate-800">[REDACTED_PHONE]</code></label>
        </div>

        <div class="space-y-1">
          <label class="block text-slate-500 dark:text-slate-400">自定义敏感词（每行或逗号分隔，如客户公司名 / 品牌代号）</label>
          <textarea v-model="sec.customWordsText" rows="3" placeholder="例如：&#10;Acme Fitness Ltd.&#10;保密项目代号-X9"
            class="w-full p-2.5 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100"></textarea>
        </div>

        <div class="flex justify-end">
          <button type="button" @click="saveSecurity" :disabled="savingSec" data-testid="save-sanitization-btn"
            class="h-8 px-4 rounded-md bg-slate-900 dark:bg-emerald-600 text-white font-medium disabled:opacity-50">
            {{ savingSec ? '保存中…' : '保存脱敏策略' }}
          </button>
        </div>
      </div>

      <!-- 一键全库热备份与安全恢复 -->
      <div class="xl:col-span-6 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3.5 text-xs">
        <div>
          <h2 class="text-sm font-semibold text-slate-900 dark:text-slate-100">全库一致性热备份 & 安全恢复</h2>
          <p class="text-slate-500 dark:text-slate-400 mt-0.5">强制使用 SQLite <code>Connection.backup()</code> 一致性快照打包 <code>core / library / compliance / report</code> 四库，恢复前自动执行 Zip-Slip 防护、完整性校验与回滚点备份。</p>
        </div>

        <div class="flex flex-wrap gap-2">
          <button type="button" @click="exportBackup(false)" :disabled="!!exporting" data-testid="backup-export-db-btn"
            class="h-9 px-3.5 rounded-md bg-slate-900 dark:bg-emerald-600 text-white font-medium disabled:opacity-50">
            {{ exporting === 'db' ? '备份打包中…' : '导出数据库轻量备份 (ZIP)' }}
          </button>
          <button type="button" @click="exportBackup(true)" :disabled="!!exporting" data-testid="backup-export-full-btn"
            class="h-9 px-3.5 rounded-md border border-slate-300 dark:border-slate-600 text-slate-800 dark:text-slate-100 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50">
            {{ exporting === 'full' ? '打包含附件中…' : '导出完整备份含附件 (ZIP)' }}
          </button>
        </div>

        <label data-local-dropzone
          @dragover.prevent.stop="dragOver = true" @dragleave="dragOver = false" @drop="onDropRestore"
          class="block rounded-xl border-2 border-dashed p-4 text-center cursor-pointer transition"
          :class="dragOver ? 'border-emerald-500 bg-emerald-50/50 dark:bg-emerald-950/30' : 'border-slate-300 dark:border-slate-700 hover:border-emerald-500'">
          <div class="font-medium text-slate-800 dark:text-slate-200">{{ restoring ? '正在校验并恢复数据库…' : '拖入或点击上传备份 ZIP 执行安全恢复' }}</div>
          <div class="text-slate-500 dark:text-slate-400 mt-0.5">自动生成回滚快照至 <code>data/_pre_restore_bak/</code>，失败绝不覆盖原库</div>
          <input type="file" accept=".zip" class="hidden" @change="onFileChange" />
        </label>

        <div v-if="restoreError" class="p-2.5 rounded-lg bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900 text-rose-700 dark:text-rose-300">{{ restoreError }}</div>
        <div v-if="restoreResult" class="p-3 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-emerald-800 dark:text-emerald-200 flex items-center justify-between gap-2">
          <span>{{ restoreResult.message }}</span>
          <button type="button" @click="reloadPage" class="px-2.5 py-1 rounded bg-emerald-600 text-white font-medium shrink-0">刷新页面</button>
        </div>
      </div>
    </div>
  `,
};
