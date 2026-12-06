import { useState } from "react";
import { CheckCircle2, Circle, Clock, Loader2, Plus, RotateCcw, Trash2 } from "lucide-react";
import soonyOrbImg from "../../../assets/soony-icon.png";
import { apiJson, formatArabicNumber } from "../../utils/api";
import type { ConnectionState, FocusMode, SoonySettings, SoonyTask } from "../../types";
import {
  type ConfirmDeleteRequest,
  getWorkspaceErrorMsg,
  getWorkspaceOnlineBadge,
  priorityBadge,
} from "./workspaceHelpers";

interface FocusHeroProps {
  settings: SoonySettings | null;
  hour: number;
  greeting: string;
  cardCls: string;
  doneCount: number;
  totalTasks: number;
  ringPct: number;
  focusMode: FocusMode;
  focusSecondsLeft: number;
  focusRunning: boolean;
  onToggleFocus: () => void;
  onSwitchFocusMode: (m: FocusMode) => void;
  onResetFocus?: () => void;
  connectionState?: ConnectionState;
  isOnline?: boolean;
  hasLoaded: boolean;
}

export function FocusHeroCard({
  settings,
  hour,
  greeting,
  cardCls,
  doneCount,
  totalTasks,
  ringPct,
  focusMode,
  focusSecondsLeft,
  focusRunning,
  onToggleFocus,
  onSwitchFocusMode,
  onResetFocus,
  connectionState,
  isOnline,
  hasLoaded,
}: FocusHeroProps) {
  const badge = getWorkspaceOnlineBadge(connectionState, isOnline, hasLoaded);
  const mins = String(Math.floor(focusSecondsLeft / 60)).padStart(2, "0");
  const secs = String(focusSecondsLeft % 60).padStart(2, "0");

  return (
    <div className={`p-5 rounded-[24px] border flex flex-wrap items-center justify-between gap-4 ${cardCls}`}>
      <div className="space-y-2.5 flex-1 min-w-[260px]">
        <div className="text-2xl md:text-3xl font-black tracking-tight">
          {greeting}، يا {settings?.user_name?.trim() || "باشمهندس محمد"}
        </div>
        <p className="text-xs opacity-70">
          {hour >= 17 ? "مساء هادي" : "يوم سعيد"} — سوني جاهز يساعدك في أي لحظة.
        </p>
        <div className="flex flex-wrap items-center gap-2 pt-1 text-[11.5px]">
          <button
            type="button"
            onClick={onToggleFocus}
            aria-label={focusRunning ? "إيقاف مؤقت التركيز" : "بدء مؤقت التركيز"}
            className="h-8 px-4 rounded-full btn-accent font-extrabold inline-flex items-center gap-1.5 shadow"
          >
            <Clock className="w-3.5 h-3.5" aria-hidden="true" />
            <span>
              {focusRunning ? "إيقاف" : "ابدأ تركيز"}{" "}
              <span className="font-mono">
                {mins}:{secs}
              </span>
            </span>
          </button>
          {([25, 15, 45] as FocusMode[]).map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => onSwitchFocusMode(m)}
              aria-pressed={focusMode === m}
              className={`h-8 px-3 rounded-full border text-[11px] font-bold transition-colors ${
                focusMode === m ? "pill-accent font-extrabold" : "chip-neutral opacity-80 hover:opacity-100"
              }`}
            >
              {m}د
            </button>
          ))}
          {onResetFocus && (
            <button
              type="button"
              onClick={onResetFocus}
              aria-label="إعادة ضبط مؤقت التركيز"
              title="إعادة ضبط مؤقت التركيز"
              className="h-8 w-8 rounded-full chip-neutral inline-flex items-center justify-center opacity-80 hover:opacity-100"
            >
              <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          )}
          <span className={`h-8 px-3 rounded-full border font-bold inline-flex items-center gap-1.5 ${badge.pillCls}`}>
            <span className={`w-1.5 h-1.5 rounded-full ${badge.dotCls}`} aria-hidden="true" />
            {badge.label}
          </span>
        </div>
      </div>

      {/* Centered Glowing Orb + Concentric Target Gauge */}
      <div className="flex items-center gap-6 shrink-0">
        <div className="relative w-28 h-28 hidden sm:flex items-center justify-center">
          <span
            aria-hidden="true"
            className="absolute inset-0 rounded-full border border-[#ff8c24]/25"
            style={{
              background:
                "radial-gradient(circle, rgba(255,115,20,0.22) 0%, rgba(255,94,0,0.05) 60%, transparent 74%)",
            }}
          />
          <span aria-hidden="true" className="absolute inset-3 rounded-full border border-[#ff8c24]/20" />
          <img
            src={soonyOrbImg}
            alt=""
            draggable={false}
            className="relative z-10 w-12 h-12 object-contain drop-shadow-[0_0_18px_rgba(255,105,0,0.65)]"
          />
        </div>

        <div className="flex flex-col items-center gap-1 text-center">
          <div className="relative w-24 h-24 flex items-center justify-center">
            <svg viewBox="0 0 88 88" className="w-24 h-24" aria-label={`نسبة إنجاز المهام ${ringPct}%`}>
              <circle cx="44" cy="44" r="35" fill="none" stroke="currentColor" strokeOpacity="0.1" strokeWidth="6" />
              <circle
                cx="44"
                cy="44"
                r="35"
                fill="none"
                stroke="var(--accent, #ff5e00)"
                strokeWidth="6"
                strokeLinecap="round"
                strokeDasharray={`${Math.max(4, (ringPct / 100) * 220)} 220`}
                transform="rotate(-90 44 44)"
              />
              <circle cx="44" cy="9" r="3.5" fill="#ff8c24" />
            </svg>
            <div className="absolute inset-0 flex items-center justify-center text-lg font-black font-mono">
              {formatArabicNumber(doneCount)}/{formatArabicNumber(totalTasks)}
            </div>
          </div>
          <div className="text-xs font-extrabold">إنجاز اليوم</div>
          <div className="text-[10px] opacity-55">التركيز · التذكيرات · المهام</div>
        </div>
      </div>
    </div>
  );
}

