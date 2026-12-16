import { useState } from "react";
import { Bell, CheckCircle2, Clock, FilePlus2, FileText, Mail, RefreshCw } from "lucide-react";
import { apiJson, formatArabicNumber, formatArabicTime } from "../../utils/api";
import type {
  ActivitySummary,
  ConnectionState,
  FocusMode,
  OutputDocumentEntry,
  SoonyOutput,
  SoonyReminder,
  SoonySettings,
  SoonyTask,
} from "../../types";
import { FocusHeroCard } from "./FocusTasksPanel";
import { getWorkspaceErrorMsg, priorityBadge } from "./workspaceHelpers";

type SubTab = "overview" | "tasks" | "reminders" | "outputs" | "routines" | "clipboard" | "activity";

interface Props {
  settings: SoonySettings | null;
  cardCls: string;
  tasks: SoonyTask[];
  reminders: SoonyReminder[];
  outputs: SoonyOutput[];
  documents?: OutputDocumentEntry[];
  activity: ActivitySummary;
  gmailData: {
    enabled: boolean;
    items: { sender: string; subject: string; date: string }[];
    note?: string;
  } | null;
  focusMode: FocusMode;
  focusSecondsLeft: number;
  focusRunning: boolean;
  onToggleFocus: () => void;
  onSwitchFocusMode: (m: FocusMode) => void;
  onResetFocus: () => void;
  connectionState?: ConnectionState;
  isOnline?: boolean;
  hasLoaded: boolean;
  speakingBriefing: boolean;
  onSpeakBriefing: () => void;
  onRefreshGmail: () => Promise<void>;
  onSelectSubTab: (tab: SubTab) => void;
  onContinueDocument?: (doc: OutputDocumentEntry) => void;
  onShowToast: (msg: string) => void;
}

