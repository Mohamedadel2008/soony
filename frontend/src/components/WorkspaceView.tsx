import { useCallback, useEffect, useRef, useState } from "react";
import {
  Bell,
  CheckCircle2,
  Clipboard,
  Clock,
  FileText,
  LayoutDashboard,
  Loader2,
  Sparkles,
} from "lucide-react";
import { apiFetch, apiJson } from "../utils/api";
import { isDarkTheme } from "./Sidebar";
import type {
  ActivitySummary,
  ClipboardEntry,
  ConnectionState,
  FocusMode,
  OutputDocumentEntry,
  SoonyOutput,
  SoonyReminder,
  SoonyRoutine,
  SoonySettings,
  SoonyTask,
} from "../types";
import { WorkspaceOverviewPanel } from "./workspace/WorkspaceOverviewPanel";
import { TasksPanel } from "./workspace/FocusTasksPanel";
import { RemindersPanel } from "./workspace/RemindersPanel";
import { OutputsPanel, RoutinesPanel } from "./workspace/OutputsRoutinesPanel";
import { ContinueDocumentModal } from "./workspace/ContinueDocumentModal";
import { ActivityPanel, ClipboardPanel } from "./workspace/ClipboardActivityPanel";
import {
  type ConfirmDeleteRequest,
  getWorkspaceErrorMsg,
  WorkspaceDeleteDialog,
  WorkspaceErrorBanner,
  WorkspaceLoadingSkeleton,
} from "./workspace/workspaceHelpers";

type SubTab = "overview" | "tasks" | "reminders" | "outputs" | "routines" | "clipboard" | "activity";

interface Props {
  settings: SoonySettings | null;
  workspaceTick: number;
  onShowToast: (msg: string) => void;
  connectionState?: ConnectionState;
  isOnline?: boolean;
  focusMode?: FocusMode;
  focusSecondsLeft?: number;
  focusRunning?: boolean;
  startFocusTimer?: () => void;
  pauseFocusTimer?: () => void;
  resetFocusTimer?: () => void;
  switchFocusMode?: (mode: FocusMode) => void;
}

