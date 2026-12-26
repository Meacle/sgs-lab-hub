import * as api from "/modules/compliance_audit/web/api.js";
import OrderFilePicker from "/modules/compliance_audit/web/order_file_picker.js";
import { notify, refreshConfig, refreshHistory, refreshRules, store } from "/modules/compliance_audit/web/store.js";
import {
  buildBilingualEmailDraft,
  copyHtmlToClipboard,
  makeDropHandlers,
  parsePageNumbers,
  statusBadgeClass,
} from "/modules/compliance_audit/web/util.js";
import { TaskProgressBar, useTaskProgress } from "/modules/compliance_audit/web/task_progress.js";

const { ref, reactive, computed, onMounted, onBeforeUnmount } = window.Vue;

export default {
  name: "ComplianceManualAudit",
  components: { TaskProgressBar, OrderFilePicker },
  props: { ctx: { type: Object, required: true } },
  setup(props) {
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
    const emailDraft = ref({ text: "", html: "" });

    const selectedStandard = computed(() =>
      store.standards.find((s) => String(s.id) === String(form.standard_id)) || null
    );

    const syncFromActiveOrder = (order) => {
      if (!order || !order.order_no) return;
      form.order_no = order.order_no;
      if (order.product_name) form.project = order.product_name;
    };

    const onOrderChanged = (e) => {
      syncFromActiveOrder(e?.detail?.activeOrder);
    };

    onMounted(() => {
      syncFromActiveOrder(window.HubState?.activeOrder);
      window.addEventListener("hub:order-changed", onOrderChanged);
    });
    onBeforeUnmount(() => {
      window.removeEventListener("hub:order-changed", onOrderChanged);
    });

    const pushCoreFileRecord = (rec) => {
      if (!rec?.id) return;
      if (uploadedFiles.value.some((x) => x.id === rec.id)) {
        notify(`文件「${rec.original_name}」已在当前列表中`);
        return;
      }
      uploadedFiles.value.push({
        id: rec.id,
        name: rec.original_name,
        ext: rec.ext || "",
        page_count: rec.page_count || 0,
        languages: rec.meta?.language_segments || [],
        range: "",
      });
    };

    const handleFiles = async (fileList) => {
      for (const f of Array.from(fileList || [])) {
        try {
          const res = await api.uploadCoreFile(f, form.order_no.trim());
          pushCoreFileRecord(res.file);
        } catch (err) {
          notify(err.message || "上传失败", "err");
        }
      }
    };
    const attachExistingFile = (rec) => {
      pushCoreFileRecord(rec);
      notify(`已从单号复用文件：${rec.original_name}`);
    };
    const dropHandlers = makeDropHandlers(handleFiles);

    const pickLangSegment = (f, segRange) => {
      f.range = segRange || "";
    };

    const firstPdfFile = () => {
      const fromUpload = uploadedFiles.value.find((f) => String(f.ext || "").toLowerCase() === ".pdf" || String(f.name || "").toLowerCase().endsWith(".pdf"));
      if (fromUpload) return { id: fromUpload.id, name: fromUpload.name };
      const runFiles = store.activeRun?.file_refs || store.activeRun?.files || [];
      for (const rf of runFiles) {
        if (rf?.id && (!rf.ext || rf.ext === ".pdf" || String(rf.name || rf.original_name || "").toLowerCase().endsWith(".pdf"))) {
          return { id: rf.id, name: rf.name || rf.original_name || "PDF 原件" };
        }
      }
      return null;
    };

    const openEvidencePage = (pageNo, highlight = "") => {
      const pdf = firstPdfFile();
      if (!pdf) {
        notify("当前核查未挂载 PDF 原件，无法定位高亮", "err");
        return;
      }
      props.ctx.openPdfDrawer({
        fileId: pdf.id,
        pageNo: Number(pageNo) || 1,
        title: pdf.name,
        highlight: String(highlight || "").trim().slice(0, 120),
      });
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
        } catch {
          /* fallback below */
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
      emailDraft.value = { text: "", html: "" };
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
        window.dispatchEvent(new CustomEvent("sgs:job-started"));
        const taskRes = await auditProgress.start(started.task_id, {
          initialMessage: "正在启动核查任务…",
          cancelUrl: `/api/compliance/check/${started.task_id}/abort`,
        });
        await handleAuditDone(taskRes);
      } catch (err) {
        if (err?.silent) return;
        if (err?.cancelled || auditProgress.cancelledByUser) notify("已中止本次核查");
        else notify(err.message || "核查失败", "err");
      }
    };

    const cancelAudit = () => auditProgress.cancel();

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
      emailDraft.value = buildBilingualEmailDraft(store.activeRun);
    };

    const copyText = async (txt) => {
      try {
        await navigator.clipboard.writeText(txt);
        notify("已复制纯文本到剪贴板");
      } catch {
        notify("复制失败，请手动选取", "err");
      }
    };

    const copyEmailHtml = async () => {
      try {
        await copyHtmlToClipboard(emailDraft.value.html, emailDraft.value.text);
        notify("已复制富文本 HTML 邮件（可直接粘贴至 Outlook）");
      } catch {
        notify("复制 HTML 失败，请使用纯文本复制", "err");
      }
    };

    return {
      store, form, uploadedFiles, unlockedClauses, running, auditProgress, profileResult, emailDraft, dropHandlers,
      handleFiles, attachExistingFile, pickLangSegment, openEvidencePage, parsePageNumbers, runProfile,
      startAudit, cancelAudit, unlockClause, saveAsPrecedent, openEmailDraft, copyText, copyEmailHtml,
      statusBadgeClass, notify,
      exportDocx: (id) => api.exportHistoryDocx(id).catch((e) => notify(e.message, "err")),
    };
  },
  template: `
    <div class="w-full min-w-0 space-y-4">
      <div v-if="store.standardsLoaded && store.standards.length === 0" data-testid="empty-standards-guide" class="ca-card p-5 space-y-3 border-amber-300 dark:border-amber-800 bg-amber-50/70 dark:bg-amber-950/30">
        <div class="text-sm font-semibold text-amber-900 dark:text-amber-200">首次使用引导 — 3 步开启说明书 / 标签合规核查</div>
        <div class="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
          <div class="p-3 rounded-lg bg-white/90 dark:bg-slate-900 border border-amber-200 dark:border-amber-900 space-y-2">
            <div class="font-semibold text-slate-900 dark:text-slate-100">1. 配置并启用模型</div>
            <p class="text-slate-600 dark:text-slate-300">在全局设置填入内网网关或公网 API（支持自动脱敏）。</p>
            <button type="button" @click="ctx.switchTab('settings')" class="h-7 px-3 rounded border border-slate-300 dark:border-slate-600 text-slate-800 dark:text-slate-100">配置模型</button>
          </div>
          <div class="p-3 rounded-lg bg-white/90 dark:bg-slate-900 border border-amber-200 dark:border-amber-900 space-y-2">
            <div class="font-semibold text-slate-900 dark:text-slate-100">2. 添加 / AI 提炼核查标准</div>
            <p class="text-slate-600 dark:text-slate-300">从本机标准库一键同步或直接拖入标准文件 AI 提炼条款。</p>
            <button type="button" @click="store.subTab = 'standards'" class="h-7 px-3 rounded bg-amber-600 text-white font-medium hover:opacity-90">去添加 / 提炼标准</button>
          </div>
          <div class="p-3 rounded-lg bg-white/90 dark:bg-slate-900 border border-amber-200 dark:border-amber-900 space-y-2">
            <div class="font-semibold text-slate-900 dark:text-slate-100">3. 拖入说明书并开审</div>
            <p class="text-slate-600 dark:text-slate-300">自动识别语种分区，审核完成支持 P.X 红框定位与双语邮件。</p>
            <span class="inline-block text-slate-500 dark:text-slate-400">完成前两步即可开始</span>
          </div>
        </div>
      </div>

      <div class="ca-card w-full min-w-0 p-4 space-y-3">
        <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-2.5 text-xs">
          <input v-model="form.order_no" data-testid="manual-order-no-input" placeholder="单号（如 SHHL260001）" class="h-9 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100" />
          <input v-model="form.project" data-testid="manual-project-input" placeholder="项目 / 产品名称" class="h-9 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100" />
          <select v-model="form.category" class="h-9 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100">
            <option value="manual">说明书核查</option><option value="label">标签核查</option>
          </select>
          <select v-model="form.standard_id" class="h-9 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100">
            <option value="">请选择合规标准...</option>
            <option v-for="s in store.standards" :key="s.id" :value="s.id">{{ s.code }} [{{ s.category === 'label' ? '标签' : '说明书' }}]</option>
          </select>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <label data-local-dropzone @dragover="dropHandlers.onDragover" @drop="dropHandlers.onDrop" class="ca-dropzone flex-1 min-w-[260px] block p-4 text-center cursor-pointer text-xs">
            <div class="font-medium text-slate-900 dark:text-slate-100">拖入待核查说明书 / 标签文件（PDF / DOCX / XLSX / 图片）</div>
            <div class="text-slate-500 dark:text-slate-400 mt-0.5">自动识别多语种分区胶囊，支持一键唤起电子物理卡尺测量字高 mm</div>
            <input type="file" multiple class="hidden" @change="handleFiles($event.target.files)" />
          </label>
          <OrderFilePicker :order-no="form.order_no" @pick="attachExistingFile" @error="m => notify(m, 'err')" />
        </div>

        <div v-if="uploadedFiles.length" class="space-y-2 text-xs">
          <div v-for="(f, idx) in uploadedFiles" :key="f.id" class="p-2.5 rounded-lg border border-slate-200 dark:border-slate-800 space-y-1.5">
            <div class="flex items-center justify-between gap-2">
              <div class="font-medium truncate">{{ f.name }} <span class="text-slate-400">({{ f.page_count }} 页)</span></div>
              <div class="flex gap-2 shrink-0">
                <button v-if="f.ext === '.pdf' || (f.name || '').toLowerCase().endsWith('.pdf')" @click="ctx.openPdfDrawer({ fileId: f.id, pageNo: 1, title: f.name })" class="text-emerald-600 dark:text-emerald-400 underline">卡尺预览</button>
                <button @click="uploadedFiles.splice(idx, 1)" class="text-rose-500">移除</button>
              </div>
            </div>
            <div v-if="f.languages.length" class="flex flex-wrap items-center gap-1.5">
              <span class="text-slate-500 dark:text-slate-400">语种分区:</span>
              <button @click="pickLangSegment(f, '')" class="ca-pill" :class="{ active: !f.range }">全部页</button>
              <button v-for="(seg, si) in f.languages" :key="si" @click="pickLangSegment(f, seg.range)" class="ca-pill" :class="{ active: f.range === seg.range }">
                {{ seg.lang }} ({{ seg.range }})
              </button>
            </div>
          </div>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-3 text-xs">
          <div class="flex flex-wrap items-center gap-x-5 gap-y-2">
            <label title="红旗风险扫雷：额外排查前后页参数打架、低标高宣、致命机翻反转等硬伤" class="flex items-center gap-1.5 cursor-pointer"><input type="checkbox" v-model="form.red_flag_check" />红旗风险扫雷</label>
            <label title="拼写语法检查：额外排查拼写错误、语法问题、标点格式与用词不当" class="flex items-center gap-1.5 cursor-pointer"><input type="checkbox" v-model="form.spellcheck" />拼写语法检查</label>
            <label title="增量复核锁定 PASS：二版/三版复查时自动锁定首轮已通过项" class="flex items-center gap-1.5 cursor-pointer"><input type="checkbox" v-model="form.incremental" />增量复核锁定 PASS</label>
          </div>
          <div class="flex gap-2">
            <button @click="runProfile" :disabled="!uploadedFiles.length" class="h-8 px-3 rounded sgs-btn-secondary disabled:opacity-40">产品配置画像</button>
            <button @click="startAudit(null)" :disabled="running" class="h-8 px-4 rounded sgs-btn-primary font-medium disabled:opacity-40">{{ running ? '核查中...' : '开始合规核查' }}</button>
          </div>
        </div>
        <TaskProgressBar :active="auditProgress.active" :percent="auditProgress.percent" :message="auditProgress.message" :elapsed="auditProgress.elapsed" title="说明书/标签合规核查中" cancel-text="取消核查" @cancel="cancelAudit" />
      </div>

      <div v-if="profileResult?.profile" class="ca-card p-3 text-xs space-y-1">
        <div class="font-semibold">产品配置画像：{{ profileResult.profile.category }} / {{ profileResult.profile.fitness_class || '等级未明' }}</div>
        <div class="text-slate-600 dark:text-slate-300">{{ profileResult.profile.summary }}</div>
      </div>

      <div v-if="store.activeRun" class="ca-card w-full min-w-0 p-4 space-y-3 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="font-semibold text-sm">
            第 {{ store.activeRun.round }} 轮结果：PASS {{ store.activeRun.pass_count }} / PARTIAL {{ store.activeRun.partial_count }} / FAIL {{ store.activeRun.fail_count }}
          </div>
          <div class="flex flex-wrap gap-2">
            <button @click="startAudit(store.activeRun.id)" :disabled="running" class="px-2.5 py-1 rounded border border-emerald-400 text-emerald-700 dark:text-emerald-300 disabled:opacity-40">整改复核</button>
            <button @click="openEmailDraft" data-testid="gen-email-draft-btn" class="px-2.5 py-1 rounded sgs-btn-secondary">生成双语邮件草稿</button>
            <button @click="exportDocx(store.activeRun.id)" class="px-3 py-1 rounded sgs-btn-primary">导出 Word</button>
          </div>
        </div>

        <div v-if="emailDraft.text" class="p-3 rounded-lg bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 space-y-2">
          <div class="flex flex-wrap items-center justify-between gap-2 font-medium">
            <span>中英双语客户整改邮件草稿</span>
            <div class="flex gap-2">
              <button @click="copyText(emailDraft.text)" class="px-2.5 py-1 rounded sgs-btn-secondary text-[11px]">复制纯文本</button>
              <button @click="copyEmailHtml" class="px-2.5 py-1 rounded sgs-btn-primary text-[11px]">复制 HTML 表格邮件</button>
            </div>
          </div>
          <pre class="whitespace-pre-wrap font-mono text-[11px] max-h-60 overflow-auto">{{ emailDraft.text }}</pre>
        </div>

        <div v-if="(store.activeRun.result?.red_flags || []).length" class="p-3 rounded-lg bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900 space-y-1.5">
          <div class="font-semibold text-rose-700 dark:text-rose-300">红旗风险扫雷 ({{ store.activeRun.result.red_flags.length }})</div>
          <div v-for="(rf, ri) in store.activeRun.result.red_flags" :key="ri" class="flex flex-wrap items-center gap-1.5">
            <span>[{{ rf.severity }}] {{ rf.title }}（{{ rf.location || '—' }}）：{{ rf.detail }}</span>
            <button v-for="pg in parsePageNumbers(rf.location)" :key="pg" type="button" @click="openEvidencePage(pg, rf.quote || rf.title)"
              class="px-1.5 py-0.5 rounded bg-rose-600 text-white font-mono text-[10px] hover:opacity-90">P.{{ pg }}</button>
          </div>
        </div>
        <div v-if="(store.activeRun.result?.notices || []).length" class="p-3 rounded-lg bg-sky-50 dark:bg-sky-950/30 border border-sky-200 dark:border-sky-900 text-sky-800 dark:text-sky-200 space-y-1">
          <div v-for="(n, ni) in store.activeRun.result.notices" :key="ni">{{ n }}</div>
        </div>

        <div class="space-y-2 max-h-[560px] overflow-auto min-w-0">
          <div v-for="(it, idx) in (store.activeRun.result?.items || [])" :key="idx" class="p-3 rounded-lg border border-slate-200 dark:border-slate-800 space-y-1.5">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="font-semibold">
                {{ it.clause }} · {{ it.requirement_cn }}
                <span v-if="it._locked" class="ml-1 px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[10px]">已锁定继承</span>
              </div>
              <div class="flex items-center gap-1.5 shrink-0">
                <span class="px-2 py-0.5 rounded font-medium" :class="statusBadgeClass(it.status)">{{ it.status }}</span>
                <button v-if="it._locked" @click="unlockClause(it.clause)" class="px-1.5 py-0.5 rounded border border-slate-300 dark:border-slate-600 text-[10px]">解锁重审</button>
                <button @click="saveAsPrecedent(it)" class="px-1.5 py-0.5 rounded border border-slate-300 dark:border-slate-600 text-[10px]">存入判标经验</button>
              </div>
            </div>
            <div class="text-slate-600 dark:text-slate-300 flex flex-wrap items-center gap-1.5">
              <span><b>位置：</b>{{ it.location || '—' }}</span>
              <button v-for="pg in parsePageNumbers(it.location)" :key="pg" type="button" @click="openEvidencePage(pg, it.manual_quote || it.quote || '')"
                class="px-1.5 py-0.5 rounded bg-sky-100 text-sky-800 dark:bg-sky-900/60 dark:text-sky-200 border border-sky-300 dark:border-sky-700 font-mono text-[10px] hover:opacity-85">
                P.{{ pg }}
              </button>
              <span>· <b>差异分析：</b>{{ it.gap_analysis }}</span>
            </div>
            <div v-if="it.suggested_copy" class="p-2 rounded bg-emerald-50/70 dark:bg-emerald-950/20 flex items-start justify-between gap-2">
              <span><b>建议英文范文：</b>{{ it.suggested_copy }}</span>
              <button @click="copyText(it.suggested_copy)" class="text-emerald-700 dark:text-emerald-400 shrink-0 font-medium">复制</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  `,
};
