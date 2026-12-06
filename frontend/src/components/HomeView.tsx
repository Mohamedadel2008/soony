import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  AudioWaveform,
  Camera,
  CheckCircle2,
  Clipboard,
  Copy,
  Crop,
  Download,
  ExternalLink,
  EyeOff,
  FolderOpen,
  Globe,
  HelpCircle,
  KeyRound,
  Languages,
  Loader2,
  MessageSquarePlus,
  Mic,
  Monitor,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Square,
  Terminal,
  X,
  Zap,
} from "lucide-react";
import { API_BASE } from "../store/useSoonyStore";
import { HyperSpeedLoader } from "./HyperSpeedLoader";
import { SoonyAvatar3D } from "./SoonyAvatar3D";
import { ToggleSwitch } from "./ToggleSwitch";
import { isDarkTheme, isVoidTheme, type NavTab } from "./Sidebar";
import type {
  AgentClarification,
  AgentLastResult,
  AgentPlanState,
  SoonyPhase,
  SoonySettings,
  SystemHealth,
  TtsLipState,
  WorkspaceAffordanceState,
} from "../types";

interface Props {
  settings: SoonySettings | null;
  health: SystemHealth | null;
  phase: SoonyPhase;
  phaseDetail: string;
  micLevel: number;
  lipSync?: TtsLipState;
  audioDevices: { input_name: string; output_name: string };
  agentPlan?: AgentPlanState | null;
  agentStepText?: string;
  agentCurrentStep?: number;
  agentLastResult?: AgentLastResult | null;
  agentClarification?: AgentClarification | null;
  onWake: () => void;
  onCancel: () => void;
  onCancelAgent?: () => void;
  onDismissAgentResult?: () => void;
  onRespondClarification?: (reply: string) => void;
  onUpdateSettings: (patch: Partial<SoonySettings>) => Promise<void>;
  onRefreshHealth: () => Promise<void>;
  onRunAgent: (goal: string) => Promise<void>;
  onQuickPrompt?: (prompt: string) => void;
  onNavigateTab?: (tab: NavTab) => void;
}

const SPECTRUM_BARS = [
  0.14, 0.14, 0.16, 0.16, 0.18, 0.22, 0.26, 0.34, 0.42, 0.30, 0.48, 0.62, 0.44, 0.72, 0.56,
  0.84, 0.66, 0.96, 0.76, 1.0, 0.82, 0.64, 0.90, 0.72, 0.54, 0.78, 0.60, 0.44, 0.68, 0.50,
  0.86, 0.62, 0.94, 0.74, 0.52, 0.80, 0.58, 0.42, 0.66, 0.46, 0.34, 0.44, 0.28, 0.36, 0.24,
  0.18, 0.16, 0.16, 0.14, 0.14,
];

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

