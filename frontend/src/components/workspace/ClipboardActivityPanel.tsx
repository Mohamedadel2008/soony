import { useState } from "react";
import { Clipboard, Clock, Copy, LayoutDashboard, Pin, Search, Trash2 } from "lucide-react";
import { apiJson, formatArabicNumber } from "../../utils/api";
import type { ActivitySummary, ClipboardEntry } from "../../types";
import { type ConfirmDeleteRequest, getWorkspaceErrorMsg } from "./workspaceHelpers";

interface ClipboardPanelProps {
  clipboardItems: ClipboardEntry[];
  setClipboardItems: React.Dispatch<React.SetStateAction<ClipboardEntry[]>>;
  cardCls: string;
  inputCls: string;
  onRefreshClipboard: () => Promise<void>;
  onRequestDelete: (req: ConfirmDeleteRequest) => void;
  onShowToast: (msg: string) => void;
}

export function ClipboardPanel({
  clipboardItems,
  setClipboardItems,
  cardCls,
  inputCls,
  onRefreshClipboard,
  onRequestDelete,
  onShowToast,
}: ClipboardPanelProps) {
  const [clipFilter, setClipFilter] = useState<string>("all");
  const [clipSearch, setClipSearch] = useState<string>("");
  const [busyIds, setBusyIds] = useState<Record<string, boolean>>({});

  const copyEntry = async (item: ClipboardEntry) => {
    if (busyIds[item.id]) return;
    setBusyIds((p) => ({ ...p, [item.id]: true }));
    try {
      await apiJson(`/clipboard/history/${item.id}/copy`, { method: "POST" });
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(item.content);
      }
      onShowToast("تم نسخ العنصر للحافظة ✓");
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر نسخ العنصر للحافظة"));
    } finally {
      setBusyIds((p) => ({ ...p, [item.id]: false }));
    }
  };

  const togglePin = async (item: ClipboardEntry) => {
    if (busyIds[item.id]) return;
    const snapshot = clipboardItems;
    setBusyIds((p) => ({ ...p, [item.id]: true }));
    setClipboardItems((prev) =>
      prev.map((c) => (c.id === item.id ? { ...c, pinned: !c.pinned } : c))
    );
    try {
      await apiJson(`/clipboard/history/${item.id}/pin`, { method: "POST" });
      await onRefreshClipboard();
    } catch (err) {
      setClipboardItems(snapshot);
      onShowToast(getWorkspaceErrorMsg(err, "تعذر تحديث تثبيت العنصر"));
    } finally {
      setBusyIds((p) => ({ ...p, [item.id]: false }));
    }
  };

  return (
    <div className="space-y-4">
      <div className={`p-4 rounded-2xl border space-y-3 text-xs ${cardCls}`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="font-bold text-sm flex items-center gap-1.5">
              <Clipboard className="w-4 h-4 text-accent" aria-hidden="true" />
              الحافظة الذكية (تاريخ النسخ المحلي)
            </div>
            <div className="opacity-70 text-[11px] mt-0.5">
              تحفظ آخر 50 عنصراً منسوخاً تلقائياً مع تجاهل كلمات المرور والمفاتيح السرية والوضع الخفي
            </div>
          </div>
          <button
            type="button"
            onClick={() =>
              onRequestDelete({
                title: "مسح عناصر الحافظة غير المثبتة؟",
                description: "سيتم حذف جميع العناصر غير المثبتة في الحافظة الذكية نهائياً.",
                onConfirm: async () => {
                  await apiJson("/clipboard/history?keep_pinned=true", { method: "DELETE" });
                  onShowToast("تم مسح عناصر الحافظة غير المثبتة ✓");
                  await onRefreshClipboard();
                },
              })
            }
            className="px-3 py-1.5 rounded-xl bg-rose-500/15 text-rose-400 hover:bg-rose-500/25 font-bold"
          >
            مسح غير المثبت
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-1.5">
            {[
              { id: "all", label: "الكل" },
              { id: "url", label: "روابط" },
              { id: "json", label: "JSON" },
              { id: "code", label: "كود" },
              { id: "email", label: "إيميل" },
              { id: "text", label: "نص" },
            ].map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => setClipFilter(f.id)}
                aria-pressed={clipFilter === f.id}
                className={`px-3 py-1 rounded-full font-bold border transition-colors ${
                  clipFilter === f.id ? "btn-accent" : "chip-neutral opacity-80 hover:opacity-100"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>
          <div className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl border ${inputCls}`}>
            <Search className="w-3.5 h-3.5 opacity-60" aria-hidden="true" />
            <input
              value={clipSearch}
              onChange={(e) => setClipSearch(e.target.value)}
              placeholder="ابحث في الحافظة..."
              aria-label="ابحث في سجل الحافظة"
              className="bg-transparent focus:outline-none w-44 text-xs"
            />
          </div>
        </div>
      </div>

      <div className="space-y-2.5 text-xs">
        {clipboardItems
          .filter(
            (c) =>
              (clipFilter === "all" || c.kind === clipFilter) &&
              (!clipSearch.trim() || c.content.toLowerCase().includes(clipSearch.toLowerCase()))
          )
          .map((item) => {
            const isBusy = Boolean(busyIds[item.id]);
            return (
              <div key={item.id} className={`p-3.5 rounded-2xl border flex items-start justify-between gap-3 ${cardCls}`}>
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-2 text-[10px] opacity-75">
                    <span className="px-2 py-0.5 rounded-full pill-accent border font-mono font-bold uppercase">
                      {item.kind}
                    </span>
                    {item.source_app && <span className="font-mono">{item.source_app}</span>}
                    {Boolean(item.pinned) && (
                      <span className="px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-500 font-bold">
                        مثبت
                      </span>
                    )}
                  </div>
                  <pre
                    dir="auto"
                    className="font-mono text-[11.5px] whitespace-pre-wrap break-words max-h-24 overflow-y-auto opacity-90"
                  >
                    {item.content.slice(0, 600)}
                  </pre>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void copyEntry(item)}
                    aria-label="نسخ للحافظة"
                    title="نسخ للحافظة"
                    className="p-2 rounded-xl btn-accent disabled:opacity-50"
                  >
                    <Copy className="w-3.5 h-3.5" aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void togglePin(item)}
                    aria-label={item.pinned ? "إلغاء التثبيت" : "تثبيت العنصر"}
                    title={item.pinned ? "إلغاء التثبيت" : "تثبيت"}
                    className={`p-2 rounded-xl border disabled:opacity-50 ${
                      item.pinned ? "bg-amber-500/20 border-amber-400/40 text-amber-500" : "chip-neutral opacity-80"
                    }`}
                  >
                    <Pin className="w-3.5 h-3.5" aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() =>
                      onRequestDelete({
                        title: "حذف عنصر الحافظة؟",
                        description: "هل تريد حذف هذا العنصر من سجل الحافظة الذكية نهائياً؟",
                        onConfirm: async () => {
                          await apiJson(`/clipboard/history/${item.id}`, { method: "DELETE" });
                          onShowToast("تم حذف عنصر الحافظة ✓");
                          await onRefreshClipboard();
                        },
                      })
                    }
                    aria-label="حذف عنصر الحافظة"
                    title="حذف عنصر الحافظة"
                    className="p-2 rounded-xl text-rose-500 hover:bg-rose-500/20 disabled:opacity-50"
                  >
                    <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                  </button>
                </div>
              </div>
            );
          })}
        {clipboardItems.length === 0 && (
          <div className={`p-10 rounded-2xl border text-center opacity-60 ${cardCls}`}>
            لا توجد عناصر محفوظة في الحافظة الذكية بعد — انسخ أي نص أو رابط على جهازك وسيظهر هنا تلقائياً
          </div>
        )}
      </div>
    </div>
  );
}

