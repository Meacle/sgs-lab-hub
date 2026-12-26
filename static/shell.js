import { MODEL_PRESETS, createModelSettings } from "./settings_helpers.js";
import { hubState } from "./hub_state.js";
import OrderBar from "./order_bar.js";
import JobTracker from "./job_tracker.js";
import BackupPanel from "./backup_panel.js";
const { createApp, ref, reactive, computed, onMounted, onBeforeUnmount, shallowReactive, nextTick } = window.Vue;

const MODULE_TABS = ["standard_library", "compliance_audit", "lab_report"];

export async function uploadFileToVault(file, { orderNo = "", module = "core" } = {}) {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("order_no", orderNo);
  fd.append("module", module);
  const res = await fetch("/api/core/files/upload", { method: "POST", body: fd });
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(msg || `上传失败 (${res.status})`);
  }
  return res.json();
}

export function attachDropPaste(target, onFiles) {
  const handleDrop = (e) => {
    e.preventDefault();
    const list = Array.from(e.dataTransfer?.files || []);
    if (list.length) onFiles(list);
  };
  const handlePaste = (e) => {
    const list = Array.from(e.clipboardData?.files || []);
    if (list.length) onFiles(list);
  };
  target.addEventListener("drop", handleDrop);
  target.addEventListener("paste", handlePaste);
  return () => {
    target.removeEventListener("drop", handleDrop);
    target.removeEventListener("paste", handlePaste);
  };
}

