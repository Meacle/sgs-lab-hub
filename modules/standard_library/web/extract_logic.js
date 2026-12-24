async function readJsonOrThrow(resp) {
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!resp.ok || data?.ok === false) {
    const msg = data?.detail || data?.message || data?.error || `请求失败 (HTTP ${resp.status})`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data || {};
}

export async function fetchExtractFromLibrary(docId) {
  const resp = await fetch("/api/compliance/standards/extract-from-library", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ doc_id: docId }),
  });
  return readJsonOrThrow(resp);
}

export async function saveExtracted(payload) {
  const resp = await fetch("/api/compliance/standards/save-extracted", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return readJsonOrThrow(resp);
}

export function makeChecklistName(code, kind) {
  const base = String(code || "").trim();
  return kind === "label" ? `${base} 标签核查清单` : `${base} 说明书核查清单`;
}

export function normalizeItems(list) {
  if (!Array.isArray(list)) return [];
  return list.map((it) => ({
    clause_no: String(it?.clause_no ?? ""),
    original: String(it?.original ?? ""),
    point: String(it?.point ?? ""),
  }));
}

export function cleanItems(list) {
  return (list || [])
    .map((it) => ({
      clause_no: String(it?.clause_no ?? "").trim(),
      original: String(it?.original ?? "").trim(),
      point: String(it?.point ?? "").trim(),
    }))
    .filter((it) => it.clause_no || it.original || it.point);
}

export function isModelConfigError(msg) {
  return /配置|模型|API|api[_ -]?key|model/i.test(String(msg || ""));
}


// ---------- 异步提炼任务与通用 core 任务轮询 ----------

export async function fetchExtractFromLibraryAsync(docId) {
  const resp = await fetch("/api/compliance/standards/extract-from-library-async", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ doc_id: docId }),
  });
  if (resp.status === 404 || resp.status === 405) return { fallback: true };
  const data = await readJsonOrThrow(resp);
  return data;
}

export async function fetchCoreTask(taskId) {
  const resp = await fetch(`/api/core/tasks/${encodeURIComponent(taskId)}`);
  return readJsonOrThrow(resp);
}

export async function cancelCoreTask(taskId) {
  const resp = await fetch(`/api/core/tasks/${encodeURIComponent(taskId)}/cancel`, {
    method: "POST",
  });
  return readJsonOrThrow(resp);
}

export function clampProgress(val) {
  const n = Number(val);
  if (!Number.isFinite(n)) return 0;
  return Math.max(0, Math.min(100, Math.round(n)));
}

export function formatElapsed(sec) {
  const total = Math.max(0, Math.floor(Number(sec) || 0));
  const mm = String(Math.floor(total / 60)).padStart(2, "0");
  const ss = String(total % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

// 链式 setTimeout 轮询（防请求重叠），done 时 resolve(task.result)，其余终态 reject
export function pollCoreTask(taskId, { interval = 800, onProgress } = {}) {
  let stopped = false;
  let timer = null;
  let resolveDone = null;
  let rejectDone = null;
  const promise = new Promise((resolve, reject) => {
    resolveDone = resolve;
    rejectDone = reject;
  });

  const stop = () => {
    stopped = true;
    if (timer) clearTimeout(timer);
    timer = null;
  };

  const tick = async () => {
    if (stopped) return;
    try {
      const data = await fetchCoreTask(taskId);
      if (stopped) return;
      const task = data.task || data;
      if (typeof onProgress === "function") onProgress(task);
      if (task.status === "done") {
        stop();
        resolveDone(task.result || {});
        return;
      }
      if (["failed", "timeout", "cancelled"].includes(task.status)) {
        stop();
        const err = new Error(
          task.error || task.message || (task.status === "cancelled" ? "提炼任务已取消" : "提炼任务执行失败")
        );
        err.status = task.status;
        rejectDone(err);
        return;
      }
      timer = setTimeout(tick, interval);
    } catch (err) {
      if (stopped) return;
      stop();
      rejectDone(err);
    }
  };

  timer = setTimeout(tick, 120);
  return { promise, stop };
}