export function WorkspaceView({
  settings,
  workspaceTick,
  onShowToast,
  connectionState,
  isOnline,
  focusMode: propFocusMode,
  focusSecondsLeft: propFocusSecondsLeft,
  focusRunning: propFocusRunning,
  startFocusTimer,
  pauseFocusTimer,
  resetFocusTimer,
  switchFocusMode,
}: Props) {
  const [subTab, setSubTab] = useState<SubTab>("overview");
  const [tasks, setTasks] = useState<SoonyTask[]>([]);
  const [reminders, setReminders] = useState<SoonyReminder[]>([]);
  const [outputs, setOutputs] = useState<SoonyOutput[]>([]);
  const [outputDocs, setOutputDocs] = useState<OutputDocumentEntry[]>([]);
  const [overviewExtendDoc, setOverviewExtendDoc] = useState<OutputDocumentEntry | null>(null);
  const [routines, setRoutines] = useState<SoonyRoutine[]>([]);
  const [clipboardItems, setClipboardItems] = useState<ClipboardEntry[]>([]);
  const [activityDays, setActivityDays] = useState<number>(1);
  const [activity, setActivity] = useState<ActivitySummary>({
    days: 1,
    total_minutes: 0,
    top_apps: [],
    by_category: [],
  });
  const [gmailData, setGmailData] = useState<{
    enabled: boolean;
    items: { sender: string; subject: string; date: string }[];
    note?: string;
  } | null>(null);

  const [initialLoading, setInitialLoading] = useState(true);
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [speakingBriefing, setSpeakingBriefing] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<ConfirmDeleteRequest | null>(null);
  const [deleting, setDeleting] = useState(false);

  // Local fallback Focus Timer when global store props are omitted (e.g. isolated unit tests)
  const [localFocusMode, setLocalFocusMode] = useState<FocusMode>(25);
  const [localFocusSecsLeft, setLocalFocusSecsLeft] = useState(25 * 60);
  const [localFocusRunning, setLocalFocusRunning] = useState(false);

  const hasGlobalTimer =
    typeof propFocusSecondsLeft === "number" &&
    typeof propFocusRunning === "boolean" &&
    Boolean(startFocusTimer && pauseFocusTimer && switchFocusMode);

  const effectiveFocusMode = hasGlobalTimer ? propFocusMode ?? 25 : localFocusMode;
  const effectiveSecsLeft = hasGlobalTimer ? propFocusSecondsLeft! : localFocusSecsLeft;
  const effectiveRunning = hasGlobalTimer ? propFocusRunning! : localFocusRunning;

  useEffect(() => {
    if (hasGlobalTimer || !localFocusRunning) return;
    const iv = setInterval(() => {
      setLocalFocusSecsLeft((prev) => {
        if (prev <= 1) {
          setLocalFocusRunning(false);
          onShowToast("انتهت جلسة التركيز! عاش يا بطل، خد راحة 5 دقايق");
          window.soonyDesktop?.notifyReminder("انتهت جلسة التركيز!");
          void apiFetch("/voice/speak", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text: "عاش يا بطل، خلصت جلسة التركيز بنجاح! خد خمس دقايق راحة." }),
          }).catch(() => {});
          return localFocusMode * 60;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(iv);
  }, [hasGlobalTimer, localFocusRunning, localFocusMode, onShowToast]);

  const handleToggleFocus = () => {
    if (hasGlobalTimer) {
      if (effectiveRunning) pauseFocusTimer!();
      else startFocusTimer!();
    } else {
      setLocalFocusRunning((r) => !r);
    }
  };

  const handleSwitchFocusMode = (m: FocusMode) => {
    if (hasGlobalTimer) {
      switchFocusMode!(m);
    } else {
      setLocalFocusRunning(false);
      setLocalFocusMode(m);
      setLocalFocusSecsLeft(m * 60);
    }
  };

  const handleResetFocus = () => {
    if (hasGlobalTimer && resetFocusTimer) {
      resetFocusTimer();
    } else {
      setLocalFocusRunning(false);
      setLocalFocusSecsLeft(localFocusMode * 60);
    }
  };

  const isDark = isDarkTheme(settings?.theme);
  const card = "glass-card";
  const inputCls = isDark
    ? "bg-slate-950/70 border-white/15 text-white placeholder-slate-400"
    : "bg-white/95 border-slate-200/90 text-slate-900 placeholder-slate-400";

  // Granular data loaders (#32)
  const loadTasks = useCallback(async () => {
    const data = await apiJson<SoonyTask[]>("/tasks");
    if (Array.isArray(data)) setTasks(data);
  }, []);

  const loadReminders = useCallback(async () => {
    const data = await apiJson<SoonyReminder[]>("/reminders");
    if (Array.isArray(data)) setReminders(data);
  }, []);

  const loadOutputs = useCallback(async () => {
    const data = await apiJson<SoonyOutput[]>("/outputs");
    if (Array.isArray(data)) setOutputs(data);
  }, []);

  const loadOutputDocs = useCallback(async () => {
    const data = await apiJson<{ documents?: OutputDocumentEntry[] } | OutputDocumentEntry[]>(
      "/outputs/documents?limit=24"
    );
    if (Array.isArray(data)) {
      setOutputDocs(data);
    } else if (data && Array.isArray(data.documents)) {
      setOutputDocs(data.documents);
    }
  }, []);

  const loadRoutines = useCallback(async () => {
    const data = await apiJson<SoonyRoutine[]>("/routines");
    if (Array.isArray(data)) setRoutines(data);
  }, []);

  const loadClipboard = useCallback(async () => {
    const data = await apiJson<ClipboardEntry[]>("/clipboard/history");
    if (Array.isArray(data)) setClipboardItems(data);
  }, []);

  const loadActivity = useCallback(
    async (days = activityDays) => {
      const data = await apiJson<ActivitySummary>(`/activity?days=${days}`);
      if (data && typeof data === "object") setActivity(data);
    },
    [activityDays]
  );

  const loadGmail = useCallback(async () => {
    const data = await apiJson<{
      enabled: boolean;
      items: { sender: string; subject: string; date: string }[];
      note?: string;
    }>("/gmail/inbox");
    if (data && typeof data === "object") setGmailData(data);
  }, []);

  const loadAll = useCallback(async () => {
    setLoadError(null);
    const settled = await Promise.allSettled([
      loadTasks(),
      loadReminders(),
      loadOutputs(),
      loadOutputDocs(),
      loadRoutines(),
      loadClipboard(),
      loadActivity(activityDays),
      loadGmail(),
    ]);
    const anySucceeded = settled.some((s) => s.status === "fulfilled");
    if (!anySucceeded) {
      const firstErr = settled.find((s): s is PromiseRejectedResult => s.status === "rejected");
      setLoadError(getWorkspaceErrorMsg(firstErr?.reason, "تعذر تحميل بيانات مساحة العمل حالياً"));
    } else {
      setHasLoadedOnce(true);
    }
    setInitialLoading(false);
  }, [loadTasks, loadReminders, loadOutputs, loadOutputDocs, loadRoutines, loadClipboard, loadActivity, loadGmail, activityDays]);

  const dirtyWhileHiddenRef = useRef(false);

  // Initial load + workspaceTick refresh (pause when document.hidden === true #31)
  useEffect(() => {
    if (hasLoadedOnce && typeof document !== "undefined" && document.hidden) {
      dirtyWhileHiddenRef.current = true;
      return;
    }
    void loadAll();
  }, [loadAll, workspaceTick, hasLoadedOnce]);

  useEffect(() => {
    if (!hasLoadedOnce) return;
    void loadActivity(activityDays).catch((err) => {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر تحديث سجل النشاط"));
    });
  }, [activityDays, hasLoadedOnce, loadActivity, onShowToast]);

  useEffect(() => {
    const onVisibility = () => {
      if (!document.hidden && dirtyWhileHiddenRef.current) {
        dirtyWhileHiddenRef.current = false;
        void loadAll();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [loadAll]);

  const doneCount = tasks.filter((t) => t.status === "done").length;
  const pendingCount = tasks.length - doneCount;
  const pendingReminders = reminders.filter((r) => r.status === "pending");

  const speakBriefing = async () => {
    if (speakingBriefing) return;
    setSpeakingBriefing(true);
    try {
      const data = await apiJson<{ summary?: string }>("/briefing?speak=true", { method: "POST" });
      onShowToast(data.summary || "تم تشغيل ملخص اليوم الصوتي ✓");
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر تشغيل ملخص اليوم الصوتي"));
    } finally {
      setSpeakingBriefing(false);
    }
  };

  const exportDailyPdfReport = async () => {
    if (exportingPdf) return;
    setExportingPdf(true);
    try {
      const openList = tasks.filter((t) => t.status !== "done").map((t) => `- [ ] ${t.title} (${t.priority})`);
      const doneList = tasks.filter((t) => t.status === "done").map((t) => `- [x] ${t.title}`);
      const remList = pendingReminders.map((r) => `- ${r.title}`);
      const appsList = activity.top_apps.slice(0, 5).map((a) => `- ${a.process_name}: ${a.minutes} دقيقة`);
      const content = [
        `## ملخص المهام (منجز ${doneCount} من ${tasks.length})`,
        ...(openList.length ? openList : ["- لا توجد مهام متبقية"]),
        ...(doneList.length ? ["", "## المنجزة اليوم", ...doneList] : []),
        "",
        "## التذكيرات القادمة",
        ...(remList.length ? remList : ["- لا توجد تذكيرات معلقة"]),
        "",
        `## النشاط المحلي (${activity.total_minutes} دقيقة)`,
        ...(appsList.length ? appsList : ["- لم يُسجل نشاط بعد"]),
      ].join("\n");
      await apiJson("/outputs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: `تقرير يومي سوني ${new Date().toLocaleDateString("ar-EG")}`,
          kind: "pdf",
          content,
        }),
      });
      onShowToast("تم إنشاء التقرير اليومي PDF في المخرجات ✓");
      await loadOutputs();
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر إنشاء التقرير اليومي PDF"));
    } finally {
      setExportingPdf(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!confirmDelete || deleting) return;
    setDeleting(true);
    try {
      await confirmDelete.onConfirm();
      setConfirmDelete(null);
    } catch (err) {
      onShowToast(getWorkspaceErrorMsg(err, "تعذر تنفيذ الحذف حالياً"));
    } finally {
      setDeleting(false);
    }
  };

  const tabItems: { id: SubTab; label: string; icon: any }[] = [
    { id: "overview", label: "نظرة عامة", icon: LayoutDashboard },
    { id: "activity", label: "النشاط المحلي", icon: Clock },
    { id: "tasks", label: `المهام (${pendingCount})`, icon: CheckCircle2 },
    { id: "reminders", label: "التذكيرات", icon: Bell },
    { id: "outputs", label: `المخرجات (${outputs.length})`, icon: FileText },
    { id: "routines", label: "عاداتك", icon: Sparkles },
    { id: "clipboard", label: `الحافظة الذكية (${clipboardItems.length})`, icon: Clipboard },
  ];

  return (
    <div className="h-full flex flex-col overflow-hidden view-enter" dir="rtl">
      <header className="shrink-0 px-6 pt-3 pb-2 flex flex-wrap items-center justify-between gap-2.5">
        <nav aria-label="أقسام مساحة العمل" className="flex flex-wrap items-center gap-1.5">
          {tabItems.map((item) => {
            const Icon = item.icon;
            const active = subTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setSubTab(item.id)}
                aria-current={active ? "page" : undefined}
                className={`px-3.5 py-1.5 rounded-full text-xs font-bold inline-flex items-center gap-1.5 border transition-all ${
                  active ? "btn-accent shadow-sm" : "chip-neutral opacity-85 hover:opacity-100"
                }`}
              >
                <Icon className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={speakingBriefing}
            onClick={() => void speakBriefing()}
            className="px-3.5 py-1.5 rounded-full text-[11.5px] font-bold inline-flex items-center gap-1.5 pill-accent border hover:brightness-110 transition-all disabled:opacity-50"
          >
            {speakingBriefing ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" aria-hidden="true" />
            ) : (
              <Sparkles className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
            )}
            {speakingBriefing ? "جاري التلخيص..." : "ملخص اليوم بالصوت"}
          </button>
          <button
            type="button"
            disabled={exportingPdf}
            onClick={() => void exportDailyPdfReport()}
            className="px-3.5 py-1.5 rounded-full text-[11.5px] font-bold inline-flex items-center gap-1.5 chip-neutral border hover:brightness-110 transition-all disabled:opacity-50"
          >
            {exportingPdf ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin text-accent shrink-0" aria-hidden="true" />
            ) : (
              <FileText className="w-3.5 h-3.5 text-accent shrink-0" aria-hidden="true" />
            )}
            {exportingPdf ? "جاري التصدير..." : "تقرير يومي PDF"}
          </button>
        </div>
      </header>

      <div className="flex-1 overflow-y-auto p-5">
        <div className="max-w-5xl mx-auto">
          {initialLoading && !hasLoadedOnce ? (
            <WorkspaceLoadingSkeleton cardCls={card} />
          ) : loadError && !hasLoadedOnce ? (
            <WorkspaceErrorBanner message={loadError} onRetry={() => void loadAll()} cardCls={card} />
          ) : (
            <>
              {subTab === "overview" && (
                <WorkspaceOverviewPanel
                  settings={settings}
                  cardCls={card}
                  tasks={tasks}
                  reminders={reminders}
                  outputs={outputs}
                  documents={outputDocs}
                  activity={activity}
                  gmailData={gmailData}
                  focusMode={effectiveFocusMode}
                  focusSecondsLeft={effectiveSecsLeft}
                  focusRunning={effectiveRunning}
                  onToggleFocus={handleToggleFocus}
                  onSwitchFocusMode={handleSwitchFocusMode}
                  onResetFocus={handleResetFocus}
                  connectionState={connectionState}
                  isOnline={isOnline}
                  hasLoaded={hasLoadedOnce}
                  speakingBriefing={speakingBriefing}
                  onSpeakBriefing={() => void speakBriefing()}
                  onRefreshGmail={loadGmail}
                  onSelectSubTab={setSubTab}
                  onContinueDocument={setOverviewExtendDoc}
                  onShowToast={onShowToast}
                />
              )}

              {subTab === "tasks" && (
                <TasksPanel
                  tasks={tasks}
                  setTasks={setTasks}
                  cardCls={card}
                  inputCls={inputCls}
                  onRefreshTasks={loadTasks}
                  onRequestDelete={setConfirmDelete}
                  onShowToast={onShowToast}
                />
              )}

              {subTab === "reminders" && (
                <RemindersPanel
                  reminders={reminders}
                  cardCls={card}
                  inputCls={inputCls}
                  onRefreshReminders={loadReminders}
                  onRequestDelete={setConfirmDelete}
                  onShowToast={onShowToast}
                />
              )}

              {subTab === "outputs" && (
                <OutputsPanel
                  outputs={outputs}
                  documents={outputDocs}
                  cardCls={card}
                  inputCls={inputCls}
                  onRefreshOutputs={loadOutputs}
                  onRefreshDocuments={loadOutputDocs}
                  onRequestDelete={setConfirmDelete}
                  onShowToast={onShowToast}
                />
              )}

              {subTab === "routines" && (
                <RoutinesPanel
                  routines={routines}
                  cardCls={card}
                  inputCls={inputCls}
                  onRefreshRoutines={loadRoutines}
                  onRequestDelete={setConfirmDelete}
                  onShowToast={onShowToast}
                />
              )}

              {subTab === "clipboard" && (
                <ClipboardPanel
                  clipboardItems={clipboardItems}
                  setClipboardItems={setClipboardItems}
                  cardCls={card}
                  inputCls={inputCls}
                  onRefreshClipboard={loadClipboard}
                  onRequestDelete={setConfirmDelete}
                  onShowToast={onShowToast}
                />
              )}

              {subTab === "activity" && (
                <ActivityPanel
                  activity={activity}
                  activityDays={activityDays}
                  setActivityDays={setActivityDays}
                  cardCls={card}
                  onRefreshActivity={loadActivity}
                  onRequestDelete={setConfirmDelete}
                  onShowToast={onShowToast}
                />
              )}
            </>
          )}
        </div>
      </div>

      <WorkspaceDeleteDialog
        request={confirmDelete}
        busy={deleting}
        onCancel={() => !deleting && setConfirmDelete(null)}
        onConfirm={() => void handleConfirmDelete()}
      />

      <ContinueDocumentModal
        doc={overviewExtendDoc}
        inputCls={inputCls}
        onClose={() => setOverviewExtendDoc(null)}
        onShowToast={onShowToast}
        onStarted={() => {
          void loadOutputs();
          void loadOutputDocs();
        }}
      />
    </div>
  );
}

export default WorkspaceView;
