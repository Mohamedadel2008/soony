import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle,
  Code2,
  Copy,
  FileText,
  Globe,
  HardDrive,
  Layers,
  Link2,
  Mic2,
  Monitor,
  Network,
  Play,
  Plus,
  Search,
  Trash2,
  Wifi,
  Wrench,
  X,
  Zap,
} from "lucide-react";
import { API_BASE } from "../store/useSoonyStore";
import { isDarkTheme } from "./Sidebar";
import type { SoonySettings, SoonySkill, SoonyWorkflow } from "../types";

interface Props {
  settings: SoonySettings | null;
  onShowToast: (msg: string) => void;
}

const FAMILY_META: Record<string, { label: string; icon: any; color: string }> = {
  system: { label: "النظام", icon: Monitor, color: "text-accent" },
  network: { label: "الشبكة", icon: Wifi, color: "text-accent" },
  media_io: { label: "الصوت والميديا والحافظة", icon: Mic2, color: "text-accent" },
  creative: { label: "الإبداع والصور والفيديو", icon: Layers, color: "text-accent" },
  window: { label: "النوافذ", icon: HardDrive, color: "text-accent" },
  files: { label: "الملفات والتنزيلات", icon: FileText, color: "text-accent" },
  document: { label: "المستندات والتنسيق", icon: FileText, color: "text-accent" },
  project: { label: "المشاريع والعمليات", icon: Code2, color: "text-accent" },
  code: { label: "البرمجة وتعديل الأكواد", icon: Code2, color: "text-accent" },
  agent: { label: "الوكيل والبحث والتعلم الذاتي", icon: Zap, color: "text-accent" },
  apps: { label: "تطبيقات الجهاز المثبتة", icon: Monitor, color: "text-accent" },
  db: { label: "قاعدة البيانات والبحث", icon: HardDrive, color: "text-accent" },
  tools: { label: "أدوات ذكية ومطورين", icon: Wrench, color: "text-accent" },
  web: { label: "الويب والبحث العميق", icon: Globe, color: "text-accent" },
  accounts: { label: "الحسابات المربوطة", icon: Link2, color: "text-accent" },
};

function familyKey(family: string) {
  return family.split(".")[0];
}

