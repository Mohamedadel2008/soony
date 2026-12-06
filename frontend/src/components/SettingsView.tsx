import { useEffect, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Bot,
  CheckCircle2,
  ChevronLeft,
  Cloud,
  Database,
  ExternalLink,
  Gamepad2,
  GitBranch,
  Globe,
  Key,
  KeyRound,
  Layers,
  Link2,
  Lock,
  Mic,
  Monitor,
  Palette,
  RefreshCw,
  Search,
  Shield,
  SlidersHorizontal,
  Trash2,
  Volume2,
} from "lucide-react";
import soonyOrbImg from "../../assets/soony-icon.png";
import { API_BASE } from "../store/useSoonyStore";
import { normalizeLicenseCode } from "./LicenseGateOverlay";
import { isDarkTheme } from "./Sidebar";
import { ToggleSwitch } from "./ToggleSwitch";
import type {
  AppUpdateInfo,
  ConnectedAccount,
  DbStatsSummary,
  LicenseActivateResult,
  LicenseStatus,
  SoonySettings,
  ThemeMode,
} from "../types";

type SettingsCat = "all" | "appearance" | "assistant" | "voice" | "accounts" | "privacy" | "gaming" | "ai" | "about";

interface Props {
  settings: SoonySettings | null;
  micLevel: number;
  audioDevices: { input_name: string; output_name: string };
  onUpdateSettings: (patch: Partial<SoonySettings>) => Promise<void>;
  onRefresh: () => Promise<void>;
  onReplayTours?: () => void;
  licenseStatus?: LicenseStatus | null;
  onRefreshLicense?: () => Promise<void> | void;
  onShowToast?: (msg: string) => void;
}

const THEME_CARDS: { id: ThemeMode; name: string; desc: string; previewCls: string; badge?: string }[] = [
  {
    id: "superdesign-void",
    name: "Superdesign Void",
    desc: "تصميم ستوديو داكن (#050505) بلمسات #FF4500 وأشعة WebGL التفاعلية",
    previewCls: "bg-[#050505] border-[#FF4500]/65 text-white",
    badge: "افتراضي",
  },
  {
    id: "aurora-light",
    name: "Soony Frost",
    desc: "زجاج أزرق جليدي مضيء بأشعة الأورورا",
    previewCls: "bg-gradient-to-br from-sky-100 via-blue-200 to-white border-sky-300 text-slate-900",
  },
  {
    id: "midnight-dark",
    name: "Soony Horizon",
    desc: "أفق ليلي بنفسجي/نيلي متدرج بتباين عالي",
    previewCls: "bg-gradient-to-br from-indigo-950 via-purple-900 to-slate-950 border-indigo-400 text-white",
  },
  {
    id: "frutiger-aero",
    name: "Frutiger Aero",
    desc: "ستايل زجاجي لامع كلاسيكي بالأزرق والأخضر",
    previewCls: "bg-gradient-to-br from-cyan-200 via-sky-300 to-emerald-200 border-cyan-400 text-slate-900",
    badge: "كلاسيك",
  },
  {
    id: "emerald-crystal",
    name: "Emerald Crystal",
    desc: "كريستال زمردي فيروزي هادئ ومريح",
    previewCls: "bg-gradient-to-br from-emerald-950 via-teal-900 to-slate-950 border-teal-400 text-white",
  },
  {
    id: "pearl",
    name: "Soony Pearl",
    desc: "لؤلؤي ناعم فاتح ببساطة عصرية",
    previewCls: "bg-gradient-to-br from-white via-slate-100 to-blue-50 border-slate-300 text-slate-900",
  },
  {
    id: "grey",
    name: "Soony Grey",
    desc: "رمادي استوديو محايد بدون تشتيت",
    previewCls: "bg-gradient-to-br from-slate-800 via-zinc-800 to-slate-900 border-slate-600 text-white",
  },
];

