import { useCallback, useEffect, useState } from "react";
import {
  Bell,
  Briefcase,
  CheckCircle2,
  Circle,
  Clipboard,
  Clock,
  Copy,
  ExternalLink,
  FileText,
  FolderOpen,
  LayoutDashboard,
  Mail,
  Pin,
  Play,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
} from "lucide-react";
import { API_BASE } from "../store/useSoonyStore";
import soonyOrbImg from "../../assets/soony-icon.png";
import { isDarkTheme } from "./Sidebar";
import { ToggleSwitch } from "./ToggleSwitch";
import type {
  ActivitySummary,
  ClipboardEntry,
  SoonyOutput,
  SoonyReminder,
  SoonyRoutine,
  SoonySettings,
  SoonyTask,
} from "../types";

type SubTab = "overview" | "tasks" | "reminders" | "outputs" | "routines" | "clipboard" | "activity";

interface Props {
  settings: SoonySettings | null;
  workspaceTick: number;
  onShowToast: (msg: string) => void;
}

export function WorkspaceView({ settings, workspaceTick, onShowToast }: Props) {
  const [subTab, setSubTab] = useState<SubTab>("overview");
  const [tasks, setTasks] = useState<SoonyTask[]>([]);
  const [reminders, setReminders] = useState<SoonyReminder[]>([]);
  const [outputs, setOutputs] = useState<SoonyOutput[]>([]);
  const [routines, setRoutines] = useState<SoonyRoutine[]>([]);
  const [clipboardItems, setClipboardItems] = useState<ClipboardEntry[]>([]);
  const [clipFilter, setClipFilter] = useState<string>("all");
  const [clipSearch, setClipSearch] = useState<string>("");
  const [activityDays, setActivityDays] = useState<number>(1);
  const [outputFilter, setOutputFilter] = useState<string>("all");
  const [outputSearch, setOutputSearch] = useState<string>("");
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

  const [newTaskTitle, setNewTaskTitle] = useState("");
  const [newTaskPriority, setNewTaskPriority] = useState<"low" | "medium" | "high">("medium");
  const [newRemTitle, setNewRemTitle] = useState("");
  const [newRemWhen, setNewRemWhen] = useState("بعد 10 دقائق");
  const [outTitle, setOutTitle] = useState("");
  const [outKind, setOutKind] = useState("docx");
  const [outContent, setOutContent] = useState("");
  const [routineName, setRoutineName] = useState("");
  const [routineApps, setRoutineApps] = useState("");
  const [routineUrls, setRoutineUrls] = useState("");
  const [routineGaming, setRoutineGaming] = useState(false);

  // Pomodoro Focus Timer (15 / 25 / 45 min)
  const [focusDurationMin, setFocusDurationMin] = useState(25);
  const [focusSecsLeft, setFocusSecsLeft] = useState(25 * 60);
  const [focusRunning, setFocusRunning] = useState(false);

  useEffect(() => {
    if (!focusRunning) return;
    const iv = setInterval(() => {
      setFocusSecsLeft((prev) => {
        if (prev <= 1) {
          setFocusRunning(false);
          onShowToast("انتهت جلسة التركيز! عاش يا بطل، خد راحة 5 دقايق");
          window.soonyDesktop?.notifyReminder("انتهت جلسة التركيز!");
          fetch(`${API_BASE}/voice/speak`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text: "عاش يا بطل، خلصت جلسة التركيز بنجاح! خد خمس دقايق راحة." }),
          }).catch(() => {});
          return focusDurationMin * 60;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(iv);
  }, [focusRunning, focusDurationMin, onShowToast]);

  const isDark = isDarkTheme(settings?.theme);
  const card = "glass-card";
  const inputCls = isDark
    ? "bg-slate-950/70 border-white/15 text-white placeholder-slate-400"
    : "bg-white/95 border-slate-200/90 text-slate-900 placeholder-slate-400";

  const loadWorkspace = useCallback(async () => {
    try {
      const [tRes, rRes, oRes, rtRes, cRes, aRes, gRes] = await Promise.all([
        fetch(`${API_BASE}/tasks`),
        fetch(`${API_BASE}/reminders`),
        fetch(`${API_BASE}/outputs`),
        fetch(`${API_BASE}/routines`),
        fetch(`${API_BASE}/clipboard/history`).catch(() => null),
        fetch(`${API_BASE}/activity?days=${activityDays}`),
        fetch(`${API_BASE}/gmail/inbox`),
      ]);
      if (tRes.ok) setTasks(await tRes.json());
      if (rRes.ok) setReminders(await rRes.json());
      if (oRes.ok) setOutputs(await oRes.json());
      if (rtRes.ok) setRoutines(await rtRes.json());
      if (cRes && cRes.ok) {
        const cl = await cRes.json();
        if (Array.isArray(cl)) setClipboardItems(cl);
      }
      if (aRes.ok) setActivity(await aRes.json());
      if (gRes.ok) setGmailData(await gRes.json());
    } catch {
      // ignore
    }
  }, [activityDays]);

  useEffect(() => {
    loadWorkspace();
  }, [loadWorkspace, workspaceTick]);

  const doneCount = tasks.filter((t) => t.status === "done").length;
  const pendingCount = tasks.length - doneCount;
  const pendingReminders = reminders.filter((r) => r.status === "pending");
  const topApp = activity.top_apps?.[0]?.process_name || "لا يوجد بعد";

  const nowDate = new Date();
  const hour = nowDate.getHours();
  const dayPct = Math.min(98, Math.max(4, Math.round(((hour * 60 + nowDate.getMinutes()) / 1440) * 100)));
  const greeting = hour < 12 ? "صباح الخير" : "مساء الخير";

  const addTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTaskTitle.trim()) return;
    const res = await fetch(`${API_BASE}/tasks`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: newTaskTitle, priority: newTaskPriority }),
    });
    setNewTaskTitle("");
    if (res?.ok) onShowToast("تمت إضافة المهمة ✓");
    loadWorkspace();
  };

  const toggleTaskDone = async (t: SoonyTask) => {
    const nextStatus = t.status === "done" ? "todo" : "done";
    await fetch(`${API_BASE}/tasks/${t.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: nextStatus }),
    });
    if (nextStatus === "done") onShowToast(`أحسنت! تم إنجاز «${t.title}»`);
    loadWorkspace();
  };

  const addReminder = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newRemTitle.trim()) return;
    await fetch(`${API_BASE}/reminders`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: newRemTitle, due_text: newRemWhen }),
    });
    setNewRemTitle("");
    onShowToast("تم جدولة التذكير — سوني هتنبهك بصوتها في ميعاده");
    loadWorkspace();
  };

  const createArtifact = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!outTitle.trim() || !outContent.trim()) return;
    const res = await fetch(`${API_BASE}/outputs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: outTitle, kind: outKind, content: outContent }),
    });
    if (res.ok) {
      setOutTitle("");
      setOutContent("");
      onShowToast(`تم إنشاء الملف (${outKind}) في مجلد المخرجات`);
      loadWorkspace();
    }
  };

  const createRoutine = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!routineName.trim()) return;
    const res = await fetch(`${API_BASE}/routines`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: routineName,
        apps: routineApps.split(",").map((s) => s.trim()).filter(Boolean),
        urls: routineUrls.split(",").map((s) => s.trim()).filter(Boolean),
        gaming_mode: routineGaming,
      }),
    });
    setRoutineName("");
    setRoutineApps("");
    setRoutineUrls("");
    setRoutineGaming(false);
    if (res?.ok) onShowToast("تم حفظ الوضع في عاداتك ✓");
    loadWorkspace();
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
      const res = await fetch(`${API_BASE}/outputs/open`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: filePath, reveal }),
      });
      const d = await res.json();
      if (!d?.ok) {
        onShowToast(d?.error || "تعذر فتح المسار");
      }
    } catch {
      onShowToast("تعذر فتح المسار على النظام");
    }
  };

  const runRoutine = async (id: string, name: string) => {
    const res = await fetch(`${API_BASE}/routines/${id}/activate`, { method: "POST" });
    if (res.ok) {
      onShowToast(`تم تشغيل ${name}`);
      loadWorkspace();
    }
  };

  const speakBriefing = async () => {
    const res = await fetch(`${API_BASE}/briefing?speak=true`, { method: "POST" });
    if (res.ok) {
      const data = await res.json();
      onShowToast(data.summary);
    }
  };

  const exportDailyPdfReport = async () => {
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
    const res = await fetch(`${API_BASE}/outputs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: `تقرير يومي سوني ${new Date().toLocaleDateString("ar-EG")}`, kind: "pdf", content }),
    });
    if (res.ok) {
      onShowToast("تم إنشاء التقرير اليومي PDF في المخرجات ✓");
      loadWorkspace();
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

  const ringPct = tasks.length > 0 ? Math.round((doneCount / tasks.length) * 100) : 0;
  const filteredOutputs = outputs.filter((o) => {
    const matchesKind = outputFilter === "all" || o.kind === outputFilter;
    const matchesQ =
      !outputSearch.trim() ||
      o.title.toLowerCase().includes(outputSearch.toLowerCase()) ||
      o.content.toLowerCase().includes(outputSearch.toLowerCase());
    return matchesKind && matchesQ;
  });

  const priorityBadge = (p: string) =>
    p === "high"
      ? { label: "عالية", cls: "bg-rose-500/15 text-rose-400 border-rose-400/30" }
      : p === "low"
      ? { label: "بسيطة", cls: "bg-sky-500/15 text-sky-400 border-sky-400/30" }
      : { label: "متوسطة", cls: "bg-amber-500/15 text-amber-400 border-amber-400/30" };

  return (
    <div className="h-full flex flex-col overflow-hidden view-enter" dir="rtl">
      {/* Top Floating Pill Workspace Navigation & Quick Actions (PDF Pages 4-13) */}
      <header className="shrink-0 px-6 pt-3 pb-2 flex flex-wrap items-center justify-between gap-2.5">
        <nav aria-label="أقسام مساحة العمل" className="flex flex-wrap items-center gap-1.5">
          {tabItems.map((item) => {
            const Icon = item.icon;
            const active = subTab === item.id;
            return (
              <button
                key={item.id}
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
            onClick={speakBriefing}
            className="px-3.5 py-1.5 rounded-full text-[11.5px] font-bold inline-flex items-center gap-1.5 pill-accent border hover:brightness-110 transition-all"
          >
            <Sparkles className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
            ملخص اليوم بالصوت
          </button>
          <button
            onClick={exportDailyPdfReport}
            className="px-3.5 py-1.5 rounded-full text-[11.5px] font-bold inline-flex items-center gap-1.5 chip-neutral border hover:brightness-110 transition-all"
          >
            <FileText className="w-3.5 h-3.5 text-accent shrink-0" aria-hidden="true" />
            تقرير يومي PDF
          </button>
        </div>
      </header>

      {/* Main Content Canvas */}
      <div className="flex-1 overflow-y-auto p-5">
        <div className="max-w-5xl mx-auto">
          {/* 1. OVERVIEW */}
          {subTab === "overview" && (
            <div className="space-y-4 card-stagger">
              {/* Hero Focus + Centered Orb + Concentric Progress Banner (PDF Page 4) */}
              <div className={`p-5 rounded-[24px] border flex flex-wrap items-center justify-between gap-4 ${card}`}>
                <div className="space-y-2.5 flex-1 min-w-[260px]">
                  <div className="text-2xl md:text-3xl font-black tracking-tight">
                    {greeting}، يا {settings?.user_name || "باشمهندس محمد"}
                  </div>
                  <p className="text-xs opacity-70">
                    {hour >= 17 ? "مساء هادي" : "يوم سعيد"} — سوني جاهز يساعدك في أي لحظة.
                  </p>
                  <div className="flex flex-wrap items-center gap-2 pt-1 text-[11.5px]">
                    <button
                      type="button"
                      onClick={() => setFocusRunning((r) => !r)}
                      className="h-8 px-4 rounded-full btn-accent font-extrabold inline-flex items-center gap-1.5 shadow"
                    >
                      <Clock className="w-3.5 h-3.5" aria-hidden="true" />
                      <span>
                        {focusRunning ? "إيقاف" : "ابدأ تركيز"}{" "}
                        <span className="font-mono">
                          {String(Math.floor(focusSecsLeft / 60)).padStart(2, "0")}:
                          {String(focusSecsLeft % 60).padStart(2, "0")}
                        </span>
                      </span>
                    </button>
                    {[25, 15, 45].map((m) => (
                      <button
                        key={m}
                        type="button"
                        onClick={() => {
                          setFocusRunning(false);
                          setFocusDurationMin(m);
                          setFocusSecsLeft(m * 60);
                        }}
                        className={`h-8 px-3 rounded-full border text-[11px] font-bold transition-colors ${
                          focusDurationMin === m ? "pill-accent font-extrabold" : "chip-neutral opacity-80 hover:opacity-100"
                        }`}
                      >
                        {m}د
                      </button>
                    ))}
                    <span className="h-8 px-3 rounded-full bg-emerald-500/15 border border-emerald-400/25 text-emerald-400 font-bold inline-flex items-center gap-1.5">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 status-dot-pulse" />
                      Online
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
                    <span
                      aria-hidden="true"
                      className="absolute inset-3 rounded-full border border-[#ff8c24]/20"
                    />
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
                        {doneCount}/{tasks.length}
                      </div>
                    </div>
                    <div className="text-xs font-extrabold">إنجاز اليوم</div>
                    <div className="text-[10px] opacity-55">التركيز · التذكيرات · المهام</div>
                  </div>
                </div>
              </div>

              {/* Unified Clickable 4-Card KPI Strip */}
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                <button
                  onClick={() => setSubTab("outputs")}
                  className="p-4 rounded-2xl glass-interactive text-right space-y-1"
                >
                  <div className="flex items-center justify-between opacity-70">
                    <span>المخرجات</span>
                    <FileText className="w-4 h-4 text-accent" aria-hidden="true" />
                  </div>
                  <div className="text-2xl font-extrabold">{outputs.length}</div>
                  <div className="text-[11px] text-accent font-bold">Word · Excel · PDF ←</div>
                </button>

                <button
                  onClick={() => setSubTab("tasks")}
                  className="p-4 rounded-2xl glass-interactive text-right space-y-1"
                >
                  <div className="flex items-center justify-between opacity-70">
                    <span>المهام المتبقية</span>
                    <CheckCircle2 className="w-4 h-4 text-emerald-400" aria-hidden="true" />
                  </div>
                  <div className="text-2xl font-extrabold">
                    {pendingCount} <span className="text-xs font-normal opacity-60">من {tasks.length}</span>
                  </div>
                  <div className="text-[11px] text-accent font-bold">إدارة الأولويات ←</div>
                </button>

                <button
                  onClick={() => setSubTab("reminders")}
                  className="p-4 rounded-2xl glass-interactive text-right space-y-1"
                >
                  <div className="flex items-center justify-between opacity-70">
                    <span>التذكيرات القادمة</span>
                    <Bell className="w-4 h-4 text-amber-400" aria-hidden="true" />
                  </div>
                  <div className="text-2xl font-extrabold">{pendingReminders.length}</div>
                  <div className="text-[11px] text-accent font-bold">بصوت سوني ←</div>
                </button>

                <button
                  onClick={() => setSubTab("activity")}
                  className="p-4 rounded-2xl glass-interactive text-right space-y-1"
                >
                  <div className="flex items-center justify-between opacity-70">
                    <span>نشاط الجهاز اليوم</span>
                    <Clock className="w-4 h-4 text-sky-400" aria-hidden="true" />
                  </div>
                  <div className="text-2xl font-extrabold">{activity.total_minutes} د</div>
                  <div className="text-[11px] opacity-75 truncate">الأكثر: {topApp}</div>
                </button>
              </div>

              {/* Today Timeline */}
              <div className={`p-4 rounded-2xl border space-y-3 ${card}`}>
                <div className="flex items-center justify-between text-xs font-bold">
                  <span>الجدول الزمني لليوم (Today timeline)</span>
                  <span className="opacity-65 font-normal">
                    النشاط ({activity.total_minutes}د) · التذكيرات ({pendingReminders.length}) · المهام ({tasks.length})
                  </span>
                </div>
                <div className="relative pt-3 pb-1">
                  <div className="h-2 rounded-full bg-current/10 relative">
                    <div
                      className="absolute top-0 bottom-0 right-0 rounded-full bar-accent"
                      style={{ width: `${dayPct}%` }}
                    />
                    <span
                      title="الوقت الحالي"
                      className="absolute -top-1 w-4 h-4 rounded-full bar-accent border-2 border-white shadow"
                      style={{ right: `${Math.min(96, dayPct)}%` }}
                    />
                  </div>
                  <div className="flex justify-between text-[10.5px] opacity-60 font-mono mt-2">
                    <span>12am</span>
                    <span>6am</span>
                    <span>12pm</span>
                    <span>6pm</span>
                    <span>Today</span>
                  </div>
                </div>
              </div>

              {/* Up Next + Smart Suggestions */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className={`p-4 rounded-2xl border space-y-3 ${card}`}>
                  <div className="font-bold text-sm flex items-center justify-between">
                    <span>التالي الآن (Up next)</span>
                    <button
                      onClick={() => setSubTab("tasks")}
                      className="text-xs font-bold text-accent hover:underline"
                    >
                      + أضف مهمة
                    </button>
                  </div>
                  {pendingReminders.length > 0 ? (
                    pendingReminders.slice(0, 3).map((r) => (
                      <div key={r.id} className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-400/30 flex items-center justify-between text-xs">
                        <span className="font-bold">{r.title}</span>
                        <span className="opacity-75 font-mono">
                          {new Date(r.due_at).toLocaleTimeString("ar-EG", { hour: "2-digit", minute: "2-digit" })}
                        </span>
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

                <div className={`p-4 rounded-2xl border space-y-3 ${card}`}>
                  <div className="font-bold text-sm flex items-center justify-between">
                    <span>اختصارات الإنتاجية</span>
                    <button
                      onClick={() => setSubTab("routines")}
                      className="text-xs font-bold text-accent hover:underline"
                    >
                      عاداتك ←
                    </button>
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-[11.5px]">
                    <button
                      onClick={() => setSubTab("tasks")}
                      className="p-3 rounded-xl chip-neutral text-right space-y-1"
                    >
                      <div className="font-extrabold">توليد مهام</div>
                      <div className="opacity-65 text-[10.5px]">رتب خطوات شغلك</div>
                    </button>
                    <button
                      onClick={() => setSubTab("outputs")}
                      className="p-3 rounded-xl chip-neutral text-right space-y-1"
                    >
                      <div className="font-extrabold">إنشاء ملف</div>
                      <div className="opacity-65 text-[10.5px]">Word · Excel · PDF</div>
                    </button>
                    <button
                      onClick={speakBriefing}
                      className="p-3 rounded-xl chip-neutral text-right space-y-1"
                    >
                      <div className="font-extrabold">ملخص اليوم</div>
                      <div className="opacity-65 text-[10.5px]">تقرير صوتي فوري</div>
                    </button>
                  </div>
                </div>
              </div>

              {/* Gmail Inbox Metadata Card */}
              <div className={`p-4 rounded-2xl border space-y-2.5 ${card}`}>
                <div className="font-bold text-sm flex items-center justify-between">
                  <span className="inline-flex items-center gap-2">
                    <Mail className="w-4 h-4 text-amber-500" aria-hidden="true" />
                    صندوق Gmail المهم (عناوين الرسائل المهمة فقط)
                  </span>
                  <button
                    onClick={loadWorkspace}
                    aria-label="تحديث صندوق Gmail"
                    className="px-2.5 py-1 rounded-xl chip-neutral text-xs font-bold inline-flex items-center gap-1"
                  >
                    <RefreshCw className="w-3 h-3" aria-hidden="true" />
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
          )}

          {/* 2. TASKS */}
          {subTab === "tasks" && (
            <div className="space-y-4">
              <form onSubmit={addTask} className={`p-4 rounded-2xl border flex flex-wrap gap-2 text-xs ${card}`}>
                <input
                  value={newTaskTitle}
                  onChange={(e) => setNewTaskTitle(e.target.value)}
                  placeholder="أضف مهمة جديدة..."
                  className={`flex-1 min-w-[200px] px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                />
                <select
                  value={newTaskPriority}
                  onChange={(e) => setNewTaskPriority(e.target.value as any)}
                  className={`px-3 py-2 rounded-xl border ${inputCls}`}
                >
                  <option value="high">أولوية عالية</option>
                  <option value="medium">أولوية متوسطة</option>
                  <option value="low">أولوية بسيطة</option>
                </select>
                <button type="submit" className="px-5 py-2 rounded-full btn-accent font-bold inline-flex items-center gap-1.5">
                  <Plus className="w-4 h-4" />
                  إضافة
                </button>
              </form>

              <div className="space-y-2">
                {tasks.map((t) => {
                  const p = priorityBadge(t.priority);
                  return (
                    <div key={t.id} className={`p-3.5 rounded-2xl border flex items-center justify-between text-sm ${card}`}>
                      <button onClick={() => toggleTaskDone(t)} className="flex items-center gap-3 text-right min-w-0 flex-1">
                        {t.status === "done" ? (
                          <CheckCircle2 className="w-5 h-5 text-emerald-500 shrink-0" />
                        ) : (
                          <Circle className="w-5 h-5 opacity-50 shrink-0" />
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
                        onClick={async () => {
                          await fetch(`${API_BASE}/tasks/${t.id}`, { method: "DELETE" });
                          loadWorkspace();
                        }}
                        aria-label={`حذف مهمة ${t.title}`}
                        className="p-1.5 rounded-lg hover:bg-rose-500/20 text-rose-500 shrink-0"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  );
                })}
                {tasks.length === 0 && (
                  <div className="relative py-20 flex flex-col items-center justify-center text-center text-xs">
                    <div
                      aria-hidden="true"
                      className="pointer-events-none relative w-48 h-48 flex items-center justify-center"
                    >
                      <span className="absolute inset-0 rounded-full border border-[#ff8c24]/15" />
                      <span className="absolute inset-5 rounded-full border border-[#ff8c24]/25" />
                      <span
                        className="absolute inset-9 rounded-full"
                        style={{
                          background:
                            "radial-gradient(circle, rgba(255,115,20,0.28) 0%, transparent 72%)",
                        }}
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
          )}

          {/* 3. REMINDERS */}
          {subTab === "reminders" && (
            <div className="space-y-4">
              <form onSubmit={addReminder} className={`p-4 rounded-2xl border flex flex-wrap gap-2 text-xs ${card}`}>
                <input
                  value={newRemTitle}
                  onChange={(e) => setNewRemTitle(e.target.value)}
                  placeholder="فكريني بإيه؟ (مثلاً: ميتنج مع الفريق)"
                  className={`flex-1 min-w-[200px] px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                />
                <input
                  value={newRemWhen}
                  onChange={(e) => setNewRemWhen(e.target.value)}
                  placeholder="متى؟ (مثلاً: بعد 10 دقائق / بكرة الساعة 9)"
                  className={`w-56 px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                />
                <button type="submit" className="px-5 py-2 rounded-full btn-accent font-bold inline-flex items-center gap-1.5 transition-all">
                  <Bell className="w-4 h-4" />
                  جدولة بصوت سوني
                </button>
              </form>

              <div className="space-y-2">
                {reminders.map((r) => (
                  <div key={r.id} className={`p-3.5 rounded-2xl border flex items-center justify-between text-xs ${card}`}>
                    <div>
                      <div className="text-sm font-bold">{r.title}</div>
                      <div className="opacity-70 mt-0.5">
                        الميعاد: {new Date(r.due_at).toLocaleString("ar-EG")} · الحالة:{" "}
                        <span className={r.status === "fired" ? "text-amber-500 font-bold" : ""}>{r.status}</span>
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        onClick={async () => {
                          await fetch(`${API_BASE}/reminders/${r.id}`, {
                            method: "PATCH",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ snooze_minutes: 10 }),
                          });
                          loadWorkspace();
                        }}
                        className="px-2.5 py-1 rounded-lg bg-amber-500/15 text-amber-500 font-bold hover:bg-amber-500/25"
                      >
                        تأجيل 10 د
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          await fetch(`${API_BASE}/reminders/${r.id}`, { method: "DELETE" });
                          onShowToast("تم حذف التذكير");
                          loadWorkspace();
                        }}
                        aria-label={`حذف تذكير ${r.title}`}
                        className="p-1.5 rounded-lg hover:bg-rose-500/20 text-rose-500"
                      >
                        <Trash2 className="w-4 h-4" aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                ))}
                {reminders.length === 0 && (
                  <div className="relative py-20 flex flex-col items-center justify-center text-center text-xs">
                    <div
                      aria-hidden="true"
                      className="pointer-events-none relative w-48 h-48 flex items-center justify-center"
                    >
                      <span className="absolute inset-0 rounded-full border border-[#ff8c24]/15" />
                      <span className="absolute inset-5 rounded-full border border-[#ff8c24]/25" />
                      <span
                        className="absolute inset-9 rounded-full"
                        style={{
                          background:
                            "radial-gradient(circle, rgba(255,115,20,0.28) 0%, transparent 72%)",
                        }}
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
          )}

          {/* 4. OUTPUTS & ARTIFACTS */}
          {subTab === "outputs" && (
            <div className="space-y-4">
              <form onSubmit={createArtifact} className={`p-4 rounded-2xl border space-y-2.5 text-xs ${card}`}>
                <div className="font-bold text-sm">إنشاء ملف مخرج حقيقي (Word / Excel / PowerPoint / PDF / Note)</div>
                <div className="flex flex-wrap gap-2">
                  <input
                    value={outTitle}
                    onChange={(e) => setOutTitle(e.target.value)}
                    placeholder="عنوان الملف..."
                    className={`flex-1 min-w-[200px] px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                  />
                  <select
                    value={outKind}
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
                  onChange={(e) => setOutContent(e.target.value)}
                  placeholder="اكتب المحتوى أو جدول Markdown (| عمود 1 | عمود 2 |)..."
                  className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                />
                <button type="submit" className="px-4 py-2 rounded-xl btn-accent font-bold">
                  توليد وحفظ الملف
                </button>
              </form>

              {/* Filter & Search Strip for Outputs */}
              <div className={`p-3 rounded-2xl border flex flex-wrap items-center justify-between gap-2 text-xs ${card}`}>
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
                      onClick={() => setOutputFilter(f.id)}
                      className={`px-3 py-1 rounded-full font-bold ${
                        outputFilter === f.id ? "btn-accent" : "chip-neutral opacity-80"
                      }`}
                    >
                      {f.label}
                    </button>
                  ))}
                </div>
                <div className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl border ${inputCls}`}>
                  <Search className="w-3.5 h-3.5 opacity-60" />
                  <input
                    value={outputSearch}
                    onChange={(e) => setOutputSearch(e.target.value)}
                    placeholder="ابحث في المخرجات..."
                    className="bg-transparent focus:outline-none w-40"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {filteredOutputs.map((o) => (
                  <div key={o.id} className={`p-4 rounded-2xl border space-y-2.5 text-xs ${card}`}>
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
                        onClick={async () => {
                          await fetch(`${API_BASE}/outputs/${o.id}`, { method: "DELETE" });
                          loadWorkspace();
                        }}
                        aria-label={`حذف مخرج ${o.title}`}
                        className="text-rose-500 hover:bg-rose-500/20 p-1 rounded"
                      >
                        <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                ))}
                {filteredOutputs.length === 0 && (
                  <div className={`md:col-span-2 p-10 rounded-2xl border text-center text-xs opacity-65 ${card}`}>
                    لا توجد ملفات مخرجات مطابقة حالياً.
                  </div>
                )}
              </div>
            </div>
          )}

          {/* 5. ROUTINES */}
          {subTab === "routines" && (
            <div className="space-y-4">
              <form onSubmit={createRoutine} className={`p-4 rounded-2xl border space-y-3 text-xs ${card}`}>
                <div className="font-bold text-sm">إنشاء وضع روتيني جديد (تقدر تشغله بصوتك: «سوني شغّلي وضع ...»)</div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                  <input
                    value={routineName}
                    onChange={(e) => setRoutineName(e.target.value)}
                    placeholder="اسم الوضع (مثلاً: وضع التصميم)"
                    className={`px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                  />
                  <input
                    value={routineApps}
                    onChange={(e) => setRoutineApps(e.target.value)}
                    placeholder="برامج (winword.exe, code)"
                    className={`px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                  />
                  <input
                    value={routineUrls}
                    onChange={(e) => setRoutineUrls(e.target.value)}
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
                  <button type="submit" className="px-5 py-2 rounded-full btn-accent font-bold">حفظ الوضع</button>
                </div>
              </form>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                {routines.map((r) => (
                  <div key={r.id} className={`p-4 rounded-[22px] border flex flex-col justify-between gap-3 text-xs ${card}`}>
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="font-bold text-sm flex items-center gap-1.5">
                          <Briefcase className="w-4 h-4 text-accent shrink-0" />
                          <span className="truncate">{r.name}</span>
                        </div>
                        <div className="opacity-70 mt-1 truncate">
                          البرامج: {r.apps.join(", ") || "لا يوجد"} · الروابط: {r.urls.length}
                        </div>
                      </div>
                      <button
                        onClick={async () => {
                          await fetch(`${API_BASE}/routines/${r.id}`, { method: "DELETE" });
                          loadWorkspace();
                        }}
                        aria-label={`حذف روتين ${r.name}`}
                        className="p-1.5 text-rose-500 hover:bg-rose-500/20 rounded-lg shrink-0"
                      >
                        <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                      </button>
                    </div>
                    <button
                      onClick={() => runRoutine(r.id, r.name)}
                      className="w-full py-2 rounded-full btn-accent font-bold inline-flex items-center justify-center gap-1.5"
                    >
                      <Play className="w-3.5 h-3.5" aria-hidden="true" />
                      تشغيل
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* 5b. SMART CLIPBOARD HISTORY */}
          {subTab === "clipboard" && (
            <div className="space-y-4">
              <div className={`p-4 rounded-2xl border space-y-3 text-xs ${card}`}>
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
                    onClick={async () => {
                      await fetch(`${API_BASE}/clipboard/history?keep_pinned=true`, { method: "DELETE" });
                      onShowToast("تم مسح عناصر الحافظة غير المثبتة");
                      loadWorkspace();
                    }}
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
                        className={`px-3 py-1 rounded-full font-bold border transition-colors ${
                          clipFilter === f.id
                            ? "btn-accent"
                            : "chip-neutral opacity-80 hover:opacity-100"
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
                  .map((item) => (
                    <div key={item.id} className={`p-3.5 rounded-2xl border flex items-start justify-between gap-3 ${card}`}>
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
                          onClick={async () => {
                            await fetch(`${API_BASE}/clipboard/history/${item.id}/copy`, { method: "POST" });
                            navigator.clipboard?.writeText(item.content).catch(() => {});
                            onShowToast("تم نسخ العنصر للحافظة ✓");
                          }}
                          aria-label="نسخ للحافظة"
                          title="نسخ للحافظة"
                          className="p-2 rounded-xl btn-accent"
                        >
                          <Copy className="w-3.5 h-3.5" aria-hidden="true" />
                        </button>
                        <button
                          type="button"
                          onClick={async () => {
                            await fetch(`${API_BASE}/clipboard/history/${item.id}/pin`, { method: "POST" });
                            loadWorkspace();
                          }}
                          aria-label={item.pinned ? "إلغاء التثبيت" : "تثبيت العنصر"}
                          title={item.pinned ? "إلغاء التثبيت" : "تثبيت"}
                          className={`p-2 rounded-xl border ${
                            item.pinned ? "bg-amber-500/20 border-amber-400/40 text-amber-500" : "chip-neutral opacity-80"
                          }`}
                        >
                          <Pin className="w-3.5 h-3.5" aria-hidden="true" />
                        </button>
                        <button
                          type="button"
                          onClick={async () => {
                            await fetch(`${API_BASE}/clipboard/history/${item.id}`, { method: "DELETE" });
                            loadWorkspace();
                          }}
                          aria-label="حذف عنصر الحافظة"
                          className="p-2 rounded-xl text-rose-500 hover:bg-rose-500/20"
                        >
                          <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                        </button>
                      </div>
                    </div>
                  ))}
                {clipboardItems.length === 0 && (
                  <div className={`p-10 rounded-2xl border text-center opacity-60 ${card}`}>
                    لا توجد عناصر محفوظة في الحافظة الذكية بعد — انسخ أي نص أو رابط على جهازك وسيظهر هنا تلقائياً
                  </div>
                )}
              </div>
            </div>
          )}

          {/* 6. LOCAL ACTIVITY */}
          {subTab === "activity" && (
            <div className="space-y-4">
              <div className={`p-4 rounded-2xl border flex flex-wrap items-center justify-between gap-2 text-xs ${card}`}>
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
                    onClick={async () => {
                      await fetch(`${API_BASE}/activity`, { method: "DELETE" });
                      loadWorkspace();
                    }}
                    className="px-3 py-1 rounded-xl font-bold bg-rose-500/15 text-rose-500 hover:bg-rose-500/25"
                  >
                    مسح السجل
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                <div className={`p-5 rounded-[22px] border space-y-3 ${card}`}>
                  <div className="font-extrabold text-sm flex items-center gap-2">
                    <span className="w-7 h-7 rounded-lg pill-accent border flex items-center justify-center">
                      <LayoutDashboard className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                    </span>
                    أكثر البرامج استخداماً ({activity.total_minutes} دقيقة)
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

                {/* Glowing Orange Donut Ring Chart (PDF Page 13) */}
                <div className={`p-5 rounded-[22px] border space-y-3 flex flex-col justify-between ${card}`}>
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
          )}
        </div>
      </div>
    </div>
  );
}
