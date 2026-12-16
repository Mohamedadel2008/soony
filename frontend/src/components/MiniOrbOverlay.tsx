import { useEffect, useState } from "react";
import {
  Bot,
  Crosshair,
  Maximize2,
  MessageSquare,
  Mic,
  MicOff,
  Power,
  Square,
  X,
} from "lucide-react";
import { apiFetch } from "../utils/api";
import { SoonyAvatar3D } from "./SoonyAvatar3D";
import type { AgentPlanState, SoonyPhase, SoonySettings, TtsLipState } from "../types";

interface Props {
  phase: SoonyPhase;
  phaseDetail?: string;
  micLevel: number;
  lipSync?: TtsLipState;
  settings: SoonySettings | null;
  agentStepText?: string;
  agentPlan?: AgentPlanState | null;
  proactiveNudge?: { window_title: string; suggestion: string } | null;
  onWake: () => void;
  onCancel: () => void;
  onToggleMute: () => void;
  onCancelAgent?: () => void;
  onDismissNudge?: () => void;
}

const PHASE_LABELS: Record<SoonyPhase, string> = {
  standby: "جاهزة",
  listening: "أيوه، معاك",
  thinking: "بفكّر...",
  researching: "بدور...",
  speaking: "بتكلم...",
  reminder: "تذكير!",
};

const PHASE_DOT: Record<SoonyPhase, string> = {
  standby: "from-sky-400 to-blue-600",
  listening: "from-cyan-300 via-sky-400 to-violet-500 animate-pulse",
  thinking: "from-indigo-400 to-purple-500 animate-spin",
  researching: "from-teal-300 to-sky-500 animate-pulse",
  speaking: "from-emerald-400 to-cyan-400 animate-pulse",
  reminder: "from-amber-400 to-orange-500 animate-pulse",
};

