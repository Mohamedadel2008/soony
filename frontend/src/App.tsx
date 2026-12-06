import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bell,
  BookOpen,
  Bot,
  Check,
  EyeOff,
  Gamepad2,
  HelpCircle,
  Mic,
  MicOff,
  Minus,
  Search,
  ShieldAlert,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import soonyOrbImg from "../assets/soony-icon.png";
import { API_BASE, useSoonyStore } from "./store/useSoonyStore";
import { EdgeGlowOverlay } from "./components/EdgeGlowOverlay";
import { MiniOrbOverlay } from "./components/MiniOrbOverlay";
import { SilentAskOverlay } from "./components/SilentAskOverlay";
import { ConfirmModalOverlay } from "./components/ConfirmModalOverlay";
import { CropOverlay } from "./components/CropOverlay";
import { Sidebar, isDarkTheme, isVoidTheme, type NavTab } from "./components/Sidebar";
import { LightRays } from "./components/LightRays";
import { HomeView } from "./components/HomeView";
import { ChatView } from "./components/ChatView";
import { SettingsView } from "./components/SettingsView";
import { LogsHealthView } from "./components/LogsHealthView";
import { WorkspaceView } from "./components/WorkspaceView";
import { MemoryMapView } from "./components/MemoryMapView";
import { CommandPalette } from "./components/CommandPalette";
import { FeatureGuideView } from "./components/FeatureGuideView";
import { SkillsView } from "./components/SkillsView";
import { ModeBriefingOverlay } from "./components/ModeBriefingOverlay";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { SoonyCharacterGuide, type GuidePageKey } from "./components/SoonyCharacterGuide";
import { LicenseGateOverlay } from "./components/LicenseGateOverlay";
import type { LicenseStatus } from "./types";

function getViewParam(): string {
  const params = new URLSearchParams(window.location.search);
  return params.get("view") || "dashboard";
}

