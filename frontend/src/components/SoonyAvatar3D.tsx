import { memo, useEffect, useRef, useState } from "react";
import soonyOrbImg from "../../assets/soony-icon.png";
import type { SoonyPhase, TtsLipState } from "../types";

interface Props {
  phase: SoonyPhase;
  micLevel: number;
  lipSync?: TtsLipState;
  theme?: string;
  /** @deprecated VRM avatars are disabled; Soony always renders the official glowing app logo. */
  modelUrl?: string;
  onClick?: () => void;
  ariaLabel?: string;
  compact?: boolean;
  sizeClass?: string;
}

const DEFAULT_LIP: TtsLipState = { level: 0, open: 0, wide: 0, round: 0 };

export const SoonyAvatar3D = memo(function SoonyAvatar3D({
  phase,
  micLevel,
  lipSync = DEFAULT_LIP,
  onClick,
  ariaLabel,
  compact = false,
  sizeClass,
}: Props) {
  const [tilt, setTilt] = useState({ x: 0, y: 0 });
  const lastPointerRef = useRef<{ x: number; y: number } | null>(null);
  const pendingTiltRef = useRef<{ x: number; y: number } | null>(null);
  const rafRef = useRef<number | null>(null);
  const isJsdom = typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent || "");

  useEffect(() => {
    return () => {
      if (rafRef.current !== null && typeof cancelAnimationFrame === "function") {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, []);

  const dimCls = sizeClass || (compact ? "w-10 h-10" : "w-28 h-28");

  const active = phase !== "standby";
  const clampedMic = Math.max(0, Math.min(1, Number.isFinite(micLevel) ? micLevel : 0));
  const clampedLip = Math.max(
    0,
    Math.min(1, Number.isFinite(lipSync.open) || Number.isFinite(lipSync.level) ? Math.max(lipSync.open || 0, lipSync.level || 0) : 0)
  );

  const reactiveLevel =
    phase === "speaking"
      ? Math.max(0.32, clampedLip)
      : phase === "listening"
      ? Math.max(0.22, clampedMic)
      : phase === "thinking" || phase === "researching"
      ? 0.26
      : phase === "reminder"
      ? 0.3
      : 0;

  const medallionScale = 1 + reactiveLevel * (compact ? 0.04 : 0.065);
  const outerAuraOpacity = compact ? 0.36 + reactiveLevel * 0.35 : 0.44 + reactiveLevel * 0.45;
  const innerRingScale = 1.08 + reactiveLevel * 0.16;
  const outerRingScale = 1.2 + reactiveLevel * 0.24;

  const containerClass = `relative ${dimCls} rounded-full flex items-center justify-center bg-transparent transition-transform duration-150 hover:scale-[1.04] active:scale-95 focus:outline-none shrink-0`;

  const body = (
    <div
      className="relative w-full h-full flex items-center justify-center pointer-events-none select-none"
      data-testid={isJsdom ? "soony-avatar-fallback" : "soony-avatar-3d"}
      data-avatar-mode="soony-logo"
      style={{
        transform: `perspective(640px) rotateX(${(-tilt.y * (compact ? 6 : 10)).toFixed(2)}deg) rotateY(${(tilt.x * (compact ? 6 : 10)).toFixed(2)}deg) scale(${medallionScale.toFixed(3)})`,
        transition: "transform 140ms ease-out",
      }}
    >
      {/* Layer 1: Multi-layered warm breathing ambient halo (zero blur repaint) */}
      <span
        aria-hidden="true"
        className={`absolute inset-0 rounded-full pointer-events-none ${active ? "animate-orb-breathe" : ""}`}
        style={{
          background:
            "radial-gradient(circle, rgba(255, 128, 32, 0.44) 0%, rgba(255, 92, 0, 0.22) 38%, rgba(255, 84, 0, 0.08) 62%, transparent 78%)",
          opacity: outerAuraOpacity,
          transform: `scale(${(compact ? 1.24 : 1.38 + reactiveLevel * 0.14).toFixed(3)})`,
        }}
      />

      {/* Layer 2: Live voice-reactive telemetry rings (listening / speaking / thinking) */}
      {!compact && (
        <>
          <span
            aria-hidden="true"
            className="absolute inset-0 rounded-full pointer-events-none transition-transform duration-100"
            style={{
              border: `1.5px solid rgba(255, 140, 42, ${(0.24 + reactiveLevel * 0.52).toFixed(2)})`,
              boxShadow: active
                ? `0 0 ${Math.round(14 + reactiveLevel * 20)}px rgba(255, 102, 0, ${(0.28 + reactiveLevel * 0.35).toFixed(2)})`
                : "none",
              transform: `scale(${innerRingScale.toFixed(3)})`,
            }}
          />
          <span
            aria-hidden="true"
            className="absolute inset-0 rounded-full pointer-events-none transition-transform duration-150"
            style={{
              border: `1px solid rgba(255, 178, 92, ${(0.12 + reactiveLevel * 0.36).toFixed(2)})`,
              transform: `scale(${outerRingScale.toFixed(3)})`,
            }}
          />
        </>
      )}

      {/* Layer 3: Luxurious Obsidian-Orange Glass Medallion */}
      <div
        className={`relative z-10 w-full h-full rounded-full flex items-center justify-center overflow-hidden ${
          compact ? "p-[3px]" : "p-2.5"
        }`}
        style={{
          background:
            "radial-gradient(circle at 32% 24%, rgba(56, 30, 14, 0.96) 0%, rgba(16, 11, 9, 0.98) 58%, rgba(6, 5, 5, 1) 100%)",
          border: compact
            ? "1.5px solid rgba(255, 138, 44, 0.62)"
            : "1.5px solid rgba(255, 146, 56, 0.56)",
          boxShadow: compact
            ? "0 4px 14px rgba(255, 92, 0, 0.36), inset 0 1px 1px rgba(255, 214, 168, 0.32)"
            : `0 12px 34px rgba(255, 90, 0, ${(0.34 + reactiveLevel * 0.32).toFixed(2)}), inset 0 1.5px 2px rgba(255, 218, 175, 0.34), inset 0 -8px 18px rgba(255, 86, 0, 0.18)`,
        }}
      >
        {/* Subtle glass specular highlight arc */}
        <span
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-2 top-0.5 h-1/3 rounded-full"
          style={{
            background:
              "linear-gradient(180deg, rgba(255, 232, 204, 0.22) 0%, rgba(255, 232, 204, 0) 100%)",
          }}
        />
        {/* Official Soony Glowing App Logo */}
        <img
          src={soonyOrbImg}
          alt=""
          aria-hidden="true"
          data-testid="soony-avatar-logo"
          draggable={false}
          className={`relative z-10 w-full h-full object-contain ${
            compact
              ? "drop-shadow-[0_0_8px_rgba(255,112,24,0.55)]"
              : "drop-shadow-[0_6px_20px_rgba(255,104,16,0.58)]"
          }`}
        />
      </div>
    </div>
  );

  const handleMove = (clientX: number, clientY: number, rect: DOMRect) => {
    const prev = lastPointerRef.current;
    if (prev && Math.abs(clientX - prev.x) < 2 && Math.abs(clientY - prev.y) < 2) {
      return;
    }
    lastPointerRef.current = { x: clientX, y: clientY };
    const nx = ((clientX - rect.left) / Math.max(1, rect.width) - 0.5) * 2;
    const ny = ((clientY - rect.top) / Math.max(1, rect.height) - 0.5) * 2;
    pendingTiltRef.current = { x: nx, y: ny };

    if (typeof requestAnimationFrame !== "function") {
      setTilt(pendingTiltRef.current);
      return;
    }
    if (rafRef.current === null) {
      rafRef.current = requestAnimationFrame(() => {
        rafRef.current = null;
        if (pendingTiltRef.current) {
          setTilt(pendingTiltRef.current);
        }
      });
    }
  };

  const handleLeave = () => {
    lastPointerRef.current = null;
    pendingTiltRef.current = null;
    if (rafRef.current !== null && typeof cancelAnimationFrame === "function") {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    setTilt((cur) => (cur.x === 0 && cur.y === 0 ? cur : { x: 0, y: 0 }));
  };

  if (!onClick) {
    return (
      <div
        role="presentation"
        onPointerMove={(e) => handleMove(e.clientX, e.clientY, e.currentTarget.getBoundingClientRect())}
        onPointerLeave={handleLeave}
        className={containerClass}
      >
        {body}
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={ariaLabel || "شخصية سوني"}
      onPointerMove={(e) => handleMove(e.clientX, e.clientY, e.currentTarget.getBoundingClientRect())}
      onPointerLeave={handleLeave}
      className={containerClass}
    >
      {body}
    </button>
  );
});