export function MiniOrbOverlay({
  phase,
  phaseDetail = "",
  micLevel,
  lipSync,
  settings,
  agentStepText = "",
  agentPlan = null,
  proactiveNudge = null,
  onWake,
  onCancel,
  onToggleMute,
  onCancelAgent,
  onDismissNudge,
}: Props) {
  const muted = settings?.mic_muted ?? false;
  const gaming = settings?.gaming_mode ?? false;
  const active = phase !== "standby";
  const [gamingSecs, setGamingSecs] = useState(0);
  const [hoverCaption, setHoverCaption] = useState("");
  const [hoverBusy, setHoverBusy] = useState(false);

  const expanded =
    !gaming &&
    Boolean(agentStepText || agentPlan || proactiveNudge || hoverCaption || (active && phaseDetail));

  useEffect(() => {
    if (!gaming || settings?.show_gaming_timer === false) {
      setGamingSecs(0);
      return;
    }
    const iv = setInterval(() => setGamingSecs((s) => s + 1), 1000);
    return () => clearInterval(iv);
  }, [gaming, settings?.show_gaming_timer]);

  useEffect(() => {
    if (gaming) return;
    if (expanded) {
      window.soonyDesktop?.resizeOrb?.(390, agentPlan?.steps?.length ? 164 : 128);
    } else {
      window.soonyDesktop?.resizeOrb?.(360, 62);
    }
  }, [expanded, gaming, agentPlan]);

  const handleHoverExplain = async () => {
    if (hoverBusy) return;
    if (settings?.hover_lookup_enabled === false) {
      setHoverCaption("ميزة الشرح عند المؤشر متوقفة من الإعدادات");
      setTimeout(() => setHoverCaption(""), 3500);
      return;
    }
    setHoverBusy(true);
    setHoverCaption("ببص على اللي عند المؤشر...");
    try {
      const res = await apiFetch("/vision/ask-cursor", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: "اشرح أو ترجم العنصر اللي عند مؤشر الماوس باختصار" }),
      });
      if (res.ok) {
        const d = await res.json();
        setHoverCaption(d?.answer || "مقدرتش أقرأ المنطقة دي.");
        setTimeout(() => setHoverCaption(""), 9000);
      } else {
        setHoverCaption("تعذر قراءة المنطقة عند المؤشر");
        setTimeout(() => setHoverCaption(""), 4000);
      }
    } catch {
      setHoverCaption("تعذر قراءة المنطقة عند المؤشر");
      setTimeout(() => setHoverCaption(""), 4000);
    } finally {
      setHoverBusy(false);
    }
  };

  const isVoid = settings?.theme === "superdesign-void";
  const mins = String(Math.floor(gamingSecs / 60)).padStart(2, "0");
  const secs = String(gamingSecs % 60).padStart(2, "0");

  return (
    <div
      className="w-screen h-screen flex flex-col items-center justify-start p-1 gap-1.5 bg-transparent"
      style={{ opacity: gaming ? Math.max(0.45, Math.min(1, settings?.hud_opacity ?? 0.9)) : 1 }}
    >
      {/* Main Desktop Island Pill */}
      <div
        className={`drag-region flex items-center justify-between gap-2 w-full rounded-full px-3 border shadow-[0_8px_24px_rgba(2,6,23,0.55),inset_0_1px_0_rgba(255,255,255,0.16)] transition-colors ${
          gaming
            ? "h-12 bg-slate-950/92 border-cyan-400/40 text-slate-100"
            : isVoid
            ? "h-[54px] bg-[#0a0a0a]/95 border-[#FF4500]/55 text-white"
            : "h-[54px] bg-slate-900/95 border-sky-300/45 text-white"
        }`}
      >
        <button
          type="button"
          onClick={active ? onCancel : onWake}
          aria-label={active ? "إيقاف الجلسة الصوتية" : "نادي سوني"}
          title={active ? "إيقاف الجلسة" : "نادي سوني"}
          className="no-drag flex items-center gap-2 text-right focus:outline-none min-w-0"
        >
          <SoonyAvatar3D
            compact
            sizeClass="w-8 h-8"
            phase={phase}
            micLevel={micLevel}
            lipSync={lipSync}
            theme={settings?.theme}
            modelUrl={settings?.avatar_model_url ?? ""}
          />
          <div className="leading-tight truncate">
            <div className="text-[11px] font-bold tracking-wide text-sky-200 flex items-center gap-1.5">
              <span>Soony {gaming ? "· HUD" : settings?.incognito ? "· خفي" : ""}</span>
              {gaming && settings?.show_gaming_timer !== false && (
                <span className="font-mono text-[10px] text-cyan-300/90">
                  {mins}:{secs}
                </span>
              )}
            </div>
            <div className="text-[11px] font-medium text-white/90 flex items-center gap-1.5">
              <span className="truncate">{phaseDetail && active ? phaseDetail : PHASE_LABELS[phase]}</span>
              {active && (
                <span className="w-8 h-1 rounded-full bg-white/15 overflow-hidden shrink-0" aria-hidden="true">
                  <span
                    className={`block h-full transition-all duration-75 ${isVoid ? "bg-[#FF4500]" : "bg-sky-400"}`}
                    style={{ width: `${Math.min(100, Math.max(15, Math.round(micLevel * 100)))}%` }}
                  />
                </span>
              )}
            </div>
          </div>
        </button>

        <div className="no-drag flex items-center gap-1 shrink-0">
          {active && (
            <button
              type="button"
              onClick={onCancel}
              aria-label="إلغاء"
              title="إلغاء الجلسة أو الوكيل"
              className="p-1.5 rounded-full bg-rose-500/25 hover:bg-rose-500/45 text-rose-200 transition-colors"
            >
              <Square className="w-3 h-3 fill-current" aria-hidden="true" />
            </button>
          )}
          <button
            type="button"
            onClick={onToggleMute}
            aria-pressed={muted}
            aria-label={muted ? "فتح المايك" : "كتم المايك"}
            title={muted ? "فتح المايك" : "كتم المايك"}
            className={`p-1.5 rounded-full transition-colors ${
              muted
                ? "bg-rose-500/25 text-rose-200 hover:bg-rose-500/40"
                : "bg-white/10 text-sky-200 hover:bg-white/20"
            }`}
          >
            {muted ? <MicOff className="w-3.5 h-3.5" aria-hidden="true" /> : <Mic className="w-3.5 h-3.5" aria-hidden="true" />}
          </button>
          {!gaming && (
            <>
              <button
                type="button"
                onClick={handleHoverExplain}
                aria-label="شرح ما عند المؤشر"
                title="نظرة عند الماوس (Hover Capture)"
                className="p-1.5 rounded-full bg-white/10 hover:bg-white/20 text-amber-300 transition-colors"
              >
                <Crosshair className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => window.soonyDesktop?.openSilentAsk()}
                aria-label="الكتابة السريعة"
                title="الكتابة السريعة (Alt+Shift+S)"
                className="p-1.5 rounded-full bg-white/10 hover:bg-white/20 text-cyan-200 transition-colors"
              >
                <MessageSquare className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => window.soonyDesktop?.openDashboard()}
                aria-label="فتح لوحة سوني"
                title="فتح لوحة سوني"
                className="p-1.5 rounded-full bg-white/10 hover:bg-white/20 text-sky-200 transition-colors"
              >
                <Maximize2 className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
            </>
          )}
          <button
            type="button"
            onClick={() => {
              if (active) onCancel();
              if (agentStepText && onCancelAgent) onCancelAgent();
              if (!active && !agentStepText) {
                window.soonyDesktop?.hideOrb?.();
              }
            }}
            aria-label="إنهاء"
            title={active || agentStepText ? "إنهاء الجلسة / المهمة" : "إنهاء وإخفاء الجزيرة"}
            className="p-1.5 rounded-full bg-rose-500/20 hover:bg-rose-500/45 text-rose-200 transition-colors"
          >
            <Power className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Expandable Task Dock & Live Subtitle Strip */}
      {expanded && (
        <div
          className={`no-drag w-full rounded-2xl border px-3 py-2 text-[11px] text-slate-100 shadow-lg flex flex-col gap-1 ${
            isVoid ? "bg-[#0c0c0f]/95 border-[#FF4500]/45" : "bg-slate-950/95 border-sky-400/35"
          }`}
        >
          {agentPlan?.steps?.length ? (
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0 flex-1 space-y-0.5">
                <div className="flex items-center gap-1.5 text-[10px] font-bold text-amber-300">
                  <Bot className="w-3 h-3 shrink-0 animate-pulse" aria-hidden="true" />
                  <span className="truncate">{agentStepText || `خطة: ${agentPlan.goal}`}</span>
                </div>
                <div className="text-[10px] text-white/70 truncate">
                  {agentPlan.steps.slice(0, 3).map((s, idx) => `${idx + 1}. ${s.description || s.action}`).join(" · ")}
                </div>
              </div>
              {onCancelAgent && (
                <button
                  type="button"
                  onClick={onCancelAgent}
                  className="px-2 py-0.5 rounded-lg bg-rose-500/25 hover:bg-rose-500/40 text-rose-200 font-bold shrink-0"
                >
                  إيقاف
                </button>
              )}
            </div>
          ) : agentStepText ? (
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 min-w-0">
                <Bot className="w-3.5 h-3.5 text-violet-400 shrink-0 animate-pulse" aria-hidden="true" />
                <span className="truncate font-bold">{agentStepText}</span>
              </div>
              {onCancelAgent && (
                <button
                  type="button"
                  onClick={onCancelAgent}
                  className="px-2 py-0.5 rounded-lg bg-rose-500/25 hover:bg-rose-500/40 text-rose-200 font-bold shrink-0"
                >
                  إيقاف
                </button>
              )}
            </div>
          ) : hoverCaption ? (
            <div className="flex items-center justify-between gap-2">
              <span className="truncate flex-1">{hoverCaption}</span>
              <button
                type="button"
                onClick={() => setHoverCaption("")}
                aria-label="إغلاق التعليق"
                className="p-0.5 rounded hover:bg-white/10 shrink-0"
              >
                <X className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
            </div>
          ) : proactiveNudge ? (
            <div className="flex items-center justify-between gap-2">
              <span className="truncate flex-1">{proactiveNudge.suggestion}</span>
              {onDismissNudge && (
                <button
                  type="button"
                  onClick={onDismissNudge}
                  aria-label="إغلاق الاقتراح"
                  className="p-0.5 rounded hover:bg-white/10 shrink-0"
                >
                  <X className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
              )}
            </div>
          ) : (
            <span className="truncate flex-1 text-sky-200">{phaseDetail}</span>
          )}
        </div>
      )}
    </div>
  );
}
