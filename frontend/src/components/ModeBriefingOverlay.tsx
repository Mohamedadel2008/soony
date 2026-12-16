import { CheckCircle2, Layers, ListChecks, Sparkles, X } from "lucide-react";
import { isDarkTheme } from "./Sidebar";
import type { ModeBriefing, SoonySettings } from "../types";

interface Props {
  briefing: ModeBriefing | null;
  settings: SoonySettings | null;
  onDismiss: () => void;
  onOpenWorkspace: () => void;
  onAskPrompt: (prompt: string) => void;
}

export function ModeBriefingOverlay({
  briefing,
  settings,
  onDismiss,
  onOpenWorkspace,
  onAskPrompt,
}: Props) {
  if (!briefing) return null;
  const isDark = isDarkTheme(settings?.theme);

  return (
    <div
      role="dialog"
      aria-label={`إحاطة ${briefing.routine_name}`}
      className="fixed bottom-4 left-4 z-50 w-96 max-w-[calc(100vw-2rem)] rounded-2xl border shadow-2xl backdrop-blur-xl p-4 space-y-3"
      style={{
        backgroundColor: isDark ? "rgba(17, 17, 17, 0.96)" : "rgba(255, 255, 255, 0.96)",
        borderColor: "var(--accent-border)",
      }}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-xl btn-accent flex items-center justify-center shrink-0 shadow">
            <Layers className="w-4 h-4" aria-hidden="true" />
          </div>
          <div>
            <div className="text-xs font-extrabold text-accent">تم تفعيل وضع جديد</div>
            <div className="text-sm font-extrabold">{briefing.routine_name}</div>
          </div>
        </div>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="إغلاق إحاطة الوضع"
          className="p-1 rounded-lg opacity-70 hover:opacity-100 hover:bg-current/10"
        >
          <X className="w-4 h-4" aria-hidden="true" />
        </button>
      </div>

      {briefing.system_hint && (
        <div className="p-2.5 rounded-xl text-xs leading-relaxed border pill-accent">
          <span className="font-bold">توجيه سوني: </span>
          {briefing.system_hint}
        </div>
      )}

      {briefing.launched.length > 0 && (
        <div className="text-[11px] space-y-1">
          <div className="font-bold opacity-75">العناصر التي فُتحت:</div>
          <div className="flex flex-wrap gap-1">
            {briefing.launched.map((item, idx) => (
              <span
                key={idx}
                className="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-500 font-semibold truncate max-w-[180px]"
              >
                {item}
              </span>
            ))}
          </div>
        </div>
      )}

      <div className="p-2.5 rounded-xl bg-current/5 text-xs space-y-1.5">
        <div className="flex items-center justify-between font-bold">
          <span className="inline-flex items-center gap-1.5">
            <ListChecks className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
            مهام مفتوحة ({briefing.open_tasks_count})
          </span>
          <span className="opacity-70">تذكيرات قادمة: {briefing.pending_reminders_count}</span>
        </div>
        {briefing.open_tasks.slice(0, 2).map((t) => (
          <div key={t.id} className="flex items-center gap-1.5 text-[11px] opacity-85 truncate">
            <CheckCircle2 className="w-3 h-3 text-accent shrink-0" aria-hidden="true" />
            <span className="truncate">{t.title}</span>
          </div>
        ))}
      </div>

      <div className="flex items-center justify-end gap-2 text-xs font-bold">
        <button
          type="button"
          onClick={() => {
            onOpenWorkspace();
            onDismiss();
          }}
          className="px-3 py-1.5 rounded-xl chip-neutral"
        >
          مساحة العمل
        </button>
        <button
          type="button"
          onClick={() => {
            onAskPrompt(`إحنا دلوقتي في ${briefing.routine_name} — ساعديني نبدأ بأهم أولوية`);
            onDismiss();
          }}
          className="px-3.5 py-1.5 rounded-xl btn-accent inline-flex items-center gap-1 shadow"
        >
          <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
          يلا نبدأ
        </button>
      </div>
    </div>
  );
}
