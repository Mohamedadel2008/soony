import { useState } from "react";
import { Briefcase, ExternalLink, FolderOpen, Loader2, Play, Search, Trash2 } from "lucide-react";
import { apiJson } from "../../utils/api";
import { ToggleSwitch } from "../ToggleSwitch";
import type { SoonyOutput, SoonyRoutine } from "../../types";
import { type ConfirmDeleteRequest, getWorkspaceErrorMsg } from "./workspaceHelpers";

interface OutputsProps {
  outputs: SoonyOutput[];
  cardCls: string;
  inputCls: string;
  onRefreshOutputs: () => Promise<void>;
  onRequestDelete: (req: ConfirmDeleteRequest) => void;
  onShowToast: (msg: string) => void;
}

export function OutputsPanel({
  outputs,
  cardCls,
  inputCls,
  onRefreshOutputs,
  onRequestDelete,
  onShowToast,
}: OutputsProps) {
  const [outTitle, setOutTitle] = useState("");
  const [outKind, setOutKind] = useState("docx");
  const [outContent, setOutContent] = useState("");
  const [outputFilter, setOutputFilter] = useState<string>("all");
  const [outputSearch, setOutputSearch] = useState<string>("");
  const [creatingOutput, setCreatingOutput] = useState(false);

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
