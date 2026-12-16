import { useEffect, useState } from "react";
import { FilePlus2, Loader2, Sparkles, X } from "lucide-react";
import { apiJson } from "../../utils/api";
import type { OutputDocumentEntry } from "../../types";
import { getWorkspaceErrorMsg } from "./workspaceHelpers";

interface ContinueDocumentModalProps {
  doc: OutputDocumentEntry | null;
  inputCls?: string;
  onClose: () => void;
  onShowToast?: (msg: string) => void;
  onStarted?: () => void;
}

const EXTEND_PRESETS = [25, 50, 100];

export function ContinueDocumentModal({
  doc,
  inputCls = "",
  onClose,
  onShowToast,
  onStarted,
}: ContinueDocumentModalProps) {
  const [extendPages, setExtendPages] = useState<number>(25);
  const [instruction, setInstruction] = useState<string>("");
  const [submitting, setSubmitting] = useState<boolean>(false);

  useEffect(() => {
    if (!doc) return;
    setExtendPages(25);
    setInstruction("");
  }, [doc]);

  useEffect(() => {
    if (!doc) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !submitting) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [doc, submitting, onClose]);

  if (!doc) return null;

  const cleanExt = (doc.ext || doc.kind || "").replace(/^\./, "").toUpperCase() || "DOC";

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    const safePages = Math.max(1, Math.min(250, Math.round(Number(extendPages) || 25)));
    setSubmitting(true);
    try {
      const res = await apiJson<{
        ok?: boolean;
        started?: boolean;
        message?: string;
        error?: string;
      }>("/outputs/continue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: doc.path,
          extend_pages: safePages,
          instruction: instruction.trim(),
        }),
      });
      if (res?.ok === false) {
        onShowToast?.(res.error || res.message || "تعذر بدء استكمال الملف حالياً");
        return;
      }
      onShowToast?.(
        res?.message || `بدأت استكمال وتوسيع «${doc.title || doc.name}» (+${safePages} صفحة) ✓`
      );
      onStarted?.();
      onClose();
    } catch (err) {
      onShowToast?.(getWorkspaceErrorMsg(err, "تعذر إرسال طلب استكمال الملف"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-sm p-4"
      dir="rtl"
      onClick={() => !submitting && onClose()}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="استكمال وتوسيع الملف أو البحث"
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md rounded-2xl surface-modal border-accent p-5 space-y-4 text-xs shadow-2xl view-enter"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="w-9 h-9 rounded-xl pill-accent border flex items-center justify-center shrink-0">
              <FilePlus2 className="w-4 h-4 text-accent" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <h3 className="font-extrabold text-sm truncate">كمّل / وسّع (+صفحات)</h3>
              <p className="text-[11px] opacity-75 truncate">{doc.title || doc.name}</p>
            </div>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            aria-label="إغلاق نافذة الاستكمال"
            className="p-1 rounded-lg hover:bg-current/10 opacity-75 hover:opacity-100"
          >
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <span className="px-2.5 py-0.5 rounded-full border pill-accent font-bold">{cleanExt}</span>
          {doc.estimated_pages > 0 && (
            <span className="px-2.5 py-0.5 rounded-full chip-neutral font-bold">
              الحالي: ~{doc.estimated_pages} صفحة
            </span>
          )}
          {doc.size_kb > 0 && (
            <span className="px-2.5 py-0.5 rounded-full chip-neutral font-mono">
              {doc.size_kb} KB
            </span>
          )}
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
          <div className="space-y-1.5">
            <label className="block font-bold text-[11.5px]">عدد الصفحات الإضافية</label>
            <div className="flex flex-wrap items-center gap-1.5">
              {EXTEND_PRESETS.map((n) => (
                <button
                  key={n}
                  type="button"
                  disabled={submitting}
                  onClick={() => setExtendPages(n)}
                  aria-pressed={extendPages === n}
                  className={`px-3 py-1.5 rounded-full font-bold border transition-colors ${
                    extendPages === n ? "btn-accent" : "chip-neutral opacity-85 hover:opacity-100"
                  }`}
                >
                  +{n} صفحة
                </button>
              ))}
              <input
                type="number"
                min={1}
                max={250}
                value={extendPages}
                disabled={submitting}
                onChange={(e) => setExtendPages(Math.max(1, Math.min(250, Number(e.target.value) || 25)))}
                aria-label="عدد الصفحات الإضافية"
                className={`w-20 px-2.5 py-1.5 rounded-xl border text-center font-mono outline-none ${inputCls}`}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="continue-doc-instruction" className="block font-bold text-[11.5px]">
              توجيه مخصص للاستكمال (اختياري)
            </label>
            <textarea
              id="continue-doc-instruction"
              rows={3}
              value={instruction}
              disabled={submitting}
              onChange={(e) => setInstruction(e.target.value)}
              aria-label="توجيه مخصص للاستكمال"
              placeholder="مثال: ركزي على التطبيقات العملية والدراسات الحديثة وأضيفي فصولاً جديدة بدون تكرار..."
              className={`w-full px-3.5 py-2 rounded-xl border outline-none resize-none ${inputCls}`}
            />
          </div>

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              disabled={submitting}
              onClick={onClose}
              className="px-4 py-2 rounded-full chip-neutral font-bold"
            >
              إلغاء
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="px-4 py-2 rounded-full btn-accent font-extrabold inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              {submitting ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
              )}
              {submitting ? "جاري البدء..." : `ابدأ الاستكمال (+${extendPages} صفحة)`}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
