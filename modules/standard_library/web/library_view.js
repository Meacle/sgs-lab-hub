import * as api from "/modules/standard_library/web/api.js";
import ExtractModal from "/modules/standard_library/web/extract_modal.js";
import { notify, refreshDocuments, store } from "/modules/standard_library/web/store.js";
import { makeDropHandlers, shortTime } from "/modules/standard_library/web/util.js";

const { ref, reactive, computed } = window.Vue;

export default {
  name: "StandardLibraryView",
  components: { ExtractModal },
  props: { ctx: { type: Object, required: true } },
  setup() {
    const uploading = ref(false);
    const searchQuery = ref("");
    const searchHits = ref([]);
    const searching = ref(false);
    const filterCode = ref("");

    const chainModal = reactive({ open: false, doc: null, data: null });
    const clauseDrawer = reactive({ open: false, doc: null, clauses: [], filter: "" });
    const editModal = reactive({ open: false, doc: null, form: {} });
    const noteForm = reactive({ clause_id: null, equipment_code: "", fixture_tip: "", fail_points: "", audit_note: "" });
    const extractModal = reactive({ open: false, doc: null });
    const openExtract = (d) => {
      extractModal.doc = {
        id: d.id,
        doc_id: d.doc_id || d.id,
        standard_code: d.standard_code || "",
        title: d.title || d.source_filename || "",
        source_filename: d.source_filename || "",
        version_label: d.version_label || "",
      };
      extractModal.open = true;
    };
    const closeExtract = () => { extractModal.open = false; };
    const toolbarDocId = ref("");
    const openToolbarExtract = () => {
      const d = store.documents.find((x) => (x.doc_id || x.id) === toolbarDocId.value);
      if (d) openExtract(d);
    };

    const filteredDocs = computed(() => {
      const q = filterCode.value.trim().toLowerCase();
      if (!q) return store.documents;
      return store.documents.filter((d) =>
        `${d.standard_code} ${d.title} ${d.family_code} ${d.version_label} ${d.sop_ref}`.toLowerCase().includes(q)
      );
    });

    const filteredClauses = computed(() => {
      const q = clauseDrawer.filter.trim().toLowerCase();
      if (!q) return clauseDrawer.clauses;
      return clauseDrawer.clauses.filter((c) =>
        `${c.clause_no} ${c.clause_title || ""} ${c.content || ""}`.toLowerCase().includes(q)
      );
    });

    const handleUpload = async (fileList) => {
      const list = Array.from(fileList || []);
      if (!list.length) return;
      uploading.value = true;
      try {
        const res = await api.uploadLibraryFiles(list);
        const okCount = (res.items || res.documents || []).length || list.length;
        notify(`已入库 ${okCount} 份标准/协议文件`);
        await refreshDocuments();
      } catch (err) {
        notify(err.message || "上传入库失败", "err");
      } finally {
        uploading.value = false;
      }
    };

    const dropHandlers = makeDropHandlers(handleUpload);

    const onFileInput = (e) => {
      handleUpload(e.target.files);
      e.target.value = "";
    };

    const onImportSnapshot = async (e) => {
      const file = (e.target.files || [])[0];
      e.target.value = "";
      if (!file) return;
      try {
        const res = await api.importSnapshotZip(file);
        notify(`快照导入成功（导入 ${res.imported_documents ?? res.documents_added ?? 0} 份文档）`);
        await refreshDocuments();
      } catch (err) {
        notify(err.message || "快照导入失败", "err");
      }
    };

    const onExportSnapshot = async () => {
      try {
        await api.exportSnapshotZip();
        notify("标准库快照已导出");
      } catch (err) {
        notify(err.message || "快照导出失败", "err");
      }
    };

    const openEdit = (doc) => {
      editModal.doc = doc;
      editModal.form = {
        standard_code: doc.standard_code || "",
        family_code: doc.family_code || "",
        version_label: doc.version_label || "",
        version_year: doc.version_year || "",
        title: doc.title || "",
        status: doc.status || "active",
        datasheet_ref: doc.datasheet_ref || "",
        report_template_status: doc.report_template_status || "",
        sop_ref: doc.sop_ref || "",
      };
      editModal.open = true;
    };

    const saveEdit = async () => {
      try {
        const payload = { ...editModal.form };
        payload.version_year = payload.version_year ? Number(payload.version_year) : null;
        await api.patchDocument(editModal.doc.id, payload);
        editModal.open = false;
        notify("台账元数据已更新");
        await refreshDocuments();
      } catch (err) {
        notify(err.message || "更新失败", "err");
      }
    };

    const makeLatest = async (doc) => {
      try {
        await api.makeDocumentLatest(doc.id);
        notify(`已将 ${doc.standard_code || doc.title} 设为现行最新版`);
        await refreshDocuments();
      } catch (err) {
        notify(err.message || "操作失败", "err");
      }
    };

    const reextract = async (doc) => {
      try {
        await api.reextractDocument(doc.id);
        notify("引用关系已重新提取");
        await refreshDocuments();
      } catch (err) {
        notify(err.message || "重解析失败", "err");
      }
    };

    const removeDoc = async (doc) => {
      if (!confirm(`确定删除「${doc.standard_code || doc.title}」？`)) return;
      try {
        await api.deleteDocument(doc.id);
        notify("已从标准库删除");
        await refreshDocuments();
      } catch (err) {
        notify(err.message || "删除失败", "err");
      }
    };

    const openChain = async (doc) => {
      chainModal.doc = doc;
      chainModal.data = null;
      chainModal.open = true;
      try {
        chainModal.data = await api.fetchDocumentChain(doc.id);
      } catch (err) {
        notify(err.message || "加载版本链失败", "err");
      }
    };

    const openClauses = async (doc) => {
      clauseDrawer.doc = doc;
      clauseDrawer.clauses = [];
      clauseDrawer.filter = "";
      noteForm.clause_id = null;
      clauseDrawer.open = true;
      try {
        const res = await api.fetchDocumentClauses(doc.id);
        clauseDrawer.clauses = res.items || res.clauses || [];
      } catch (err) {
        notify(err.message || "加载条款失败", "err");
      }
    };

    const startNote = (c) => {
      const existing = c.lab_note || c.note || {};
      Object.assign(noteForm, {
        clause_id: c.id,
        equipment_code: existing.equipment_code || "",
        fixture_tip: existing.fixture_tip || "",
        fail_points: existing.fail_points || "",
        audit_note: existing.audit_note || "",
      });
    };

    const submitNote = async () => {
      if (!clauseDrawer.doc || !noteForm.clause_id) return;
      try {
        await api.saveClauseNote(clauseDrawer.doc.id, { ...noteForm });
        notify("实验室批注已保存");
        const res = await api.fetchDocumentClauses(clauseDrawer.doc.id);
        clauseDrawer.clauses = res.items || res.clauses || [];
        noteForm.clause_id = null;
      } catch (err) {
        notify(err.message || "保存批注失败", "err");
      }
    };

    const removeNote = async (clauseId) => {
      try {
        await api.deleteClauseNote(clauseDrawer.doc.id, clauseId);
        notify("批注已删除");
        const res = await api.fetchDocumentClauses(clauseDrawer.doc.id);
        clauseDrawer.clauses = res.items || res.clauses || [];
      } catch (err) {
        notify(err.message || "删除批注失败", "err");
      }
    };

    const runSearch = async () => {
      if (!searchQuery.value.trim()) {
        searchHits.value = [];
        return;
      }
      searching.value = true;
      try {
        const res = await api.searchLibrary(searchQuery.value.trim());
        searchHits.value = res.items || res.hits || [];
      } catch (err) {
        notify(err.message || "检索失败", "err");
      } finally {
        searching.value = false;
      }
    };

    const toggleSelectDoc = (docId) => {
      const idx = store.selectedDocIds.indexOf(docId);
      if (idx >= 0) store.selectedDocIds.splice(idx, 1);
      else if (store.selectedDocIds.length < 4) store.selectedDocIds.push(docId);
      else notify("横向对比最多同时选择 4 份标准", "err");
    };

    return {
      store, uploading, searchQuery, searchHits, searching, filterCode, filteredDocs,
      chainModal, clauseDrawer, filteredClauses, editModal, noteForm, dropHandlers, shortTime,
      onFileInput, onImportSnapshot, onExportSnapshot, openEdit, saveEdit,
      makeLatest, reextract, removeDoc, openChain, openClauses, startNote, submitNote, removeNote,
      runSearch, toggleSelectDoc, extractModal, openExtract, closeExtract, toolbarDocId, openToolbarExtract,
    };
  },
  template: `
    <div class="w-full min-w-0 space-y-4">
      <div class="rounded-xl border-2 border-dashed border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 p-4 flex flex-wrap items-center justify-between gap-3"
           @dragover="dropHandlers.onDragover" @drop="dropHandlers.onDrop">
        <div class="text-sm">
          <div class="font-medium">拖入 PDF / DOCX / XLSX 标准或 Protocol 文件自动入库</div>
          <div class="text-xs text-slate-500 mt-0.5">支持批量上传、自动解析条款并建立 FTS5 全文索引与版本台账</div>
        </div>
        <div class="flex flex-wrap items-center gap-2 text-xs">
          <label class="px-3 py-1.5 rounded-lg bg-slate-900 dark:bg-emerald-600 text-white cursor-pointer">
            {{ uploading ? '上传解析中...' : '选择文件入库' }}
            <input type="file" multiple accept=".pdf,.docx,.xlsx,.xlsm" class="hidden" @change="onFileInput" />
          </label>
          <button @click="onExportSnapshot" class="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700">导出快照 (ZIP)</button>
          <label class="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 cursor-pointer">
            导入快照
            <input type="file" accept=".zip" class="hidden" @change="onImportSnapshot" />
          </label>
        </div>
      </div>

      <div class="rounded-xl border border-emerald-200 dark:border-emerald-800 bg-emerald-50/40 dark:bg-emerald-950/20 p-3 flex flex-wrap items-center gap-2 text-xs">
        <span class="font-medium">从标准库提炼核查规则</span>
        <select v-model="toolbarDocId" class="h-8 flex-1 min-w-[220px] max-w-full px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900">
          <option value="">请选择一本已入库标准…</option>
          <option v-for="d in store.documents" :key="d.id" :value="d.doc_id || d.id">{{ d.standard_code || d.source_filename }} · {{ d.title }}</option>
        </select>
        <button @click="openToolbarExtract" :disabled="!toolbarDocId" class="h-8 px-3 rounded bg-emerald-600 text-white font-medium disabled:opacity-40 whitespace-nowrap">✨ AI 提炼说明书/标签要求</button>
        <span v-if="!store.documents.length" class="text-slate-500">（标准库暂无已入库文档，也可到「核查标准管理」直接上传标准文件提炼）</span>
      </div>

        <input v-model="searchQuery" @keyup.enter="runSearch" placeholder="跨标准全文检索（例如：warning label / 冲击测试 / EN 71）" class="flex-1 min-w-[240px] h-8 px-3 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
        <button @click="runSearch" class="h-8 px-3 rounded bg-slate-900 dark:bg-emerald-600 text-white">{{ searching ? '检索中...' : '全文检索' }}</button>
        <input v-model="filterCode" placeholder="过滤台账..." class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
      </div>

      <div v-if="searchHits.length" class="rounded-xl border border-emerald-200 dark:border-emerald-900 bg-emerald-50/40 dark:bg-emerald-950/20 p-3 space-y-2">
        <div class="flex justify-between text-xs font-medium"><span>检索命中 {{ searchHits.length }} 条</span><button @click="searchHits = []" class="text-slate-500">清空</button></div>
        <div v-for="(h, idx) in searchHits.slice(0, 12)" :key="idx" class="p-2 rounded bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 text-xs">
          <div class="font-medium">{{ h.standard_code }} {{ h.version_label }} · {{ h.clause_no }} {{ h.clause_title }} <span class="text-slate-400">P.{{ h.page_start || '?' }}</span></div>
          <div class="text-slate-600 dark:text-slate-300 mt-0.5 line-clamp-2">{{ h.snippet || h.content }}</div>
        </div>
      </div>

      <div class="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-x-auto">
        <div v-if="store.docsLoading" class="p-8 text-center text-sm text-slate-500">加载标准台账中...</div>
        <div v-else-if="!filteredDocs.length" class="p-8 text-center text-sm text-slate-500">标准库暂无文档，请拖入文件或导入同事分享的快照 ZIP。</div>
        <table v-else class="w-full text-xs">
          <thead class="bg-slate-50 dark:bg-slate-800/60 text-slate-500">
            <tr>
              <th class="px-3 py-2 text-left w-8">选</th>
              <th class="px-3 py-2 text-left">标准号 / 标题</th>
              <th class="px-3 py-2 text-left">版本</th>
              <th class="px-3 py-2 text-left">页/条款</th>
              <th class="px-3 py-2 text-left">SOP / 模板状态</th>
              <th class="px-3 py-2 text-right">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
            <tr v-for="d in filteredDocs" :key="d.id">
              <td class="px-3 py-2"><input type="checkbox" :checked="store.selectedDocIds.includes(d.id)" @change="toggleSelectDoc(d.id)" /></td>
              <td class="px-3 py-2">
                <div class="font-medium text-slate-900 dark:text-slate-100">{{ d.standard_code || d.source_filename }} <span v-if="d.is_latest" class="ml-1 px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-700 dark:bg-emerald-900/50 dark:text-emerald-300 text-[10px]">现行</span></div>
                <div class="text-slate-500 truncate max-w-xs">{{ d.title || d.source_filename }}</div>
              </td>
              <td class="px-3 py-2 font-mono">{{ d.version_label || d.version_year || '—' }}</td>
              <td class="px-3 py-2">{{ d.page_count || 0 }} / {{ d.clause_count || 0 }}</td>
              <td class="px-3 py-2 text-slate-500">{{ d.sop_ref || '—' }}<span v-if="d.report_template_status"> · {{ d.report_template_status }}</span></td>
              <td class="px-3 py-2 text-right space-x-1 whitespace-nowrap">
                <button @click="openClauses(d)" class="px-2 py-1 rounded border border-slate-300 dark:border-slate-700">条款/批注</button>
                <button @click="openChain(d)" class="px-2 py-1 rounded border border-slate-300 dark:border-slate-700">版本链</button>
                <button @click="openEdit(d)" class="px-2 py-1 rounded border border-slate-300 dark:border-slate-700">编辑</button>
                <button v-if="!d.is_latest" @click="makeLatest(d)" class="px-2 py-1 rounded border border-emerald-400 text-emerald-700 dark:text-emerald-300">设现行</button>
                <button @click="reextract(d)" class="px-2 py-1 rounded border border-slate-300 dark:border-slate-700">重解析</button>
                <button @click="openExtract(d)" class="px-2 py-1 rounded border border-emerald-400 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 whitespace-nowrap">✨ AI 提炼说明书/标签要求</button>
                <button @click="removeDoc(d)" class="px-2 py-1 rounded border border-rose-300 text-rose-600">删</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 条款浏览器 & 实验室批注抽屉 -->
      <div v-if="clauseDrawer.open" class="fixed inset-0 z-40 bg-black/50 flex justify-end">
        <div class="w-full max-w-3xl bg-white dark:bg-slate-900 h-full flex flex-col shadow-2xl">
          <div class="h-12 px-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
            <div class="font-medium text-sm truncate">{{ clauseDrawer.doc?.standard_code }} · 条款与实验室批注</div>
            <button @click="clauseDrawer.open = false" class="px-2.5 py-1 rounded bg-slate-900 text-white text-xs">关闭</button>
          </div>
          <div class="p-3 border-b border-slate-200 dark:border-slate-800">
            <input v-model="clauseDrawer.filter" placeholder="筛选条款号/标题/内容..." class="w-full h-8 px-3 rounded border border-slate-300 dark:border-slate-700 bg-transparent text-xs" />
          </div>
          <div class="flex-1 overflow-auto p-4 space-y-2.5 text-xs">
            <div v-for="c in filteredClauses.slice(0, 120)" :key="c.id" class="p-3 rounded-lg border border-slate-200 dark:border-slate-800 space-y-1.5">
              <div class="flex items-center justify-between gap-2">
                <div class="font-semibold">{{ c.clause_no }} {{ c.clause_title }} <span class="font-normal text-slate-400">P.{{ c.page_start || '?' }}</span></div>
                <button @click="startNote(c)" class="px-2 py-0.5 rounded border border-slate-300 dark:border-slate-700">{{ c.lab_note ? '改批注' : '+ 批注' }}</button>
              </div>
              <div class="text-slate-600 dark:text-slate-300 whitespace-pre-wrap leading-relaxed">{{ c.content }}</div>
              <div v-if="c.lab_note" class="p-2 rounded bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900 space-y-0.5">
                <div class="flex justify-between font-medium text-amber-800 dark:text-amber-300"><span>实验室批注</span><button @click="removeNote(c.id)" class="text-rose-500">删除</button></div>
                <div v-if="c.lab_note.equipment_code">设备：{{ c.lab_note.equipment_code }}</div>
                <div v-if="c.lab_note.fixture_tip">夹具：{{ c.lab_note.fixture_tip }}</div>
                <div v-if="c.lab_note.fail_points">易错点：{{ c.lab_note.fail_points }}</div>
                <div v-if="c.lab_note.audit_note">审核备注：{{ c.lab_note.audit_note }}</div>
              </div>
              <div v-if="noteForm.clause_id === c.id" class="p-2.5 rounded bg-slate-50 dark:bg-slate-800 space-y-1.5">
                <div class="grid grid-cols-2 gap-1.5">
                  <input v-model="noteForm.equipment_code" placeholder="设备编号" class="h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900" />
                  <input v-model="noteForm.fixture_tip" placeholder="夹具/工装提示" class="h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900" />
                </div>
                <input v-model="noteForm.fail_points" placeholder="高频失败/易错点" class="w-full h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900" />
                <input v-model="noteForm.audit_note" placeholder="审核备注" class="w-full h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900" />
                <div class="flex gap-1.5 justify-end"><button @click="noteForm.clause_id = null" class="px-2 py-1 rounded border">取消</button><button @click="submitNote" class="px-2.5 py-1 rounded bg-emerald-600 text-white">保存批注</button></div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 版本链弹窗 -->
      <div v-if="chainModal.open" class="fixed inset-0 z-40 bg-black/50 flex items-center justify-center p-4">
        <div class="w-full max-w-xl rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-5 space-y-3 text-xs">
          <div class="flex justify-between items-center"><h3 class="text-sm font-semibold">版本演进链 · {{ chainModal.doc?.standard_code }}</h3><button @click="chainModal.open = false" class="px-2 py-1 rounded border">关闭</button></div>
          <div v-if="!chainModal.data" class="text-slate-500 py-4 text-center">加载中...</div>
          <div v-else class="space-y-2 max-h-96 overflow-auto">
            <div v-for="v in (chainModal.data.chain || chainModal.data.items || [])" :key="v.id" class="p-2.5 rounded border border-slate-200 dark:border-slate-800 flex justify-between">
              <div><b>{{ v.version_label || v.version_year || '未标版本' }}</b> · {{ v.standard_code }} <span v-if="v.is_latest" class="text-emerald-600">[现行]</span></div>
              <div class="text-slate-500">{{ shortTime(v.created_at) }}</div>
            </div>
          </div>
        </div>
      </div>

      <!-- 元数据编辑弹窗 -->
      <div v-if="editModal.open" class="fixed inset-0 z-40 bg-black/50 flex items-center justify-center p-4">
        <div class="w-full max-w-lg rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-5 space-y-3 text-xs">
          <div class="flex justify-between items-center"><h3 class="text-sm font-semibold">编辑台账元数据</h3><button @click="editModal.open = false" class="px-2 py-1 rounded border">关闭</button></div>
          <div class="grid grid-cols-2 gap-2">
            <input v-model="editModal.form.standard_code" placeholder="标准号" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
            <input v-model="editModal.form.family_code" placeholder="标准族" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
            <input v-model="editModal.form.version_label" placeholder="版本标签" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
            <input v-model="editModal.form.version_year" placeholder="年份" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
            <input v-model="editModal.form.sop_ref" placeholder="SOP 编号" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
            <input v-model="editModal.form.report_template_status" placeholder="报告模板状态" class="h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
            <input v-model="editModal.form.title" placeholder="标题" class="col-span-2 h-8 px-2.5 rounded border border-slate-300 dark:border-slate-700 bg-transparent" />
          </div>
          <div class="flex justify-end gap-2"><button @click="editModal.open = false" class="px-3 py-1.5 rounded border">取消</button><button @click="saveEdit" class="px-3 py-1.5 rounded bg-emerald-600 text-white">保存</button></div>
        </div>
      </div>
      <ExtractModal v-if="extractModal.open" :doc="extractModal.doc" :ctx="ctx" @close="closeExtract" />
    </div>
  `,
};
