export default {
  name: "StandardLibraryPlaceholder",
  props: {
    ctx: { type: Object, required: true },
  },
  template: `
    <div class="mod-standard_library p-6 max-w-4xl">
      <div class="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-6 shadow-sm">
        <div class="flex items-center justify-between gap-4 mb-3">
          <div>
            <span class="inline-block text-xs font-medium px-2 py-0.5 rounded bg-blue-50 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300 mb-2">Phase 0 模块占位</span>
            <h2 class="text-xl font-semibold text-slate-900 dark:text-slate-100">标准库与对比</h2>
          </div>
          <span class="text-xs font-mono text-slate-500">modules/standard_library</span>
        </div>
        <p class="text-sm text-slate-600 dark:text-slate-300 leading-relaxed mb-4">
          该模块已通过 <code>app_main.py</code> 自动挂载并注册到统一单号中心。后续将承接 Excel Protocol 与标准 PDF/Word 的版本差异比对、条款库与 AI 分级解读。
        </p>
        <div class="text-xs text-slate-500 dark:text-slate-400">
          路由前缀：<code>/api/standard_library</code> · 当前模型：<code>{{ ctx.activeModel || '未配置' }}</code>
        </div>
      </div>
    </div>
  `,
};
