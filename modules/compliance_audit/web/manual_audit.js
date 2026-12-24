import * as api from "/modules/compliance_audit/web/api.js";
import { notify, refreshConfig, refreshHistory, refreshRules, store } from "/modules/compliance_audit/web/store.js";
import { buildEmailDraft, makeDropHandlers, statusBadgeClass } from "/modules/compliance_audit/web/util.js";
import { TaskProgressBar, useTaskProgress } from "/modules/compliance_audit/web/task_progress.js";

const { ref, reactive, computed } = window.Vue;

export default {
  name: "ComplianceManualAudit",
  components: { TaskProgressBar },
  props: { ctx: { type: Object, required: true } },
  setup() {
    const form = reactive({
      order_no: "",
      project: "",
      category: "manual",
      standard_id: "",
      spellcheck: false,
      red_flag_check: true,
      incremental: true,
    });
    const uploadedFiles = ref([]);
    const unlockedClauses = ref([]);
    const auditProgress = useTaskProgress();
    const running = computed(() => auditProgress.active);
    const profileResult = ref(null);
    const emailDraft = ref("");

    const selectedStandard = computed(() =>
      store.standards.find((s) => String(s.id) === String(form.standard_id)) || null
    );

    const handleFiles = async (fileList) => {
      for (const f of Array.from(fileList || [])) {
        try {
          const res = await api.uploadCoreFile(f, form.order_no.trim());
          const rec = res.file;
          uploadedFiles.value.push({
            id: rec.id,
            name: rec.original_name,
            ext: rec.ext,
            page_count: rec.page_count || 0,
            languages: rec.meta?.language_segments || [],
            range: "",
          });
        } catch (err) {
          notify(err.message || "上传失败", "err");
        }
      }
    };
    const dropHandlers = makeDropHandlers(handleFiles);

    const pickLangSegment = (f, segRange) => {
      f.range = segRange || "";
    };

    const runProfile = async () => {
      if (!uploadedFiles.value.length) return;
      try {
        profileResult.value = await api.detectProductProfile(uploadedFiles.value.map((f) => ({ id: f.id, range: f.range })));
        notify("产品配置画像提取完成");
      } catch (err) {
        notify(err.message || "画像识别失败", "err");
      }
    };

    const handleAuditDone = async (taskRes) => {
      let item = null;
      if (taskRes?.id) {
        try {
          const detail = await api.getHistory(taskRes.id);
          item = detail.item || null;
        } catch (e) {
          // 回退使用任务返回结果拼装，避免详情接口短暂抖动影响结果展示
        }
      }
      if (!item) {
        const r = taskRes?.result || {};
        const s = r.summary || {};
        item = {
          ...(taskRes || {}),
          pass_count: s.pass ?? 0,
          partial_count: s.partial ?? 0,
          fail_count: s.fail ?? 0,
        };
      }
      store.activeRun = item;
      emailDraft.value = "";
      const locked = taskRes?.locked_pass_count ?? item.result?.summary?.locked_pass_count ?? 0;
      notify(`核查完成${locked ? `（锁定继承 ${locked} 条 PASS）` : ""}`);
      await refreshHistory();
    };

    const startAudit = async (parentId = null) => {
      if (running.value) return;
      await refreshConfig();
      if (!store.activeConfig) {
        notify("请先在顶栏模型切换器或【全局设置】启用模型配置", "err");
        return;
      }
      if (!selectedStandard.value) {
        notify("请先选择一份合规核查标准", "err");
        return;
      }
      if (!uploadedFiles.value.length) {
        notify("请先上传待核查的说明书或标签文件", "err");
        return;
      }
      try {
        const payload = {
          order_no: form.order_no.trim(),
          project: form.project.trim(),
          category: form.category,
          standard_id: selectedStandard.value.id,
          standard_name: selectedStandard.value.code,
          standard_content: selectedStandard.value.content,
          file_refs: uploadedFiles.value.map((f) => ({ id: f.id, range: f.range })),
          spellcheck: form.spellcheck,
          red_flag_check: form.red_flag_check,
          parent_id: parentId,
          incremental: form.incremental,
          unlocked_clauses: unlockedClauses.value,
        };
        const started = await api.startAuditStream(payload);
        const taskRes = await auditProgress.start(started.task_id, {
          initialMessage: "正在启动核查任务…",
          cancelUrl: `/api/compliance/check/${started.task_id}/abort`,
        });
        await handleAuditDone(taskRes);
      } catch (err) {
        if (err?.silent) return;
        if (err?.cancelled || auditProgress.cancelledByUser) {
          notify("已中止本次核查");
        } else {
          notify(err.message || "核查失败", "err");
        }
      }
    };

    const cancelAudit = () => {
      auditProgress.cancel();
    };

    const unlockClause = (clause) => {
      if (!unlockedClauses.value.includes(clause)) {
        unlockedClauses.value.push(clause);
        notify(`已解锁条款 ${clause}，下次复核将强制重审`);
      }
    };

    const saveAsPrecedent = async (it) => {
      try {
        await api.saveFeedbackRule({
          standard_name: store.activeRun?.standard_name || "*",
          category: store.activeRun?.category || "manual",
          clause_pattern: it.clause || "",
          ai_misjudgment: `${it.status}: ${it.gap_analysis || ""}`.slice(0, 180),
          lab_rule: prompt("请输入实验室确认的判标尺度：", it.gap_analysis || "") || "",
          expected_tendency: it.status || "GUIDANCE",
          enabled: true,
        });
        notify("已存入判标经验库");
        await refreshRules();
      } catch (err) {
        notify(err.message || "保存先例失败", "err");
      }
    };

    const openEmailDraft = () => {
      emailDraft.value = buildEmailDraft(store.activeRun);
    };

    const copyText = async (txt) => {
      try {
        await navigator.clipboard.writeText(txt);
        notify("已复制到剪贴板");
      } catch {
        notify("复制失败，请手动选取", "err");
      }
    };

    return {
      store, form, uploadedFiles, unlockedClauses, running, auditProgress, profileResult, emailDraft, dropHandlers,
      handleFiles, pickLangSegment, runProfile, startAudit, cancelAudit, unlockClause, saveAsPrecedent,
      openEmailDraft, copyText, statusBadgeClass,
      exportDocx: (id) => api.exportHistoryDocx(id).catch((e) => notify(e.message, "err")),
    };
  },
  template: `
    <div class="w-full min-w-0 space-y-4">
      <div v-if="store.standardsLoaded && store.standards.length === 0" data-testid="empty-standards-guide" class="p-4 rounded-xl bg-amber-50 dark:bg-amber-950/30 border border-amber-300 dark:border-amber-800 flex flex-wrap items-center justify-between gap-3">
        <div class="space-y-1 text-xs">
          <div class="text-sm font-semibold text-amber-900 dark:text-amber-200">还没有可用的核查标准，先添加标准或让 AI 从标准库提炼说明书/标签要求</div>
          <p class="text-amber-800 dark:text-amber-300">添加或提炼入库后，下方「核查标准」下拉框会立即可选。</p>
        </div>
        <button @click="store.subTab = 'standards'" class="px-4 py-2 rounded-lg bg-amber-600 text-white text-xs font-semibold hover:opacity-90">去添加 / AI 提炼核查标准</button>
      </div>

      <div class="ca-card w-full min-w-0 p-4 space-y-3">
        <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-2.5 text-xs">
          <input v-model="form.order_no" placeholder="单号（如 SHHL260001）" class="h-9 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
          <input v-model="form.project" placeholder="项目 / 产品名称" class="h-9 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
          <select v-model="form.category" class="h-9 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
            <option value="manual">说明书核查</option><option value="label">标签核查</option>
          </select>
          <select v-model="form.standard_id" class="h-9 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
            <option value="">请选择合规标准...</option>
            <option v-for="s in store.standards" :key="s.id" :value="s.id">{{ s.code }} [{{ s.category === 'label' ? '标签' : '说明书' }}]</option>
          </select>
        </div>

        <label data-local-dropzone @dragover="dropHandlers.onDragover" @drop="dropHandlers.onDrop" class="ca-dropzone block p-4 text-center cursor-pointer text-xs">
          <div class="font-medium">拖入待核查说明书 / 标签文件（PDF / DOCX / XLSX / 图片）</div>
          <div class="text-slate-500 mt-0.5">自动识别多语种分区胶囊，支持一键唤起电子物理卡尺测量字高 mm</div>
          <input type="file" multiple class="hidden" @change="handleFiles($event.target.files)" />
        </label>

        <div v-if="uploadedFiles.length" class="space-y-2 text-xs">
          <div v-for="(f, idx) in uploadedFiles" :key="f.id" class="p-2.5 rounded-lg border border-slate-200 dark:border-slate-800 space-y-1.5">
            <div class="flex items-center justify-between gap-2">
              <div class="font-medium truncate">{{ f.name }} <span class="text-slate-400">({{ f.page_count }} 页)</span></div>
              <div class="flex gap-2 shrink-0">
                <button v-if="f.ext === '.pdf'" @click="ctx.openPdfDrawer({ fileId: f.id, pageNo: 1, title: f.name })" class="text-emerald-600 underline">卡尺预览</button>
                <button @click="uploadedFiles.splice(idx, 1)" class="text-rose-500">移除</button>
              </div>
            </div>
            <div v-if="f.languages.length" class="flex flex-wrap items-center gap-1.5">
              <span class="text-slate-500">语种分区:</span>
              <button @click="pickLangSegment(f, '')" class="ca-pill" :class="{ active: !f.range }">全部页</button>
              <button v-for="(seg, si) in f.languages" :key="si" @click="pickLangSegment(f, seg.range)" class="ca-pill" :class="{ active: f.range === seg.range }">
                {{ seg.lang }} ({{ seg.range }})
              </button>
            </div>
          </div>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-3 text-xs">
          <div class="flex flex-wrap items-center gap-x-5 gap-y-2">
            <label title="红旗风险扫雷：额外排查前后页参数打架、低标高宣、致命机翻反转等硬伤" class="flex items-center gap-1.5 cursor-pointer"><input type="checkbox" v-model="form.red_flag_check" />红旗风险扫雷 <span class="inline-flex items-center justify-center w-4 h-4 rounded-full bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300 text-[10px] cursor-help select-none" title="红旗风险扫雷：额外排查前后页参数打架、低标高宣、致命机翻反转等硬伤">?</span></label>
            <label title="拼写语法检查：额外排查说明书/标签中的拼写错误、语法问题、标点格式与用词不当" class="flex items-center gap-1.5 cursor-pointer"><input type="checkbox" v-model="form.spellcheck" />拼写语法检查 <span class="inline-flex items-center justify-center w-4 h-4 rounded-full bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300 text-[10px] cursor-help select-none" title="拼写语法检查：额外排查说明书/标签中的拼写错误、语法问题、标点格式与用词不当">?</span></label>
            <label title="增量复核锁定 PASS：二版/三版复查时自动锁定首轮已通过且未改动的页面，只重审不合格项和改动页，防误判提速" class="flex items-center gap-1.5 cursor-pointer"><input type="checkbox" v-model="form.incremental" />增量复核锁定 PASS <span class="inline-flex items-center justify-center w-4 h-4 rounded-full bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300 text-[10px] cursor-help select-none" title="增量复核锁定 PASS：二版/三版复查时自动锁定首轮已通过且未改动的页面，只重审不合格项和改动页，防误判提速">?</span></label>
          </div>
          <div class="flex gap-2">
            <button @click="runProfile" :disabled="!uploadedFiles.length" class="h-8 px-3 rounded border border-slate-300 dark:border-slate-700 disabled:opacity-40">产品配置画像</button>
            <button @click="startAudit(null)" :disabled="running" class="h-8 px-4 rounded bg-slate-900 dark:bg-emerald-600 text-white disabled:opacity-40">{{ running ? '核查中...' : '开始合规核查' }}</button>
          </div>
        </div>
        <TaskProgressBar :active="auditProgress.active" :percent="auditProgress.percent" :message="auditProgress.message" :elapsed="auditProgress.elapsed" title="说明书/标签合规核查中" cancel-text="取消核查" @cancel="cancelAudit" />
      </div>

      <div v-if="profileResult?.profile" class="ca-card p-3 text-xs space-y-1">
        <div class="font-semibold">产品配置画像：{{ profileResult.profile.category }} / {{ profileResult.profile.fitness_class || '等级未明' }}</div>
        <div class="text-slate-600 dark:text-slate-300">{{ profileResult.profile.summary }}</div>
      </div>

      <!-- 核查结果 -->
      <div v-if="store.activeRun" class="ca-card w-full min-w-0 p-4 space-y-3 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="font-semibold text-sm">
            第 {{ store.activeRun.round }} 轮结果：PASS {{ store.activeRun.pass_count }} / PARTIAL {{ store.activeRun.partial_count }} / FAIL {{ store.activeRun.fail_count }}
          </div>
          <div class="flex gap-2">
            <button @click="startAudit(store.activeRun.id)" :disabled="running" class="px-2.5 py-1 rounded border border-emerald-400 text-emerald-700 dark:text-emerald-300 disabled:opacity-40">整改复核</button>
            <button @click="openEmailDraft" class="px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700">生成双语邮件草稿</button>
            <button @click="exportDocx(store.activeRun.id)" class="px-3 py-1 rounded bg-slate-900 dark:bg-emerald-600 text-white">导出 Word</button>
          </div>
        </div>

        <div v-if="emailDraft" class="p-3 rounded-lg bg-slate-50 dark:bg-slate-800 space-y-1.5">
          <div class="flex justify-between font-medium"><span>客户整改邮件草稿</span><button @click="copyText(emailDraft)" class="text-emerald-600">复制</button></div>
          <pre class="whitespace-pre-wrap font-mono text-[11px]">{{ emailDraft }}</pre>
        </div>

        <div v-if="(store.activeRun.result?.red_flags || []).length" class="p-3 rounded-lg bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900 space-y-1">
          <div class="font-semibold text-rose-700 dark:text-rose-300">红旗风险扫雷 ({{ store.activeRun.result.red_flags.length }})</div>
          <div v-for="(rf, ri) in store.activeRun.result.red_flags" :key="ri">[{{ rf.severity }}] {{ rf.title }}（{{ rf.location }}）：{{ rf.detail }}</div>
        </div>
        <div v-if="(store.activeRun.result?.notices || []).length" class="p-3 rounded-lg bg-sky-50 dark:bg-sky-950/30 border border-sky-200 dark:border-sky-900 text-sky-800 dark:text-sky-200 space-y-1">
          <div v-for="(n, ni) in store.activeRun.result.notices" :key="ni">{{ n }}</div>
        </div>

        <div class="space-y-2 max-h-[560px] overflow-auto min-w-0">
          <div v-for="(it, idx) in (store.activeRun.result?.items || [])" :key="idx" class="p-3 rounded-lg border border-slate-200 dark:border-slate-800 space-y-1">
            <div class="flex items-center justify-between gap-2">
              <div class="font-semibold">
                {{ it.clause }} · {{ it.requirement_cn }}
                <span v-if="it._locked" class="ml-1 px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[10px]">已锁定继承</span>
              </div>
              <div class="flex items-center gap-1.5 shrink-0">
                <span class="px-2 py-0.5 rounded font-medium" :class="statusBadgeClass(it.status)">{{ it.status }}</span>
                <button v-if="it._locked" @click="unlockClause(it.clause)" class="px-1.5 py-0.5 rounded border text-[10px]">解锁重审</button>
                <button @click="saveAsPrecedent(it)" class="px-1.5 py-0.5 rounded border text-[10px]">存入判标经验</button>
              </div>
            </div>
            <div class="text-slate-600 dark:text-slate-300"><b>位置：</b>{{ it.location || '—' }} · <b>差异分析：</b>{{ it.gap_analysis }}</div>
            <div v-if="it.suggested_copy" class="p-2 rounded bg-emerald-50/70 dark:bg-emerald-950/20 flex items-start justify-between gap-2">
              <span><b>建议英文范文：</b>{{ it.suggested_copy }}</span>
              <button @click="copyText(it.suggested_copy)" class="text-emerald-700 shrink-0">复制</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  `,
};