export function SettingsView({
  settings,
  micLevel,
  audioDevices,
  onUpdateSettings,
  onRefresh,
  onReplayTours,
  licenseStatus,
  onRefreshLicense,
  onShowToast,
}: Props) {
  const [cat, setCat] = useState<SettingsCat>("all");
  const [query, setQuery] = useState("");
  const [geminiKey, setGeminiKey] = useState("");
  const [groqKey, setGroqKey] = useState("");
  const [openrouterKey, setOpenrouterKey] = useState("");
  const [gmailAppPw, setGmailAppPw] = useState("");
  const [testResults, setTestResults] = useState<Record<string, any> | null>(null);
  const [testing, setTesting] = useState(false);
  const [blacklistInput, setBlacklistInput] = useState("");
  const [allowedDirInput, setAllowedDirInput] = useState("");
  const [downloadingPiper, setDownloadingPiper] = useState(false);
  const [piperMsg, setPiperMsg] = useState("");
  const [downloadingWhisper, setDownloadingWhisper] = useState(false);
  const [whisperMsg, setWhisperMsg] = useState("");
  const [enrollingWake, setEnrollingWake] = useState(false);
  const [wakeEnrollMsg, setWakeEnrollMsg] = useState("");
  const [accounts, setAccounts] = useState<ConnectedAccount[]>([]);
  const [acctDrafts, setAcctDrafts] = useState<Record<string, Record<string, string>>>({});
  const [acctMsg, setAcctMsg] = useState<Record<string, string>>({});
  const [acctBusy, setAcctBusy] = useState<string>("");
  const [testingVoice, setTestingVoice] = useState(false);
  const [voiceTestMsg, setVoiceTestMsg] = useState("");
  const [appsTotal, setAppsTotal] = useState<number | null>(null);
  const [dbStats, setDbStats] = useState<DbStatsSummary | null>(null);
  const [scanningApps, setScanningApps] = useState(false);
  const [cloudStatus, setCloudStatus] = useState<Record<string, any> | null>(null);
  const [cloudProvider, setCloudProvider] = useState("auto");
  const [cloudUrl, setCloudUrl] = useState("");
  const [cloudKey, setCloudKey] = useState("");
  const [cloudRepo, setCloudRepo] = useState("");
  const [cloudMsg, setCloudMsg] = useState("");
  const [syncingCloud, setSyncingCloud] = useState(false);
  const [learningStatus, setLearningStatus] = useState<Record<string, any> | null>(null);
  const [directivesList, setDirectivesList] = useState<any[]>([]);
  const [reposList, setReposList] = useState<any[]>([]);
  const [gitStatus, setGitStatus] = useState<Record<string, any> | null>(null);
  const [gitMsg, setGitMsg] = useState("");
  const [updateInfo, setUpdateInfo] = useState<AppUpdateInfo | null>(null);
  const [checkingUpdates, setCheckingUpdates] = useState(false);
  const [updateError, setUpdateError] = useState("");
  const [localLicense, setLocalLicense] = useState<LicenseStatus | null>(null);
  const [licenseCodeInput, setLicenseCodeInput] = useState("");
  const [activatingLicense, setActivatingLicense] = useState(false);
  const [licenseFeedback, setLicenseFeedback] = useState<LicenseActivateResult | null>(null);

  const effectiveLicense = localLicense ?? licenseStatus ?? null;

  const loadLicenseStatus = async () => {
    try {
      const r = await fetch(`${API_BASE}/license/status`);
      if (r && r.ok) {
        const d = await r.json();
        if (d && typeof d === "object" && ("activated" in d || "current_ip" in d || "total_codes" in d)) {
          setLocalLicense(d as LicenseStatus);
        }
      }
    } catch {
      // Optional in offline tests
    }
  };

  const handleCheckUpdates = async () => {
    setCheckingUpdates(true);
    setUpdateError("");
    try {
      const [updRes] = await Promise.allSettled([
        fetch(`${API_BASE}/app/check-updates`),
        Promise.resolve(onRefresh()),
      ]);
      if (updRes.status === "fulfilled" && updRes.value && updRes.value.ok) {
        const d = (await updRes.value.json()) as AppUpdateInfo;
        setUpdateInfo(d);
        onShowToast?.(
          d.update_available
            ? `أحدث إصدار متاح: v${d.latest_version}`
            : `أنت على أحدث إصدار (v${d.current_version || "1.4.7"})`
        );
      } else {
        setUpdateError("تعذر الاتصال بخادم التحديثات الآن — جرب لاحقاً.");
      }
    } catch {
      setUpdateError("تعذر الاتصال بخادم التحديثات الآن.");
    } finally {
      setCheckingUpdates(false);
    }
  };

  const handleActivateLicense = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = normalizeLicenseCode(licenseCodeInput);
    if (cleaned.length !== 8 || activatingLicense) {
      setLicenseFeedback({
        ok: false,
        activated: false,
        attempt: effectiveLicense?.mismatch_attempts || 0,
        error_code: "invalid_format",
        message: "أدخل كود تفعيل من 8 حروف وأرقام إنجليزية (A-Z0-9).",
      });
      return;
    }
    setActivatingLicense(true);
    try {
      const res = await fetch(`${API_BASE}/license/activate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: cleaned }),
      });
      if (res && res.ok) {
        const data = (await res.json()) as LicenseActivateResult;
        setLicenseFeedback(data);
        if (data.ok && data.activated) {
          setLicenseCodeInput("");
          onShowToast?.(data.message || "تم تفعيل النسخة بنجاح!");
        }
        await Promise.allSettled([loadLicenseStatus(), Promise.resolve(onRefreshLicense?.())]);
      } else {
        setLicenseFeedback({
          ok: false,
          activated: false,
          attempt: effectiveLicense?.mismatch_attempts || 0,
          message: "تعذر تفعيل الكود الآن.",
        });
      }
    } catch {
      setLicenseFeedback({
        ok: false,
        activated: false,
        attempt: effectiveLicense?.mismatch_attempts || 0,
        message: "تعذر الاتصال بخدمة التفعيل المحلية.",
      });
    } finally {
      setActivatingLicense(false);
    }
  };

  const loadCloudLearningGit = async () => {
    try {
      const [cRes, lRes, dRes, rRes, gRes] = await Promise.allSettled([
        fetch(`${API_BASE}/cloud-db/status`),
        fetch(`${API_BASE}/learning/status`),
        fetch(`${API_BASE}/learning/directives?limit=8`),
        fetch(`${API_BASE}/learning/repos?limit=8`),
        fetch(`${API_BASE}/git/status`),
      ]);
      if (cRes.status === "fulfilled" && cRes.value?.ok) {
        const cd = await cRes.value.json();
        setCloudStatus(cd);
        if (cd?.provider && cd.provider !== "unconfigured") setCloudProvider(cd.provider);
        if (cd?.cloud_sync_repo) setCloudRepo(cd.cloud_sync_repo);
      }
      if (lRes.status === "fulfilled" && lRes.value?.ok) setLearningStatus(await lRes.value.json());
      if (dRes.status === "fulfilled" && dRes.value?.ok) {
        const dd = await dRes.value.json();
        if (Array.isArray(dd?.directives)) setDirectivesList(dd.directives);
      }
      if (rRes.status === "fulfilled" && rRes.value?.ok) {
        const rd = await rRes.value.json();
        if (Array.isArray(rd?.repos)) setReposList(rd.repos);
      }
      if (gRes.status === "fulfilled" && gRes.value?.ok) setGitStatus(await gRes.value.json());
    } catch {
      // Optional in offline tests
    }
  };

  const loadAccounts = async () => {
    try {
      const r = await fetch(`${API_BASE}/accounts`);
      if (r && r.ok) {
        const d = await r.json();
        if (Array.isArray(d?.accounts)) setAccounts(d.accounts);
      }
    } catch {
      // Optional in offline tests
    }
  };

  useEffect(() => {
    void loadAccounts();
    void loadCloudLearningGit();
    void loadLicenseStatus();
  }, []);

  if (!settings) return null;
  const isDark = isDarkTheme(settings.theme);
  const card = "glass-card";
  const inputCls = isDark
    ? "bg-slate-950/70 border-white/15 text-white placeholder-slate-400"
    : "bg-white/95 border-slate-200/90 text-slate-900 placeholder-slate-400";

  const showSection = (sectionCat: SettingsCat, terms: string) => {
    const qMatch = !query.trim() || terms.toLowerCase().includes(query.trim().toLowerCase());
    if (query.trim()) return qMatch;
    return cat === "all" || cat === sectionCat;
  };

  const saveKeys = async () => {
    const patch: Partial<SoonySettings> = {};
    if (geminiKey.trim()) patch.gemini_api_key = geminiKey.trim();
    if (groqKey.trim()) patch.groq_api_key = groqKey.trim();
    if (openrouterKey.trim()) patch.openrouter_api_key = openrouterKey.trim();
    if (Object.keys(patch).length > 0) {
      await onUpdateSettings(patch);
      setGeminiKey("");
      setGroqKey("");
      setOpenrouterKey("");
    }
  };

  const runTest = async () => {
    setTesting(true);
    try {
      const r = await fetch(`${API_BASE}/keys/test`, { method: "POST" });
      if (r.ok) setTestResults(await r.json());
    } finally {
      setTesting(false);
    }
  };

  const categories: { id: SettingsCat; label: string; sub: string; icon: any }[] = [
    { id: "all", label: "كل الإعدادات", sub: "عرض شامل لكل الأقسام", icon: Layers },
    { id: "appearance", label: "المظهر والجزيرة", sub: "7 ثيمات والجزيرة", icon: Palette },
    { id: "ai", label: "الذكاء وGmail", sub: "المفاتيح وOllama", icon: Key },
    { id: "accounts", label: "ربط الحسابات", sub: "جيت هاب، تليجرام، واتساب...", icon: Link2 },
    { id: "assistant", label: "الشخصية والجولات", sub: "النبرة والجولات", icon: Bot },
    { id: "voice", label: "الصوت والاختصارات", sub: "اختبار المايك والحساسية", icon: Mic },
    { id: "gaming", label: "وضع اللعب HUD", sub: "التشغيل التلقائي والـ HUD", icon: Gamepad2 },
    { id: "privacy", label: "الخصوصية والمجلدات", sub: "الاستثناءات وأذونات الوكيل", icon: Shield },
    { id: "about", label: "حول التطبيق", sub: "الإصدار والتحديثات", icon: RefreshCw },
  ];

  const thresholdPct = Math.round((1.0 - Math.min(0.95, Math.max(0.2, settings.wake_sensitivity || 0.72))) * 75 + 12);
  const micPct = Math.min(100, Math.round(micLevel * 100));

  const activeCatMeta = categories.find((c) => c.id === cat) || categories[0];

  const sliderBg = (pct: number) => ({
    background: `linear-gradient(to left, #ff8c24 0%, #ff5a00 ${Math.round(pct)}%, rgba(255,255,255,0.12) ${Math.round(pct)}%, rgba(255,255,255,0.12) 100%)`,
  });

  return (
    <div className="h-full flex flex-col overflow-hidden view-enter" dir="rtl">
      {/* Compact Header & Search (PDF Pages 22-32) */}
      <header className="shrink-0 px-6 pt-3 pb-2 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className="w-9 h-9 rounded-full pill-accent border flex items-center justify-center shrink-0">
            <SlidersHorizontal className="w-4 h-4 text-accent" aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-xl font-black tracking-tight">
              {cat === "all" ? "الإعدادات والتحكم الكامل" : activeCatMeta.label}
            </h2>
            <p className="text-[11px] opacity-65 mt-0.5">
              {cat === "all"
                ? "اضبط سوني على ذوقك — كل البيانات والمفاتيح محفوظة محلياً بأمان"
                : activeCatMeta.sub}
            </p>
          </div>
        </div>
        <div className={`flex items-center gap-2 px-4 py-1.5 rounded-full border w-64 max-w-full ${inputCls}`}>
          <Search className="w-4 h-4 opacity-50 shrink-0" aria-hidden="true" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="ابحث في الإعدادات..."
            className="w-full bg-transparent text-xs focus:outline-none"
          />
        </div>
      </header>

      {/* Two-Column Settings Layout: Right Floating Category Card + Left Content Column */}
      <div className="flex-1 overflow-hidden px-6 pb-4 flex flex-col md:flex-row gap-4">
        <aside className={`md:w-64 shrink-0 p-2.5 rounded-[24px] border overflow-y-auto ${card}`}>
          <nav aria-label="أقسام الإعدادات" className="flex md:flex-col gap-1.5 overflow-x-auto md:overflow-x-visible">
            {categories.map((c) => {
              const Icon = c.icon;
              const active = cat === c.id && !query.trim();
              return (
                <button
                  key={c.id}
                  onClick={() => {
                    setQuery("");
                    setCat(c.id);
                  }}
                  aria-current={active ? "page" : undefined}
                  className={`shrink-0 md:w-full px-3.5 py-2.5 rounded-2xl text-right flex items-center justify-between gap-2 transition-all border ${
                    active
                      ? "btn-accent border-transparent shadow-md"
                      : "border-transparent hover:bg-white/5 opacity-85 hover:opacity-100"
                  }`}
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
                    <div className="min-w-0">
                      <div className="text-xs font-extrabold truncate">{c.label}</div>
                      <div className={`text-[10px] truncate hidden md:block ${active ? "opacity-90" : "opacity-60"}`}>
                        {c.sub}
                      </div>
                    </div>
                  </div>
                  {active && <ChevronLeft className="w-3.5 h-3.5 shrink-0 hidden md:block" aria-hidden="true" />}
                </button>
              );
            })}
          </nav>
        </aside>

        {/* Main Settings Content */}
        <div className="flex-1 overflow-y-auto pl-1">
          <div className="max-w-4xl mx-auto space-y-5 card-stagger">
          {/* 1. APPEARANCE */}
          {showSection("appearance", "مظهر ثيم void superdesign frost horizon aero pearl grey جزيرة سطح مكتب ويندوز") && (
            <section className={`p-5 rounded-[22px] border space-y-4 ${card}`}>
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-extrabold text-sm">
                  <Palette className="w-4 h-4 text-accent" aria-hidden="true" />
                  المظهر (7 ثيمات — Superdesign Void & Crystal)
                </div>
                <span className="text-[11px] opacity-65">تطبيق فوري على الواجهة والجزيرة</span>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                {THEME_CARDS.map((t) => {
                  const selected = settings.theme === t.id;
                  const isVoidCard = t.id === "superdesign-void";
                  return (
                    <button
                      key={t.id}
                      onClick={() => onUpdateSettings({ theme: t.id })}
                      className={`p-3 rounded-2xl border text-right transition-all space-y-2 ${
                        selected
                          ? isVoidCard
                            ? "ring-2 ring-[#FF4500] border-[#FF4500]/70 shadow-md"
                            : "ring-2 ring-[var(--accent)] border-accent shadow-md"
                          : "border-current/15 hover:border-accent"
                      }`}
                    >
                      <div className={`h-14 rounded-xl border p-2.5 flex flex-col justify-between ${t.previewCls}`}>
                        <div className="flex items-center justify-between">
                          <span
                            className={`w-3 h-3 rounded-full border border-white/80 ${
                              isVoidCard ? "bg-[#FF4500]" : "bg-blue-500/80"
                            }`}
                          />
                          {t.badge && (
                            <span
                              className={`text-[9.5px] font-bold px-2 py-0.5 rounded-full ${
                                isVoidCard ? "bg-[#FF4500] text-white" : "bg-white/75 text-slate-900"
                              }`}
                            >
                              {t.badge}
                            </span>
                          )}
                        </div>
                        <div className="h-2 w-2/3 rounded bg-current opacity-20" />
                      </div>
                      <div>
                        <div className="font-extrabold">{t.name}</div>
                        <div className="opacity-70 text-[11px] mt-0.5 leading-snug">{t.desc}</div>
                      </div>
                    </button>
                  );
                })}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 pt-3 border-t border-current/10">
                <div className="p-3 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.dynamic_island}
                    onChange={(v) => onUpdateSettings({ dynamic_island: v })}
                    label="الجزيرة الدائمة أعلى الشاشة"
                  />
                </div>
                <div className="p-3 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.lite_mode}
                    onChange={(v) => onUpdateSettings({ lite_mode: v })}
                    label="الوضع الخفيف (تقليل الأنيميشن)"
                  />
                </div>
                <div className="p-3 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.auto_launch ?? settings.startup_with_windows}
                    onChange={(v) => onUpdateSettings({ startup_with_windows: v, auto_launch: v })}
                    label="التشغيل تلقائياً مع الويندوز"
                  />
                </div>
                <div className="p-3 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.background_mode ?? true}
                    onChange={(v) => onUpdateSettings({ background_mode: v })}
                    label="العمل الدائم في الخلفية (System Tray)"
                  />
                </div>
              </div>
            </section>
          )}

          {/* 2. API KEYS & GMAIL */}
          {showSection("ai", "api gemini groq openrouter ollama gmail ايميل ذكاء مفتاح سرعات") && (
            <section className={`p-5 rounded-[22px] border space-y-4 ${card}`}>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 font-extrabold text-sm">
                  <Key className="w-4 h-4 text-accent" aria-hidden="true" />
                  الذكاء ومفاتيح الـ API وربط Gmail
                </div>
                <button
                  onClick={runTest}
                  disabled={testing}
                  className="px-3.5 py-1.5 rounded-xl border pill-accent text-xs font-bold hover:brightness-110"
                >
                  {testing ? "جاري الفحص..." : "اختبار الاتصال"}
                </button>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                <div>
                  <label className="block font-semibold mb-1">
                    Google Gemini API Key{" "}
                    {settings.gemini_api_key_configured && (
                      <span className="text-emerald-400">({settings.gemini_api_key}) ✓</span>
                    )}
                  </label>
                  <input
                    type="password"
                    value={geminiKey}
                    onChange={(e) => setGeminiKey(e.target.value)}
                    placeholder="الصق مفتاح Google AI Studio هنا..."
                    className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                  />
                </div>

                <div>
                  <label className="block font-semibold mb-1">
                    Groq API Key{" "}
                    {settings.groq_api_key_configured && (
                      <span className="text-emerald-400">({settings.groq_api_key}) ✓</span>
                    )}
                  </label>
                  <input
                    type="password"
                    value={groqKey}
                    onChange={(e) => setGroqKey(e.target.value)}
                    placeholder="gsk_..."
                    className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                  />
                </div>

                <div>
                  <label className="block font-semibold mb-1">
                    OpenRouter API Key{" "}
                    {settings.openrouter_api_key_configured && (
                      <span className="text-emerald-400">({settings.openrouter_api_key}) ✓</span>
                    )}
                  </label>
                  <input
                    type="password"
                    value={openrouterKey}
                    onChange={(e) => setOpenrouterKey(e.target.value)}
                    placeholder="sk-or-..."
                    className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                  />
                </div>

                <div>
                  <label className="block font-semibold mb-1">Ollama أوفلاين (يفرغ الرام فوراً keep_alive=0)</label>
                  <div className="flex gap-2">
                    <input
                      value={settings.ollama_model}
                      onChange={(e) => onUpdateSettings({ ollama_model: e.target.value })}
                      className={`flex-1 px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                    />
                    <button
                      onClick={() => onUpdateSettings({ ollama_enabled: !settings.ollama_enabled })}
                      className={`px-3.5 rounded-xl font-bold transition-colors ${
                        settings.ollama_enabled ? "bg-emerald-500 text-white" : "chip-neutral"
                      }`}
                    >
                      {settings.ollama_enabled ? "مفعّل" : "معطّل"}
                    </button>
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <button
                  onClick={saveKeys}
                  className="px-4 py-2 rounded-xl btn-accent text-xs font-bold"
                >
                  حفظ المفاتيح
                </button>

                {testResults && (
                  <div className="flex flex-wrap gap-2 text-xs">
                    {Object.entries(testResults).map(([k, v]) => (
                      <span
                        key={k}
                        className={`px-2.5 py-1 rounded-lg font-bold inline-flex items-center gap-1 ${
                          v.ok ? "bg-emerald-500/20 text-emerald-400" : "bg-rose-500/20 text-rose-400"
                        }`}
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
                        {k}: {v.ok ? "متصل" : v.error || v.status}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              {/* Optional Gmail Awareness */}
              <div className="pt-3 border-t border-current/10 grid grid-cols-1 md:grid-cols-3 gap-3 text-xs items-center">
                <div className="p-2.5 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={Boolean(settings.gmail_enabled)}
                    onChange={(v) => onUpdateSettings({ gmail_enabled: v })}
                    label="تفعيل وعي Gmail (العناوين فقط)"
                  />
                </div>
                <input
                  value={settings.gmail_email || ""}
                  onChange={(e) => onUpdateSettings({ gmail_email: e.target.value })}
                  placeholder="بريد Gmail..."
                  className={`px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                />
                <div className="flex gap-1.5">
                  <input
                    type="password"
                    value={gmailAppPw}
                    onChange={(e) => setGmailAppPw(e.target.value)}
                    placeholder={settings.gmail_app_password_configured ? "App Password ✓" : "App Password..."}
                    className={`flex-1 px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                  />
                  <button
                    onClick={async () => {
                      if (gmailAppPw.trim()) {
                        await onUpdateSettings({ gmail_app_password: gmailAppPw.trim() });
                        setGmailAppPw("");
                      }
                    }}
                    className="px-3.5 py-2 rounded-xl btn-accent font-bold"
                  >
                    حفظ
                  </button>
                </div>
              </div>
            </section>
          )}

          {/* 2B. CONNECTED ACCOUNTS HUB */}
          {showSection(
            "accounts",
            "حسابات ربط حساباتي جيميل gmail جيت هاب github تليجرام telegram ديسكورد discord سلاك slack نوشن notion يوتيوب youtube درايف واتساب whatsapp تويتر لينكدإن فيسبوك انستجرام كانفا canva api"
          ) && (
            <section className={`p-5 rounded-[22px] border space-y-4 ${card}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2 font-extrabold text-sm">
                    <Link2 className="w-4 h-4 text-accent" aria-hidden="true" />
                    ربط حساباتك وتنفيذ مهام عليها تلقائياً ({accounts.filter((a) => a.connected).length}/{accounts.length || 15} متصل)
                  </div>
                  <p className="text-[11px] opacity-65 mt-0.5">
                    كل المفاتيح والرموز بتتخزن محلياً بتشفير Windows DPAPI، وجلسات المتصفح بتتفتح جوه ملف Chrome الدائم لسوني.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => void loadAccounts()}
                  className="px-3 py-1.5 rounded-xl glass-subtle text-xs font-bold flex items-center gap-1.5 hover:opacity-90"
                >
                  <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
                  تحديث الحسابات
                </button>
              </div>

              {accounts.length === 0 ? (
                <div className="p-3 rounded-xl glass-subtle text-xs opacity-70">
                  جاري تحميل كتالوج الحسابات المربوطة...
                </div>
              ) : (
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 text-xs">
                  {accounts.map((acct) => {
                    const draft = acctDrafts[acct.provider] || {};
                    const isBusy = acctBusy === acct.provider;
                    return (
                      <div
                        key={acct.provider}
                        className="p-3.5 rounded-2xl glass-subtle border border-current/10 space-y-2.5 flex flex-col justify-between"
                      >
                        <div>
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-extrabold text-sm">{acct.display_name}</span>
                            <span
                              className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                                acct.connected
                                  ? "bg-emerald-500/15 text-emerald-400 border-emerald-500/35"
                                  : "chip-neutral opacity-75"
                              }`}
                            >
                              {acct.status === "browser_linked"
                                ? "جلسة متصفح ✓"
                                : acct.connected
                                  ? `متصل ✓ ${acct.account_label ? `(${acct.account_label})` : ""}`
                                  : "غير مربوط"}
                            </span>
                          </div>
                          <p className="text-[11px] opacity-70 mt-1">{acct.capabilities_ar}</p>
                        </div>

                        {acct.fields.length > 0 && (
                          <div className="space-y-1.5">
                            {acct.fields.map((f) => {
                              const currentMask = acct.masked_fields?.[f.key] || "";
                              const val = draft[f.key] ?? (!f.secret ? currentMask : "");
                              return (
                                <input
                                  key={f.key}
                                  type={f.secret ? "password" : "text"}
                                  value={val}
                                  onChange={(e) =>
                                    setAcctDrafts((prev) => ({
                                      ...prev,
                                      [acct.provider]: { ...(prev[acct.provider] || {}), [f.key]: e.target.value },
                                    }))
                                  }
                                  placeholder={
                                    f.secret && currentMask
                                      ? `${f.label}: محفوظ (${currentMask})`
                                      : `${f.label} (${f.placeholder})`
                                  }
                                  className={`w-full px-3 py-1.5 rounded-xl border text-xs outline-none ${inputCls}`}
                                />
                              );
                            })}
                          </div>
                        )}

                        {acctMsg[acct.provider] && (
                          <div className="text-[11px] text-accent font-semibold">{acctMsg[acct.provider]}</div>
                        )}

                        <div className="flex flex-wrap items-center gap-1.5 pt-1">
                          {acct.fields.length > 0 && (
                            <>
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={async () => {
                                  setAcctBusy(acct.provider);
                                  setAcctMsg((m) => ({ ...m, [acct.provider]: "جاري الحفظ والتشفير..." }));
                                  try {
                                    const r = await fetch(`${API_BASE}/accounts/connect`, {
                                      method: "POST",
                                      headers: { "Content-Type": "application/json" },
                                      body: JSON.stringify({ provider: acct.provider, creds: draft }),
                                    });
                                    const d = await r.json();
                                    setAcctMsg((m) => ({
                                      ...m,
                                      [acct.provider]: d?.ok ? "تم الربط والتشفير بنجاح ✓" : d?.error || "تعذر الحفظ",
                                    }));
                                    setAcctDrafts((prev) => ({ ...prev, [acct.provider]: {} }));
                                    await loadAccounts();
                                    await onRefresh();
                                  } finally {
                                    setAcctBusy("");
                                  }
                                }}
                                className="px-3 py-1.5 rounded-xl btn-accent font-bold text-[11px] disabled:opacity-50"
                              >
                                ربط وحفظ
                              </button>
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={async () => {
                                  setAcctBusy(acct.provider);
                                  setAcctMsg((m) => ({ ...m, [acct.provider]: "جاري اختبار الاتصال..." }));
                                  try {
                                    const r = await fetch(`${API_BASE}/accounts/${acct.provider}/test`, { method: "POST" });
                                    const d = await r.json();
                                    setAcctMsg((m) => ({
                                      ...m,
                                      [acct.provider]: d?.ok ? `✓ ${d.detail}` : `تعذر التحقق: ${d?.detail || d?.error || ""}`,
                                    }));
                                    await loadAccounts();
                                  } finally {
                                    setAcctBusy("");
                                  }
                                }}
                                className="px-3 py-1.5 rounded-xl glass-card border border-current/15 font-bold text-[11px]"
                              >
                                اختبار الاتصال
                              </button>
                            </>
                          )}

                          {acct.login_url && (
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={async () => {
                                setAcctBusy(acct.provider);
                                setAcctMsg((m) => ({ ...m, [acct.provider]: "جاري فتح متصفح سوني الدائم..." }));
                                try {
                                  const r = await fetch(`${API_BASE}/accounts/${acct.provider}/open-login`, {
                                    method: "POST",
                                  });
                                  const d = await r.json();
                                  setAcctMsg((m) => ({
                                    ...m,
                                    [acct.provider]: d?.ok ? d.message : d?.error || "تعذر فتح المتصفح",
                                  }));
                                  await loadAccounts();
                                } finally {
                                  setAcctBusy("");
                                }
                              }}
                              className="px-3 py-1.5 rounded-xl glass-card border border-current/15 font-bold text-[11px] flex items-center gap-1"
                            >
                              <ExternalLink className="w-3 h-3" aria-hidden="true" />
                              {acct.fields.length === 0 ? "تسجيل دخول في متصفح سوني" : "فتح في المتصفح"}
                            </button>
                          )}

                          {acct.connected && (
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={async () => {
                                setAcctBusy(acct.provider);
                                try {
                                  await fetch(`${API_BASE}/accounts/${acct.provider}`, { method: "DELETE" });
                                  setAcctMsg((m) => ({ ...m, [acct.provider]: "تم فصل الحساب" }));
                                  await loadAccounts();
                                  await onRefresh();
                                } finally {
                                  setAcctBusy("");
                                }
                              }}
                              className="px-2.5 py-1.5 rounded-xl text-rose-400 hover:bg-rose-500/15 text-[11px] font-bold flex items-center gap-1"
                              title="فصل الحساب"
                            >
                              <Trash2 className="w-3 h-3" aria-hidden="true" />
                              فصل
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          )}

          {/* 3. ASSISTANT PERSONA & TOURS */}
          {showSection("assistant", "شخصية اسلوب مساعد ترحيب لغة جولة اسم مدينة نغمة") && (
            <section className={`p-5 rounded-[22px] border space-y-4 ${card}`}>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 font-extrabold text-sm">
                  <Bot className="w-4 h-4 text-accent" aria-hidden="true" />
                  المساعد والشخصية والجولات
                </div>
                {onReplayTours && (
                  <button
                    onClick={onReplayTours}
                    className="px-3 py-1.5 rounded-xl border pill-accent text-xs font-bold hover:brightness-110"
                  >
                    عرض جولات الصفحات من جديد
                  </button>
                )}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                <div>
                  <label className="block font-semibold mb-1">اسمك (تُناديك به سوني)</label>
                  <input
                    value={settings.user_name}
                    onChange={(e) => onUpdateSettings({ user_name: e.target.value })}
                    className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                  />
                </div>
                <div>
                  <label className="block font-semibold mb-1">المدينة (لملخص اليوم والطقس)</label>
                  <input
                    value={settings.city || "Cairo"}
                    onChange={(e) => onUpdateSettings({ city: e.target.value })}
                    className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                  />
                </div>
                <div>
                  <label className="block font-semibold mb-1">عبارة الرد الأساسية عند النداء</label>
                  <input
                    value={settings.wake_cue_text}
                    onChange={(e) => onUpdateSettings({ wake_cue_text: e.target.value })}
                    className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                  />
                </div>
              </div>

              <div className="text-xs">
                <label className="block font-semibold mb-1">
                  عبارات الترحيب المتجددة تلقائياً (افصل بينها بفاصلة «،» أو «,» — بدون تكرار ثابت)
                </label>
                <input
                  value={(settings.wake_cue_variants || ["معاك يا حبي", "أيوه، معاك يا حبي", "جاهزة للشغل!", "يلا بينا!", "عيوني ليك يا حبي"]).join("، ")}
                  onChange={(e) => {
                    const arr = e.target.value
                      .split(/[,،]+/)
                      .map((s) => s.trim())
                      .filter(Boolean);
                    onUpdateSettings({
                      wake_cue_variants: arr.length ? arr : ["معاك يا حبي"],
                    });
                  }}
                  className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                />
              </div>

              <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 text-xs">
                {[
                  { id: "friendly-egyptian", name: "ودودة ومصرية", desc: "بنت مصرية دافية وقريبة بدم خفيف" },
                  { id: "chill-smart", name: "هادية وذكية", desc: "مختصرة ومباشرة بلطف بدون رغى" },
                  { id: "excited-inventor", name: "مبدعة ومتحمسة", desc: "طاقة إيجابية وأفكار عملية ذكية" },
                  { id: "lazy-sleepy", name: "رايقة ونعسانة", desc: "هادية وناعمة كأننا بالليل" },
                ].map((p) => (
                  <button
                    key={p.id}
                    onClick={() => onUpdateSettings({ persona: p.id as any })}
                    aria-pressed={settings.persona === p.id}
                    className={`p-3 rounded-xl border text-right transition ${
                      settings.persona === p.id ? "btn-accent shadow-sm" : "chip-neutral"
                    }`}
                  >
                    <div className="font-bold">{p.name}</div>
                    <div className="text-[10.5px] opacity-75 mt-0.5">{p.desc}</div>
                  </button>
                ))}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div className="p-3 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.allow_casual_slang !== false}
                    onChange={(v) => onUpdateSettings({ allow_casual_slang: v })}
                    label="السماح بالكلام العامي العفوي الطبيعي"
                  />
                </div>
                <div className="p-3 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.startup_briefing !== false}
                    onChange={(v) => onUpdateSettings({ startup_briefing: v })}
                    label="ملخص البداية تلقائياً عند التشغيل"
                  />
                </div>
              </div>
            </section>
          )}

          {/* 4. VOICE TEST, VOLUME, SENSITIVITY & HOTKEYS */}
          {showSection("voice", "صوت مايك ميكروفون نداء حساسية معاك اختصار كيبورد") && (
            <section className={`p-5 rounded-[22px] border space-y-4 ${card}`}>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 font-extrabold text-sm">
                  <Mic className="w-4 h-4 text-accent" aria-hidden="true" />
                  الصوت والنداء («{settings.wake_word}» ← «{settings.wake_cue_text}»)
                </div>
                <button
                  onClick={async () => {
                    await fetch(`${API_BASE}/audio/refresh-devices`, { method: "POST" });
                    await onRefresh();
                  }}
                  className="px-3 py-1.5 rounded-xl chip-neutral text-xs font-bold inline-flex items-center gap-1"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  تحديث المايك الافتراضي
                </button>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                <div className="p-4 rounded-2xl glass-subtle border border-current/10 space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="font-bold inline-flex items-center gap-1.5">
                      <Mic className="w-3.5 h-3.5 text-accent" /> {audioDevices.input_name}
                    </span>
                    <span
                      className={`px-2.5 py-0.5 rounded-full text-[10.5px] font-bold ${
                        micPct >= thresholdPct ? "bg-emerald-500 text-white" : "chip-neutral opacity-80"
                      }`}
                    >
                      {micPct >= thresholdPct ? "صوت واضح ✓" : "Quiet · في الانتظار"}
                    </span>
                  </div>
                  <div className="text-[11px] opacity-75 flex items-center gap-1.5">
                    <Volume2 className="w-3.5 h-3.5 text-emerald-500" /> السماعة: {audioDevices.output_name}
                  </div>
                  <div>
                    <div className="flex justify-between text-[10.5px] opacity-75 mb-1.5">
                      <span>اختبار المايك الحي ({micPct}%)</span>
                      <span>حد الالتقاط ({thresholdPct}%)</span>
                    </div>
                    <div className="relative h-2.5 w-full rounded-full bg-white/10 overflow-hidden">
                      <div
                        className="h-full rounded-full transition-all duration-75"
                        style={{
                          width: `${micPct}%`,
                          background: "linear-gradient(90deg, #ff5e00 0%, #fbbf24 100%)",
                          boxShadow: "0 0 10px rgba(255,115,0,0.5)",
                        }}
                      />
                      <div
                        aria-hidden="true"
                        className="absolute top-0 bottom-0 w-0.5 border-r-2 border-dashed border-amber-300"
                        style={{ left: `${thresholdPct}%` }}
                      />
                    </div>
                  </div>
                </div>

                <div className="space-y-3">
                  <div>
                    <label className="flex justify-between font-semibold mb-1">
                      <span>مستوى صوت سوني (Volume)</span>
                      <span className="font-mono text-accent">{settings.tts_volume ?? 100}%</span>
                    </label>
                    <input
                      type="range"
                      min="30"
                      max="140"
                      step="5"
                      value={settings.tts_volume ?? 100}
                      onChange={(e) => onUpdateSettings({ tts_volume: parseInt(e.target.value, 10) })}
                      style={sliderBg((((settings.tts_volume ?? 100) - 30) / 110) * 100)}
                      className="w-full soony-range"
                    />
                  </div>
                  <div>
                    <label className="flex justify-between font-semibold mb-1">
                      <span>قوة المايك (Mic Gain)</span>
                      <span className="font-mono text-accent">{(settings.mic_gain ?? 1.6).toFixed(1)}x</span>
                    </label>
                    <input
                      type="range"
                      min="0.6"
                      max="3.0"
                      step="0.1"
                      value={settings.mic_gain ?? 1.6}
                      onChange={(e) => onUpdateSettings({ mic_gain: parseFloat(e.target.value) })}
                      style={sliderBg((((settings.mic_gain ?? 1.6) - 0.6) / 2.4) * 100)}
                      className="w-full soony-range"
                    />
                  </div>
                  <div>
                    <label className="flex justify-between font-semibold mb-1">
                      <span>حساسية النداء الصوتي</span>
                      <span className="font-mono text-accent">{Math.round((settings.wake_sensitivity ?? 0.72) * 100)}%</span>
                    </label>
                    <input
                      type="range"
                      min="0.2"
                      max="0.95"
                      step="0.05"
                      value={settings.wake_sensitivity ?? 0.72}
                      onChange={(e) => onUpdateSettings({ wake_sensitivity: parseFloat(e.target.value) })}
                      style={sliderBg((((settings.wake_sensitivity ?? 0.72) - 0.2) / 0.75) * 100)}
                      className="w-full soony-range"
                    />
                  </div>
                  <div>
                    <label className="flex justify-between font-semibold mb-1">
                      <span>مهلة المتابعة قبل سؤال المساعدة</span>
                      <span className="font-mono text-accent">{settings.continuous_window_sec ?? 30} ث</span>
                    </label>
                    <input
                      type="range"
                      min="10"
                      max="60"
                      step="5"
                      value={settings.continuous_window_sec ?? 30}
                      onChange={(e) => onUpdateSettings({ continuous_window_sec: parseInt(e.target.value, 10) })}
                      style={sliderBg((((settings.continuous_window_sec ?? 30) - 10) / 50) * 100)}
                      className="w-full soony-range"
                    />
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                <div>
                  <label className="block font-semibold mb-1">صوت وشخصية سوني:</label>
                  <select
                    aria-label="جنس وشخصية الصوت"
                    value={settings.voice_gender || "female"}
                    onChange={(e) => {
                      const g = e.target.value as "female" | "male";
                      onUpdateSettings({
                        voice_gender: g,
                        gemini_tts_voice: g === "female" ? "Leda" : "Kore",
                        tts_voice: g === "female" ? "ar-EG-SalmaNeural" : "ar-EG-ShakirNeural",
                        piper_voice_id: g === "female" ? "arabic-female" : "arabic-kareem",
                      });
                    }}
                    className={`w-full px-3 py-2 rounded-xl border ${inputCls}`}
                  >
                    <option value="female">صوت بنت مصرية (الافتراضي)</option>
                    <option value="male">صوت شاب مصري</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold mb-1">محرك الصوت الطبيعي (TTS):</label>
                  <select
                    aria-label="محرك الصوت"
                    value={settings.tts_engine || "auto"}
                    onChange={(e) => onUpdateSettings({ tts_engine: e.target.value as any })}
                    className={`w-full px-3 py-2 rounded-xl border ${inputCls}`}
                  >
                    <option value="auto">تلقائي ذكي (Gemini بنت مصرية ← Salma ← Piper أوفلاين)</option>
                    <option value="gemini">Gemini Natural (أفضل نطق مصري طبيعي)</option>
                    <option value="edge">Microsoft Edge (ar-EG-SalmaNeural)</option>
                    <option value="piper">Piper Arabic Open-Source (محلي بدون نت)</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold mb-1">نبرة الصوت الطبيعي (Gemini TTS):</label>
                  <select
                    aria-label="نبرة صوت سوني"
                    value={settings.gemini_tts_voice || "Leda"}
                    onChange={(e) => onUpdateSettings({ gemini_tts_voice: e.target.value })}
                    className={`w-full px-3 py-2 rounded-xl border ${inputCls}`}
                  >
                    <option value="Leda">Leda — صوت بنت رقيقة ناعمة وحماسيّة بنطق مصري طبيعي (افتراضي ★)</option>
                    <option value="Sulafat">Sulafat — بنت قاهرية دافية وإنسانية</option>
                    <option value="Autonoe">Autonoe — حيوية ومبتسمة وعفوية جداً</option>
                    <option value="Laomedeia">Laomedeia — رايقة ولطيفة بحوار طبيعي</option>
                    <option value="Despina">Despina — صوت عذب وسلس في العربي والإنجليزي</option>
                    <option value="Pulcherrima">Pulcherrima — ناعمة وهادية في الكلام</option>
                    <option value="Vindemiatrix">Vindemiatrix — رقيقة ومتزنة بدفء</option>
                    <option value="Zephyr">Zephyr — مشرقة وسريعة البديهة</option>
                    <option value="Aoede">Aoede — معبّرة وواثقة</option>
                    <option value="Kore">Kore — متزنة رسمية</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold mb-1">أسلوب وتفاعل الصوت (Style & Energy):</label>
                  <select
                    aria-label="أسلوب وتفاعل الصوت"
                    value={settings.voice_style || "soft-lively"}
                    onChange={(e) => onUpdateSettings({ voice_style: e.target.value as any })}
                    className={`w-full px-3 py-2 rounded-xl border ${inputCls}`}
                  >
                    <option value="soft-lively">رقيق ناعم وحيوي متفاعل (افتراضي ★)</option>
                    <option value="enthusiastic">حماسي ونشيط ومبهج</option>
                    <option value="calm-soft">هادي ناعم ومريح</option>
                    <option value="natural">طبيعي عفوي بدون تكلف</option>
                  </select>
                </div>
              </div>

              {/* Instant Live Voice Test Bar */}
              <div className="p-3 rounded-xl glass-subtle border border-accent/25 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex items-center gap-2">
                  <Volume2 className="w-4 h-4 text-accent" aria-hidden="true" />
                  <span className="font-bold">تجربة صوت سوني المصري الرقيق الحيوي دلوقتي</span>
                  {voiceTestMsg && <span className="text-[11px] opacity-80">{voiceTestMsg}</span>}
                </div>
                <button
                  type="button"
                  disabled={testingVoice}
                  onClick={async () => {
                    setTestingVoice(true);
                    setVoiceTestMsg("سوني بتتكلم دلوقتي...");
                    try {
                      const r = await fetch(`${API_BASE}/audio/test-voice`, {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({}),
                      });
                      const d = await r.json();
                      setVoiceTestMsg(d?.ok ? `✓ شغال (${d.voice} · ${d.style})` : "تعذر تشغيل عينة الصوت");
                    } catch {
                      setVoiceTestMsg("تأكد من تشغيل السيرفر ومفتاح Gemini");
                    } finally {
                      setTestingVoice(false);
                    }
                  }}
                  className="px-4 py-1.5 rounded-xl btn-accent font-bold disabled:opacity-50"
                >
                  {testingVoice ? "جاري النطق..." : "جرّب صوت سوني دلوقتي"}
                </button>
              </div>

              {/* Open-Source Local Human Arabic Voice (Piper ONNX) */}
              <div className="p-3.5 rounded-xl glass-subtle border border-current/10 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex items-center gap-2">
                  <span className="font-bold">الصوت البشري المفتوح المصدر (Piper ONNX):</span>
                  <select
                    aria-label="اختيار صوت Piper المحلي"
                    value={settings.piper_voice_id || "arabic-female"}
                    onChange={(e) => onUpdateSettings({ piper_voice_id: e.target.value })}
                    className={`px-2.5 py-1.5 rounded-lg border ${inputCls}`}
                  >
                    <option value="arabic-female">صوت نسائي بشري عربي (Emirati/Arabic)</option>
                    <option value="arabic-kareem">صوت رجالي بشري عربي (Kareem)</option>
                  </select>
                </div>
                <div className="flex items-center gap-2">
                  {piperMsg && <span className="text-[11px] opacity-80">{piperMsg}</span>}
                  <button
                    type="button"
                    disabled={downloadingPiper}
                    onClick={async () => {
                      setDownloadingPiper(true);
                      setPiperMsg("جاري تنزيل نموذج الصوت البشري المحلي...");
                      try {
                        const r = await fetch(`${API_BASE}/audio/download-piper-voice`, {
                          method: "POST",
                          headers: { "Content-Type": "application/json" },
                          body: JSON.stringify({ voice_id: settings.piper_voice_id || "arabic-female" }),
                        });
                        const d = await r.json();
                        setPiperMsg(d?.ok ? "تم تجهيز الصوت البشري المحلي بنجاح ✓" : "تعذر التنزيل، تأكد من الاتصال");
                        await onRefresh();
                      } catch {
                        setPiperMsg("تعذر الاتصال بالسيرفر");
                      } finally {
                        setDownloadingPiper(false);
                      }
                    }}
                    className="px-3 py-1.5 rounded-xl border pill-accent font-bold hover:brightness-110 disabled:opacity-50"
                  >
                    {downloadingPiper ? "جاري التنزيل..." : "تنزيل الصوت البشري المحلي (Piper)"}
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                <div>
                  <label className="block font-semibold mb-1">التعرف الصوتي المحلي الأوفلاين (Faster-Whisper):</label>
                  <div className="flex items-center gap-2">
                    <select
                      aria-label="نموذج Whisper المحلي"
                      value={settings.offline_stt_model || "base"}
                      onChange={(e) => onUpdateSettings({ offline_stt_model: e.target.value })}
                      className={`flex-1 px-3 py-2 rounded-xl border ${inputCls}`}
                    >
                      <option value="base">Base (عربي + إنجليزي سريع وخفيف - موصى به)</option>
                      <option value="small">Small (دقة أعلى للعامية أوفلاين)</option>
                      <option value="tiny">Tiny (أسرع وأخف ذاكرة)</option>
                      <option value="off">تعطيل (الاعتماد على Gemini / Groq / Vosk فقط)</option>
                    </select>
                    <button
                      type="button"
                      disabled={downloadingWhisper || settings.offline_stt_model === "off"}
                      onClick={async () => {
                        setDownloadingWhisper(true);
                        setWhisperMsg("جاري تنزيل نموذج Whisper المحلي...");
                        try {
                          const r = await fetch(`${API_BASE}/audio/download-whisper-model`, {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ model_id: settings.offline_stt_model || "base" }),
                          });
                          const d = await r.json();
                          setWhisperMsg(d?.message || (d?.ok ? "تم التحميل ✓" : "تعذر التحميل"));
                        } catch {
                          setWhisperMsg("تعذر الاتصال بالسيرفر");
                        } finally {
                          setDownloadingWhisper(false);
                        }
                      }}
                      className="px-3 py-2 rounded-xl border pill-accent font-bold shrink-0 hover:brightness-110 disabled:opacity-50"
                    >
                      {downloadingWhisper ? "جاري..." : "تنزيل"}
                    </button>
                  </div>
                  {whisperMsg && <div className="text-[10.5px] opacity-80 mt-1">{whisperMsg}</div>}
                </div>
                <div>
                  <label className="block font-semibold mb-1">شكل سوني (الشكل البرتقالي الافتراضي / VRM مخصص):</label>
                  <div className="flex items-center gap-2">
                    <input
                      value={settings.avatar_model_url ?? ""}
                      onChange={(e) => onUpdateSettings({ avatar_model_url: e.target.value })}
                      placeholder="فارغ = شكل سوني البرتقالي (أو ./assets/soony.vrm)"
                      className={`flex-1 px-3 py-2 rounded-xl border ${inputCls}`}
                    />
                    <button
                      type="button"
                      onClick={() =>
                        onUpdateSettings({
                          avatar_model_url: settings.avatar_model_url ? "" : "./assets/soony.vrm",
                        })
                      }
                      className="px-3 py-2 rounded-xl border pill-accent font-bold shrink-0 hover:brightness-110"
                    >
                      {settings.avatar_model_url ? "رجّع الشكل البرتقالي" : "VRM بشري"}
                    </button>
                  </div>
                </div>
              </div>

              {/* Personalized Custom Wake-Word Enrollment */}
              <div className="p-3.5 rounded-xl glass-subtle border border-current/10 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div>
                  <div className="font-bold">تدريب النداء الصوتي بصوتك لكلمة «سوني»</div>
                  <div className="text-[11px] opacity-70">
                    سجّل نطقك لـ «سوني» (1.7 ثانية) عشان تلقط صوتك بسرعة ودقة أعلى.
                  </div>
                  {wakeEnrollMsg && <div className="text-[11px] text-accent font-semibold mt-0.5">{wakeEnrollMsg}</div>}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={enrollingWake}
                    onClick={async () => {
                      setEnrollingWake(true);
                      setWakeEnrollMsg("قول «سوني» بصوتك الطبيعي دلوقتي (1.7 ث)...");
                      try {
                        const r = await fetch(`${API_BASE}/voice/enroll-wake`, { method: "POST" });
                        const d = await r.json();
                        setWakeEnrollMsg(d?.message || "تم حفظ البصمة ✓");
                        await onRefresh();
                      } catch {
                        setWakeEnrollMsg("تعذر التسجيل حالياً");
                      } finally {
                        setEnrollingWake(false);
                      }
                    }}
                    className="px-3 py-1.5 rounded-xl btn-accent font-bold disabled:opacity-50"
                  >
                    {enrollingWake ? "بسمعك..." : "سجّل «سوني» بصوتك"}
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      await fetch(`${API_BASE}/voice/enroll-wake`, { method: "DELETE" });
                      setWakeEnrollMsg("تم مسح البصمات المخصصة.");
                      await onRefresh();
                    }}
                    className="px-2.5 py-1.5 rounded-xl chip-neutral font-bold"
                  >
                    مسح
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
                <div className="p-2.5 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.auto_gain_control !== false}
                    onChange={(v) => onUpdateSettings({ auto_gain_control: v })}
                    label="تضخيم تلقائي (AGC)"
                  />
                </div>
                <div className="p-2.5 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.noisy_room_mode}
                    onChange={(v) => onUpdateSettings({ noisy_room_mode: v })}
                    label="وضع الغرفة الصاخبة"
                  />
                </div>
                <div className="p-2.5 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.barge_in_enabled}
                    onChange={(v) => onUpdateSettings({ barge_in_enabled: v })}
                    label="المقاطعة أثناء الكلام"
                  />
                </div>
                <div className="p-2.5 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.voice_reply_enabled}
                    onChange={(v) => onUpdateSettings({ voice_reply_enabled: v })}
                    label="الرد الصوتي التلقائي"
                  />
                </div>
              </div>

              <div className="flex justify-end">
                <button
                  onClick={() => fetch(`${API_BASE}/voice/test-cue`, { method: "POST" })}
                  className="px-3.5 py-1.5 rounded-xl border pill-accent text-xs font-bold hover:brightness-110"
                >
                  اختبار نطق «{settings.wake_cue_text}»
                </button>
              </div>

              {/* Hotkeys */}
              <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5 text-xs pt-3 border-t border-current/10">
                {(
                  [
                    { k: "toggle_window", label: "فتح/إخفاء سوني" },
                    { k: "wake", label: "اختصار النداء" },
                    { k: "silent_ask", label: "السؤال الصامت" },
                    { k: "incognito", label: "الوضع الخفي" },
                    { k: "mute_mic", label: "كتم المايك" },
                    { k: "gaming_mode", label: "وضع اللعب" },
                  ] as const
                ).map((h) => (
                  <div key={h.k}>
                    <label className="block opacity-75 mb-1 font-semibold">{h.label}</label>
                    <input
                      value={(settings.hotkeys as Record<string, string> | undefined)?.[h.k] || ""}
                      onChange={(e) =>
                        onUpdateSettings({
                          hotkeys: { ...(settings.hotkeys || {}), [h.k]: e.target.value } as any,
                        })
                      }
                      className={`w-full px-3 py-1.5 rounded-xl border font-mono outline-none ${inputCls}`}
                    />
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* 5. GAMING MODE HUD SETTINGS */}
          {showSection("gaming", "وضع اللعب hud العاب لعبة موضع شفافية مؤقت") && (
            <section className={`p-5 rounded-[22px] border space-y-4 ${card}`}>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 font-extrabold text-sm">
                  <Gamepad2 className="w-4 h-4 text-emerald-500" aria-hidden="true" />
                  وضع اللعب والزاوية العائمة (Corner HUD)
                </div>
                <button
                  onClick={() => onUpdateSettings({ gaming_mode: !settings.gaming_mode })}
                  className={`px-3.5 py-1.5 rounded-xl text-xs font-bold transition-colors ${
                    settings.gaming_mode ? "bg-emerald-600 text-white" : "chip-neutral"
                  }`}
                >
                  {settings.gaming_mode ? "إيقاف وضع اللعب" : "تفعيل وضع اللعب الآن"}
                </button>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs items-center">
                <div>
                  <label className="block font-semibold mb-1">مكان شارة اللعب (HUD Position)</label>
                  <select
                    value={settings.hud_position || "top-left"}
                    onChange={(e) => onUpdateSettings({ hud_position: e.target.value as any })}
                    className={`w-full px-3 py-2 rounded-xl border ${inputCls}`}
                  >
                    <option value="top-left">أعلى اليسار (Top-Left)</option>
                    <option value="top-right">أعلى اليمين (Top-Right)</option>
                  </select>
                </div>
                <div>
                  <label className="flex justify-between font-semibold mb-1.5">
                    <span>شفافية شارة اللعب</span>
                    <span className="font-mono text-accent">{Math.round((settings.hud_opacity ?? 0.85) * 100)}%</span>
                  </label>
                  <input
                    type="range"
                    min="0.45"
                    max="1.0"
                    step="0.05"
                    value={settings.hud_opacity ?? 0.85}
                    onChange={(e) => onUpdateSettings({ hud_opacity: parseFloat(e.target.value) })}
                    style={sliderBg((((settings.hud_opacity ?? 0.85) - 0.45) / 0.55) * 100)}
                    className="w-full soony-range mt-1.5"
                  />
                </div>
                <div className="space-y-2">
                  <div className="p-2.5 rounded-xl glass-subtle">
                    <ToggleSwitch
                      checked={settings.auto_detect_gaming !== false}
                      onChange={(v) => onUpdateSettings({ auto_detect_gaming: v })}
                      label="اكتشاف الألعاب تلقائياً"
                      accentColor="emerald"
                    />
                  </div>
                  <div className="p-2.5 rounded-xl glass-subtle">
                    <ToggleSwitch
                      checked={settings.show_gaming_timer !== false}
                      onChange={(v) => onUpdateSettings({ show_gaming_timer: v })}
                      label="عرض مؤقت الجلسة على HUD"
                      accentColor="emerald"
                    />
                  </div>
                </div>
              </div>
            </section>
          )}

          {/* 6. PRIVACY BLACKLIST, ALLOWED FOLDERS & AGENT PERMISSIONS */}
          {showSection("privacy", "خصوصية حظر بنوك باسورد مجلدات وكيل استباقي أذونات") && (
            <section className={`p-5 rounded-[22px] border space-y-4 ${card}`}>
              <div className="flex items-center gap-2 font-extrabold text-sm">
                <Shield className="w-4 h-4 text-emerald-500" aria-hidden="true" />
                الإدراك والخصوصية والمجلدات المسموح بها
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                <div className="p-3 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.activity_tracking_enabled !== false}
                    onChange={(v) => onUpdateSettings({ activity_tracking_enabled: v })}
                    label="تتبع النشاط المحلي (30 يوماً)"
                    accentColor="emerald"
                  />
                </div>
                <div className="p-3 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.auto_memory_extraction !== false}
                    onChange={(v) => onUpdateSettings({ auto_memory_extraction: v })}
                    label="استخراج الذكريات تلقائياً"
                    accentColor="emerald"
                  />
                </div>
                <div className="p-3 rounded-xl glass-subtle">
                  <ToggleSwitch
                    checked={settings.hover_lookup_enabled !== false}
                    onChange={(v) => onUpdateSettings({ hover_lookup_enabled: v })}
                    label="شرح ما تحت المؤشر (Hover)"
                    accentColor="emerald"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                <div className="flex items-center gap-2">
                  <Monitor className="w-4 h-4 text-accent shrink-0" />
                  <select
                    aria-label="مستوى تحكم الوكيل في الجهاز"
                    value={settings.agent_confirm_mode || "ask_important"}
                    onChange={(e) => onUpdateSettings({ agent_confirm_mode: e.target.value as any })}
                    className={`flex-1 px-3 py-2 rounded-xl border ${inputCls}`}
                  >
                    <option value="ask_important">اسألني في الحاجات المهمة (Enter/Esc)</option>
                    <option value="full_with_destructive_confirm">تحكم أوسع (مع تأكيد الحساس)</option>
                    <option value="full_autonomous">تحكم كامل ومباشر بالكمبيوتر والملفات والويندوز</option>
                  </select>
                </div>
                <div className="flex items-center gap-2">
                  <span className="shrink-0 font-semibold">إخراج الاقتراحات:</span>
                  <select
                    aria-label="وضع الإخراج الاستباقي"
                    value={settings.proactive_output_mode || "toast"}
                    onChange={(e) => onUpdateSettings({ proactive_output_mode: e.target.value as any })}
                    className={`flex-1 px-3 py-2 rounded-xl border ${inputCls}`}
                  >
                    <option value="toast">إشعار بصري (Toast)</option>
                    <option value="voice">نطق صوتي + إشعار</option>
                    <option value="silent">سجل صامت في الخلفية</option>
                  </select>
                </div>
              </div>

              {/* Blacklist */}
              <div className="space-y-2 pt-2 border-t border-current/10">
                <div className="text-xs font-bold">قائمة الاستثناء التلقائية للخصوصية:</div>
                <div className="flex flex-wrap gap-1.5">
                  {settings.privacy_blacklist.map((item) => (
                    <span
                      key={item}
                      className="px-2.5 py-1 rounded-full text-xs font-semibold inline-flex items-center gap-1.5 bg-emerald-500/15 text-emerald-400"
                    >
                      {item}
                      <button
                        onClick={() =>
                          onUpdateSettings({
                            privacy_blacklist: settings.privacy_blacklist.filter((x) => x !== item),
                          })
                        }
                        aria-label={`إزالة ${item} من قائمة الاستثناء`}
                        className="hover:text-rose-500 px-0.5"
                      >
                        ×
                      </button>
                    </span>
                  ))}
                </div>
                <div className="flex gap-2 max-w-md text-xs">
                  <input
                    value={blacklistInput}
                    onChange={(e) => setBlacklistInput(e.target.value)}
                    placeholder="أضف كلمة أو برنامج..."
                    className={`flex-1 px-3.5 py-1.5 rounded-xl border outline-none ${inputCls}`}
                  />
                  <button
                    onClick={() => {
                      const v = blacklistInput.trim();
                      if (v && !settings.privacy_blacklist.includes(v)) {
                        onUpdateSettings({ privacy_blacklist: [...settings.privacy_blacklist, v] });
                        setBlacklistInput("");
                      }
                    }}
                    className="px-4 py-1.5 rounded-xl bg-emerald-600 text-white font-bold"
                  >
                    إضافة
                  </button>
                </div>
              </div>

              {/* Allowed Directories */}
              <div className="pt-3 border-t border-current/10 space-y-2">
                <div className="font-bold text-xs">المجلدات المسموح للوكيل الوصول لها:</div>
                <div className="flex flex-wrap gap-1.5">
                  {(settings.allowed_directories || []).map((dir) => (
                    <span
                      key={dir}
                      className="px-2.5 py-1 rounded-full text-xs font-mono font-semibold inline-flex items-center gap-1.5 pill-accent border"
                    >
                      {dir}
                      <button
                        onClick={() =>
                          onUpdateSettings({
                            allowed_directories: (settings.allowed_directories || []).filter((x) => x !== dir),
                          })
                        }
                        aria-label={`إزالة المجلد ${dir}`}
                        className="hover:text-rose-500 px-0.5"
                      >
                        ×
                      </button>
                    </span>
                  ))}
                </div>
                <div className="flex gap-2 max-w-md text-xs">
                  <input
                    value={allowedDirInput}
                    onChange={(e) => setAllowedDirInput(e.target.value)}
                    placeholder="أضف مسار مجلد مسموح..."
                    className={`flex-1 px-3.5 py-1.5 rounded-xl border font-mono outline-none ${inputCls}`}
                  />
                  <button
                    onClick={() => {
                      const v = allowedDirInput.trim();
                      const cur = settings.allowed_directories || [];
                      if (v && !cur.includes(v)) {
                        onUpdateSettings({ allowed_directories: [...cur, v] });
                        setAllowedDirInput("");
                      }
                    }}
                    className="px-4 py-1.5 rounded-xl btn-accent font-bold"
                  >
                    إضافة مسار
                  </button>
                </div>
              </div>
            </section>
          )}

          {/* ABOUT SOONY & LICENSE ACTIVATION */}
          {showSection("about", "حول التطبيق اصدار تحديث مفتوح المصدر ترخيص تفعيل كود license ip حماية mo7amed3dl") && (
            <section className={`p-8 rounded-[24px] border flex flex-col items-center justify-center text-center gap-4 ${card}`}>
              <div className="relative w-36 h-36 flex items-center justify-center">
                <span aria-hidden="true" className="absolute inset-0 rounded-full border border-[#ff8c24]/18" />
                <span aria-hidden="true" className="absolute inset-4 rounded-full border border-[#ff8c24]/28" />
                <span
                  aria-hidden="true"
                  className="absolute inset-8 rounded-full"
                  style={{ background: "radial-gradient(circle, rgba(255,115,20,0.32) 0%, transparent 72%)" }}
                />
                <img
                  src={soonyOrbImg}
                  alt=""
                  draggable={false}
                  className="relative z-10 w-16 h-16 object-contain drop-shadow-[0_0_24px_rgba(255,105,0,0.65)]"
                />
              </div>

              <div className="space-y-1">
                <div className="font-editorial italic font-bold text-3xl tracking-tight">Soony Ai</div>
                <div className="text-xs opacity-70">
                  الإصدار {updateInfo?.current_version || effectiveLicense?.version || "1.4.7"} · win32 x64 · ويندوز
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-center gap-2.5 pt-1 text-xs">
                <button
                  type="button"
                  disabled={checkingUpdates}
                  onClick={handleCheckUpdates}
                  className="px-5 py-2.5 rounded-full btn-accent font-extrabold inline-flex items-center gap-2 shadow disabled:opacity-50"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${checkingUpdates ? "animate-spin" : ""}`} aria-hidden="true" />
                  {checkingUpdates ? "جاري فحص التحديثات..." : "التحقق من التحديثات"}
                </button>
                <button
                  type="button"
                  disabled={scanningApps}
                  onClick={async () => {
                    setScanningApps(true);
                    try {
                      const [scanRes, statsRes] = await Promise.all([
                        fetch(`${API_BASE}/apps/scan`, { method: "POST" }),
                        fetch(`${API_BASE}/db/stats`),
                      ]);
                      if (scanRes && scanRes.ok) {
                        const sd = await scanRes.json();
                        if (typeof sd?.total === "number") setAppsTotal(sd.total);
                      }
                      if (statsRes && statsRes.ok) {
                        const dbd = await statsRes.json();
                        setDbStats(dbd);
                      }
                    } catch {
                      // ignore offline
                    }
                    setScanningApps(false);
                  }}
                  className="px-4 py-2.5 rounded-full chip-neutral font-bold inline-flex items-center gap-2 hover:opacity-90 disabled:opacity-50"
                >
                  <RefreshCw className={`w-3.5 h-3.5 text-accent ${scanningApps ? "animate-spin" : ""}`} aria-hidden="true" />
                  {scanningApps ? "جاري فحص البرامج..." : "فحص البرامج المثبتة"}
                </button>
                <span className="px-5 py-2.5 rounded-full chip-neutral font-bold inline-flex items-center gap-2">
                  <Globe className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                  مساعد محلي مفتوح المصدر (&lt; 1 GB RAM)
                </span>
              </div>

              {(updateInfo || updateError) && (
                <div className="w-full max-w-xl p-3.5 rounded-2xl border border-white/15 bg-black/20 flex flex-wrap items-center justify-between gap-2 text-xs text-right">
                  {updateInfo ? (
                    <>
                      <div className="flex items-center gap-2">
                        <span
                          className={`px-3 py-1 rounded-full font-extrabold ${
                            updateInfo.update_available
                              ? "bg-amber-500/20 text-amber-300 border border-amber-400/40"
                              : "bg-emerald-500/20 text-emerald-300 border border-emerald-400/40"
                          }`}
                        >
                          {updateInfo.update_available
                            ? `أحدث إصدار متاح: v${updateInfo.latest_version}`
                            : "أنت على أحدث إصدار"}
                        </span>
                        <span className="opacity-80">{updateInfo.message}</span>
                      </div>
                      {updateInfo.release_url && (
                        <a
                          href={updateInfo.release_url}
                          target="_blank"
                          rel="noreferrer"
                          className="px-3 py-1.5 rounded-full btn-accent font-bold inline-flex items-center gap-1.5"
                        >
                          <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
                          صفحة الإصدار على GitHub
                        </a>
                      )}
                    </>
                  ) : (
                    <span className="text-amber-300 font-semibold">{updateError}</span>
                  )}
                </div>
              )}

              {(appsTotal !== null || dbStats) && (
                <div className="flex flex-wrap items-center justify-center gap-2 text-[11px] opacity-80">
                  {appsTotal !== null && (
                    <span className="px-3 py-1 rounded-full chip-neutral font-bold">
                      برامج الجهاز المفهرسة: {appsTotal}
                    </span>
                  )}
                  {dbStats && (
                    <span className="px-3 py-1 rounded-full chip-neutral font-bold">
                      محرك FTS5: {dbStats.fts5_enabled ? "مفعل" : "متاح"} · ذاكرة {dbStats.memories ?? 0}
                    </span>
                  )}
                </div>
              )}

              {/* License Activation & Status Card */}
              <div
                className={`w-full max-w-2xl p-5 rounded-2xl border text-right space-y-3.5 ${
                  isDark ? "border-white/15 bg-black/25" : "border-slate-200 bg-white/75"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-extrabold text-sm">
                    {effectiveLicense?.app_locked ? (
                      <Lock className="w-4 h-4 text-rose-400" aria-hidden="true" />
                    ) : (
                      <KeyRound className="w-4 h-4 text-accent" aria-hidden="true" />
                    )}
                    <span>التفعيل والترخيص - 50 كود / IP واحد</span>
                  </div>
                  <span
                    className={`px-3 py-1 rounded-full text-[11px] font-bold border ${
                      effectiveLicense?.app_locked
                        ? "bg-rose-500/15 border-rose-500/35 text-rose-400"
                        : effectiveLicense?.activated
                        ? "bg-emerald-500/15 border-emerald-500/35 text-emerald-400"
                        : "bg-amber-500/15 border-amber-500/35 text-amber-400"
                    }`}
                  >
                    {effectiveLicense?.app_locked
                      ? "مقفل (@mo7amed3dl)"
                      : effectiveLicense?.activated
                      ? "مفعّل على هذا الجهاز ✓"
                      : "يحتاج تفعيل"}
                  </span>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px]">
                  <div className="p-2.5 rounded-xl glass-subtle border border-white/10">
                    <div className="opacity-65">IP الجهاز الحالي</div>
                    <div className="font-mono font-bold mt-0.5" dir="ltr">
                      {effectiveLicense?.current_ip || "—"}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-xl glass-subtle border border-white/10">
                    <div className="opacity-65">IP المسجّل بالكود</div>
                    <div className="font-mono font-bold mt-0.5" dir="ltr">
                      {effectiveLicense?.bound_ip || "غير مربوط"}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-xl glass-subtle border border-white/10">
                    <div className="opacity-65">الكود النشط</div>
                    <div className="font-mono font-bold mt-0.5" dir="ltr">
                      {effectiveLicense?.activated_code || "—"}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-xl glass-subtle border border-white/10">
                    <div className="opacity-65">محاولات المخالفة</div>
                    <div className="font-mono font-bold mt-0.5" dir="ltr">
                      {effectiveLicense?.mismatch_attempts ?? 0} / 3 ({effectiveLicense?.total_codes ?? 50} كود)
                    </div>
                  </div>
                </div>

                <form onSubmit={handleActivateLicense} className="flex flex-wrap items-center gap-2 text-xs">
                  <input
                    value={licenseCodeInput}
                    onChange={(e) => setLicenseCodeInput(normalizeLicenseCode(e.target.value))}
                    maxLength={8}
                    dir="ltr"
                    spellCheck={false}
                    aria-label="كود التفعيل اليدوي"
                    placeholder="أدخل كود 8 حروف (مثال: AB34CD56)"
                    className={`flex-1 min-w-[200px] px-3.5 py-2 rounded-xl border font-mono font-bold tracking-widest uppercase outline-none ${inputCls}`}
                  />
                  <button
                    type="submit"
                    disabled={activatingLicense || licenseCodeInput.length !== 8}
                    className="px-5 py-2 rounded-xl btn-accent font-extrabold inline-flex items-center gap-1.5 disabled:opacity-50"
                  >
                    <KeyRound className="w-3.5 h-3.5" aria-hidden="true" />
                    {activatingLicense ? "جاري التفعيل..." : "تفعيل الكود"}
                  </button>
                </form>

                {licenseFeedback && (
                  <div
                    className={`p-3 rounded-xl border text-xs flex items-start gap-2 ${
                      licenseFeedback.ok && licenseFeedback.activated
                        ? "bg-emerald-500/15 border-emerald-500/35 text-emerald-300"
                        : "bg-amber-500/15 border-amber-500/35 text-amber-200"
                    }`}
                  >
                    {licenseFeedback.ok ? (
                      <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
                    ) : (
                      <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
                    )}
                    <div className="space-y-0.5">
                      <div>{licenseFeedback.message}</div>
                      {(licenseFeedback.whatsapp || (licenseFeedback.attempt ?? 0) >= 2) && (
                        <div className="opacity-85">
                          واتساب الدعم للمراجعة:{" "}
                          <span className="font-mono font-bold" dir="ltr">
                            {licenseFeedback.whatsapp || "@mo7amed3dl"}
                          </span>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>

              <p className="text-[11px] opacity-55 max-w-md pt-1">
                حول التطبيق (About Soony) · كل بياناتك وذاكرتك محفوظة محلياً بأمان
              </p>
            </section>
          )}

          {showSection("ai", "سحابة قاعدة البيانات الموحدة التعلم الذاتي جيت هاب github cloud db sync outbox self learning") && (
            <section className={`${card} p-6 space-y-5`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-extrabold text-sm">
                  <Database className="w-4 h-4 text-accent" aria-hidden="true" />
                  قاعدة البيانات الموحدة الأونلاين + التعلم الذاتي من GitHub (60+ دقيقة يومياً)
                </div>
                <button
                  type="button"
                  onClick={() => void loadCloudLearningGit()}
                  className="px-3 py-1 rounded-full chip-neutral text-[11px] font-bold inline-flex items-center gap-1"
                >
                  <RefreshCw className="w-3 h-3" aria-hidden="true" />
                  تحديث الحالة
                </button>
              </div>

              {/* 1. Unified Central Online DB Sync */}
              <div className={`p-4 rounded-2xl border space-y-3 ${isDark ? "border-white/10 bg-black/20" : "border-slate-200 bg-white/60"}`}>
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-bold">
                  <span className="inline-flex items-center gap-1.5">
                    <Cloud className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                    ربط كل نسخ Soony بقاعدة بيانات سحابية واحدة
                  </span>
                  <span className="text-[11px] opacity-75">
                    معرّف النسخة: {cloudStatus?.device_id || "محلي"} · في طابور Outbox: {cloudStatus?.pending_count ?? 0} · مرفوع: {cloudStatus?.synced_count ?? 0}
                  </span>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
                  <select
                    value={cloudProvider}
                    onChange={(e) => setCloudProvider(e.target.value)}
                    className={`rounded-xl px-3 py-2 border ${inputCls}`}
                    aria-label="نوع قاعدة البيانات السحابية"
                  >
                    <option value="auto">تلقائي (Supabase / PostgreSQL / HTTPS / GitHub)</option>
                    <option value="supabase">Supabase PostgREST</option>
                    <option value="postgres">PostgreSQL URI (Neon / RDS)</option>
                    <option value="http">HTTPS JSON Sync Hub</option>
                    <option value="github">GitHub Sync Repository</option>
                  </select>
                  <input
                    type="text"
                    value={cloudUrl}
                    onChange={(e) => setCloudUrl(e.target.value)}
                    placeholder={settings.cloud_db_url || "https://xxxx.supabase.co أو postgresql://..."}
                    dir="ltr"
                    className={`rounded-xl px-3 py-2 border ${inputCls}`}
                  />
                  <input
                    type="password"
                    value={cloudKey}
                    onChange={(e) => setCloudKey(e.target.value)}
                    placeholder={settings.cloud_db_key_configured ? "مفتاح API / Anon Key محفوظ (اتركه أو حدّثه)" : "Supabase Anon/Service Key أو Sync Bearer"}
                    dir="ltr"
                    className={`rounded-xl px-3 py-2 border ${inputCls}`}
                  />
                  <input
                    type="text"
                    value={cloudRepo}
                    onChange={(e) => setCloudRepo(e.target.value)}
                    placeholder="owner/soony-sync-brain (اختياري لمزامنة GitHub)"
                    dir="ltr"
                    className={`rounded-xl px-3 py-2 border ${inputCls}`}
                  />
                </div>
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <button
                    type="button"
                    disabled={syncingCloud}
                    onClick={async () => {
                      setSyncingCloud(true);
                      try {
                        const r = await fetch(`${API_BASE}/cloud-db/config`, {
                          method: "POST",
                          headers: { "Content-Type": "application/json" },
                          body: JSON.stringify({
                            provider: cloudProvider,
                            ...(cloudUrl.trim() ? { url: cloudUrl.trim() } : {}),
                            ...(cloudKey.trim() ? { key: cloudKey.trim() } : {}),
                            ...(cloudRepo.trim() ? { repo: cloudRepo.trim() } : {}),
                          }),
                        });
                        if (r.ok) {
                          const sr = await fetch(`${API_BASE}/cloud-db/sync`, { method: "POST" });
                          const sd = sr.ok ? await sr.json() : {};
                          setCloudMsg(sd?.message || (sd?.ok ? `تمت المزامنة: مرفوع ${sd.pushed ?? 0}` : sd?.status || "تم الحفظ في الطابور المحلي."));
                          await loadCloudLearningGit();
                        }
                      } catch {
                        setCloudMsg("تعذر الاتصال بالخادم الخلفي.");
                      }
                      setSyncingCloud(false);
                    }}
                    className="px-4 py-1.5 rounded-full btn-accent text-xs font-extrabold inline-flex items-center gap-1.5"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${syncingCloud ? "animate-spin" : ""}`} aria-hidden="true" />
                    حفظ ومزامنة قاعدة البيانات الآن
                  </button>
                  {cloudMsg && <span className="text-[11px] opacity-80">{cloudMsg}</span>}
                </div>
              </div>

              {/* 2. Autonomous >=60m/day Self-Learning & GitHub Explorer */}
              <div className={`p-4 rounded-2xl border space-y-3 ${isDark ? "border-white/10 bg-black/20" : "border-slate-200 bg-white/60"}`}>
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-bold">
                  <span className="inline-flex items-center gap-1.5">
                    <BookOpen className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                    التعلم الذاتي والتصفح التلقائي لـ GitHub (ساعة فأكثر يومياً)
                  </span>
                  <span className="text-[11px] opacity-80">
                    اليوم: {learningStatus?.active_minutes ?? 0} / {learningStatus?.target_minutes ?? 60} دقيقة ({learningStatus?.progress_pct ?? 0}%)
                  </span>
                </div>
                <div className="w-full h-2 rounded-full bg-white/10 overflow-hidden">
                  <div
                    className="h-full bg-[#FF4500] transition-all"
                    style={{ width: `${Math.min(100, Number(learningStatus?.progress_pct || 0))}%` }}
                  />
                </div>
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <button
                    type="button"
                    onClick={async () => {
                      await fetch(`${API_BASE}/learning/${learningStatus?.running ? "stop" : "start"}`, {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ force: true }),
                      });
                      await loadCloudLearningGit();
                    }}
                    className="px-4 py-1.5 rounded-full chip-neutral font-bold hover:opacity-90"
                  >
                    {learningStatus?.running ? "إيقاف جلسة التعلم مؤقتاً" : "تشغيل جلسة تصفح وتعلم GitHub الآن"}
                  </button>
                  <span className="text-[11px] opacity-75">
                    مستودعات محمّلة: {learningStatus?.total_learned_repos ?? reposList.length} · تعليمات ذاتية: {learningStatus?.total_directives ?? directivesList.length}
                  </span>
                </div>
                {directivesList.length > 0 && (
                  <div className="text-[11px] space-y-1 opacity-80 max-h-24 overflow-y-auto pt-1">
                    {directivesList.slice(0, 4).map((d) => (
                      <div key={d.id} className="truncate">
                        • {d.directive || d.directive_text || d.title}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* 3. GitHub Repo `soony` Sync */}
              <div className={`p-4 rounded-2xl border space-y-2 ${isDark ? "border-white/10 bg-black/20" : "border-slate-200 bg-white/60"}`}>
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-bold">
                  <span className="inline-flex items-center gap-1.5">
                    <GitBranch className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                    مستودع المشروع `soony` على GitHub
                  </span>
                  <span className="text-[11px] opacity-75" dir="ltr">
                    {gitStatus?.initialized ? `${gitStatus.branch || "main"} · dirty: ${gitStatus.dirty_count ?? 0}` : "Local Git"}
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        const r = await fetch(`${API_BASE}/git/sync`, {
                          method: "POST",
                          headers: { "Content-Type": "application/json" },
                          body: JSON.stringify({ message: "chore(soony): sync updates" }),
                        });
                        const d = await r.json();
                        setGitMsg(d?.message || "");
                        await loadCloudLearningGit();
                      } catch {
                        setGitMsg("تعذر فحص Git.");
                      }
                    }}
                    className="px-4 py-1.5 rounded-full chip-neutral font-bold hover:opacity-90"
                  >
                    حفظ ورفع آخر تعديل إلى GitHub
                  </button>
                  {gitMsg && <span className="text-[11px] opacity-80">{gitMsg}</span>}
                </div>
              </div>
            </section>
          )}
          </div>
        </div>
      </div>
    </div>
  );
}
