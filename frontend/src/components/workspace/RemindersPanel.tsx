import { useState } from "react";
import { Bell, Loader2, Trash2 } from "lucide-react";
import soonyOrbImg from "../../../assets/soony-icon.png";
import { apiJson } from "../../utils/api";
import type { SoonyReminder } from "../../types";
import {
  type ConfirmDeleteRequest,
  getWorkspaceErrorMsg,
  reminderStatusLabel,
} from "./workspaceHelpers";

interface Props {
  reminders: SoonyReminder[];
  cardCls: string;
  inputCls: string;
  onRefreshReminders: () => Promise<void>;
  onRequestDelete: (req: ConfirmDeleteRequest) => void;
  onShowToast: (msg: string) => void;
}

export function RemindersPanel({
  reminders,
  cardCls,
  inputCls,
  onRefreshReminders,
  onRequestDelete,
  onShowToast,
}: Props) {
  const [newRemTitle, setNewRemTitle] = useState("");
  const [newRemWhen, setNewRemWhen] = useState("بعد 10 دقائق");
  const [addingReminder, setAddingReminder] = useState(false);
  const [busyIds, setBusyIds] = useState<Record<string, boolean>>({});

  const addReminder = async (e: React.FormEvent) => {
    e.preventDefault();
    const title = newRemTitle.trim();
    if (!title || addingReminder) return;
    setAddingReminder(true);
    try {
      await apiJson("/reminders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, due_text: newRemWhen.trim() || "بعد 10 دقائق" }),
      });
      setNewRemTitle("");
      onShowToast("تم جدولة التذكير — سوني هتنبهك بصوتها في ميعاده ✓");
      await onRefreshReminders();
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر جدولة التذكير حالياً"));
    } finally {
      setAddingReminder(false);
    }
  };

  const snoozeReminder = async (r: SoonyReminder) => {
    if (busyIds[r.id]) return;
    setBusyIds((p) => ({ ...p, [r.id]: true }));
    try {
      await apiJson(`/reminders/${r.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ snooze_minutes: 10 }),
      });
      onShowToast("تم تأجيل التذكير ١٠ دقائق ✓");
      await onRefreshReminders();
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر تأجيل التذكير"));
    } finally {
      setBusyIds((p) => ({ ...p, [r.id]: false }));
    }
  };

  return (
    <div className="space-y-4">
      <form onSubmit={(e) => void addReminder(e)} className={`p-4 rounded-2xl border flex flex-wrap gap-2 text-xs ${cardCls}`}>
        <input
          value={newRemTitle}
          disabled={addingReminder}
          onChange={(e) => setNewRemTitle(e.target.value)}
          aria-label="عنوان التذكير"
          placeholder="فكريني بإيه؟ (مثلاً: ميتنج مع الفريق)"
          className={`flex-1 min-w-[200px] px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
        />
        <input
          value={newRemWhen}
          disabled={addingReminder}
          onChange={(e) => setNewRemWhen(e.target.value)}
          aria-label="موعد التذكير"
          placeholder="متى؟ (مثلاً: بعد 10 دقائق / بكرة الساعة 9)"
          className={`w-56 px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
        />
        <button
          type="submit"
          disabled={addingReminder || !newRemTitle.trim()}
          className="px-5 py-2 rounded-full btn-accent font-bold inline-flex items-center gap-1.5 transition-all disabled:opacity-50"
        >
          {addingReminder ? (
            <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
          ) : (
            <Bell className="w-4 h-4" aria-hidden="true" />
          )}
          {addingReminder ? "جاري الجدولة..." : "جدولة بصوت سوني"}
        </button>
      </form>

      <div className="space-y-2">
        {reminders.map((r) => {
          const isBusy = Boolean(busyIds[r.id]);
          return (
            <div key={r.id} className={`p-3.5 rounded-2xl border flex items-center justify-between text-xs ${cardCls}`}>
              <div>
                <div className="text-sm font-bold">{r.title}</div>
                <div className="opacity-70 mt-0.5">
                  الميعاد: {new Date(r.due_at).toLocaleString("ar-EG")} · الحالة:{" "}
                  <span className={r.status === "fired" ? "text-amber-500 font-bold" : ""}>
                    {reminderStatusLabel(r.status)}
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => void snoozeReminder(r)}
                  className="px-2.5 py-1 rounded-lg bg-amber-500/15 text-amber-500 font-bold hover:bg-amber-500/25 disabled:opacity-50"
                >
                  تأجيل 10 د
                </button>
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() =>
                    onRequestDelete({
                      title: "حذف التذكير؟",
                      description: `هل تريد حذف التذكير «${r.title}» نهائياً؟`,
                      onConfirm: async () => {
                        await apiJson(`/reminders/${r.id}`, { method: "DELETE" });
                        onShowToast("تم حذف التذكير ✓");
                        await onRefreshReminders();
                      },
                    })
                  }
                  aria-label={`حذف تذكير ${r.title}`}
                  title={`حذف تذكير ${r.title}`}
                  className="p-1.5 rounded-lg hover:bg-rose-500/20 text-rose-500 disabled:opacity-50"
                >
                  <Trash2 className="w-4 h-4" aria-hidden="true" />
                </button>
              </div>
            </div>
          );
        })}
        {reminders.length === 0 && (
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
              مفيش تذكيرات مجدولة
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
