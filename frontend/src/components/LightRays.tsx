interface Props {
  raysOrigin?: string;
  raysColor?: string;
  raysSpeed?: number;
  lightSpread?: number;
  rayLength?: number;
  followMouse?: boolean;
  mouseInfluence?: number;
  noiseAmount?: number;
  distortion?: number;
  className?: string;
}

/**
 * Lightweight zero-GPU-loop ambient light rays (replaces heavy WebGL shader RAF to keep idle CPU <1%).
 */
export function LightRays({
  raysColor = "#FF6B00",
  className = "",
}: Props) {
  return (
    <div
      aria-hidden="true"
      data-testid="light-rays-bg"
      className={`pointer-events-none fixed inset-0 overflow-hidden select-none ${className}`}
      style={{
        background: `
          radial-gradient(62% 42% at 50% 0%, ${raysColor}2e 0%, ${raysColor}0f 45%, transparent 78%),
          conic-gradient(from 160deg at 50% -6%, transparent 0deg, ${raysColor}18 14deg, transparent 28deg, ${raysColor}12 42deg, transparent 58deg)
        `,
      }}
    />
  );
}