export function HomeView({
  settings,
  health,
  phase,
  phaseDetail,
  micLevel,
  lipSync,
  audioDevices,
  agentPlan = null,
  agentStepText = "",
  agentCurrentStep = 0,
  agentLastResult = null,
  agentClarification = null,
  onWake,
  onCancel,
  onCancelAgent,
  onDismissAgentResult,
  onRespondClarification,
  onUpdateSettings,
  onRefreshHealth,
  onRunAgent,
  onQuickPrompt,
  onNavigateTab,
}: Props) {
  const [downloadingWake, setDownloadingWake] = useState(false);
  const [wakeStatusMsg, setWakeStatusMsg] = useState("");
  const [agentGoal, setAgentGoal] = useState("");
  const [webQuery, setWebQuery] = useState("");
  const [webResult, setWebResult] = useState<{ answer: string; sources: { title: string; url: string }[] } | null>(null);
  const [searchingWeb, setSearchingWeb] = useState(false);
  const [transformText, setTransformText] = useState("");
  const [transformResult, setTransformResult] = useState("");
  const [transforming, setTransforming] = useState(false);
  const [activeTransformAction, setActiveTransformAction] = useState<string | null>(null);
  const [affordance, setAffordance] = useState<WorkspaceAffordanceState | null>(null);
  const [cameraBusy, setCameraBusy] = useState(false);
  const [cameraResult, setCameraResult] = useState<{
    device: string;
    image_base64: string;
    answer: string;
  } | null>(null);

  const loadAffordances = useCallback(async () => {
    try {
      const r = await fetch(`${API_BASE}/affordances/current`);
      if (r && r.ok) {
        const d = await r.json();
        if (Array.isArray(d?.suggestions)) {
          setAffordance(d);
        }
      }
    } catch {
      // ignore in offline tests
    }
  }, []);

  useEffect(() => {
    loadAffordances();
    const iv = setInterval(loadAffordances, 30000);
    return () => clearInterval(iv);
  }, [loadAffordances]);

  const isDark = isDarkTheme(settings?.theme);
  const isVoid = isVoidTheme(settings?.theme);
  const active = phase !== "standby";
  const agentBusy = Boolean(agentPlan || agentStepText);
  const [nowClock, setNowClock] = useState(() =>
    new Date().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })
  );

  useEffect(() => {
    const iv = setInterval(() => {
      setNowClock(new Date().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }));
    }, 30000);
    return () => clearInterval(iv);
  }, []);

  const inputCls = isVoid
    ? "bg-[#161616] border-white/10 text-white placeholder-white/40 focus:border-[var(--accent)]"
    : isDark
    ? "bg-slate-950/60 border-white/15 text-white placeholder-slate-400 focus:border-[var(--accent)]"
    : "bg-white/95 border-slate-200/90 text-slate-900 placeholder-slate-400 focus:border-[var(--accent)]";

  const handleDownloadWakeModel = async () => {
    setDownloadingWake(true);
    setWakeStatusMsg("جاري تنزيل نموذج النداء المحلي (~40 MB)...");
    try {
      const res = await fetch(`${API_BASE}/voice/download-wake-model`, { method: "POST" });
      const data = await res.json();
      setWakeStatusMsg(data.message || "تم");
      await onRefreshHealth();
    } catch {
      setWakeStatusMsg("تعذر التنزيل حالياً");
    } finally {
      setDownloadingWake(false);
    }
  };

  const handlePasteFromClipboard = async () => {
    try {
      const clip = await navigator.clipboard?.readText();
      if (clip) {
        setTransformText(clip);
        return;
      }
    } catch {
      // ignore
    }
    try {
      const res = await fetch(`${API_BASE}/skills/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ skill_id: "clipboard.read", args: {} }),
      });
      if (res.ok) {
        const d = await res.json();
        if (d?.text) setTransformText(String(d.text));
      }
    } catch {
      // ignore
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
      await fetch(`${API_BASE}/outputs/open`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: filePath, reveal }),
      });
    } catch {
      // ignore offline
    }
  };

  const handleTransform = async (action: string) => {
    if (!transformText.trim() || transforming) return;
    setTransforming(true);
    setActiveTransformAction(action);
    setTransformResult("");
    try {
      const res = await fetch(`${API_BASE}/text/transform`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: transformText, action }),
      });
      if (res.ok) {
        const d = await res.json();
        setTransformResult(d.result || "");
      } else {
        setTransformResult("تعذر تحويل النص الآن — جرب لاحقاً.");
      }
    } catch {
      setTransformResult("تعذر الاتصال بخادم التحويل حالياً.");
    }
    setTransforming(false);
    setActiveTransformAction(null);
  };

  const handleWebSearch = async (factCheck: boolean) => {
    if (!webQuery.trim() || searchingWeb) return;
    setSearchingWeb(true);
    try {
      const res = await fetch(`${API_BASE}/search/web`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: webQuery, fact_check: factCheck }),
      });
      if (res.ok) {
        setWebResult(await res.json());
      } else {
        setWebResult({ answer: "تعذر إتمام البحث الآن — تحقق من اتصال الإنترنت أو المفاتيح.", sources: [] });
      }
    } catch {
      setWebResult({ answer: "تعذر الاتصال بخادم البحث حالياً.", sources: [] });
    } finally {
      setSearchingWeb(false);
    }
  };

  const handleCameraLook = async () => {
    if (cameraBusy) return;
    setCameraBusy(true);
    try {
      const res = await fetch(`${API_BASE}/camera/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt: "إيه اللي شايفاه قدامي في الكاميرا دلوقتي؟ اوصفي باختصار وبالمصري.",
          speak_reply: true,
        }),
      });
      if (res.ok) {
        const d = await res.json();
        setCameraResult({
          device: d.device || "الكاميرا",
          image_base64: d.image_base64 || "",
          answer: d.answer || "ملقيتش كاميرا متاحة دلوقتي.",
        });
      }
    } catch {
      setCameraResult({ device: "الكاميرا", image_base64: "", answer: "تعذر الوصول للكاميرا حالياً." });
    } finally {
      setCameraBusy(false);
    }
  };

  const phaseLabel =
    phase === "listening"
      ? "سامعاك دلوقتي..."
      : phase === "thinking"
      ? "بجهّز الرد..."
      : phase === "researching"
      ? "بدور وباتحقّق..."
      : phase === "speaking"
      ? "سوني بتتكلم..."
      : `جاهزة للاستماع · قولي «${settings?.wake_word || "سوني"}»`;

  const hasCloudKey = Boolean(
    settings?.gemini_api_key_configured ||
      settings?.groq_api_key_configured ||
      settings?.openrouter_api_key_configured ||
      settings?.ollama_enabled
  );

  const privacyToggles = [
    {
      key: "incognito" as const,
      activeVal: Boolean(settings?.incognito),
      title: "الوضع الخفي",
      sub: "لا يحفظ السجل أو اللقطات · Ctrl+Shift+P",
      icon: EyeOff,
    },
    {
      key: "screen_awareness" as const,
      activeVal: Boolean(settings?.screen_awareness),
      title: "إدراك الشاشة",
      sub: "فهم التطبيق المفتوح والرد بناءً عليه",
      icon: Monitor,
    },
    {
      key: "proactive_mode" as const,
      activeVal: Boolean(settings?.proactive_mode),
      title: "اقتراحات استباقية",
      sub: "مساعدة تلقائية هادئة حسب السياق",
      icon: Sparkles,
    },
  ];

  return (
    <div className="h-full overflow-y-auto px-4 md:px-6 py-3 view-enter" dir="rtl">
      <div className="max-w-5xl mx-auto flex flex-col gap-5 card-stagger">
        {/* PAGE 1 HERO: Centered Concentric Orb + Horizontal Audio Spectrum + Greeting + Orange CTA */}
        <section
          aria-label="مركز التحكم الصوتي"
          className="pt-2 pb-1 flex flex-col items-center text-center gap-3 relative"
        >
          <div className="relative w-full max-w-2xl h-36 flex items-center justify-center">
            {/* Horizontal Audio Spectrum Waveform behind the centered Orb (PDF Page 1) */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2 h-16 flex items-center justify-center gap-[5px] px-4 opacity-85"
            >
              {SPECTRUM_BARS.map((baseH, idx) => {
                const distFromCenter = Math.abs(idx - (SPECTRUM_BARS.length - 1) / 2) / (SPECTRUM_BARS.length / 2);
                const voiceBoost = active ? Math.max(0.18, micLevel * 0.65, (lipSync?.level || 0) * 0.65) : 0;
                const hPct = Math.round(Math.min(100, (baseH + voiceBoost * (1 - distFromCenter * 0.7)) * 100));
                const barOpacity = Math.max(0.18, 0.95 - distFromCenter * 0.75);
                return (
                  <span
                    key={idx}
                    className={`w-[2.5px] rounded-full transition-all duration-150 ${
                      phase === "listening" || phase === "speaking" ? "soony-wave-bar" : ""
                    }`}
                    style={{
                      height: `${hPct}%`,
                      opacity: barOpacity,
                      background:
                        distFromCenter < 0.35
                          ? "linear-gradient(180deg, #ffb454 0%, #ff6a00 100%)"
                          : "linear-gradient(180deg, rgba(255,175,85,0.65) 0%, rgba(255,110,15,0.35) 100%)",
                      animationDelay: phase === "listening" || phase === "speaking" ? `${(idx % 8) * 90}ms` : undefined,
                    }}
                  />
                );
              })}
            </div>

            {/* Subtle Concentric Radar Rings */}
            <span
              aria-hidden="true"
              className="pointer-events-none absolute w-36 h-36 rounded-full border border-[#ff9234]/20"
            />
            <span
              aria-hidden="true"
              className="pointer-events-none absolute w-48 h-48 rounded-full border border-[#ff7a18]/12"
            />

            <SoonyAvatar3D
              phase={phase}
              micLevel={micLevel}
              lipSync={lipSync}
              theme={settings?.theme}
              modelUrl={settings?.avatar_model_url ?? ""}
              sizeClass="w-24 h-24"
              onClick={active ? onCancel : onWake}
              ariaLabel={active ? "إيقاف الجلسة الصوتية الحالية" : "نادي سوني بالصوت الآن"}
            />
          </div>

          <div className="flex items-center gap-2 text-[11px] font-mono tracking-widest opacity-65">
            <span>HYPER-SPEED ENGINE</span>
            <span>·</span>
            <span>Soony. The desktop agent.</span>
            <span>·</span>
            <span>{nowClock}</span>
          </div>

          <div className="space-y-1">
            <h1 className="text-3xl md:text-[38px] font-black tracking-tight leading-tight">
              أهلاً يا {settings?.user_name || "باشمهندس محمد"}
            </h1>
            <p className="text-xs opacity-75 flex flex-wrap items-center justify-center gap-2">
              <span className="font-semibold">{phaseDetail || phaseLabel}</span>
              <span className="opacity-40">·</span>
              <span className="opacity-85">المايك: {audioDevices?.input_name || "الافتراضي"}</span>
            </p>
          </div>

          {/* Primary Glowing Orange Pill CTA */}
          <div className="pt-0.5">
            {!active ? (
              <button
                type="button"
                onClick={onWake}
                className="h-10 px-7 rounded-full btn-accent text-xs font-extrabold inline-flex items-center gap-2 shadow-lg"
              >
                <Mic className="w-3.5 h-3.5" aria-hidden="true" />
                ابدأ المحادثة الصوتية
              </button>
            ) : (
              <button
                type="button"
                onClick={onCancel}
                className="h-10 px-7 rounded-full bg-rose-600 hover:bg-rose-700 text-white text-xs font-extrabold inline-flex items-center gap-2 shadow-lg transition-colors"
              >
                <Square className="w-3.5 h-3.5 fill-current" aria-hidden="true" />
                إيقاف الجلسة
              </button>
            )}
          </div>

          {/* 4 Centered Secondary Glass Pills */}
          <div className="flex flex-wrap items-center justify-center gap-2 pt-0.5">
            <button
              type="button"
              onClick={() => onUpdateSettings({ noisy_room_mode: !settings?.noisy_room_mode })}
              aria-pressed={Boolean(settings?.noisy_room_mode)}
              className={`h-8 px-4 rounded-full border text-xs font-bold inline-flex items-center gap-1.5 transition-colors ${
                settings?.noisy_room_mode ? "btn-accent" : "chip-neutral"
              }`}
            >
              <AudioWaveform className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
              {settings?.noisy_room_mode ? "فلتر الضوضاء: شغال" : "وضع الضوضاء"}
            </button>

            <button
              type="button"
              onClick={() => {
                if (window.soonyDesktop?.openCrop) {
                  window.soonyDesktop.openCrop();
                } else {
                  onQuickPrompt?.("بصي في الشاشة دلوقتي وقوليلي ملخص سريع عن اللي قدامي");
                }
              }}
              className="h-8 px-4 rounded-full text-xs font-bold inline-flex items-center gap-1.5 chip-neutral"
            >
              <Crop className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
              قص من الشاشة
            </button>

            <button
              type="button"
              onClick={() => {
                if (window.soonyDesktop?.openSilentAsk) {
                  window.soonyDesktop.openSilentAsk();
                } else {
                  onNavigateTab?.("chat");
                }
              }}
              className="h-8 px-4 rounded-full text-xs font-bold inline-flex items-center gap-1.5 chip-neutral"
            >
              <MessageSquarePlus className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
              سؤال صامت
            </button>

            <button
              type="button"
              onClick={handleCameraLook}
              disabled={cameraBusy}
              className="h-8 px-4 rounded-full text-xs font-bold inline-flex items-center gap-1.5 chip-neutral disabled:opacity-50"
            >
              <Camera className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
              {cameraBusy ? "ببص في الكاميرا..." : "بصي في الكاميرا"}
            </button>

            <button
              type="button"
              onClick={() => onNavigateTab?.("settings")}
              className="h-8 px-4 rounded-full text-xs font-bold inline-flex items-center gap-1.5 chip-neutral"
            >
              <Globe className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
              ربط GitHub وحساباتي
            </button>
          </div>

          {(phase === "thinking" || phase === "researching") && (
            <div className="w-full max-w-2xl pt-1">
              <HyperSpeedLoader
                compact
                title={phase === "researching" ? "بدور وباتحقّق دلوقتي..." : "سوني بتفكّر وتنسّق الخطوات..."}
                subtitle="SOONY NEURAL VELOCITY"
                isDark={isDark}
                isVoid={isVoid}
              />
            </div>
          )}

          {cameraResult && (
            <div className="w-full max-w-2xl rounded-2xl glass-card p-3.5 flex items-center gap-3.5 text-xs text-right">
              {cameraResult.image_base64 && (
                <img
                  src={`data:image/jpeg;base64,${cameraResult.image_base64}`}
                  alt="لقطة الكاميرا"
                  className="w-24 h-16 object-cover rounded-xl border border-current/15 shrink-0"
                />
              )}
              <div className="flex-1 min-w-0 space-y-1">
                <div className="text-[11px] font-bold text-accent">{cameraResult.device}</div>
                <div className="leading-relaxed">{cameraResult.answer}</div>
              </div>
              <button
                type="button"
                onClick={() => setCameraResult(null)}
                className="px-2.5 py-1 rounded-xl chip-neutral text-[11px] font-bold shrink-0"
              >
                إغلاق
              </button>
            </div>
          )}

          {(!health?.wake_model_ready || (settings && !hasCloudKey)) && (
            <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
              {!health?.wake_model_ready && (
                <div className="inline-flex flex-wrap items-center gap-2 px-3.5 py-1.5 rounded-full bg-amber-500/10 border border-amber-400/35 text-xs">
                  <span>نموذج النداء المحلي غير محمّل (~40 MB)</span>
                  <button
                    type="button"
                    onClick={handleDownloadWakeModel}
                    disabled={downloadingWake}
                    className="px-2.5 py-0.5 rounded-full bg-amber-400 text-slate-950 font-bold inline-flex items-center gap-1"
                  >
                    <Download className="w-3 h-3" aria-hidden="true" />
                    {downloadingWake ? "جاري التنزيل..." : "تفعيل النداء الصوتي"}
                  </button>
                  {wakeStatusMsg && <span className="font-semibold">{wakeStatusMsg}</span>}
                </div>
              )}
              {settings && !hasCloudKey && onNavigateTab && (
                <button
                  type="button"
                  onClick={() => onNavigateTab("settings")}
                  className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full border pill-accent text-xs font-bold hover:brightness-110"
                >
                  <KeyRound className="w-3.5 h-3.5" aria-hidden="true" />
                  اربط مفتاح Gemini / Groq للذكاء الكامل
                </button>
              )}
            </div>
          )}
        </section>

        {/* PAGE 1 BOTTOM TWO CARDS: Balanced 6/6 Split (وكيل الويندوز + البحث الحي والتحقق) */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          {/* Right Card: Desktop Agent Execution + Interactive Clarification + Live Plan */}
          <div className="p-5 rounded-[24px] glass-card flex flex-col justify-between gap-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <span className="w-9 h-9 rounded-xl pill-accent border flex items-center justify-center shrink-0">
                  <Terminal className="w-4 h-4 text-accent" aria-hidden="true" />
                </span>
                <div>
                  <div className="font-extrabold text-[15px]">وكيل الويندوز</div>
                  <p className="text-[11px] opacity-65">افتح أي برنامج أو مجلد أو نفّذ PowerShell</p>
                </div>
              </div>
              <span className="text-[10px] font-mono font-bold opacity-30">01</span>
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (agentGoal.trim()) {
                  onRunAgent(agentGoal.trim());
                  setAgentGoal("");
                }
              }}
              className="flex items-center gap-2"
            >
              <input
                value={agentGoal}
                onChange={(e) => setAgentGoal(e.target.value)}
                placeholder="> افتحي Excel / واتساب / نزّلي VLC..."
                className={`flex-1 h-10 px-4 rounded-full border text-xs outline-none ${inputCls}`}
              />
              <button
                type="submit"
                className="h-10 px-5 rounded-full btn-accent font-extrabold shrink-0 inline-flex items-center gap-1.5"
              >
                <Play className="w-3.5 h-3.5" aria-hidden="true" />
                نفّذ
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

            {/* Autonomous Clarification Prompt Card */}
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

            {/* Live Mission Plan Progress Tracker */}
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

            {/* Verified Mission Completion Card */}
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
                  value={webQuery}
                  onChange={(e) => setWebQuery(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && handleWebSearch(false)}
                  placeholder="ابحث في الويب أو اكتب معلومة للتحقق..."
                  className="w-full bg-transparent text-xs outline-none"
                />
              </div>
              <button
                type="button"
                onClick={() => handleWebSearch(false)}
                disabled={searchingWeb}
                className="h-10 px-4 rounded-full btn-accent font-extrabold shrink-0 disabled:opacity-50"
              >
                {searchingWeb ? "..." : "بحث"}
              </button>
              <button
                type="button"
                onClick={() => handleWebSearch(true)}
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

        {/* PAGE 14: Instant Context Transform Wide Card */}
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
              onClick={handlePasteFromClipboard}
              className="px-3.5 py-1.5 rounded-full text-[11px] font-bold chip-neutral inline-flex items-center gap-1.5"
            >
              <Clipboard className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
              من الحافظة
            </button>
          </div>

          <textarea
            rows={2}
            value={transformText}
            onChange={(e) => setTransformText(e.target.value)}
            placeholder="الصق النص هنا أو اكتب جملة للترجمة أو التلخيص أو التصحيح..."
            className={`w-full px-4 py-3 rounded-2xl border text-xs outline-none resize-none transition-colors ${inputCls}`}
          />

          <div className="flex flex-wrap items-center justify-center gap-2">
            {TRANSFORM_ACTIONS.map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                onClick={() => handleTransform(id)}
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
              <div className="flex flex-wrap items-center justify-center gap-1.5 text-white/70 font-semibold">
                <span className="opacity-85">جرب قول:</span>
                {QUICK_STARTERS.map((q, idx) => (
                  <span key={q} className="inline-flex items-center gap-1.5">
                    {idx > 0 && <span className="opacity-50" aria-hidden="true">·</span>}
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
                  onClick={() => navigator.clipboard?.writeText(transformResult)}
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

        {/* PAGE 14 BOTTOM ROW: 3 Balanced Privacy & Awareness Cards with Pill Toggles */}
        <section aria-label="إعدادات الخصوصية والإدراك السريعة" className="grid grid-cols-1 md:grid-cols-3 gap-3.5 pb-2">
          {privacyToggles.map((item) => {
            const CardIcon = item.icon;
            return (
              <div
                key={item.key}
                className="rounded-[22px] glass-card px-4 py-3.5 flex items-center justify-between gap-3"
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <span
                    className={`w-9 h-9 rounded-full flex items-center justify-center shrink-0 border ${
                      item.activeVal ? "pill-accent" : "chip-neutral opacity-75"
                    }`}
                    aria-hidden="true"
                  >
                    <CardIcon className="w-4 h-4" />
                  </span>
                  <div className="min-w-0">
                    <div className="text-sm font-extrabold truncate">{item.title}</div>
                    <div className="text-[10.5px] opacity-60 truncate">{item.sub}</div>
                  </div>
                </div>
                <ToggleSwitch
                  checked={item.activeVal}
                  onChange={(next) =>
                    onUpdateSettings({ [item.key]: next } as Partial<SoonySettings>)
                  }
                  label={item.title}
                />
              </div>
            );
          })}
        </section>
      </div>
    </div>
  );
}
