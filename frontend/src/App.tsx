import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bell,
  BookOpen,
  Bot,
  Check,
  Clock,
  Download,
  EyeOff,
  Gamepad2,
  HelpCircle,
  Keyboard,
  KeyRound,
  Loader2,
  Mic,
  MicOff,
  Minus,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
  WifiOff,
  X,
} from "lucide-react";
import soonyOrbImg from "../assets/soony-icon.png";
import { useSoonyStore } from "./store/useSoonyStore";
import { apiFetch, apiJson, formatArabicNumber, openExternalUrl } from "./utils/api";
import { EdgeGlowOverlay } from "./components/EdgeGlowOverlay";
import { MiniOrbOverlay } from "./components/MiniOrbOverlay";
import { SilentAskOverlay } from "./components/SilentAskOverlay";
import { ConfirmModalOverlay } from "./components/ConfirmModalOverlay";
import { CropOverlay } from "./components/CropOverlay";
import { Sidebar, isDarkTheme, isVoidTheme, type NavTab } from "./components/Sidebar";
import { HomeView } from "./components/HomeView";
import { CommandPalette } from "./components/CommandPalette";
import { ModeBriefingOverlay } from "./components/ModeBriefingOverlay";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { SoonyCharacterGuide, type GuidePageKey } from "./components/SoonyCharacterGuide";
import {
  LicenseGateOverlay,
  isStandardUppercaseDisplay,
  prepareLicenseCodeInput,
} from "./components/LicenseGateOverlay";
import { ShortcutHelpModal } from "./components/ShortcutHelpModal";
import type { AppUpdateInfo, LicenseActivateResult, LicenseStatus } from "./types";

const LightRays = lazy(() =>
  import("./components/LightRays").then((m) => ({ default: m.LightRays }))
);
const ChatView = lazy(() =>
  import("./components/ChatView").then((m) => ({ default: m.ChatView }))
);
const WorkspaceView = lazy(() =>
  import("./components/WorkspaceView").then((m) => ({ default: m.WorkspaceView }))
);
const SkillsView = lazy(() =>
  import("./components/SkillsView").then((m) => ({ default: m.SkillsView }))
);
const MemoryMapView = lazy(() =>
  import("./components/MemoryMapView").then((m) => ({ default: m.MemoryMapView }))
);
const FeatureGuideView = lazy(() =>
  import("./components/FeatureGuideView").then((m) => ({ default: m.FeatureGuideView }))
);
const LogsHealthView = lazy(() =>
  import("./components/LogsHealthView").then((m) => ({ default: m.LogsHealthView }))
);
const SettingsView = lazy(() =>
  import("./components/SettingsView").then((m) => ({ default: m.SettingsView }))
);

const NAV_TAB_ORDER: NavTab[] = [
  "home",
  "chat",
  "workspace",
  "skills",
  "memory",
  "guide",
  "logs",
  "settings",
];

function getViewParam(): string {
  const params = new URLSearchParams(window.location.search);
  return params.get("view") || "dashboard";
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!target || !(target instanceof HTMLElement)) return false;
  const tag = target.tagName.toLowerCase();
  return (
    tag === "input" ||
    tag === "textarea" ||
    tag === "select" ||
    target.isContentEditable
  );
}

function ViewLoadingFallback() {
  return (
    <div className="h-full w-full flex flex-col items-center justify-center gap-2 text-xs opacity-75">
      <Loader2 className="w-5 h-5 text-accent animate-spin" aria-hidden="true" />
      <span>جاري تحميل الشاشة...</span>
    </div>
  );
}

