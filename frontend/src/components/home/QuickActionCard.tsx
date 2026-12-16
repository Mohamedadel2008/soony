import { useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clipboard,
  Copy,
  ExternalLink,
  FilePlus2,
  FolderOpen,
  Globe,
  HelpCircle,
  Languages,
  Loader2,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Terminal,
  X,
  Zap,
} from "lucide-react";
import { apiJson, copyTextToClipboard, openExternalUrl } from "../../utils/api";
import type {
  AgentClarification,
  AgentLastResult,
  AgentPlanState,
  OutputDocumentEntry,
  WorkspaceAffordanceState,
} from "../../types";
import { ContinueDocumentModal } from "../workspace/ContinueDocumentModal";
import { getHomeErrorMessage } from "./homeHelpers";

const QUICK_STARTERS = [
  "شايفة إيه على الشاشة دلوقتي؟",
  "لخصيلي اللي قدامي في نقطتين",
  "فكريني بعد 10 دقايق بكوباية مياه",
];

const AGENT_PRESETS = [
  {
    label: "بحث عميق + Word",
    goal: "ابحثي بحث عميق عن أحدث اتجاهات الذكاء الاصطناعي واكتبي تقرير منسق بالمصادر في Word",
  },
  {
    label: "بحث طويل 60+ صفحة",
    goal: "اعملي بحث عميق 70 صفحة عن الذكاء الاصطناعي واكتبيه في ملف Word منسق بالمصادر",
  },
  {
    label: "استكمال آخر بحث (+30 صفحة)",
    goal: "كملي على آخر بحث أو ملف وزودي عليه 30 صفحة جديدة بدون تكرار",
  },
  {
    label: "تصميم Photoshop",
    goal: "صممي بوستر إعلاني احترافي وعصري على فوتوشوب بألوان متناسقة",
  },
  {
    label: "عرض PowerPoint",
    goal: "اعملي عرض باوربوينت احترافي ومرتب من 5 شرائح عن إنتاجية العمل",
  },
  {
    label: "جدول Excel",
    goal: "افتحي Excel واكتبي جدول مصروفات شهرية منسق قدامي",
  },
  {
    label: "توليد صورة AI",
    goal: "اعملي صورة عصرية لمكتب مستقبلي بإضاءة نيون برتقالية",
  },
  {
    label: "ربط GitHub + كود",
    goal: "هات مستودعاتي على جيت هاب",
  },
  {
    label: "لعبة / تحكم النظام",
    goal: "افتحي المتصفح أو أي لعبة واتفاعلي معاها",
  },
];

const TRANSFORM_ACTIONS = [
  { id: "translate_ar", label: "ترجمة للعربية", icon: Languages },
  { id: "translate", label: "ترجمة للإنجليزية", icon: Languages },
  { id: "summarize", label: "لخص في نقط", icon: Sparkles },
  { id: "improve_arabic", label: "حسن الأسلوب", icon: RefreshCw },
  { id: "fix_grammar", label: "صحح الإملاء", icon: Zap },
];

interface Props {
  inputCls: string;
  agentPlan?: AgentPlanState | null;
  agentStepText?: string;
  agentCurrentStep?: number;
  agentLastResult?: AgentLastResult | null;
  agentClarification?: AgentClarification | null;
  affordance: WorkspaceAffordanceState | null;
  recentDocs?: OutputDocumentEntry[];
  onRefreshDocs?: () => Promise<void>;
  onRunAgent: (goal: string) => Promise<void>;
  onCancelAgent?: () => void;
  onDismissAgentResult?: () => void;
  onRespondClarification?: (reply: string) => void;
  onQuickPrompt?: (prompt: string) => void;
  onShowToast?: (msg: string) => void;
}