export function SkillsView({ settings, onShowToast }: Props) {
  const isDark = isDarkTheme(settings?.theme);
  const [subMode, setSubMode] = useState<"skills" | "workflows">("skills");
  const [skills, setSkills] = useState<SoonySkill[]>([]);
  const [allCatalogSkills, setAllCatalogSkills] = useState<SoonySkill[]>([]);
  const [workflows, setWorkflows] = useState<SoonyWorkflow[]>([]);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState("");
  const [familyFilter, setFamilyFilter] = useState<string>("all");
  const [runModal, setRunModal] = useState<{ skill: SoonySkill; input: string } | null>(null);
  const [running, setRunning] = useState(false);
  const [runResult, setRunResult] = useState<string | null>(null);

  // Workflows composer & execution state
  const [wfName, setWfName] = useState("");
  const [wfDesc, setWfDesc] = useState("");
  const [wfSteps, setWfSteps] = useState<{ skill_id: string; input?: string }[]>([
    { skill_id: "system.specs" },
    { skill_id: "network.internet_check" },
  ]);
  const [selectedSkillAdd, setSelectedSkillAdd] = useState("system.battery");
  const [stepArgInput, setStepArgInput] = useState("");
  const [wfOutput, setWfOutput] = useState<{
    name: string;
    results: { skill_id: string; title_ar: string; ok: boolean; text: string }[];
  } | null>(null);
  const [wfRunningId, setWfRunningId] = useState<string | null>(null);

  const inputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await fetch(`${API_BASE}/skills?family=${encodeURIComponent(familyFilter)}&q=${encodeURIComponent(q)}`);
      if (r && r.ok) {
        const d = await r.json();
        const loaded: SoonySkill[] = d.skills ?? [];
        setSkills(loaded);
        if (familyFilter === "all" && !q.trim()) {
          setAllCatalogSkills(loaded);
        }
      }
    } catch {
      // ignore offline
    }
    setLoading(false);
  }, [q, familyFilter]);

  const loadWorkflows = useCallback(async () => {
    try {
      const r = await fetch(`${API_BASE}/workflows`);
      if (r && r.ok) {
        const list = await r.json();
        if (Array.isArray(list)) setWorkflows(list);
      }
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    const t = setTimeout(load, 120);
    return () => clearTimeout(t);
  }, [load]);

  useEffect(() => {
    loadWorkflows();
  }, [loadWorkflows]);

  useEffect(() => {
    if (runModal && inputRef.current) inputRef.current.focus();
  }, [runModal]);

  const catalogSource = allCatalogSkills.length > 0 ? allCatalogSkills : skills;
  const familyCounts: Record<string, number> = {};
  for (const s of catalogSource) {
    const fk = familyKey(s.family);
    familyCounts[fk] = (familyCounts[fk] || 0) + 1;
  }
  const allFamilyKeys = Array.from(
    new Set([...Object.keys(familyCounts), ...Object.keys(FAMILY_META).filter((k) => familyCounts[k] > 0)])
  ).sort((a, b) => (familyCounts[b] || 0) - (familyCounts[a] || 0));

  const grouped: Record<string, SoonySkill[]> = {};
  for (const s of skills) {
    const fk = familyKey(s.family);
    if (!grouped[fk]) grouped[fk] = [];
    grouped[fk].push(s);
  }
  const visibleSkills =
    familyFilter === "all" || q.trim()
      ? skills
      : skills.filter((s) => familyKey(s.family) === familyFilter);
  const activeCategoryLabel =
    familyFilter === "all" ? "كل المهارات" : FAMILY_META[familyFilter]?.label || familyFilter;

  async function runSkill(targetSkill?: SoonySkill, customInput?: string) {
    const activeSkill = targetSkill || runModal?.skill;
    const argInput = customInput !== undefined ? customInput : runModal?.input || "";
    if (!activeSkill) return;
    setRunning(true);
    setRunResult(null);
    try {
      const r = await fetch(`${API_BASE}/skills/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ skill_id: activeSkill.id, args: { input: argInput } }),
      });
      const d = await r.json();
      if (r.ok && d.ok !== false) {
        const result = d.text || (typeof d.result === "string" ? d.result : JSON.stringify(d, null, 2));
        setRunResult(result);
        onShowToast(`${activeSkill.title_ar}: تمت بنجاح`);
        load();
      } else {
        const errTxt = d.text || d.detail || d.error || "فشلت المهارة";
        setRunResult(`❌ ${errTxt}`);
      }
    } catch {
      setRunResult("❌ خطأ في الاتصال بالخادم");
    }
    setRunning(false);
  }

  async function runSavedWorkflow(wf: SoonyWorkflow) {
    setWfRunningId(wf.id);
    setWfOutput(null);
    try {
      const r = await fetch(`${API_BASE}/workflows/${wf.id}/run`, { method: "POST" });
      if (r.ok) {
        const d = await r.json();
        setWfOutput({ name: wf.name, results: d.results || [] });
        onShowToast(`تم تشغيل سلسلة «${wf.name}»`);
        loadWorkflows();
        load();
      }
    } catch {
      onShowToast("تعذر تشغيل السلسلة حالياً");
    } finally {
      setWfRunningId(null);
    }
  }

  async function createWorkflow(e: React.FormEvent) {
    e.preventDefault();
    if (!wfName.trim() || wfSteps.length === 0) return;
    const res = await fetch(`${API_BASE}/workflows`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: wfName.trim(),
        description: wfDesc.trim() || `${wfSteps.length} خطوات متتالية`,
        steps: wfSteps.map((st) => ({
          skill_id: st.skill_id,
          args: st.input?.trim() ? { input: st.input.trim() } : {},
        })),
      }),
    });
    if (res.ok) {
      setWfName("");
      setWfDesc("");
      onShowToast("تم حفظ سلسلة الأتمتة بنجاح ✓");
      loadWorkflows();
    }
  }

  const bg = isDark ? "bg-slate-950/55 border-white/10" : "bg-white/80 border-white/60";
  const cardBg = isDark
    ? "bg-white/5 border-white/10 hover:bg-white/10"
    : "bg-white/90 border-white hover:bg-white shadow-sm hover:shadow-md";
  const textPrimary = isDark ? "text-white" : "text-slate-900";
  const textSub = isDark ? "text-slate-400" : "text-slate-500";
  const inputCls = isDark
    ? "bg-slate-900/60 border-white/15 text-white placeholder:text-slate-500 focus:border-sky-400/60"
    : "bg-white/90 border-white text-slate-900 placeholder:text-slate-400 focus:border-sky-400 shadow-sm";

  return (
    <div className="flex flex-col h-full overflow-hidden view-enter" dir="rtl">
      {/* Header (PDF Page 15 exact layout with dynamic live total across all categories) */}
      <div className="shrink-0 px-6 pt-3 pb-3 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="w-10 h-10 rounded-full pill-accent border flex items-center justify-center shrink-0">
              <Zap className="w-5 h-5 text-accent" aria-hidden="true" />
            </span>
            <div>
              <h2 className={`text-2xl font-black leading-tight ${textPrimary}`}>مهارات سوني الفورية</h2>
              <p className={`text-xs ${textSub}`}>{catalogSource.length || skills.length} أداة وأتمتة</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div
              className={`inline-flex rounded-full p-1 border text-xs ${
                isDark ? "bg-[#120d0a]/85 border-white/10" : "bg-slate-100 border-slate-200"
              }`}
            >
              <button
                type="button"
                onClick={() => setSubMode("skills")}
                className={`px-4 py-1.5 rounded-full font-bold transition-colors ${
                  subMode === "skills" ? "btn-accent shadow-sm" : textSub
                }`}
              >
                المهارات ({catalogSource.length || skills.length})
              </button>
              <button
                type="button"
                onClick={() => setSubMode("workflows")}
                className={`px-4 py-1.5 rounded-full font-bold inline-flex items-center gap-1.5 transition-colors ${
                  subMode === "workflows" ? "btn-accent shadow-sm" : textSub
                }`}
              >
                <Layers className="w-3.5 h-3.5" aria-hidden="true" />
                سلاسل الأتمتة ({workflows.length})
              </button>
            </div>

            {subMode === "skills" && (
              <div className="relative w-64 max-w-full">
                <Search className={`absolute right-3.5 top-1/2 -translate-y-1/2 w-4 h-4 ${textSub}`} aria-hidden="true" />
                <input
                  type="search"
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder="ابحث عن مهارة..."
                  aria-label="البحث في المهارات"
                  className={`w-full h-9 pr-9 pl-4 rounded-full border text-xs outline-none transition-colors ${inputCls}`}
                />
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Main Content */}
      {subMode === "workflows" ? (
        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {/* Workflow Composer */}
          <form onSubmit={createWorkflow} className={`rounded-2xl border p-4 space-y-3 text-xs ${bg}`}>
            <div className="font-bold text-sm flex items-center gap-2">
              <Plus className="w-4 h-4 text-accent" aria-hidden="true" />
              تأليف سلسلة مهارات جديدة (تقدر تشغلها بالصوت: «سوني شغّلي سلسلة ...»)
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
              <input
                value={wfName}
                onChange={(e) => setWfName(e.target.value)}
                placeholder="اسم السلسلة (مثلاً: روتين بداية اليوم)"
                className={`h-9 px-3 rounded-xl border outline-none ${inputCls}`}
              />
              <input
                value={wfDesc}
                onChange={(e) => setWfDesc(e.target.value)}
                placeholder="وصف مختصر (اختياري)"
                className={`h-9 px-3 rounded-xl border outline-none ${inputCls}`}
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                value={selectedSkillAdd}
                onChange={(e) => {
                  setSelectedSkillAdd(e.target.value);
                  setStepArgInput("");
                }}
                aria-label="اختيار مهارة لإضافتها للسلسلة"
                className={`h-9 px-3 rounded-xl border outline-none flex-1 min-w-[200px] ${inputCls}`}
              >
                {skills.map((sk) => (
                  <option key={sk.id} value={sk.id}>
                    {sk.title_ar} ({sk.id})
                  </option>
                ))}
              </select>
              <input
                value={stepArgInput}
                onChange={(e) => setStepArgInput(e.target.value)}
                placeholder={skills.find((s) => s.id === selectedSkillAdd)?.args_hint || "معامل الخطوة (اختياري)"}
                aria-label="معامل الخطوة"
                className={`h-9 px-3 rounded-xl border outline-none w-48 max-w-full ${inputCls}`}
              />
              <button
                type="button"
                onClick={() => {
                  setWfSteps((prev) => [
                    ...prev,
                    { skill_id: selectedSkillAdd, input: stepArgInput.trim() || undefined },
                  ]);
                  setStepArgInput("");
                }}
                className="h-9 px-3 rounded-xl border pill-accent font-bold inline-flex items-center gap-1"
              >
                <Plus className="w-3.5 h-3.5" aria-hidden="true" />
                أضف خطوة
              </button>
              <button
                type="submit"
                className="h-9 px-4 rounded-xl btn-accent font-bold"
              >
                حفظ السلسلة
              </button>
            </div>

            {wfSteps.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {wfSteps.map((st, idx) => (
                  <span
                    key={`${st.skill_id}-${idx}`}
                    className={`px-2.5 py-1 rounded-full border text-[11px] font-mono inline-flex items-center gap-1.5 ${
                      isDark ? "bg-white/5 border-white/15" : "bg-white border-slate-200"
                    }`}
                  >
                    <span>
                      {idx + 1}. {st.skill_id}
                      {st.input ? ` (${st.input})` : ""}
                    </span>
                    <button
                      type="button"
                      onClick={() => setWfSteps((prev) => prev.filter((_, i) => i !== idx))}
                      aria-label={`إزالة الخطوة ${st.skill_id}`}
                      className="hover:text-rose-500"
                    >
                      ×
                    </button>
                  </span>
                ))}
              </div>
            )}
          </form>

          {/* Saved Workflows List */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {workflows.map((wf) => (
              <div key={wf.id} className={`rounded-2xl border p-4 space-y-2.5 ${cardBg}`}>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className={`font-extrabold text-sm ${textPrimary}`}>{wf.name}</div>
                    <div className={`text-xs mt-0.5 ${textSub}`}>{wf.description}</div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {wf.run_count > 0 && (
                      <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-500 font-bold">
                        {wf.run_count}×
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => runSavedWorkflow(wf)}
                      disabled={wfRunningId === wf.id}
                      aria-label={`تشغيل سلسلة ${wf.name}`}
                      className="px-3 py-1.5 rounded-xl btn-accent text-xs font-bold inline-flex items-center gap-1 disabled:opacity-50"
                    >
                      <Play className="w-3 h-3" aria-hidden="true" />
                      {wfRunningId === wf.id ? "جاري..." : "تشغيل"}
                    </button>
                    <button
                      type="button"
                      onClick={async () => {
                        await fetch(`${API_BASE}/workflows/${wf.id}`, { method: "DELETE" });
                        loadWorkflows();
                      }}
                      aria-label={`حذف سلسلة ${wf.name}`}
                      className="p-1.5 rounded-xl hover:bg-rose-500/20 text-rose-500"
                    >
                      <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                    </button>
                  </div>
                </div>
                <div className="flex flex-wrap gap-1">
                  {wf.steps.map((st, idx) => (
                    <span
                      key={idx}
                      className={`text-[10px] px-2 py-0.5 rounded-lg border font-mono ${
                        isDark ? "bg-white/5 border-white/10 text-slate-300" : "bg-slate-100 border-slate-200 text-slate-700"
                      }`}
                    >
                      {idx + 1}. {st.skill_id}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>

          {wfOutput && (
            <div className={`rounded-2xl border p-4 space-y-2.5 text-xs ${bg}`}>
              <div className="flex items-center justify-between font-bold text-sm">
                <span>نتائج تشغيل: {wfOutput.name}</span>
                <button
                  type="button"
                  onClick={() => setWfOutput(null)}
                  className="p-1 rounded hover:bg-current/10"
                  aria-label="إغلاق نتائج السلسلة"
                >
                  <X className="w-4 h-4" aria-hidden="true" />
                </button>
              </div>
              <div className="space-y-2">
                {wfOutput.results.map((r, i) => (
                  <div
                    key={i}
                    className={`rounded-xl border p-2.5 ${
                      r.ok
                        ? isDark
                          ? "bg-white/5 border-white/10"
                          : "bg-white border-slate-200"
                        : "bg-rose-500/10 border-rose-400/30 text-rose-400"
                    }`}
                  >
                    <div className="font-bold mb-1">
                      {r.ok ? "✅" : "❌"} {r.title_ar} ({r.skill_id})
                    </div>
                    <div className="font-mono whitespace-pre-wrap opacity-90">{r.text}</div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : (
        /* PDF Page 15 Two-Column Layout: Right Vertical Category Rail + Left Skill Cards Grid */
        <div className="flex-1 overflow-hidden px-6 pb-4 flex flex-col md:flex-row gap-4">
          {/* Right Category Rail (Shows ALL real categories and exact live counts) */}
          <aside className="md:w-72 shrink-0 rounded-[24px] glass-card p-3 overflow-y-auto">
            <div className="flex md:flex-col gap-1.5 overflow-x-auto md:overflow-x-visible">
              <button
                type="button"
                onClick={() => setFamilyFilter("all")}
                className={`shrink-0 md:w-full px-3.5 py-2.5 rounded-2xl flex items-center justify-between gap-2 text-xs transition-all border ${
                  familyFilter === "all"
                    ? "btn-accent border-transparent shadow-md font-extrabold"
                    : "border-transparent hover:bg-white/5 font-bold opacity-85 hover:opacity-100"
                }`}
              >
                <span className="inline-flex items-center gap-2">
                  <Zap className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <span>كل المهارات</span>
                </span>
                <span className="text-[11px] font-mono opacity-85">
                  {catalogSource.length || skills.length} مهارة
                </span>
              </button>

              {allFamilyKeys.map((fk) => {
                const meta = FAMILY_META[fk] ?? { label: fk, icon: Zap, color: "text-accent" };
                const FamilyIcon = meta.icon;
                const active = familyFilter === fk;
                const count = familyCounts[fk] || 0;
                return (
                  <button
                    key={fk}
                    type="button"
                    onClick={() => setFamilyFilter(fk)}
                    className={`shrink-0 md:w-full px-3.5 py-2.5 rounded-2xl flex items-center justify-between gap-2 text-xs transition-all border ${
                      active
                        ? "btn-accent border-transparent shadow-md font-extrabold"
                        : "border-transparent hover:bg-white/5 font-bold opacity-85 hover:opacity-100"
                    }`}
                  >
                    <span className="inline-flex items-center gap-2 truncate">
                      <FamilyIcon className="w-4 h-4 shrink-0" aria-hidden="true" />
                      <span className="truncate">{meta.label}</span>
                    </span>
                    <span className="text-[11px] font-mono opacity-85 shrink-0">{count} مهارة</span>
                  </button>
                );
              })}
            </div>
          </aside>

          {/* Left Main Skills Grid */}
          <div className="flex-1 overflow-y-auto pl-1 space-y-3">
            <div className="flex items-center justify-between px-1">
              <div className={`text-sm font-black ${textPrimary}`}>
                {activeCategoryLabel} · {visibleSkills.length} مهارة
              </div>
              {q && (
                <button
                  type="button"
                  onClick={() => setQ("")}
                  className="text-xs font-bold text-accent hover:underline"
                >
                  مسح البحث
                </button>
              )}
            </div>

            {loading && (
              <div className={`text-center text-sm ${textSub} py-12`}>
                <Network className="w-6 h-6 mx-auto mb-2 animate-spin opacity-50" aria-hidden="true" />
                جاري التحميل...
              </div>
            )}

            {!loading && visibleSkills.length === 0 && (
              <div className={`text-center text-sm ${textSub} py-12`}>
                <Zap className="w-6 h-6 mx-auto mb-2 opacity-30" aria-hidden="true" />
                مفيش مهارات بالبحث ده
              </div>
            )}

            {!loading && visibleSkills.length > 0 && (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                {visibleSkills.map((skill) => {
                  const meta = FAMILY_META[familyKey(skill.family)] ?? {
                    label: skill.family,
                    icon: Zap,
                    color: "text-accent",
                  };
                  const SkillIcon = meta.icon;
                  return (
                    <div
                      key={skill.id}
                      className="rounded-[20px] glass-card p-4 flex flex-col justify-between gap-2.5 transition-all hover:border-accent"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="w-8 h-8 rounded-xl pill-accent border flex items-center justify-center shrink-0">
                            <SkillIcon className="w-4 h-4 text-accent" aria-hidden="true" />
                          </span>
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <span className={`text-sm font-extrabold truncate ${textPrimary}`}>
                                {skill.title_ar}
                              </span>
                              {skill.dangerous && (
                                <span title="مهارة خطرة — ستحتاج تأكيد" aria-label="خطرة" className="inline-flex">
                                  <AlertTriangle className="w-3.5 h-3.5 text-rose-400 shrink-0" aria-hidden="true" />
                                </span>
                              )}
                              {skill.runs > 0 && (
                                <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-emerald-500/20 text-emerald-400 font-bold shrink-0">
                                  {skill.runs}×
                                </span>
                              )}
                            </div>
                          </div>
                        </div>

                        <button
                          onClick={() => {
                            setRunResult(null);
                            setRunModal({ skill, input: "" });
                          }}
                          aria-label={`تشغيل ${skill.title_ar}`}
                          title="تشغيل المهارة"
                          className="shrink-0 w-8 h-8 rounded-full btn-accent flex items-center justify-center transition-all shadow"
                        >
                          <Play className="w-3.5 h-3.5" aria-hidden="true" />
                        </button>
                      </div>

                      <p className={`text-[11px] leading-relaxed line-clamp-2 ${textSub}`}>
                        {skill.description_ar}
                      </p>

                      {skill.examples.length > 0 && (
                        <div className="flex flex-wrap gap-1 pt-0.5">
                          {skill.examples.slice(0, 2).map((ex, i) => (
                            <button
                              key={i}
                              type="button"
                              onClick={() => {
                                setRunResult(null);
                                setRunModal({ skill, input: skill.args_hint ? ex : "" });
                              }}
                              className="text-[10px] px-2.5 py-0.5 rounded-full chip-neutral font-mono hover:border-accent"
                            >
                              {ex}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Run modal */}
      {runModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`تشغيل ${runModal.skill.title_ar}`}
          className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setRunModal(null);
              setRunResult(null);
            }
          }}
        >
          <div
            className="w-full max-w-md rounded-[22px] surface-modal border-accent p-5 space-y-3 view-enter"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Zap className="w-4 h-4 text-amber-400" aria-hidden="true" />
                <span className="font-bold text-sm">{runModal.skill.title_ar}</span>
                {runModal.skill.dangerous && (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-rose-500/20 text-rose-400 font-bold border border-rose-400/30">
                    خطرة
                  </span>
                )}
              </div>
              <button
                onClick={() => {
                  setRunModal(null);
                  setRunResult(null);
                }}
                aria-label="إغلاق"
                className={`w-7 h-7 rounded-lg flex items-center justify-center transition-colors ${
                  isDark ? "hover:bg-white/10 text-slate-400" : "hover:bg-slate-100 text-slate-500"
                }`}
              >
                <X className="w-4 h-4" aria-hidden="true" />
              </button>
            </div>

            <p className={`text-xs leading-relaxed ${isDark ? "text-slate-400" : "text-slate-500"}`}>
              {runModal.skill.description_ar}
            </p>

            {runModal.skill.args_hint && (
              <input
                ref={inputRef}
                type="text"
                value={runModal.input}
                onChange={(e) => setRunModal({ ...runModal, input: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === "Enter") runSkill();
                }}
                placeholder={runModal.skill.args_hint}
                className={`w-full h-9 px-3 rounded-xl border text-sm outline-none transition-colors ${inputCls}`}
              />
            )}

            {runResult && (
              <div className="space-y-1.5">
                <div
                  className={`rounded-xl p-3 text-xs font-mono leading-relaxed max-h-44 overflow-y-auto whitespace-pre-wrap ${
                    runResult.startsWith("❌")
                      ? "bg-rose-500/10 border border-rose-400/30 text-rose-400"
                      : isDark
                      ? "bg-white/5 border border-white/10 text-slate-200"
                      : "bg-slate-50 border border-slate-200 text-slate-700"
                  }`}
                >
                  {runResult}
                </div>
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => {
                      navigator.clipboard?.writeText(runResult);
                      onShowToast("تم نسخ النتيجة للحافظة");
                    }}
                    className="text-[11px] px-2.5 py-1 rounded-lg bg-current/10 hover:bg-current/15 inline-flex items-center gap-1"
                  >
                    <Copy className="w-3 h-3" aria-hidden="true" />
                    نسخ
                  </button>
                </div>
              </div>
            )}

            <div className="flex gap-2 justify-end text-xs font-bold">
              <button
                onClick={() => {
                  setRunModal(null);
                  setRunResult(null);
                }}
                className={`px-3 py-2 rounded-xl transition-colors ${
                  isDark ? "bg-white/10 hover:bg-white/20" : "bg-slate-100 hover:bg-slate-200"
                }`}
              >
                إغلاق
              </button>
              <button
                onClick={() => runSkill()}
                disabled={running}
                className="px-4 py-2 rounded-xl btn-accent inline-flex items-center gap-1.5 disabled:opacity-50"
              >
                {running ? (
                  <Network className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <CheckCircle className="w-3.5 h-3.5" aria-hidden="true" />
                )}
                {running ? "جاري التنفيذ..." : "تشغيل"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
