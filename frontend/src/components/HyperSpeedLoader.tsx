import { Cpu } from "lucide-react";

interface Props {
  title?: string;
  subtitle?: string;
  compact?: boolean;
  isDark?: boolean;
  isVoid?: boolean;
  latencyMs?: number | null;
}

/**
 * Geometric Hyper-Speed Speeder loader adapted for dark Obsidian Void and crystal desktop themes.
 */
export function HyperSpeedLoader({
  title = "جاري المعالجة...",
  subtitle = "سوني بتزامن السياق وتجهز الرد",
  compact = false,
  isDark = false,
  isVoid = false,
  latencyMs,
}: Props) {
  const fgColor = isDark ? "#ffffff" : "#0f172a";
  const accentColor = isVoid ? "#FF4500" : isDark ? "#38bdf8" : "#2563eb";

  if (compact) {
    return (
      <div
        dir="rtl"
        style={
          {
            "--speeder-fg": fgColor,
            "--speeder-accent": accentColor,
          } as React.CSSProperties
        }
        className={`relative overflow-hidden rounded-2xl border px-4 py-3 flex items-center gap-4 min-w-[260px] ${
          isVoid
            ? "bg-[#111111]/95 border-white/15 text-white shadow-[0_12px_30px_rgba(255,69,0,0.14)]"
            : isDark
            ? "bg-slate-900/85 border-white/15 text-sky-100"
            : "bg-white/95 border-white text-slate-900 shadow-sm"
        }`}
      >
        {/* Background Long Fazers */}
        <div className="soony-longfazers" aria-hidden="true">
          <span />
          <span />
          <span />
          <span />
        </div>

        {/* Scaled Speeder Character Stage */}
        <div
          className="relative w-28 h-12 shrink-0 flex items-center justify-center scale-[0.58] origin-center"
          dir="ltr"
          aria-hidden="true"
        >
          <div className="soony-speeder">
            <span>
              <span />
              <span />
              <span />
              <span />
            </span>
            <div className="soony-speeder-base">
              <span />
              <div className="soony-speeder-face" />
            </div>
          </div>
        </div>

        <div className="relative z-10 flex-1 min-w-0 space-y-1">
          <div className="text-xs font-extrabold tracking-tight flex items-center gap-2">
            <span
              className="inline-block w-2 h-2 rounded-full animate-ping shrink-0"
              style={{ backgroundColor: accentColor }}
            />
            <span className="truncate">{title}</span>
          </div>
          {subtitle && <div className="text-[10px] opacity-70 truncate">{subtitle}</div>}
          <div className="w-full h-1 rounded-full bg-current/10 overflow-hidden">
            <div
              className="h-full w-1/3 rounded-full soony-progress-bar"
              style={{ backgroundColor: accentColor }}
            />
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      style={
        {
          "--speeder-fg": fgColor,
          "--speeder-accent": accentColor,
        } as React.CSSProperties
      }
      className={`relative overflow-hidden rounded-3xl border p-6 flex flex-col items-center justify-center text-center min-h-[240px] ${
        isVoid
          ? "bg-[#050505]/95 border-white/10 text-white"
          : isDark
          ? "bg-slate-950/85 border-white/15 text-white"
          : "bg-white/90 border-white text-slate-900 shadow-lg"
      }`}
    >
      <div className="soony-longfazers" aria-hidden="true">
        <span />
        <span />
        <span />
        <span />
      </div>

      {/* Centered Geometric Speeder */}
      <div className="relative w-full max-w-md h-28 flex items-center justify-center" dir="ltr" aria-hidden="true">
        <div className="soony-speeder">
          <span>
            <span />
            <span />
            <span />
            <span />
          </span>
          <div className="soony-speeder-base">
            <span />
            <div className="soony-speeder-face" />
          </div>
        </div>
      </div>

      <div className="relative z-10 space-y-2 mt-2">
        <h3 className="font-editorial text-xl font-bold tracking-tight animate-pulse">{title}</h3>
        <p className="text-xs opacity-65 tracking-wide">{subtitle}</p>
        <div className="w-52 h-1 bg-current/10 rounded-full mx-auto mt-3 overflow-hidden relative">
          <div
            className="h-full w-1/3 rounded-full soony-progress-bar"
            style={{ backgroundColor: accentColor }}
          />
        </div>
      </div>

      <div className="relative z-10 w-full flex items-center justify-between pt-4 mt-2 border-t border-current/10 text-[10px] font-mono opacity-55">
        <span className="inline-flex items-center gap-1.5">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
          SYSTEMS NOMINAL
        </span>
        <span className="inline-flex items-center gap-1">
          <Cpu className="w-3 h-3" aria-hidden="true" />
          {latencyMs ? `LATENCY: ${Math.round(latencyMs)}ms` : "VELOCITY ENGINE"}
        </span>
      </div>
    </div>
  );
}
