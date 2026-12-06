import type { SoonyPhase } from "../types";

interface Props {
  phase: SoonyPhase;
  liteMode?: boolean;
}

const PHASE_GRADIENTS: Record<SoonyPhase, string> = {
  standby: "transparent",
  listening:
    "inset 0 0 26px 6px rgba(34, 211, 238, 0.85), inset 0 0 65px 14px rgba(139, 92, 246, 0.55)",
  thinking:
    "inset 0 0 26px 6px rgba(99, 102, 241, 0.85), inset 0 0 60px 12px rgba(56, 189, 248, 0.50)",
  researching:
    "inset 0 0 26px 6px rgba(59, 130, 246, 0.85), inset 0 0 60px 12px rgba(45, 212, 191, 0.50)",
  speaking:
    "inset 0 0 26px 6px rgba(16, 185, 129, 0.85), inset 0 0 60px 12px rgba(56, 189, 248, 0.55)",
  reminder:
    "inset 0 0 28px 8px rgba(245, 158, 11, 0.90), inset 0 0 68px 16px rgba(251, 191, 36, 0.50)",
};

export function EdgeGlowOverlay({ phase, liteMode }: Props) {
  if (phase === "standby") return null;

  return (
    <div
      className={`fixed inset-0 pointer-events-none rounded-[18px] ${
        liteMode ? "" : "soony-edge-frame"
      }`}
      style={{
        boxShadow: PHASE_GRADIENTS[phase] || PHASE_GRADIENTS.listening,
        border: "2px solid rgba(125, 211, 252, 0.45)",
      }}
    />
  );
}