interface ActivityPanelProps {
  activity: ActivitySummary;
  activityDays: number;
  setActivityDays: (days: number) => void;
  cardCls: string;
  onRefreshActivity: (days?: number) => Promise<void>;
  onRequestDelete: (req: ConfirmDeleteRequest) => void;
  onShowToast: (msg: string) => void;
}

export function ActivityPanel({
  activity,
  activityDays,
  setActivityDays,
  cardCls,
  onRefreshActivity,
  onRequestDelete,
  onShowToast,
}: ActivityPanelProps) {
  return (
    <div className="space-y-4">
      <div className={`p-4 rounded-2xl border flex flex-wrap items-center justify-between gap-2 text-xs ${cardCls}`}>
        <div className="flex items-center gap-2">
          <span className="font-bold text-sm">النشاط المحلي على الجهاز</span>
          <span className="px-2.5 py-0.5 rounded-full font-bold bg-emerald-500/15 text-emerald-500">
            محفوظ محلياً 100%
          </span>
        </div>
        <div className="flex items-center gap-2">
          {[1, 7, 30].map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => setActivityDays(d)}
              aria-pressed={activityDays === d}
              className={`px-3 py-1 rounded-xl font-bold ${
                activityDays === d ? "btn-accent" : "chip-neutral"
              }`}
            >
              {d === 1 ? "اليوم" : `${d} يوم`}
            </button>
          ))}
          <button
            type="button"
            onClick={() =>
              onRequestDelete({
                title: "مسح سجل النشاط؟",
                description: "هل تريد مسح سجل استخدام التطبيقات المحلي نهائياً؟",
                onConfirm: async () => {
                  await apiJson("/activity", { method: "DELETE" });
                  onShowToast("تم مسح سجل النشاط المحلي ✓");
                  await onRefreshActivity(activityDays);
                },
              })
            }
            className="px-3 py-1 rounded-xl font-bold bg-rose-500/15 text-rose-500 hover:bg-rose-500/25"
          >
            مسح السجل
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
        <div className={`p-5 rounded-[22px] border space-y-3 ${cardCls}`}>
          <div className="font-extrabold text-sm flex items-center gap-2">
            <span className="w-7 h-7 rounded-lg pill-accent border flex items-center justify-center">
              <LayoutDashboard className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
            </span>
            أكثر البرامج استخداماً ({formatArabicNumber(activity.total_minutes)} دقيقة)
          </div>
          {activity.top_apps.map((a) => (
            <div key={a.process_name} className="space-y-1.5">
              <div className="flex justify-between font-bold">
                <span dir="ltr">{a.process_name}</span>
                <span className="font-mono text-accent">
                  {a.minutes} د ({a.category})
                </span>
              </div>
              <div className="h-2.5 rounded-full bg-current/10 overflow-hidden">
                <div
                  className="h-full rounded-full"
                  style={{
                    width: `${Math.max(
                      6,
                      Math.min(
                        100,
                        Math.round((a.minutes / Math.max(1, activity.total_minutes)) * 100)
                      )
                    )}%`,
                    background: "linear-gradient(90deg, #ff6a00 0%, #fbbf24 100%)",
                    boxShadow: "0 0 12px rgba(255,115,0,0.45)",
                  }}
                />
              </div>
            </div>
          ))}
          {activity.top_apps.length === 0 && (
            <div className="py-8 text-center opacity-60">لا توجد بيانات نشاط مسجلة بعد</div>
          )}
        </div>

        <div className={`p-5 rounded-[22px] border space-y-3 flex flex-col justify-between ${cardCls}`}>
          <div className="font-extrabold text-sm flex items-center gap-2">
            <span className="w-7 h-7 rounded-lg pill-accent border flex items-center justify-center">
              <Clock className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
            </span>
            التوزيع حسب الفئة
          </div>
          <div className="flex flex-wrap items-center justify-center gap-6 py-2">
            <div className="relative w-32 h-32 flex items-center justify-center shrink-0">
              <svg viewBox="0 0 120 120" className="w-32 h-32">
                <defs>
                  <linearGradient id="soonyActDonut" x1="0%" y1="0%" x2="100%" y2="100%">
                    <stop offset="0%" stopColor="#ffb347" />
                    <stop offset="55%" stopColor="#ff6a00" />
                    <stop offset="100%" stopColor="#c2410c" />
                  </linearGradient>
                </defs>
                <circle cx="60" cy="60" r="44" fill="none" stroke="currentColor" strokeOpacity="0.1" strokeWidth="13" />
                <circle
                  cx="60"
                  cy="60"
                  r="44"
                  fill="none"
                  stroke="url(#soonyActDonut)"
                  strokeWidth="13"
                  strokeLinecap="round"
                  strokeDasharray={activity.total_minutes > 0 ? "276 276" : "45 276"}
                  transform="rotate(-90 60 60)"
                />
              </svg>
              <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
                <span className="text-2xl font-black font-mono leading-none">
                  {Math.round(activity.total_minutes)}
                </span>
                <span className="text-[10.5px] opacity-65 mt-0.5">دقيقة</span>
              </div>
            </div>

            <div className="flex-1 min-w-[140px] space-y-2">
              {activity.by_category.map((c) => (
                <div key={c.category} className="flex items-center justify-between py-1 border-b border-current/10">
                  <span className="font-bold inline-flex items-center gap-1.5">
                    <span className="w-2 h-2 rounded-full bg-[#ff7a18]" />
                    {c.category}
                  </span>
                  <span className="px-2.5 py-0.5 rounded-full chip-neutral font-bold">
                    {c.minutes} دقيقة
                  </span>
                </div>
              ))}
              {activity.by_category.length === 0 && (
                <div className="text-center opacity-60">لا توجد فئات مسجلة بعد</div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