interface TasksPanelProps {
  tasks: SoonyTask[];
  setTasks: React.Dispatch<React.SetStateAction<SoonyTask[]>>;
  cardCls: string;
  inputCls: string;
  onRefreshTasks: () => Promise<void>;
  onRequestDelete: (req: ConfirmDeleteRequest) => void;
  onShowToast: (msg: string) => void;
}

export function TasksPanel({
  tasks,
  setTasks,
  cardCls,
  inputCls,
  onRefreshTasks,
  onRequestDelete,
  onShowToast,
}: TasksPanelProps) {
  const [newTaskTitle, setNewTaskTitle] = useState("");
  const [newTaskPriority, setNewTaskPriority] = useState<"low" | "medium" | "high">("medium");
  const [addingTask, setAddingTask] = useState(false);
  const [busyTaskIds, setBusyTaskIds] = useState<Record<string, boolean>>({});

  const addTask = async (e: React.FormEvent) => {
    e.preventDefault();
    const title = newTaskTitle.trim();
    if (!title || addingTask) return;
    setAddingTask(true);
    try {
      await apiJson("/tasks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, priority: newTaskPriority }),
      });
      setNewTaskTitle("");
      onShowToast("تمت إضافة المهمة ✓");
      await onRefreshTasks();
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر إضافة المهمة حالياً"));
    } finally {
      setAddingTask(false);
    }
  };

  const toggleTaskDone = async (t: SoonyTask) => {
    if (busyTaskIds[t.id]) return;
    const nextStatus = t.status === "done" ? "todo" : "done";
    const snapshot = tasks;
    setBusyTaskIds((p) => ({ ...p, [t.id]: true }));
    setTasks((prev) => prev.map((item) => (item.id === t.id ? { ...item, status: nextStatus } : item)));
    try {
      await apiJson(`/tasks/${t.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: nextStatus }),
      });
      if (nextStatus === "done") onShowToast(`أحسنت! تم إنجاز «${t.title}»`);
      await onRefreshTasks();
    } catch (err) {
      setTasks(snapshot);
      onShowToast(getWorkspaceErrorMsg(err, "تعذر تحديث حالة المهمة"));
    } finally {
      setBusyTaskIds((p) => ({ ...p, [t.id]: false }));
    }
  };

  return (
    <div className="space-y-4">
      <form onSubmit={(e) => void addTask(e)} className={`p-4 rounded-2xl border flex flex-wrap gap-2 text-xs ${cardCls}`}>
        <input
          value={newTaskTitle}
          disabled={addingTask}
          onChange={(e) => setNewTaskTitle(e.target.value)}
          aria-label="عنوان المهمة الجديدة"
          placeholder="أضف مهمة جديدة..."
          className={`flex-1 min-w-[200px] px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
        />
        <select
          aria-label="أولوية المهمة"
          value={newTaskPriority}
          disabled={addingTask}
          onChange={(e) => setNewTaskPriority(e.target.value as "low" | "medium" | "high")}
          className={`px-3 py-2 rounded-xl border ${inputCls}`}
        >
          <option value="high">أولوية عالية</option>
          <option value="medium">أولوية متوسطة</option>
          <option value="low">أولوية بسيطة</option>
        </select>
        <button
          type="submit"
          disabled={addingTask || !newTaskTitle.trim()}
          className="px-5 py-2 rounded-full btn-accent font-bold inline-flex items-center gap-1.5 disabled:opacity-50"
        >
          {addingTask ? (
            <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
          ) : (
            <Plus className="w-4 h-4" aria-hidden="true" />
          )}
          {addingTask ? "جاري الإضافة..." : "إضافة"}
        </button>
      </form>

      <div className="space-y-2">
        {tasks.map((t) => {
          const p = priorityBadge(t.priority);
          const isBusy = Boolean(busyTaskIds[t.id]);
          return (
            <div key={t.id} className={`p-3.5 rounded-2xl border flex items-center justify-between text-sm ${cardCls}`}>
              <button
                type="button"
                disabled={isBusy}
                onClick={() => void toggleTaskDone(t)}
                className="flex items-center gap-3 text-right min-w-0 flex-1 disabled:opacity-60"
              >
                {t.status === "done" ? (
                  <CheckCircle2 className="w-5 h-5 text-emerald-500 shrink-0" aria-hidden="true" />
                ) : (
                  <Circle className="w-5 h-5 opacity-50 shrink-0" aria-hidden="true" />
                )}
                <div className="min-w-0">
                  <div className={t.status === "done" ? "line-through opacity-50 font-semibold" : "font-semibold"}>
                    {t.title}
                  </div>
                  <div className="flex items-center gap-2 text-[11px] opacity-65 mt-0.5">
                    <span className={`px-2 py-0.5 rounded-full border text-[10px] font-bold ${p.cls}`}>
                      {p.label}
                    </span>
                    <span>المصدر: {t.source}</span>
                  </div>
                </div>
              </button>
              <button
                type="button"
                disabled={isBusy}
                onClick={() =>
                  onRequestDelete({
                    title: "حذف المهمة؟",
                    description: `هل تريد حذف المهمة «${t.title}» نهائياً؟`,
                    onConfirm: async () => {
                      await apiJson(`/tasks/${t.id}`, { method: "DELETE" });
                      onShowToast("تم حذف المهمة ✓");
                      await onRefreshTasks();
                    },
                  })
                }
                aria-label={`حذف مهمة ${t.title}`}
                title={`حذف مهمة ${t.title}`}
                className="p-1.5 rounded-lg hover:bg-rose-500/20 text-rose-500 shrink-0 disabled:opacity-50"
              >
                <Trash2 className="w-4 h-4" aria-hidden="true" />
              </button>
            </div>
          );
        })}
        {tasks.length === 0 && (
          <div className="relative py-20 flex flex-col items-center justify-center text-center text-xs">
            <div aria-hidden="true" className="pointer-events-none relative w-48 h-48 flex items-center justify-center">
              <span className="absolute inset-0 rounded-full border border-[#ff8c24]/15" />
              <span className="absolute inset-5 rounded-full border border-[#ff8c24]/25" />
              <span
                className="absolute inset-9 rounded-full"
                style={{ background: "radial-gradient(circle, rgba(255,115,20,0.28) 0%, transparent 72%)" }}
              />
              <img
                src={soonyOrbImg}
                alt=""
                draggable={false}
                className="w-12 h-12 object-contain opacity-90 drop-shadow-[0_0_20px_rgba(255,105,0,0.6)] select-none"
              />
            </div>
            <span className="relative z-10 -mt-12 text-xs font-bold opacity-80">
              لا مهام لسه — أضف أول مهمة
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
