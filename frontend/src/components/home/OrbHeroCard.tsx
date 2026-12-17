import { memo, useState } from "react";
import {
  AudioWaveform,
  Camera,
  Crop,
  Download,
  Globe,
  KeyRound,
  MessageSquarePlus,
  Mic,
  RefreshCw,
  Square,
  X,
} from "lucide-react";
import { apiJson } from "../../utils/api";
import { HyperSpeedLoader } from "../HyperSpeedLoader";
import { SoonyAvatar3D } from "../SoonyAvatar3D";
import type { NavTab } from "../Sidebar";
import type { SoonyPhase, SoonySettings, SystemHealth, TtsLipState } from "../../types";
import { getHomeErrorMessage, getUserGreeting } from "./homeHelpers";

const SPECTRUM_BARS = [
  0.14, 0.14, 0.16, 0.16, 0.18, 0.22, 0.26, 0.34, 0.42, 0.30, 0.48, 0.62, 0.44, 0.72, 0.56,
  0.84, 0.66, 0.96, 0.76, 1.0, 0.82, 0.64, 0.90, 0.72, 0.54, 0.78, 0.60, 0.44, 0.68, 0.50,
  0.86, 0.62, 0.94, 0.74, 0.52, 0.80, 0.58, 0.42, 0.66, 0.46, 0.34, 0.44, 0.28, 0.36, 0.24,
  0.18, 0.16, 0.16, 0.14, 0.14,
];

interface Props {
  settings: SoonySettings | null;
  health: SystemHealth | null;
  phase: SoonyPhase;
  phaseDetail: string;
  micLevel: number;
  lipSync?: TtsLipState;
  audioDevices: { input_name: string; output_name: string };
  isDark: boolean;
  isVoid: boolean;
  nowClock: string;
  lastUpdatedText: string;
  refreshing: boolean;
  onManualRefresh: () => void;
  onWake: () => void;
  onCancel: () => void;
  onUpdateSettings: (patch: Partial<SoonySettings>) => Promise<void>;
  onRefreshHealth: () => Promise<void>;
  onQuickPrompt?: (prompt: string) => void;
  onNavigateTab?: (tab: NavTab) => void;
  onShowToast?: (msg: string) => void;
}