export default function App() {
  const view = getViewParam();
  const storeMode =
    view === "dashboard" ? "full" : view === "confirm" ? "confirm" : "overlay";
  const store = useSoonyStore(storeMode);
  const [activeTab, setActiveTab] = useState<NavTab>("home");
  const [cmdOpen, setCmdOpen] = useState(false);
  const [shortcutHelpOpen, setShortcutHelpOpen] = useState(false);
  const [characterMode, setCharacterMode] = useState<GuidePageKey | null>(null);
  const [licenseStatus, setLicenseStatus] = useState<LicenseStatus | null>(null);
  const [quickLicenseOpen, setQuickLicenseOpen] = useState(false);
  const [quickLicenseCode, setQuickLicenseCode] = useState("");
  const [quickLicenseSubmitting, setQuickLicenseSubmitting] = useState(false);
  const [quickClearingAdmin, setQuickClearingAdmin] = useState(false);
  const [quickLicenseError, setQuickLicenseError] = useState("");
  const [updateInfo, setUpdateInfo] = useState<AppUpdateInfo | null>(null);
  const [updateBannerDismissed, setUpdateBannerDismissed] = useState(false);

  const closeQuickLicenseModal = useCallback(() => {
    setQuickLicenseOpen(false);
    setQuickLicenseCode("");
    setQuickLicenseError("");
  }, []);

  const refreshLicense = useCallback(async () => {
    try {
      const res = await apiFetch("/license/status");
      if (!res || !res.ok) return;
      const data = await res.json();
      if (
        data &&
        typeof data === "object" &&
        ("needs_activation" in data || "app_locked" in data || "activated" in data)
      ) {
        setLicenseStatus(data as LicenseStatus);
      }
    } catch {
      // Fail open smoothly if offline or in mocked test environments
    }
  }, []);

  useEffect(() => {
    if (view !== "dashboard") return;
    void refreshLicense();
  }, [view, refreshLicense, store.licenseTick]);

  useEffect(() => {
    if (licenseStatus?.needs_activation || licenseStatus?.app_locked) {
      closeQuickLicenseModal();
    }
  }, [licenseStatus?.needs_activation, licenseStatus?.app_locked, closeQuickLicenseModal]);

  const handleQuickClearAdmin = useCallback(async () => {
    if (quickClearingAdmin) return;
    setQuickClearingAdmin(true);
    setQuickLicenseError("");
    try {
      const res = await apiFetch("/license/admin/clear", { method: "POST" });
      const data = (await res.json().catch(() => null)) as
        | (LicenseStatus & { detail?: string; error?: string; message?: string })
        | null;
      if (!res.ok) {
        const msg = data?.message || data?.detail || data?.error || `تعذر مسح كود الأدمن (رمز ${res.status}).`;
        setQuickLicenseError(msg);
        store.showToast(msg);
        return;
      }
      closeQuickLicenseModal();
      if (data && typeof data === "object" && "needs_activation" in data && "app_locked" in data) {
        setLicenseStatus((prev) => ({ ...(prev || {}), ...data } as LicenseStatus));
      } else {
        await refreshLicense();
      }
      store.showToast("تم مسح كود الأدمن من هذا الجهاز فوراً ✓");
    } catch (err) {
      const msg = err instanceof Error && err.message ? err.message : "تعذر مسح كود الأدمن حالياً.";
      setQuickLicenseError(msg);
      store.showToast(msg);
    } finally {
      setQuickClearingAdmin(false);
    }
  }, [quickClearingAdmin, closeQuickLicenseModal, refreshLicense, store.showToast]);

  const handleQuickLicenseSubmit = useCallback(
    async (e: React.FormEvent) => {
      e.preventDefault();
      if (quickLicenseSubmitting) return;
      const cleaned = prepareLicenseCodeInput(quickLicenseCode);
      if (cleaned.replace(/\s+/g, "").length < 8) {
        const msg = "أدخل كود التفعيل (8 رموز على الأقل) أو كود الأدمن الخاص.";
        setQuickLicenseError(msg);
        store.showToast(msg);
        return;
      }
      setQuickLicenseSubmitting(true);
      setQuickLicenseError("");
      try {
        const res = await apiFetch("/license/activate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code: cleaned }),
        });
        const data = (await res.json().catch(() => null)) as
          | (LicenseActivateResult & { detail?: string; error?: string })
          | null;
        if (!res.ok || !data?.ok || !data?.activated) {
          const msg =
            data?.message || data?.detail || data?.error || `تعذر التحقق من الكود (رمز ${res.status}).`;
          setQuickLicenseError(msg);
          store.showToast(msg);
          if (data?.app_locked || data?.locked || res.status === 403) {
            closeQuickLicenseModal();
            await refreshLicense();
          }
          return;
        }
        closeQuickLicenseModal();
        store.showToast(data.message || "تم تفعيل الكود بنجاح ✓");
        await refreshLicense();
        await store.refreshAll();
      } catch (err) {
        const msg = err instanceof Error && err.message ? err.message : "تعذر الاتصال بخدمة التفعيل المحلية.";
        setQuickLicenseError(msg);
        store.showToast(msg);
      } finally {
        setQuickLicenseSubmitting(false);
      }
    },
    [quickLicenseCode, quickLicenseSubmitting, closeQuickLicenseModal, refreshLicense, store.refreshAll, store.showToast]
  );

  // Background startup update check
  useEffect(() => {
    if (view !== "dashboard") return;
    let alive = true;
    apiFetch("/app/check-updates")
      .then((res) => (res && res.ok ? res.json() : null))
      .then((data: AppUpdateInfo | null) => {
        if (alive && data && data.update_available) {
          setUpdateInfo(data);
        }
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [view]);

  // Show onboarding guide ONCE globally unless replayed manually
  useEffect(() => {
    if (view !== "dashboard") return;
    try {
      const seen =
        localStorage.getItem("soony_tour_seen") || localStorage.getItem("soony_onboarded");
      if (!seen) {
        setCharacterMode("onboarding");
      }
    } catch {
      // ignore storage failure
    }
  }, [view]);

  useEffect(() => {
    if (view !== "dashboard" || !store.settings?.startup_briefing) return;
    if (sessionStorage.getItem("soony_briefing_shown")) return;
    sessionStorage.setItem("soony_briefing_shown", "1");
    apiJson<{ summary?: string }>("/briefing", { method: "POST" })
      .then((d) => {
        if (d?.summary) store.showToast(d.summary);
      })
      .catch(() => {});
  }, [view, store.settings?.startup_briefing, store.showToast]);

  // Global dashboard keyboard shortcuts (Alt+1..8, ?, Ctrl+K, Ctrl+Shift+L, Esc)
  useEffect(() => {
    if (view !== "dashboard") return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "l") {
        e.preventDefault();
        setQuickLicenseOpen((open) => {
          if (open) {
            setQuickLicenseCode("");
            setQuickLicenseError("");
          }
          return !open;
        });
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((o) => !o);
        return;
      }
      if (e.altKey && !e.ctrlKey && !e.metaKey && /^[1-8]$/.test(e.key)) {
        e.preventDefault();
        const targetTab = NAV_TAB_ORDER[Number(e.key) - 1];
        if (targetTab) setActiveTab(targetTab);
        return;
      }
      if ((e.key === "?" || (e.key === "/" && e.shiftKey)) && !isEditableTarget(e.target)) {
        e.preventDefault();
        setShortcutHelpOpen((o) => !o);
        return;
      }
      if (e.key === "Escape") {
        setCmdOpen(false);
        setShortcutHelpOpen(false);
        setCharacterMode(null);
        closeQuickLicenseModal();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [view, closeQuickLicenseModal]);

  if (view === "edge-glow") {
    return (
      <EdgeGlowOverlay
        phase={store.phase}
        liteMode={Boolean(store.settings?.lite_mode || store.settings?.gaming_mode)}
      />
    );
  }

  if (view === "orb") {
    return (
      <MiniOrbOverlay
        phase={store.phase}
        phaseDetail={store.phaseDetail}
        micLevel={store.micLevel}
        lipSync={store.lipSync}
        settings={store.settings}
        agentStepText={store.agentStepText}
        agentPlan={store.agentPlan}
        proactiveNudge={store.proactiveNudge}
        onWake={store.triggerWake}
        onCancel={store.triggerCancel}
        onToggleMute={store.toggleMute}
        onCancelAgent={store.cancelAgent}
        onDismissNudge={() => store.setProactiveNudge(null)}
      />
    );
  }

  if (view === "silent-ask") {
    return <SilentAskOverlay onSend={store.sendChat} />;
  }

  if (view === "confirm") {
    return <ConfirmModalOverlay pending={store.pendingConfirm} onResolve={store.resolveConfirm} />;
  }

  if (view === "crop") {
    return <CropOverlay />;
  }

  const theme = store.settings?.theme || "superdesign-void";
  const isVoid = isVoidTheme(theme);
  const themeClass =
    theme === "superdesign-void"
      ? "theme-superdesign-void"
      : theme === "midnight-dark"
      ? "theme-midnight-dark"
      : theme === "frutiger-aero"
      ? "theme-frutiger-aero"
      : theme === "emerald-crystal"
      ? "theme-emerald-crystal"
      : theme === "pearl"
      ? "theme-pearl"
      : theme === "grey"
      ? "theme-grey"
      : "theme-aurora-light";

  const isDark = isDarkTheme(theme);
  const isSuperdesignVoid = theme === "superdesign-void";
  const quickAdminMinutesLeft = Math.max(
    1,
    Math.ceil((licenseStatus?.admin_remaining_sec ?? 3600) / 60)
  );

  const connectionBadge =
    store.connectionState === "connected"
      ? {
          label: "متصل",
          textCls: isDark ? "text-emerald-400" : "text-emerald-700",
          dotCls: "bg-emerald-400",
          boxCls: isSuperdesignVoid
            ? "bg-[#120d0a]/90 border-[#ff9442]/20"
            : isDark
            ? "bg-slate-900/75 border-white/15"
            : "bg-white/80 border-white",
        }
      : store.connectionState === "reconnecting"
      ? {
          label: "إعادة الاتصال...",
          textCls: isDark ? "text-amber-300" : "text-amber-700",
          dotCls: "bg-amber-400 animate-pulse",
          boxCls: isDark
            ? "bg-amber-950/50 border-amber-400/35"
            : "bg-amber-50 border-amber-300",
        }
      : store.connectionState === "connecting"
      ? {
          label: "جاري الاتصال...",
          textCls: isDark ? "text-sky-300" : "text-sky-700",
          dotCls: "bg-sky-400 animate-pulse",
          boxCls: isDark ? "bg-slate-900/75 border-white/15" : "bg-white/80 border-white",
        }
      : {
          label: "غير متصل",
          textCls: isDark ? "text-rose-300" : "text-rose-700",
          dotCls: "bg-rose-400",
          boxCls: isDark
            ? "bg-rose-950/60 border-rose-400/35"
            : "bg-rose-50 border-rose-300",
        };

  return (
    <div
      dir="rtl"
      className={`w-screen h-screen flex flex-col overflow-hidden p-2.5 gap-2.5 relative ${
        isVoid ? "void-shell" : "ayo-frost-shell"
      } ${themeClass}`}
    >
      {!store.settings?.lite_mode && !store.settings?.gaming_mode && (
        <Suspense fallback={null}>
          <LightRays
            raysOrigin="top-center"
            raysColor={isVoid ? "#FF6B00" : isDark ? "#818cf8" : "#38bdf8"}
            raysSpeed={1.25}
            lightSpread={1.15}
            rayLength={1.85}
            followMouse={true}
            mouseInfluence={isVoid ? 0.18 : 0.08}
            noiseAmount={isVoid ? 0.03 : 0.01}
            distortion={0.05}
            className={isVoid ? "opacity-85" : isDark ? "opacity-50" : "opacity-25"}
          />
        </Suspense>
      )}

      {/* Subtle golden curved light ribbons */}
      {isVoid ? (
        <svg
          aria-hidden="true"
          viewBox="0 0 1200 760"
          preserveAspectRatio="none"
          className="pointer-events-none fixed inset-0 w-full h-full opacity-55"
        >
          <defs>
            <linearGradient id="soonyWarmRibbon" x1="0%" y1="100%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#ff7300" stopOpacity="0" />
              <stop offset="50%" stopColor="#ff881a" stopOpacity="0.28" />
              <stop offset="100%" stopColor="#ffb347" stopOpacity="0" />
            </linearGradient>
          </defs>
          <path d="M-80 680 Q 420 260 1280 70" fill="none" stroke="url(#soonyWarmRibbon)" strokeWidth="2.2" />
          <path d="M-40 160 Q 520 420 1240 690" fill="none" stroke="url(#soonyWarmRibbon)" strokeWidth="1.6" />
          <path d="M180 790 Q 620 430 1260 220" fill="none" stroke="url(#soonyWarmRibbon)" strokeWidth="1.2" />
        </svg>
      ) : (
        <svg
          aria-hidden="true"
          viewBox="0 0 1200 760"
          preserveAspectRatio="none"
          className="pointer-events-none fixed inset-0 w-full h-full opacity-55"
        >
          <path
            d="M-80 620 Q 420 260 1280 90"
            fill="none"
            stroke={isDark ? "rgba(129,140,248,0.16)" : "rgba(255,255,255,0.68)"}
            strokeWidth="42"
          />
          <path
            d="M-60 220 Q 560 440 1260 660"
            fill="none"
            stroke={isDark ? "rgba(56,189,248,0.12)" : "rgba(255,255,255,0.52)"}
            strokeWidth="26"
          />
          <path
            d="M280 -40 Q 620 380 960 800"
            fill="none"
            stroke={isDark ? "rgba(255,255,255,0.06)" : "rgba(255,255,255,0.45)"}
            strokeWidth="16"
          />
        </svg>
      )}

      {/* Top Floating Bar (Full Arabic RTL) */}
      <header className="drag-region relative z-10 min-h-[44px] h-11 shrink-0 px-3 flex items-center justify-between gap-2 overflow-hidden">
        {/* Start side (Right in RTL): Window Controls + Brand + Guide + Quick Tour + Shortcuts */}
        <div className="no-drag flex items-center gap-1.5 min-w-0 shrink">
          <div className="flex items-center gap-1 opacity-80 hover:opacity-100 transition-opacity shrink-0">
            <button
              type="button"
              onClick={() => {
                if (window.soonyDesktop?.closeToTray) {
                  window.soonyDesktop.closeToTray();
                } else {
                  store.showToast("لإغلاق التطبيق بالكامل قل «اقفلي يا سوني»");
                }
              }}
              aria-label="إخفاء سوني إلى شريط المهام"
              className="w-7 h-7 rounded-full border border-[#ff9442]/30 hover:bg-[#ff9442]/20 hover:text-[#ff9b42] flex items-center justify-center transition-colors shrink-0"
              title="إخفاء للعمل في الخلفية"
            >
              <X className="w-3 h-3" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => {
                if (window.soonyDesktop?.maximizeToggle) {
                  window.soonyDesktop.maximizeToggle();
                } else if (document.fullscreenElement) {
                  void document.exitFullscreen?.().catch(() => {
                    store.showToast("اضغط F11 لتغيير حجم النافذة");
                  });
                } else if (document.documentElement.requestFullscreen) {
                  void document.documentElement.requestFullscreen().catch(() => {
                    store.showToast("اضغط F11 لتكبير النافذة");
                  });
                } else {
                  store.showToast("اضغط F11 لتكبير النافذة");
                }
              }}
              aria-label="تكبير أو استعادة النافذة"
              className="w-7 h-7 rounded-full border border-[#ff9442]/30 hover:bg-[#ff9442]/20 flex items-center justify-center transition-colors shrink-0"
              title="تكبير"
            >
              <Square className="w-2.5 h-2.5" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => {
                if (window.soonyDesktop?.minimize) {
                  window.soonyDesktop.minimize();
                } else {
                  store.showToast("سوني تعمل الآن في النافذة الحالية");
                }
              }}
              aria-label="تصغير النافذة"
              className="w-7 h-7 rounded-full border border-[#ff9442]/30 hover:bg-[#ff9442]/20 flex items-center justify-center transition-colors shrink-0"
              title="تصغير"
            >
              <Minus className="w-3 h-3" aria-hidden="true" />
            </button>
          </div>
          <span className="font-editorial italic font-semibold text-base tracking-tight px-1.5 select-none opacity-95 hidden xl:inline shrink-0">
            سوني
          </span>
          <button
            type="button"
            onClick={() => setActiveTab("guide")}
            className="h-7 px-2.5 rounded-full text-[11px] font-bold chip-neutral inline-flex items-center gap-1 whitespace-nowrap shrink-0"
          >
            <BookOpen className="w-3 h-3 text-accent shrink-0" aria-hidden="true" />
            <span>الدليل</span>
          </button>
          <button
            type="button"
            onClick={() => setCharacterMode("explain")}
            className="h-7 px-2.5 rounded-full text-[11px] font-bold chip-neutral inline-flex items-center gap-1 whitespace-nowrap shrink-0"
          >
            <Sparkles className="w-3 h-3 text-accent shrink-0" aria-hidden="true" />
            <span className="hidden lg:inline">جولة سريعة</span>
            <span className="lg:hidden">جولة</span>
          </button>
          <button
            type="button"
            onClick={() => setShortcutHelpOpen(true)}
            aria-label="اختصارات لوحة المفاتيح"
            title="اختصارات لوحة المفاتيح (؟)"
            className="w-7 h-7 rounded-full chip-neutral inline-flex items-center justify-center shrink-0"
          >
            <Keyboard className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
          </button>
        </div>

        {/* Centered Glowing Status Capsule */}
        <button
          type="button"
          onClick={() => (store.phase === "standby" ? store.triggerWake() : store.triggerCancel())}
          title={store.phase === "standby" ? "اضغط للتحدث مع سوني" : "إيقاف الجلسة الحالية"}
          className={`no-drag h-8 px-3.5 rounded-full border flex items-center gap-1.5 text-xs font-extrabold transition-all min-w-0 max-w-[260px] shrink ${
            isSuperdesignVoid
              ? "bg-gradient-to-l from-[#321807]/95 via-[#1c1008]/95 to-[#321807]/95 border-[#ff7a18]/50 text-white shadow-[0_0_22px_rgba(255,95,0,0.42)] hover:shadow-[0_0_30px_rgba(255,115,0,0.62)]"
              : isDark
              ? "bg-slate-900/80 border-white/20 text-white hover:bg-slate-800"
              : "bg-white/90 border-white text-slate-800 hover:bg-white shadow-sm"
          }`}
        >
          <img
            src={soonyOrbImg}
            alt=""
            aria-hidden="true"
            className={`w-4 h-4 object-contain shrink-0 ${
              store.phase !== "standby" || store.agentStepText ? "animate-pulse" : ""
            }`}
          />
          <span className="text-[11px] font-bold tracking-tight shrink-0">سوني</span>
          <span className="opacity-50 shrink-0">·</span>
          <span className="truncate min-w-0">
            {store.agentStepText
              ? store.agentStepText
              : store.phase === "standby"
              ? "في الانتظار"
              : store.phaseDetail || store.phase}
          </span>
        </button>

        {/* End side (Left in RTL): License/Admin Pill + Connection Status + RAM Pill */}
        <div className="no-drag flex items-center justify-end gap-1.5 min-w-0 shrink-0">
          {store.settings?.incognito && (
            <span className="h-7 px-2 rounded-full border text-[10.5px] font-bold pill-accent inline-flex items-center shrink-0">
              خفي
            </span>
          )}
          {licenseStatus?.admin_active ? (
            <div
              data-testid="header-admin-badge"
              className={`h-7 px-2 rounded-full border inline-flex items-center gap-1 text-[10.5px] font-extrabold shrink-0 ${
                isSuperdesignVoid
                  ? "border-[#ff9442]/30 bg-[#231912] text-[#ff9b42]"
                  : isDark
                    ? "border-amber-400/45 bg-amber-500/15 text-amber-300"
                    : "border-amber-500/50 bg-amber-100 text-amber-900"
              }`}
            >
              <button
                type="button"
                data-testid="header-license-btn"
                onClick={() => setQuickLicenseOpen(true)}
                title="إدارة وضع الأدمن أو إدخال كود (Ctrl+Shift+L)"
                className="inline-flex items-center gap-1 hover:opacity-90 whitespace-nowrap"
              >
                <ShieldCheck className="w-3 h-3 shrink-0" aria-hidden="true" />
                <span>وضع الأدمن · مسح الكود</span>
              </button>
              <button
                type="button"
                data-testid="header-quick-clear-admin-btn"
                disabled={quickClearingAdmin}
                onClick={() => void handleQuickClearAdmin()}
                aria-label="مسح كود الأدمن فوراً"
                title="مسح كود الأدمن الآن"
                className={`px-1.5 py-0.5 rounded-full border text-[10px] font-extrabold whitespace-nowrap transition-colors disabled:opacity-50 ${
                  isDark
                    ? "bg-rose-500/25 hover:bg-rose-500/40 text-rose-200 border-rose-400/40"
                    : "bg-rose-100 hover:bg-rose-200 text-rose-800 border-rose-300"
                }`}
              >
                {quickClearingAdmin ? "..." : "مسح سريع"}
              </button>
            </div>
          ) : (
            <button
              type="button"
              data-testid="header-license-btn"
              onClick={() => setQuickLicenseOpen(true)}
              title="إدخال كود التفعيل أو كود الأدمن (Ctrl+Shift+L)"
              className="h-7 px-2.5 rounded-full chip-neutral inline-flex items-center gap-1 text-[10.5px] font-bold whitespace-nowrap hover:opacity-95 shrink-0"
            >
              <KeyRound className="w-3 h-3 text-accent shrink-0" aria-hidden="true" />
              <span>كود التفعيل / الأدمن</span>
            </button>
          )}
          <div
            className={`h-7 px-2.5 rounded-full border inline-flex items-center gap-1.5 text-[10.5px] font-bold whitespace-nowrap shrink-0 ${connectionBadge.boxCls} ${connectionBadge.textCls}`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full shrink-0 ${connectionBadge.dotCls} ${
                store.connectionState === "connected" &&
                (store.phase !== "standby" || Boolean(store.agentStepText))
                  ? "status-dot-pulse"
                  : ""
              }`}
            />
            <span>{connectionBadge.label}</span>
          </div>
          {store.health && (
            <div
              title={`الخادم: ${formatArabicNumber(store.health.backend_ram_mb, 1)} م.ب · الواجهة: ${formatArabicNumber(
                store.health.electron_ram_mb,
                1
              )} م.ب`}
              className={`h-7 px-2.5 rounded-full border inline-flex items-center gap-1.5 text-[10.5px] font-bold whitespace-nowrap shrink-0 ${
                isSuperdesignVoid
                  ? "bg-[#120d0a]/92 border-[#ff9442]/22 text-[#ff9b42]"
                  : isDark
                  ? "bg-slate-900/75 border-white/15 text-slate-200"
                  : "bg-white/80 border-white text-slate-700"
              } ${store.health.within_budget ? "" : "text-rose-400"}`}
            >
              <Activity className="w-3 h-3 opacity-65 shrink-0" aria-hidden="true" />
              <span className="hidden xl:inline">الذاكرة:</span>
              <span>{formatArabicNumber(store.health.total_soony_ram_mb, 1)} م.ب</span>
            </div>
          )}
        </div>
      </header>

      {/* Top Non-Overlapping Toast Area (Above content cards) */}
      {store.toast && (
        <div className="fixed top-14 end-4 z-40 max-w-md pointer-events-none">
          <div
            role="status"
            aria-live="polite"
            className="pointer-events-auto px-3.5 py-2.5 rounded-2xl surface-modal border-accent text-xs font-semibold flex items-center justify-between gap-2.5 shadow-xl view-enter"
          >
            <div className="flex items-center gap-2 min-w-0">
              <ShieldAlert className="w-4 h-4 text-accent shrink-0" aria-hidden="true" />
              <span className="leading-snug">{store.toast}</span>
            </div>
            <button
              type="button"
              onClick={store.dismissToast}
              aria-label="إغلاق الإشعار"
              className="p-1 rounded-lg hover:bg-current/10 opacity-75 hover:opacity-100 shrink-0 transition-colors"
            >
              <X className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      )}

      {/* Offline / Reconnecting Banner */}
      {(store.connectionState === "offline" || store.connectionState === "reconnecting") && (
        <div
          role="alert"
          className={`relative z-10 px-4 py-2 rounded-2xl border flex flex-wrap items-center justify-between gap-2 text-xs font-bold ${
            store.connectionState === "offline"
              ? "bg-rose-500/15 border-rose-400/40 text-rose-200"
              : "bg-amber-500/15 border-amber-400/40 text-amber-200"
          }`}
        >
          <div className="flex items-center gap-2">
            <WifiOff className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>
              {store.connectionState === "offline"
                ? "الخادم المحلي غير متصل حالياً. بعض الميزات متوقفة مؤقتاً."
                : "جاري محاولة إعادة الاتصال بالخادم المحلي..."}
            </span>
          </div>
          <button
            type="button"
            onClick={() => void store.retryConnection()}
            className="px-3 py-1 rounded-xl bg-white/15 hover:bg-white/25 inline-flex items-center gap-1.5 transition-colors"
          >
            <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
            إعادة المحاولة
          </button>
        </div>
      )}

      {/* Startup Update Available Banner */}
      {updateInfo?.update_available && !updateBannerDismissed && (
        <div className="relative z-10 px-4 py-2 rounded-2xl border border-accent/40 pill-accent flex flex-wrap items-center justify-between gap-2 text-xs font-bold">
          <div className="flex items-center gap-2 min-w-0">
            <Download className="w-4 h-4 text-accent shrink-0" aria-hidden="true" />
            <span className="truncate">
              يتوفر إصدار جديد من سوني (v{updateInfo.latest_version}) — {updateInfo.message}
            </span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {updateInfo.release_url && (
              <a
                href={updateInfo.release_url}
                target="_blank"
                rel="noopener noreferrer"
                onClick={(e) => {
                  e.preventDefault();
                  void openExternalUrl(updateInfo.release_url, store.showToast);
                }}
                className="px-3 py-1 rounded-xl btn-accent inline-flex items-center gap-1"
              >
                فتح صفحة التحديث
              </a>
            )}
            <button
              type="button"
              onClick={() => setUpdateBannerDismissed(true)}
              aria-label="إغلاق تنبيه التحديث"
              className="p-1 rounded-lg hover:bg-current/10 opacity-75 hover:opacity-100"
            >
              <X className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      )}

      {/* Main Content + Slim Right Icon Rail */}
      <div className="flex-1 flex gap-3.5 overflow-hidden relative px-1">
        <Sidebar
          activeTab={activeTab}
          setActiveTab={setActiveTab}
          settings={store.settings}
          phase={store.phase}
          agentRunning={Boolean(store.agentPlan || store.agentStepText)}
        />

        <main className="flex-1 overflow-hidden">
          <ErrorBoundary>
            <Suspense fallback={<ViewLoadingFallback />}>
              {activeTab === "home" && (
                <HomeView
                  settings={store.settings}
                  health={store.health}
                  connectionState={store.connectionState}
                  isOnline={store.isOnline}
                  onRetryConnection={store.retryConnection}
                  phase={store.phase}
                  phaseDetail={store.phaseDetail}
                  micLevel={store.micLevel}
                  lipSync={store.lipSync}
                  audioDevices={store.audioDevices}
                  agentPlan={store.agentPlan}
                  agentStepText={store.agentStepText}
                  agentCurrentStep={store.agentCurrentStep}
                  agentLastResult={store.agentLastResult}
                  agentClarification={store.agentClarification}
                  onWake={store.triggerWake}
                  onCancel={store.triggerCancel}
                  onCancelAgent={store.cancelAgent}
                  onDismissAgentResult={store.dismissAgentResult}
                  onRespondClarification={store.respondClarification}
                  onUpdateSettings={store.updateSettings}
                  onRefreshHealth={store.refreshAll}
                  onRunAgent={store.runAgentGoal}
                  onQuickPrompt={(prompt) => {
                    setActiveTab("chat");
                    void store.sendChat(prompt);
                  }}
                  onNavigateTab={setActiveTab}
                  onShowToast={store.showToast}
                />
              )}
              {activeTab === "workspace" && (
                <WorkspaceView
                  settings={store.settings}
                  workspaceTick={store.workspaceTick}
                  connectionState={store.connectionState}
                  isOnline={store.isOnline}
                  focusMode={store.focusMode}
                  focusSecondsLeft={store.focusSecondsLeft}
                  focusRunning={store.focusRunning}
                  startFocusTimer={store.startFocusTimer}
                  pauseFocusTimer={store.pauseFocusTimer}
                  resetFocusTimer={store.resetFocusTimer}
                  switchFocusMode={store.switchFocusMode}
                  onShowToast={store.showToast}
                />
              )}
              {activeTab === "chat" && (
                <ChatView
                  settings={store.settings}
                  phase={store.phase}
                  micLevel={store.micLevel}
                  lipSync={store.lipSync}
                  sessions={store.sessions}
                  activeSessionId={store.activeSessionId}
                  setActiveSessionId={store.setActiveSessionId}
                  messages={store.messages}
                  agentClarification={store.agentClarification}
                  onRespondClarification={store.respondClarification}
                  onCreateSession={store.createNewSession}
                  onDeleteSession={store.deleteSession}
                  isStreamingChat={store.isStreamingChat}
                  onCancelChatStream={store.cancelChatStream}
                  onSendChat={store.sendChat}
                  onRefresh={store.refreshAll}
                  onShowToast={store.showToast}
                />
              )}
              {activeTab === "memory" && (
                <MemoryMapView
                  settings={store.settings}
                  workspaceTick={store.workspaceTick}
                  onShowToast={store.showToast}
                />
              )}
              {activeTab === "guide" && (
                <FeatureGuideView
                  settings={store.settings}
                  onTryPrompt={(prompt) => {
                    setActiveTab("chat");
                    void store.sendChat(prompt);
                  }}
                  onShowCharacter={() => setCharacterMode("explain")}
                />
              )}
              {activeTab === "skills" && (
                <SkillsView settings={store.settings} onShowToast={store.showToast} />
              )}
              {activeTab === "logs" && (
                <LogsHealthView
                  settings={store.settings}
                  health={store.health}
                  logs={store.logs}
                  onClearLogsLocal={() => store.setLogs([])}
                  onShowToast={store.showToast}
                  isOnline={store.isOnline}
                  connectionState={store.connectionState}
                />
              )}
              {activeTab === "settings" && (
                <SettingsView
                  settings={store.settings}
                  micLevel={store.micLevel}
                  audioDevices={store.audioDevices}
                  onUpdateSettings={store.updateSettings}
                  onRefresh={store.refreshAll}
                  licenseStatus={licenseStatus}
                  onRefreshLicense={refreshLicense}
                  onShowToast={store.showToast}
                  onReplayTours={() => {
                    try {
                      [
                        "soony_tour_seen",
                        "soony_onboarded",
                        "soony_tour_workspace",
                        "soony_tour_memory",
                        "soony_tour_settings",
                      ].forEach((k) => localStorage.removeItem(k));
                    } catch {
                      // ignore
                    }
                    setActiveTab("home");
                    setCharacterMode("onboarding");
                  }}
                />
              )}
            </Suspense>
          </ErrorBoundary>
        </main>

        {/* Bottom-End Clarification, Agent Steps, Nudges & Reminders Dock */}
        <div className="fixed bottom-16 end-4 z-40 flex flex-col gap-2 w-80 max-w-[calc(100vw-2rem)] pointer-events-none">
          {store.agentClarification && activeTab !== "home" && activeTab !== "chat" && (
            <div className="pointer-events-auto px-3.5 py-3 rounded-2xl surface-modal border-accent flex flex-col gap-2 text-xs view-enter">
              <div className="flex items-center gap-2 font-extrabold text-accent">
                <HelpCircle className="w-4 h-4 shrink-0" aria-hidden="true" />
                <span>سوني بتستأذنك قبل التنفيذ</span>
              </div>
              <p className="leading-relaxed opacity-90">{store.agentClarification.question}</p>
              <div className="flex flex-wrap gap-1.5 pt-1">
                {store.agentClarification.options.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => void store.respondClarification(opt.id)}
                    className="px-2.5 py-1 rounded-full btn-accent text-[11px] font-bold"
                  >
                    {opt.label}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => void store.respondClarification("لا خلاص")}
                  className="px-2.5 py-1 rounded-full chip-neutral text-[11px]"
                >
                  إلغاء
                </button>
              </div>
            </div>
          )}

          {(store.agentStepText || store.agentPlan) && (
            <div className="pointer-events-auto px-3.5 py-3 rounded-2xl surface-modal border-accent flex flex-col gap-2 text-xs view-enter">
              <div className="flex items-center justify-between gap-2.5 font-bold">
                <div className="flex items-center gap-2 min-w-0">
                  <Bot className="w-4 h-4 text-accent animate-spin shrink-0" aria-hidden="true" />
                  <span className="truncate">
                    {store.agentStepText || `خطة: ${store.agentPlan?.goal}`}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => void store.cancelAgent()}
                  className="px-2.5 py-1 rounded-lg chip-neutral shrink-0"
                >
                  إلغاء
                </button>
              </div>
              {store.agentPlan?.steps && store.agentPlan.steps.length > 0 && (
                <ol className="space-y-1 text-[11px] opacity-85 border-t border-current/10 pt-1.5 max-h-28 overflow-y-auto">
                  {store.agentPlan.steps.map((st, idx) => (
                    <li key={idx} className="flex items-start gap-1.5 leading-snug">
                      <span className="font-mono text-accent font-bold">
                        {formatArabicNumber(idx + 1, 0)}.
                      </span>
                      <span className="truncate">{st.description || st.action}</span>
                    </li>
                  ))}
                </ol>
              )}
            </div>
          )}

          {store.proactiveNudge && (
            <div className="pointer-events-auto px-3.5 py-2.5 rounded-2xl surface-modal flex items-center justify-between gap-2 text-xs view-enter">
              <div className="flex items-center gap-2 min-w-0">
                <Sparkles className="w-4 h-4 text-accent shrink-0" aria-hidden="true" />
                <span className="leading-snug">{store.proactiveNudge.suggestion}</span>
              </div>
              <div className="flex items-center gap-1 shrink-0">
                <button
                  type="button"
                  onClick={() => {
                    setActiveTab("chat");
                    void store.sendChat("لخصلي اللي على الشاشة دلوقتي واستخرج مهام منه", {
                      forceScreen: true,
                    });
                    store.setProactiveNudge(null);
                  }}
                  className="px-2.5 py-1 rounded-lg btn-accent font-bold"
                >
                  تمام
                </button>
                <button
                  type="button"
                  onClick={() => store.setProactiveNudge(null)}
                  aria-label="إغلاق الاقتراح"
                  className="opacity-70 hover:opacity-100 p-0.5 rounded"
                >
                  <X className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
              </div>
            </div>
          )}

          {store.activeReminder && (
            <div className="pointer-events-auto px-3.5 py-2.5 rounded-2xl bg-amber-400 text-slate-950 shadow-2xl flex items-center justify-between gap-2 text-xs font-bold view-enter">
              <div className="flex items-center gap-2 min-w-0">
                <Bell className="w-4 h-4 animate-bounce shrink-0" aria-hidden="true" />
                <span className="truncate">تذكير: {store.activeReminder.title}</span>
              </div>
              <div className="flex items-center gap-1 shrink-0">
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      await apiJson(`/reminders/${store.activeReminder?.id}`, {
                        method: "PATCH",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ snooze_minutes: 10 }),
                      });
                      store.setActiveReminder(null);
                    } catch (err) {
                      store.showToast(
                        err instanceof Error && err.message
                          ? err.message
                          : "تعذر تأجيل التذكير"
                      );
                    }
                  }}
                  className="px-2 py-1 rounded-lg bg-slate-950/15 hover:bg-slate-950/25 transition-colors"
                >
                  تأجيل 10 د
                </button>
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      await apiJson(`/reminders/${store.activeReminder?.id}`, {
                        method: "PATCH",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ status: "done" }),
                      });
                      store.setActiveReminder(null);
                    } catch (err) {
                      store.showToast(
                        err instanceof Error && err.message
                          ? err.message
                          : "تعذر إكمال التذكير"
                      );
                    }
                  }}
                  className="px-2 py-1 rounded-lg bg-slate-950 text-white hover:bg-slate-800 transition-colors"
                >
                  تم
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Safety Confirm Modal */}
        {store.pendingConfirm && (
          <div
            role="dialog"
            aria-modal="true"
            aria-label="تأكيد إجراء الوكيل"
            className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4"
          >
            <div className="max-w-md w-full rounded-2xl surface-modal border-amber-400/60 p-5 space-y-3 view-enter">
              <div className="flex items-center gap-2 text-amber-400 font-bold text-sm">
                <ShieldAlert className="w-5 h-5 shrink-0" aria-hidden="true" />
                تأكيد إجراء الوكيل
              </div>
              <div className="text-sm font-bold">{store.pendingConfirm.summary}</div>
              <div className="text-xs opacity-85 bg-current/5 p-2.5 rounded-xl max-h-24 overflow-y-auto">
                {store.pendingConfirm.detail}
              </div>
              <div className="flex justify-end gap-2 text-xs font-bold">
                <button
                  type="button"
                  onClick={() => {
                    void store.resolveConfirm(store.pendingConfirm!.id, false);
                    window.soonyDesktop?.hideConfirm();
                  }}
                  className="px-4 py-2 rounded-xl chip-neutral transition-colors"
                >
                  رفض (Esc)
                </button>
                <button
                  type="button"
                  onClick={() => {
                    void store.resolveConfirm(store.pendingConfirm!.id, true);
                    window.soonyDesktop?.hideConfirm();
                  }}
                  className="px-4 py-2 rounded-xl bg-emerald-400 hover:bg-emerald-300 text-slate-950 inline-flex items-center gap-1 transition-colors"
                >
                  <Check className="w-4 h-4" aria-hidden="true" />
                  موافقة (Enter)
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Bottom Floating Dock (Full Arabic RTL) */}
      <footer className="relative z-10 h-11 shrink-0 px-2.5 rounded-[18px] glass-card flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => void store.toggleMute()}
            aria-label={store.settings?.mic_muted ? "فتح المايك" : "كتم المايك"}
            aria-pressed={Boolean(store.settings?.mic_muted)}
            className={`h-8 px-4 rounded-full text-xs font-extrabold inline-flex items-center gap-1.5 transition-all ${
              store.settings?.mic_muted
                ? "bg-rose-500/20 border border-rose-400/40 text-rose-300"
                : "btn-accent"
            }`}
          >
            {store.settings?.mic_muted ? (
              <MicOff className="w-3.5 h-3.5" aria-hidden="true" />
            ) : (
              <Mic className="w-3.5 h-3.5" aria-hidden="true" />
            )}
            <span>مايك</span>
          </button>

          <button
            type="button"
            onClick={() => void store.updateSettings({ incognito: !store.settings?.incognito })}
            aria-label="الوضع الخفي"
            aria-pressed={Boolean(store.settings?.incognito)}
            className={`h-8 px-4 rounded-full text-xs font-bold inline-flex items-center gap-1.5 border transition-colors ${
              store.settings?.incognito ? "btn-accent" : "chip-neutral"
            }`}
          >
            <EyeOff className="w-3.5 h-3.5 opacity-80" aria-hidden="true" />
            <span>خفي</span>
          </button>

          <button
            type="button"
            onClick={() => void store.updateSettings({ gaming_mode: !store.settings?.gaming_mode })}
            aria-label="وضع اللعب"
            aria-pressed={Boolean(store.settings?.gaming_mode)}
            className={`h-8 px-4 rounded-full text-xs font-bold inline-flex items-center gap-1.5 border transition-colors ${
              store.settings?.gaming_mode
                ? "bg-emerald-500/20 border-emerald-400/45 text-emerald-300"
                : "chip-neutral"
            }`}
          >
            <Gamepad2 className="w-3.5 h-3.5 opacity-80" aria-hidden="true" />
            <span>لعب</span>
          </button>
        </div>

        <button
          type="button"
          onClick={() => setCmdOpen(true)}
          aria-label="بحث شامل (Ctrl+K)"
          className="flex-1 max-w-md h-8 px-3.5 rounded-full chip-neutral flex items-center justify-between text-xs opacity-85 hover:opacity-100"
        >
          <span className="inline-flex items-center gap-1.5 opacity-80">
            <Search className="w-3.5 h-3.5" aria-hidden="true" />
            <span>بحث سريع...</span>
          </span>
          <kbd dir="ltr" className="text-[10.5px] font-mono px-2 py-0.5 rounded-md bg-white/10 opacity-80">
            Ctrl+K
          </kbd>
        </button>
      </footer>

      <CommandPalette
        open={cmdOpen}
        theme={store.settings?.theme}
        onClose={() => setCmdOpen(false)}
        onSelectSession={(id) => store.setActiveSessionId(id)}
        onJumpTab={(t) => setActiveTab(t)}
        onShowToast={store.showToast}
      />

      <ShortcutHelpModal
        open={shortcutHelpOpen}
        onClose={() => setShortcutHelpOpen(false)}
        settings={store.settings}
      />

      <SoonyCharacterGuide
        open={view === "dashboard" && characterMode !== null}
        mode={characterMode || "onboarding"}
        userName={store.settings?.user_name}
        theme={store.settings?.theme}
        onShowToast={store.showToast}
        onClose={() => {
          try {
            localStorage.setItem("soony_tour_seen", "1");
            localStorage.setItem("soony_onboarded", "1");
          } catch {
            // ignore
          }
          setCharacterMode(null);
        }}
      />

      <ModeBriefingOverlay
        briefing={view === "dashboard" ? store.modeBriefing : null}
        settings={store.settings}
        onDismiss={() => store.setModeBriefing(null)}
        onOpenWorkspace={() => setActiveTab("workspace")}
        onAskPrompt={(prompt) => {
          setActiveTab("chat");
          void store.sendChat(prompt);
        }}
      />

      {view === "dashboard" && quickLicenseOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="إدخال كود التفعيل أو وضع الأدمن"
          data-testid="quick-license-modal"
          onClick={closeQuickLicenseModal}
          className="fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md rounded-[24px] surface-modal border-accent p-5 space-y-4 view-enter shadow-2xl"
          >
            <div className="flex items-center justify-between gap-2 border-b border-current/10 pb-3">
              <div className="flex items-center gap-2 text-sm font-extrabold text-accent">
                <KeyRound className="w-4 h-4 shrink-0" aria-hidden="true" />
                <span>كود التفعيل / وضع الأدمن السريع</span>
              </div>
              <button
                type="button"
                onClick={closeQuickLicenseModal}
                aria-label="إغلاق نافذة التفعيل السريعة"
                className="p-1.5 rounded-xl hover:bg-current/10 opacity-75 hover:opacity-100 transition-colors"
              >
                <X className="w-4 h-4" aria-hidden="true" />
              </button>
            </div>

            {licenseStatus?.admin_active ? (
              <div
                className={`p-3.5 rounded-2xl border space-y-2.5 text-xs ${
                  isDark
                    ? "bg-amber-500/15 border-amber-400/40 text-amber-100"
                    : "bg-amber-50 border-amber-300 text-amber-950"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 font-extrabold">
                    <ShieldCheck className="w-4 h-4 text-amber-400 shrink-0" aria-hidden="true" />
                    وضع الأدمن نشط حالياً
                  </span>
                  <span className="inline-flex items-center gap-1 font-mono text-[11px] opacity-90" dir="ltr">
                    <Clock className="w-3.5 h-3.5" aria-hidden="true" />
                    {quickAdminMinutesLeft}m
                  </span>
                </div>
                <p className="text-[11px] opacity-85">
                  سيُمسح كود الأدمن تلقائياً بعد {quickAdminMinutesLeft} دقيقة من عدم وجود أوامر، أو يمكنك مسحه الآن.
                </p>
                <button
                  type="button"
                  data-testid="quick-clear-admin-btn"
                  disabled={quickClearingAdmin}
                  onClick={() => void handleQuickClearAdmin()}
                  className="w-full py-2.5 rounded-xl bg-rose-500 hover:bg-rose-400 text-white font-extrabold inline-flex items-center justify-center gap-1.5 shadow disabled:opacity-50 transition-colors"
                >
                  <Trash2 className="w-4 h-4" aria-hidden="true" />
                  {quickClearingAdmin ? "جاري مسح كود الأدمن..." : "مسح كود الأدمن الآن"}
                </button>
              </div>
            ) : (
              <div className="px-3 py-2 rounded-xl bg-current/5 text-[11px] opacity-85 flex items-center justify-between gap-2">
                <span>
                  {licenseStatus?.activated
                    ? `النسخة مفعّلة (${licenseStatus.activated_code || "100 كود سحابي"})`
                    : "نظام 100 كود سحابي أونلاين · IP واحد لكل كود"}
                </span>
                <kbd dir="ltr" className="px-2 py-0.5 rounded bg-white/10 font-mono text-[10px]">
                  Ctrl+Shift+L
                </kbd>
              </div>
            )}

            <form onSubmit={(e) => void handleQuickLicenseSubmit(e)} className="space-y-3">
              <div className="space-y-1.5">
                <label htmlFor="quick-license-input" className="block text-xs font-bold">
                  كود التفعيل (8 رموز) أو كود الأدمن الخاص
                </label>
                <input
                  id="quick-license-input"
                  type="text"
                  autoFocus
                  autoComplete="off"
                  spellCheck={false}
                  maxLength={24}
                  dir={quickLicenseCode ? "ltr" : "rtl"}
                  disabled={quickLicenseSubmitting}
                  value={quickLicenseCode}
                  onChange={(e) => {
                    setQuickLicenseError("");
                    setQuickLicenseCode(prepareLicenseCodeInput(e.target.value));
                  }}
                  placeholder="أدخل كود التفعيل (8 رموز) أو كود الأدمن الخاص"
                  className={`w-full px-3.5 py-2.5 rounded-xl border outline-none focus:border-[var(--accent)] ${
                    isDark
                      ? "bg-slate-950/75 border-white/20 text-white"
                      : "bg-white border-slate-300 text-slate-900"
                  } ${
                    !quickLicenseCode
                      ? "text-xs font-medium tracking-normal normal-case placeholder:text-slate-400"
                      : isStandardUppercaseDisplay(quickLicenseCode)
                      ? "font-mono text-base font-extrabold tracking-[0.2em] uppercase text-center"
                      : "font-mono text-sm font-bold tracking-normal normal-case text-center"
                  }`}
                />
              </div>

              {quickLicenseError && (
                <div
                  role="alert"
                  className="p-2.5 rounded-xl bg-rose-500/15 border border-rose-500/35 text-rose-300 text-xs font-semibold"
                >
                  {quickLicenseError}
                </div>
              )}

              <div className="flex items-center justify-end gap-2 text-xs">
                <button
                  type="button"
                  onClick={closeQuickLicenseModal}
                  className="px-4 py-2 rounded-xl chip-neutral font-bold"
                >
                  إغلاق
                </button>
                <button
                  type="submit"
                  disabled={quickLicenseSubmitting}
                  className="px-5 py-2 rounded-xl btn-accent font-extrabold inline-flex items-center gap-1.5 disabled:opacity-50"
                >
                  <KeyRound className="w-3.5 h-3.5" aria-hidden="true" />
                  {quickLicenseSubmitting ? "جاري التفعيل..." : "تفعيل الآن"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <LicenseGateOverlay
        status={view === "dashboard" ? licenseStatus : null}
        onActivated={async () => {
          await refreshLicense();
          await store.refreshAll();
        }}
        onShowToast={store.showToast}
      />
    </div>
  );
}
