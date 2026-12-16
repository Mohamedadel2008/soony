import { useState } from "react";
import { BookOpen, Briefcase, ExternalLink, FilePlus2, FolderOpen, Loader2, Play, RefreshCw, Search, Sparkles, Trash2 } from "lucide-react";
import { apiJson } from "../../utils/api";
import { ToggleSwitch } from "../ToggleSwitch";
import type { OutputDocumentEntry, SoonyOutput, SoonyRoutine } from "../../types";
import { ContinueDocumentModal } from "./ContinueDocumentModal";
import { type ConfirmDeleteRequest, getWorkspaceErrorMsg } from "./workspaceHelpers";

interface OutputsProps {
  outputs: SoonyOutput[];
  documents?: OutputDocumentEntry[];
  cardCls: string;
  inputCls: string;
  onRefreshOutputs: () => Promise<void>;
  onRefreshDocuments?: () => Promise<void>;
  onRequestDelete: (req: ConfirmDeleteRequest) => void;
  onShowToast: (msg: string) => void;
}

export function OutputsPanel({
  outputs,
  documents = [],
  cardCls,
  inputCls,
  onRefreshOutputs,
  onRefreshDocuments,
  onRequestDelete,
  onShowToast,
}: OutputsProps) {
  const [outTitle, setOutTitle] = useState("");
  const [outKind, setOutKind] = useState("docx");
  const [outContent, setOutContent] = useState("");
  const [outputFilter, setOutputFilter] = useState<string>("all");
  const [outputSearch, setOutputSearch] = useState<string>("");
  const [creatingOutput, setCreatingOutput] = useState(false);

  const [researchTopic, setResearchTopic] = useState("");
  const [researchPages, setResearchPages] = useState<number>(70);
  const [researchFormat, setResearchFormat] = useState<"word" | "pdf" | "md">("word");
  const [startingResearch, setStartingResearch] = useState(false);
  const [refreshingDocs, setRefreshingDocs] = useState(false);
  const [extendingDoc, setExtendingDoc] = useState<OutputDocumentEntry | null>(null);

  const createArtifact = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!outTitle.trim() || !outContent.trim() || creatingOutput) return;
    setCreatingOutput(true);
    try {
      await apiJson("/outputs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: outTitle.trim(), kind: outKind, content: outContent }),
      });
      setOutTitle("");
      setOutContent("");
      onShowToast(`تم إنشاء الملف (${outKind}) في مجلد المخرجات ✓`);
      await onRefreshOutputs();
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر إنشاء الملف حالياً"));
    } finally {
      setCreatingOutput(false);
    }
  };

  const openOutputFile = async (filePath: string, reveal: boolean) => {
    if (reveal && window.soonyDesktop?.showInFolder) {
      window.soonyDesktop.showInFolder(filePath);
      return;
    }
    if (!reveal && window.soonyDesktop?.openPath) {
      window.soonyDesktop.openPath(filePath);
      return;
    }
    try {
      const d = await apiJson<{ ok?: boolean; error?: string }>("/outputs/open", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: filePath, reveal }),
      });
      if (d?.ok === false) {
        onShowToast(d.error || "تعذر فتح المسار");
      }
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر فتح المسار على النظام"));
    }
  };

  const startLongResearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const topic = researchTopic.trim();
    if (!topic) {
      onShowToast("اكتب موضوع البحث الطويل أولاً");
      return;
    }
    if (startingResearch) return;
    const pages = Math.max(10, Math.min(300, Math.round(Number(researchPages) || 70)));
    const fmtLabel =
      researchFormat === "pdf" ? "PDF" : researchFormat === "md" ? "Markdown" : "Word (.docx)";
    const goal = `اعملي بحث عميق ${pages} صفحة عن ${topic} واكتبيه في ملف ${fmtLabel} منسق بالمصادر`;
    setStartingResearch(true);
    try {
      const res = await apiJson<{ ok?: boolean; started?: boolean; message?: string }>("/agent/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ goal }),
      });
      if (res?.ok === false) {
        onShowToast(res.message || "تعذر بدء البحث الطويل حالياً");
        return;
      }
      setResearchTopic("");
      onShowToast(`بدأنا تأليف البحث (${pages} صفحة · ${fmtLabel}) — تابعي التقدم في الشريط السفلي ✓`);
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر تشغيل مهمة البحث الطويل"));
    } finally {
      setStartingResearch(false);
    }
  };

  const refreshDocuments = async () => {
    if (!onRefreshDocuments || refreshingDocs) return;
    setRefreshingDocs(true);
    try {
      await onRefreshDocuments();
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر تحديث قائمة الملفات"));
    } finally {
      setRefreshingDocs(false);
    }
  };

  const filteredDocuments = documents.filter((d) => {
    const cleanKind = (d.kind || d.ext || "").replace(/^\./, "").toLowerCase();
    const matchesKind =
      outputFilter === "all" ||
      (outputFilter === "note" ? cleanKind === "md" || cleanKind === "txt" : cleanKind === outputFilter);
    const q = outputSearch.trim().toLowerCase();
    const matchesQ =
      !q ||
      d.name.toLowerCase().includes(q) ||
      (d.title || "").toLowerCase().includes(q);
    return matchesKind && matchesQ;
  });

  const filteredOutputs = outputs.filter((o) => {
    const matchesKind = outputFilter === "all" || o.kind === outputFilter;
    const matchesQ =
      !outputSearch.trim() ||
      o.title.toLowerCase().includes(outputSearch.toLowerCase()) ||
      o.content.toLowerCase().includes(outputSearch.toLowerCase());
    return matchesKind && matchesQ;
  });

  return (
    <div className="space-y-4">
      <form onSubmit={(e) => void startLongResearch(e)} className={`p-4 rounded-2xl border space-y-2.5 text-xs ${cardCls}`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="font-bold text-sm inline-flex items-center gap-2">
            <BookOpen className="w-4 h-4 text-accent" aria-hidden="true" />
            تأليف بحث أو تقرير طويل (60–300+ صفحة بالمصادر)
          </div>
          <span className="px-2.5 py-0.5 rounded-full border pill-accent text-[10.5px] font-bold">
            حتى 300 صفحة
          </span>
        </div>
        <div className="flex flex-wrap gap-2">
          <input
            value={researchTopic}
            disabled={startingResearch}
            onChange={(e) => setResearchTopic(e.target.value)}
            aria-label="موضوع البحث الطويل"
            placeholder="اكتب موضوع البحث أو التقرير (مثال: تطبيقات الذكاء الاصطناعي في الطب 2026)..."
            className={`flex-1 min-w-[220px] px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
          />
          <select
            aria-label="صيغة البحث الطويل"
            value={researchFormat}
            disabled={startingResearch}
            onChange={(e) => setResearchFormat(e.target.value as "word" | "pdf" | "md")}
            className={`px-3 py-2 rounded-xl border ${inputCls}`}
          >
            <option value="word">Word (.docx)</option>
            <option value="pdf">PDF (.pdf)</option>
            <option value="md">Markdown (.md)</option>
          </select>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            {[60, 80, 120, 200, 300].map((pg) => (
              <button
                key={pg}
                type="button"
                disabled={startingResearch}
                onClick={() => setResearchPages(pg)}
                aria-pressed={researchPages === pg}
                className={`px-2.5 py-1 rounded-full font-bold border text-[11px] ${
                  researchPages === pg ? "btn-accent" : "chip-neutral opacity-80"
                }`}
              >
                {pg} صفحة
              </button>
            ))}
            <input
              type="number"
              min={10}
              max={300}
              value={researchPages}
              disabled={startingResearch}
              onChange={(e) => setResearchPages(Math.max(10, Math.min(300, Number(e.target.value) || 70)))}
              aria-label="عدد صفحات البحث الطويل"
              className={`w-16 px-2 py-1 rounded-xl border text-center font-mono outline-none ${inputCls}`}
            />
          </div>
          <button
            type="submit"
            disabled={startingResearch}
            className="px-4 py-2 rounded-xl btn-accent font-extrabold inline-flex items-center gap-1.5 disabled:opacity-50"
          >
            {startingResearch ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
            )}
            {startingResearch ? "جاري البدء..." : "إنشاء بحث 60+ صفحة"}
          </button>
        </div>
      </form>

      <div className={`p-4 rounded-2xl border space-y-3 text-xs ${cardCls}`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="font-bold text-sm inline-flex items-center gap-2">
            <FilePlus2 className="w-4 h-4 text-accent" aria-hidden="true" />
            أبحاث وملفات محفوظة (للاستكمال والتوسيع بدون تكرار)
          </div>
          {onRefreshDocuments && (
            <button
              type="button"
              disabled={refreshingDocs}
              onClick={() => void refreshDocuments()}
              className="px-3 py-1 rounded-full chip-neutral font-bold inline-flex items-center gap-1 disabled:opacity-50"
            >
              <RefreshCw className={`w-3 h-3 ${refreshingDocs ? "animate-spin" : ""}`} aria-hidden="true" />
              تحديث الملفات
            </button>
          )}
        </div>
        {filteredDocuments.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            {filteredDocuments.map((doc) => {
              const cleanExt = (doc.ext || doc.kind || "").replace(/^\./, "").toUpperCase();
              return (
                <div
                  key={doc.path}
                  className="p-3 rounded-xl glass-subtle border border-current/10 space-y-2"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-bold text-[13px] truncate" title={doc.name}>
                        {doc.title || doc.name}
                      </div>
                      <div className="text-[10.5px] opacity-65 truncate font-mono">{doc.name}</div>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <span
                        data-testid="doc-pages-badge"
                        className="px-2 py-0.5 rounded-full border pill-accent font-bold text-[10.5px]"
                      >
                        ~{doc.estimated_pages} صفحة
                      </span>
                      <span className="px-2 py-0.5 rounded-full chip-neutral font-bold text-[10px]">
                        {cleanExt}
                      </span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-1.5 pt-1 border-t border-current/10">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setExtendingDoc(doc)}
                        className="px-2.5 py-1 rounded-lg btn-accent font-bold inline-flex items-center gap-1"
                      >
                        <FilePlus2 className="w-3 h-3" aria-hidden="true" />
                        كمّل / وسّع (+صفحات)
                      </button>
                      <button
                        type="button"
                        onClick={() => void openOutputFile(doc.path, false)}
                        className="px-2.5 py-1 rounded-lg font-bold inline-flex items-center gap-1 bg-emerald-500/15 text-emerald-500 hover:bg-emerald-500/25"
                      >
                        <ExternalLink className="w-3 h-3" aria-hidden="true" />
                        فتح
                      </button>
                      <button
                        type="button"
                        onClick={() => void openOutputFile(doc.path, true)}
                        className="px-2 py-1 rounded-lg chip-neutral font-bold inline-flex items-center gap-1"
                      >
                        <FolderOpen className="w-3 h-3" aria-hidden="true" />
                        المجلد
                      </button>
                    </div>
                    <span className="text-[10px] opacity-60 font-mono">{doc.size_kb} KB</span>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="py-4 text-center opacity-65">
            لا توجد ملفات (.docx / .pdf / .md / .txt) محفوظة في مجلد المخرجات حالياً.
          </div>
        )}
      </div>

      <form onSubmit={(e) => void createArtifact(e)} className={`p-4 rounded-2xl border space-y-2.5 text-xs ${cardCls}`}>
        <div className="font-bold text-sm">إنشاء ملف مخرج حقيقي (Word / Excel / PowerPoint / PDF / ملاحظة)</div>
        <div className="flex flex-wrap gap-2">
          <input
            value={outTitle}
            disabled={creatingOutput}
            onChange={(e) => setOutTitle(e.target.value)}
            aria-label="عنوان الملف"
            placeholder="عنوان الملف..."
            className={`flex-1 min-w-[200px] px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
          />
          <select
            aria-label="نوع الملف"
            value={outKind}
            disabled={creatingOutput}
            onChange={(e) => setOutKind(e.target.value)}
            className={`px-3 py-2 rounded-xl border ${inputCls}`}
          >
            <option value="docx">Word (.docx)</option>
            <option value="xlsx">Excel (.xlsx)</option>
            <option value="pptx">PowerPoint (.pptx)</option>
            <option value="pdf">PDF (.pdf)</option>
            <option value="note">ملاحظة Markdown (.md)</option>
          </select>
        </div>
        <textarea
          rows={3}
          value={outContent}
          disabled={creatingOutput}
          onChange={(e) => setOutContent(e.target.value)}
          aria-label="محتوى الملف"
          placeholder="اكتب المحتوى أو جدول Markdown (| عمود 1 | عمود 2 |)..."
          className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
        />
        <button
          type="submit"
          disabled={creatingOutput || !outTitle.trim() || !outContent.trim()}
          className="px-4 py-2 rounded-xl btn-accent font-bold inline-flex items-center gap-1.5 disabled:opacity-50"
        >
          {creatingOutput && <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />}
          {creatingOutput ? "جاري التوليد..." : "توليد وحفظ الملف"}
        </button>
      </form>

      <div className={`p-3 rounded-2xl border flex flex-wrap items-center justify-between gap-2 text-xs ${cardCls}`}>
        <div className="flex flex-wrap gap-1.5">
          {[
            { id: "all", label: "الكل" },
            { id: "docx", label: "Word" },
            { id: "xlsx", label: "Excel" },
            { id: "pptx", label: "PowerPoint" },
            { id: "pdf", label: "PDF" },
            { id: "note", label: "ملاحظات" },
          ].map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => setOutputFilter(f.id)}
              aria-pressed={outputFilter === f.id}
              className={`px-3 py-1 rounded-full font-bold ${
                outputFilter === f.id ? "btn-accent" : "chip-neutral opacity-80"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
        <div className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl border ${inputCls}`}>
          <Search className="w-3.5 h-3.5 opacity-60" aria-hidden="true" />
          <input
            value={outputSearch}
            onChange={(e) => setOutputSearch(e.target.value)}
            aria-label="ابحث في المخرجات"
            placeholder="ابحث في المخرجات..."
            className="bg-transparent focus:outline-none w-40"
          />
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {filteredOutputs.map((o) => (
          <div key={o.id} className={`p-4 rounded-2xl border space-y-2.5 text-xs ${cardCls}`}>
            <div className="flex items-center justify-between gap-2">
              <span className="font-bold text-sm truncate">{o.title}</span>
              <span className="px-2 py-0.5 rounded-full border font-bold uppercase pill-accent shrink-0">
                {o.kind}
              </span>
            </div>
            <div className="opacity-75 line-clamp-2 leading-relaxed">{o.content}</div>
            <div className="flex items-center justify-between pt-2 border-t border-current/10">
              <div className="flex gap-1.5">
                {o.file_path && (
                  <>
                    <button
                      type="button"
                      onClick={() => void openOutputFile(o.file_path, false)}
                      className="px-2.5 py-1 rounded-lg font-bold inline-flex items-center gap-1 bg-emerald-500/15 text-emerald-500 hover:bg-emerald-500/25"
                    >
                      <ExternalLink className="w-3 h-3" aria-hidden="true" />
                      فتح
                    </button>
                    <button
                      type="button"
                      onClick={() => void openOutputFile(o.file_path, true)}
                      className="px-2.5 py-1 rounded-lg chip-neutral font-bold inline-flex items-center gap-1"
                    >
                      <FolderOpen className="w-3 h-3" aria-hidden="true" />
                      المجلد
                    </button>
                  </>
                )}
              </div>
              <button
                type="button"
                onClick={() =>
                  onRequestDelete({
                    title: "حذف المخرج؟",
                    description: `هل تريد حذف «${o.title}» من قائمة المخرجات؟`,
                    onConfirm: async () => {
                      await apiJson(`/outputs/${o.id}`, { method: "DELETE" });
                      onShowToast("تم حذف المخرج ✓");
                      await onRefreshOutputs();
                    },
                  })
                }
                aria-label={`حذف مخرج ${o.title}`}
                title={`حذف مخرج ${o.title}`}
                className="text-rose-500 hover:bg-rose-500/20 p-1 rounded"
              >
                <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>
        ))}
        {filteredOutputs.length === 0 && (
          <div className={`md:col-span-2 p-10 rounded-2xl border text-center text-xs opacity-65 ${cardCls}`}>
            لا توجد ملفات مخرجات مطابقة حالياً.
          </div>
        )}
      </div>

      <ContinueDocumentModal
        doc={extendingDoc}
        inputCls={inputCls}
        onClose={() => setExtendingDoc(null)}
        onShowToast={onShowToast}
        onStarted={() => {
          void onRefreshOutputs();
          void onRefreshDocuments?.();
        }}
      />
    </div>
  );
}

interface RoutinesProps {
  routines: SoonyRoutine[];
  cardCls: string;
  inputCls: string;
  onRefreshRoutines: () => Promise<void>;
  onRequestDelete: (req: ConfirmDeleteRequest) => void;
  onShowToast: (msg: string) => void;
}

export function RoutinesPanel({
  routines,
  cardCls,
  inputCls,
  onRefreshRoutines,
  onRequestDelete,
  onShowToast,
}: RoutinesProps) {
  const [routineName, setRoutineName] = useState("");
  const [routineApps, setRoutineApps] = useState("");
  const [routineUrls, setRoutineUrls] = useState("");
  const [routineGaming, setRoutineGaming] = useState(false);
  const [creatingRoutine, setCreatingRoutine] = useState(false);
  const [busyRoutineId, setBusyRoutineId] = useState<string | null>(null);

  const createRoutine = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!routineName.trim() || creatingRoutine) return;
    setCreatingRoutine(true);
    try {
      await apiJson("/routines", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: routineName.trim(),
          apps: routineApps.split(",").map((s) => s.trim()).filter(Boolean),
          urls: routineUrls.split(",").map((s) => s.trim()).filter(Boolean),
          gaming_mode: routineGaming,
        }),
      });
      setRoutineName("");
      setRoutineApps("");
      setRoutineUrls("");
      setRoutineGaming(false);
      onShowToast("تم حفظ الوضع في عاداتك ✓");
      await onRefreshRoutines();
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر حفظ الوضع حالياً"));
    } finally {
      setCreatingRoutine(false);
    }
  };

  const runRoutine = async (id: string, name: string) => {
    if (busyRoutineId) return;
    setBusyRoutineId(id);
    try {
      await apiJson(`/routines/${id}/activate`, { method: "POST" });
      onShowToast(`تم تشغيل ${name} ✓`);
      await onRefreshRoutines();
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, `تعذر تشغيل ${name}`));
    } finally {
      setBusyRoutineId(null);
    }
  };

  return (
    <div className="space-y-4">
      <form onSubmit={(e) => void createRoutine(e)} className={`p-4 rounded-2xl border space-y-3 text-xs ${cardCls}`}>
        <div className="font-bold text-sm">إنشاء وضع روتيني جديد (تقدر تشغله بصوتك: «سوني شغّلي وضع ...»)</div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
          <input
            value={routineName}
            disabled={creatingRoutine}
            onChange={(e) => setRoutineName(e.target.value)}
            aria-label="اسم الوضع الروتيني"
            placeholder="اسم الوضع (مثلاً: وضع التصميم)"
            className={`px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
          />
          <input
            value={routineApps}
            disabled={creatingRoutine}
            onChange={(e) => setRoutineApps(e.target.value)}
            aria-label="برامج الوضع"
            placeholder="برامج (winword.exe, code)"
            className={`px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
          />
          <input
            value={routineUrls}
            disabled={creatingRoutine}
            onChange={(e) => setRoutineUrls(e.target.value)}
            aria-label="روابط الوضع"
            placeholder="روابط (https://github.com)"
            className={`px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
          />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-[200px]">
            <ToggleSwitch
              checked={routineGaming}
              onChange={setRoutineGaming}
              label="تفعيل وضع اللعب الخفيف تلقائياً"
              accentColor="emerald"
            />
          </div>
          <button
            type="submit"
            disabled={creatingRoutine || !routineName.trim()}
            className="px-5 py-2 rounded-full btn-accent font-bold inline-flex items-center gap-1.5 disabled:opacity-50"
          >
            {creatingRoutine && <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />}
            {creatingRoutine ? "جاري الحفظ..." : "حفظ الوضع"}
          </button>
        </div>
      </form>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
        {routines.map((r) => {
          const isBusy = busyRoutineId === r.id;
          return (
            <div key={r.id} className={`p-4 rounded-[22px] border flex flex-col justify-between gap-3 text-xs ${cardCls}`}>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="font-bold text-sm flex items-center gap-1.5">
                    <Briefcase className="w-4 h-4 text-accent shrink-0" aria-hidden="true" />
                    <span className="truncate">{r.name}</span>
                  </div>
                  <div className="opacity-70 mt-1 truncate">
                    البرامج: {r.apps.join(", ") || "لا يوجد"} · الروابط: {r.urls.length}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() =>
                    onRequestDelete({
                      title: "حذف الروتين؟",
                      description: `هل تريد حذف الوضع الروتيني «${r.name}» نهائياً؟`,
                      onConfirm: async () => {
                        await apiJson(`/routines/${r.id}`, { method: "DELETE" });
                        onShowToast("تم حذف الروتين ✓");
                        await onRefreshRoutines();
                      },
                    })
                  }
                  aria-label={`حذف روتين ${r.name}`}
                  title={`حذف روتين ${r.name}`}
                  className="p-1.5 text-rose-500 hover:bg-rose-500/20 rounded-lg shrink-0 disabled:opacity-50"
                >
                  <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
              </div>
              <button
                type="button"
                disabled={isBusy}
                onClick={() => void runRoutine(r.id, r.name)}
                className="w-full py-2 rounded-full btn-accent font-bold inline-flex items-center justify-center gap-1.5 disabled:opacity-50"
              >
                {isBusy ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <Play className="w-3.5 h-3.5" aria-hidden="true" />
                )}
                {isBusy ? "جاري التشغيل..." : "تشغيل"}
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
