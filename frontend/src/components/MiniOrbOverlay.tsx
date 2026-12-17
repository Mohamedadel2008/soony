import { useCallback, useEffect, useRef, useState } from "react";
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

  const islandRef = useRef<HTMLDivElement>(null);
  const lastResizeRef = useRef<{ w: number; h: number }>({ w: 0, h: 0 });

  const expanded =
    !gaming &&
    Boolean(agentStepText || agentPlan || proactiveNudge || hoverCaption || (active && phaseDetail));

  const hasPlanSteps = Boolean(agentPlan?.steps?.length);
  const targetWidth = expanded ? 420 : 380;
  const fallbackHeight = expanded ? (hasPlanSteps ? 188 : 140) : 68;

  const emitResize = useCallback((w: number, h: number) => {
    const safeW = Math.max(260, Math.min(520, Math.round(w)));
    const safeH = Math.max(60, Math.min(260, Math.round(h)));
    if (lastResizeRef.current.w === safeW && lastResizeRef.current.h === safeH) {
      return;
    }
    lastResizeRef.current = { w: safeW, h: safeH };
    window.soonyDesktop?.resizeOrb?.(safeW, safeH);
  }, []);

  useEffect(() => {
    if (!gaming || settings?.show_gaming_timer === false) {
      setGamingSecs(0);
      return;
    }
    const iv = setInterval(() => setGamingSecs((s) => s + 1), 1000);
    return () => clearInterval(iv);
  }, [gaming, settings?.show_gaming_timer]);

  // Immediate fallback resize + dynamic ResizeObserver measurement so the second strip is never clipped
  useEffect(() => {
    if (gaming) return;

    const measureAndResize = () => {
      const el = islandRef.current;
      if (!el) {
        emitResize(targetWidth, fallbackHeight);
        return;
      }
      const rect = el.getBoundingClientRect();
      const measured = Math.max(rect.height, el.scrollHeight);
      const targetH = measured > 0 ? Math.max(fallbackHeight, Math.ceil(measured) + 14) : fallbackHeight;
      emitResize(targetWidth, targetH);
    };

    measureAndResize();

    const el = islandRef.current;
    if (!el || typeof ResizeObserver === "undefined") {
      return;
    }

    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      const h = entry?.contentRect?.height || el.getBoundingClientRect().height || el.scrollHeight;
      const targetH = h > 0 ? Math.max(fallbackHeight, Math.ceil(h) + 14) : fallbackHeight;
      emitResize(targetWidth, targetH);
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
    };
  }, [
    gaming,
    expanded,
    hasPlanSteps,
    targetWidth,
    fallbackHeight,
    agentStepText,
    agentPlan,
    proactiveNudge,
    hoverCaption,
    phaseDetail,
    emitResize,
  ]);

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

  const statusPrimaryText = phaseDetail && active ? phaseDetail : PHASE_LABELS[phase];

  return (
    <div
      className="w-full min-h-full flex flex-col items-center justify-start p-1.5 bg-transparent overflow-visible"
      style={{ opacity: gaming ? Math.max(0.45, Math.min(1, settings?.hud_opacity ?? 0.9)) : 1 }}
    >
      <div
        ref={islandRef}
        data-testid="mini-orb-island"
        className="w-full flex flex-col items-stretch gap-1.5"
      >
        {/* Main Desktop Island Pill */}
        <div
          className={`drag-region flex items-center justify-between gap-2 w-full rounded-full px-3 border shadow-[0_10px_28px_rgba(2,6,23,0.62),inset_0_1px_0_rgba(255,255,255,0.16)] transition-colors ${
            gaming
              ? "h-12 bg-slate-950/94 border-cyan-400/45 text-slate-100"
              : isVoid
              ? "h-[54px] bg-[#0a0807]/96 border-[#ff6b1a]/55 text-white"
              : "h-[54px] bg-slate-900/95 border-sky-300/45 text-white"
          }`}
        >
          <button
            type="button"
            onClick={active ? onCancel : onWake}
            aria-label={active ? "إيقاف الجلسة الصوتية" : "نادي سوني"}
            title={active ? "إيقاف الجلسة" : "نادي سوني"}
            className="no-drag flex items-center gap-2 text-right focus:outline-none min-w-0 flex-1 overflow-hidden"
          >
            <SoonyAvatar3D
              compact
              sizeClass="w-8 h-8"
              phase={phase}
              micLevel={micLevel}
              lipSync={lipSync}
              theme={settings?.theme}
            />
            <div className="leading-tight min-w-0 flex-1">
              <div className="text-[11px] font-bold tracking-wide text-amber-200/95 flex items-center gap-1.5 min-w-0">
                <span className="truncate">
                  Soony {gaming ? "· HUD" : settings?.incognito ? "· خفي" : ""}
                </span>
                {gaming && settings?.show_gaming_timer !== false && (
                  <span className="font-mono text-[10px] text-cyan-300/90 shrink-0" dir="ltr">
                    {mins}:{secs}
                  </span>
                )}
              </div>
              <div className="text-[11px] font-medium text-white/90 flex items-center gap-1.5 min-w-0">
                <span dir="auto" className="truncate min-w-0 flex-1">
                  {statusPrimaryText}
                </span>
                {active && (
                  <span className="w-8 h-1 rounded-full bg-white/15 overflow-hidden shrink-0" aria-hidden="true">
                    <span
                      className={`block h-full transition-all duration-75 ${isVoid ? "bg-[#ff6b1a]" : "bg-sky-400"}`}
                      style={{ width: `${Math.min(100, Math.max(15, Math.round(micLevel * 100)))}%` }}
                    />
                  </span>
                )}
              </div>
            </div>
          </button>

          {/* Uniform w-7 h-7 Action Buttons */}
          <div className="no-drag flex items-center gap-1 shrink-0">
            {active && (
              <button
                type="button"
                onClick={onCancel}
                aria-label="إلغاء"
                title="إلغاء الجلسة أو الوكيل"
                className="w-7 h-7 rounded-full inline-flex items-center justify-center bg-rose-500/25 hover:bg-rose-500/45 text-rose-200 transition-colors shrink-0"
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
              className={`w-7 h-7 rounded-full inline-flex items-center justify-center transition-colors shrink-0 ${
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
                  className="w-7 h-7 rounded-full inline-flex items-center justify-center bg-white/10 hover:bg-white/20 text-amber-300 transition-colors shrink-0"
                >
                  <Crosshair className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  onClick={() => window.soonyDesktop?.openSilentAsk()}
                  aria-label="الكتابة السريعة"
                  title="الكتابة السريعة (Alt+Shift+S)"
                  className="w-7 h-7 rounded-full inline-flex items-center justify-center bg-white/10 hover:bg-white/20 text-cyan-200 transition-colors shrink-0"
                >
                  <MessageSquare className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  onClick={() => window.soonyDesktop?.openDashboard()}
                  aria-label="فتح لوحة سوني"
                  title="فتح لوحة سوني"
                  className="w-7 h-7 rounded-full inline-flex items-center justify-center bg-white/10 hover:bg-white/20 text-sky-200 transition-colors shrink-0"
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
              className="w-7 h-7 rounded-full inline-flex items-center justify-center bg-rose-500/20 hover:bg-rose-500/45 text-rose-200 transition-colors shrink-0"
            >
              <Power className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Expandable Task Dock & Live Subtitle Strip */}
        {expanded && (
          <div
            data-testid="mini-orb-expanded-strip"
            className={`no-drag w-full rounded-2xl border px-3.5 py-2.5 text-[11.5px] leading-snug text-slate-100 shadow-[0_10px_28px_rgba(2,6,23,0.65)] flex flex-col gap-1.5 ${
              isVoid
                ? "bg-[#0d0a08]/96 border-[#ff6b1a]/48"
                : "bg-slate-950/96 border-sky-400/40"
            }`}
          >
            {agentPlan?.steps?.length ? (
              <div className="flex items-start justify-between gap-2.5 min-w-0">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-1.5 text-[11px] font-bold text-amber-300 min-w-0">
                    <Bot className="w-3.5 h-3.5 shrink-0 animate-pulse" aria-hidden="true" />
                    <span dir="auto" className="truncate min-w-0 flex-1">
                      {agentStepText || `خطة: ${agentPlan.goal}`}
                    </span>
                  </div>
                  <div dir="auto" className="text-[10.5px] text-white/80 truncate">
                    {agentPlan.steps.slice(0, 3).map((s, idx) => `${idx + 1}. ${s.description || s.action}`).join(" · ")}
                  </div>
                </div>
                {onCancelAgent && (
                  <button
                    type="button"
                    onClick={onCancelAgent}
                    className="h-7 px-2.5 rounded-lg bg-rose-500/25 hover:bg-rose-500/40 text-rose-200 text-[11px] font-bold shrink-0"
                  >
                    إيقاف
                  </button>
                )}
              </div>
            ) : agentStepText ? (
              <div className="flex items-center justify-between gap-2.5 min-w-0">
                <div className="flex items-center gap-1.5 min-w-0 flex-1">
                  <Bot className="w-3.5 h-3.5 text-amber-300 shrink-0 animate-pulse" aria-hidden="true" />
                  <span dir="auto" className="truncate min-w-0 flex-1 font-bold">
                    {agentStepText}
                  </span>
                </div>
                {onCancelAgent && (
                  <button
                    type="button"
                    onClick={onCancelAgent}
                    className="h-7 px-2.5 rounded-lg bg-rose-500/25 hover:bg-rose-500/40 text-rose-200 text-[11px] font-bold shrink-0"
                  >
                    إيقاف
                  </button>
                )}
              </div>
            ) : hoverCaption ? (
              <div className="flex items-center justify-between gap-2 min-w-0">
                <span dir="auto" className="truncate min-w-0 flex-1">
                  {hoverCaption}
                </span>
                <button
                  type="button"
                  onClick={() => setHoverCaption("")}
                  aria-label="إغلاق التعليق"
                  className="w-7 h-7 rounded-full inline-flex items-center justify-center hover:bg-white/10 shrink-0"
                >
                  <X className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
              </div>
            ) : proactiveNudge ? (
              <div className="flex items-center justify-between gap-2 min-w-0">
                <span dir="auto" className="truncate min-w-0 flex-1">
                  {proactiveNudge.suggestion}
                </span>
                {onDismissNudge && (
                  <button
                    type="button"
                    onClick={onDismissNudge}
                    aria-label="إغلاق الاقتراح"
                    className="w-7 h-7 rounded-full inline-flex items-center justify-center hover:bg-white/10 shrink-0"
                  >
                    <X className="w-3.5 h-3.5" aria-hidden="true" />
                  </button>
                )}
              </div>
            ) : (
              <div className="flex items-center justify-between gap-2 min-w-0">
                <span dir="auto" className="truncate min-w-0 flex-1 text-amber-200/95 font-medium">
                  {phaseDetail}
                </span>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
