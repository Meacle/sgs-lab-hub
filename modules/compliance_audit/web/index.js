export default {
  name: "ComplianceAuditPlaceholder",
  props: {
    ctx: { type: Object, required: true },
  },
  template: `
    <div class="mod-compliance_audit p-6 max-w-4xl">
      <div class="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-6 shadow-sm">
        <div class="flex items-center justify-between gap-4 mb-3">
          <div>
            <span class="inline-block text-xs font-medium px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300 mb-2">Phase 0 模块占位</span>
            <h2 class="text-xl font-semibold text-slate-900 dark:text-slate-100">说明书与合规核查</h2>
          </div>
          <span class="text-xs font-mono text-slate-500">modules/compliance_audit</span>
        </div>
        <p class="text-sm text-slate-600 dark:text-slate-300 leading-relaxed mb-4">
          该模块已通过 <code>app_main.py</code> 自动挂载并注册到统一单号中心。后续将复用共享底座的 <code>file_vault</code>（多语种分区、红框高亮渲染、电子物理卡尺）与 <code>llm_gateway</code>（Magpie 网关）。
        </p>
        <div class="text-xs text-slate-500 dark:text-slate-400">
          路由前缀：<code>/api/compliance_audit</code> · 当前模型：<code>{{ ctx.activeModel || '未配置' }}</code>
        </div>
      </div>
    </div>
  `,
};
