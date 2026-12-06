import { useEffect, useState } from "react";
import { Activity, Cpu, HardDrive, Search, Trash2, Zap } from "lucide-react";
import { API_BASE } from "../store/useSoonyStore";
import { isDarkTheme } from "./Sidebar";
import type { LogEntry, SoonySettings, SystemHealth } from "../types";

interface Props {
  settings: SoonySettings | null;
  health: SystemHealth | null;
  logs: LogEntry[];
  onClearLogsLocal: () => void;
}

export function LogsHealthView({ settings, health, logs, onClearLogsLocal }: Props) {
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [skillStats, setSkillStats] = useState<{
    total_skills: number;
    total_runs: number;
    top_skills: { id: string; title_ar: string; runs: number }[];
    by_family?: Record<string, number>;
  } | null>(null);
  const isDark = isDarkTheme(settings?.theme);
  const card = "glass-card";

  useEffect(() => {
    fetch(`${API_BASE}/skills/analytics`)
      .then((r) => (r && r.ok ? r.json() : null))
      .then((d) => {
        if (d && typeof d.total_skills === "number") setSkillStats(d);
      })
      .catch(() => {});
  }, []);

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

  const clearAll = async () => {
    await fetch(`${API_BASE}/logs`, { method: "DELETE" });
    onClearLogsLocal();
  };

  return (
    <div className="h-full overflow-y-auto p-5 md:p-6 view-enter" dir="rtl">
      <div className="max-w-5xl mx-auto space-y-5 card-stagger">
        {/* Header matching PDF Page 21 */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="w-10 h-10 rounded-full pill-accent border flex items-center justify-center shrink-0">
              <Activity className="w-5 h-5 text-accent" aria-hidden="true" />
            </span>
            <div>
              <h2 className="text-xl font-black">سجل النشاط وصحة النظام</h2>
              <p className="text-xs opacity-70 mt-0.5">مراقبة حية للذاكرة (أقل من 1024 MB)، المعالج، وسجل المحرك</p>
            </div>
          </div>
          <button
            onClick={clearAll}
            className={`px-4 py-2 rounded-full text-xs font-bold inline-flex items-center gap-1.5 border transition-colors ${
              isDark
                ? "bg-rose-500/15 border-rose-400/25 text-rose-300 hover:bg-rose-500/25"
                : "bg-rose-100 border-rose-200 text-rose-800 hover:bg-rose-200"
            }`}
          >
            <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
            مسح السجل
          </button>
        </div>

        {/* 2-Column Diagnostics Grid matching PDF Page 21 (Right Health + Left Event Logs) */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* Right Column in RTL (System Health + 4-stat bar + Skill Analytics) */}
          <div className="lg:col-span-5 space-y-4">
            <div className={`p-5 rounded-[22px] border space-y-4 ${card}`}>
              <div className="text-sm font-extrabold flex items-center justify-between">
                <span>صحة النظام (System Health)</span>
                <span className="px-2.5 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-400/25 text-[11px] font-bold text-emerald-400 inline-flex items-center gap-1">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                  {health?.within_budget !== false ? "ممتاز" : "مرتفع"}
                </span>
              </div>

              {/* CPU */}
              <div className="space-y-1.5 text-xs">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 font-bold">
                    <Cpu className="w-3.5 h-3.5 text-accent" aria-hidden="true" /> المعالج (i7-6700HQ)
                  </span>
                  <span className="font-mono font-extrabold text-sm">{health?.system_cpu_pct ?? 0}%</span>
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
                <div className="text-[10.5px] opacity-65">سوني بالخلفية: {health?.backend_cpu_pct ?? 0}%</div>
              </div>

              {/* RAM Working Set */}
              <div className="space-y-1.5 text-xs">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 font-bold">
                    <HardDrive className="w-3.5 h-3.5 text-accent" aria-hidden="true" /> الذاكرة (RAM)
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
                  Python: {health?.backend_ram_mb ?? 0} MB · Electron: {health?.electron_ram_mb ?? 0} MB · الحد: 1024 MB
                </div>
              </div>

              {/* Disk Free */}
              <div className="flex items-center justify-between text-xs pt-2 border-t border-current/10">
                <span className="opacity-75">مساحة القرص المتاحة</span>
                <span className={health?.disk_budget_ok !== false ? "text-emerald-400 font-extrabold font-mono" : "text-amber-500 font-bold"}>
                  {health?.disk_free_gb ?? "..."} GB
                </span>
              </div>

              {/* AI Server */}
              <div className="flex items-center justify-between text-xs">
                <span className="opacity-75 inline-flex items-center gap-1">
                  <Activity className="w-3.5 h-3.5 text-accent" aria-hidden="true" /> زمن استجابة AI
                </span>
                <span className="font-mono font-extrabold text-accent">
                  {health?.last_latency_ms ? `${health.last_latency_ms} ms` : "جاهز"}
                </span>
              </div>
            </div>

            {/* Unified 4-metric Summary Bar matching PDF Page 21 */}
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
                <div className="text-[10.5px] opacity-70 mt-0.5">أحداث الذكاء AI</div>
              </div>
              <div>
                <div className="text-sm font-extrabold text-emerald-400 leading-tight">Online</div>
                <div className="text-[10px] text-emerald-400/80">متصل</div>
                <div className="text-[9.5px] opacity-55 truncate">{health?.last_provider || "ready"}</div>
              </div>
            </div>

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
                  { id: "ai", label: "الذكاء AI" },
                  { id: "system", label: "النظام" },
                  { id: "warn", label: "تحذيرات" },
                  { id: "error", label: "أخطاء" },
                ].map((f) => (
                  <button
                    key={f.id}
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

              <div className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-full border ${isDark ? "bg-[#16100c]/80 border-white/10" : "bg-white/90 border-white"}`}>
                <Search className="w-3.5 h-3.5 opacity-60" aria-hidden="true" />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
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