const app = createApp({
  components: { OrderBar, JobTracker, BackupPanel },
  setup() {
    const dark = ref(localStorage.getItem("sgs_theme") === "dark");
    const version = ref("1.3.0");
    const activeTab = ref("compliance_audit");
    const modules = ref([]);
    const configs = ref([]);
    const activeConfigId = ref("");
    const orders = ref([]);
    const orderQuery = ref("");
    const files = ref([]);
    const toast = ref("");
    const dragActive = ref(false);
    const updateStatus = reactive({ has_update: false, latest_version: "", error: "" });

    const newOrder = reactive({ order_no: "", product_name: "" });
    const cfgForm = reactive({
      id: "", name: "", base_url: "", model: "", api_key: "", route_group: "", text_only: false,
    });

    const loadedComponents = shallowReactive({});
    const moduleLoading = ref(true);
    const moduleError = ref("");

    const pdfImgRef = ref(null);
    const pdfDrawer = reactive({
      open: false, fileId: "", pageNo: 1, title: "", highlight: "", meta: null, cropMeta: null,
    });
    const caliper = reactive({ dragging: false, x0: 0, y0: 0, x1: 0, y1: 0 });

    const navItems = [
      { key: "compliance_audit", label: "说明书与标签核查", icon: "✓", group: "核心主业" },
      { key: "overview", label: "工作台总览 / 单号中心", icon: "▦", group: "辅助工具" },
      { key: "standard_library", label: "标准库与对比", icon: "◫", group: "辅助工具" },
      { key: "lab_report", label: "测试报告生成", icon: "▤", group: "辅助工具" },
      { key: "settings", label: "全局设置", icon: "⚙", group: "系统" },
    ];

    const modelSettings = createModelSettings(cfgForm, { showToast: (m) => showToast(m), loadConfigs: () => loadConfigs() });
    const {
      modelOptions, modelSearch, modelFetching, modelFetchError, modelFetchMessage,
      editingHasKey, filteredModelOptions, applyPreset, fetchModels, editConfig, resetCfgForm, saveConfig,
    } = modelSettings;
    const modelPresets = MODEL_PRESETS;
    const visionNotice = ref("");

    const activeConfig = computed(() => configs.value.find((c) => c.id === activeConfigId.value) || null);
    const activeModel = computed(() => (activeConfig.value ? activeConfig.value.model || activeConfig.value.name : ""));
    const activeSecurity = computed(() => activeConfig.value?.security || null);

    const pdfRenderUrl = computed(() => {
      if (!pdfDrawer.open || !pdfDrawer.fileId) return "";
      const q = new URLSearchParams({ dpi: "140" });
      if (pdfDrawer.highlight) q.set("highlight", pdfDrawer.highlight);
      return `/api/core/files/${pdfDrawer.fileId}/page/${pdfDrawer.pageNo}/render?${q.toString()}`;
    });

    const caliperRectStyle = computed(() => {
      if (!caliper.dragging && (caliper.x1 === caliper.x0 || caliper.y1 === caliper.y0)) return null;
      const left = Math.min(caliper.x0, caliper.x1) * 100;
      const top = Math.min(caliper.y0, caliper.y1) * 100;
      const width = Math.abs(caliper.x1 - caliper.x0) * 100;
      const height = Math.abs(caliper.y1 - caliper.y0) * 100;
      return { left: `${left}%`, top: `${top}%`, width: `${width}%`, height: `${height}%` };
    });

    const applyTheme = () => {
      document.documentElement.classList.toggle("dark", dark.value);
      localStorage.setItem("sgs_theme", dark.value ? "dark" : "light");
    };

    const toggleTheme = () => {
      dark.value = !dark.value;
      applyTheme();
    };

    const showToast = (msg) => {
      toast.value = msg;
      setTimeout(() => {
        if (toast.value === msg) toast.value = "";
      }, 2800);
    };

    const loadHealth = async () => {
      const r = await fetch("/api/core/health");
      if (r.ok) {
        const d = await r.json();
        version.value = d.version || version.value;
      }
    };

    const loadModules = async () => {
      const r = await fetch("/api/core/modules");
      if (r.ok) {
        const d = await r.json();
        modules.value = d.items || [];
      }
    };

    const loadConfigs = async () => {
      const r = await fetch("/api/core/configs");
      if (r.ok) {
        const d = await r.json();
        configs.value = d.items || [];
        const act = configs.value.find((c) => c.is_active);
        activeConfigId.value = act ? act.id : "";
      }
    };

    const activateConfig = async (id) => {
      if (!id) return;
      const r = await fetch(`/api/core/configs/${id}/activate`, { method: "POST" });
      if (r.ok) {
        activeConfigId.value = id;
        await loadConfigs();
        showToast("已切换当前模型配置");
      }
    };


    const deleteConfig = async (id) => {
      const r = await fetch(`/api/core/configs/${id}`, { method: "DELETE" });
      if (r.ok) await loadConfigs();
    };

    const loadOrders = async () => {
      const q = encodeURIComponent(orderQuery.value.trim());
      const r = await fetch(`/api/core/orders?q=${q}`);
      if (r.ok) {
        const d = await r.json();
        orders.value = d.items || [];
      }
    };

    const createOrder = async () => {
      if (!newOrder.order_no.trim()) return;
      const r = await fetch("/api/core/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ order_no: newOrder.order_no.trim(), product_name: newOrder.product_name.trim() }),
      });
      if (r.ok) {
        newOrder.order_no = "";
        newOrder.product_name = "";
        await loadOrders();
      }
    };

    const loadFiles = async () => {
      const r = await fetch("/api/core/files");
      if (r.ok) {
        const d = await r.json();
        files.value = d.items || [];
      }
    };

    const handleUploadFiles = async (fileList) => {
      const ordNo = hubState.activeOrder?.order_no || "";
      for (const f of fileList) {
        try {
          await uploadFileToVault(f, { orderNo: ordNo, module: activeTab.value === "overview" ? "core" : activeTab.value });
        } catch (err) {
          console.error(err);
        }
      }
      await loadFiles();
    };

    const onQuickFileInput = (e) => {
      const list = Array.from(e.target.files || []);
      if (list.length) handleUploadFiles(list);
      e.target.value = "";
    };

    const switchTab = async (tab) => {
      activeTab.value = tab;
      moduleError.value = "";
      if (tab === "overview") {
        await Promise.all([loadOrders(), loadFiles()]);
        return;
      }
      if (!MODULE_TABS.includes(tab)) return;
      if (loadedComponents[tab]) { moduleLoading.value = false; return; }
      moduleLoading.value = true;
      moduleError.value = "";
      try {
        const mod = await import(`/modules/${tab}/web/index.js`);
        loadedComponents[tab] = mod.default;
      } catch (err) {
        moduleError.value = String(err?.message || err);
      } finally {
        moduleLoading.value = false;
      }
    };

    const navigate = async (tab, params = {}) => {
      await switchTab(tab);
      const detail = { module: tab, ...params };
      window.__SGS_PENDING_NAV = detail;
      await nextTick();
      window.dispatchEvent(new CustomEvent("sgs:module-navigate", { detail }));
    };

    const checkUpdate = async () => {
      try {
        const r = await fetch("/api/core/update/check", { method: "POST" });
        if (r.ok) {
          const d = await r.json();
          Object.assign(updateStatus, d);
        }
      } catch (err) {
        updateStatus.error = String(err);
      }
    };

    const loadPdfMeta = async () => {
      const r = await fetch(`/api/core/files/${pdfDrawer.fileId}/page/${pdfDrawer.pageNo}/meta`);
      if (r.ok) pdfDrawer.meta = await r.json();
    };

    const openPdfDrawer = async ({ fileId, pageNo = 1, title = "", highlight = "" }) => {
      pdfDrawer.fileId = fileId;
      pdfDrawer.pageNo = pageNo;
      pdfDrawer.title = title;
      pdfDrawer.highlight = highlight;
      pdfDrawer.cropMeta = null;
      caliper.x0 = caliper.y0 = caliper.x1 = caliper.y1 = 0;
      pdfDrawer.open = true;
      await loadPdfMeta();
    };

    const stepPdfPage = async (delta) => {
      const next = pdfDrawer.pageNo + delta;
      if (next < 1 || (pdfDrawer.meta && next > pdfDrawer.meta.total_pages)) return;
      pdfDrawer.pageNo = next;
      pdfDrawer.cropMeta = null;
      await loadPdfMeta();
    };

    const _normPos = (e) => {
      const rect = pdfImgRef.value?.getBoundingClientRect();
      if (!rect) return null;
      return {
        x: Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)),
        y: Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height)),
      };
    };

    const startCaliper = (e) => {
      const p = _normPos(e);
      if (!p) return;
      caliper.dragging = true;
      caliper.x0 = caliper.x1 = p.x;
      caliper.y0 = caliper.y1 = p.y;
    };

    const moveCaliper = (e) => {
      if (!caliper.dragging) return;
      const p = _normPos(e);
      if (!p) return;
      caliper.x1 = p.x;
      caliper.y1 = p.y;
    };

    const endCaliper = async () => {
      if (!caliper.dragging) return;
      caliper.dragging = false;
      const x0 = Math.min(caliper.x0, caliper.x1);
      const y0 = Math.min(caliper.y0, caliper.y1);
      const x1 = Math.max(caliper.x0, caliper.x1);
      const y1 = Math.max(caliper.y0, caliper.y1);
      if (x1 - x0 < 0.01 || y1 - y0 < 0.01) return;
      const q = new URLSearchParams({ x0: x0.toFixed(5), y0: y0.toFixed(5), x1: x1.toFixed(5), y1: y1.toFixed(5) });
      const r = await fetch(`/api/core/files/${pdfDrawer.fileId}/page/${pdfDrawer.pageNo}/crop?${q.toString()}`);
      if (r.ok) {
        const hdr = r.headers.get("X-Crop-Meta");
        if (hdr) pdfDrawer.cropMeta = JSON.parse(hdr);
      }
    };

    const shellCtx = reactive({
      activeModel,
      activeOrder: computed(() => hubState.activeOrder),
      uploadFile: uploadFileToVault,
      attachDropPaste,
      openPdfDrawer,
      switchTab,
      navigate,
      toast: showToast,
    });

    // 全局防误拖跳页
    let dragCounter = 0;
    let lastDragAt = 0;
    const isLocalDropTarget = (e) => {
      const t = e.target;
      return !!(t && typeof t.closest === "function" && t.closest("[data-local-dropzone]"));
    };
    const resetDragState = () => { dragCounter = 0; dragActive.value = false; };
    const onWinDragEnter = (e) => {
      if (!e.dataTransfer?.types?.includes("Files")) return;
      if (isLocalDropTarget(e)) { resetDragState(); return; }
      e.preventDefault();
      dragCounter++;
      lastDragAt = Date.now();
      dragActive.value = true;
    };
    const onWinDragOver = (e) => {
      if (!e.dataTransfer?.types?.includes("Files")) return;
      if (isLocalDropTarget(e)) { resetDragState(); return; }
      e.preventDefault();
      lastDragAt = Date.now();
      if (!dragActive.value) dragActive.value = true;
    };
    const onWinDragLeave = (e) => {
      dragCounter = Math.max(0, dragCounter - 1);
      if (dragCounter === 0 || !e.relatedTarget) resetDragState();
    };
    // 捕获阶段兜底：即使局部组件 stopPropagation，松手也必定清除遮罩且不抢传到共享文件库
    const onWinDropCapture = (e) => {
      resetDragState();
      if (isLocalDropTarget(e)) return;
    };
    const onWinDrop = (e) => {
      resetDragState();
      if (isLocalDropTarget(e)) return;
      e.preventDefault();
      const list = Array.from(e.dataTransfer?.files || []);
      if (list.length) handleUploadFiles(list);
    };
    const onWinDragEnd = () => resetDragState();
    const onWinBlur = () => resetDragState();
    const onWinPaste = (e) => {
      const list = Array.from(e.clipboardData?.files || []);
      if (list.length) handleUploadFiles(list);
    };

    let noticeTimer = null;
    let dragWatchTimer = null;
    let visionHideTimer = null;
    let noticePolling = false;

    const showVisionNotice = (msg) => {
      if (!msg) return;
      visionNotice.value = String(msg);
      if (visionHideTimer) clearTimeout(visionHideTimer);
      visionHideTimer = setTimeout(() => { visionNotice.value = ""; visionHideTimer = null; }, 9000);
    };
    const dismissVisionNotice = () => {
      visionNotice.value = "";
      if (visionHideTimer) { clearTimeout(visionHideTimer); visionHideTimer = null; }
    };
    const pollNotices = async () => {
      if (noticePolling || document.hidden) return;
      noticePolling = true;
      try {
        const r = await fetch("/api/core/notices", { cache: "no-store" });
        if (r.ok) {
          const d = await r.json();
          if (Array.isArray(d?.items) && d.items.length) {
            showVisionNotice(d.items[d.items.length - 1]);
          }
        }
      } catch { /* 通知接口未就绪时静默忽略 */
      } finally {
        noticePolling = false;
      }
    };
    const onLlmNotice = (e) => {
      const msg = e.detail?.message || e.detail;
      if (typeof msg === "string" && msg.trim()) showVisionNotice(msg.trim());
    };

    onMounted(async () => {
      applyTheme();
      window.addEventListener("dragenter", onWinDragEnter);
      window.addEventListener("dragover", onWinDragOver);
      window.addEventListener("dragleave", onWinDragLeave);
      window.addEventListener("drop", onWinDrop);
      window.addEventListener("drop", onWinDropCapture, true);
      window.addEventListener("dragend", onWinDragEnd);
      window.addEventListener("blur", onWinBlur);
      window.addEventListener("paste", onWinPaste);
      window.addEventListener("sgs:llm-notice", onLlmNotice);
      noticeTimer = setInterval(pollNotices, 6000);
      window.SGSHub = {
        uploadFile: uploadFileToVault,
        attachDropPaste,
        openPdfDrawer,
        switchTab,
        navigate,
        toast: showToast,
        getActiveOrder: () => hubState.activeOrder,
      };
      await Promise.all([
        loadHealth(), loadModules(), loadConfigs(), loadOrders(), loadFiles(),
        switchTab("compliance_audit"),
      ]);
    });

    onBeforeUnmount(() => {
      window.removeEventListener("dragenter", onWinDragEnter);
      window.removeEventListener("dragover", onWinDragOver);
      window.removeEventListener("dragleave", onWinDragLeave);
      window.removeEventListener("drop", onWinDrop);
      window.removeEventListener("drop", onWinDropCapture, true);
      window.removeEventListener("dragend", onWinDragEnd);
      window.removeEventListener("blur", onWinBlur);
      window.removeEventListener("paste", onWinPaste);
      window.removeEventListener("sgs:llm-notice", onLlmNotice);
      if (noticeTimer) { clearInterval(noticeTimer); noticeTimer = null; }
      if (dragWatchTimer) { clearInterval(dragWatchTimer); dragWatchTimer = null; }
      if (visionHideTimer) { clearTimeout(visionHideTimer); visionHideTimer = null; }
    });

    return {
      dark, version, activeTab, modules, moduleTabs: MODULE_TABS, navItems,
      configs, activeConfigId, activeModel, activeSecurity, orders, orderQuery, files,
      newOrder, cfgForm, toast, showToast, dragActive, updateStatus,
      loadedComponents, moduleLoading, moduleError, shellCtx,
      pdfDrawer, pdfImgRef, pdfRenderUrl, caliperRectStyle,
      toggleTheme, switchTab, navigate, activateConfig, saveConfig, deleteConfig,
      loadOrders, createOrder, onQuickFileInput, checkUpdate,
      modelPresets, modelOptions, modelSearch, modelFetching, modelFetchError, modelFetchMessage,
      editingHasKey, filteredModelOptions, applyPreset, fetchModels, editConfig, resetCfgForm,
      visionNotice, dismissVisionNotice,
      openPdfDrawer, stepPdfPage, startCaliper, moveCaliper, endCaliper,
    };
  },
});

app.mount("#app");
