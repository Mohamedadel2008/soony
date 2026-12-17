import type { SoonySettings } from "../../types";

export type SettingsCat =
  | "all"
  | "appearance"
  | "assistant"
  | "voice"
  | "accounts"
  | "privacy"
  | "gaming"
  | "ai"
  | "about";

export interface UpdateSettingsFn {
  (patch: Partial<SoonySettings>, opts?: { confirmAutonomous?: boolean }): Promise<void>;
}

export function getSettingsErrorMsg(err: unknown, fallback: string): string {
  return err instanceof Error && err.message.trim() ? err.message.trim() : fallback;
}

export function sliderBg(pct: number): { background: string } {
  const clamped = Math.max(0, Math.min(100, Math.round(pct)));
  return {
    background: `linear-gradient(to left, #ff8c24 0%, #ff5a00 ${clamped}%, rgba(255,255,255,0.12) ${clamped}%, rgba(255,255,255,0.12) 100%)`,
  };
}

export function triggerFileDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => {
    if (typeof URL.revokeObjectURL === "function") {
      URL.revokeObjectURL(url);
    }
  }, 1000);
}