export function WorkspaceOverviewPanel({
  settings,
  cardCls,
  tasks,
  reminders,
  outputs,
  documents = [],
  activity,
  gmailData,
  focusMode,
  focusSecondsLeft,
  focusRunning,
  onToggleFocus,
  onSwitchFocusMode,
  onResetFocus,
  connectionState,
  isOnline,
  hasLoaded,
  speakingBriefing,
  onSpeakBriefing,
  onRefreshGmail,
  onSelectSubTab,
  onContinueDocument,
  onShowToast,
}: Props) {
  const [refreshingGmail, setRefreshingGmail] = useState(false);

  const doneCount = tasks.filter((t) => t.status === "done").length;
  const pendingCount = tasks.length - doneCount;
  const pendingReminders = reminders.filter((r) => r.status === "pending");
  const topApp = activity.top_apps?.[0]?.process_name || "لا يوجد بعد";

  const nowDate = new Date();
  const hour = nowDate.getHours();
  const dayPct = Math.min(98, Math.max(4, Math.round(((hour * 60 + nowDate.getMinutes()) / 1440) * 100)));
  const greeting = hour < 12 ? "صباح الخير" : "مساء الخير";
  const ringPct = tasks.length > 0 ? Math.round((doneCount / tasks.length) * 100) : 0;

  return (
    <div className="space-y-4 card-stagger">
      <FocusHeroCard
        settings={settings}
        hour={hour}
        greeting={greeting}
        cardCls={cardCls}
        doneCount={doneCount}
        totalTasks={tasks.length}
        ringPct={ringPct}
        focusMode={focusMode}
        focusSecondsLeft={focusSecondsLeft}
        focusRunning={focusRunning}
        onToggleFocus={onToggleFocus}
        onSwitchFocusMode={onSwitchFocusMode}
        onResetFocus={onResetFocus}
        connectionState={connectionState}
        isOnline={isOnline}
        hasLoaded={hasLoaded}
      />

      {/* Unified Clickable 4-Card KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
        <button
          type="button"
          onClick={() => onSelectSubTab("outputs")}
          className="p-4 rounded-2xl glass-interactive text-right space-y-1"
        >
          <div className="flex items-center justify-between opacity-70">
            <span>المخرجات</span>
            <FileText className="w-4 h-4 text-accent" aria-hidden="true" />
          </div>
          <div className="text-2xl font-extrabold">{formatArabicNumber(outputs.length)}</div>
          <div className="text-[11px] text-accent font-bold">مستندات Word · Excel · PDF ←</div>
        </button>

        <button
          type="button"
          onClick={() => onSelectSubTab("tasks")}
          className="p-4 rounded-2xl glass-interactive text-right space-y-1"
        >
          <div className="flex items-center justify-between opacity-70">
            <span>المهام المتبقية</span>
            <CheckCircle2 className="w-4 h-4 text-emerald-400" aria-hidden="true" />
          </div>
          <div className="text-2xl font-extrabold">
            {formatArabicNumber(pendingCount)}{" "}
            <span className="text-xs font-normal opacity-60">من {formatArabicNumber(tasks.length)}</span>
          </div>
          <div className="text-[11px] text-accent font-bold">إدارة الأولويات ←</div>
        </button>

        <button
          type="button"
          onClick={() => onSelectSubTab("reminders")}
          className="p-4 rounded-2xl glass-interactive text-right space-y-1"
        >
          <div className="flex items-center justify-between opacity-70">
            <span>التذكيرات القادمة</span>
            <Bell className="w-4 h-4 text-amber-400" aria-hidden="true" />
          </div>
          <div className="text-2xl font-extrabold">{formatArabicNumber(pendingReminders.length)}</div>
          <div className="text-[11px] text-accent font-bold">بصوت سوني ←</div>
        </button>

        <button
          type="button"
          onClick={() => onSelectSubTab("activity")}
          className="p-4 rounded-2xl glass-interactive text-right space-y-1"
        >
          <div className="flex items-center justify-between opacity-70">
            <span>نشاط الجهاز اليوم</span>
            <Clock className="w-4 h-4 text-sky-400" aria-hidden="true" />
          </div>
          <div className="text-2xl font-extrabold">{formatArabicNumber(activity.total_minutes)} د</div>
          <div className="text-[11px] opacity-75 truncate">الأكثر: {topApp}</div>
        </button>
      </div>

      {/* Today Timeline */}
      <div className={`p-4 rounded-2xl border space-y-3 ${cardCls}`}>
        <div className="flex items-center justify-between text-xs font-bold">
          <span>الجدول الزمني لليوم</span>
          <span className="opacity-65 font-normal">
            النشاط ({formatArabicNumber(activity.total_minutes)} د) · التذكيرات (
            {formatArabicNumber(pendingReminders.length)}) · المهام ({formatArabicNumber(tasks.length)})
          </span>
        </div>
        <div className="relative pt-3 pb-1">
          <div className="h-2 rounded-full bg-current/10 relative">
            <div className="absolute top-0 bottom-0 right-0 rounded-full bar-accent" style={{ width: `${dayPct}%` }} />
            <span
              title="الوقت الحالي"
              className="absolute -top-1 w-4 h-4 rounded-full bar-accent border-2 border-white shadow"
              style={{ right: `${Math.min(96, dayPct)}%` }}
            />
          </div>
          <div className="flex justify-between text-[10.5px] opacity-60 mt-2">
            <span>١٢ ص</span>
            <span>٦ ص</span>
            <span>١٢ م</span>
            <span>٦ م</span>
            <span>اليوم</span>
          </div>
        </div>
      </div>

      {/* Up Next + Smart Suggestions */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className={`p-4 rounded-2xl border space-y-3 ${cardCls}`}>
          <div className="font-bold text-sm flex items-center justify-between">
            <span>التالي الآن</span>
            <button
              type="button"
              onClick={() => onSelectSubTab("tasks")}
              className="text-xs font-bold text-accent hover:underline"
            >
              + أضف مهمة
            </button>
          </div>
          {pendingReminders.length > 0 ? (
            pendingReminders.slice(0, 3).map((r) => (
              <div
                key={r.id}
                className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-400/30 flex items-center justify-between text-xs"
              >
                <span className="font-bold">{r.title}</span>
                <span className="opacity-75 font-mono">{formatArabicTime(r.due_at)}</span>
              </div>
            ))
          ) : tasks.filter((t) => t.status !== "done").length > 0 ? (
            tasks
              .filter((t) => t.status !== "done")
              .slice(0, 3)
              .map((t) => (
                <div key={t.id} className="p-2.5 rounded-xl glass-subtle flex items-center justify-between text-xs">
                  <span className="font-bold">{t.title}</span>
                  <span className={`px-2 py-0.5 rounded-full border text-[10px] font-bold ${priorityBadge(t.priority).cls}`}>
                    {priorityBadge(t.priority).label}
                  </span>
                </div>
              ))
          ) : (
            <div className="text-xs opacity-65 py-4 text-center">يومك فاضي حالياً — مفيش حاجة مجدولة</div>
          )}
        </div>

        <div className={`p-4 rounded-2xl border space-y-3 ${cardCls}`}>
          <div className="font-bold text-sm flex items-center justify-between">
            <span>اختصارات الإنتاجية</span>
            <button
              type="button"
              onClick={() => onSelectSubTab("routines")}
              className="text-xs font-bold text-accent hover:underline"
            >
              عاداتك ←
            </button>
          </div>
          <div className="grid grid-cols-3 gap-2 text-[11.5px]">
            <button
              type="button"
              onClick={() => onSelectSubTab("tasks")}
              className="p-3 rounded-xl chip-neutral text-right space-y-1"
            >
              <div className="font-extrabold">توليد مهام</div>
              <div className="opacity-65 text-[10.5px]">رتب خطوات شغلك</div>
            </button>
            <button
              type="button"
              onClick={() => onSelectSubTab("outputs")}
              className="p-3 rounded-xl chip-neutral text-right space-y-1"
            >
              <div className="font-extrabold">إنشاء ملف</div>
              <div className="opacity-65 text-[10.5px]">Word · Excel · PDF</div>
            </button>
            <button
              type="button"
              disabled={speakingBriefing}
              onClick={onSpeakBriefing}
              className="p-3 rounded-xl chip-neutral text-right space-y-1 disabled:opacity-50"
            >
              <div className="font-extrabold">ملخص اليوم</div>
              <div className="opacity-65 text-[10.5px]">تقرير صوتي فوري</div>
            </button>
          </div>
        </div>
      </div>

      {/* Recent Researches & Documents Ready to Continue */}
      {documents.length > 0 && (
        <div className={`p-4 rounded-2xl border space-y-2.5 ${cardCls}`}>
          <div className="font-bold text-sm flex items-center justify-between">
            <span className="inline-flex items-center gap-2">
              <FilePlus2 className="w-4 h-4 text-accent" aria-hidden="true" />
              أحدث الأبحاث والملفات (للاستكمال والتوسيع)
            </span>
            <button
              type="button"
              onClick={() => onSelectSubTab("outputs")}
              className="text-xs font-bold text-accent hover:underline"
            >
              كل الملفات ←
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 text-xs">
            {documents.slice(0, 3).map((doc) => (
              <div
                key={doc.path}
                className="p-3 rounded-xl glass-subtle border border-current/10 flex flex-col justify-between gap-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="font-bold truncate">{doc.title || doc.name}</span>
                  <span className="px-2 py-0.5 rounded-full border pill-accent text-[10px] font-bold shrink-0">
                    ~{doc.estimated_pages} صفحة
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    onContinueDocument ? onContinueDocument(doc) : onSelectSubTab("outputs")
                  }
                  className="px-3 py-1.5 rounded-lg btn-accent font-bold inline-flex items-center justify-center gap-1"
                >
                  <FilePlus2 className="w-3 h-3" aria-hidden="true" />
                  كمّل / وسّع (+صفحات)
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Gmail Inbox Metadata Card */}
      <div className={`p-4 rounded-2xl border space-y-2.5 ${cardCls}`}>
        <div className="font-bold text-sm flex items-center justify-between">
          <span className="inline-flex items-center gap-2">
            <Mail className="w-4 h-4 text-amber-500" aria-hidden="true" />
            صندوق Gmail المهم (عناوين الرسائل المهمة فقط)
          </span>
          <button
            type="button"
            disabled={refreshingGmail}
            onClick={async () => {
              setRefreshingGmail(true);
              try {
                await onRefreshGmail();
                onShowToast("تم تحديث صندوق Gmail ✓");
              } catch (err) {
                onShowToast(getWorkspaceErrorMsg(err, "تعذر تحديث صندوق Gmail"));
              } finally {
                setRefreshingGmail(false);
              }
            }}
            aria-label="تحديث صندوق Gmail"
            title="تحديث صندوق Gmail"
            className="px-2.5 py-1 rounded-xl chip-neutral text-xs font-bold inline-flex items-center gap-1 disabled:opacity-50"
          >
            <RefreshCw className={`w-3 h-3 ${refreshingGmail ? "animate-spin" : ""}`} aria-hidden="true" />
            تحديث
          </button>
        </div>
        {!gmailData?.enabled ? (
          <div className="text-xs opacity-70">
            ربط Gmail متوقف حالياً — يمكنك تفعيله من الإعدادات لقراءة العناوين المهمة في ملخص اليوم.
          </div>
        ) : gmailData.items.length === 0 ? (
          <div className="text-xs opacity-75">
            {gmailData.note && gmailData.note !== "ok" ? gmailData.note : "لا توجد رسائل مهمة غير مقروءة حالياً."}
          </div>
        ) : (
          <div className="space-y-1.5 text-xs">
            {gmailData.items.slice(0, 5).map((item, idx) => (
              <div
                key={idx}
                className="p-2.5 rounded-xl glass-subtle border border-current/10 flex items-center justify-between gap-3"
              >
                <span className="font-bold truncate">{item.subject || "(بدون عنوان)"}</span>
                <span className="opacity-70 shrink-0 truncate max-w-[180px]">{item.sender}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