export default function App() {
  const view = getViewParam();
  const storeMode =
    view === "dashboard" ? "full" : view === "confirm" ? "confirm" : "overlay";
  const store = useSoonyStore(storeMode);
  const [activeTab, setActiveTab] = useState<NavTab>("home");
  const [cmdOpen, setCmdOpen] = useState(false);
  const [characterMode, setCharacterMode] = useState<GuidePageKey | null>(null);
  const [licenseStatus, setLicenseStatus] = useState<LicenseStatus | null>(null);

  const refreshLicense = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/license/status`);
      if (!res || !res.ok) return;
      const data = await res.json();
      if (data && typeof data === "object" && ("needs_activation" in data || "app_locked" in data || "activated" in data)) {
        setLicenseStatus(data as LicenseStatus);
      }
    } catch {
      // Fail open smoothly if offline or in mocked test environments
    }
  }, []);

  useEffect(() => {
    if (view !== "dashboard") return;
    void refreshLicense();
  }, [view, refreshLicense]);

  useEffect(() => {
    if (view !== "dashboard") return;
    const tourKey =
      activeTab === "home"
        ? "onboarding"
        : activeTab === "workspace"
        ? "workspace"
        : activeTab === "memory"
        ? "memory"
        : activeTab === "settings"
        ? "settings"
        : null;
    if (!tourKey) return;
    try {
      const storageKey = tourKey === "onboarding" ? "soony_onboarded" : `soony_tour_${tourKey}`;
      if (!localStorage.getItem(storageKey)) {
        setCharacterMode(tourKey);
      }
    } catch {
      // ignore storage failure
    }
  }, [view, activeTab]);

  useEffect(() => {
    if (view !== "dashboard" || !store.settings?.startup_briefing) return;
    if (sessionStorage.getItem("soony_briefing_shown")) return;
    sessionStorage.setItem("soony_briefing_shown", "1");
    fetch(`${API_BASE}/briefing`, { method: "POST" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d?.summary) store.showToast(d.summary);
      })
      .catch(() => {});
  }, [view, store.settings?.startup_briefing]);

  useEffect(() => {
    if (view !== "dashboard") return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((o) => !o);
      } else if (e.key === "Escape") {
        setCmdOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [view]);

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

  return (
    <div
      className={`w-screen h-screen flex flex-col overflow-hidden p-2.5 gap-2.5 relative ${
        isVoid ? "void-shell" : "ayo-frost-shell"
      } ${themeClass}`}
    >
      {!store.settings?.lite_mode && !store.settings?.gaming_mode && (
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
      )}

      {/* Subtle golden curved light ribbons matching 32-screen Void aesthetic */}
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

      {/* Top Floating Bar matching 32-screen Superdesign Void layout */}
      <header
        dir="ltr"
        className="drag-region relative z-10 h-11 shrink-0 px-2 flex items-center justify-between gap-2"
      >
        {/* Top-Left: Two crisp pills matching PDF Pages 1-32 (RAM + متصل) */}
        <div className="no-drag flex items-center gap-2">
          {store.health && (
            <div
              title={`Python: ${store.health.backend_ram_mb} MB · Electron: ${store.health.electron_ram_mb} MB`}
              className={`px-3 py-1.5 rounded-full border inline-flex items-center gap-2 text-[11px] font-mono font-bold ${
                isVoid
                  ? "bg-[#120d0a]/90 border-[#ff9442]/18 text-slate-200"
                  : isDark
                  ? "bg-slate-900/75 border-white/15 text-slate-200"
                  : "bg-white/80 border-white text-slate-700"
              } ${store.health.within_budget ? "" : "text-rose-400"}`}
            >
              <span>RAM: {store.health.total_soony_ram_mb} MB</span>
              <Activity className="w-3 h-3 opacity-60" aria-hidden="true" />
            </div>
          )}
          <div
            className={`px-3 py-1.5 rounded-full border inline-flex items-center gap-1.5 text-[11px] font-bold text-emerald-400 ${
              isVoid
                ? "bg-[#0d1410]/90 border-emerald-400/20"
                : isDark
                ? "bg-slate-900/75 border-white/15"
                : "bg-white/80 border-white text-emerald-700"
            }`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full bg-emerald-400 ${
                store.phase !== "standby" || Boolean(store.agentStepText) ? "status-dot-pulse" : ""
              }`}
            />
            <span>متصل</span>
          </div>
          {store.settings?.incognito && (
            <span className="px-2.5 py-0.5 rounded-full border text-[10.5px] font-bold pill-accent">
              خفي
            </span>
          )}
        </div>

        {/* Centered Glowing Status Capsule: في الانتظار · Soony. */}
        <button
          onClick={() => (store.phase === "standby" ? store.triggerWake() : store.triggerCancel())}
          title={store.phase === "standby" ? "اضغط للتحدث مع سوني" : "إيقاف الجلسة الحالية"}
          className={`no-drag px-4 py-1.5 rounded-full border flex items-center gap-2 text-xs font-extrabold transition-all ${
            isVoid
              ? "bg-gradient-to-l from-[#321807]/95 via-[#1c1008]/95 to-[#321807]/95 border-[#ff7a18]/50 text-white shadow-[0_0_24px_rgba(255,95,0,0.45)] hover:shadow-[0_0_32px_rgba(255,115,0,0.65)]"
              : isDark
              ? "bg-slate-900/80 border-white/20 text-white hover:bg-slate-800"
              : "bg-white/90 border-white text-slate-800 hover:bg-white shadow-sm"
          }`}
        >
          <span className="max-w-[200px] truncate">
            {store.agentStepText
              ? store.agentStepText
              : store.phase === "standby"
              ? "في الانتظار"
              : store.phaseDetail || store.phase}
          </span>
          <span className="opacity-50">·</span>
          <span className="text-[11px] font-bold font-editorial tracking-tight">
            Soony.
          </span>
          <img
            src={soonyOrbImg}
            alt=""
            aria-hidden="true"
            className={`w-4 h-4 object-contain ${
              store.phase !== "standby" || store.agentStepText ? "animate-pulse" : ""
            }`}
          />
        </button>

        {/* Top-Right: جولة سريعة + الدليل + Soony Ai Brand + Window Controls */}
        <div className="no-drag flex items-center gap-1.5">
          <button
            onClick={() => setCharacterMode("explain")}
            className="px-3.5 py-1.5 rounded-full text-[11px] font-bold chip-neutral inline-flex items-center gap-1.5"
          >
            <Sparkles className="w-3 h-3 text-accent" aria-hidden="true" />
            جولة سريعة
          </button>
          <button
            onClick={() => setActiveTab("guide")}
            className="px-3.5 py-1.5 rounded-full text-[11px] font-bold chip-neutral inline-flex items-center gap-1.5"
          >
            <BookOpen className="w-3 h-3 text-accent" aria-hidden="true" />
            الدليل
          </button>
          <span className="font-editorial italic font-semibold text-base tracking-tight px-2 select-none opacity-95 hidden sm:inline">
            Soony Ai
          </span>
          <div className="flex items-center gap-0.5 opacity-70 hover:opacity-100 transition-opacity ml-0.5">
            <button
              onClick={() => {
                if (window.soonyDesktop?.minimize) {
                  window.soonyDesktop.minimize();
                } else {
                  store.showToast("سوني تعمل الآن في النافذة الحالية");
                }
              }}
              aria-label="تصغير النافذة"
              className="w-7 h-7 rounded-full border border-white/10 hover:bg-white/10 flex items-center justify-center transition-colors"
              title="تصغير"
            >
              <Minus className="w-3 h-3" aria-hidden="true" />
            </button>
            <button
              onClick={() => {
                if (window.soonyDesktop?.maximizeToggle) {
                  window.soonyDesktop.maximizeToggle();
                } else if (document.fullscreenElement) {
                  void document.exitFullscreen?.().catch(() => {});
                } else {
                  void document.documentElement.requestFullscreen?.().catch(() => {});
                }
              }}
              aria-label="تكبير أو استعادة النافذة"
              className="w-7 h-7 rounded-full border border-white/10 hover:bg-white/10 flex items-center justify-center transition-colors"
              title="تكبير"
            >
              <Square className="w-2.5 h-2.5" aria-hidden="true" />
            </button>
            <button
              onClick={() => {
                if (window.soonyDesktop?.closeToTray) {
                  window.soonyDesktop.closeToTray();
                } else {
                  store.showToast("لإغلاق التطبيق بالكامل قول «اقفلي يا سوني»");
                }
              }}
              aria-label="إخفاء سوني إلى شريط المهام"
              className="w-7 h-7 rounded-full border border-white/10 hover:bg-rose-500/20 hover:text-rose-400 flex items-center justify-center transition-colors"
              title="إخفاء للعمل في الخلفية (System Tray)"
            >
              <X className="w-3 h-3" aria-hidden="true" />
            </button>
          </div>
        </div>
      </header>

      {/* Main Open-Air Content + Slim Right Icon Rail */}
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
          {activeTab === "home" && (
            <HomeView
              settings={store.settings}
              health={store.health}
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
                store.sendChat(prompt);
              }}
              onNavigateTab={setActiveTab}
            />
          )}
          {activeTab === "workspace" && (
            <WorkspaceView
              settings={store.settings}
              workspaceTick={store.workspaceTick}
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
                store.sendChat(prompt);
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
                  ["soony_onboarded", "soony_tour_workspace", "soony_tour_memory", "soony_tour_settings"].forEach(
                    (k) => localStorage.removeItem(k)
                  );
                } catch {
                  // ignore
                }
                setActiveTab("home");
                setCharacterMode("onboarding");
              }}
            />
          )}
          </ErrorBoundary>
        </main>

        {/* Unified Non-Overlapping Notification & Clarification Dock (Bottom-Left above bar) */}
        <div className="fixed bottom-14 left-4 z-40 flex flex-col gap-2 w-80 max-w-[calc(100vw-2rem)] pointer-events-none">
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
                    onClick={() => store.respondClarification(opt.id)}
                    className="px-2.5 py-1 rounded-full btn-accent text-[11px] font-bold"
                  >
                    {opt.label}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => store.respondClarification("لا خلاص")}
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
                  <span className="truncate">{store.agentStepText || `خطة: ${store.agentPlan?.goal}`}</span>
                </div>
                <button
                  onClick={store.cancelAgent}
                  className="px-2.5 py-1 rounded-lg chip-neutral shrink-0"
                >
                  إلغاء
                </button>
              </div>
              {store.agentPlan?.steps && store.agentPlan.steps.length > 0 && (
                <ol className="space-y-1 text-[11px] opacity-85 border-t border-current/10 pt-1.5 max-h-28 overflow-y-auto">
                  {store.agentPlan.steps.map((st, idx) => (
                    <li key={idx} className="flex items-start gap-1.5 leading-snug">
                      <span className="font-mono text-accent font-bold">{idx + 1}.</span>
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
                  onClick={() => {
                    setActiveTab("chat");
                    store.sendChat("لخصلي اللي على الشاشة دلوقتي واستخرج مهام منه", { forceScreen: true });
                    store.setProactiveNudge(null);
                  }}
                  className="px-2.5 py-1 rounded-lg btn-accent font-bold"
                >
                  تمام
                </button>
                <button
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
                  onClick={async () => {
                    await fetch(`${API_BASE}/reminders/${store.activeReminder?.id}`, {
                      method: "PATCH",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({ snooze_minutes: 10 }),
                    });
                    store.setActiveReminder(null);
                  }}
                  className="px-2 py-1 rounded-lg bg-slate-950/15 hover:bg-slate-950/25 transition-colors"
                >
                  تأجيل 10 د
                </button>
                <button
                  onClick={async () => {
                    await fetch(`${API_BASE}/reminders/${store.activeReminder?.id}`, {
                      method: "PATCH",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({ status: "done" }),
                    });
                    store.setActiveReminder(null);
                  }}
                  className="px-2 py-1 rounded-lg bg-slate-950 text-white hover:bg-slate-800 transition-colors"
                >
                  تم
                </button>
              </div>
            </div>
          )}

          {store.toast && (
            <div className="pointer-events-auto px-3.5 py-2.5 rounded-2xl surface-modal border-accent text-xs font-semibold flex items-center gap-2 view-enter">
              <ShieldAlert className="w-4 h-4 text-accent shrink-0" aria-hidden="true" />
              <span className="leading-snug">{store.toast}</span>
            </div>
          )}
        </div>

        {/* Safety Confirm Modal (in-dashboard fallback alongside floating modal) */}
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
                  onClick={() => {
                    store.resolveConfirm(store.pendingConfirm!.id, false);
                    window.soonyDesktop?.hideConfirm();
                  }}
                  className="px-4 py-2 rounded-xl chip-neutral transition-colors"
                >
                  رفض (Esc)
                </button>
                <button
                  onClick={() => {
                    store.resolveConfirm(store.pendingConfirm!.id, true);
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

      {/* Bottom Floating Dock matching 32-screen Superdesign Void layout */}
      <footer
        dir="ltr"
        className="relative z-10 h-11 shrink-0 px-2.5 rounded-[18px] glass-card flex items-center justify-between gap-3"
      >
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={store.toggleMute}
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
            onClick={() => store.updateSettings({ incognito: !store.settings?.incognito })}
            aria-label="الوضع الخفي Incognito"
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
            onClick={() => store.updateSettings({ gaming_mode: !store.settings?.gaming_mode })}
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
          <kbd className="text-[10.5px] font-mono px-2 py-0.5 rounded-md bg-white/10 opacity-80">
            Ctrl+K
          </kbd>
          <span className="inline-flex items-center gap-1.5 opacity-80">
            <span>بحث سريع...</span>
            <Search className="w-3.5 h-3.5" aria-hidden="true" />
          </span>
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

      <SoonyCharacterGuide
        open={view === "dashboard" && characterMode !== null}
        mode={characterMode || "onboarding"}
        userName={store.settings?.user_name}
        theme={store.settings?.theme}
        onClose={() => {
          try {
            const key =
              characterMode === "onboarding" || characterMode === "explain" || !characterMode
                ? "soony_onboarded"
                : `soony_tour_${characterMode}`;
            localStorage.setItem(key, "1");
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
          store.sendChat(prompt);
        }}
      />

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
