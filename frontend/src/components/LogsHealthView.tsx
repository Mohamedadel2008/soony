import { useCallback, useEffect, useState } from "react";
import { Activity, Copy, Cpu, Download, HardDrive, RefreshCw, Search, ShieldCheck, Trash2, Zap } from "lucide-react";
import { apiFetch, apiJson, copyTextToClipboard, formatArabicNumber } from "../utils/api";
import { isDarkTheme } from "./Sidebar";
import type { LogEntry, SoonySettings, SystemHealth } from "../types";

export type ConnectionState = "connecting" | "connected" | "reconnecting" | "offline";

interface Props {
  settings: SoonySettings | null;
  health: SystemHealth | null;
  logs: LogEntry[];
  onClearLogsLocal: () => void;
  onShowToast?: (msg: string) => void;
  isOnline?: boolean;
  connectionState?: ConnectionState;
}

interface SkillAnalytics {
  total_skills: number;
  total_runs: number;
  top_skills: { id: string; title_ar: string; runs: number }[];
  by_family?: Record<string, number>;
}

function triggerBlobDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => {
    if (typeof URL.revokeObjectURL === "function") {
      URL.revokeObjectURL(url);
    }
  }, 1000);
}

export function LogsHealthView({
  settings,
  health,
  logs,
  onClearLogsLocal,
  onShowToast,
  isOnline,
  connectionState,
}: Props) {
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [skillStats, setSkillStats] = useState<SkillAnalytics | null>(null);
  const [statsError, setStatsError] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [copying, setCopying] = useState(false);
  const [inlineMsg, setInlineMsg] = useState<string>("");

  const isDark = isDarkTheme(settings?.theme);
  const card = "glass-card";

  const notify = useCallback(
    (msg: string) => {
      if (onShowToast) {
        onShowToast(msg);
      } else {
        setInlineMsg(msg);
        setTimeout(() => setInlineMsg(""), 3500);
      }
    },
    [onShowToast]
  );

  const loadAnalytics = useCallback(async () => {
    setStatsError(null);
    try {
      const d = await apiJson<SkillAnalytics>("/skills/analytics");
      if (d && typeof d.total_skills === "number") setSkillStats(d);
    } catch (err) {
      setStatsError(err instanceof Error && err.message ? err.message : "تعذر تحميل تحليلات المهارات");
    }
  }, []);

  useEffect(() => {
    void loadAnalytics();
  }, [loadAnalytics]);

  const levelFiltered = filter === "all" ? logs : logs.filter((l) => l.level === filter);
  const filtered = search.trim()
    ? levelFiltered.filter(
        (l) =>
          l.message.toLowerCase().includes(search.toLowerCase()) ||
          l.category.toLowerCase().includes(search.toLowerCase())
      )
    : levelFiltered;

  const ramPct = health ? Math.min(100, Math.round((health.total_soony_ram_mb / health.ram_budget_mb) * 100)) : 0;
  const errCount = logs.filter((l) => l.level === "error").length;
  const aiCount = logs.filter((l) => l.level === "ai").length;

  type HealthWithGovernor = SystemHealth & {
    job_cap_active?: boolean;
    cpu_cap_pct?: number;
    ram_cap_mb?: number;
    within_ram_budget?: boolean;
    resource_governor?: {
      job_cap_active?: boolean;
      cpu_cap_pct?: number;
      ram_cap_mb?: number;
      within_ram_budget?: boolean;
    };
  };
  const govHealth = health as HealthWithGovernor | null;
  const jobCapActive = Boolean(
    govHealth?.job_cap_active ?? govHealth?.resource_governor?.job_cap_active ?? false
  );
  const withinRamBudget =
    (govHealth?.within_ram_budget ??
      govHealth?.resource_governor?.within_ram_budget ??
      govHealth?.within_budget) !== false;

  const effectiveConn: ConnectionState =
    connectionState ||
    (typeof isOnline === "boolean"
      ? isOnline
        ? "connected"
        : "offline"
      : health
      ? "connected"
      : "offline");

  const connLabel =
    effectiveConn === "connected"
      ? "متصل"
      : effectiveConn === "connecting" || effectiveConn === "reconnecting"
      ? "جاري الاتصال"
      : "غير متصل";
  const connColor =
    effectiveConn === "connected"
      ? "text-emerald-400"
      : effectiveConn === "connecting" || effectiveConn === "reconnecting"
      ? "text-amber-400"
      : "text-rose-400";

  const handleCopyLogs = async () => {
    if (copying) return;
    const source = filtered.length > 0 ? filtered : logs;
    if (source.length === 0) {
      notify("لا توجد سجلات لنسخها حالياً");
      return;
    }
    setCopying(true);
    try {
      const text = source
        .map((l) => `[${l.ts}] [${l.level}] (${l.category}) ${l.message}`)
        .join("\n");
      await copyTextToClipboard(
        text,
        notify,
        `تم نسخ ${formatArabicNumber(source.length)} سجل إلى الحافظة ✓`,
        "تعذر نسخ السجل إلى الحافظة"
      );
    } finally {
      setCopying(false);
    }
  };

  const handleDownloadLogs = async () => {
    if (exporting) return;
    setExporting(true);
    const stamp = new Date().toISOString().slice(0, 10);
    const filename = `soony-logs-${stamp}.log`;
    try {
      const res = await apiFetch("/logs/export");
      if (res.ok) {
        const blob = await res.blob();
        if (blob.size > 0) {
          triggerBlobDownload(blob, filename);
          notify("تم تنزيل ملف السجلات ✓");
          return;
        }
      }
      if (logs.length > 0) {
        const fallbackText = logs
          .map((l) => `[${l.ts}] [${l.level}] (${l.category}) ${l.message}`)
          .join("\n");
        triggerBlobDownload(new Blob([fallbackText], { type: "text/plain;charset=utf-8" }), filename);
        notify("تم تنزيل السجلات من الجلسة الحالية ✓");
        return;
      }
      notify(`تعذر تنزيل السجلات (رمز ${res.status})`);
    } catch (err) {
      if (logs.length > 0) {
        const fallbackText = logs
          .map((l) => `[${l.ts}] [${l.level}] (${l.category}) ${l.message}`)
          .join("\n");
        triggerBlobDownload(new Blob([fallbackText], { type: "text/plain;charset=utf-8" }), filename);
        notify("تم تنزيل السجلات محلياً ✓");
      } else {
        notify(err instanceof Error && err.message ? err.message : "تعذر تنزيل السجلات حالياً");
      }
    } finally {
      setExporting(false);
    }
  };

  const clearAll = async () => {
    if (clearing) return;
    setClearing(true);
    try {
      await apiJson("/logs", { method: "DELETE" });
      onClearLogsLocal();
      setConfirmClear(false);
      notify("تم مسح سجل الأحداث بنجاح ✓");
    } catch (err) {
      notify(err instanceof Error && err.message ? err.message : "تعذر مسح سجل الأحداث");
    } finally {
      setClearing(false);
    }
  };

  return (
    <div className="h-full overflow-y-auto p-5 md:p-6 view-enter" dir="rtl">
      <div className="max-w-5xl mx-auto space-y-5 card-stagger">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="w-10 h-10 rounded-full pill-accent border flex items-center justify-center shrink-0">
              <Activity className="w-5 h-5 text-accent" aria-hidden="true" />
            </span>
            <div>
              <h2 className="text-xl font-black">سجل النشاط وصحة النظام</h2>
              <p className="text-xs opacity-70 mt-0.5">
                مراقبة حية للذاكرة (أقل من 1024 ميجابايت)، المعالج، وسجل المحرك
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void handleCopyLogs()}
              disabled={copying}
              aria-label="نسخ السجل"
              title="نسخ السجل المعروض إلى الحافظة"
              className="px-3.5 py-2 rounded-full text-xs font-bold inline-flex items-center gap-1.5 chip-neutral disabled:opacity-50"
            >
              <Copy className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
              {copying ? "جاري النسخ..." : "نسخ السجل"}
            </button>
            <button
              type="button"
              onClick={() => void handleDownloadLogs()}
              disabled={exporting}
              aria-label="تنزيل السجلات"
              title="تنزيل ملف السجلات الكامل"
              className="px-3.5 py-2 rounded-full text-xs font-bold inline-flex items-center gap-1.5 pill-accent border hover:brightness-110 disabled:opacity-50"
            >
              <Download className="w-3.5 h-3.5" aria-hidden="true" />
              {exporting ? "جاري التنزيل..." : "تنزيل السجلات"}
            </button>
            <button
              type="button"
              onClick={() => setConfirmClear(true)}
              disabled={clearing || logs.length === 0}
              aria-label="مسح السجل"
              title={logs.length === 0 ? "لا توجد سجلات لمسحها حالياً" : "مسح سجل الأحداث بالكامل"}
              className={`px-4 py-2 rounded-full text-xs font-bold inline-flex items-center gap-1.5 border transition-colors disabled:opacity-50 ${
                isDark
                  ? "bg-rose-500/15 border-rose-400/25 text-rose-300 hover:bg-rose-500/25"
                  : "bg-rose-100 border-rose-200 text-rose-800 hover:bg-rose-200"
              }`}
            >
              <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
              مسح السجل
            </button>
          </div>
        </div>

        {inlineMsg && (
          <div role="status" className="px-4 py-2 rounded-xl pill-accent border text-xs font-bold">
            {inlineMsg}
          </div>
        )}

        {confirmClear && (
          <div
            role="alertdialog"
            aria-modal="true"
            aria-label="تأكيد مسح سجل الأحداث"
            className="p-4 rounded-2xl border border-rose-500/35 bg-rose-500/10 flex flex-wrap items-center justify-between gap-3 text-xs"
          >
            <span className="font-bold text-rose-300">
              هل تريد مسح جميع سجلات النشاط الحالية نهائياً؟
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setConfirmClear(false)}
                disabled={clearing}
                className="px-3 py-1.5 rounded-xl chip-neutral font-bold"
              >
                إلغاء
              </button>
              <button
                type="button"
                onClick={() => void clearAll()}
                disabled={clearing}
                className="px-3.5 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white font-bold disabled:opacity-50"
              >
                {clearing ? "جاري المسح..." : "تأكيد المسح"}
              </button>
            </div>
          </div>
        )}

        {/* 2-Column Diagnostics Grid */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* Right Column in RTL (System Health + 4-stat bar + Skill Analytics) */}
          <div className="lg:col-span-5 space-y-4">
            <div className={`p-5 rounded-[22px] border space-y-4 ${card}`}>
              <div className="text-sm font-extrabold flex items-center justify-between">
                <span>صحة النظام</span>
                <span className="px-2.5 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-400/25 text-[11px] font-bold text-emerald-400 inline-flex items-center gap-1">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                  {health?.within_budget !== false ? "ممتاز" : "مرتفع"}
                </span>
              </div>

              {/* Resource Governor Badge */}
              <div
                data-testid="resource-governor-badge"
                className={`p-3 rounded-2xl border text-[11px] space-y-1.5 ${
                  withinRamBudget
                    ? "bg-emerald-500/10 border-emerald-400/25"
                    : "bg-rose-500/10 border-rose-400/30"
                }`}
              >
                <div className="flex items-center justify-between gap-2 font-extrabold">
                  <span className="inline-flex items-center gap-1.5 text-emerald-400">
                    <ShieldCheck className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                    حارس الموارد الذكي
                  </span>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                      jobCapActive
                        ? "bg-emerald-500/20 text-emerald-300 border border-emerald-400/30"
                        : "bg-amber-500/15 text-amber-300 border border-amber-400/25"
                    }`}
                  >
                    {jobCapActive ? "قفل النواة مفعّل" : "مراقبة برمجية"}
                  </span>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[10.5px] opacity-85">
                  <span>≤ 1% CPU خمول · سلس عند الاستخدام · &lt; 1 GB RAM</span>
                  <span>الفعلي: {health ? `${health.total_soony_ram_mb} MB` : "..."}</span>
                </div>
              </div>

              {/* CPU */}
              <div className="space-y-1.5 text-xs">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 font-bold">
                    <Cpu className="w-3.5 h-3.5 text-accent" aria-hidden="true" /> المعالج
                  </span>
                  <span className="font-mono font-extrabold text-sm">
                    {formatArabicNumber(health?.system_cpu_pct ?? 0)}%
                  </span>
                </div>
                <div className="h-2.5 rounded-full bg-current/10 overflow-hidden">
                  <div
                    className="h-full rounded-full transition-all"
                    style={{
                      width: `${Math.min(100, health?.system_cpu_pct ?? 0)}%`,
                      background: "linear-gradient(90deg, #ff5e00 0%, #fbbf24 100%)",
                      boxShadow: "0 0 10px rgba(255,110,0,0.45)",
                    }}
                  />
                </div>
                <div className="text-[10.5px] opacity-65">
                  استهلاك سوني بالخلفية: {formatArabicNumber(health?.backend_cpu_pct ?? 0)}%
                </div>
              </div>

              {/* RAM Working Set */}
              <div className="space-y-1.5 text-xs">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 font-bold">
                    <HardDrive className="w-3.5 h-3.5 text-accent" aria-hidden="true" /> الذاكرة العشوائية
                  </span>
                  <span className="font-mono font-extrabold text-sm">
                    {health ? `${health.total_soony_ram_mb} MB` : "..."}
                  </span>
                </div>
                <div className="h-2.5 rounded-full bg-current/10 overflow-hidden">
                  <div
                    className="h-full rounded-full transition-all"
                    style={{
                      width: `${ramPct}%`,
                      background:
                        health?.within_budget !== false
                          ? "linear-gradient(90deg, #ff5e00 0%, #fbbf24 100%)"
                          : "#e11d48",
                      boxShadow: "0 0 10px rgba(255,110,0,0.45)",
                    }}
                  />
                </div>
                <div className="text-[10.5px] opacity-65 font-mono">
                  النواة: {health?.backend_ram_mb ?? 0} MB · الواجهة: {health?.electron_ram_mb ?? 0} MB · الحد: 1024 MB
                </div>
              </div>

              {/* Disk Free */}
              <div className="flex items-center justify-between text-xs pt-2 border-t border-current/10">
                <span className="opacity-75">مساحة القرص المتاحة</span>
                <span
                  className={
                    health?.disk_budget_ok !== false
                      ? "text-emerald-400 font-extrabold font-mono"
                      : "text-amber-500 font-bold"
                  }
                >
                  {health?.disk_free_gb ?? "..."} GB
                </span>
              </div>

              {/* AI Server */}
              <div className="flex items-center justify-between text-xs">
                <span className="opacity-75 inline-flex items-center gap-1">
                  <Activity className="w-3.5 h-3.5 text-accent" aria-hidden="true" /> زمن استجابة الذكاء
                </span>
                <span className="font-mono font-extrabold text-accent">
                  {health?.last_latency_ms ? `${health.last_latency_ms} مللي ثانية` : "جاهز"}
                </span>
              </div>
            </div>

            {/* Unified 4-metric Summary Bar */}
            <div className={`p-4 rounded-[22px] border grid grid-cols-4 gap-2 text-center text-xs ${card}`}>
              <div>
                <div className="text-xl font-black text-rose-400 font-mono">{errCount}</div>
                <div className="text-[10.5px] opacity-70 mt-0.5">أخطاء</div>
              </div>
              <div>
                <div className="text-xl font-black font-mono">{logs.length}</div>
                <div className="text-[10.5px] opacity-70 mt-0.5">إجمالي الأحداث</div>
              </div>
              <div>
                <div className="text-xl font-black text-accent font-mono">{aiCount}</div>
                <div className="text-[10.5px] opacity-70 mt-0.5">أحداث الذكاء</div>
              </div>
              <div>
                <div className={`text-sm font-extrabold leading-tight ${connColor}`}>{connLabel}</div>
                <div className="text-[10px] opacity-70 mt-0.5">حالة الخدمة</div>
                <div className="text-[9.5px] opacity-55 truncate">{health?.last_provider || "جاهز"}</div>
              </div>
            </div>

            {statsError && !skillStats && (
              <div className={`p-4 rounded-[22px] border flex items-center justify-between gap-2 text-xs ${card}`}>
                <span className="text-rose-400 font-semibold">{statsError}</span>
                <button
                  type="button"
                  onClick={() => void loadAnalytics()}
                  aria-label="إعادة تحميل تحليلات المهارات"
                  className="px-2.5 py-1 rounded-xl chip-neutral font-bold inline-flex items-center gap-1"
                >
                  <RefreshCw className="w-3 h-3" aria-hidden="true" />
                  إعادة المحاولة
                </button>
              </div>
            )}

            {skillStats && (
              <div className={`p-4 rounded-[22px] border space-y-2.5 text-xs ${card}`}>
                <div className="flex items-center justify-between font-extrabold">
                  <span className="inline-flex items-center gap-1.5">
                    <Zap className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                    تحليلات المهارات ({skillStats.total_skills})
                  </span>
                  <span className="px-2.5 py-0.5 rounded-full border pill-accent text-[10.5px] font-mono">
                    {skillStats.total_runs} تشغيل
                  </span>
                </div>
                {skillStats.top_skills.length === 0 ? (
                  <div className="opacity-65 text-[11px]">لم يتم تشغيل مهارات بعد</div>
                ) : (
                  <div className="space-y-1.5">
                    {skillStats.top_skills.slice(0, 5).map((sk) => (
                      <div key={sk.id} className="flex items-center justify-between text-[11.5px]">
                        <span className="truncate font-semibold">{sk.title_ar}</span>
                        <span className="font-mono font-bold text-accent">×{sk.runs}</span>
                      </div>
                    ))}
                    {skillStats.by_family && (
                      <div className="pt-2 border-t border-current/10 flex flex-wrap gap-1">
                        {Object.entries(skillStats.by_family)
                          .filter(([, cnt]) => cnt > 0)
                          .sort((a, b) => b[1] - a[1])
                          .slice(0, 4)
                          .map(([fam, cnt]) => (
                            <span
                              key={fam}
                              className="px-2 py-0.5 rounded-full border pill-accent text-[10px] font-mono font-bold"
                            >
                              {fam}: {cnt}
                            </span>
                          ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Left Column in RTL: Search & Event Stream Cards */}
          <div className={`lg:col-span-7 p-5 rounded-[22px] border space-y-3.5 flex flex-col ${card}`}>
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex flex-wrap gap-1.5">
                {[
                  { id: "all", label: "الكل" },
                  { id: "ai", label: "الذكاء" },
                  { id: "system", label: "النظام" },
                  { id: "warn", label: "تحذيرات" },
                  { id: "error", label: "أخطاء" },
                ].map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => setFilter(f.id)}
                    aria-pressed={filter === f.id}
                    className={`px-3.5 py-1.5 rounded-full font-bold transition-colors ${
                      filter === f.id ? "btn-accent" : "chip-neutral opacity-80 hover:opacity-100"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>

              <div
                className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-full border ${
                  isDark ? "bg-[#16100c]/80 border-white/10" : "bg-white/90 border-white"
                }`}
              >
                <Search className="w-3.5 h-3.5 opacity-60" aria-hidden="true" />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  aria-label="ابحث في السجل"
                  placeholder="ابحث في السجل..."
                  className="bg-transparent focus:outline-none w-36 text-xs"
                />
              </div>
            </div>

            <div className="space-y-2.5 max-h-[460px] overflow-y-auto text-xs font-mono">
              {filtered.length === 0 ? (
                <div className="py-10 text-center opacity-60 font-sans">لا توجد أحداث مسجلة</div>
              ) : (
                filtered.map((l, i) => {
                  const dotCls =
                    l.level === "error"
                      ? "bg-rose-400"
                      : l.level === "warn"
                      ? "bg-amber-400"
                      : l.level === "ai"
                      ? "bg-[#ff7a18]"
                      : "bg-amber-400";
                  return (
                    <div
                      key={`${l.id}-${i}`}
                      className="flex items-center justify-between gap-3 px-4 py-3 rounded-[18px] border border-current/10 glass-subtle"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <span className={`w-2 h-2 rounded-full shrink-0 ${dotCls}`} aria-hidden="true" />
                        <span className="font-sans leading-relaxed truncate">{l.message}</span>
                      </div>
                      <span className="shrink-0 opacity-60 text-[10.5px]">
                        [{l.level}] {l.category} · {l.ts}
                      </span>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export default LogsHealthView;