export function QuickActionCard({
  inputCls,
  agentPlan = null,
  agentStepText = "",
  agentCurrentStep = 0,
  agentLastResult = null,
  agentClarification = null,
  affordance,
  recentDocs = [],
  onRefreshDocs,
  onRunAgent,
  onCancelAgent,
  onDismissAgentResult,
  onRespondClarification,
  onQuickPrompt,
  onShowToast,
}: Props) {
  const [agentGoal, setAgentGoal] = useState("");
  const [submittingGoal, setSubmittingGoal] = useState(false);

  const [webQuery, setWebQuery] = useState("");
  const [webResult, setWebResult] = useState<{
    answer: string;
    sources: { title: string; url: string }[];
  } | null>(null);
  const [searchingWeb, setSearchingWeb] = useState(false);

  const [transformText, setTransformText] = useState("");
  const [transformResult, setTransformResult] = useState("");
  const [transforming, setTransforming] = useState(false);
  const [activeTransformAction, setActiveTransformAction] = useState<string | null>(null);
  const [extendingDoc, setExtendingDoc] = useState<OutputDocumentEntry | null>(null);
  const agentInputRef = useRef<HTMLInputElement>(null);
  const webInputRef = useRef<HTMLInputElement>(null);
  const transformInputRef = useRef<HTMLTextAreaElement>(null);

  const agentBusy = Boolean(agentPlan || agentStepText);

  const handleSubmitAgentGoal = async (e: React.FormEvent) => {
    e.preventDefault();
    const goal = agentGoal.trim();
    if (submittingGoal) return;
    if (!goal) {
      agentInputRef.current?.focus();
      onShowToast?.("اكتب المهمة المطلوب تنفيذها أولاً");
      return;
    }
    setSubmittingGoal(true);
    try {
      await onRunAgent(goal);
      setAgentGoal("");
    } catch (err) {
      onShowToast?.(getHomeErrorMessage(err, "تعذر تشغيل مهمة الوكيل"));
    } finally {
      setSubmittingGoal(false);
    }
  };

  const openArtifactPath = async (filePath: string, reveal: boolean) => {
    if (reveal && window.soonyDesktop?.showInFolder) {
      window.soonyDesktop.showInFolder(filePath);
      return;
    }
    if (!reveal && window.soonyDesktop?.openPath) {
      window.soonyDesktop.openPath(filePath);
      return;
    }
    try {
      const d = await apiJson<{ ok?: boolean; error?: string }>("/outputs/open", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: filePath, reveal }),
      });
      if (d?.ok === false) {
        onShowToast?.(d.error || "تعذر فتح المسار على النظام");
      }
    } catch (err) {
      onShowToast?.(getHomeErrorMessage(err, "تعذر فتح المسار على النظام"));
    }
  };

  const handleWebSearch = async (factCheck: boolean) => {
    if (searchingWeb) return;
    if (!webQuery.trim()) {
      webInputRef.current?.focus();
      onShowToast?.("اكتب سؤالك أو المعلومة للبحث والتحقق أولاً");
      return;
    }
    setSearchingWeb(true);
    try {
      const data = await apiJson<{ answer: string; sources: { title: string; url: string }[] }>(
        "/search/web",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ query: webQuery, fact_check: factCheck }),
        }
      );
      setWebResult(data);
    } catch (err) {
      const msg = getHomeErrorMessage(err, "تعذر إتمام البحث الآن — تحقق من اتصال الإنترنت أو المفاتيح.");
      setWebResult({ answer: msg, sources: [] });
      onShowToast?.(msg);
    } finally {
      setSearchingWeb(false);
    }
  };

  const handlePasteFromClipboard = async () => {
    try {
      const clip = await navigator.clipboard?.readText();
      if (clip) {
        setTransformText(clip);
        onShowToast?.("تم لصق النص من الحافظة ✓");
        return;
      }
    } catch {
      // Fallback to backend clipboard skill
    }
    try {
      const d = await apiJson<{ text?: string }>("/skills/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ skill_id: "clipboard.read", args: {} }),
      });
      if (d?.text) {
        setTransformText(String(d.text));
        onShowToast?.("تم لصق النص من الحافظة ✓");
      } else {
        onShowToast?.("الحافظة فارغة حالياً");
      }
    } catch (err) {
      onShowToast?.(getHomeErrorMessage(err, "تعذر قراءة الحافظة حالياً"));
    }
  };

  const handleTransform = async (action: string) => {
    if (transforming) return;
    if (!transformText.trim()) {
      transformInputRef.current?.focus();
      onShowToast?.("أدخل أو الصق النص المطلوب تحويله أولاً");
      return;
    }
    setTransforming(true);
    setActiveTransformAction(action);
    setTransformResult("");
    try {
      const d = await apiJson<{ result?: string }>("/text/transform", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: transformText, action }),
      });
      setTransformResult(d.result || "");
    } catch (err) {
      const msg = getHomeErrorMessage(err, "تعذر تحويل النص الآن — جرب لاحقاً.");
      setTransformResult(msg);
      onShowToast?.(msg);
    } finally {
      setTransforming(false);
      setActiveTransformAction(null);
    }
  };

  return (
    <>
      {/* Balanced 6/6 Split (وكيل الويندوز + البحث الحي والتحقق) */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
        {/* Right Card: Desktop Agent Execution */}
        <div className="p-5 rounded-[24px] glass-card flex flex-col justify-between gap-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2.5">
              <span className="w-9 h-9 rounded-xl pill-accent border flex items-center justify-center shrink-0">
                <Terminal className="w-4 h-4 text-accent" aria-hidden="true" />
              </span>
              <div>
                <div className="font-extrabold text-[15px]">وكيل الويندوز</div>
                <p className="text-[11px] opacity-65">افتح أي برنامج أو مجلد أو نفّذ أوامر النظام</p>
              </div>
            </div>
            <span className="text-[10px] font-mono font-bold opacity-30">01</span>
          </div>

          <form onSubmit={(e) => void handleSubmitAgentGoal(e)} className="flex items-center gap-2">
            <input
              ref={agentInputRef}
              value={agentGoal}
              disabled={submittingGoal}
              onChange={(e) => setAgentGoal(e.target.value)}
              aria-label="أمر وكيل الويندوز"
              placeholder="> افتحي Excel / واتساب / نزّلي VLC..."
              className={`flex-1 h-10 px-4 rounded-full border text-xs outline-none ${inputCls}`}
            />
            <button
              type="submit"
              disabled={submittingGoal}
              className="h-10 px-5 rounded-full btn-accent font-extrabold shrink-0 inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              {submittingGoal ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Play className="w-3.5 h-3.5" aria-hidden="true" />
              )}
              {submittingGoal ? "جاري..." : "نفّذ"}
            </button>
          </form>

          {!agentClarification && (
            <div className="flex flex-wrap items-center gap-1.5">
              {AGENT_PRESETS.map((preset) => (
                <button
                  key={preset.label}
                  type="button"
                  onClick={() => setAgentGoal(preset.goal)}
                  title={preset.goal}
                  className="px-2.5 py-1 rounded-full chip-neutral text-[10.5px] font-semibold opacity-80 hover:opacity-100"
                >
                  {preset.label}
                </button>
              ))}
            </div>
          )}

              {!agentClarification && recentDocs.length > 0 && (
                <div className="rounded-xl glass-subtle border border-current/10 p-2.5 space-y-1.5">
                  <div className="text-[10.5px] font-bold opacity-75">أحدث ملفات البحث (استكمال بضغطة واحدة)</div>
                  <div className="space-y-1">
                    {recentDocs.slice(0, 3).map((doc) => (
                      <div
                        key={doc.path}
                        className="flex items-center justify-between gap-2 text-[11px]"
                      >
                        <span className="truncate font-semibold min-w-0">
                          {doc.title || doc.name}
                        </span>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <span className="px-1.5 py-0.5 rounded-full pill-accent border text-[10px] font-bold">
                            ~{doc.estimated_pages} ص
                          </span>
                          <button
                            type="button"
                            onClick={() => setExtendingDoc(doc)}
                            className="px-2 py-0.5 rounded-full btn-accent text-[10px] font-bold inline-flex items-center gap-1"
                          >
                            <FilePlus2 className="w-2.5 h-2.5" aria-hidden="true" />
                            كمّل / وسّع (+صفحات)
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {agentClarification && (
            <div className="rounded-2xl border border-accent bg-amber-500/10 p-3.5 space-y-2.5 view-enter">
              <div className="flex items-center gap-2 text-accent font-extrabold text-xs">
                <HelpCircle className="w-4 h-4 shrink-0" aria-hidden="true" />
                <span>سوني بتستأذنك قبل البدء</span>
              </div>
              <p className="text-[11.5px] leading-relaxed opacity-95">{agentClarification.question}</p>
              <div className="flex flex-wrap gap-1.5">
                {agentClarification.options.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => onRespondClarification?.(opt.id)}
                    className="px-3 py-1.5 rounded-full btn-accent text-[11px] font-bold"
                  >
                    {opt.label}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => onRespondClarification?.("لا خلاص")}
                  className="px-3 py-1.5 rounded-full chip-neutral text-[11px] font-semibold"
                >
                  إلغاء
                </button>
              </div>
            </div>
          )}

          {agentBusy && (
            <div className="rounded-2xl glass-subtle border border-accent p-3.5 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0 font-bold text-xs">
                  <Loader2 className="w-4 h-4 text-accent animate-spin shrink-0" aria-hidden="true" />
                  <span className="truncate">
                    {agentStepText || `جاري تنفيذ: ${agentPlan?.goal || "المهمة"}`}
                  </span>
                </div>
                {onCancelAgent && (
                  <button
                    type="button"
                    onClick={onCancelAgent}
                    className="px-3 py-1 rounded-full bg-rose-500/20 text-rose-400 hover:bg-rose-500/30 font-bold shrink-0"
                  >
                    إيقاف
                  </button>
                )}
              </div>

              {agentPlan?.steps && agentPlan.steps.length > 0 && (
                <ol className="space-y-1.5 pt-1 border-t border-current/10">
                  {agentPlan.steps.map((st, idx) => {
                    const stepNo = st.step || idx + 1;
                    const done = agentCurrentStep > stepNo;
                    const current = agentCurrentStep === stepNo;
                    return (
                      <li
                        key={idx}
                        className={`flex items-center gap-2 text-[11.5px] px-2.5 py-1 rounded-full ${
                          current ? "pill-accent font-bold" : done ? "opacity-75" : "opacity-50"
                        }`}
                      >
                        {done ? (
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" aria-hidden="true" />
                        ) : current ? (
                          <Loader2 className="w-3.5 h-3.5 text-accent animate-spin shrink-0" aria-hidden="true" />
                        ) : (
                          <span className="w-3.5 h-3.5 rounded-full border border-current/40 inline-block shrink-0" />
                        )}
                        <span className="truncate">{st.description || st.action}</span>
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>
          )}

          {!agentBusy && !agentClarification && agentLastResult && (
            <div
              className={`rounded-2xl border p-3.5 space-y-2 ${
                agentLastResult.ok
                  ? "bg-emerald-500/10 border-emerald-400/35"
                  : "bg-rose-500/10 border-rose-400/35"
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2 font-bold text-xs min-w-0">
                  {agentLastResult.ok ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" aria-hidden="true" />
                  ) : (
                    <AlertCircle className="w-4 h-4 text-rose-400 shrink-0" aria-hidden="true" />
                  )}
                  <span className="truncate">
                    {agentLastResult.ok ? "تم تنفيذ المهمة بنجاح" : "تعذر إكمال المهمة"}
                    {agentLastResult.goal ? ` · ${agentLastResult.goal}` : ""}
                  </span>
                </div>
                {onDismissAgentResult && (
                  <button
                    type="button"
                    onClick={onDismissAgentResult}
                    aria-label="إغلاق نتيجة المهمة"
                    title="إغلاق"
                    className="p-0.5 rounded hover:bg-current/10 opacity-70 hover:opacity-100"
                  >
                    <X className="w-3.5 h-3.5" aria-hidden="true" />
                  </button>
                )}
              </div>
              <p className="text-[11.5px] opacity-90 leading-relaxed line-clamp-2">
                {agentLastResult.message}
              </p>
              {agentLastResult.output_path && (
                <div className="flex flex-wrap items-center gap-1.5 pt-1">
                  <button
                    type="button"
                    onClick={() => void openArtifactPath(agentLastResult.output_path!, false)}
                    className="px-3 py-1 rounded-full bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-300 font-bold inline-flex items-center gap-1"
                  >
                    <ExternalLink className="w-3 h-3" aria-hidden="true" />
                    فتح الملف الناتج
                  </button>
                  <button
                    type="button"
                    onClick={() => void openArtifactPath(agentLastResult.output_path!, true)}
                    className="px-3 py-1 rounded-full chip-neutral font-bold inline-flex items-center gap-1"
                  >
                    <FolderOpen className="w-3 h-3" aria-hidden="true" />
                    عرض في المجلد
                  </button>
                  {/\.(docx|pdf|md|txt)$/i.test(agentLastResult.output_path) && (
                    <button
                      type="button"
                      onClick={() => {
                        const outP = agentLastResult.output_path!;
                        const fname = outP.split(/[\\/]/).pop() || "document";
                        const dotIdx = fname.lastIndexOf(".");
                        const ext = dotIdx >= 0 ? fname.slice(dotIdx).toLowerCase() : ".docx";
                        setExtendingDoc({
                          name: fname,
                          title: fname,
                          path: outP,
                          ext,
                          size_kb: 0,
                          estimated_pages: 0,
                          mtime: Date.now() / 1000,
                        });
                      }}
                      className="px-3 py-1 rounded-full btn-accent font-bold inline-flex items-center gap-1"
                    >
                      <FilePlus2 className="w-3 h-3" aria-hidden="true" />
                      كمّل / وسّع (+صفحات)
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Left Card: Live Web Research & Fact-Check */}
        <div className="p-5 rounded-[24px] glass-card flex flex-col justify-between gap-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2.5">
              <span className="w-9 h-9 rounded-full pill-accent border flex items-center justify-center shrink-0">
                <Globe className="w-4 h-4 text-accent" aria-hidden="true" />
              </span>
              <div>
                <div className="font-extrabold text-[15px]">البحث الحي والتحقق</div>
                <p className="text-[11px] opacity-65">ابحث في الويب أو تحقق من معلومة بالمصادر</p>
              </div>
            </div>
            <span className="text-[10px] font-mono font-bold opacity-30">02</span>
          </div>

          <div className="flex items-center gap-1.5">
            <div className={`flex-1 h-10 px-3.5 rounded-full border flex items-center gap-2 ${inputCls}`}>
              <Search className="w-3.5 h-3.5 opacity-55 shrink-0" aria-hidden="true" />
              <input
                ref={webInputRef}
                value={webQuery}
                disabled={searchingWeb}
                onChange={(e) => setWebQuery(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && void handleWebSearch(false)}
                aria-label="استعلام البحث في الويب"
                placeholder="ابحث في الويب أو اكتب معلومة للتحقق..."
                className="w-full bg-transparent text-xs outline-none"
              />
            </div>
            <button
              type="button"
              onClick={() => void handleWebSearch(false)}
              disabled={searchingWeb}
              className="h-10 px-4 rounded-full btn-accent font-extrabold shrink-0 disabled:opacity-50"
            >
              {searchingWeb ? "..." : "بحث"}
            </button>
            <button
              type="button"
              onClick={() => void handleWebSearch(true)}
              disabled={searchingWeb}
              className="h-10 px-3.5 rounded-full chip-neutral font-bold shrink-0 disabled:opacity-50 inline-flex items-center gap-1"
            >
              <ShieldCheck className="w-3.5 h-3.5 opacity-75" aria-hidden="true" />
              تحقق
            </button>
          </div>

          {searchingWeb && (
            <div className="p-3 rounded-xl glass-subtle flex items-center gap-2 text-[11.5px] opacity-80">
              <Loader2 className="w-3.5 h-3.5 text-accent animate-spin shrink-0" aria-hidden="true" />
              جاري فتح المواقع وقراءة المصادر والتحقق...
            </div>
          )}

          {webResult && !searchingWeb && (
            <div className="p-3 rounded-xl glass-subtle max-h-32 overflow-y-auto space-y-2 text-[11.5px] leading-relaxed">
              <div>{webResult.answer}</div>
              {webResult.sources?.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1.5 border-t border-current/10">
                  {webResult.sources.map((s, i) => (
                    <a
                      key={i}
                      href={s.url}
                      target="_blank"
                      rel="noreferrer"
                      onClick={(e) => {
                        e.preventDefault();
                        void openExternalUrl(s.url, onShowToast);
                      }}
                      className="px-2 py-0.5 rounded-full border pill-accent text-[10.5px] font-semibold hover:brightness-110"
                    >
                      [{i + 1}] {s.title}
                    </a>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Instant Context Transform Wide Card */}
      <section className="rounded-[24px] glass-card p-5 space-y-3">
        <div className="flex items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-2.5">
            <span className="w-8 h-8 rounded-full pill-accent border flex items-center justify-center shrink-0">
              <Languages className="w-4 h-4 text-accent" aria-hidden="true" />
            </span>
            <div>
              <div className="font-extrabold text-[15px]">تحويل النص الفوري</div>
              <div className="text-[11px] opacity-60">ترجمة · تلخيص · تحسين أسلوب · تصحيح إملائي</div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void handlePasteFromClipboard()}
            className="px-3.5 py-1.5 rounded-full text-[11px] font-bold chip-neutral inline-flex items-center gap-1.5"
          >
            <Clipboard className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
            من الحافظة
          </button>
        </div>

        <textarea
          ref={transformInputRef}
          rows={2}
          value={transformText}
          disabled={transforming}
          onChange={(e) => setTransformText(e.target.value)}
          aria-label="نص للتحويل الفوري"
          placeholder="الصق النص هنا أو اكتب جملة للترجمة أو التلخيص أو التصحيح..."
          className={`w-full px-4 py-3 rounded-2xl border text-xs outline-none resize-none transition-colors ${inputCls}`}
        />

        <div className="flex flex-wrap items-center justify-center gap-2">
          {TRANSFORM_ACTIONS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => void handleTransform(id)}
              disabled={transforming}
              className={`px-4 py-1.5 rounded-full text-[11.5px] font-bold border inline-flex items-center gap-1.5 transition-colors disabled:opacity-45 ${
                activeTransformAction === id || id === "translate_ar" ? "btn-accent" : "chip-neutral"
              }`}
            >
              <Icon className="w-3 h-3" aria-hidden="true" />
              {label}
            </button>
          ))}
          {transforming && (
            <span className="text-xs text-accent inline-flex items-center gap-1.5">
              <RefreshCw className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
              جاري التحويل...
            </span>
          )}
        </div>

        <div className="pt-1 flex flex-wrap items-center justify-center gap-2 text-[11px]">
          {onQuickPrompt && (
            <div className="flex flex-wrap items-center justify-center gap-1.5 opacity-80 font-semibold">
              <span className="opacity-85">جرب قول:</span>
              {QUICK_STARTERS.map((q, idx) => (
                <span key={q} className="inline-flex items-center gap-1.5">
                  {idx > 0 && (
                    <span className="opacity-50" aria-hidden="true">
                      ·
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => onQuickPrompt(q)}
                    className="hover:text-accent hover:underline transition-colors"
                  >
                    {q}
                  </button>
                </span>
              ))}
            </div>
          )}

          {affordance && affordance.process_name && (
            <div className="inline-flex flex-wrap items-center gap-1.5 opacity-85">
              <span className="font-mono text-[10.5px]">· {affordance.process_name}</span>
              {onQuickPrompt &&
                affordance.suggestions.slice(0, 2).map((sug) => (
                  <button
                    key={sug}
                    type="button"
                    onClick={() => onQuickPrompt(sug)}
                    className="px-2.5 py-0.5 rounded-full border pill-accent font-bold hover:brightness-110"
                  >
                    {sug}
                  </button>
                ))}
            </div>
          )}
        </div>

        {transformResult && (
          <div className="rounded-2xl glass-subtle px-4 py-3 text-xs leading-relaxed space-y-2">
            <div className="whitespace-pre-wrap">{transformResult}</div>
            <div className="flex items-center justify-end gap-1.5 pt-1.5 border-t border-current/10">
              <button
                type="button"
                onClick={() =>
                  void copyTextToClipboard(
                    transformResult,
                    onShowToast,
                    "تم نسخ النص للحافظة ✓",
                    "تعذر النسخ التلقائي للحافظة"
                  )
                }
                className="px-3 py-1 rounded-full chip-neutral text-[11px] font-bold inline-flex items-center gap-1"
              >
                <Copy className="w-3 h-3" aria-hidden="true" />
                نسخ
              </button>
              {onQuickPrompt && (
                <button
                  type="button"
                  onClick={() => onQuickPrompt(transformResult)}
                  className="px-3 py-1 rounded-full btn-accent text-[11px] font-bold"
                >
                  استكمال في المحادثة
                </button>
              )}
            </div>
          </div>
        )}
      </section>

      <ContinueDocumentModal
        doc={extendingDoc}
        inputCls={inputCls}
        onClose={() => setExtendingDoc(null)}
        onShowToast={onShowToast}
        onStarted={() => void onRefreshDocs?.()}
      />
    </>
  );
}