export const OrbHeroCard = memo(function OrbHeroCard({
  settings,
  health,
  phase,
  phaseDetail,
  micLevel,
  lipSync,
  audioDevices,
  isDark,
  isVoid,
  nowClock,
  lastUpdatedText,
  refreshing,
  onManualRefresh,
  onWake,
  onCancel,
  onUpdateSettings,
  onRefreshHealth,
  onQuickPrompt,
  onNavigateTab,
  onShowToast,
}: Props) {
  const [downloadingWake, setDownloadingWake] = useState(false);
  const [wakeStatusMsg, setWakeStatusMsg] = useState("");
  const [cameraBusy, setCameraBusy] = useState(false);
  const [noisyBusy, setNoisyBusy] = useState(false);
  const [cameraResult, setCameraResult] = useState<{
    device: string;
    image_base64: string;
    answer: string;
  } | null>(null);

  const active = phase !== "standby";
  const trimmedDetail = (phaseDetail || "").trim();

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

  const handleDownloadWakeModel = async () => {
    if (downloadingWake) return;
    setDownloadingWake(true);
    setWakeStatusMsg("جاري تنزيل نموذج النداء المحلي (~40 ميجابايت)...");
    try {
      const data = await apiJson<{ message?: string }>("/voice/download-wake-model", { method: "POST" });
      const msg = data.message || "تم تجهيز نموذج النداء بنجاح ✓";
      setWakeStatusMsg(msg);
      onShowToast?.(msg);
      await onRefreshHealth();
    } catch (err) {
      const msg = getHomeErrorMessage(err, "تعذر التنزيل حالياً");
      setWakeStatusMsg(msg);
      onShowToast?.(msg);
    } finally {
      setDownloadingWake(false);
    }
  };

  const handleCameraLook = async () => {
    if (cameraBusy) return;
    setCameraBusy(true);
    try {
      const d = await apiJson<{ device?: string; image_base64?: string; answer?: string }>("/camera/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt: "إيه اللي شايفاه قدامي في الكاميرا دلوقتي؟ اوصفي باختصار وبالمصري.",
          speak_reply: true,
        }),
      });
      setCameraResult({
        device: d.device || "الكاميرا",
        image_base64: d.image_base64 || "",
        answer: d.answer || "ملقيتش كاميرا متاحة دلوقتي.",
      });
    } catch (err) {
      const msg = getHomeErrorMessage(err, "تعذر الوصول للكاميرا حالياً.");
      setCameraResult({ device: "الكاميرا", image_base64: "", answer: msg });
      onShowToast?.(msg);
    } finally {
      setCameraBusy(false);
    }
  };

  const handleToggleNoisy = async () => {
    if (noisyBusy) return;
    setNoisyBusy(true);
    const nextVal = !settings?.noisy_room_mode;
    try {
      await onUpdateSettings({ noisy_room_mode: nextVal });
      onShowToast?.(nextVal ? "تم تفعيل وضع الضوضاء ✓" : "تم إيقاف وضع الضوضاء");
    } catch (err) {
      onShowToast?.(getHomeErrorMessage(err, "تعذر تغيير وضع الضوضاء"));
    } finally {
      setNoisyBusy(false);
    }
  };

  return (
    <section
      aria-label="مركز التحكم الصوتي"
      className="pt-3 pb-1 flex flex-col items-center text-center gap-3 relative"
    >
      <div className="relative w-full max-w-2xl h-52 my-2 flex items-center justify-center">
        {/* Horizontal Audio Spectrum Waveform behind the centered Orb */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2 h-20 flex items-center justify-center gap-[5px] px-4 opacity-90"
        >
          {SPECTRUM_BARS.map((baseH, idx) => {
            const distFromCenter =
              Math.abs(idx - (SPECTRUM_BARS.length - 1) / 2) / (SPECTRUM_BARS.length / 2);
            const voiceBoost = active
              ? Math.max(0.18, micLevel * 0.65, (lipSync?.level || 0) * 0.65)
              : 0;
            const hPct = Math.round(
              Math.min(100, (baseH + voiceBoost * (1 - distFromCenter * 0.7)) * 100)
            );
            const barOpacity = Math.max(0.2, 0.95 - distFromCenter * 0.72);
            return (
              <span
                key={idx}
                className={`w-[2.5px] rounded-full ${
                  active ? "transition-[height,opacity] duration-150" : ""
                } ${
                  phase === "listening" || phase === "speaking" ? "soony-wave-bar" : ""
                }`}
                style={{
                  height: `${hPct}%`,
                  opacity: barOpacity,
                  background:
                    distFromCenter < 0.35
                      ? "linear-gradient(180deg, #ffbe66 0%, #ff6a00 100%)"
                      : "linear-gradient(180deg, rgba(255,175,85,0.68) 0%, rgba(255,110,15,0.34) 100%)",
                  animationDelay:
                    phase === "listening" || phase === "speaking" ? `${(idx % 8) * 90}ms` : undefined,
                }}
              />
            );
          })}
        </div>

        {/* Concentric Radar Rings — precisely centered within h-52 stage so they never overlap telemetry */}
        <span
          aria-hidden="true"
          className="pointer-events-none absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 w-36 h-36 rounded-full border border-[#ff9234]/24"
        />
        <span
          aria-hidden="true"
          className="pointer-events-none absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 w-48 h-48 rounded-full border border-[#ff7a18]/14"
        />

        <SoonyAvatar3D
          phase={phase}
          micLevel={micLevel}
          lipSync={lipSync}
          theme={settings?.theme}
          sizeClass="w-28 h-28"
          onClick={active ? onCancel : onWake}
          ariaLabel={active ? "إيقاف الجلسة الصوتية الحالية" : "نادي سوني بالصوت الآن"}
        />
      </div>

      {/* Pure Arabic Engine Telemetry + Freshness Indicator (#39, #46) */}
      <div className="mt-4 flex flex-wrap items-center justify-center gap-2 text-[11px] opacity-80">
        <span className="font-bold">محرك فائق السرعة</span>
        <span aria-hidden="true">·</span>
        <span>سوني · المساعد الشخصي الذكي</span>
        <span aria-hidden="true">·</span>
        <span>{nowClock}</span>
        <span aria-hidden="true">·</span>
        <span className="inline-flex items-center gap-1.5">
          <span>آخر تحديث: {lastUpdatedText}</span>
          <button
            type="button"
            onClick={onManualRefresh}
            disabled={refreshing}
            aria-label="تحديث البيانات الآن"
            title="تحديث الحالة والمقترحات الآن"
            className="p-1 rounded-full chip-neutral hover:opacity-100 disabled:opacity-50"
          >
            <RefreshCw className={`w-3 h-3 text-accent ${refreshing ? "animate-spin" : ""}`} aria-hidden="true" />
          </button>
        </span>
      </div>

      <div className="space-y-1">
        <h1 className="text-3xl md:text-[38px] font-black tracking-tight leading-tight">
          {getUserGreeting(settings)}
        </h1>
        <p className="text-xs flex flex-wrap items-center justify-center gap-2">
          {phase === "listening" ? (
            <span
              data-testid="orb-listening-status"
              aria-live="polite"
              className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full border pill-accent font-bold transition-all"
            >
              <span
                className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse shrink-0"
                aria-hidden="true"
              />
              <span>{trimmedDetail || phaseLabel}</span>
            </span>
          ) : (
            <span className="font-semibold opacity-75">{trimmedDetail || phaseLabel}</span>
          )}
          <span className="opacity-35" aria-hidden="true">·</span>
          <span className="opacity-70">المايك: {audioDevices?.input_name || "الافتراضي"}</span>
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

      {/* Secondary Glass Pills */}
      <div className="flex flex-wrap items-center justify-center gap-2 pt-0.5">
        <button
          type="button"
          onClick={() => void handleToggleNoisy()}
          disabled={noisyBusy}
          aria-pressed={Boolean(settings?.noisy_room_mode)}
          className={`h-8 px-4 rounded-full border text-xs font-bold inline-flex items-center gap-1.5 transition-colors disabled:opacity-50 ${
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
            } else if (onQuickPrompt) {
              onQuickPrompt("بصي في الشاشة دلوقتي وقوليلي ملخص سريع عن اللي قدامي");
            } else {
              onShowToast?.("ميزة قص الشاشة متاحة في تطبيق سطح المكتب");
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
            } else if (onNavigateTab) {
              onNavigateTab("chat");
            } else {
              onShowToast?.("يمكنك طرح سؤالك من تبويب المحادثة");
            }
          }}
          className="h-8 px-4 rounded-full text-xs font-bold inline-flex items-center gap-1.5 chip-neutral"
        >
          <MessageSquarePlus className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
          سؤال صامت
        </button>

        <button
          type="button"
          onClick={() => void handleCameraLook()}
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
            subtitle="معالجة عصبية فائقة السرعة"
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
            aria-label="إغلاق نتيجة الكاميرا"
            title="إغلاق"
            className="px-2.5 py-1 rounded-xl chip-neutral text-[11px] font-bold shrink-0 inline-flex items-center gap-1"
          >
            <X className="w-3 h-3" aria-hidden="true" />
            إغلاق
          </button>
        </div>
      )}

      {(!health?.wake_model_ready || (settings && !hasCloudKey)) && (
        <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
          {!health?.wake_model_ready && (
            <div className="inline-flex flex-wrap items-center gap-2 px-3.5 py-1.5 rounded-full bg-amber-500/10 border border-amber-400/35 text-xs">
              <span>نموذج النداء المحلي غير محمّل (~40 ميجابايت)</span>
              <button
                type="button"
                onClick={() => void handleDownloadWakeModel()}
                disabled={downloadingWake}
                className="px-2.5 py-0.5 rounded-full bg-amber-400 text-slate-950 font-bold inline-flex items-center gap-1 disabled:opacity-50"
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
  );
});
