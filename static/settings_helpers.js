// 全局设置的模型预设与模型拉取/编辑辅助逻辑（原生 ES module）
const { ref, computed } = window.Vue;

export const MODEL_PRESETS = [
  { key: "deepseek", label: "DeepSeek 官方", base_url: "https://api.deepseek.com/v1" },
  { key: "openai", label: "OpenAI", base_url: "https://api.openai.com/v1" },
  { key: "gemini", label: "Gemini 兼容", base_url: "https://generativelanguage.googleapis.com/v1beta/openai" },
  { key: "local", label: "本地网关", base_url: "http://127.0.0.1:8080/v1" },
];

export function createModelSettings(cfgForm, { showToast, loadConfigs }) {
  const modelOptions = ref([]);
  const modelSearch = ref("");
  const modelFetching = ref(false);
  const modelFetchError = ref("");
  const modelFetchMessage = ref("");
  const editingHasKey = ref(false);

  const filteredModelOptions = computed(() => {
    const kw = modelSearch.value.trim().toLowerCase();
    if (!kw) return modelOptions.value;
    return modelOptions.value.filter((m) => String(m).toLowerCase().includes(kw));
  });

  const resetCfgForm = () => {
    Object.assign(cfgForm, {
      id: "",
      name: "",
      base_url: "",
      model: "",
      api_key: "",
      route_group: "",
      text_only: false,
    });
    editingHasKey.value = false;
  };

  const applyPreset = (preset) => {
    cfgForm.base_url = preset.base_url;
    if (!cfgForm.name || !cfgForm.name.trim()) cfgForm.name = preset.label;
    modelOptions.value = [];
    modelSearch.value = "";
    modelFetchError.value = "";
    modelFetchMessage.value = "已填入接口地址，请填写 API Key 后点击「获取模型列表」";
    showToast(`已应用「${preset.label}」预设，请填写 API Key 后获取模型列表`);
  };

  const fetchModels = async () => {
    if (modelFetching.value) return;
    const baseUrl = (cfgForm.base_url || "").trim();
    if (!baseUrl) {
      modelFetchError.value = "请先填写 Base URL，再点击「获取模型列表」";
      modelFetchMessage.value = "";
      showToast("请先填写 Base URL");
      return;
    }
    modelFetching.value = true;
    modelFetchError.value = "";
    modelFetchMessage.value = "";
    try {
      const res = await fetch("/api/core/configs/fetch-models", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          base_url: baseUrl,
          api_key: cfgForm.api_key || undefined,
          config_id: cfgForm.id || "",
        }),
      });
      let data = {};
      try {
        data = await res.json();
      } catch {
        data = {};
      }
      if (!res.ok || data.ok === false) {
        modelFetchError.value = data.message || data.detail || `获取模型列表失败（HTTP ${res.status}）`;
        showToast(modelFetchError.value);
      } else {
        modelOptions.value = Array.isArray(data.models) ? data.models : [];
        const latency = data.latency_ms !== undefined && data.latency_ms !== null ? `（${data.latency_ms}ms）` : "";
        modelFetchMessage.value = `${data.message || `连接成功，获取到 ${modelOptions.value.length} 个可用模型`}${latency}`;
        showToast(modelFetchMessage.value);
      }
    } catch (err) {
      modelFetchError.value = `网络请求失败：${err?.message || err}`;
      showToast(modelFetchError.value);
    } finally {
      modelFetching.value = false;
    }
  };

  const editConfig = (c) => {
    Object.assign(cfgForm, {
      id: c.id,
      name: c.name || "",
      base_url: c.base_url || "",
      model: c.model || "",
      api_key: "",
      route_group: c.route_group || "",
      text_only: !!c.text_only,
    });
    editingHasKey.value = !!c.has_api_key;
    modelFetchError.value = "";
    modelFetchMessage.value = "";
    showToast("已载入配置到表单，API Key 留空则保持原密钥");
  };

  const saveConfig = async () => {
    if (!cfgForm.name.trim() || !cfgForm.base_url.trim()) {
      showToast("请填写配置名称与 Base URL");
      return;
    }
    const payload = {
      name: cfgForm.name.trim(),
      base_url: cfgForm.base_url.trim(),
      model: cfgForm.model || "",
      route_group: cfgForm.route_group || "",
      text_only: !!cfgForm.text_only,
      is_active: true,
    };
    if (cfgForm.id) payload.id = cfgForm.id;
    if (cfgForm.api_key) payload.api_key = cfgForm.api_key;
    const r = await fetch("/api/core/configs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!r.ok) {
      let msg = `保存失败（HTTP ${r.status}）`;
      try {
        const d = await r.json();
        if (d.detail) msg = String(d.detail);
      } catch { /* ignore non-json error */ }
      showToast(msg);
      return;
    }
    resetCfgForm();
    modelOptions.value = [];
    modelFetchError.value = "";
    modelFetchMessage.value = "";
    await loadConfigs();
    showToast("配置已保存并启用");
  };

  return {
    modelOptions,
    modelSearch,
    modelFetching,
    modelFetchError,
    modelFetchMessage,
    editingHasKey,
    filteredModelOptions,
    applyPreset,
    fetchModels,
    editConfig,
    resetCfgForm,
    saveConfig,
  };
}
