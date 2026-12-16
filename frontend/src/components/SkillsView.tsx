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
  RefreshCw,
  Search,
  Trash2,
  Wifi,
  Wrench,
  X,
  Zap,
} from "lucide-react";
import { apiFetch, apiJson, copyTextToClipboard, formatArabicNumber } from "../utils/api";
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

function getErr(err: unknown, fallback: string): string {
  return err instanceof Error && err.message.trim() ? err.message.trim() : fallback;
}

export function SkillsView({ settings, onShowToast }: Props) {
  const isDark = isDarkTheme(settings?.theme);
  const [subMode, setSubMode] = useState<"skills" | "workflows">("skills");
  const [skills, setSkills] = useState<SoonySkill[]>([]);
  const [allCatalogSkills, setAllCatalogSkills] = useState<SoonySkill[]>([]);
  const [workflows, setWorkflows] = useState<SoonyWorkflow[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [workflowsLoading, setWorkflowsLoading] = useState(true);
  const [workflowsError, setWorkflowsError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [familyFilter, setFamilyFilter] = useState<string>("all");
  const [runModal, setRunModal] = useState<{ skill: SoonySkill; input: string } | null>(null);
  const [confirmDangerous, setConfirmDangerous] = useState<{ skill: SoonySkill; input: string } | null>(null);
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
  const [creatingWf, setCreatingWf] = useState(false);
  const [confirmDeleteWf, setConfirmDeleteWf] = useState<SoonyWorkflow | null>(null);
  const [deletingWfId, setDeletingWfId] = useState<string | null>(null);

  const inputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const d = await apiJson<{ skills?: SoonySkill[] }>(
        `/skills?family=${encodeURIComponent(familyFilter)}&q=${encodeURIComponent(q)}`
      );
      const loaded: SoonySkill[] = d.skills ?? [];
      setSkills(loaded);
      if (familyFilter === "all" && !q.trim()) {
        setAllCatalogSkills(loaded);
      }
    } catch (err) {
      setLoadError(getErr(err, "تعذر تحميل كتالوج المهارات حالياً"));
    } finally {
      setLoading(false);
    }
  }, [q, familyFilter]);

  const loadWorkflows = useCallback(async () => {
    setWorkflowsLoading(true);
    setWorkflowsError(null);
    try {
      const list = await apiJson<SoonyWorkflow[]>("/workflows");
      if (Array.isArray(list)) setWorkflows(list);
    } catch (err) {
      setWorkflowsError(getErr(err, "تعذر تحميل سلاسل الأتمتة حالياً"));
    } finally {
      setWorkflowsLoading(false);
    }
  }, []);

  useEffect(() => {
    const t = setTimeout(() => {
      void load();
    }, 120);
    return () => clearTimeout(t);
  }, [load]);

  useEffect(() => {
    void loadWorkflows();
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

  const visibleSkills =
    familyFilter === "all" || q.trim()
      ? skills
      : skills.filter((s) => familyKey(s.family) === familyFilter);
  const activeCategoryLabel =
    familyFilter === "all" ? "كل المهارات" : FAMILY_META[familyFilter]?.label || familyFilter;

  async function executeSkill(activeSkill: SoonySkill, argInput: string) {
    if (running) return;
    setRunning(true);
    setRunResult(null);
    try {
      const r = await apiFetch("/skills/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ skill_id: activeSkill.id, args: { input: argInput } }),
      });
      const d = await r.json().catch(() => ({}));
      if (r.ok && d.ok !== false) {
        const result = d.text || (typeof d.result === "string" ? d.result : JSON.stringify(d, null, 2));
        setRunResult(result);
        onShowToast(`${activeSkill.title_ar}: تمت بنجاح`);
        void load();
      } else {
        const errTxt = d.text || d.detail || d.error || `فشلت المهارة (رمز ${r.status})`;
        setRunResult(`❌ ${errTxt}`);
        onShowToast(errTxt);
      }
    } catch (err) {
      const errTxt = getErr(err, "خطأ في الاتصال بالخادم");
      setRunResult(`❌ ${errTxt}`);
      onShowToast(errTxt);
    } finally {
      setRunning(false);
    }
  }

  function handleRunSkillRequested(targetSkill?: SoonySkill, customInput?: string) {
    const activeSkill = targetSkill || runModal?.skill;
    const argInput = customInput !== undefined ? customInput : runModal?.input || "";
    if (!activeSkill || running) return;
    if (activeSkill.dangerous || activeSkill.requires_confirm) {
      setConfirmDangerous({ skill: activeSkill, input: argInput });
      return;
    }
    void executeSkill(activeSkill, argInput);
  }

  async function runSavedWorkflow(wf: SoonyWorkflow) {
    if (wfRunningId) return;
    setWfRunningId(wf.id);
    setWfOutput(null);
    try {
      const d = await apiJson<{
        ok?: boolean;
        error?: string;
        results?: { skill_id: string; title_ar: string; ok: boolean; text: string }[];
      }>(`/workflows/${wf.id}/run`, { method: "POST" });
      if (d?.ok === false && (!d.results || d.results.length === 0)) {
        onShowToast(d.error || `تعذر تشغيل سلسلة «${wf.name}»`);
        return;
      }
      setWfOutput({ name: wf.name, results: d.results || [] });
      onShowToast(`تم تشغيل سلسلة «${wf.name}»`);
      void loadWorkflows();
      void load();
    } catch (err) {
      onShowToast(getErr(err, "تعذر تشغيل السلسلة حالياً"));
    } finally {
      setWfRunningId(null);
    }
  }

  async function createWorkflow(e: React.FormEvent) {
    e.preventDefault();
    if (!wfName.trim() || wfSteps.length === 0 || creatingWf) return;
    setCreatingWf(true);
    try {
      await apiJson("/workflows", {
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
      setWfName("");
      setWfDesc("");
      onShowToast("تم حفظ سلسلة الأتمتة بنجاح ✓");
      await loadWorkflows();
    } catch (err) {
      onShowToast(getErr(err, "تعذر حفظ سلسلة الأتمتة الآن"));
    } finally {
      setCreatingWf(false);
    }
  }

  async function deleteWorkflow(wf: SoonyWorkflow) {
    if (deletingWfId) return;
    setDeletingWfId(wf.id);
    try {
      await apiJson(`/workflows/${wf.id}`, { method: "DELETE" });
      setConfirmDeleteWf(null);
      onShowToast(`تم حذف سلسلة «${wf.name}» ✓`);
      await loadWorkflows();
    } catch (err) {
      onShowToast(getErr(err, "تعذر حذف السلسلة الآن"));
    } finally {
      setDeletingWfId(null);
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
      {/* Header */}
      <div className="shrink-0 px-6 pt-3 pb-3 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="w-10 h-10 rounded-full pill-accent border flex items-center justify-center shrink-0">
              <Zap className="w-5 h-5 text-accent" aria-hidden="true" />
            </span>
            <div>
              <h2 className={`text-2xl font-black leading-tight ${textPrimary}`}>مهارات سوني الفورية</h2>
              <p className={`text-xs ${textSub}`}>
                {formatArabicNumber(catalogSource.length || skills.length)} أداة وأتمتة
              </p>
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
          <form onSubmit={(e) => void createWorkflow(e)} className={`rounded-2xl border p-4 space-y-3 text-xs ${bg}`}>
            <div className="font-bold text-sm flex items-center gap-2">
              <Plus className="w-4 h-4 text-accent" aria-hidden="true" />
              تأليف سلسلة مهارات جديدة (تقدر تشغلها بالصوت: «سوني شغّلي سلسلة ...»)
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
              <input
                value={wfName}
                disabled={creatingWf}
                onChange={(e) => setWfName(e.target.value)}
                aria-label="اسم السلسلة"
                placeholder="اسم السلسلة (مثلاً: روتين بداية اليوم)"
                className={`h-9 px-3 rounded-xl border outline-none ${inputCls}`}
              />
              <input
                value={wfDesc}
                disabled={creatingWf}
                onChange={(e) => setWfDesc(e.target.value)}
                aria-label="وصف السلسلة"
                placeholder="وصف مختصر (اختياري)"
                className={`h-9 px-3 rounded-xl border outline-none ${inputCls}`}
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                value={selectedSkillAdd}
                disabled={creatingWf}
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
                disabled={creatingWf}
                onChange={(e) => setStepArgInput(e.target.value)}
                placeholder={skills.find((s) => s.id === selectedSkillAdd)?.args_hint || "معامل الخطوة (اختياري)"}
                aria-label="معامل الخطوة"
                className={`h-9 px-3 rounded-xl border outline-none w-48 max-w-full ${inputCls}`}
              />
              <button
                type="button"
                disabled={creatingWf}
                onClick={() => {
                  setWfSteps((prev) => [
                    ...prev,
                    { skill_id: selectedSkillAdd, input: stepArgInput.trim() || undefined },
                  ]);
                  setStepArgInput("");
                }}
                className="h-9 px-3 rounded-xl border pill-accent font-bold inline-flex items-center gap-1 disabled:opacity-50"
              >
                <Plus className="w-3.5 h-3.5" aria-hidden="true" />
                أضف خطوة
              </button>
              <button
                type="submit"
                disabled={creatingWf || !wfName.trim() || wfSteps.length === 0}
                title={!wfName.trim() || wfSteps.length === 0 ? "أدخل اسم السلسلة وأضف خطوة واحدة على الأقل" : "حفظ السلسلة"}
                className="h-9 px-4 rounded-xl btn-accent font-bold disabled:opacity-50"
              >
                {creatingWf ? "جاري الحفظ..." : "حفظ السلسلة"}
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
                      title={`إزالة الخطوة ${st.skill_id}`}
                      className="hover:text-rose-500"
                    >
                      ×
                    </button>
                  </span>
                ))}
              </div>
            )}
          </form>

          {workflowsLoading && workflows.length === 0 && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {[0, 1].map((i) => (
                <div key={i} className={`rounded-2xl border p-4 space-y-2.5 animate-pulse ${cardBg}`}>
                  <div className="h-4 w-1/2 rounded bg-current/10" />
                  <div className="h-3 w-3/4 rounded bg-current/10" />
                </div>
              ))}
            </div>
          )}

          {!workflowsLoading && workflowsError && workflows.length === 0 && (
            <div className={`rounded-2xl border p-5 flex items-center justify-between gap-3 text-xs ${bg}`}>
              <span className="text-rose-400 font-bold">{workflowsError}</span>
              <button
                type="button"
                onClick={() => void loadWorkflows()}
                className="px-3.5 py-1.5 rounded-full btn-accent font-bold inline-flex items-center gap-1.5"
              >
                <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
                إعادة المحاولة
              </button>
            </div>
          )}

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
                      onClick={() => void runSavedWorkflow(wf)}
                      disabled={wfRunningId === wf.id}
                      aria-label={`تشغيل سلسلة ${wf.name}`}
                      title={`تشغيل سلسلة ${wf.name}`}
                      className="px-3 py-1.5 rounded-xl btn-accent text-xs font-bold inline-flex items-center gap-1 disabled:opacity-50"
                    >
                      <Play className="w-3 h-3" aria-hidden="true" />
                      {wfRunningId === wf.id ? "جاري..." : "تشغيل"}
                    </button>
                    <button
                      type="button"
                      disabled={deletingWfId === wf.id}
                      onClick={() => setConfirmDeleteWf(wf)}
                      aria-label={`حذف سلسلة ${wf.name}`}
                      title={`حذف سلسلة ${wf.name}`}
                      className="p-1.5 rounded-xl hover:bg-rose-500/20 text-rose-500 disabled:opacity-50"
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
                  title="إغلاق نتائج السلسلة"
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
        /* Two-Column Layout: Right Vertical Category Rail + Left Skill Cards Grid */
        <div className="flex-1 overflow-hidden px-6 pb-4 flex flex-col md:flex-row gap-4">
          {/* Right Category Rail */}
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
              <div className="space-y-4">
                <div className={`text-center text-sm ${textSub} py-4`}>
                  <Network className="w-6 h-6 mx-auto mb-2 animate-spin opacity-50" aria-hidden="true" />
                  جاري تحميل المهارات...
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                  {[0, 1, 2, 3, 4, 5].map((idx) => (
                    <div key={idx} className="rounded-[20px] glass-card p-4 space-y-3 animate-pulse">
                      <div className="flex items-center justify-between">
                        <div className="h-4 w-1/2 rounded bg-current/10" />
                        <div className="w-8 h-8 rounded-full bg-current/10" />
                      </div>
                      <div className="h-3 w-5/6 rounded bg-current/10" />
                    </div>
                  ))}
                </div>
              </div>
            )}

            {!loading && loadError && visibleSkills.length === 0 && (
              <div className={`rounded-[22px] border p-8 text-center space-y-3 ${bg}`}>
                <AlertTriangle className="w-7 h-7 text-rose-400 mx-auto" aria-hidden="true" />
                <div className="text-sm font-bold text-rose-300">{loadError}</div>
                <button
                  type="button"
                  onClick={() => void load()}
                  className="px-4 py-2 rounded-full btn-accent text-xs font-bold inline-flex items-center gap-1.5"
                >
                  <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
                  إعادة المحاولة
                </button>
              </div>
            )}

            {!loading && !loadError && visibleSkills.length === 0 && (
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
                              {(skill.dangerous || skill.requires_confirm) && (
                                <span
                                  title="مهارة خطرة — تتطلب تأكيداً صريحاً قبل التنفيذ"
                                  aria-label="مهارة خطرة"
                                  className="inline-flex"
                                >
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
                          type="button"
                          onClick={() => {
                            setRunResult(null);
                            setRunModal({ skill, input: "" });
                          }}
                          aria-label={`تشغيل ${skill.title_ar}`}
                          title={`تشغيل ${skill.title_ar}`}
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
            if (e.target === e.currentTarget && !running) {
              setRunModal(null);
              setRunResult(null);
              setConfirmDangerous(null);
            }
          }}
        >
          <div className="w-full max-w-md rounded-[22px] surface-modal border-accent p-5 space-y-3 view-enter">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Zap className="w-4 h-4 text-amber-400" aria-hidden="true" />
                <span className="font-bold text-sm">{runModal.skill.title_ar}</span>
                {(runModal.skill.dangerous || runModal.skill.requires_confirm) && (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-rose-500/20 text-rose-400 font-bold border border-rose-400/30">
                    خطرة
                  </span>
                )}
              </div>
              <button
                type="button"
                disabled={running}
                onClick={() => {
                  setRunModal(null);
                  setRunResult(null);
                  setConfirmDangerous(null);
                }}
                aria-label="إغلاق نافذة تشغيل المهارة"
                title="إغلاق"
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
                disabled={running}
                value={runModal.input}
                onChange={(e) => setRunModal({ ...runModal, input: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === "Enter") handleRunSkillRequested();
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
                    onClick={() =>
                      void copyTextToClipboard(
                        runResult,
                        onShowToast,
                        "تم نسخ النتيجة للحافظة ✓",
                        "تعذر نسخ النتيجة تلقائياً"
                      )
                    }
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
                type="button"
                disabled={running}
                onClick={() => {
                  setRunModal(null);
                  setRunResult(null);
                  setConfirmDangerous(null);
                }}
                className={`px-3 py-2 rounded-xl transition-colors ${
                  isDark ? "bg-white/10 hover:bg-white/20" : "bg-slate-100 hover:bg-slate-200"
                }`}
              >
                إغلاق
              </button>
              <button
                type="button"
                onClick={() => handleRunSkillRequested()}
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

      {/* Explicit Dangerous Skill Confirmation Dialog (#47) */}
      {confirmDangerous && (
        <div
          role="alertdialog"
          aria-modal="true"
          aria-label={`تأكيد تشغيل مهارة خطرة: ${confirmDangerous.skill.title_ar}`}
          className="fixed inset-0 z-[60] bg-slate-950/75 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div className="w-full max-w-md rounded-[22px] surface-modal border-rose-500/50 p-5 space-y-3.5 text-xs view-enter">
            <div className="flex items-center gap-2 text-rose-400 font-extrabold text-sm">
              <AlertTriangle className="w-5 h-5 shrink-0" aria-hidden="true" />
              <span>تحذير أمان: مهارة حساسة أو خطرة</span>
            </div>
            <p className="leading-relaxed opacity-90">
              المهارة <strong className="text-white">{confirmDangerous.skill.title_ar}</strong> (
              <span className="font-mono">{confirmDangerous.skill.id}</span>) قد تقوم بتعديل أو حذف ملفات أو إغلاق
              برامج أو تغيير حالة النظام.
              {confirmDangerous.input ? ` المعامل المدخل: «${confirmDangerous.input}».` : ""}
            </p>
            <div className="flex items-center justify-end gap-2 pt-1 font-bold">
              <button
                type="button"
                disabled={running}
                onClick={() => setConfirmDangerous(null)}
                className="px-4 py-2 rounded-xl chip-neutral"
              >
                إلغاء
              </button>
              <button
                type="button"
                disabled={running}
                onClick={() => {
                  const target = confirmDangerous;
                  setConfirmDangerous(null);
                  void executeSkill(target.skill, target.input);
                }}
                className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white inline-flex items-center gap-1.5 disabled:opacity-50"
              >
                <AlertTriangle className="w-3.5 h-3.5" aria-hidden="true" />
                تأكيد التنفيذ الخطر
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Explicit Workflow Delete Confirmation (#37) */}
      {confirmDeleteWf && (
        <div
          role="alertdialog"
          aria-modal="true"
          aria-label={`تأكيد حذف سلسلة ${confirmDeleteWf.name}`}
          className="fixed inset-0 z-[60] bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div className="w-full max-w-sm rounded-[22px] surface-modal border-rose-500/40 p-5 space-y-3 text-xs view-enter">
            <div className="text-sm font-extrabold text-rose-400">حذف سلسلة الأتمتة؟</div>
            <p className="opacity-85 leading-relaxed">
              هل تريد حذف السلسلة <strong>«{confirmDeleteWf.name}»</strong> نهائياً؟
            </p>
            <div className="flex justify-end gap-2 font-bold">
              <button
                type="button"
                disabled={Boolean(deletingWfId)}
                onClick={() => setConfirmDeleteWf(null)}
                className="px-3.5 py-1.5 rounded-xl chip-neutral"
              >
                إلغاء
              </button>
              <button
                type="button"
                disabled={Boolean(deletingWfId)}
                onClick={() => void deleteWorkflow(confirmDeleteWf)}
                className="px-4 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white disabled:opacity-50"
              >
                {deletingWfId ? "جاري الحذف..." : "تأكيد الحذف"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default SkillsView;
